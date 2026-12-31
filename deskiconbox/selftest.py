"""Built-in headless self-test:  DeskIconBox.exe --selftest  (or python main.py --selftest).
Returns exit code 0 on success. Uses temporary settings and shows no windows."""
import os
import sys
import tempfile
import traceback
import warnings
from pathlib import Path


def run() -> int:
    from . import winutil
    winutil.disable_shell_notifications()
    warnings.simplefilter("ignore", DeprecationWarning)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    tmp = Path(tempfile.mkdtemp(prefix="deskiconbox_selftest_"))
    os.environ["DESKICONBOX_CONFIG"] = str(tmp / "deskiconbox.json")
    os.environ["DESKICONBOX_REPAIR"] = "0"  # repair is tested separately with its own search folders

    from .log import log, setup
    setup()
    try:
        _checks(tmp, log)
    except Exception:
        log.error("SELFTEST FAILED:\n%s", traceback.format_exc())
        return 1
    log.info("SELFTEST OK (%s)", tmp)
    return 0


def _checks(tmp, log):
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
    from PySide6.QtNetwork import QLocalServer
    from PySide6.QtWidgets import QApplication

    from . import config, winutil
    from .app import BoxManager, make_tray_icon

    app = QApplication.instance() or QApplication(sys.argv[:1])
    assert not make_tray_icon().isNull()
    mgr = BoxManager(app)
    b = mgr.boxes[0]

    files = []
    for n in ("a.txt", "b.lnk", "c.txt"):
        p = tmp / n
        p.write_text("x", encoding="utf-8")
        files.append(str(p))

    def drop(target, paths, actions):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        pos = QPoint(60, 60)
        e1 = QDragEnterEvent(pos, actions, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(target, e1)
        e2 = QDragMoveEvent(pos, actions, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(target, e2)
        e3 = QDropEvent(QPointF(pos), actions, md, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(target, e3)
        return e3.isAccepted(), e3.dropAction()

    ALL = Qt.CopyAction | Qt.MoveAction | Qt.LinkAction
    ok, act = drop(b.list.viewport(), [files[0]], ALL)
    assert ok and b.list.count() == 1 and act == Qt.CopyAction, "drop on list"
    ok, _ = drop(b.list.viewport(), [files[1]], Qt.MoveAction)
    assert b.list.count() == 1, "move-only must be rejected"
    b.set_rolled(True)
    ok, _ = drop(b, [files[2]], ALL)
    assert ok and b.list.count() == 2 and not b.rolled, "drop on collapsed box"

    b2 = mgr.new_box(near=b)
    b2.add_paths([files[1]])
    b2.move(103, 207)
    b2.snap_to_grid()
    assert b2.x() % 20 == 0 and b2.y() % 20 == 0, "snap"
    b.set_title("Self-test")
    mgr.save_now()
    cfg = config.load(Path(os.environ["DESKICONBOX_CONFIG"]))
    assert len(cfg["boxes"]) == 2, "saving"
    mgr.delete_box(b2)
    assert len(config.load(Path(os.environ["DESKICONBOX_CONFIG"]))["boxes"]) == 1, "delete"

    # Single-instance lock can be created (unique name so a running instance is not affected)
    srv = QLocalServer()
    assert srv.listen(f"DeskIconBox-selftest-{os.getpid()}"), "QLocalServer"
    srv.close()

    cmd = winutil._launch_command()
    if winutil.is_frozen():
        exe = cmd.strip('"').lower()
        assert exe.endswith(".exe") and "main.py" not in cmd, cmd
        assert exe.endswith("deskiconbox.exe"), cmd
    log.info("selftest: frozen=%s autostart-command=%s", winutil.is_frozen(), cmd)

    # Labels: shortcut extension removed, full tooltip, two lines, grid height
    from .box import (
        DEFAULT_LABEL_PT, cell_size, display_name, item_tooltip, label_font, wrap_two_lines,
    )
    from PySide6.QtGui import QFontMetrics
    assert display_name(str(tmp / "Shortcut to Notepad.lnk")) == "Shortcut to Notepad"
    assert display_name(str(tmp / "side.url")) == "side"
    assert display_name(str(tmp / "rapport.docx")) == "rapport.docx"
    b.add_paths([files[1]])  # b.lnk
    lnk_item = next(b.list.item(i) for i in range(b.list.count())
                    if b.list.item(i).data(Qt.UserRole) == files[1])
    assert lnk_item.text() == display_name(files[1])
    assert display_name(files[1]) in (lnk_item.toolTip() or "")
    fm = QFontMetrics(label_font(DEFAULT_LABEL_PT))
    long = "A very long document name with many characters between spaces XYZ"
    lines = wrap_two_lines(long, fm, 90)
    assert 1 <= len(lines) <= 2
    assert lines[-1].endswith("…") or lines[-1].endswith("...") or fm.horizontalAdvance(long) <= 90
    gs = cell_size(40, label_font(DEFAULT_LABEL_PT))
    assert gs.height() >= 40 + fm.lineSpacing() * 2, gs
    assert gs.width() >= 76, gs
    b.set_label_font_size(13)
    assert b.data["label_pt"] == 13
    assert b.list.gridSize().height() >= cell_size(40, label_font(13)).height() - 2
    b.set_label_font_size(DEFAULT_LABEL_PT)

    for w in list(mgr.boxes):
        w.close()
    if mgr.tray:
        mgr.tray.hide()

    _repair_checks(tmp, log)
    _icon_refresh_checks(tmp, log)
    _storage_checks(tmp, log)
    _shell_notification_checks(tmp, log)
    _drag_out_checks(tmp, log)
    _rename_checks(tmp, log)


def _icon_refresh_checks(tmp, log):
    """Icons must reload when a missing file exists again."""
    import json
    import time
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication, QFileDialog, QStyle
    from . import box as boxmod
    from . import config
    from .app import BoxManager
    from .box import ICON_RETRY_ROLE, item_tooltip
    from .repair import Repairer

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "icon_refresh"
    base.mkdir(exist_ok=True)
    f = base / "kommer_tilbage.txt"
    delayed = base / "forsinket.txt"
    never = base / "kommer_ikke.txt"
    cfg_path = tmp / "icon_refresh_cfg.json"
    data = {"settings": {}, "boxes": [dict(config.new_box_data("Icons"), items=[str(f)])]}
    cfg_path.write_text(json.dumps(data), encoding="utf-8")

    def warning(item):
        w = QApplication.style().standardIcon(QStyle.SP_MessageBoxWarning)
        return item.icon().pixmap(32, 32).toImage() == w.pixmap(32, 32).toImage()

    def drop(target, paths):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        target.handle_drop(e)

    def wait_for(predicate, seconds=6):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return True
            time.sleep(0.02)
        app.processEvents()
        return predicate()

    mgr = BoxManager(app, cfg_path)
    try:
        mgr._repair_timer.stop()
        mgr.repairer = Repairer(roots=[], cache_seconds=0)
        b = mgr.boxes[0]
        it = b.list.item(0)
        assert warning(it), "missing file must show a warning icon"
        assert "This file no longer exists" in it.toolTip()

        # No files are missing anymore: the displayed warning icon must still be updated
        f.write_text("x", encoding="utf-8")
        mgr._periodic_repair()
        assert not warning(it) and not it.icon().isNull(), "icon was not reloaded"
        assert it.toolTip() == item_tooltip(str(f))
        assert "This file no longer exists" not in it.toolTip()

        # The file disappears and reappears while another item is still missing
        f.unlink()
        mgr._periodic_repair()
        assert warning(it) and "This file no longer exists" in it.toolTip()
        b.add_paths([str(never)])
        f.write_text("x", encoding="utf-8")
        mgr._periodic_repair()
        assert not warning(it) and it.toolTip() == item_tooltip(str(f))
        assert warning(b.list._item_for(str(never)))

        # A warning icon with a normal tooltip must also be reloaded
        it.setIcon(QApplication.style().standardIcon(QStyle.SP_MessageBoxWarning))
        it.setData(boxmod.ICON_WARNING_ROLE, False)
        mgr._periodic_repair()
        assert not warning(it) and it.toolTip() == item_tooltip(str(f))
        b.remove_paths([str(never)])

        # Normalization and duplicates, including previously saved paths
        drop(b, [f])
        assert b.list.count() == 1, b.list.paths()
        legacy = str(f).replace("\\", "/")
        it.setData(Qt.UserRole, legacy)
        drop(b, [f])
        assert b.list.paths() == [legacy], b.list.paths()
        it.setData(Qt.UserRole, str(f))

        # File does not exist on drop -> neutral icon and retries
        unnormalized = str(base).replace("\\", "/") + "/./" + delayed.name
        drop(b, [unnormalized])
        d = b.list._item_for(str(delayed))
        assert d is not None, b.list.paths()
        assert d.data(Qt.UserRole) == os.path.normpath(str(delayed)), d.data(Qt.UserRole)
        assert not warning(d) and d.data(ICON_RETRY_ROLE), "warning shown too early"
        delayed.write_text("x", encoding="utf-8")
        assert wait_for(lambda: not d.data(ICON_RETRY_ROLE)), "retry did not run"
        assert not warning(d) and d.toolTip() == item_tooltip(str(delayed))

        # Icon loading fails even though the file exists
        original = boxmod._load_icon
        failing = base / "fejl.txt"
        failing.write_text("x", encoding="utf-8")
        state = {"fail": True}

        def maybe_fail(path):
            if boxmod.norm(path) == boxmod.norm(str(failing)) and state["fail"]:
                return boxmod._warning_icon(), False
            return original(path)

        boxmod._load_icon = maybe_fail
        try:
            drop(b, [failing])
            fi = b.list._item_for(str(failing))
            assert fi.data(ICON_RETRY_ROLE) and not warning(fi)
            state["fail"] = False
            assert wait_for(lambda: not fi.data(ICON_RETRY_ROLE))
            assert not warning(fi) and fi.toolTip() == item_tooltip(str(failing))
        finally:
            boxmod._load_icon = original

        # Qt can return False for an existing shortcut whose target cannot be resolved
        original_fi = boxmod.QFileInfo

        class QtShortcutInfo(original_fi):
            def exists(self, *args):
                return False

        boxmod.QFileInfo = QtShortcutInfo
        try:
            it.setIcon(QApplication.style().standardIcon(QStyle.SP_MessageBoxWarning))
            mgr._periodic_repair()
            assert not warning(it), "existing file shown as missing"
            assert it.toolTip() == item_tooltip(str(f))
        finally:
            boxmod.QFileInfo = original_fi

        # If the file is still missing after all retries, show the warning
        old_delays = boxmod.ICON_RETRY_MS
        boxmod.ICON_RETRY_MS = (20, 20, 20)
        try:
            drop(b, [never])
            n = b.list._item_for(str(never))
            assert n.data(ICON_RETRY_ROLE) and not warning(n)
            assert wait_for(lambda: not n.data(ICON_RETRY_ROLE))
            assert warning(n) and "This file no longer exists" in n.toolTip()
        finally:
            boxmod.ICON_RETRY_MS = old_delays
    finally:
        mgr._save_timer.stop()
        for wdg in list(mgr.boxes):
            wdg.close()
        if mgr.tray:
            mgr.tray.hide()
    log.info("selftest: icon refresh OK")


def _repair_checks(tmp, log):
    """Missing items: automatic repair with separate (temporary) search folders."""
    import json
    from PySide6.QtWidgets import QApplication
    from . import config
    from .app import BoxManager
    from .box import item_tooltip
    from .repair import Repairer, normalize_stem

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "repair"
    startmenu = base / "startmenu" / "Foo"
    desktop = base / "desktop"
    parent = base / "gammel"
    amb = base / "tvetydig"
    for d in (startmenu, desktop, parent, amb):
        d.mkdir(parents=True, exist_ok=True)
    (startmenu / "Foo App 2.lnk").write_text("x", encoding="utf-8")
    (desktop / "Rapport.txt").write_text("x", encoding="utf-8")
    (amb / "Bar Tool 2.lnk").write_text("x", encoding="utf-8")
    (amb / "Bar Tool 3.lnk").write_text("x", encoding="utf-8")
    keep = desktop / "findes.txt"
    keep.write_text("x", encoding="utf-8")

    assert normalize_stem("Foo App 2") == "foo app"
    assert normalize_stem("Autodesk Fusion 360") == normalize_stem("Autodesk Fusion")
    assert normalize_stem("Program (64-bit) x64") == "program"

    missing_foo = str(parent / "Foo App.lnk")
    missing_bar = str(parent / "Bar Tool.lnk")
    missing_txt = str(parent / "rapport.TXT")
    missing_gone = str(parent / "Open Nowhere.bat")
    cfg_path = tmp / "repair_cfg.json"
    data = {"settings": {}, "boxes": [dict(config.new_box_data("Repair"),
                                           items=[str(keep), missing_foo, missing_bar, missing_txt, missing_gone])]}
    cfg_path.write_text(json.dumps(data), encoding="utf-8")
    old_cfg = os.environ["DESKICONBOX_CONFIG"]
    os.environ["DESKICONBOX_CONFIG"] = str(cfg_path)
    try:
        mgr = BoxManager(app, cfg_path)
        mgr._repair_timer.stop()
        b = mgr.boxes[0]
        roots = [(desktop, False), (base / "startmenu", True), (amb, True)]
        mgr.repairer = Repairer(roots=roots, cache_seconds=0)
        assert b.list.paths() == [str(keep), missing_foo, missing_bar, missing_txt, missing_gone]
        n = mgr.repair_missing(fresh=True)
        paths = b.list.paths()
        assert n == 2, (n, paths)
        # fuzzy: "Foo App.lnk" -> "Foo App 2.lnk", same position
        assert os.path.normcase(paths[1]) == os.path.normcase(str(startmenu / "Foo App 2.lnk")), paths
        # ambiguous: "Bar Tool 2" and "Bar Tool 3" -> not repaired
        assert paths[2] == missing_bar, paths
        # exact name (case-insensitive)
        assert os.path.normcase(paths[3]) == os.path.normcase(str(desktop / "Rapport.txt")), paths
        # does not exist anywhere -> still missing
        assert paths[4] == missing_gone, paths
        assert paths[0] == str(keep)
        saved = config.load(cfg_path)["boxes"][0]["items"]
        assert saved == paths, (saved, paths)
        tip = b.list.item(4).toolTip()
        assert "This file no longer exists" in tip and "Find file" in tip, tip
        assert "This file no longer exists" in item_tooltip(missing_gone)
        # manual "Find file…" replacement keeps the position
        assert b.list.replace_path(missing_gone, str(keep)) is False  # duplicate is rejected
        (parent / "Open Nowhere.bat").write_text("x", encoding="utf-8")
        assert b.list.replace_path(missing_gone, str(parent / "Open Nowhere.bat"))
        assert b.list.paths()[4] == os.path.normpath(str(parent / "Open Nowhere.bat"))
        for w in list(mgr.boxes):
            w.close()
        if mgr.tray:
            mgr.tray.hide()
    finally:
        os.environ["DESKICONBOX_CONFIG"] = old_cfg
    log.info("selftest: repair OK")


def _storage_checks(tmp, log):
    """Desktop storage, using only temporary folders."""
    import json
    from contextlib import contextmanager
    from PySide6.QtCore import QPointF, Qt, QUrl, QMimeData
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication, QFileDialog, QStyle
    from . import config, storage as storagemod
    from .app import BoxManager
    from .box import MIME
    from .repair import Repairer
    from .storage import Storage

    @contextmanager
    def patch(obj, attr, side_effect=None, return_value=None):
        original = getattr(obj, attr)

        def replacement(*args, **kwargs):
            if side_effect is not None:
                raise side_effect
            return return_value

        setattr(obj, attr, replacement)
        try:
            yield replacement
        finally:
            setattr(obj, attr, original)

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "storage_test"
    desktop = base / "Desktop"
    public = base / "PublicDesktop"
    elsewhere = base / "Elsewhere"
    appdata = base / "appdata"
    for d in (desktop, public, elsewhere, appdata):
        d.mkdir(parents=True, exist_ok=True)

    def make(folder, name, content="x"):
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    initial = make(desktop, "Migration.txt", "initial")
    linked = make(elsewhere, "Start Menu.txt")
    cfg_path = appdata / "deskiconbox.json"
    b1 = dict(config.new_box_data("Ny boks"), items=[str(initial), str(linked)])
    b2 = dict(config.new_box_data("Second"), items=[])
    cfg_path.write_text(json.dumps({"settings": {}, "boxes": [b1, b2]}), encoding="utf-8")
    moves_log = base / "moves.txt"
    st = Storage(appdata / "items", desktop=desktop, public_desktop=public, migration_log=moves_log)
    mgr = BoxManager(app, cfg_path, storage=st)
    restored_mgr = None

    def drop(target, paths):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction | Qt.MoveAction, md,
                       Qt.LeftButton, Qt.NoModifier)
        # Exercise the handler directly; the source must only ever see Copy/Link.
        e.setDropAction(Qt.MoveAction)
        target.handle_drop(e)
        assert e.dropAction() in (Qt.CopyAction, Qt.LinkAction), e.dropAction()
        return e.isAccepted()

    def internal(target, source, paths, modifiers=Qt.NoModifier):
        md = QMimeData()
        md.setData(MIME, json.dumps({"box": source.box_id, "paths": [str(p) for p in paths]}).encode("utf-8"))
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction, md, Qt.LeftButton, modifiers)
        target.handle_drop(e)
        return e.isAccepted()

    try:
        mgr.repairer = Repairer(roots=[(desktop, False)], cache_seconds=0)
        a, b = mgr.boxes
        migrated = os.path.join(st.box_dir(a.box_id), initial.name)
        assert not initial.exists() and os.path.exists(migrated)
        assert a.list.paths() == [migrated, str(linked)], a.list.paths()
        assert a.data["title"] == "Ny boks"
        saved = config.load(cfg_path)
        assert saved["settings"]["stored_migration_done"] is True
        assert saved["boxes"][0]["items"] == [migrated, str(linked)]
        assert f"{initial} -> {migrated}" in moves_log.read_text(encoding="utf-8")
        assert cfg_path.with_name(cfg_path.name + ".before-storage-migration").exists()

        f = make(desktop, "Dropped.txt", "one")
        assert drop(a, [f, f])
        stored = os.path.join(st.box_dir(a.box_id), f.name)
        assert not f.exists() and Path(stored).read_text(encoding="utf-8") == "one"
        assert a.list.paths().count(stored) == 1

        other = make(elsewhere, "Other.txt")
        drop(a, [other])
        assert other.exists() and str(other) in a.list.paths()

        # Same name on the public desktop: keep different? Use a folder name clash below.
        folder = desktop / "Folder"
        folder.mkdir()
        make(folder, "inside.txt")
        drop(a, [folder])
        stored_folder = os.path.join(st.box_dir(a.box_id), "Folder")
        assert not folder.exists() and os.path.exists(os.path.join(stored_folder, "inside.txt"))

        # Name clash with an unreferenced stored file.
        collision = make(Path(st.box_dir(a.box_id)), "Clash.txt", "existing")
        clash_source = make(desktop, "Clash.txt", "new")
        drop(a, [clash_source])
        clash2 = os.path.join(st.box_dir(a.box_id), "Clash (2).txt")
        assert clash2 in a.list.paths(), a.list.paths()
        assert collision.read_text(encoding="utf-8") == "existing"
        assert Path(clash2).read_text(encoding="utf-8") == "new"

        # Public desktop, including a permission failure that falls back to a link.
        pub = make(public, "Public.txt")
        drop(a, [pub])
        assert not pub.exists() and os.path.join(st.box_dir(a.box_id), pub.name) in a.list.paths()
        denied = make(public, "Denied.txt")
        with patch(storagemod, "move", side_effect=PermissionError("Access denied")):
            drop(a, [denied])
        assert denied.exists() and str(denied) in a.list.paths()
        a.remove_paths([str(denied)])

        # Recreated shortcut/file: absorb it, retaining a different previous version.
        make(desktop, "Dropped.txt", "updated")
        mgr._periodic_repair()
        assert not (desktop / "Dropped.txt").exists()
        assert Path(stored).read_text(encoding="utf-8") == "updated"
        backups = list(st.backup_root.glob("*/Dropped.txt.old"))
        assert len(backups) == 1 and backups[0].read_text(encoding="utf-8") == "one"
        item = a.list._item_for(stored)
        w = QApplication.style().standardIcon(QStyle.SP_MessageBoxWarning)
        assert not item.icon().isNull()
        assert item.icon().pixmap(32, 32).toImage() != w.pixmap(32, 32).toImage()

        # Move between boxes.
        internal(b, a, [stored])
        in_b = os.path.join(st.box_dir(b.box_id), "Dropped.txt")
        assert not os.path.exists(stored) and os.path.exists(in_b)
        assert stored not in a.list.paths() and in_b in b.list.paths(), (a.list.paths(), b.list.paths())

        internal(a, b, [in_b], Qt.ControlModifier)
        copied = os.path.join(st.box_dir(a.box_id), "Dropped.txt")
        assert os.path.exists(in_b) and os.path.exists(copied)
        assert copied in a.list.paths() and in_b in b.list.paths()

        # Remove from box: return to desktop without overwriting.
        make(desktop, "Dropped.txt", "desktop version")
        assert b.list.remove_item(b.list._item_for(in_b))
        assert in_b not in b.list.paths() and not os.path.exists(in_b)
        assert (desktop / "Dropped.txt").read_text(encoding="utf-8") == "desktop version"
        returned = desktop / "Dropped (2).txt"
        assert returned.read_text(encoding="utf-8") == "updated"
        # Clear these test files out of the fake desktop before the next periodic check.
        (desktop / "Dropped.txt").rename(elsewhere / "saved1.txt")
        returned.rename(elsewhere / "saved2.txt")

        item = a.list._item_for(str(other))
        assert a.list.remove_item(item) and other.exists()

        # Repair searches storage folders.
        orphan_dir = Path(st.box_dir("unused"))
        orphan = make(orphan_dir, "Lost unique.txt")
        missing = str(Path(st.box_dir(b.box_id)) / "Lost unique.txt")
        b.add_paths([missing])
        mgr.repair_missing(fresh=True)
        assert str(orphan) in b.list.paths(), b.list.paths()

        # Manual "Find file..." also keeps desktop files in the box.
        manual_missing = str(Path(st.box_dir(b.box_id)) / "Manual.txt")
        b.remove_paths([str(orphan)])
        os.remove(orphan)  # test-created file only
        b.add_paths([manual_missing])
        manual = make(desktop, "Manual.txt")
        with patch(QFileDialog, "getOpenFileName", return_value=(str(manual), "")):
            b.list.find_file_for(b.list._item_for(manual_missing))
        assert not manual.exists()
        assert os.path.join(st.box_dir(b.box_id), "Manual.txt") in b.list.paths(), b.list.paths()

        # Normal saving on exit leaves stored files in place.
        mgr.save_now()
        assert os.path.exists(copied) and os.path.exists(migrated)

        # Deleting a box returns all of its stored files to the desktop.
        a_stored = [p for p in a.list.paths() if st.is_stored(p)]
        mgr.delete_box(a)
        for p in a_stored:
            assert not os.path.exists(p), p
            assert (desktop / os.path.basename(p)).exists(), p
        assert linked.exists()

        # Migration runs only once.
        mgr.save_now()
        data = config.load(cfg_path)
        remaining = desktop / "Remaining.txt"
        remaining.write_text("keep", encoding="utf-8")
        data["boxes"][0]["items"].append(str(remaining))
        config.save(data, cfg_path)
        restored_mgr = BoxManager(app, cfg_path, storage=st)
        assert remaining.exists()
        assert str(remaining) in restored_mgr.boxes[0].list.paths()
    finally:
        for m in (mgr, restored_mgr):
            if m is None:
                continue
            m._save_timer.stop()
            for wdg in list(m.boxes):
                wdg.close()
            if m.tray:
                m.tray.hide()
    log.info("selftest: desktop storage OK")


def _shell_notification_checks(tmp, log):
    # Explorer notifications, mocked: no real desktop is affected.
    import json
    from PySide6.QtCore import QPointF, Qt, QUrl, QMimeData
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication
    from . import config, winutil
    from .app import BoxManager
    from .storage import Storage

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "shell_notify"
    desktop = base / "Desktop"
    public = base / "PublicDesktop"
    for d in (desktop, public, base / "appdata"):
        d.mkdir(parents=True, exist_ok=True)
    migrated = desktop / "Migrated.txt"
    migrated.write_text("migration", encoding="utf-8")
    cfg_path = base / "appdata" / "deskiconbox.json"
    bd = dict(config.new_box_data("Notifications"), items=[str(migrated)])
    cfg_path.write_text(json.dumps({"settings": {}, "boxes": [bd]}), encoding="utf-8")
    st = Storage(base / "appdata" / "items", desktop=desktop, public_desktop=public)

    calls = []
    refreshes = []
    events = []
    original_move = winutil.notify_move
    original_refresh = winutil.notify_refresh
    original_send = winutil._send_shell_notifications

    def record_move(old, new, public_desktop=None):
        calls.append((os.path.normcase(str(old)), os.path.normcase(str(new))))

    def record_refresh(folders=(), associations=False):
        refreshes.append(([str(f) for f in folders], associations))

    def called(old, new):
        return (os.path.normcase(str(old)), os.path.normcase(str(new))) in calls

    def drop(target, path):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(path))])
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction | Qt.MoveAction, md,
                       Qt.LeftButton, Qt.NoModifier)
        target.handle_drop(e)

    mgr = None
    winutil.notify_move = record_move
    winutil.notify_refresh = record_refresh
    try:
        mgr = BoxManager(app, cfg_path, storage=st)
        b = mgr.boxes[0]
        assert called(migrated, os.path.join(st.box_dir(b.box_id), migrated.name)), calls
        assert len(refreshes) == 1 and refreshes[0][1], refreshes

        # Drop from the desktop into a box
        f = desktop / "Notify.txt"
        f.write_text("notify", encoding="utf-8")
        stored = os.path.join(st.box_dir(b.box_id), f.name)
        drop(b, f)
        assert not f.exists() and os.path.exists(stored)
        assert called(f, stored), ("drop-move did not notify Explorer", calls)

        # Identical recreated file is absorbed directly
        calls.clear()
        f.write_text("notify", encoding="utf-8")
        mgr.absorb_desktop_files()
        assert not f.exists()
        assert called(f, stored), ("absorbed file did not notify Explorer", calls)

        # Public desktop
        calls.clear()
        pub = public / "Public notify.txt"
        pub.write_text("public", encoding="utf-8")
        drop(b, pub)
        pub_stored = os.path.join(st.box_dir(b.box_id), pub.name)
        assert called(pub, pub_stored), ("public desktop move did not notify Explorer", calls)

        # Remove from box: back to the desktop
        calls.clear()
        assert b.list.remove_item(b.list._item_for(stored))
        assert f.exists() and not os.path.exists(stored)
        assert called(stored, f), ("move-back did not notify Explorer", calls)

        # Failed move must not report a successful change
        calls.clear()
        try:
            from . import storage as storagemod
            storagemod.move(str(base / "does-not-exist.txt"), str(base / "unused.txt"))
        except OSError:
            pass
        else:
            raise AssertionError("moving a missing file should fail")
        assert not calls, calls

        # Deleting the box returns its remaining files
        calls.clear()
        pub_return = desktop / pub.name
        mgr.delete_box(b)
        assert called(pub_stored, pub_return), ("delete box did not notify Explorer", calls)
        b = None

        # Check the Windows notification sequence without sending it
        winutil._send_shell_notifications = lambda seq: events.extend(seq)
        old = str(public / "Old.txt")
        new = str(f)
        original_move(old, new, public_desktop=str(public))
        expected = [
            (winutil.SHCNE_RENAMEITEM, winutil.SHCNF_PATHW, old, new),
            (winutil.SHCNE_DELETE, winutil.SHCNF_PATHW, old, None),
            (winutil.SHCNE_CREATE, winutil.SHCNF_PATHW, new, None),
            (winutil.SHCNE_UPDATEDIR, winutil.SHCNF_PATHW, str(public), None),
            (winutil.SHCNE_UPDATEDIR, winutil.SHCNF_PATHW, str(desktop), None),
        ]
        assert events == expected, events

        def fail(seq):
            raise RuntimeError("notification failure")

        winutil._send_shell_notifications = fail
        original_move(old, new)
        original_move(None, new)
        original_refresh([str(desktop)], associations=True)
    finally:
        winutil.notify_move = original_move
        winutil.notify_refresh = original_refresh
        winutil._send_shell_notifications = original_send
        if mgr is not None:
            mgr._save_timer.stop()
            for wdg in list(mgr.boxes):
                wdg.close()
            if mgr.tray:
                mgr.tray.hide()
    log.info("selftest: Explorer notifications OK")


