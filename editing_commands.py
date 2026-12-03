# -*- coding: utf-8 -*-
"""Editing operations shared by configurable keyboard commands."""
from PySide6.QtGui import QTextCursor, QTextCharFormat, QTextDocumentFragment, QFont, QTextBlockFormat
from PySide6.QtWidgets import QApplication
from fold_fix import fold_break_level
from paragraph_spacing import set_spacing


def editor_for(window):
    editor = window.current_editor()
    if editor is not None and not editor.isReadOnly():
        return editor
    return None


def character_style(window, style):
    e = editor_for(window)
    if e is None:
        return
    fmt = QTextCharFormat()
    if style == "bold":
        fmt.setFontWeight(int(QFont.Weight.Normal if e.fontWeight() >= QFont.Weight.Bold else QFont.Weight.Bold))
    elif style == "italic":
        fmt.setFontItalic(not e.fontItalic())
    else:
        fmt.setFontUnderline(not e.fontUnderline())
    window._merge_character_format(fmt)


def clear_format(window):
    e = editor_for(window)
    if e is None:
        return
    c = e.textCursor()
    # Do not replace an image's format or a hidden fold boundary.
    if c.hasSelection():
        for block in window._selected_blocks(e):
            if not block.isVisible() or fold_break_level(block):
                window.status.setText("请先展开折叠内容")
                return
        start, end = c.selectionStart(), c.selectionEnd()
        fragments = []
        for block in window._selected_blocks(e):
            it = block.begin()
            while not it.atEnd():
                f = it.fragment()
                if f.isValid() and not f.charFormat().isImageFormat():
                    a, b = max(start, f.position()), min(end, f.position() + f.length())
                    if a < b:
                        fragments.append((a, b, e.heading_level(block)))
                it += 1
        tx = QTextCursor(e.document())
        tx.beginEditBlock()
        try:
            for a, b, level in fragments:
                cur = QTextCursor(e.document())
                cur.setPosition(a)
                cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setFontPointSize(window.HEADING_SIZES.get(level, 11.0))
                fmt.setFontWeight(int(QFont.Weight.Bold if level else QFont.Weight.Normal))
                cur.setCharFormat(fmt)
        finally:
            tx.endEditBlock()
        e.setTextCursor(c)
    else:
        fmt = QTextCharFormat()
        level = e.heading_level(c.block())
        fmt.setFontPointSize(window.HEADING_SIZES.get(level, 11.0))
        fmt.setFontWeight(int(QFont.Weight.Bold if level else QFont.Weight.Normal))
        e.setCurrentCharFormat(fmt)
    window.schedule_save()
    window.sync_text_format_controls()


def paste_plain(window):
    e = editor_for(window)
    if e is not None:
        e.insertPlainText(QApplication.clipboard().text())


def change_size(window, delta):
    e = editor_for(window)
    if e is not None:
        size = e.fontPointSize() or e.currentFont().pointSizeF() or 11
        window.apply_font_size(max(6, min(96, size + delta)))


def _ordinary(e, block):
    if not block.isValid() or not block.isVisible() or fold_break_level(block) or e.heading_level(block):
        return False
    c = QTextCursor(block)
    return c.currentFrame() == e.document().rootFrame() and c.currentList() is None


def _content(block):
    c = QTextCursor(block)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    return QTextDocumentFragment(c), c.blockFormat(), c.blockCharFormat()


def _replace(block, data):
    fragment, block_fmt, char_fmt = data
    c = QTextCursor(block)
    c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    c.removeSelectedText()
    c.setBlockFormat(block_fmt)
    c.setBlockCharFormat(char_fmt)
    c.insertFragment(fragment)
    return c


def paragraph_command(window, mode):
    e = editor_for(window)
    if e is None:
        return
    original = e.textCursor()
    block = original.block()
    if original.hasSelection() or not _ordinary(e, block):
        window.status.setText("段落操作仅支持未选中、已展开的普通正文段落")
        return
    neighbor = block.previous() if mode == "up" else block.next()
    if mode in ("up", "down") and not _ordinary(e, neighbor):
        window.status.setText("不能跨越标题、表格、列表或折叠边界移动段落")
        return
    if mode == "delete" and not _ordinary(e, block.next()) and not _ordinary(e, block.previous()):
        # Keep a valid empty paragraph rather than joining a heading/table.
        neighbor = None
    tx = QTextCursor(e.document())
    tx.beginEditBlock()
    try:
        if mode in ("up", "down"):
            first, second = (neighbor, block) if mode == "up" else (block, neighbor)
            a, b = _content(first), _content(second)
            _replace(first, b)
            _replace(second, a)
            target = QTextCursor(first if mode == "up" else second)
        elif mode == "duplicate":
            fragment, block_fmt, char_fmt = _content(block)
            target = QTextCursor(block)
            target.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            target.insertBlock(block_fmt, char_fmt)
            target.insertFragment(fragment)
        elif mode == "delete":
            target = QTextCursor(block)
            if _ordinary(e, block.next()):
                following = block.next()
                fmt, char_fmt = following.blockFormat(), QTextCursor(following).blockCharFormat()
                target.setPosition(following.position(), QTextCursor.MoveMode.KeepAnchor)
                target.removeSelectedText()
                target.setBlockFormat(fmt)
                target.setBlockCharFormat(char_fmt)
            elif _ordinary(e, block.previous()):
                previous = block.previous()
                target.setPosition(previous.position() + previous.length() - 1)
                target.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
                target.removeSelectedText()
            else:
                target.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                target.removeSelectedText()
        else:
            return
    finally:
        tx.endEditBlock()
    e.setTextCursor(target)
    e.apply_fold_visibility()
    window.schedule_save()


def collapse_all(window):
    e = window.current_editor()
    if e is None:
        return
    e.exit_outline_mode()
    e.refresh_fold_paths()
    keys = set()
    block = e.document().begin()
    while block.isValid():
        key = e.heading_key(block)
        if key:
            keys.add(key)
        block = block.next()
    e.set_folded_heading_keys(keys)
    e.fold_state_changed.emit()


def set_outline(window, level):
    e = window.current_editor()
    if e is not None:
        b = e.document().begin()
        while b.isValid() and not (0 < e.heading_level(b) <= level):
            b = b.next()
        if not b.isValid():
            window.status.setText("当前笔记没有符合该层级的标题")
            return
        e.set_outline_mode(level)
        window.status.setText("大纲浏览：显示 H1–H%d；Ctrl+Alt+] 退出" % level)
