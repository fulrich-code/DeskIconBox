"""Windows-specific helper functions (autostart, pin to desktop)."""
import os
import subprocess
import sys
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "DeskIconBox"


# Explorer change notifications
SHCNE_RENAMEITEM = 0x00000001
SHCNE_CREATE = 0x00000002
SHCNE_DELETE = 0x00000004
SHCNE_MKDIR = 0x00000008
SHCNE_RMDIR = 0x00000010
SHCNE_UPDATEDIR = 0x00001000
SHCNE_RENAMEFOLDER = 0x00020000
SHCNE_ASSOCCHANGED = 0x08000000
SHCNF_IDLIST = 0x0000
SHCNF_PATHW = 0x0005
# Windows SDK value; includes SHCNF_FLUSH (0x1000).
SHCNF_FLUSHNOWAIT = 0x3000

_shell_notifications_disabled = False


def disable_shell_notifications() -> None:
    """Keep tests from notifying the real desktop."""
    global _shell_notifications_disabled
    _shell_notifications_disabled = True


def _send_shell_notifications(events) -> None:
    try:
        if not IS_WIN or not sys.platform.startswith("win"):
            return
        if _shell_notifications_disabled or os.environ.get("DESKICONBOX_SHELL_NOTIFY") == "0":
            return
        if "--selftest" in sys.argv:
            return
        if sys.argv and os.path.basename(sys.argv[0]).lower() in ("smoke_test.py", "drop_test.py"):
            return
        import ctypes
        fn = ctypes.WinDLL("shell32").SHChangeNotify
        fn.argtypes = [ctypes.c_int32, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p]
        fn.restype = None
    except Exception:
        return
    for event, kind, first, second in events:
        try:
            fn(event, kind | SHCNF_FLUSHNOWAIT, first, second)
        except Exception:
            pass


def _abs(path) -> str:
    return os.path.normpath(os.path.abspath(os.fspath(path)))


def notify_move(old, new, public_desktop=None) -> None:
    """Tell Windows Explorer that a file or folder moved. Never raises."""
    try:
        old, new = _abs(old), _abs(new)
        events = [(SHCNE_RENAMEITEM, SHCNF_PATHW, old, new)]
        try:
            is_dir = os.path.isdir(new) and not os.path.islink(new)
        except Exception:
            is_dir = False
        if is_dir:
            events.append((SHCNE_RENAMEFOLDER, SHCNF_PATHW, old, new))
        old_dir, new_dir = os.path.dirname(old), os.path.dirname(new)
        if os.path.normcase(old_dir) != os.path.normcase(new_dir):
            events.append((SHCNE_DELETE, SHCNF_PATHW, old, None))
            events.append((SHCNE_CREATE, SHCNF_PATHW, new, None))
            if is_dir:
                events.append((SHCNE_RMDIR, SHCNF_PATHW, old, None))
                events.append((SHCNE_MKDIR, SHCNF_PATHW, new, None))
        folders = [old_dir, new_dir]
        if public_desktop:
            public_desktop = _abs(public_desktop)
            if os.path.normcase(public_desktop) in (os.path.normcase(old_dir), os.path.normcase(new_dir)):
                folders.append(public_desktop)
        seen = set()
        for folder in folders:
            key = os.path.normcase(folder)
            if key not in seen:
                seen.add(key)
                events.append((SHCNE_UPDATEDIR, SHCNF_PATHW, folder, None))
        _send_shell_notifications(events)
    except Exception:
        pass


def notify_refresh(folders=(), associations=False) -> None:
    """Ask Windows Explorer to refresh folders, optionally with a global refresh. Never raises."""
    try:
        events = []
        seen = set()
        for folder in folders:
            if folder:
                folder = _abs(folder)
                key = os.path.normcase(folder)
                if key not in seen:
                    seen.add(key)
                    events.append((SHCNE_UPDATEDIR, SHCNF_PATHW, folder, None))
        if associations:
            events.append((SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None))
        _send_shell_notifications(events)
    except Exception:
        pass


_drag_user32 = None


def _get_drag_user32():
    global _drag_user32
    if _drag_user32 is None:
        import ctypes
        from ctypes import wintypes
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        u.GetCursorPos.restype = wintypes.BOOL
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetAncestor.restype = wintypes.HWND
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.restype = ctypes.c_int
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        _drag_user32 = u
    return _drag_user32


def cursor_window_kind():
    """Classify the topmost window under the cursor: desktop, own, or other."""
    if not IS_WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        u = _get_drag_user32()
        pt = wintypes.POINT()
        if not u.GetCursorPos(ctypes.byref(pt)):
            return None
        hwnd = u.WindowFromPoint(pt)
        for _ in range(30):
            if not hwnd:
                break
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                return "own"
            buf = ctypes.create_unicode_buffer(256)
            u.GetClassNameW(hwnd, buf, len(buf))
            cls = buf.value
            if cls in ("Progman", "WorkerW"):
                return "desktop"
            if cls in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "CabinetWClass", "ExploreWClass"):
                return "other"
            parent = u.GetAncestor(hwnd, 1)  # GA_PARENT
            if parent == hwnd:
                break
            hwnd = parent
        return "other"
    except Exception:
        return None


def escape_pressed():
    if not IS_WIN:
        return False
    try:
        return bool(_get_drag_user32().GetAsyncKeyState(0x1B) & 0x8000)
    except Exception:
        return False


def open_path(path: str) -> None:
    if IS_WIN:
        os.startfile(path)  # noqa: Windows only
    else:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def show_in_explorer(path: str) -> None:
    path = os.path.normpath(path)
    if IS_WIN:
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        open_path(os.path.dirname(path))


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _launch_command() -> str:
    if is_frozen():  # PyInstaller exe: start the exe itself
        return f'"{Path(sys.executable).resolve()}"'
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.exists():
        exe = pyw
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{exe}" "{main_py}"'


def _run_value(name: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, name)
            return val
    except OSError:
        return None


def autostart_enabled() -> bool:
    if not IS_WIN:
        return False
    return _run_value(RUN_NAME) is not None


def set_autostart(enable: bool) -> None:
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enable:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def pin_to_desktop(hwnd: int, enable: bool) -> bool:
    """EXPERIMENTAL: make the window a child of the desktop (Progman),
    so it remains visible with Win+D / 'Show desktop'. Returns True on success."""
    if not IS_WIN:
        return False
    import ctypes
    user32 = ctypes.windll.user32
    if enable:
        progman = user32.FindWindowW("Progman", None)
        if not progman:
            return False
        user32.SetParent(int(hwnd), progman)
    else:
        user32.SetParent(int(hwnd), 0)
    return True


def is_elevated() -> bool:
    """True if the process runs as administrator (UIPI then blocks drops from File Explorer)."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