def _drag_out_checks(tmp, log):
    # Dragging out to the desktop behaves like Remove from box.
    import json
    from PySide6.QtCore import QPointF, Qt, QUrl, QMimeData
    from PySide6.QtGui import QDropEvent
    from PySide6.QtWidgets import QApplication
    from . import box as boxmod
    from . import config, dragout, winutil
    from .app import BoxManager
    from .repair import Repairer
    from .storage import Storage

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "drag_out"
    desktop, public, elsewhere, appdata = [base / n for n in ("Desktop", "Public", "Elsewhere", "appdata")]
    for d in (desktop, public, elsewhere, appdata):
        d.mkdir(parents=True, exist_ok=True)
    cfg_path = appdata / "deskiconbox.json"
    cfg_path.write_text(json.dumps({
        "settings": {"stored_migration_done": True},
        "boxes": [config.new_box_data("Source"), config.new_box_data("Target")]
    }), encoding="utf-8")
    st = Storage(appdata / "items", desktop=desktop, public_desktop=public)
    mgr = BoxManager(app, cfg_path, storage=st)
    mgr.repairer = Repairer(roots=[(desktop, False), (public, False)], cache_seconds=0)
    a, b = mgr.boxes

    original_drag = boxmod.QDrag
    original_kind = winutil.cursor_window_kind
    original_escape = winutil.escape_pressed
    original_win = winutil.IS_WIN
    state = {"kind": "desktop", "escape": False, "action": Qt.IgnoreAction,
             "callback": None, "refreshes": []}
    original_refresh = winutil.notify_refresh

    class FakeDrag:
        def __init__(self, source):
            self.md = None

        def setMimeData(self, md):
            self.md = md

        def setPixmap(self, pixmap):
            pass

        def exec(self, actions, default):
            assert not (actions & Qt.MoveAction), "external drags must not offer Move"
            md = self.md
            assert md.hasFormat(boxmod.MIME)
            if state["kind"] == "desktop":
                assert not md.hasUrls() and not md.urls()
                assert "text/uri-list" not in md.formats()
            else:
                assert md.hasUrls() and md.urls()
            # A desktop change during the drag must not pull files back in.
            if state["callback"]:
                state["callback"](md)
            assert mgr.absorb_desktop_files() == 0
            return state["action"]

    def drag(items, kind="desktop", escape=False, action=Qt.IgnoreAction, callback=None, source=None):
        source = source or a
        source.list.clearSelection()
        for p in items:
            it = source.list._item_for(str(p))
            assert it is not None, (p, source.list.paths())
            it.setSelected(True)
        state.update(kind=kind, escape=escape, action=action, callback=callback)
        winutil.IS_WIN = True
        try:
            source.list.startDrag(Qt.CopyAction | Qt.LinkAction)
        finally:
            winutil.IS_WIN = original_win
        assert not mgr._drag_out_active

    def store(name, content="content"):
        p = desktop / name
        p.write_text(content, encoding="utf-8")
        a.add_paths([str(p)], store_desktop=True)
        stored = os.path.join(st.box_dir(a.box_id), name)
        assert stored in a.list.paths(), a.list.paths()
        return p, stored

    def drop(target, source, paths):
        md = QMimeData()
        md.setData(boxmod.MIME, json.dumps(
            {"box": source.box_id, "paths": [str(p) for p in paths]}).encode("utf-8"))
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        target.handle_drop(e)

    refreshed = []
    try:
        boxmod.QDrag = FakeDrag
        winutil.cursor_window_kind = lambda: state["kind"]
        winutil.escape_pressed = lambda: state["escape"]
        winutil.notify_refresh = lambda folders=(), associations=False: refreshed.append(list(folders))

        f, stored = store("Discord.lnk", "discord")

        # Canceling and dropping on another application leave the item in the box.
        drag([stored], escape=True)
        assert stored in a.list.paths() and os.path.exists(stored) and not f.exists()
        drag([stored], kind="other", action=Qt.CopyAction)
        assert stored in a.list.paths() and os.path.exists(stored)
        drag([stored], kind="own", action=Qt.CopyAction)
        assert stored in a.list.paths() and os.path.exists(stored)

        # Desktop drop: the stored file itself returns, without duplicates.
        drag([stored])
        assert stored not in a.list.paths() and not os.path.exists(stored)
        assert f.read_text(encoding="utf-8") == "discord"
        assert sorted(p.name for p in desktop.iterdir()) == ["Discord.lnk"]
        assert refreshed and str(desktop) in [os.path.abspath(str(x)) for group in refreshed for x in group]

        # Link-only item: remove from the box and create nothing on the desktop.
        linked = elsewhere / "Linked.lnk"
        linked.write_text("linked", encoding="utf-8")
        a.add_paths([str(linked)])
        drag([linked], action=Qt.CopyAction)
        assert str(linked) not in a.list.paths()
        assert linked.read_text(encoding="utf-8") == "linked"
        assert sorted(p.name for p in desktop.iterdir()) == ["Discord.lnk"]

        # Fallback if Explorer created copies anyway: no duplicate remains.
        f2, stored2 = store("Second.txt", "second")

        def make_copy(md):
            (desktop / "Second - Copy.txt").write_text("second", encoding="utf-8")
        drag([stored2], action=Qt.CopyAction, callback=make_copy)
        assert f2.read_text(encoding="utf-8") == "second"
        assert not (desktop / "Second - Copy.txt").exists()
        assert stored2 not in a.list.paths()

        def make_link_copy(md):
            (desktop / "Linked - Genvej.lnk").write_text("shortcut", encoding="utf-8")
        a.add_paths([str(linked)])
        drag([linked], action=Qt.LinkAction, callback=make_link_copy)
        assert str(linked) not in a.list.paths() and linked.exists()
        assert not (desktop / "Linked - Genvej.lnk").exists()

        # Another box stores a file with the same name and another item is missing:
        # neither absorption nor repair may take the released desktop file.
        twin = elsewhere / "Discord.lnk"
        twin.write_text("twin", encoding="utf-8")
        twin_stored = st.copy_into_box(str(twin), b.box_id)
        b.add_paths([twin_stored])
        b.add_paths([os.path.join(st.box_dir(b.box_id), "missing", "Second.txt")])
        mgr.absorb_desktop_files()
        mgr._periodic_repair()
        mgr.repair_missing(fresh=True)
        assert f.read_text(encoding="utf-8") == "discord"
        assert f2.read_text(encoding="utf-8") == "second"
        assert f.name not in [os.path.basename(p) for p in a.list.paths()]
        saved = config.load(cfg_path)
        assert dragout.norm(f) in saved["settings"].get("released_desktop_paths", [])
        assert stored not in saved["boxes"][0]["items"]

        # Remove the twin so the user can explicitly drop the file back into a box.
        b.remove_paths([twin_stored])
        os.rename(twin_stored, str(elsewhere / "old twin.lnk"))
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(str(f))])
        e = QDropEvent(QPointF(60, 60), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier)
        a.handle_drop(e)
        assert not f.exists() and stored in a.list.paths()
        assert not mgr.released_to_desktop(f)

        # Internal drops still transfer and reorder, even if the cursor ends up elsewhere.
        drag([stored], kind="desktop", action=Qt.CopyAction,
             callback=lambda md: drop(b, a, [stored]))
        moved = os.path.join(st.box_dir(b.box_id), "Discord.lnk")
        assert moved in b.list.paths() and stored not in a.list.paths()
        assert not f.exists()

        x = elsewhere / "x.txt"
        y = elsewhere / "y.txt"
        x.write_text("x", encoding="utf-8")
        y.write_text("y", encoding="utf-8")
        a.add_paths([str(x), str(y)])
        first = a.list.paths()[0]

        def reorder(md):
            source_md = QMimeData()
            source_md.setData(boxmod.MIME, json.dumps(
                {"box": a.box_id, "paths": [str(y)]}).encode("utf-8"))
            e = QDropEvent(QPointF(60, 60), Qt.CopyAction, source_md, Qt.LeftButton, Qt.NoModifier)
            a.handle_drop(e, 0)

        drag([y], kind="own", action=Qt.CopyAction, callback=reorder)
        assert a.list.paths()[0] == str(y) and first != str(y), a.list.paths()

        # Multiple selected items.
        m1, ms1 = store("Multi1.txt", "1")
        m2, ms2 = store("Multi2.txt", "2")
        drag([ms1, ms2, x])
        assert m1.exists() and m2.exists() and x.exists()
        assert not any(p in a.list.paths() for p in (ms1, ms2, str(x)))
        mgr._periodic_repair()
        assert m1.exists() and m2.exists()
    finally:
        boxmod.QDrag = original_drag
        winutil.cursor_window_kind = original_kind
        winutil.escape_pressed = original_escape
        winutil.IS_WIN = original_win
        winutil.notify_refresh = original_refresh
        mgr._save_timer.stop()
        for wdg in list(mgr.boxes):
            wdg.close()
        if mgr.tray:
            mgr.tray.hide()
    log.info("selftest: drag out to desktop OK")


