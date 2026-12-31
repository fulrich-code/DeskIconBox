"""Creates deskiconbox.ico from the tray icon (used by build.bat)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskiconbox.app import make_tray_icon  # noqa: E402

app = QApplication(sys.argv[:1])
pm = make_tray_icon().pixmap(256, 256)
ok = pm.toImage().scaled(256, 256).save("deskiconbox.ico", "ICO")
print("deskiconbox.ico", "OK" if ok else "FAILED")
sys.exit(0 if ok else 1)
