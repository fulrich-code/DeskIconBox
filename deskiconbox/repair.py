"""Automatic repair of missing items in boxes.

Boxes remember where their files are. When a program is updated, its installer may
delete and recreate a shortcut (sometimes under a new name), leaving the box item
pointing to nothing. This module looks for a replacement with the same name
(or, for shortcuts, a clearly similar name) on the desktop, in the Start menu,
in box storage, and in the original folder. This search itself never moves or copies files.
"""
import os
import re
import sys
import time
from pathlib import Path

from .log import log

IS_WIN = sys.platform.startswith("win")
SHORTCUT_EXTS = {".lnk", ".url"}

# Known folders (KNOWNFOLDERID)
_FOLDERID_DESKTOP = "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"
_FOLDERID_PUBLIC_DESKTOP = "C4AA340D-F20F-4863-AFEF-F87EF2E6BA25"
_FOLDERID_PROGRAMS = "A77F5D77-2E2B-44C3-A6A2-ABA601054A51"
_FOLDERID_COMMON_PROGRAMS = "0139D44E-6AFE-49F2-8690-3DAFCAE6FFB8"

CACHE_SECONDS = 30.0
_MAX_ENTRIES = 20000


def _known_folder(guid_str: str):
    if not IS_WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        guid = GUID()
        ole32 = ctypes.windll.ole32
        if ole32.CLSIDFromString(ctypes.c_wchar_p("{" + guid_str + "}"), ctypes.byref(guid)) != 0:
            return None
        ptr = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            return None
        value = ptr.value
        ole32.CoTaskMemFree(ptr)
        return value
    except Exception:
        return None


def default_roots():
    """Search folders: (path, recursive). The desktop is found through Windows known folders,
    so a desktop redirected to OneDrive is also found."""
    roots = []
    desktop = _known_folder(_FOLDERID_DESKTOP)
    if not desktop:
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    roots.append((desktop, False))
    public = _known_folder(_FOLDERID_PUBLIC_DESKTOP)
    if not public:
        pub = os.environ.get("PUBLIC")
        public = os.path.join(pub, "Desktop") if pub else None
    if public:
        roots.append((public, False))
    programs = _known_folder(_FOLDERID_PROGRAMS)
    if not programs and os.environ.get("APPDATA"):
        programs = os.path.join(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs")
    if programs:
        roots.append((programs, True))
    common = _known_folder(_FOLDERID_COMMON_PROGRAMS)
    if not common and os.environ.get("ProgramData"):
        common = os.path.join(os.environ["ProgramData"], "Microsoft", "Windows", "Start Menu", "Programs")
    if common:
        roots.append((common, True))
    return roots


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def is_missing(path: str) -> bool:
    try:
        return not os.path.exists(path)
    except (OSError, ValueError):
        return True


_NOISE_WORDS = {"x64", "x86", "64bit", "32bit", "64", "32", "bit"}


def normalize_stem(stem: str) -> str:
    """Normalized name for comparison: lowercase, without version numbers,
    'x64'/'(64-bit)', trailing numbers, and punctuation."""
    s = stem.lower()
    s = re.sub(r"\(\s*(?:x64|x86|64|32)\s*[- ]?bit\s*\)", " ", s)
    s = re.sub(r"\b\d+(?:\.\d+)+\b", " ", s)          # 9.0, 1.2.3
    s = re.sub(r"\bv\d+\b", " ", s)                      # v2
    s = re.sub(r"[^\w]+", " ", s)                          # punctuation -> space
    s = s.replace("_", " ")
    words = [w for w in s.split() if w not in _NOISE_WORDS]
    while words and words[-1].isdigit():                # trailing numbers: "Foo App 2"
        words.pop()
    if words:
        stripped = re.sub(r"\d+$", "", words[-1])
        if stripped:
            words[-1] = stripped
    return " ".join(words)


def _fuzzy_match(a: str, b: str) -> bool:
    """True if the normalized names are equal, or one is a complete
    sequence of words within the other (e.g. 'fusion' in 'autodesk fusion')."""
    if not a or not b:
        return False
    if a == b:
        return True
    wa, wb = a.split(), b.split()
    short, long_ = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    if len("".join(short)) < 3:
        return False
    n = len(short)
    return any(long_[i:i + n] == short for i in range(len(long_) - n + 1))


def _list_dir(folder: str, recursive: bool):
    out = []
    if not folder or not os.path.isdir(folder):
        return out
    try:
        if recursive:
            for dirpath, dirnames, filenames in os.walk(folder):
                for name in filenames + dirnames:
                    out.append(os.path.join(dirpath, name))
                    if len(out) >= _MAX_ENTRIES:
                        return out
        else:
            with os.scandir(folder) as it:
                for e in it:
                    out.append(e.path)
    except OSError:
        pass
    return out


class Repairer:
    """Finds replacements for missing paths. Tests can specify the search folders."""

    def __init__(self, roots=None, cache_seconds: float = CACHE_SECONDS):
        self._roots = roots
        self.cache_seconds = cache_seconds
        self._cache = None
        self._cache_time = 0.0

    @property
    def roots(self):
        if self._roots is None:
            self._roots = default_roots()
        result = list(self._roots)
        storage_root = getattr(self, "storage_root", None)
        if storage_root and os.path.isdir(storage_root):
            try:
                with os.scandir(storage_root) as entries:
                    for entry in entries:
                        if entry.is_dir():
                            result.append((entry.path, False))
            except OSError:
                pass
        return result

    def invalidate(self):
        self._cache = None

    def _base_candidates(self, fresh: bool = False):
        now = time.monotonic()
        if fresh or self._cache is None or now - self._cache_time > self.cache_seconds:
            found = []
            for root, recursive in self.roots:
                found.extend(_list_dir(str(root), bool(recursive)))
            self._cache = found
            self._cache_time = now
        return self._cache

    def candidates_for(self, path: str, fresh: bool = False):
        cands = list(self._base_candidates(fresh))
        parent = os.path.dirname(os.path.abspath(path))
        cands.extend(_list_dir(parent, False))
        seen = set()
        result = []
        missing_key = _norm(path)
        for c in cands:
            k = _norm(c)
            if k == missing_key or k in seen:
                continue
            seen.add(k)
            result.append(c)
        return result

    def find_replacement(self, path: str, fresh: bool = False, exclude=()):
        """Returns a new path if there is exactly one good candidate, otherwise None."""
        if not is_missing(path):
            return None
        name = os.path.basename(os.path.normpath(path))
        if not name:
            return None
        ext = os.path.splitext(name)[1].lower()
        excl = {_norm(p) for p in exclude}
        cands = [c for c in self.candidates_for(path, fresh) if _norm(c) not in excl]

        exact = [c for c in cands if os.path.basename(c).lower() == name.lower()]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            log.info("Repair: multiple files are named %r - not automatically repairing %s", name, path)
            return None

        if ext in SHORTCUT_EXTS:
            target = normalize_stem(os.path.splitext(name)[0])
            fuzzy = []
            for c in cands:
                cname = os.path.basename(c)
                cstem, cext = os.path.splitext(cname)
                if cext.lower() not in SHORTCUT_EXTS:
                    continue
                if _fuzzy_match(target, normalize_stem(cstem)):
                    fuzzy.append(c)
            if len(fuzzy) == 1:
                return fuzzy[0]
            if len(fuzzy) > 1:
                log.info("Repair: multiple similar shortcuts for %s: %s - no automatic repair",
                         path, fuzzy)
        return None
