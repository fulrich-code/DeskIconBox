"""Large Windows icons (48 px and 256 px) through the shell system image lists."""
import ctypes
from ctypes import wintypes

from PySide6.QtGui import QIcon, QImage, QPixmap

SHGFI_SYSICONINDEX = 0x4000
SHIL_EXTRALARGE = 2  # 48x48
SHIL_JUMBO = 4       # 256x256
ILD_TRANSPARENT = 0x1


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HANDLE), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort),
                ("Data4", ctypes.c_ubyte * 8)]


IID_IImageList = GUID(0x46EB5926, 0x582E, 0x4017, (ctypes.c_ubyte * 8)(0x9F, 0xDF, 0xE8, 0x99, 0x8D, 0xAA, 0x09, 0x50))

_lists = {}
_ok = True
try:
    _shell32 = ctypes.windll.shell32
    _user32 = ctypes.windll.user32
    ctypes.windll.ole32.CoInitialize(None)
    _shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(SHFILEINFOW), wintypes.UINT, wintypes.UINT]
    _shell32.SHGetFileInfoW.restype = ctypes.c_size_t
    _shell32.SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    _shell32.SHGetImageList.restype = ctypes.c_long
    _user32.DestroyIcon.argtypes = [wintypes.HANDLE]
except Exception:
    _ok = False

_GetIcon = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(wintypes.HANDLE))


def _image_list(kind):
    if kind not in _lists:
        p = ctypes.c_void_p()
        hr = _shell32.SHGetImageList(kind, ctypes.byref(IID_IImageList), ctypes.byref(p))
        _lists[kind] = p if hr == 0 and p.value else None
    return _lists[kind]


def _pixmap(index, kind):
    il = _image_list(kind)
    if il is None:
        return None
    vtbl = ctypes.cast(ctypes.cast(il, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    get_icon = _GetIcon(vtbl[10])
    h = wintypes.HANDLE()
    if get_icon(il, index, ILD_TRANSPARENT, ctypes.byref(h)) != 0 or not h.value:
        return None
    try:
        img = QImage.fromHICON(h.value)
    finally:
        _user32.DestroyIcon(h)
    return None if img.isNull() else QPixmap.fromImage(img)


def _content_size(pm):
    """Size of the visible part of a jumbo icon (small icons are in the corner of the 256 px image)."""
    img = pm.toImage()
    w, h = img.width(), img.height()
    maxx = maxy = 0
    step = 4
    for y in range(0, h, step):
        for x in range(0, w, step):
            if img.pixelColor(x, y).alpha() > 10:
                maxx, maxy = max(maxx, x), max(maxy, y)
    return max(maxx, maxy) + step


def large_icon(path):
    """QIcon with 48 px and (if available at native resolution) 256 px. None on failure."""
    if not _ok:
        return None
    try:
        info = SHFILEINFOW()
        if not _shell32.SHGetFileInfoW(str(path), 0, ctypes.byref(info), ctypes.sizeof(info), SHGFI_SYSICONINDEX):
            return None
        icon = QIcon()
        xl = _pixmap(info.iIcon, SHIL_EXTRALARGE)
        if xl is not None:
            icon.addPixmap(xl)
        jumbo = _pixmap(info.iIcon, SHIL_JUMBO)
        if jumbo is not None and _content_size(jumbo) > 64:
            icon.addPixmap(jumbo)
        return None if icon.isNull() else icon
    except Exception:
        return None
