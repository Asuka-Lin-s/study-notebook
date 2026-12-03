# -*- coding: utf-8 -*-
"""Display-only punctuation hints; never modify the QTextDocument."""
import json
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit
from config import DATA_DIR
from safe_storage import atomic_write_text

PREFERENCE = DATA_DIR / "quote_aid.json"
OPEN = {"“": "”", "‘": "’", "「": "」", "『": "』"}
CLOSE = {right: left for left, right in OPEN.items()}
COLORS = {"left": "#1565c0", "right": "#16803d", "straight": "#b45309"}
WARNING = "#c62828"
LEGEND = "蓝色：左引号；绿色：右引号；橙色：英文直双引号。红色波浪线：疑似未配对或方向/嵌套错误。仅辅助显示，不自动改正文。"


def read_enabled():
    try:
        data = json.loads(PREFERENCE.read_text(encoding="utf-8"))
        return bool(data.get("enabled", True))
    except (OSError, ValueError, TypeError, AttributeError):
        return True


def write_enabled(enabled):
    atomic_write_text(PREFERENCE, json.dumps({"enabled": bool(enabled)}, ensure_ascii=False))


def is_latin_letter(ch):
    return bool(ch and ch.isascii() and ch.isalpha())


def scan_quotes(blocks):
    """Return (Qt UTF-16 position, direction, suspect) per quote.

    Scan all paragraphs, even collapsed ones, so a valid pair can span
    paragraphs. Straight quotes are neutral; apostrophes in Latin words
    are not closing Chinese quotes. Pairing is a heuristic, not grammar.
    """
    rows = []
    stack = []
    for base, text in blocks:
        pos = base
        for i, ch in enumerate(text):
            if ch == "’" and i > 0 and i + 1 < len(text):
                if is_latin_letter(text[i - 1]) and is_latin_letter(text[i + 1]):
                    pos += 1
                    continue
            if ch in OPEN:
                stack.append((ch, len(rows)))
                rows.append([pos, "left", False])
            elif ch in CLOSE:
                if stack and stack[-1][0] == CLOSE[ch]:
                    stack.pop()
                    rows.append([pos, "right", False])
                else:
                    rows.append([pos, "right", True])
            elif ch == '"':
                rows.append([pos, "straight", False])
            pos += 2 if ord(ch) > 0xffff else 1
    for _, index in stack:
        rows[index][2] = True
    return [tuple(row) for row in rows]


def document_blocks(document):
    block = document.begin()
    while block.isValid():
        yield block.position(), block.text()
        block = block.next()


def format_for(direction, suspect):
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(COLORS[direction]))
    if suspect:
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        fmt.setUnderlineColor(QColor(WARNING))
    return fmt


class QuoteAid(QObject):
    updated = Signal()

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.enabled = True
        self.selections = []
        self.suspect_count = 0
        self.straight_count = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.refresh)
        editor.textChanged.connect(self.schedule)
        self.schedule()

    def schedule(self):
        if self.enabled:
            self.timer.start()

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if self.enabled == enabled:
            return
        self.enabled = enabled
        self.timer.stop()
        self.refresh()

    def refresh(self):
        self.timer.stop()
        self.selections = []
        self.suspect_count = 0
        self.straight_count = 0
        if self.enabled:
            doc = self.editor.document()
            rows = scan_quotes(document_blocks(doc))
            self.suspect_count = sum(1 for _, _, suspect in rows if suspect)
            self.straight_count = sum(1 for _, direction, _ in rows if direction == "straight")
            formats = {}
            for pos, direction, suspect in rows:
                cursor = QTextCursor(doc)
                cursor.setPosition(pos)
                cursor.setPosition(pos + 1, QTextCursor.MoveMode.KeepAnchor)
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor
                key = (direction, suspect)
                if key not in formats:
                    formats[key] = format_for(*key)
                selection.format = formats[key]
                self.selections.append(selection)
        self.editor.apply_extra_selection_layers()
        self.updated.emit()
