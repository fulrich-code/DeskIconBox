"""The box window and the icon list inside it."""
import itertools
import json
import os
from pathlib import Path

from PySide6.QtCore import QFileInfo, QMimeData, QPoint, QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QColorDialog, QFileDialog, QFileIconProvider,
    QInputDialog, QLayout, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout, QWidget,
)

from . import winutil
from .log import log

MIME = "application/x-deskiconbox-items"
TITLE_H = 28
EDGE = 6
MIN_W, MIN_H = 140, 90
LEFT, RIGHT, TOP, BOTTOM = 1, 2, 4, 8

_icon_provider = None
ICON_WARNING_ROLE = 256 + 1
ICON_RETRY_ROLE = 256 + 2
ICON_RETRY_MS = (500, 1000, 1500)  # approximately 3 seconds in total
_retry_tokens = itertools.count(1)


def _path_exists(path: str) -> bool:
    # Use the same check as the tooltip and repair logic. Qt follows .lnk shortcuts and
    # returns False for valid shortcuts that point to an app (e.g. Discord),
    # or whose target is temporarily unavailable, even though the shortcut itself exists.
    try:
        return bool(path) and os.path.exists(path)
    except (OSError, ValueError):
        return False


def _warning_icon():
    return QApplication.style().standardIcon(QStyle.SP_MessageBoxWarning)


def _load_icon(path: str):
    """(icon, successfully loaded). No icons are cached, especially not the warning icon."""
    global _icon_provider
    if not _path_exists(path):
        return _warning_icon(), False
    p = os.path.normpath(path)
    if _icon_provider is None:
        _icon_provider = QFileIconProvider()
    try:
        from .winicon import large_icon
        big = large_icon(p)
        if big is not None and not big.isNull():
            return big, True
    except Exception:
        pass
    try:
        fi = QFileInfo(p)
        icon = _icon_provider.icon(fi)
        if icon is not None and not icon.isNull():
            return icon, True
    except Exception:
        pass
    return _warning_icon(), False


def icon_for(path: str):
    return _load_icon(path)[0]


def _is_warning(icon) -> bool:
    if icon is None or icon.isNull():
        return True
    warning = _warning_icon()
    if icon.cacheKey() == warning.cacheKey():
        return True
    a = icon.pixmap(32, 32)
    b = warning.pixmap(32, 32)
    return not a.isNull() and not b.isNull() and a.toImage() == b.toImage()


DEFAULT_LABEL_PT = 9
LABEL_SIZES = (("Normal", 9), ("Large", 11), ("Extra large", 13))
SHORTCUT_EXTS = {".lnk", ".url"}


def display_name(path: str) -> str:
    """Displayed name: shortcuts (.lnk/.url) are shown without their extension."""
    p = Path(path)
    if p.suffix.lower() in SHORTCUT_EXTS:
        return p.stem
    return p.name or str(p)


def item_tooltip(path: str, label=None) -> str:
    if not os.path.exists(path):
        return f"This file no longer exists:\n{path}\nRight-click → Find file…"
    name = label or display_name(path)
    return name if name == path else f"{name}\n{path}"


def label_font(pt=None) -> QFont:
    f = QFont()
    f.setPointSize(int(pt or DEFAULT_LABEL_PT))
    return f


def cell_size(icon_size: int, font: QFont | None = None) -> QSize:
    """Compact grid cell: icon plus space for two short lines of text."""
    font = font or label_font()
    fm = QFontMetrics(font)
    w = max(int(icon_size) + 36, 76)
    h = int(icon_size) + 10 + fm.lineSpacing() * 2 + 2
    return QSize(w, h)


