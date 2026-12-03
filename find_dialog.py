# -*- coding: utf-8 -*-
"""Find within the current note without filtering the directory."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCursor, QTextCharFormat, QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QLabel, QHBoxLayout, QVBoxLayout, QPushButton, QTextEdit, QLineEdit, QWidget, QMessageBox
from widgets import SearchLineEdit


class FindDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("查找当前笔记")
        self.setModal(False)
        self.setMinimumWidth(300)
        self.resize(360, 105)
        self.setStyleSheet("""
            QDialog { background: #f8fafc; }
            QLineEdit { background: white; border: 1px solid #cbd5e1;
                        border-radius: 5px; padding: 7px; }
            QPushButton { background: white; border: 1px solid #d7dfe9;
                          border-radius: 5px; padding: 6px 10px; }
            QPushButton:hover { background: #eaf1fa; }
            QLabel { color: #667085; }
        """)
        layout = QVBoxLayout(self)
        self.input = SearchLineEdit(self)
        self.input.setPlaceholderText("输入要查找的文字")
        self.input.setClearButtonEnabled(True)
        layout.addWidget(self.input)
        self.replace_panel = QWidget(self)
        replace_layout = QVBoxLayout(self.replace_panel)
        replace_layout.setContentsMargins(0, 0, 0, 0)
        self.replace_input = QLineEdit(self.replace_panel)
        self.replace_input.setPlaceholderText("替换为（留空表示删除）")
        replace_layout.addWidget(self.replace_input)
        replace_row = QHBoxLayout()
        self.replace_btn = QPushButton("替换当前")
        self.replace_all_btn = QPushButton("全部替换")
        for b in (self.replace_btn, self.replace_all_btn):
            b.setAutoDefault(False)
            replace_row.addWidget(b)
        replace_layout.addLayout(replace_row)
        layout.addWidget(self.replace_panel)
        self.replace_panel.hide()
        self.replace_btn.clicked.connect(self.replace_current)
        self.replace_all_btn.clicked.connect(lambda: self.replace_all())
        row = QHBoxLayout()
        self.count_label = QLabel("输入关键词")
        row.addWidget(self.count_label, 1)
        self.previous_btn = QPushButton("上一个")
        self.next_btn = QPushButton("下一个")
        self.close_btn = QPushButton("关闭")
        for b in (self.previous_btn, self.next_btn, self.close_btn):
            b.setAutoDefault(False)
            row.addWidget(b)
        layout.addLayout(row)
        self.previous_btn.setToolTip("Shift+Enter / Shift+F3")
        self.next_btn.setToolTip("Enter")
        self.input.textChanged.connect(self.refresh)
        self.input.search_next.connect(self.next_match)
        self.input.search_previous.connect(self.previous_match)
        self.previous_btn.clicked.connect(self.previous_match)
        self.next_btn.clicked.connect(self.next_match)
        self.close_btn.clicked.connect(self.reject)
        self.local_shortcuts = {}
        for key, callback in (("find", self.focus_input), ("replace", self.open_replace_mode),
                              ("find_next", self.next_match), ("find_previous", self.previous_match),
                              ("find_previous_legacy", self.previous_match)):
            shortcut = QShortcut(self)
            shortcut.activated.connect(callback)
            self.local_shortcuts[key] = shortcut
        self.sync_shortcuts()
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(80)
        self.refresh_timer.timeout.connect(self.refresh)
        self.finished.connect(self.restore_sidebar_search)

    def sync_shortcuts(self):
        manager = getattr(self.window, "shortcut_manager", None)
        defaults = {"find":"F3", "replace":"Ctrl+H", "find_next":"F4",
                    "find_previous":"Shift+F4", "find_previous_legacy":"Shift+F3"}
        mapping = manager.mapping if manager is not None else defaults
        for key, shortcut in self.local_shortcuts.items():
            shortcut.setKey(QKeySequence(mapping.get(key, "")))
        self.next_btn.setToolTip("Enter / " + mapping.get("find_next", ""))
        self.previous_btn.setToolTip("Shift+Enter / " + mapping.get("find_previous", ""))

    def set_replace_mode(self, enabled):
        self.replace_panel.setVisible(bool(enabled))
        self.setWindowTitle("查找并替换（当前笔记）" if enabled else "查找当前笔记")
        self.adjustSize()
        self.refresh()

    def open_replace_mode(self):
        self.set_replace_mode(True)
        self.replace_input.setFocus()

    def replace_current(self):
        editor = self.window.current_editor()
        positions = self.matches(editor)
        if not positions:
            return
        c = editor.textCursor()
        if (c.selectionStart(), c.selectionEnd()) not in positions:
            self.next_match()
            return
        editor.expand_for_position(c.selectionStart())
        if editor.isReadOnly():
            return
        c.insertText(self.replace_input.text())
        editor.setTextCursor(c)
        self.window.schedule_save()
        self.refresh()

    def replace_all(self, confirm=True):
        editor = self.window.current_editor()
        positions = self.matches(editor)
        if not positions:
            return 0
        if confirm and QMessageBox.question(self, "全部替换",
                "确定替换当前笔记中的 %d 处匹配？" % len(positions),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return 0
        editor.exit_outline_mode()
        if editor.isReadOnly():
            return 0
        tx = QTextCursor(editor.document())
        tx.beginEditBlock()
        try:
            for start, end in reversed(positions):
                c = QTextCursor(editor.document())
                c.setPosition(start)
                c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                c.insertText(self.replace_input.text())
        finally:
            tx.endEditBlock()
        self.window.schedule_save()
        self.refresh()
        self.count_label.setText("已替换 %d 处" % len(positions))
        return len(positions)

    def focus_input(self):
        self.raise_()
        self.activateWindow()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.input.selectAll()

    def open_for_editor(self):
        editor = self.window.current_editor()
        cursor = editor.textCursor() if editor is not None else None
        # QTextCursor uses paragraph/line separators in selectedText.
        # The find field is single-line, so represent them as spaces.
        selected = cursor.selectedText() if cursor is not None and cursor.hasSelection() else ""
        selected = selected.replace("\u2029", " ").replace("\u2028", " ").replace("\r", " ").replace("\n", " ")
        self.input.setText(selected)
        if not self.isVisible():
            self.adjustSize()
            parent_rect = self.window.frameGeometry()
            self.move(parent_rect.center() - self.rect().center())
        self.show()
        self.refresh()
        self.focus_input()

    def request_refresh(self):
        if self.isVisible():
            self.refresh_timer.start()

    def matches(self, editor):
        query = self.input.text()
        if not query or editor is None:
            return []
        document = editor.document()
        cursor = QTextCursor(document)
        result = []
        while True:
            cursor = document.find(query, cursor)
            if cursor.isNull():
                break
            result.append((cursor.selectionStart(), cursor.selectionEnd()))
        return result

    def refresh(self, *args):
        if not self.isVisible():
            return
        editor = self.window.current_editor()
        positions = self.matches(editor)
        self.render_matches(editor, positions)

    def render_matches(self, editor, positions):
        self.previous_btn.setEnabled(bool(positions))
        self.next_btn.setEnabled(bool(positions))
        self.replace_btn.setEnabled(bool(positions))
        self.replace_all_btn.setEnabled(bool(positions))
        if editor is None:
            self.count_label.setText("没有打开的笔记")
            return
        cursor = editor.textCursor()
        selected = (cursor.selectionStart(), cursor.selectionEnd())
        current = positions.index(selected) if selected in positions else -1
        if not self.input.text():
            self.count_label.setText("输入关键词")
        elif not positions:
            self.count_label.setText("未找到匹配")
        elif current >= 0:
            self.count_label.setText("%d / %d" % (current + 1, len(positions)))
        else:
            self.count_label.setText("共 %d 处" % len(positions))
        selections = []
        for i, (start, end) in enumerate(positions):
            c = QTextCursor(editor.document())
            c.setPosition(start)
            c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = c
            fmt = QTextCharFormat()
            fmt.setBackground(QColor("#ffb54d" if i == current else "#ffeb78"))
            fmt.setForeground(QColor("#141414"))
            selection.format = fmt
            selections.append(selection)
        editor.setExtraSelections(selections)

    def navigate(self, backwards=False):
        editor = self.window.current_editor()
        positions = self.matches(editor)
        if not positions:
            self.render_matches(editor, positions)
            return
        cursor = editor.textCursor()
        if backwards:
            match = next((p for p in reversed(positions) if p[1] <= cursor.selectionStart()), positions[-1])
        else:
            match = next((p for p in positions if p[0] >= cursor.selectionEnd()), positions[0])
        start, end = match
        editor.expand_for_position(start)
        cursor = QTextCursor(editor.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.ensureCursorVisible()
        self.render_matches(editor, positions)
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def next_match(self):
        self.navigate()

    def previous_match(self):
        self.navigate(True)

    def restore_sidebar_search(self, *args):
        self.refresh_timer.stop()
        self.window.rebuild_search_matches()
        self.window.highlight_search_keyword()
        editor = self.window.current_editor()
        if editor is not None:
            editor.setFocus(Qt.FocusReason.OtherFocusReason)
