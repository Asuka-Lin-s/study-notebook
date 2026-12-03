# -*- coding: utf-8 -*-
import time
from pathlib import Path
from PySide6.QtCore import Qt, QRect, QPoint, QPointF, QUrl, Signal
from PySide6.QtGui import (
    QPixmap, QTextCursor, QTextImageFormat, QPainter, QPen, QColor, QPolygon, QWheelEvent
)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QTextEdit,
    QLineEdit, QDialog, QScrollArea, QApplication, QSizePolicy, QLayout
)
from config import ASSETS_DIR, DISPLAY_NAME


class SearchLineEdit(QLineEdit):
    search_next = Signal()
    search_previous = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.search_previous.emit()
            else:
                self.search_next.emit()
            return
        super().keyPressEvent(event)


class ImageViewer(QDialog):
    def __init__(self, pixmap, title="图片查看", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 650)
        self.setMinimumSize(480, 320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setPixmap(pixmap)
        label.setMinimumSize(pixmap.size())
        content_layout.addWidget(label)
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll)


class FoldGutter(QWidget):
    """显示在富文本编辑器左侧的标题折叠三角。"""

    WIDTH = 24

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setFixedWidth(self.WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击三角折叠 / 展开标题内容")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor(251, 251, 251))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(95, 95, 95))

        block = self.editor.document().begin()
        while block.isValid():
            level = self.editor.heading_level(block)
            if level > 0 and block.isVisible():
                rect = self.editor.cursorRect(QTextCursor(block))
                y = rect.center().y()
                if -10 <= y <= self.height() + 10:
                    cx = 12
                    if self.editor.is_heading_folded(block):
                        points = QPolygon([
                            QPoint(cx - 3, y - 5),
                            QPoint(cx - 3, y + 5),
                            QPoint(cx + 4, y),
                        ])
                    else:
                        points = QPolygon([
                            QPoint(cx - 5, y - 3),
                            QPoint(cx + 5, y - 3),
                            QPoint(cx, y + 4),
                        ])
                    painter.drawPolygon(points)
            block = block.next()

    def wheelEvent(self, event):
        # The fold gutter is a sibling of the text viewport, not part of
        # its scrollable surface. Route wheel input through the real
        # viewport so Qt handles wheel steps, trackpads and modifiers.
        viewport = self.editor.viewport()
        global_pos = event.globalPosition()
        local_pos = QPointF(viewport.mapFromGlobal(global_pos.toPoint()))
        forwarded = QWheelEvent(
            local_pos, global_pos, event.pixelDelta(), event.angleDelta(),
            event.buttons(), event.modifiers(), event.phase(),
            event.inverted(), event.source(), event.pointingDevice(),
        )
        QApplication.sendEvent(viewport, forwarded)
        # Prevent propagation from delivering the same wheel event twice.
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            block = self.editor.heading_block_at_view_y(event.position().toPoint().y())
            if block and block.isValid():
                self.editor.toggle_heading_fold(block)
                event.accept()
                return
        super().mousePressEvent(event)


class NoteEditor(QTextEdit):
    image_inserted = Signal()
    fold_state_changed = Signal()

    def __init__(self, note_id, parent=None):
        super().__init__(parent)
        self.note_id = note_id
        self.folded_heading_keys = set()
        self._applying_fold_visibility = False
        self.setAcceptRichText(True)
        self.setPlaceholderText(
            "在这里记录学习内容……\n\n"
            "Ctrl+1 / 2 / 3 可设置标题层级。\n"
            "标题左侧三角可折叠内容。\n"
            "Ctrl+V 可直接粘贴截图，Ctrl+Shift+S 可区域截图。"
        )
        self.setStyleSheet("""
            QTextEdit {
                border: none;
                padding: 14px;
                background: #fbfbfb;
                color: #222;
                selection-background-color: #b8d7ff;
                font-size: 15px;
            }
        """)

        # 给标题折叠三角预留一条类似代码编辑器的 gutter。
        self.setViewportMargins(FoldGutter.WIDTH, 0, 0, 0)
        self.fold_gutter = FoldGutter(self)
        self.verticalScrollBar().valueChanged.connect(self.fold_gutter.update)
        self.textChanged.connect(self._on_document_changed_for_folding)
        self.cursorPositionChanged.connect(self.fold_gutter.update)
        self._position_fold_gutter()

        # Display overlays are separate from persisted document formatting.
        self._search_selections = []
        from quote_aid import QuoteAid
        self.quote_aid = QuoteAid(self)

    def setExtraSelections(self, selections):
        # Existing search code continues to use its normal API. Keep its
        # highlights independently of the quote-aid display layer.
        self._search_selections = list(selections)
        self.apply_extra_selection_layers()

    def apply_extra_selection_layers(self):
        search = getattr(self, "_search_selections", [])
        aid = getattr(self, "quote_aid", None)
        quotes = aid.selections if aid is not None and aid.enabled else []
        content = aid.content_selections if aid is not None and aid.enabled else []
        # Search highlight remains legible above the dialogue color.
        # Delimiter colors/warnings take priority over both.
        QTextEdit.setExtraSelections(self, content + search + quotes)

    def set_quote_aid_enabled(self, enabled):
        self.quote_aid.set_enabled(enabled)

    # ---------- 标题折叠 ----------
    def heading_level(self, block):
        if not block or not block.isValid():
            return 0
        try:
            return int(block.blockFormat().headingLevel())
        except Exception:
            return 0

    def heading_key(self, block):
        """用 层级 + 标题文字 + 同名序号 作为跨保存的折叠标识。"""
        if not block or not block.isValid():
            return None
        level = self.heading_level(block)
        if level <= 0:
            return None
        text = block.text().strip()
        occurrence = 0
        b = self.document().begin()
        while b.isValid():
            if self.heading_level(b) == level and b.text().strip() == text:
                occurrence += 1
            if b == block:
                break
            b = b.next()
        return "%d|%s|%d" % (level, text, occurrence)

    def folded_heading_keys_list(self):
        return sorted(self.folded_heading_keys)

    def set_folded_heading_keys(self, keys):
        self.folded_heading_keys = set(str(k) for k in (keys or []))
        self.apply_fold_visibility()

    def is_heading_folded(self, block):
        key = self.heading_key(block)
        return bool(key and key in self.folded_heading_keys)

    def heading_block_at_view_y(self, y):
        block = self.document().begin()
        best = None
        best_distance = 10 ** 9
        while block.isValid():
            if block.isVisible() and self.heading_level(block) > 0:
                rect = self.cursorRect(QTextCursor(block))
                if rect.top() - 4 <= y <= rect.bottom() + 4:
                    return block
                distance = abs(rect.center().y() - y)
                if distance < best_distance:
                    best = block
                    best_distance = distance
            block = block.next()
        return best if best_distance <= 10 else None

    def current_heading_block(self):
        block = self.textCursor().block()
        if self.heading_level(block) > 0:
            return block
        # 正文中使用顶部“折叠/展开”时，作用于最近的上级标题。
        level_stack = []
        b = self.document().begin()
        while b.isValid() and b.position() <= block.position():
            level = self.heading_level(b)
            if level > 0:
                while level_stack and level_stack[-1][0] >= level:
                    level_stack.pop()
                level_stack.append((level, b))
            b = b.next()
        return level_stack[-1][1] if level_stack else None

    def toggle_current_heading_fold(self):
        block = self.current_heading_block()
        if block and block.isValid():
            self.toggle_heading_fold(block)
            return True
        return False

    def set_outline_mode(self, level):
        if not getattr(self, "_outline_level", 0):
            self._outline_previous_readonly = self.isReadOnly()
        self._outline_level = max(1, min(3, int(level)))
        self.setReadOnly(True)
        self.apply_fold_visibility()

    def exit_outline_mode(self):
        if getattr(self, "_outline_level", 0):
            self._outline_level = 0
            self.setReadOnly(getattr(self, "_outline_previous_readonly", False))
            self.apply_fold_visibility()

    def toggle_heading_fold(self, block):
        self.exit_outline_mode()
        key = self.heading_key(block)
        if not key:
            return
        if key in self.folded_heading_keys:
            self.folded_heading_keys.remove(key)
        else:
            self.folded_heading_keys.add(key)
        self.apply_fold_visibility()
        self.fold_state_changed.emit()

    def expand_all_headings(self):
        self.exit_outline_mode()
        if not self.folded_heading_keys:
            return
        self.folded_heading_keys.clear()
        self.apply_fold_visibility()
        self.fold_state_changed.emit()

    def expand_for_position(self, position):
        """搜索跳转到折叠区时，自动展开遮住目标的所有上级标题。"""
        changed = False
        stack = []
        block = self.document().begin()
        while block.isValid() and block.position() <= position:
            level = self.heading_level(block)
            if level > 0:
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, block))
            block = block.next()

        for _, heading_block in stack:
            key = self.heading_key(heading_block)
            if key in self.folded_heading_keys:
                self.folded_heading_keys.remove(key)
                changed = True

        if changed:
            self.apply_fold_visibility()
            self.fold_state_changed.emit()
        return changed

    def apply_fold_visibility(self):
        if self._applying_fold_visibility:
            return
        self._applying_fold_visibility = True
        try:
            folded_levels = []
            block = self.document().begin()
            while block.isValid():
                level = self.heading_level(block)
                if level > 0:
                    while folded_levels and level <= folded_levels[-1]:
                        folded_levels.pop()

                    hidden_by_parent = bool(folded_levels)
                    block.setVisible(not hidden_by_parent)

                    key = self.heading_key(block)
                    if key in self.folded_heading_keys:
                        folded_levels.append(level)
                else:
                    block.setVisible(not bool(folded_levels))
                block = block.next()

            doc = self.document()
            doc.markContentsDirty(0, doc.characterCount())
            self.viewport().update()
            self.fold_gutter.update()
        finally:
            self._applying_fold_visibility = False

    def _on_document_changed_for_folding(self):
        if self._applying_fold_visibility:
            return
        # 编辑标题或在标题上方插入内容后，重新计算折叠范围。
        remapped = self.refresh_fold_paths(remap=True) if hasattr(self, "refresh_fold_paths") else False
        self.apply_fold_visibility()
        if remapped:
            self.fold_state_changed.emit()
        self.fold_gutter.update()

    def _position_fold_gutter(self):
        vp = self.viewport()
        self.fold_gutter.setGeometry(1, vp.y(), FoldGutter.WIDTH, vp.height())
        self.fold_gutter.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_fold_gutter()
        self.fold_gutter.update()

    # ---------- 图片 ----------
    def note_assets_dir(self):
        path = ASSETS_DIR / self.note_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def save_clipboard_image(self, image):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = self.note_assets_dir() / (
            "paste_%s_%03d.png" % (stamp, int(time.time() * 1000) % 1000)
        )
        image.save(str(path))
        self.insert_image_file(path)
        self.image_inserted.emit()

    def insert_image_file(self, path):
        path = Path(path)
        if not path.exists():
            return
        cursor = self.textCursor()
        cursor.beginEditBlock()
        fmt = QTextImageFormat()
        fmt.setName(QUrl.fromLocalFile(str(path)).toString())
        pix = QPixmap(str(path))
        if not pix.isNull():
            max_w = max(300, self.viewport().width() - 50)
            if pix.width() > max_w:
                ratio = max_w / float(pix.width())
                fmt.setWidth(max_w)
                fmt.setHeight(int(pix.height() * ratio))
        cursor.insertBlock()
        cursor.insertImage(fmt)
        cursor.insertBlock()
        cursor.endEditBlock()
        self.setTextCursor(cursor)

    def insertFromMimeData(self, source):
        if source.hasImage():
            try:
                self.save_clipboard_image(source.imageData())
                return
            except Exception:
                pass
        if source.hasUrls():
            inserted = False
            for url in source.urls():
                if url.isLocalFile():
                    p = Path(url.toLocalFile())
                    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
                        target = self.note_assets_dir() / (
                            "drop_%s_%s" % (time.strftime("%Y%m%d_%H%M%S"), p.name)
                        )
                        try:
                            target.write_bytes(p.read_bytes())
                            self.insert_image_file(target)
                            inserted = True
                        except Exception:
                            pass
            if inserted:
                self.image_inserted.emit()
                return
        super().insertFromMimeData(source)

    def _visible_mouse_cursor(self, point):
        """Resolve a click against visible lines, not collapsed block geometry."""
        native = self.cursorForPosition(point)
        if not self.folded_heading_keys:
            # Persistent fold-break markers can remain hidden even after expand all.
            block = self.document().begin()
            while block.isValid() and block.isVisible():
                block = block.next()
            if not block.isValid():
                return native, False
        block = native.block()
        rect = self.cursorRect(native)
        if block.isValid() and block.isVisible() and rect.top() <= point.y() <= rect.bottom():
            return native, False

        # Qt can return a hidden block or position 0 for clicks in the gap
        # between collapsed headings. Pick the closest actual visible line.
        best = None
        best_score = None
        block = self.document().begin()
        while block.isValid():
            if block.isVisible():
                start = QTextCursor(block)
                end = QTextCursor(block)
                end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                first_rect = self.cursorRect(start)
                last_rect = self.cursorRect(end)
                if first_rect.top() <= point.y() <= last_rect.bottom():
                    # If Qt mapped the click to another block, retry inside this
                    # block's visible line; otherwise use its nearest endpoint.
                    probe = self.cursorForPosition(point)
                    if probe.block() == block and probe.block().isVisible():
                        return probe, True
                for candidate, candidate_rect in ((start, first_rect), (end, last_rect)):
                    dy = max(candidate_rect.top() - point.y(), point.y() - candidate_rect.bottom(), 0)
                    dx = abs(candidate_rect.x() - point.x())
                    score = (dy, dx)
                    if best_score is None or score < best_score:
                        best, best_score = candidate, score
            block = block.next()
        return (best if best is not None else self.textCursor()), True

    def _set_gap_cursor(self, cursor, extend=False):
        vertical = self.verticalScrollBar().value()
        horizontal = self.horizontalScrollBar().value()
        if extend:
            selection = self.textCursor()
            selection.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            cursor = selection
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setTextCursor(cursor)
        # A click on whitespace is not a request to scroll to another page.
        self.verticalScrollBar().setValue(vertical)
        self.horizontalScrollBar().setValue(horizontal)

    def mousePressEvent(self, event):
        self._gap_mouse_drag = False
        if event.button() == Qt.MouseButton.LeftButton:
            cursor, corrected = self._visible_mouse_cursor(event.position().toPoint())
            if corrected:
                self._gap_mouse_drag = True
                self._set_gap_cursor(cursor, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if getattr(self, "_gap_mouse_drag", False) and event.buttons() & Qt.MouseButton.LeftButton:
            cursor, _ = self._visible_mouse_cursor(event.position().toPoint())
            self._set_gap_cursor(cursor, True)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, "_gap_mouse_drag", False) and event.button() == Qt.MouseButton.LeftButton:
            self._gap_mouse_drag = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        cursor, corrected = self._visible_mouse_cursor(event.position().toPoint())
        if corrected and event.button() == Qt.MouseButton.LeftButton:
            self._gap_mouse_drag = True
            self._set_gap_cursor(cursor)
            event.accept()
            return
        fmt = cursor.charFormat()
        if fmt.isImageFormat():
            src = fmt.toImageFormat().name()
            local_path = None
            if src.startswith("file:"):
                local_path = QUrl(src).toLocalFile()
            else:
                p = Path(src)
                if p.exists():
                    local_path = str(p)
            if local_path and Path(local_path).exists():
                pix = QPixmap(local_path)
                if not pix.isNull():
                    ImageViewer(pix, Path(local_path).name, self).exec()
                    return
        super().mouseDoubleClickEvent(event)


