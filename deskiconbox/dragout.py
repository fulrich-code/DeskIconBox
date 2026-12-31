"""Dragging items out of a box onto the Windows desktop."""
import filecmp
import os
import uuid

from PySide6.QtCore import QMimeData, Qt

from . import storage, winutil
from .log import log

MIME = "application/x-deskiconbox-items"


def norm(path):
    return os.path.normcase(os.path.normpath(str(path)))


class DragMimeData(QMimeData):
    """Hide external file data over the desktop so Explorer does not create a copy."""

    def __init__(self, original, manager, state):
        super().__init__()
        for fmt in original.formats():
            self.setData(fmt, original.data(fmt))
        self.manager = manager
        self.state = state

    def _hidden(self, fmt=None):
        if not self.state.get("active") or fmt == MIME:
            return False
        try:
            return cursor_on_desktop(self.manager)
        except Exception:
            return False

    def formats(self):
        formats = super().formats()
        if self._hidden():
            return [f for f in formats if f == MIME]
        return formats

    def hasFormat(self, fmt):
        if self._hidden(fmt):
            return False
        return super().hasFormat(fmt)

    def retrieveData(self, fmt, type_):
        if self._hidden(fmt):
            return None
        return super().retrieveData(fmt, type_)


def cursor_on_desktop(manager):
    if not winutil.IS_WIN:
        return False
    return winutil.cursor_window_kind() == "desktop"


def snapshot(st):
    result = set()
    if st:
        for desktop in st.desktops:
            try:
                for name in os.listdir(desktop):
                    result.add(norm(os.path.join(desktop, name)))
            except OSError:
                pass
    return result


def _same(a, b):
    try:
        if os.path.islink(a) or os.path.islink(b):
            return False
        if os.path.isfile(a) and os.path.isfile(b):
            return filecmp.cmp(a, b, shallow=False)
        if os.path.isdir(a) and os.path.isdir(b):
            aa, bb = sorted(os.listdir(a)), sorted(os.listdir(b))
            return aa == bb and all(_same(os.path.join(a, n), os.path.join(b, n)) for n in aa)
        return False
    except OSError:
        return False


def explorer_copies(manager, path, before):
    """Fallback: files Explorer nevertheless created on the desktop during this drag."""
    st = manager.storage
    result = []
    if not st or before is None:
        return result
    name = os.path.basename(path)
    stem, ext = (name, "") if os.path.isdir(path) else os.path.splitext(name)
    exact = {name.lower(), (stem + " (2)" + ext).lower(), (stem + " - Copy" + ext).lower(),
             (stem + " - Kopi" + ext).lower()}
    shortcuts = {(base + suffix).lower()
                 for base in (stem, name)
                 for suffix in (" - Shortcut.lnk", " - Genvej.lnk")}
    for desktop in st.desktops:
        try:
            names = os.listdir(desktop)
        except OSError:
            continue
        for entry in names:
            candidate = os.path.join(desktop, entry)
            if norm(candidate) in before or norm(candidate) == norm(path):
                continue
            low = entry.lower()
            if low in exact and _same(path, candidate):
                result.append(candidate)
            elif (not st.is_stored(path) and low in shortcuts
                  and os.path.isfile(candidate) and not os.path.islink(candidate)):
                result.append(candidate)
    return result


def release_to_desktop(box, paths, before=None):
    """Apply Remove from box and keep released files on the desktop."""
    manager = box.manager
    st = manager.storage
    released = 0
    for path in paths:
        item = box.list._item_for(path)
        if item is None:
            continue
        path = item.data(Qt.UserRole)
        exclusions = list(manager.settings.get("released_desktop_paths", []))
        moved_copies = []
        expected = None
        try:
            for copy in explorer_copies(manager, path, before):
                folder = st.backup_root / uuid.uuid4().hex
                folder.mkdir(parents=True, exist_ok=True)
                backup = str(folder / os.path.basename(copy))
                storage.move(copy, backup, public_desktop=st.public_desktop)
                moved_copies.append((copy, backup))

            if st and st.is_stored(path) and os.path.lexists(path):
                expected = storage.unique_path(
                    st.desktop, os.path.basename(path),
                    os.path.isdir(path) and not os.path.islink(path))
            elif st and st.on_desktop(path):
                expected = path

            if expected and norm(expected) not in exclusions:
                manager.settings["released_desktop_paths"] = exclusions + [norm(expected)]

            item = box.list._item_for(path)
            ok = item is not None and box.list.remove_item(item)
        except OSError:
            log.exception("Could not drag %s out to the desktop", path)
            ok = False

        if not ok:
            manager.settings["released_desktop_paths"] = exclusions
            for copy, backup in moved_copies:
                try:
                    if os.path.lexists(backup) and not os.path.lexists(copy):
                        storage.move(backup, copy, public_desktop=st.public_desktop)
                except OSError:
                    log.exception("Could not restore desktop copy %s", copy)
            continue

        manager._pending_desktop.discard(norm(path))
        if expected:
            manager._pending_desktop.discard(norm(expected))
        released += 1
        log.info("Dragged out of box %r to desktop: %s", box.data.get("title"), path)

    if st:
        manager.repairer.invalidate()
        manager.save_now()
        winutil.notify_refresh(st.desktops)
    return released


def finish_drag(box, paths, action, before=None, canceled=False, internal=False):
    manager = box.manager
    if internal or not manager.storage:
        return 0
    if not cursor_on_desktop(manager):
        return 0
    copied = any(explorer_copies(manager, p, before) for p in paths
                 if box.list._item_for(p) is not None)
    if canceled and not copied:
        log.info("Drag to desktop canceled")
        return 0
    log.info("Drag ended on desktop: action=%s paths=%s", action, paths)
    return release_to_desktop(box, paths, before)
