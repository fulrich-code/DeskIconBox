"""Files and folders that boxes move off the desktop and keep themselves."""
import errno
import filecmp
import os
import shutil
import tempfile
import uuid
from pathlib import Path

from . import repair, winutil
from .log import log


def norm(path) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(str(path))))


def unique_path(folder, name: str, is_dir=False) -> str:
    folder = str(folder)
    target = os.path.join(folder, name)
    if not os.path.lexists(target):
        return target
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    n = 2
    while True:
        target = os.path.join(folder, f"{stem} ({n}){ext}")
        if not os.path.lexists(target):
            return target
        n += 1


def move(src: str, dst: str, public_desktop=None) -> str:
    # Move without overwriting an existing file or folder, then notify Windows Explorer.
    result = _move(src, dst)
    winutil.notify_move(src, result, public_desktop=public_desktop)
    return result


def _move(src: str, dst: str) -> str:
    """Move without overwriting an existing file or folder."""
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "Destination already exists", dst)
    try:
        os.rename(src, dst)
        return dst
    except OSError as e:
        if e.errno != errno.EXDEV and getattr(e, "winerror", None) != 17:
            raise

    # Different drives: copy first, then remove the source only after a complete copy.
    if os.path.isdir(src) and not os.path.islink(src):
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)
    try:
        if os.path.isdir(src) and not os.path.islink(src):
            # Check both trees before removing anything.
            for base, dirs, files in os.walk(src):
                rel = os.path.relpath(base, src)
                for name in files:
                    a = os.path.join(base, name)
                    b = os.path.join(dst, rel, name)
                    if not os.path.islink(a) and not filecmp.cmp(a, b, shallow=False):
                        raise OSError(f"Copy verification failed: {a}")
            shutil.rmtree(src)
        else:
            if not os.path.islink(src) and not filecmp.cmp(src, dst, shallow=False):
                raise OSError(f"Copy verification failed: {src}")
            os.remove(src)
    except OSError:
        if os.path.lexists(src) and os.path.lexists(dst):
            # Keep the complete copy rather than risk losing data.
            if not os.path.isdir(src):
                raise
            log.exception("Could not completely remove source folder %s; a copy remains in %s", src, dst)
            return dst
        if not os.path.lexists(src) and os.path.lexists(dst):
            return dst
        raise
    return dst


class Storage:
    def __init__(self, root, desktop=None, public_desktop=None, migration_log=None):
        self.root = os.path.abspath(str(root))
        if desktop is None:
            desktop = repair._known_folder(repair._FOLDERID_DESKTOP) or os.path.join(
                os.path.expanduser("~"), "Desktop")
            if public_desktop is None:
                public_desktop = repair._known_folder(repair._FOLDERID_PUBLIC_DESKTOP)
                if not public_desktop and os.environ.get("PUBLIC"):
                    public_desktop = os.path.join(os.environ["PUBLIC"], "Desktop")
        self.desktop = os.path.abspath(str(desktop))
        self.public_desktop = os.path.abspath(str(public_desktop)) if public_desktop else None
        self.journal = Path(self.root).parent / "moved_files.txt"
        self.backup_root = Path(self.root).parent / "item_backups"
        self.migration_log = Path(migration_log) if migration_log else None

    @property
    def desktops(self):
        result = [self.desktop]
        if self.public_desktop and norm(self.public_desktop) != norm(self.desktop):
            result.append(self.public_desktop)
        return result

    def box_dir(self, box_id) -> str:
        name = str(box_id)
        if not name or name in (".", "..") or os.path.basename(name) != name:
            raise ValueError(f"Invalid box id: {box_id!r}")
        return os.path.join(self.root, name)

    def on_desktop(self, path) -> bool:
        if not path:
            return False
        p = os.path.abspath(str(path))
        if os.path.basename(p).lower() == "desktop.ini":
            return False
        parent = norm(os.path.dirname(p))
        return any(parent == norm(d) for d in self.desktops)

    def is_stored(self, path) -> bool:
        if not path:
            return False
        parent = os.path.dirname(os.path.abspath(str(path)))
        return norm(os.path.dirname(parent)) == norm(self.root)

    def record(self, src, dst, reason):
        log.info("%s: %s -> %s", reason, src, dst)
        line = f"{src} -> {dst}\n"
        targets = [self.journal]
        if reason == "migration" and self.migration_log:
            targets.append(self.migration_log)
        for target in targets:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                log.exception("Could not write move log %s", target)

    def into_box(self, path, box_id, reason="stored") -> str:
        path = os.path.abspath(str(path))
        folder = self.box_dir(box_id)
        os.makedirs(folder, exist_ok=True)
        dst = unique_path(folder, os.path.basename(path),
                          os.path.isdir(path) and not os.path.islink(path))
        move(path, dst, public_desktop=self.public_desktop)
        self.record(path, dst, reason)
        return dst

    def copy_into_box(self, path, box_id) -> str:
        folder = self.box_dir(box_id)
        os.makedirs(folder, exist_ok=True)
        is_dir = os.path.isdir(path) and not os.path.islink(path)
        dst = unique_path(folder, os.path.basename(path), is_dir)
        if is_dir:
            shutil.copytree(path, dst, symlinks=True)
        else:
            shutil.copy2(path, dst, follow_symlinks=False)
        self.record(path, dst, "copied")
        return dst

    def restore(self, path) -> str:
        os.makedirs(self.desktop, exist_ok=True)
        dst = unique_path(self.desktop, os.path.basename(path),
                          os.path.isdir(path) and not os.path.islink(path))
        move(path, dst, public_desktop=self.public_desktop)
        self.record(path, dst, "returned to desktop")
        return dst

    def replace_stored(self, recreated, stored) -> str:
        """Take a recreated desktop file into storage, keeping any different previous version."""
        previous = None
        if os.path.lexists(stored):
            if (os.path.isdir(stored) or os.path.isdir(recreated)
                    or os.path.islink(stored) or os.path.islink(recreated)):
                raise OSError("Will not replace folders or symbolic links automatically")
            same = filecmp.cmp(recreated, stored, shallow=False)
            if same:
                os.replace(recreated, stored)
                winutil.notify_move(recreated, stored, public_desktop=self.public_desktop)
                self.record(recreated, stored, "absorbed recreated file")
                return stored
            folder = self.backup_root / uuid.uuid4().hex
            folder.mkdir(parents=True, exist_ok=True)
            previous = str(folder / (os.path.basename(stored) + ".old"))
            move(stored, previous, public_desktop=self.public_desktop)
        try:
            os.makedirs(os.path.dirname(stored), exist_ok=True)
            move(recreated, stored, public_desktop=self.public_desktop)
        except OSError:
            if previous and os.path.lexists(previous) and not os.path.lexists(stored):
                move(previous, stored, public_desktop=self.public_desktop)
            raise
        self.record(recreated, stored, "absorbed recreated file")
        if previous:
            log.info("Previous version kept in %s", previous)
        return stored


def default_migration_log():
    return os.path.join(tempfile.gettempdir(), "deskiconbox_moved_files.txt")