def wrap_two_lines(text: str, fm: QFontMetrics, width: int) -> list[str]:
    """Wrap to at most 2 lines; truncate the last line with an ellipsis if the name is too long."""
    width = max(8, int(width))
    text = text.replace("\n", " ").strip() or text
    if fm.horizontalAdvance(text) <= width:
        return [text]

    def longest_prefix(s: str, w: int) -> int:
        if not s:
            return 0
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if fm.horizontalAdvance(s[:mid]) <= w:
                lo = mid
            else:
                hi = mid - 1
        if lo <= 0:
            return 1
        for i in range(lo, max(0, lo // 2), -1):
            if s[i - 1] in " -_./\\":
                return i
        return lo

    n = longest_prefix(text, width)
    first = text[:n].rstrip()
    rest = text[n:].lstrip()
    if not first:
        first = fm.elidedText(text, Qt.ElideRight, width)
        return [first]
    if not rest:
        return [first]
    return [first, fm.elidedText(rest, Qt.ElideRight, width)]


def draw_outlined_text(painter: QPainter, rect: QRect, text: str, font: QFont):
    """White text with a dark outline/shadow so it is readable on any background."""
    fm = QFontMetrics(font)
    lines = wrap_two_lines(text, fm, rect.width())
    painter.setFont(font)
    lh = fm.lineSpacing()
    total = lh * len(lines)
    y = rect.top() + max(0, (rect.height() - total) // 2)
    offsets = ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1))
    for line in lines:
        r = QRect(rect.left(), y, rect.width(), lh)
        painter.setPen(QColor(0, 0, 0, 210))
        for dx, dy in offsets:
            painter.drawText(r.translated(dx, dy), Qt.AlignHCenter | Qt.AlignVCenter, line)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(r, Qt.AlignHCenter | Qt.AlignVCenter, line)
        y += lh


class IconLabelDelegate(QStyledItemDelegate):
    """Draws the icon and up to two lines of white text with a dark outline."""

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)
        rect = opt.rect.adjusted(2, 2, -2, -2)
        if opt.state & QStyle.State_Selected:
            painter.setBrush(QColor(120, 170, 255, 90))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect, 4, 4)
        elif opt.state & QStyle.State_MouseOver:
            painter.setBrush(QColor(255, 255, 255, 35))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(rect, 4, 4)

        view = self.parent()
        isize = view.iconSize() if view is not None else QSize(40, 40)
        font = view.font() if view is not None else label_font()
        icon = index.data(Qt.DecorationRole)
        text = index.data(Qt.DisplayRole) or ""

        iy = rect.top() + 3
        from PySide6.QtGui import QIcon as _QIcon
        if isinstance(icon, _QIcon) and not icon.isNull():
            mode = _QIcon.Normal
            if not (opt.state & QStyle.State_Enabled):
                mode = _QIcon.Disabled
            pix = icon.pixmap(isize, mode)
            if not pix.isNull() and (pix.width() < isize.width() or pix.height() < isize.height()):
                pix = pix.scaled(isize, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if not pix.isNull():
                ix = rect.center().x() - pix.width() // 2
                painter.drawPixmap(ix, iy, pix)
                iy += pix.height() + 3
        text_rect = QRect(rect.left() + 2, iy, rect.width() - 4, max(8, rect.bottom() - iy))
        draw_outlined_text(painter, text_rect, str(text), font)
        painter.restore()

    def sizeHint(self, option, index):
        view = self.parent()
        if view is not None:
            return view.gridSize()
        return cell_size(40)


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


class ItemRenameEdit(QLineEdit):
    """Inline editor for an item label."""

    def __init__(self, view, path, text):
        super().__init__(text, view.viewport())
        self.view = view
        self.path = path
        self.done = False
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet(
            "QLineEdit{background:#202020;color:white;border:1px solid #6ea8ff;"
            "border-radius:3px;padding:1px;selection-background-color:#3d7edb;selection-color:white;}")

    def finish(self, commit):
        if self.done:
            return
        self.done = True
        text = self.text()
        if self.view._item_editor is self:
            self.view._item_editor = None
        self.hide()
        self.deleteLater()
        self.view.setFocus()
        if commit:
            self.view.commit_rename(self.path, text)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            e.accept()
            self.finish(True)
            return
        if e.key() == Qt.Key_Escape:
            e.accept()
            self.finish(False)
            return
        if e.key() == Qt.Key_F2:
            e.accept()
            return
        super().keyPressEvent(e)

    def event(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.ShortcutOverride and e.key() in (
                Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape, Qt.Key_Delete, Qt.Key_F2):
            e.accept()
            return True
        return super().event(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if not self.done and e.reason() != Qt.PopupFocusReason:
            self.finish(True)


class BoxList(QListWidget):
    """Icon view with drag and drop from File Explorer and between boxes."""

    def __init__(self, box: "BoxWindow"):
        super().__init__(box)
        self.box = box
        self._item_editor = None
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setWrapping(True)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setFrameShape(QListWidget.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.ElideRight)
        self.viewport().setAutoFillBackground(False)
        # IMPORTANT: setMovement(Static) disables drops on the viewport - enable them again
        self.viewport().setAcceptDrops(True)
        self.setStyleSheet(
            "QListWidget{background:transparent;border:none;color:white;outline:none;}"
            "QListWidget::item{color:white;border-radius:4px;padding:2px;}"
            "QListWidget::item:hover{background:rgba(255,255,255,35);}"
            "QListWidget::item:selected{background:rgba(120,170,255,90);color:white;}"
            "QScrollBar:vertical{background:transparent;width:8px;}"
            "QScrollBar::handle:vertical{background:rgba(255,255,255,70);border-radius:4px;min-height:20px;}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}"
        )
        self.setItemDelegate(IconLabelDelegate(self))
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.verticalScrollBar().valueChanged.connect(self._finish_item_editor)
        self.itemDoubleClicked.connect(self.open_item)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.apply_label_style()

    def apply_label_style(self):
        pt = self.box.data.get("label_pt", DEFAULT_LABEL_PT)
        self.setFont(label_font(pt))
        size = int(self.box.data.get("icon_size", 40))
        self.setIconSize(QSize(size, size))
        self.setGridSize(cell_size(size, self.font()))
        self.viewport().update()

    def apply_icon_size(self, size: int):
        self.box.data["icon_size"] = size
        self.apply_label_style()

    # ---- items -------------------------------------------------------
    def paths(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def make_item(self, path: str) -> QListWidgetItem:
        icon, ok = _load_icon(path)
        label = self.label_for(path)
        it = QListWidgetItem(icon, label)
        it.setData(Qt.UserRole, path)
        it.setData(ICON_WARNING_ROLE, not ok)
        it.setToolTip(item_tooltip(path, label))
        it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
        return it

    def open_item(self, item):
        path = item.data(Qt.UserRole)
        if not os.path.exists(path):
            # First try to find the file again (e.g. a shortcut recreated by an update)
            new = self.box.manager.repair_one(self.box, path)
            if new:
                path = new
                item = self._item_for(new) or item
            else:
                self.missing_item_dialog(item)
                return
        self.update_stale_icon(item)
        try:
            winutil.open_path(path)
        except OSError as e:
            QMessageBox.warning(None, "DeskIconBox", f"Could not open:\n{path}\n\n{e}")

    def _item_for(self, path):
        for i in range(self.count()):
            if norm(self.item(i).data(Qt.UserRole)) == norm(path):
                return self.item(i)
        return None

    def refresh_item(self, item):
        path = item.data(Qt.UserRole)
        icon, ok = _load_icon(path)
        item.setData(ICON_RETRY_ROLE, None)
        item.setData(ICON_WARNING_ROLE, not ok)
        item.setIcon(icon)
        label = self.label_for(path)
        item.setText(label)
        item.setToolTip(item_tooltip(path, label))
        self.viewport().update()

    def icon_failed(self, item) -> bool:
        if item.data(ICON_RETRY_ROLE):
            return False
        return bool(item.data(ICON_WARNING_ROLE)) or _is_warning(item.icon())

    def update_stale_icon(self, item):
        """Update the display if the file has disappeared or reappeared."""
        path = item.data(Qt.UserRole)
        exists = _path_exists(path)
        if item.data(ICON_RETRY_ROLE):
            # Wait to show the warning until the short post-drop retries are finished
            if exists:
                _, ok = _load_icon(path)
                if ok:
                    self.refresh_item(item)
            return
        failed = self.icon_failed(item)
        warning_tip = "This file no longer exists" in (item.toolTip() or "")
        if exists:
            if failed or warning_tip:
                self.refresh_item(item)
        elif not failed or not warning_tip:
            self.refresh_item(item)

    def start_icon_retry(self, item):
        """Try loading the icon a few times after a drop before showing the warning."""
        path = item.data(Qt.UserRole)
        if not self.icon_failed(item):
            return
        token = str(next(_retry_tokens))
        item.setData(ICON_RETRY_ROLE, token)
        item.setData(ICON_WARNING_ROLE, False)
        item.setIcon(QApplication.style().standardIcon(QStyle.SP_FileIcon))
        name = self.label_for(path)
        item.setToolTip(name if name == path else f"{name}\n{path}")
        self._schedule_icon_retry(token, 0)

    def _schedule_icon_retry(self, token: str, index: int):
        def attempt():
            import shiboken6
            if not shiboken6.isValid(self):
                return
            # Find the item again: it may have been removed, moved, or replaced
            for i in range(self.count()):
                it = self.item(i)
                if it.data(ICON_RETRY_ROLE) == token:
                    path = it.data(Qt.UserRole)
                    _, ok = _load_icon(path)
                    if ok or index + 1 >= len(ICON_RETRY_MS):
                        self.refresh_item(it)
                    else:
                        self._schedule_icon_retry(token, index + 1)
                    return

        QTimer.singleShot(ICON_RETRY_MS[index], attempt)

    def replace_path(self, old: str, new: str) -> bool:
        """Replace an item's path while keeping its position."""
        item = self._item_for(old)
        if item is None:
            return False
        new = os.path.normpath(new)
        other = self._item_for(new)
        if other is not None and other is not item:
            return False
        from . import rename
        rename.relocate(self.box.manager, item.data(Qt.UserRole), new, box=self.box)
        item.setData(Qt.UserRole, new)
        self.refresh_item(item)
        self.box.changed()
        return True

    def missing_item_dialog(self, item):
        path = item.data(Qt.UserRole)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("DeskIconBox")
        box.setText("This file no longer exists:")
        box.setInformativeText(f"{path}\n\nDo you want to locate the file elsewhere or remove it from the box?\n"
                               "(The actual file will not be deleted.)")
        find_btn = box.addButton("Find file…", QMessageBox.AcceptRole)
        remove_btn = box.addButton("Remove from box", QMessageBox.DestructiveRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is find_btn:
            self.find_file_for(item)
        elif clicked is remove_btn:
            self.remove_item(item)

    def find_file_for(self, item):
        """'Find file…': let the user select the file's new location."""
        path = item.data(Qt.UserRole)
        start = os.path.dirname(path)
        if not start or not os.path.isdir(start):
            from . import repair
            roots = repair.default_roots()
            start = str(roots[0][0]) if roots else os.path.expanduser("~")
        chosen, _ = QFileDialog.getOpenFileName(
            None, f"Find file: {display_name(path)}", os.path.join(start, os.path.basename(path)))
        if chosen:
            manager = self.box.manager
            if getattr(manager, "storage", None):
                changed = manager.apply_replacement(self.box, path, os.path.normpath(chosen))
            else:
                changed = self.replace_path(path, chosen)
            if changed:
                log.info("Manually located %s -> %s", path, os.path.normpath(chosen))
            else:
                QMessageBox.information(None, "DeskIconBox", "The file is already in the box.")

    def remove_item(self, item) -> bool:
        path = item.data(Qt.UserRole)
        manager = self.box.manager
        storing = bool(getattr(manager, "storage", None))
        if storing and not manager.restore_item(path):
            return False
        row = self.row(item)
        if row >= 0:
            self.takeItem(row)
        self.box.changed()
        if storing:
            manager.save_now()
        return True

    def remove_selected(self):
        for it in self.selectedItems():
            self.remove_item(it)
        self.box.changed()

    def label_for(self, path: str) -> str:
        from . import rename
        return rename.get_alias(self.box, path) or display_name(path)

    def selected_for_rename(self):
        current = self.currentItem()
        if current is not None and current.isSelected():
            return current
        selected = sorted(self.selectedItems(), key=self.row)
        return selected[0] if selected else None

    def edit_item_name(self, item):
        if item is None:
            return
        path = item.data(Qt.UserRole)
        self.edit_path_name(path)

    def edit_path_name(self, path, text=None):
        from . import rename
        if self._item_editor is not None:
            self._item_editor.finish(True)
        item = self._item_for(path)
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if self.box.rolled:
            self.box.set_rolled(False)
        self.scrollToItem(item)
        self.clearSelection()
        item.setSelected(True)
        self.setCurrentItem(item)
        item.setSelected(True)

        initial, selected = rename.editor_text(self.box, path)
        if text is not None:
            initial = text
            selected = len(text)
        editor = ItemRenameEdit(self, path, initial)
        if rename.is_stored(self.box.manager, path):
            _, ext = rename.split_name(path)
            if ext:
                editor.setToolTip(f"The file extension ({ext}) will be kept.")
        else:
            editor.setToolTip("Only the name shown in this box changes. Clear the name to restore the original.")

        rect = self.visualItemRect(item)
        vp = self.viewport()
        if not rect.isValid() or vp.width() < 40:
            editor.done = True
            editor.deleteLater()
            value, ok = QInputDialog.getText(self.box, "Rename", "Name:", text=initial)
            if ok:
                self.commit_rename(path, value)
            return

        width = min(max(rect.width(), 150), vp.width())
        height = max(24, editor.sizeHint().height())
        x = max(0, min(rect.center().x() - width // 2, vp.width() - width))
        y = rect.top() + self.iconSize().height() + 5
        y = max(0, min(y, vp.height() - height))
        editor.setGeometry(x, y, width, height)
        self._item_editor = editor
        editor.show()
        editor.raise_()
        self.box.activateWindow()
        editor.setFocus(Qt.OtherFocusReason)
        editor.setSelection(0, len(initial[:selected].encode("utf-16-le")) // 2)

    def commit_rename(self, path, text):
        from . import rename
        try:
            rename.rename_item(self.box, path, text)
            return True
        except rename.RenameError as exc:
            QMessageBox.warning(self.box, "Rename", str(exc))
            if self._item_for(path) is not None and self.isVisible():
                def reopen():
                    import shiboken6
                    if shiboken6.isValid(self) and self._item_editor is None and self._item_for(path) is not None:
                        self.edit_path_name(path, text=text)
                QTimer.singleShot(0, reopen)
            return False

    def start_selected_rename(self):
        item = self.selected_for_rename()
        if item is not None:
            self.edit_item_name(item)

    def _finish_item_editor(self, *_):
        if self._item_editor is not None:
            self._item_editor.finish(True)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_F2 and not (e.modifiers() & ~Qt.KeypadModifier):
            e.accept()
            self.start_selected_rename()
            return
        elif e.key() == Qt.Key_Delete:
            self.remove_selected()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            for it in self.selectedItems():
                self.open_item(it)
        else:
            super().keyPressEvent(e)

    def _context_menu(self, pos):
        menu = QMenu(self)
        item = self.itemAt(pos)
        if item is not None:
            if not item.isSelected():
                self.clearSelection()
                item.setSelected(True)
            menu.addAction("Open", lambda: [self.open_item(i) for i in self.selectedItems()])
            menu.addAction("Open file location", lambda: winutil.show_in_explorer(item.data(Qt.UserRole)))
            from . import rename
            rename_path = item.data(Qt.UserRole)
            menu.addAction("Rename"+chr(9)+"F2", lambda p=rename_path: QTimer.singleShot(0, lambda: self.edit_path_name(p)))
            if rename.get_alias(self.box, rename_path):
                menu.addAction("Reset to original name", lambda p=rename_path: self.commit_rename(p, ""))
            if not os.path.exists(item.data(Qt.UserRole)):
                menu.addAction("Find file…", lambda it=item: self.find_file_for(it))
            st = getattr(self.box.manager, "storage", None)
            if st and any(st.is_stored(it.data(Qt.UserRole)) for it in self.selectedItems()):
                remove_text = "Remove from box (put back on desktop)"
            else:
                remove_text = "Remove from box (file is not deleted)"
            menu.addAction(remove_text, self.remove_selected)
            menu.addSeparator()
        self.box.build_menu(menu)
        menu.exec(self.viewport().mapToGlobal(pos))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(self.viewport().rect(), Qt.AlignCenter | Qt.TextWordWrap,
                       "Drag files, folders, or shortcuts here")

    # ---- drag & drop ---------------------------------------------------
    def mimeTypes(self):
        return ["text/uri-list", MIME]

    def mimeData(self, items):
        md = QMimeData()
        paths = [it.data(Qt.UserRole) for it in items]
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        md.setData(MIME, json.dumps({"box": self.box.box_id, "paths": paths}).encode("utf-8"))
        return md

    def supportedDropActions(self):
        return Qt.CopyAction | Qt.MoveAction | Qt.LinkAction

    def startDrag(self, actions):
        self._finish_item_editor()
        items = self.selectedItems()
        if not items:
            return
        items = sorted(items, key=self.row)
        paths = [it.data(Qt.UserRole) for it in items]
        manager = self.box.manager
        drag = QDrag(self)
        md = self.mimeData(items)
        if not manager.storage or not winutil.IS_WIN:
            drag.setMimeData(md)
            drag.setPixmap(items[0].icon().pixmap(self.iconSize()))
            # Copy/link only for external drops, so File Explorer never MOVES the user's actual file
            drag.exec(Qt.CopyAction | Qt.LinkAction, Qt.CopyAction)
            return

        from . import dragout
        before = dragout.snapshot(manager.storage)
        state = {"canceled": False, "active": True}
        md = dragout.DragMimeData(md, manager, state)
        drag.setMimeData(md)
        drag.setPixmap(items[0].icon().pixmap(self.iconSize()))

        def poll():
            if winutil.escape_pressed():
                state["canceled"] = True

        timer = QTimer(self)
        timer.setInterval(15)
        timer.timeout.connect(poll)
        manager._drag_out_active = True
        manager._drag_internal = False
        try:
            timer.start()
            # Copy/link only for external drops, so File Explorer never MOVES the user's actual file
            action = drag.exec(Qt.CopyAction | Qt.LinkAction, Qt.CopyAction)
            poll()
            timer.stop()
            state["active"] = False
            dragout.finish_drag(self.box, paths, action, before,
                                canceled=state["canceled"],
                                internal=manager._drag_internal)
        except Exception:
            log.exception("Could not finish dragging items out of the box")
        finally:
            timer.stop()
            timer.deleteLater()
            state["active"] = False
            manager._drag_out_active = False
            manager._drag_internal = False
            if hasattr(manager, "_desktop_timer"):
                manager._desktop_timer.start()

    def dragEnterEvent(self, e):
        self.box.handle_drag(e, "enter(list)")

    def dragMoveEvent(self, e):
        self.box.handle_drag(e, None)

    def dropEvent(self, e):
        target = self.itemAt(e.position().toPoint())
        self.box.handle_drop(e, self.row(target) if target is not None else -1)


class BoxWindow(QWidget):
    """A frameless, translucent window that stays at the bottom of the desktop."""

    def __init__(self, manager, data: dict):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnBottomHint)
        self.manager = manager
        self.data = data
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)  # drop on the title bar/edge or on a collapsed box
        self.setWindowTitle(data["title"])
        self._mode = None
        self._edges = 0
        self._hover = False
        self._rename_edit = None

        self.list = BoxList(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(EDGE, TITLE_H + 2, EDGE, EDGE)
        lay.setSizeConstraint(QLayout.SetNoConstraint)
        lay.addWidget(self.list)
        for p in data.get("items", []):
            self.list.addItem(self.list.make_item(p))

        self.setMinimumSize(MIN_W, TITLE_H)
        h = TITLE_H if data.get("rolled") else data["h"]
        self.setGeometry(data["x"], data["y"], data["w"], h)
        if data.get("rolled"):
            self.list.hide()
        self._ensure_on_screen()

    # ---- properties ----------------------------------------------------
    @property
    def box_id(self):
        return self.data["id"]

    @property
    def rolled(self):
        return bool(self.data.get("rolled"))

    def changed(self):
        self.manager.schedule_save()

    def sync_data(self) -> dict:
        g = self.geometry()
        self.data.update(x=g.x(), y=g.y(), w=g.width())
        if not self.rolled:
            self.data["h"] = g.height()
        self.data["items"] = self.list.paths()
        from . import rename
        rename.prune(self)
        return self.data

    def _ensure_on_screen(self):
        g = self.geometry()
        for s in QApplication.screens():
            if s.availableGeometry().intersects(g):
                return
        s = QApplication.primaryScreen()
        if s:
            a = s.availableGeometry()
            self.move(a.x() + 60, a.y() + 60)

    # ---- contents -------------------------------------------------------
    def add_paths(self, paths, row=-1, retry_icons=False, store_desktop=False):
        existing = {norm(p) for p in self.list.paths()}
        added = 0
        seen_input = set()
        for p in paths:
            if not p:
                continue
            p = os.path.normpath(p)
            if store_desktop:
                if norm(p) in seen_input:
                    continue
                seen_input.add(norm(p))
            if store_desktop and getattr(self.manager, "storage", None):
                p = self.manager.store_dropped(self, p)
                existing = {norm(x) for x in self.list.paths()}
            if norm(p) in existing:
                # Duplicate drop: do not add a duplicate, but try to reload a missing icon
                old = self.list._item_for(p)
                if old is not None:
                    self.list.update_stale_icon(old)
                continue
            existing.add(norm(p))
            it = self.list.make_item(p)
            if row < 0:
                self.list.addItem(it)
            else:
                self.list.insertItem(row + added, it)
            if retry_icons:
                self.list.start_icon_retry(it)
            added += 1
        if added and self.rolled:
            self.set_rolled(False)
        self.changed()
        if added and store_desktop and getattr(self.manager, "storage", None):
            self.manager.save_now()
        return added

    def remove_paths(self, paths):
        targets = {norm(p) for p in paths}
        for i in reversed(range(self.list.count())):
            if norm(self.list.item(i).data(Qt.UserRole)) in targets:
                self.list.takeItem(i)
        self.changed()

    def reorder(self, paths, row):
        current = self.list.paths()
        selected = {norm(p) for p in paths if p}
        moving = [p for p in current if norm(p) in selected]
        rest = [p for p in current if norm(p) not in selected]
        if row < 0 or row >= len(current):
            insert_at = len(rest)
        else:
            target = current[row]
            insert_at = rest.index(target) if target in rest else len(rest)
        new = rest[:insert_at] + moving + rest[insert_at:]
        self._set_items(new)

    def _set_items(self, paths):
        self.list._finish_item_editor()
        self.list.clear()
        for p in paths:
            self.list.addItem(self.list.make_item(p))
        self.changed()

    def sort_items(self, key):
        paths = self.list.paths()
        if key == "type":
            paths.sort(key=lambda p: (not os.path.isdir(p), Path(p).suffix.lower(), self.list.label_for(p).lower()))
        else:
            paths.sort(key=lambda p: self.list.label_for(p).lower())
        self._set_items(paths)

    def add_files_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(None, "Add files to box")
        if files:
            self.add_paths(files)

    def add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(None, "Add folder to box")
        if d:
            self.add_paths([d])

    # ---- drag & drop (shared by window and list) ----------------------
    @staticmethod
    def _accepts(md):
        return md.hasFormat(MIME) or md.hasUrls()

    def handle_drag(self, e, stage):
        md = e.mimeData()
        ok = self._accepts(md)
        if stage:
            log.debug("drag %s box=%r formats=%s proposed=%s possible=%s urls=%d ok=%s",
                      stage, self.data["title"], md.formats(), e.proposedAction(),
                      e.possibleActions(), len(md.urls()), ok)
        if not ok:
            e.ignore()
            return
        # Copy/Link only - never Move, so File Explorer and the desktop do not move the source file
        if e.proposedAction() in (Qt.CopyAction, Qt.LinkAction):
            e.acceptProposedAction()
        elif e.possibleActions() & Qt.CopyAction:
            e.setDropAction(Qt.CopyAction)
            e.accept()
        elif e.possibleActions() & Qt.LinkAction:
            e.setDropAction(Qt.LinkAction)
            e.accept()
        else:
            # The source only offers Move. Reject it, otherwise the source could delete the actual file.
            if stage:
                log.warning("drag rejected: source only offers Move (%s)", e.possibleActions())
            e.ignore()

    def dragEnterEvent(self, e):
        self.handle_drag(e, "enter(window)")

    def dragMoveEvent(self, e):
        self.handle_drag(e, None)

    def dropEvent(self, e):
        self.handle_drop(e, -1)

    def handle_drop(self, e, row=-1):
        # Always accept as Copy/Link so Explorer never deletes the source itself.
        if e.dropAction() not in (Qt.CopyAction, Qt.LinkAction):
            if e.possibleActions() & Qt.CopyAction:
                e.setDropAction(Qt.CopyAction)
            elif e.possibleActions() & Qt.LinkAction:
                e.setDropAction(Qt.LinkAction)
        e.accept()
        md = e.mimeData()
        try:
            if md.hasFormat(MIME):
                if getattr(self.manager, "_drag_out_active", False):
                    self.manager._drag_internal = True
                info = json.loads(bytes(md.data(MIME)).decode("utf-8"))
                paths = [os.path.normpath(p) for p in info.get("paths", []) if p]
                if info.get("box") == self.box_id:
                    self.reorder(paths, row)
                    added = 0
                elif getattr(self.manager, "storage", None) and self.manager.find(info.get("box")) is not None:
                    added = self.manager.transfer_items(
                        self, self.manager.find(info.get("box")), paths, row,
                        copy=bool(e.modifiers() & Qt.ControlModifier))
                else:
                    added = self.add_paths(paths, row, retry_icons=True)
                    if not (e.modifiers() & Qt.ControlModifier):  # Ctrl = copy instead of move
                        self.manager.remove_paths_from(info.get("box"), paths)
            else:
                urls = md.urls()
                paths = [os.path.normpath(u.toLocalFile()) for u in urls
                         if u.isLocalFile() and u.toLocalFile()]
                skipped = [u.toString() for u in urls if not u.isLocalFile()]
                if skipped:
                    log.warning("drop: ignoring non-local URLs: %s", skipped)
                added = self.add_paths(paths, row, retry_icons=True, store_desktop=True)
            log.info("drop box=%r row=%d paths=%s added=%d", self.data["title"], row, paths, added)
        except Exception:
            log.exception("drop failed")
        # Always Copy/Link: File Explorer must not delete the source file
        if e.dropAction() not in (Qt.CopyAction, Qt.LinkAction):
            if e.possibleActions() & Qt.CopyAction:
                e.setDropAction(Qt.CopyAction)
            elif e.possibleActions() & Qt.LinkAction:
                e.setDropAction(Qt.LinkAction)
        e.accept()

    # ---- actions ----------------------------------------------------
    def set_rolled(self, rolled: bool):
        if rolled == self.rolled:
            return
        if rolled:
            self.list._finish_item_editor()
            self.data["h"] = self.height()
            self.list.hide()
            self.resize(self.width(), TITLE_H)
        else:
            self.list.show()
            self.resize(self.width(), max(self.data.get("h", 240), MIN_H))
        self.data["rolled"] = rolled
        self.update()
        self.changed()

    def toggle_roll(self):
        self.set_rolled(not self.rolled)

    def start_rename(self):
        if self._rename_edit:
            return
        ed = QLineEdit(self.data["title"], self)
        ed.setGeometry(EDGE + 14, 3, self.width() - 2 * EDGE - 28, TITLE_H - 6)
        ed.setStyleSheet("QLineEdit{background:rgba(0,0,0,160);color:white;border:1px solid #6ea8ff;border-radius:3px;}")
        ed.selectAll()
        ed.show()
        ed.setFocus()
        self.activateWindow()
        self._rename_edit = ed

        def finish():
            if self._rename_edit is None:
                return
            text = ed.text().strip()
            if text:
                self.set_title(text)
            self._rename_edit = None
            ed.deleteLater()
        ed.editingFinished.connect(finish)

    def set_title(self, text):
        self.data["title"] = text
        self.setWindowTitle(text)
        self.update()
        self.changed()

    def choose_color(self):
        c = QColorDialog.getColor(QColor(self.data["color"]), None, "Choose box color")
        if c.isValid():
            self.data["color"] = c.name()
            self.update()
            self.changed()

    def choose_opacity(self):
        cur = round(self.data["opacity"] / 255 * 100)
        val, ok = QInputDialog.getInt(None, "Transparency", "Opacity (10-100 %):", cur, 10, 100)
        if ok:
            self.data["opacity"] = int(val / 100 * 255)
            self.update()
            self.changed()

    def set_icon_size(self, size):
        self.data["icon_size"] = size
        self.list.apply_label_style()
        self.changed()

    def set_label_font_size(self, pt: int):
        self.data["label_pt"] = int(pt)
        self.list.apply_label_style()
        self.changed()

    def delete_box(self):
        n = self.list.count()
        msg = f"Delete the box \"{self.data['title']}\"?"
        if n:
            msg += f"\n\nIt contains {n} item(s). Files kept in this box will be put back on the desktop. No files will be deleted." 
        if QMessageBox.question(None, "Delete box", msg) == QMessageBox.Yes:
            self.manager.delete_box(self)

    def build_menu(self, menu: QMenu):
        m = self.manager
        menu.addAction("New box", lambda: m.new_box(near=self))
        menu.addAction("Rename box…", self.start_rename)
        menu.addAction("Expand" if self.rolled else "Collapse", self.toggle_roll)
        add = menu.addMenu("Add")
        add.addAction("Files…", self.add_files_dialog)
        add.addAction("Folder…", self.add_folder_dialog)
        sort = menu.addMenu("Sort")
        sort.addAction("By name", lambda: self.sort_items("name"))
        sort.addAction("By type", lambda: self.sort_items("type"))
        look = menu.addMenu("Appearance")
        look.addAction("Color…", self.choose_color)
        look.addAction("Transparency…", self.choose_opacity)
        sizes = look.addMenu("Icon size")
        for label, s in (("Small", 32), ("Medium", 40), ("Large", 56), ("Extra large", 72)):
            a = sizes.addAction(label, lambda s=s: self.set_icon_size(s))
            a.setCheckable(True)
            a.setChecked(self.data.get("icon_size", 40) == s)
        fonts = look.addMenu("Text size")
        cur_pt = int(self.data.get("label_pt", DEFAULT_LABEL_PT))
        for label, pt in LABEL_SIZES:
            a = fonts.addAction(label, lambda pt=pt: self.set_label_font_size(pt))
            a.setCheckable(True)
            a.setChecked(cur_pt == pt)
        menu.addSeparator()
        menu.addAction("Delete box…", self.delete_box)
        menu.addSeparator()
        m.add_global_actions(menu)

    # ---- painting -------------------------------------------------------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.data["color"])
        alpha = max(20, int(self.data["opacity"]))
        if self._hover:
            alpha = min(255, alpha + 40)
        c.setAlpha(alpha)
        rect = self.rect().adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 8, 8)
        p.fillPath(path, c)
        p.save()
        p.setClipPath(path)
        p.fillRect(QRect(0, 0, self.width(), TITLE_H), QColor(0, 0, 0, 80))
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.drawPath(path)
        # title
        f = QFont(self.font())
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        arrow = "▸" if self.rolled else "▾"
        p.drawText(QRect(EDGE + 2, 0, 14, TITLE_H), Qt.AlignVCenter | Qt.AlignLeft, arrow)
        if self._rename_edit is None:
            avail = self.width() - 2 * EDGE - 36
            text = QFontMetrics(f).elidedText(self.data["title"], Qt.ElideRight, max(10, avail))
            p.drawText(QRect(0, 0, self.width(), TITLE_H), Qt.AlignCenter, text)
        if self.manager.locked:
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(QRect(0, 0, self.width() - EDGE - 2, TITLE_H), Qt.AlignVCenter | Qt.AlignRight, "🔒")

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        if self._mode is None:
            self.unsetCursor()
        self.update()

    # ---- move / resize -------------------------------------------------
    def _edges_at(self, pos: QPoint) -> int:
        if self.manager.locked:
            return 0
        e = 0
        if pos.x() <= EDGE:
            e |= LEFT
        elif pos.x() >= self.width() - EDGE:
            e |= RIGHT
        if not self.rolled:
            if pos.y() <= 3:
                e |= TOP
            elif pos.y() >= self.height() - EDGE:
                e |= BOTTOM
        return e

    @staticmethod
    def _cursor_for(e):
        if e in (LEFT | TOP, RIGHT | BOTTOM):
            return Qt.SizeFDiagCursor
        if e in (RIGHT | TOP, LEFT | BOTTOM):
            return Qt.SizeBDiagCursor
        if e & (LEFT | RIGHT):
            return Qt.SizeHorCursor
        if e & (TOP | BOTTOM):
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return super().mousePressEvent(ev)
        pos = ev.position().toPoint()
        gp = ev.globalPosition().toPoint()
        self._edges = self._edges_at(pos)
        if self._edges:
            self._mode = "resize"
            self._start_geo = self.geometry()
            self._start_pos = gp
        elif pos.y() < TITLE_H and not self.manager.locked:
            self._mode = "move"
            self._offset = gp - self.frameGeometry().topLeft()
        ev.accept()

    def mouseMoveEvent(self, ev):
        gp = ev.globalPosition().toPoint()
        if self._mode == "move":
            self.move(gp - self._offset)
        elif self._mode == "resize":
            g = QRect(self._start_geo)
            d = gp - self._start_pos
            e = self._edges
            if e & LEFT:
                g.setLeft(min(g.left() + d.x(), g.right() - MIN_W))
            if e & RIGHT:
                g.setRight(max(g.right() + d.x(), g.left() + MIN_W))
            if e & TOP:
                g.setTop(min(g.top() + d.y(), g.bottom() - MIN_H))
            if e & BOTTOM:
                g.setBottom(max(g.bottom() + d.y(), g.top() + MIN_H))
            self.setGeometry(g)
        else:
            self.setCursor(self._cursor_for(self._edges_at(ev.position().toPoint())))

    def mouseReleaseEvent(self, ev):
        if self._mode:
            self._mode = None
            if self.manager.snap:
                self.snap_to_grid()
            self.changed()
        ev.accept()

    def mouseDoubleClickEvent(self, ev):
        if ev.position().y() < TITLE_H and ev.button() == Qt.LeftButton:
            self.toggle_roll()

    def contextMenuEvent(self, ev):
        menu = QMenu(self)
        self.build_menu(menu)
        menu.exec(ev.globalPos())

    def snap_to_grid(self):
        gs = max(2, int(self.manager.grid))
        g = self.geometry()

        def r(v):
            return int(round(v / gs) * gs)
        w = max(MIN_W, r(g.width()))
        h = g.height() if self.rolled else max(MIN_H, r(g.height()))
        self.setGeometry(r(g.x()), r(g.y()), w, h)