class SnipOverlay(QWidget):
    captured = Signal(QPixmap)
    cancelled = Signal()

    def __init__(self, screen):
        super().__init__(None)
        self.screen = screen
        self.origin = QPoint()
        self.current = QPoint()
        self.selecting = False
        self.shot = screen.grabWindow(0)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen.geometry())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.show()
        self.raise_()
        self.activateWindow()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawPixmap(self.rect(), self.shot)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 80))
        if self.selecting:
            rect = QRect(self.origin, self.current).normalized()
            if rect.width() > 2 and rect.height() > 2:
                painter.drawPixmap(rect, self.shot, rect)
                painter.setPen(QPen(QColor(60, 160, 255), 2))
                painter.drawRect(rect)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.position().toPoint()
            self.current = self.origin
            self.selecting = True
            self.update()

    def mouseMoveEvent(self, event):
        if self.selecting:
            self.current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.selecting:
            self.current = event.position().toPoint()
            rect = QRect(self.origin, self.current).normalized()
            self.selecting = False
            if rect.width() >= 8 and rect.height() >= 8:
                dpr = self.shot.devicePixelRatio()
                pixel_rect = QRect(
                    int(rect.x() * dpr), int(rect.y() * dpr),
                    int(rect.width() * dpr), int(rect.height() * dpr)
                )
                pix = self.shot.copy(pixel_rect)
                pix.setDevicePixelRatio(1.0)
                self.captured.emit(pix)
                self.close()
            else:
                self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
        else:
            super().keyPressEvent(event)


