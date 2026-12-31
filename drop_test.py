"""Headless drag-and-drop test: simulates dropping file URLs (as from File Explorer or the desktop)."""
import os
import sys
import tempfile
import warnings
from pathlib import Path

warnings.simplefilter("ignore", DeprecationWarning)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = Path(tempfile.mkdtemp(prefix="deskiconbox_drop_"))
os.environ["DESKICONBOX_CONFIG"] = str(tmp / "deskiconbox.json")
os.environ["DESKICONBOX_REPAIR"] = "0"  # no automatic search in the test boxes

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskiconbox.app import BoxManager  # noqa: E402
from deskiconbox.log import setup as setup_log  # noqa: E402

setup_log()
app = QApplication(sys.argv)
mgr = BoxManager(app)
b = mgr.boxes[0]
files = []
for n in ("a.txt", "b.lnk", "c.txt"):
    p = tmp / n
    p.write_text("x", encoding="utf-8")
    files.append(str(p))


def drag_drop(target, md, actions, proposed_only_move=False):
    pos = QPoint(60, 60)
    enter = QDragEnterEvent(pos, actions, md, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, enter)
    move = QDragMoveEvent(pos, actions, md, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, move)
    drop = QDropEvent(QPointF(pos), actions, md, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(target, drop)
    return enter.isAccepted(), move.isAccepted(), drop.isAccepted(), drop.dropAction()


def urls(*paths):
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(p) for p in paths])
    return md


ALL = Qt.CopyAction | Qt.MoveAction | Qt.LinkAction
# 1) File Explorer-style drop on the icon list viewport
assert b.list.viewport().acceptDrops(), "viewport does not accept drops"
r = drag_drop(b.list.viewport(), urls(files[0]), ALL)
print("viewport drop:", r, "count", b.list.count())
assert r[0] and r[1] and r[2] and b.list.count() == 1
assert r[3] in (Qt.CopyAction, Qt.LinkAction), "must never end as Move"
# 2) source offering ONLY Move is rejected (protects the actual file)
r = drag_drop(b.list.viewport(), urls(files[1]), Qt.MoveAction)
print("move-only drag:", r, "count", b.list.count())
assert not r[0] and b.list.count() == 1
# 2b) Copy|Move with Move as the proposed action (desktop -> same drive) becomes Copy
r = drag_drop(b.list.viewport(), urls(files[1]), Qt.CopyAction | Qt.MoveAction)
print("copy|move drop:", r, "count", b.list.count())
assert r[2] and b.list.count() == 2 and r[3] == Qt.CopyAction
# 3) drop on the title bar of a collapsed box
b.set_rolled(True)
r = drag_drop(b, urls(files[2]), ALL)
print("titlebar drop:", r, "count", b.list.count(), "rolled", b.rolled)
assert r[2] and b.list.count() == 3 and not b.rolled
# 4) duplicates are ignored
drag_drop(b.list.viewport(), urls(files[0]), ALL)
assert b.list.count() == 3
# 5) non-file data is rejected
md = QMimeData()
md.setText("plain text")
r = drag_drop(b.list.viewport(), md, ALL)
assert not r[0]
mgr.save_now()
print("DROP TEST OK")
app.quit()