def _rename_checks(tmp, log):
    # Renaming stored files and changing display names of linked items.
    import json
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QMenu, QMessageBox
    from . import config, dragout, rename
    from .app import BoxManager
    from .repair import Repairer
    from .storage import Storage

    app = QApplication.instance() or QApplication(sys.argv[:1])
    base = tmp / "rename_test"
    desktop, elsewhere, appdata = [base / n for n in ("Desktop", "Elsewhere", "appdata")]
    for d in (desktop, elsewhere, appdata):
        d.mkdir(parents=True, exist_ok=True)
    st = Storage(appdata / "items", desktop=desktop, public_desktop=None)
    cfg_path = appdata / "deskiconbox.json"
    b1, b2 = config.new_box_data("Rename"), config.new_box_data("Target")

    def stored(name, content):
        folder = st.box_dir(b1["id"])
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        return p

    shortcut = stored("Discord.lnk", "discord")
    conflict = stored("Taken.lnk", "taken")
    document = stored("report.txt", "report")
    folder = os.path.join(st.box_dir(b1["id"]), "Folder.v1")
    os.mkdir(folder)
    linked = elsewhere / "External.lnk"
    linked.write_text("external", encoding="utf-8")
    b1["items"] = [shortcut, conflict, document, folder, str(linked)]
    cfg_path.write_text(json.dumps({"settings": {"stored_migration_done": True}, "boxes": [b1, b2]}),
                        encoding="utf-8")

    managers = []
    warnings = []
    original_warning = QMessageBox.warning
    QMessageBox.warning = lambda *args, **kwargs: warnings.append(args[2] if len(args) > 2 else "")

    def key(widget, k):
        QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))

    def start(view, path):
        item = view._item_for(str(path))
        assert item is not None, (path, view.paths())
        view.clearSelection()
        view.setCurrentItem(item)
        item.setSelected(True)
        key(view, Qt.Key_F2)
        assert view._item_editor is not None, "F2 did not start inline renaming"
        return view._item_editor

    try:
        mgr = BoxManager(app, cfg_path, storage=st)
        managers.append(mgr)
        mgr.repairer = Repairer(roots=[(desktop, False)], cache_seconds=0)
        a, b = mgr.boxes
        a.show()
        app.processEvents()
        view = a.list

        # F2 selects the name without the extension; Escape cancels.
        ed = start(view, shortcut)
        assert ed.text() == "Discord" and ed.selectedText() == "Discord", (ed.text(), ed.selectedText())
        ed.setText("Canceled")
        key(ed, Qt.Key_Escape)
        assert view._item_editor is None and os.path.exists(shortcut)

        ed = start(view, document)
        assert ed.text() == "report.txt" and ed.selectedText() == "report"
        ed.setText("Quarterly report.txt")
        key(ed, Qt.Key_Return)
        new_document = os.path.join(os.path.dirname(document), "Quarterly report.txt")
        assert os.path.exists(new_document) and not os.path.exists(document)
        assert rename.rename_item(a, new_document, "Annual") == os.path.join(os.path.dirname(document), "Annual.txt")
        new_document = os.path.join(os.path.dirname(document), "Annual.txt")

        ed = start(view, folder)
        assert ed.text() == "Folder.v1" and ed.selectedText() == "Folder.v1"
        ed.setText("Renamed folder")
        key(ed, Qt.Key_Enter)
        new_folder = os.path.join(os.path.dirname(folder), "Renamed folder")
        assert os.path.isdir(new_folder)

        # Enter commits the actual rename.
        ed = start(view, shortcut)
        ed.setText("Chat")
        key(ed, Qt.Key_Return)
        chat = os.path.join(os.path.dirname(shortcut), "Chat.lnk")
        assert os.path.isfile(chat) and not os.path.exists(shortcut)
        assert chat in view.paths() and shortcut not in view.paths()
        item = view._item_for(chat)
        assert item.text() == "Chat" and chat in item.toolTip()
        assert not item.icon().isNull()

        # Conflicts and invalid names leave both files untouched.
        for bad in ("Taken", "taken", "bad/name", "bad:name", "CON", "nul.txt", "COM1",
                    "LPT9", "ending.", "", "what?"):
            try:
                rename.rename_item(a, chat, bad)
            except rename.RenameError:
                pass
            else:
                raise AssertionError(f"rename should have failed: {bad!r}")
        assert Path(chat).read_text(encoding="utf-8") == "discord"
        assert Path(conflict).read_text(encoding="utf-8") == "taken"

        ed = start(view, chat)
        ed.setText("Taken")
        key(ed, Qt.Key_Return)
        assert warnings and "already an item" in warnings[-1], warnings
        app.processEvents()
        if view._item_editor is not None:
            view._item_editor.finish(False)
        assert view._item_for(chat) is not None

        # Case-only rename.
        chat = rename.rename_item(a, chat, "CHAT")
        assert "CHAT.lnk" in os.listdir(os.path.dirname(chat))

        # Renaming to a name that already exists on the desktop must not absorb that file.
        unrelated = desktop / "Messages.lnk"
        unrelated.write_text("unrelated", encoding="utf-8")
        chat = rename.rename_item(a, chat, "Messages")
        mgr._periodic_repair()
        mgr.repair_missing(fresh=True)
        assert Path(chat).read_text(encoding="utf-8") == "discord"
        assert unrelated.read_text(encoding="utf-8") == "unrelated"
        assert chat in view.paths()

        # An update that recreates the original shortcut keeps the chosen name.
        recreated = desktop / "Discord.lnk"
        recreated.write_text("discord updated", encoding="utf-8")
        mgr.absorb_desktop_files()
        assert not recreated.exists()
        assert Path(chat).read_text(encoding="utf-8") == "discord updated"
        assert view._item_for(chat).text() == "Messages"

        # Link-only item: only its display name changes.
        ed = start(view, linked)
        assert ed.text() == "External" and ed.selectedText() == "External"
        ed.setText("AAA custom")
        key(ed, Qt.Key_Return)
        assert linked.read_text(encoding="utf-8") == "external"
        assert str(linked) in view.paths()
        item = view._item_for(str(linked))
        assert item.text() == "AAA custom"
        assert item.toolTip().startswith("AAA custom") and str(linked) in item.toolTip()
        a.sort_items("name")
        assert view.paths()[0] == str(linked), view.paths()

        menu_actions = []
        from PySide6.QtCore import QTimer

        def capture():
            menu = QApplication.activePopupWidget()
            if isinstance(menu, QMenu):
                menu_actions.extend(action.text() for action in menu.actions())
                menu.close()

        item = view._item_for(str(linked))
        view.scrollToItem(item)
        app.processEvents()
        pos = view.visualItemRect(item).center()
        QTimer.singleShot(0, capture)
        view._context_menu(pos)
        assert any(t.startswith("Rename") for t in menu_actions), menu_actions
        assert "Reset to original name" in menu_actions, menu_actions


        rename.rename_item(a, str(linked), "")
        assert view._item_for(str(linked)).text() == "External"
        rename.rename_item(a, str(linked), "AAA custom")

        # Moving between boxes carries both kinds of names.
        mgr.transfer_items(b, a, [str(linked), chat])
        assert b.list._item_for(str(linked)).text() == "AAA custom"
        chat_b = os.path.join(st.box_dir(b.box_id), "Messages.lnk")
        assert chat_b in b.list.paths()
        assert rename.original_name(mgr, chat_b) == "Discord.lnk"

        mgr.save_now()
        saved = config.load(cfg_path)
        assert chat_b in saved["boxes"][1]["items"]
        assert str(linked) in [p for p in saved["boxes"][1]["items"]]
        a.hide()
        b.hide()

        restarted = BoxManager(app, cfg_path, storage=st)
        managers.append(restarted)
        restarted.repairer = Repairer(roots=[(desktop, False)], cache_seconds=0)
        restarted._periodic_repair()
        r1, r2 = restarted.boxes
        assert new_document in r1.list.paths() and new_folder in r1.list.paths()
        assert r2.list._item_for(chat_b).text() == "Messages"
        assert r2.list._item_for(str(linked)).text() == "AAA custom"

        # Restoring keeps the new filename. Removing a link discards its display name.
        assert chat_b in r2.list.paths()
        unrelated.unlink()  # test-created file only
        assert dragout.release_to_desktop(r2, [chat_b]) == 1
        assert (desktop / "Messages.lnk").read_text(encoding="utf-8") == "discord updated"
        restarted._periodic_repair()
        assert (desktop / "Messages.lnk").exists()
        assert r2.list.remove_item(r2.list._item_for(str(linked)))
        assert linked.exists()
        assert not r2.data.get("display_names")

        # Right-click removal of a stored item also keeps its renamed filename.
        assert r1.list.remove_item(r1.list._item_for(new_document))
        assert (desktop / "Annual.txt").exists()
    finally:
        QMessageBox.warning = original_warning
        for m in managers:
            m._save_timer.stop()
            for wdg in list(m.boxes):
                wdg.close()
            if m.tray:
                m.tray.hide()
    log.info("selftest: rename OK")