class ResizeHandle(QWidget):
    def __init__(self, window, edges, parent=None):
        super().__init__(parent or window)
        self.window = window
        self.edges = edges
        self.start_global = None
        self.start_geometry = None
        if edges in (("left", "top"), ("right", "bottom")):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif edges in (("right", "top"), ("left", "bottom")):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif "left" in edges or "right" in edges:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_global = event.globalPosition().toPoint()
            self.start_geometry = self.window.geometry()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.start_global is None or self.start_geometry is None:
            return
        p = event.globalPosition().toPoint()
        dx = p.x() - self.start_global.x()
        dy = p.y() - self.start_global.y()
        g = QRect(self.start_geometry)
        min_w = self.window.minimumWidth()
        min_h = self.window.minimumHeight()
        if "left" in self.edges:
            g.setLeft(min(g.left() + dx, g.right() - min_w + 1))
        if "right" in self.edges:
            g.setRight(max(g.right() + dx, g.left() + min_w - 1))
        if "top" in self.edges:
            g.setTop(min(g.top() + dy, g.bottom() - min_h + 1))
        if "bottom" in self.edges:
            g.setBottom(max(g.bottom() + dy, g.top() + min_h - 1))
        self.window.setGeometry(g)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start_global = None
            self.start_geometry = None
            self.window.save_settings()
            event.accept()


