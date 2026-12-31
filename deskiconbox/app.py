"""BoxManager: manages all boxes, the tray icon, and saving."""
import getpass
import os
import sys

from PySide6.QtCore import QFileSystemWatcher, QObject, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import __version__, config, rename, winutil
from .log import log, log_path, setup as setup_log
from .box import ICON_RETRY_ROLE, BoxWindow, norm
from .repair import Repairer, is_missing


def make_tray_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for rect, col in ((QRectF(4, 6, 26, 24), "#4f8cff"), (QRectF(34, 6, 26, 24), "#7fb2ff"),
                      (QRectF(4, 34, 56, 24), "#2f6bdf")):
        p.setBrush(QColor(col))
        p.drawRoundedRect(rect, 5, 5)
    p.end()
    return QIcon(pm)


class BoxManager(QObject):
    def __init__(self, app: QApplication, cfg_path=None, storage=None):
        super().__init__()
        self.app = app
        self.cfg_path = cfg_path or config.config_path()
        self.cfg = config.load(self.cfg_path)
        self.boxes: list[BoxWindow] = []
        self.storage = storage
        self._storage_failures = set()
        self._pending_desktop = set()
        self._drag_out_active = False
        self._drag_internal = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save_now)
        self._build_actions()
        if self.storage:
            self.migrate_desktop_items()
        for bd in self.cfg["boxes"]:
            self._create(bd)
        if not self.boxes:
            self.new_box(title="Desktop")
        self.tray = None
        self._setup_tray()
        app.aboutToQuit.connect(self.save_now)
        # Missing items: automatic repair at startup and every minute
        self.repairer = Repairer()
        self._sync_repairer()
        self._repair_timer = QTimer(self)
        self._repair_timer.setInterval(60_000)
        self._repair_timer.timeout.connect(self._periodic_repair)
        if os.environ.get("DESKICONBOX_REPAIR", "1") != "0":
            try:
                self.repair_missing(fresh=True)
            except Exception:
                log.exception("Repair at startup failed")
            self._repair_timer.start()
        if self.storage and os.environ.get("DESKICONBOX_REPAIR", "1") != "0":
            self._desktop_timer = QTimer(self)
            self._desktop_timer.setSingleShot(True)
            self._desktop_timer.setInterval(800)
            self._desktop_timer.timeout.connect(self._desktop_changed)
            self._desktop_watcher = QFileSystemWatcher(self)
            for d in self.storage.desktops:
                if os.path.isdir(d):
                    self._desktop_watcher.addPath(d)
            self._desktop_watcher.directoryChanged.connect(self._on_desktop_changed)

    # ---- settings -------------------------------------------------
    @property
    def settings(self):
        return self.cfg["settings"]

    @property
    def locked(self):
        return bool(self.settings.get("locked"))

    @property
    def snap(self):
        return bool(self.settings.get("snap_to_grid"))

    @property
    def grid(self):
        return int(self.settings.get("grid_size", 20))

    def _build_actions(self):
        self.act_new = QAction("New box", self, triggered=lambda: self.new_box())
        self.act_show = QAction("Show all boxes", self, triggered=self.show_all)
        self.act_lock = QAction("Lock boxes (no moving or resizing)", self, checkable=True,
                                checked=self.locked, toggled=self._set_locked)
        self.act_snap = QAction("Snap to grid", self, checkable=True,
                                checked=self.snap, toggled=self._set_snap)
        self.act_grid = QAction("Grid size…", self, triggered=self._choose_grid)
        self.act_pin = QAction("Pin to desktop (experimental)", self, checkable=True,
                               checked=bool(self.settings.get("pin_to_desktop")), toggled=self._set_pin)
        self.act_pin.setEnabled(winutil.IS_WIN)
        self.act_auto = QAction("Start with Windows", self, checkable=True,
                                checked=winutil.autostart_enabled(), toggled=self._set_autostart)
        self.act_auto.setEnabled(winutil.IS_WIN)
        self.act_cfg = QAction("Open settings folder", self, triggered=self._open_cfg_dir)
        self.act_roll_all = QAction("Collapse all", self, triggered=lambda: self._roll_all(True))
        self.act_unroll_all = QAction("Expand all", self, triggered=lambda: self._roll_all(False))
        self.act_quit = QAction("Exit DeskIconBox", self, triggered=self.quit)

    def add_global_actions(self, menu: QMenu):
        menu.addAction(self.act_lock)
        menu.addAction(self.act_snap)
        menu.addSeparator()
        menu.addAction(self.act_quit)

    def _set_locked(self, v):
        self.settings["locked"] = bool(v)
        for b in self.boxes:
            b.update()
        self.schedule_save()

    def _set_snap(self, v):
        self.settings["snap_to_grid"] = bool(v)
        if v:
            for b in self.boxes:
                b.snap_to_grid()
        self.schedule_save()

    def _choose_grid(self):
        from PySide6.QtWidgets import QInputDialog
        val, ok = QInputDialog.getInt(None, "Grid", "Grid size in pixels:", self.grid, 4, 200)
        if ok:
            self.settings["grid_size"] = val
            self.schedule_save()

    def _set_pin(self, v):
        self.settings["pin_to_desktop"] = bool(v)
        for b in self.boxes:
            self._apply_pin(b)
        self.schedule_save()

    def _apply_pin(self, b):
        if winutil.IS_WIN:
            try:
                winutil.pin_to_desktop(int(b.winId()), bool(self.settings.get("pin_to_desktop")))
            except Exception:
                pass

    def _set_autostart(self, v):
        try:
            winutil.set_autostart(bool(v))
        except OSError as e:
            QMessageBox.warning(None, "DeskIconBox", f"Could not change startup setting:\n{e}")

    def _open_cfg_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.cfg_path.parent)))

    def _roll_all(self, rolled):
        for b in self.boxes:
            b.set_rolled(rolled)

    # ---- boxes --------------------------------------------------------
    def _create(self, data) -> BoxWindow:
        b = BoxWindow(self, data)
        self.boxes.append(b)
        b.show()
        if self.settings.get("pin_to_desktop"):
            self._apply_pin(b)
        return b

    def new_box(self, near=None, title="New box") -> BoxWindow:
        if near is not None:
            x, y = near.x() + 40, near.y() + 40
        else:
            s = QApplication.primaryScreen()
            a = s.availableGeometry() if s else None
            x = (a.x() + a.width() // 2 - 170) if a else 200
            y = (a.y() + a.height() // 3) if a else 200
            x += 30 * (len(self.boxes) % 8)
            y += 30 * (len(self.boxes) % 8)
        data = config.new_box_data(title, x, y)
        self.cfg["boxes"].append(data)
        b = self._create(data)
        if self.snap:
            b.snap_to_grid()
        self.schedule_save()
        return b

    # ---- stored files --------------------------------------------------
    def _sync_repairer(self):
        if self.storage and hasattr(self, "repairer"):
            self.repairer.storage_root = self.storage.root

    def _on_desktop_changed(self, *_):
        self._desktop_timer.start()

    def _desktop_changed(self):
        try:
            self.absorb_desktop_files()
            if self.storage:
                existing = set(self._desktop_watcher.directories())
                for d in self.storage.desktops:
                    if os.path.isdir(d) and d not in existing:
                        self._desktop_watcher.addPath(d)
        except Exception:
            log.exception("Could not check the desktop for recreated files")

    def _storage_error(self, path, exc):
        key = (norm(str(path)), str(exc))
        if key not in self._storage_failures:
            self._storage_failures.add(key)
            log.warning("Could not move %s into box storage; keeping a link: %s", path, exc)

    def migrate_desktop_items(self) -> int:
        """One-time migration of existing items that live directly on the desktop."""
        st = self.storage
        if not st or self.settings.get("stored_migration_done"):
            return 0
        from pathlib import Path
        import shutil
        cfg_path = Path(self.cfg_path)
        try:
            if cfg_path.exists():
                backup = cfg_path.with_name(cfg_path.name + ".before-storage-migration")
                if not backup.exists():
                    shutil.copy2(cfg_path, backup)
        except OSError:
            # Do not move user files if the configuration could not be backed up.
            log.exception("Could not back up settings; desktop migration postponed")
            self.storage = None
            return 0

        moved = {}
        count = 0
        for bd in self.cfg["boxes"]:
            items = list(bd.get("items", []))
            for i, path in enumerate(items):
                key = norm(path)
                if key in moved:
                    items[i] = moved[key]
                    continue
                if st.on_desktop(path):
                    if not os.path.lexists(path):
                        self._pending_desktop.add(key)
                        continue
                    try:
                        new = st.into_box(path, bd["id"], reason="migration")
                    except OSError as exc:
                        self._storage_error(path, exc)
                        continue
                    moved[key] = new
                    items[i] = new
                    count += 1
            bd["items"] = items
        if count:
            winutil.notify_refresh(st.desktops, associations=True)
        self.settings["stored_migration_done"] = True
        try:
            config.save(self.cfg, cfg_path)
        except OSError:
            log.exception("Could not save settings after desktop migration")
        log.info("Desktop migration completed: %d item(s) moved into box storage", count)
        return count

    def update_references(self, old, new, exclude_item=None):
        moved_metadata = False
        for b in self.boxes:
            for i in range(b.list.count()):
                it = b.list.item(i)
                if it is not exclude_item and norm(it.data(Qt.UserRole)) == norm(old):
                    current = it.data(Qt.UserRole)
                    alias = rename.get_alias(b, current)
                    rename.set_alias(b, current, None)
                    if alias:
                        rename.set_alias(b, new, alias)
                    it.setData(Qt.UserRole, new)
                    b.list.refresh_item(it)
                    moved_metadata = True
        if moved_metadata:
            rename.relocate(self, old, new)

    def find_replacement(self, path, fresh=False, exclude=()):
        new = self.repairer.find_replacement(path, fresh=fresh, exclude=exclude)
        original = rename.original_name(self, path)
        if not new and original:
            previous = os.path.join(os.path.dirname(path), original)
            new = self.repairer.find_replacement(previous, fresh=False, exclude=exclude)
        return new

    def copy_display_name(self, source, target, old, new):
        alias = rename.get_alias(source, old)
        if alias:
            rename.set_alias(target, new, alias)

    def carry_transferred_name(self, source, target, old, new, copy=False):
        self.copy_display_name(source, target, old, new)
        renamed = self.settings.get("renamed_storage_items", {})
        if isinstance(renamed, dict) and rename.norm(old) in renamed and norm(old) != norm(new):
            if self.storage and self.storage.is_stored(new):
                renamed[rename.norm(new)] = renamed[rename.norm(old)]
            if not copy:
                renamed.pop(rename.norm(old), None)

    def released_to_desktop(self, path) -> bool:
        key = os.path.normcase(os.path.normpath(str(path)))
        return key in self.settings.get("released_desktop_paths", [])

    def forget_released(self, path):
        released = self.settings.get("released_desktop_paths", [])
        key = os.path.normcase(os.path.normpath(str(path)))
        if key in released:
            self.settings["released_desktop_paths"] = [p for p in released if p != key]

    def store_dropped(self, box, path) -> str:
        st = self.storage
        if not st or not st.on_desktop(path):
            return path
        # An explicit drop by the user puts a previously released file back into a box.
        self.forget_released(path)
        if not os.path.lexists(path):
            self._pending_desktop.add(norm(path))
            return path

        # A recreated shortcut dropped into the box that already keeps it.
        for i in range(box.list.count()):
            it = box.list.item(i)
            current = it.data(Qt.UserRole)
            if (st.is_stored(current)
                    and os.path.basename(path).lower() in {
                         os.path.basename(current).lower(),
                         (rename.original_name(self, current) or os.path.basename(current)).lower()}
                    and os.path.isfile(path) and not os.path.isdir(current)):
                try:
                    st.replace_stored(path, current)
                    box.list.refresh_item(it)
                    self.update_references(path, current)
                    self.save_now()
                    return current
                except OSError as exc:
                    self._storage_error(path, exc)
                    return path
        try:
            new = st.into_box(path, box.box_id)
        except OSError as exc:
            self._storage_error(path, exc)
            return path
        self._pending_desktop.discard(norm(path))
        self.update_references(path, new)
        self.save_now()
        return new

    def absorb_desktop_files(self) -> int:
        """Move recreated desktop files back into the boxes that keep them."""
        st = self.storage
        if not st or self._drag_out_active:
            return 0
        count = 0
        for b in list(self.boxes):
            for i in range(b.list.count()):
                it = b.list.item(i)
                path = it.data(Qt.UserRole)

                # Desktop items that were missing or could not be moved earlier.
                if st.on_desktop(path):
                    if self.released_to_desktop(path):
                        continue
                    if os.path.lexists(path):
                        try:
                            new = st.into_box(path, b.box_id)
                        except OSError as exc:
                            self._storage_error(path, exc)
                            continue
                        rename.relocate(self, path, new, box=b)
                        it.setData(Qt.UserRole, new)
                        b.list.refresh_item(it)
                        self.update_references(path, new, exclude_item=it)
                        self._pending_desktop.discard(norm(path))
                        count += 1
                    continue

                if not st.is_stored(path):
                    continue
                name = os.path.basename(path)
                names = [name]
                original = rename.original_name(self, path)
                if original and original.lower() != name.lower():
                    # A program update may recreate the shortcut under its original name.
                    claimed = any(
                        os.path.basename(p).lower() == original.lower()
                        for other_box in self.boxes for p in other_box.list.paths()
                        if st.is_stored(p))
                    if not claimed:
                        names.append(original)
                for desktop, candidate_name in ((d, n) for d in st.desktops for n in names):
                    candidate = os.path.join(desktop, candidate_name)
                    if not os.path.isfile(candidate) or os.path.islink(candidate):
                        continue
                    if self.released_to_desktop(candidate):
                        continue
                    try:
                        st.replace_stored(candidate, path)
                    except OSError as exc:
                        self._storage_error(candidate, exc)
                        continue
                    b.list.refresh_item(it)
                    self.update_references(candidate, path)
                    count += 1
        if count:
            self._sync_repairer()
            self.repairer.invalidate()
            self.save_now()
        return count

    def apply_replacement(self, box, old, new) -> bool:
        """Apply a repaired or manually selected path, storing desktop files when appropriate."""
        st = self.storage
        other = box.list._item_for(new)
        item = box.list._item_for(old)
        if item is None or (other is not None and other is not item):
            return False
        if (st and st.on_desktop(new) and os.path.lexists(new)
                and (st.is_stored(old) or st.on_desktop(old))):
            try:
                target = None
                if (st.is_stored(old) and not os.path.lexists(old)
                        and os.path.basename(old).lower() == os.path.basename(new).lower()):
                    target = st.replace_stored(new, old)
                else:
                    target = st.into_box(new, box.box_id, reason="stored repaired file")
                self.update_references(new, target)
                new = target
            except OSError as exc:
                self._storage_error(new, exc)
        return box.list.replace_path(old, new)

    def transfer_items(self, target, source, paths, row=-1, copy=False) -> int:
        st = self.storage
        added = 0
        for original in paths:
            path = os.path.normpath(original)
            source_item = source.list._item_for(path)
            if source_item is None:
                continue
            path = source_item.data(Qt.UserRole)

            if st.is_stored(path) and os.path.lexists(path):
                existing = target.list._item_for(path)
                if existing is not None:
                    if not copy:
                        source.remove_paths([path])
                    continue
                try:
                    if copy:
                        new = st.copy_into_box(path, target.box_id)
                    else:
                        new = st.into_box(path, target.box_id, reason="moved between boxes")
                except OSError:
                    log.exception("Could not transfer %s to box %r", path, target.data["title"])
                    continue
                self.carry_transferred_name(source, target, path, new, copy=copy)
                n = target.add_paths([new], row + added if row >= 0 else -1, retry_icons=True)
                added += n
                if not copy:
                    source.remove_paths([path])
                    self.update_references(path, new)
            else:
                destination = self.store_dropped(target, path) if st.on_desktop(path) else path
                self.copy_display_name(source, target, path, destination)
                n = target.add_paths([destination], row + added if row >= 0 else -1, retry_icons=True)
                added += n
                if not copy:
                    # The desktop file may already have updated the source reference.
                    source.remove_paths([path, destination])
                elif destination != path and st.is_stored(destination):
                    # Ctrl-drag requested a separate copy for the source as well.
                    try:
                        separate = st.copy_into_box(destination, source.box_id)
                        src_it = source.list._item_for(destination)
                        if src_it is not None:
                            rename.relocate(self, destination, separate, box=source)
                            src_it.setData(Qt.UserRole, separate)
                            source.list.refresh_item(src_it)
                    except OSError:
                        log.exception("Could not create a separate copy of %s", destination)
            self.save_now()
        return added

    def restore_item(self, item_path) -> bool:
        """Return a stored item to the desktop. False means it must stay in the box."""
        st = self.storage
        if not st or not st.is_stored(item_path) or not os.path.lexists(item_path):
            return True
        try:
            restored = st.restore(item_path)
        except OSError as exc:
            log.exception("Could not return %s to the desktop", item_path)
            QMessageBox.warning(None, "DeskIconBox",
                                f"Could not put this item back on the desktop:\n{item_path}\n\n{exc}\n\n"
                                "The item remains in the box.")
            return False
        self.update_references(item_path, restored)
        return True

    def delete_box(self, b: BoxWindow):
        st = self.storage
        if st:
            folder = st.box_dir(b.box_id)
            paths = []
            seen = set()
            candidates = list(b.list.paths())
            if os.path.isdir(folder):
                try:
                    candidates.extend(os.path.join(folder, n) for n in sorted(os.listdir(folder)))
                except OSError:
                    log.exception("Could not read box storage %s", folder)
                    QMessageBox.warning(None, "DeskIconBox",
                                        f"Could not read the files stored in this box:\n{folder}\n\nThe box was not deleted.")
                    return False
            for path in candidates:
                if st.is_stored(path) and norm(path) not in seen:
                    seen.add(norm(path))
                    paths.append(path)
            failed = False
            for path in paths:
                if not os.path.lexists(path):
                    continue
                try:
                    restored = st.restore(path)
                except OSError:
                    log.exception("Could not return %s to the desktop", path)
                    failed = True
                    continue
                # The box being deleted is still present; update all references.
                self.update_references(path, restored)
            if failed:
                self.save_now()
                QMessageBox.warning(None, "DeskIconBox",
                                    "Some items could not be put back on the desktop. The box was not deleted.")
                return False
            if os.path.isdir(folder):
                try:
                    os.rmdir(folder)  # only removes an empty folder
                except OSError:
                    pass
        if b in self.boxes:
            self.boxes.remove(b)
        self.cfg["boxes"] = [d for d in self.cfg["boxes"] if d["id"] != b.box_id]
        b.hide()
        b.deleteLater()
        self.save_now()

    def find(self, box_id):
        return next((b for b in self.boxes if b.box_id == box_id), None)

    def remove_paths_from(self, box_id, paths):
        b = self.find(box_id)
        if b is not None:
            b.remove_paths(paths)

    # ---- missing items -------------------------------------------
    def repair_missing(self, fresh=False) -> int:
        """Find replacements for items whose files no longer exist.
        Returns the number of repaired items."""
        if self._drag_out_active:
            return 0
        repaired = 0
        still_missing = []
        self._sync_repairer()
        for b in self.boxes:
            lst = b.list
            for i in range(lst.count()):
                it = lst.item(i)
                path = it.data(Qt.UserRole)
                if not is_missing(path):
                    lst.update_stale_icon(it)  # the file may have reappeared
                    continue
                others = [p for p in lst.paths() if norm(p) != norm(path)]
                others.extend(self._other_stored_paths())
                others.extend(self.settings.get("released_desktop_paths", []))
                new = self.find_replacement(path, fresh=fresh, exclude=others)
                if new and self.apply_replacement(b, path, new):
                    log.info("Repaired %s -> %s", path, new)
                    repaired += 1
                else:
                    still_missing.append(path)
                    if not it.data(ICON_RETRY_ROLE):
                        lst.update_stale_icon(it)
        if still_missing:
            log.debug("Missing items: %s", still_missing)
        if repaired:
            self.save_now()
        return repaired

    def _other_stored_paths(self):
        if not self.storage:
            return []
        return [p for b in self.boxes for p in b.list.paths() if self.storage.is_stored(p)]

    def _periodic_repair(self):
        try:
            self.absorb_desktop_files()
        except Exception:
            log.exception("Periodic desktop check failed")
        try:
            missing = any(is_missing(p) for b in self.boxes for p in b.list.paths())
            if missing:
                self.repair_missing()
        except Exception:
            log.exception("Periodic repair failed")
        # Always also check items that display a warning icon
        try:
            for b in list(self.boxes):
                for i in range(b.list.count()):
                    it = b.list.item(i)
                    try:
                        b.list.update_stale_icon(it)
                    except Exception:
                        log.exception("Icon refresh failed")
        except Exception:
            log.exception("Periodic icon refresh failed")

    def repair_one(self, box, path):
        """Try to find an item again just before opening it, with a fresh scan."""
        if not is_missing(path):
            return None
        try:
            item = box.list._item_for(path)
            self.absorb_desktop_files()
            if item is not None:
                current = item.data(Qt.UserRole)
                if not is_missing(current):
                    return current
                path = current
            self._sync_repairer()
            others = [p for p in box.list.paths() if norm(p) != norm(path)]
            others.extend(self._other_stored_paths())
            others.extend(self.settings.get("released_desktop_paths", []))
            new = self.find_replacement(path, fresh=True, exclude=others)
            if new and self.apply_replacement(box, path, new):
                actual = item.data(Qt.UserRole) if item is not None else new
                log.info("Repaired %s -> %s", path, actual)
                self.save_now()
                return actual
        except Exception:
            log.exception("Repair failed for %s", path)
        return None

    def show_all(self):
        for b in self.boxes:
            b.showNormal()
            b.show()

    # ---- saving -------------------------------------------------------
    def schedule_save(self):
        self._save_timer.start()

    def save_now(self):
        self._save_timer.stop()
        self.cfg["boxes"] = [b.sync_data() for b in self.boxes]
        renamed = self.settings.get("renamed_storage_items")
        if isinstance(renamed, dict):
            present = {rename.norm(p) for bd in self.cfg["boxes"] for p in bd.get("items", [])}
            self.settings["renamed_storage_items"] = {k: v for k, v in renamed.items() if k in present}
        try:
            config.save(self.cfg, self.cfg_path)
        except OSError as e:
            print(f"Could not save settings: {e}", file=sys.stderr)

    def quit(self):
        self.save_now()
        if self.tray:
            self.tray.hide()
        self.app.quit()

    # ---- tray icon -----------------------------------------------------
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip("DeskIconBox")
        menu = QMenu()
        for a in (self.act_new, self.act_show, self.act_roll_all, self.act_unroll_all, None,
                  self.act_lock, self.act_snap, self.act_grid, self.act_pin, self.act_auto, None,
                  self.act_cfg, None, self.act_quit):
            menu.addSeparator() if a is None else menu.addAction(a)
        self._tray_menu = menu
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.show_all() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.show()


def _server_name():
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return f"DeskIconBox-{user}"


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv
    setup_log()
    import PySide6
    log.info("=== DeskIconBox %s start | Python %s | PySide6 %s | %s | frozen=%s | admin=%s | log=%s",
             __version__, sys.version.split()[0], PySide6.__version__, sys.executable, winutil.is_frozen(),
             winutil.is_elevated(), log_path())
    if winutil.is_elevated():
        log.warning("Running as administrator: Windows (UIPI) blocks drag and drop from File Explorer and the desktop!")
    app = QApplication(argv)
    app.setApplicationName("DeskIconBox")
    app.setWindowIcon(make_tray_icon())
    app.setQuitOnLastWindowClosed(False)

    # Single instance: if already running, ask it to show the boxes and exit
    name = _server_name()
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)

    from pathlib import Path
    from .storage import Storage, default_migration_log
    cfg_path = config.config_path()
    storage = Storage(Path(cfg_path).parent / "items", migration_log=default_migration_log())
    mgr = BoxManager(app, storage=storage)
    # Clear any stale desktop icons left over from earlier moves.
    winutil.notify_refresh(storage.desktops)
    log.info("Started with %d box(es), pin_to_desktop=%s", len(mgr.boxes), mgr.settings.get("pin_to_desktop"))
    warning_icons = [b.list.item(i).data(Qt.UserRole) for b in mgr.boxes
                     for i in range(b.list.count()) if b.list.icon_failed(b.list.item(i))]
    log.info("Items with warning icons at startup: %d: %s", len(warning_icons), warning_icons)
    missing = [p for b in mgr.boxes for p in b.list.paths() if is_missing(p)]
    if missing:
        log.info("Missing items after repair: %d: %s", len(missing), missing)
    if winutil.is_elevated() and mgr.tray:
        mgr.tray.showMessage("DeskIconBox", "Running as administrator - drag and drop from File Explorer will not work. "
                             "Start the program without 'Run as administrator'.")
    server.newConnection.connect(lambda: (server.nextPendingConnection(), mgr.show_all()))
    app._box_manager = mgr  # hold reference
    return app.exec()
