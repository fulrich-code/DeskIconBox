"""Headless smoke test: python smoke_test.py  (does not start a visible GUI)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmpdir = Path(tempfile.mkdtemp(prefix="deskiconbox_test_"))
os.environ["DESKICONBOX_CONFIG"] = str(tmpdir / "deskiconbox.json")
os.environ["DESKICONBOX_REPAIR"] = "0"  # no automatic search in the test boxes

from PySide6.QtWidgets import QApplication  # noqa: E402

from deskiconbox import config  # noqa: E402
from deskiconbox.app import BoxManager  # noqa: E402

app = QApplication(sys.argv)
mgr = BoxManager(app)
assert len(mgr.boxes) == 1, "default box is missing"
b = mgr.boxes[0]
sample = tmpdir / "eksempel.txt"
sample.write_text("hej", encoding="utf-8")
assert b.add_paths([str(sample), str(tmpdir), str(sample)]) == 2, "duplicates must be ignored"
b2 = mgr.new_box(near=b)
b2.add_paths([str(sample)])
mgr.remove_paths_from(b2.box_id, [str(sample)])
assert b2.list.count() == 0
b.sort_items("type")
b.set_title("Test box")
b.set_rolled(True)
assert b.height() <= 40 and b.list.isHidden()
b.set_rolled(False)
b.set_rolled(True)
mgr.settings["snap_to_grid"] = True
b2.move(103, 207)
b2.snap_to_grid()
assert b2.x() % 20 == 0 and b2.y() % 20 == 0
mgr.save_now()

cfg = config.load(Path(os.environ["DESKICONBOX_CONFIG"]))
assert len(cfg["boxes"]) == 2
t = next(d for d in cfg["boxes"] if d["title"] == "Test box")
assert t["rolled"] is True and len(t["items"]) == 2
mgr.delete_box(b2)
mgr.save_now()
assert len(config.load(Path(os.environ["DESKICONBOX_CONFIG"]))["boxes"]) == 1

# reload in a new manager
for w in mgr.boxes:
    w.close()
mgr2 = BoxManager(app)
assert mgr2.boxes[0].rolled and mgr2.boxes[0].list.count() == 2
print("SMOKE TEST OK -", os.environ["DESKICONBOX_CONFIG"])
app.quit()
