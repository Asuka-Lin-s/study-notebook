# -*- coding: utf-8 -*-
"""Paragraph spacing without changing text, character formatting or fold markers."""
from PySide6.QtGui import QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QVBoxLayout, QComboBox,
    QDoubleSpinBox, QPushButton, QLabel,
)
from fold_fix import fold_break_level


def default_spacing(fmt):
    level = fmt.headingLevel()
    return (8 if level == 1 else 5 if level > 0 else 0,
            4 if level > 0 else 0, 100.0)


def set_spacing(fmt, values=None):
    top, bottom, height = values if values is not None else default_spacing(fmt)
    fmt.setTopMargin(top)
    fmt.setBottomMargin(bottom)
    fmt.setLineHeight(height, int(QTextBlockFormat.LineHeightTypes.ProportionalHeight.value))
    return fmt


def apply_spacing(editor, blocks, values=None):
    """One undo operation; preserve selection and scroll; never edit hidden markers."""
    original = editor.textCursor()
    vertical = editor.verticalScrollBar().value()
    horizontal = editor.horizontalScrollBar().value()
    transaction = QTextCursor(editor.document())
    transaction.beginEditBlock()
    try:
        for block in blocks:
            if not block.isValid() or fold_break_level(block):
                continue
            cursor = QTextCursor(block)
            fmt = cursor.blockFormat()
            updated = set_spacing(QTextBlockFormat(fmt), values)
            if updated != fmt:
                cursor.setBlockFormat(updated)
    finally:
        transaction.endEditBlock()
    editor.apply_fold_visibility()
    editor.setTextCursor(original)
    editor.setFocus()
    editor.verticalScrollBar().setValue(vertical)
    editor.horizontalScrollBar().setValue(horizontal)


def all_blocks(editor, headings_only=False):
    block = editor.document().begin()
    while block.isValid():
        if not headings_only or editor.heading_level(block) > 0:
            yield block
        block = block.next()


class ParagraphSpacingDialog(QDialog):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.setWindowTitle("段落间距")
        self.resize(340, 260)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.scope = QComboBox()
        self.scope.addItems(["当前段落 / 选区", "当前笔记的全部标题", "当前笔记的全部段落"])
        form.addRow("应用范围", self.scope)
        fmt = editor.textCursor().blockFormat()
        self.top = QDoubleSpinBox()
        self.bottom = QDoubleSpinBox()
        for box, value in ((self.top, fmt.topMargin()), (self.bottom, fmt.bottomMargin())):
            box.setRange(0, 200)
            box.setDecimals(1)
            box.setSuffix(" px")
            box.setValue(value)
        form.addRow("段前间距", self.top)
        form.addRow("段后间距", self.bottom)
        self.height = QDoubleSpinBox()
        self.height.setRange(100, 300)
        self.height.setDecimals(0)
        self.height.setSingleStep(10)
        self.height.setSuffix(" %")
        if fmt.lineHeightType() == QTextBlockFormat.LineHeightTypes.ProportionalHeight.value:
            self.height.setValue(fmt.lineHeight())
        else:
            self.height.setValue(100)
        form.addRow("行距", self.height)
        layout.addLayout(form)
        explanation = QLabel("恢复默认会按标题层级分别设置间距；不会删除空白段落、改变字体、图片或正文。")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.use_defaults = False
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        reset = buttons.addButton("恢复默认间距", QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset_and_accept)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def reset_and_accept(self):
        self.use_defaults = True
        self.accept()

    def values(self):
        return None if self.use_defaults else (self.top.value(), self.bottom.value(), self.height.value())


def show_spacing_dialog(window):
    editor = window.current_editor()
    if editor is None:
        return
    dialog = ParagraphSpacingDialog(editor, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    scope = dialog.scope.currentIndex()
    blocks = window._selected_blocks(editor) if scope == 0 else all_blocks(editor, scope == 1)
    apply_spacing(editor, list(blocks), dialog.values())
    window.schedule_save()
    window.status.setText("段落间距已调整")