class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.drag_offset = None
        self._responsive_actions = []
        self.setFixedHeight(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            "QWidget { background: #f3f5f8; } "
            "QPushButton { border: none; border-radius: 5px; padding: 5px 7px; background: transparent; color: #344054; } "
            "QPushButton:hover { background: #e2e8f0; } "
            "QPushButton:checked { background: #dce8f7; color: #254f85; } "
            "QPushButton#closeButton:hover { background: #e81123; color: white; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(2)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.title = QLabel(DISPLAY_NAME)
        self.title.setStyleSheet("font-weight: 600; color: #333;")
        layout.addWidget(self.title)
        layout.addStretch()
        self.sidebar_btn = QPushButton("目录")
        self.sidebar_btn.setCheckable(True)
        self.sidebar_btn.setChecked(True)
        self.new_btn = QPushButton("新建")
        self.capture_btn = QPushButton("截图")
        self.export_btn = QPushButton("导出")
        self.pin_btn = QPushButton("置顶")
        self.pin_btn.setCheckable(True)
        self.min_btn = QPushButton("—")
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("closeButton")
        for b in (
            self.sidebar_btn, self.new_btn, self.capture_btn, self.export_btn,
            self.pin_btn, self.min_btn, self.close_btn
        ):
            layout.addWidget(b)
        self.sidebar_btn.toggled.connect(window.set_sidebar_visible)
        self.new_btn.clicked.connect(window.create_new_note)
        self.capture_btn.clicked.connect(window.start_capture)
        self.export_btn.clicked.connect(window.export_current_note)
        self.pin_btn.toggled.connect(window.set_always_on_top)
        self.min_btn.clicked.connect(window.showMinimized)
        self.close_btn.clicked.connect(window.close)

    def install_responsive_file_actions(self):
        """Keep file commands visible whenever the title bar has room."""
        menu = self.more_menu
        layout = self.layout()
        actions = (
            (self.import_menu_action, "导入"),
            (self.export_menu_action, "导出"),
            (self.window.backup_now_action, "备份"),
            (self.window.backup_settings_action, "备份设置"),
        )
        for action, label in actions:
            button = QPushButton(label, self)
            button.setToolTip(action.text())
            button.clicked.connect(lambda checked=False, a=action: a.trigger())
            action.changed.connect(lambda a=action, b=button: b.setEnabled(a.isEnabled()))
            button.setEnabled(action.isEnabled())
            layout.insertWidget(layout.indexOf(self.more_btn), button)
            button.hide()
            self._responsive_actions.append((action, button))
        self.update_file_action_visibility()

    def update_file_action_visibility(self):
        if not self._responsive_actions:
            return
        layout = self.layout()
        margins = layout.contentsMargins()
        optional = [button for _, button in self._responsive_actions]
        fixed = []
        for i in range(layout.count()):
            widget = layout.itemAt(i).widget()
            if widget is not None and widget not in optional and widget is not self.more_btn and not widget.isHidden():
                fixed.append(widget)
        spacing = max(0, layout.spacing())
        total = margins.left() + margins.right() + sum(w.sizeHint().width() for w in fixed)
        total += spacing * max(0, len(fixed) - 1)
        widths = [w.sizeHint().width() + spacing for w in optional]
        # Leave a little slack for font/DPI rounding and the drag area.
        available = self.width() - total - 12
        if sum(widths) <= available:
            count = len(optional)
        else:
            available -= self.more_btn.sizeHint().width() + spacing
            count = 0
            for width in widths:
                if width > available:
                    break
                available -= width
                count += 1
        if getattr(self, "_visible_file_count", None) == count:
            return
        self._visible_file_count = count
        # Removing an action from a menu (rather than hiding the QAction)
        # keeps it enabled and triggerable from the corresponding button.
        menu = self.more_menu
        if not hasattr(self, "_file_menu_separator"):
            self._file_menu_separator = next(
                (a for a in menu.actions() if a.isSeparator()), None)
        for action in list(menu.actions()):
            menu.removeAction(action)
        for i, (action, button) in enumerate(self._responsive_actions):
            shown = i < count
            button.setVisible(shown)
            if not shown:
                if i == 2 and count < 2 and self._file_menu_separator is not None:
                    menu.addAction(self._file_menu_separator)
                menu.addAction(action)
        self.more_btn.setVisible(count < len(optional))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_file_action_visibility()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = (
                event.globalPosition().toPoint() - self.window.frameGeometry().topLeft()
            )
            self.window.expand_from_edge()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window.move(event.globalPosition().toPoint() - self.drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = None
            self.window.snap_to_edge_if_needed()
            event.accept()
