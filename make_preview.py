"""Saves a preview image of box labels: docs/preview_labels.png"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tmp = Path(tempfile.mkdtemp(prefix="deskiconbox_preview_"))
os.environ["DESKICONBOX_CONFIG"] = str(tmp / "deskiconbox.json")

from PySide6.QtCore import QPoint, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from deskiconbox.app import BoxManager  # noqa: E402
from deskiconbox.box import DEFAULT_LABEL_PT  # noqa: E402

OUT = Path(__file__).resolve().parent / "docs" / "preview_labels.png"


def touch(name: str) -> str:
    p = tmp / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x", encoding="utf-8")
    return str(p)


def main() -> int:
    app = QApplication(sys.argv[:1])
    mgr = BoxManager(app)
    b = mgr.boxes[0]
    b.set_title("Documents")
    b.data["color"] = "#1a2a3a"
    b.data["opacity"] = 200
    b.set_label_font_size(DEFAULT_LABEL_PT)
    names = [
        "A very long document name that should wrap neatly.docx",
        "Shortcut to Microsoft Word.lnk",
        "notes.url",
        "Short.pdf",
        "Project plan 2026 – final version.rtf",
        "image.png",
    ]
    b.add_paths([touch(n) for n in names])
    b.setGeometry(0, 0, 460, 300)
    b.show()
    app.processEvents()

    f2_data_applied = False
    # Second box in a lighter color, on the right
    b2 = mgr.new_box(title="Light box")
    b2.data["color"] = "#c8d4e0"
    b2.data["opacity"] = 210
    b2.add_paths([touch("Another long name for the light background.lnk"), touch("readme.txt")])
    b2.setGeometry(0, 0, 280, 220)
    b2.show()
    app.processEvents()

    pad = 24
    canvas = QPixmap(b.width() + b2.width() + pad * 3, max(b.height(), b2.height()) + pad * 2)
    canvas.fill(QColor("#2f6b4f"))  # desktop green, to show the contrast
    p = QPainter(canvas)
    b.render(p, QPoint(pad, pad))
    b2.render(p, QPoint(pad * 2 + b.width(), pad))
    p.end()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    ok = canvas.save(str(OUT), "PNG")
    print(OUT, "OK" if ok else "FAILED", canvas.width(), "x", canvas.height())
    for w in mgr.boxes:
        w.close()
    if mgr.tray:
        mgr.tray.hide()
    app.quit()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
