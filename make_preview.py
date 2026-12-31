"""Saves preview images: docs/preview_labels.png, or docs/screenshot.png with --readme."""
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


def _sample_icon(kind: str):
    """Draw a generic, colorful icon for the README sample items."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QIcon, QImage, QLinearGradient, QPainterPath, QPen, QPolygonF

    img = QImage(128, 128, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)

    def gradient(top, bottom, y1=8, y2=120):
        g = QLinearGradient(0, y1, 0, y2)
        g.setColorAt(0, QColor(top))
        g.setColorAt(1, QColor(bottom))
        return g

    def tile(top, bottom):
        p.setBrush(QColor(0, 0, 0, 35))
        p.drawRoundedRect(QRectF(12, 15, 104, 104), 24, 24)
        p.setBrush(gradient(top, bottom))
        p.drawRoundedRect(QRectF(12, 10, 104, 104), 24, 24)

    white = QColor("#ffffff")
    if kind == "folder":
        p.setBrush(QColor("#e5a93c"))
        path = QPainterPath()
        path.moveTo(10, 30)
        path.quadTo(10, 22, 20, 22)
        path.lineTo(48, 22)
        path.lineTo(60, 34)
        path.lineTo(108, 34)
        path.quadTo(118, 34, 118, 44)
        path.lineTo(118, 100)
        path.lineTo(10, 100)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(QColor("#fff5d9"))
        p.drawRoundedRect(QRectF(20, 38, 88, 30), 4, 4)
        p.setBrush(gradient("#ffda78", "#f2bb46", 46, 108))
        p.drawRoundedRect(QRectF(10, 46, 108, 62), 9, 9)
    elif kind in ("doc", "sheet", "pdf"):
        colors = {
            "doc": ("#4b91e8", "#2563c4"),
            "sheet": ("#4cba88", "#218a5c"),
            "pdf": ("#f07870", "#d44848"),
        }
        p.setBrush(QColor(0, 0, 0, 35))
        p.drawRoundedRect(QRectF(27, 14, 78, 104), 9, 9)
        p.setBrush(QColor("#f7f8fa"))
        page = QPolygonF([QPointF(26, 10), QPointF(78, 10), QPointF(104, 36),
                          QPointF(104, 114), QPointF(26, 114)])
        p.drawPolygon(page)
        p.setBrush(QColor("#cbd3df"))
        p.drawPolygon(QPolygonF([QPointF(78, 10), QPointF(104, 36), QPointF(78, 36)]))
        p.setBrush(gradient(*colors[kind], 45, 105))
        p.drawRoundedRect(QRectF(18, 52, 68 if kind != "sheet" else 76, 48), 8, 8)
        p.setPen(QPen(white, 5, Qt.SolidLine, Qt.RoundCap))
        if kind == "sheet":
            p.setPen(QPen(white, 4))
            p.drawRect(QRectF(34, 63, 44, 26))
            p.drawLine(QPointF(34, 76), QPointF(78, 76))
            p.drawLine(QPointF(49, 63), QPointF(49, 89))
            p.drawLine(QPointF(64, 63), QPointF(64, 89))
        else:
            p.drawLine(QPointF(32, 68), QPointF(72, 68))
            p.drawLine(QPointF(32, 84), QPointF(60, 84))
        p.setPen(QPen(QColor("#b8c1cf"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(38, 30), QPointF(66, 30))
        p.drawLine(QPointF(38, 41), QPointF(88, 41))
    elif kind == "video":
        tile("#ffad5c", "#ef713b")
        p.setBrush(white)
        p.drawPolygon(QPolygonF([QPointF(50, 36), QPointF(91, 62), QPointF(50, 89)]))
    elif kind == "music":
        tile("#55d6a0", "#1f9e75")
        p.setPen(QPen(white, 7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(49, 82)
        path.lineTo(49, 40)
        path.lineTo(86, 32)
        path.lineTo(86, 73)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(white)
        p.drawEllipse(QRectF(32, 73, 21, 17))
        p.drawEllipse(QRectF(69, 64, 21, 17))
    elif kind == "photo":
        tile("#b794f4", "#805ad5")
        p.setBrush(white)
        p.drawRoundedRect(QRectF(29, 34, 70, 57), 8, 8)
        p.setBrush(QColor("#f6c85f"))
        p.drawEllipse(QRectF(72, 43, 14, 14))
        p.setBrush(QColor("#805ad5"))
        p.drawPolygon(QPolygonF([QPointF(34, 85), QPointF(53, 55), QPointF(68, 73),
                                QPointF(77, 64), QPointF(94, 85)]))
    elif kind == "podcast":
        tile("#f58ba4", "#d94f78")
        p.setBrush(white)
        p.drawRoundedRect(QRectF(51, 28, 26, 44), 13, 13)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(white, 6, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(39, 39, 50, 46), 180 * 16, 180 * 16)
        p.drawLine(QPointF(64, 85), QPointF(64, 96))
        p.drawLine(QPointF(50, 96), QPointF(78, 96))
    elif kind == "film":
        tile("#5d6d8e", "#35415f")
        p.setBrush(QColor("#eef1f7"))
        p.drawRoundedRect(QRectF(29, 53, 70, 39), 6, 6)
        p.setBrush(white)
        p.drawPolygon(QPolygonF([QPointF(29, 43), QPointF(94, 29), QPointF(98, 44), QPointF(32, 55)]))
        p.setPen(QPen(QColor("#35415f"), 6))
        p.drawLine(QPointF(48, 39), QPointF(57, 49))
        p.drawLine(QPointF(70, 34), QPointF(79, 45))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#465474"))
        p.drawPolygon(QPolygonF([QPointF(56, 61), QPointF(76, 73), QPointF(56, 84)]))
    elif kind in ("globe", "browser", "browser2", "mail"):
        palettes = {
            "globe": ("#55b5ef", "#2878d0"),
            "browser": ("#f6c85f", "#e89b32"),
            "browser2": ("#ff9a62", "#e65d48"),
            "mail": ("#6f9df5", "#4b62d6"),
        }
        tile(*palettes[kind])
        if kind == "mail":
            p.setBrush(white)
            p.drawRoundedRect(QRectF(29, 39, 70, 48), 7, 7)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(palettes[kind][1]), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            path = QPainterPath()
            path.moveTo(33, 45)
            path.lineTo(64, 68)
            path.lineTo(95, 45)
            p.drawPath(path)
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(white, 5.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawEllipse(QRectF(33, 31, 62, 62))
            if kind == "browser":
                p.setBrush(white)
                p.drawEllipse(QRectF(51, 49, 26, 26))
            elif kind == "browser2":
                p.drawPolygon(QPolygonF([QPointF(78, 46), QPointF(69, 69),
                                        QPointF(48, 78), QPointF(57, 55)]))
            else:
                p.drawEllipse(QRectF(49, 31, 30, 62))
                p.drawLine(QPointF(34, 62), QPointF(94, 62))
                p.drawArc(QRectF(37, 25, 54, 27), 200 * 16, 140 * 16)
    p.end()
    return QIcon(QPixmap.fromImage(img))


def readme_preview() -> int:
    """Render sample boxes for the README without capturing the real desktop."""
    from PySide6.QtGui import QFont, QFontDatabase, QImage, QLinearGradient, QRadialGradient
    from deskiconbox import box as boxmod
    from deskiconbox import winutil

    winutil.disable_shell_notifications()
    os.environ["DESKICONBOX_REPAIR"] = "0"
    app = QApplication.instance() or QApplication(sys.argv[:1])

    # The offscreen platform may not discover Windows fonts by itself.
    if sys.platform.startswith("win"):
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf"):
            if (fonts / name).exists():
                QFontDatabase.addApplicationFont(str(fonts / name))
        app.setFont(QFont("Segoe UI", 9))

    samples = [
        ("Office", "#1c2738", [
            ("Word", "doc"), ("Excel", "sheet"), ("Projects", "folder"),
            ("Budget", "sheet"), ("Meeting notes", "doc"), ("Report", "pdf"),
        ]),
        ("Media", "#20332f", [
            ("VLC", "video"), ("Music", "music"), ("Photos", "folder"),
            ("Podcasts", "podcast"), ("Movies", "film"), ("Gallery", "photo"),
        ]),
        ("Browsers", "#2b2944", [
            ("Chrome", "browser"), ("Firefox", "browser2"),
            ("Web mail", "mail"), ("Bookmarks", "globe"),
            ("Downloads", "folder"), ("News", "doc"),
        ]),
    ]
    icons = {}
    sample_dir = tmp / "Samples"
    sample_dir.mkdir(parents=True, exist_ok=True)
    boxmod._load_icon = lambda path: (
        (icons[os.path.normcase(os.path.normpath(path))], True)
        if os.path.normcase(os.path.normpath(path)) in icons
        else (boxmod._warning_icon(), False)
    )
    from deskiconbox.app import BoxManager as Manager
    mgr = Manager(app)
    boxes = []
    try:
        for i, (title, color, items) in enumerate(samples):
            b = mgr.boxes[0] if i == 0 else mgr.new_box(title=title)
            b.set_title(title)
            b.data["color"] = color
            b.data["opacity"] = 205
            b.set_icon_size(40)
            b.set_label_font_size(DEFAULT_LABEL_PT)
            paths = []
            for name, kind in items:
                path = str(sample_dir / title / (name if kind == "folder" else name + ".lnk"))
                if kind == "folder":
                    Path(path).mkdir(parents=True, exist_ok=True)
                else:
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
                    Path(path).write_text("sample", encoding="utf-8")
                icons[os.path.normcase(os.path.normpath(path))] = _sample_icon(kind)
                paths.append(path)
            b.add_paths(paths)
            boxes.append(b)

        # Use grid sizes based on the actual label metrics.
        scale = 1.7
        width, height = 1440, 800
        for i, b in enumerate(boxes):
            grid = b.list.gridSize()
            cols, rows = (6, 1) if i == 0 else (3, 2)
            bw = grid.width() * cols + 30
            bh = 28 + grid.height() * rows + 27
            b.resize(bw, bh)
            b._hover = False
            b.show()
        app.processEvents()

        canvas = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(canvas)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        bg = QLinearGradient(0, 0, width, height)
        bg.setColorAt(0, QColor("#b8c9d9"))
        bg.setColorAt(0.48, QColor("#a7b9c5"))
        bg.setColorAt(1, QColor("#8196ad"))
        p.fillRect(canvas.rect(), bg)
        for cx, cy, radius, color in (
            (220, 130, 720, QColor(235, 239, 232, 190)),
            (1280, 180, 680, QColor(180, 177, 211, 150)),
            (850, 850, 760, QColor(95, 139, 157, 150)),
        ):
            glow = QRadialGradient(cx, cy, radius)
            glow.setColorAt(0, color)
            end = QColor(color)
            end.setAlpha(0)
            glow.setColorAt(1, end)
            p.fillRect(canvas.rect(), glow)

        from PySide6.QtCore import QRectF
        gap_x, gap_y = 54, 48

        def layout(sc):
            sizes = [(round(b.width() * sc), round(b.height() * sc)) for b in boxes]
            total_w = max(sizes[0][0], sizes[1][0] + sizes[2][0] + gap_x)
            total_h = sizes[0][1] + gap_y + max(sizes[1][1], sizes[2][1])
            return sizes, total_w, total_h

        sizes, total_w, total_h = layout(scale)
        fit = min(1.0, (width - 140) / total_w, (height - 110) / total_h)
        scale *= fit
        sizes, total_w, total_h = layout(scale)
        left = (width - total_w) // 2
        top = (height - total_h) // 2
        bottom_w = sizes[1][0] + sizes[2][0] + gap_x
        bottom_left = (width - bottom_w) // 2
        placements = [
            ((width - sizes[0][0]) // 2, top),
            (bottom_left, top + sizes[0][1] + gap_y),
            (bottom_left + sizes[1][0] + gap_x, top + sizes[0][1] + gap_y),
        ]

        for b, (x, y), (w, h) in zip(boxes, placements, sizes):
            p.setPen(Qt.NoPen)
            for spread in range(18, 0, -1):
                p.setBrush(QColor(20, 32, 48, 3))
                p.drawRoundedRect(QRectF(x - spread, y - spread + 10,
                                         w + spread * 2, h + spread * 2),
                                  12 + spread, 12 + spread)
            img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            wp = QPainter(img)
            wp.setRenderHint(QPainter.Antialiasing)
            wp.scale(w / b.width(), h / b.height())
            from PySide6.QtWidgets import QWidget
            b.render(wp, QPoint(0, 0))
            wp.end()
            p.drawImage(x, y, img)
        p.end()

        out = Path(__file__).resolve().parent / "docs" / "screenshot.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        ok = canvas.save(str(out), "PNG")
        print(out, "OK" if ok else "FAILED", canvas.width(), "x", canvas.height(),
              out.stat().st_size if out.exists() else 0, "bytes")
        return 0 if ok else 1
    finally:
        mgr._save_timer.stop()
        for w in mgr.boxes:
            w.close()
        if mgr.tray:
            mgr.tray.hide()
        app.quit()


if __name__ == "__main__":
    sys.exit(readme_preview() if "--readme" in sys.argv else main())
