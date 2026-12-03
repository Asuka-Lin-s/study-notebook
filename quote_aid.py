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
CONTENT_COLOR = "#7b2cbf"
LEGEND = "紫色：引号内文字；蓝色：左引号；绿色：右引号；橙色：英文直双引号。红色波浪线：疑似未配对或方向/嵌套错误。仅辅助显示，不自动改正文。"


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


def scan_quote_details(blocks):
    """Return delimiter diagnostics and half-open quoted-text ranges.

    Curved pairs may span paragraphs; straight double quotes pair within
    one paragraph. For an unfinished opening, preview only the remainder
    of its own paragraph, not the rest of an otherwise unrelated note.
    Positions use Qt's UTF-16 units.
    """
    rows, spans, stack = [], [], []
    for base, text in blocks:
        pos = base
        end = base + len(text.encode("utf-16-le", errors="surrogatepass")) // 2
        straight = None
        for i, ch in enumerate(text):
            if ch == "’" and i > 0 and i + 1 < len(text):
                if is_latin_letter(text[i - 1]) and is_latin_letter(text[i + 1]):
                    pos += 1
                    continue
            if ch in OPEN:
                stack.append((ch, len(rows), pos, end))
                rows.append([pos, "left", False])
            elif ch in CLOSE:
                if stack and stack[-1][0] == CLOSE[ch]:
                    _, _, start, _ = stack.pop()
                    spans.append((start + 1, pos))
                    rows.append([pos, "right", False])
                else:
                    rows.append([pos, "right", True])
            elif ch == '"':
                rows.append([pos, "straight", False])
                if straight is None:
                    straight = pos
                else:
                    spans.append((straight + 1, pos))
                    straight = None
            pos += 2 if ord(ch) > 0xffff else 1
        if straight is not None:
            spans.append((straight + 1, end))
    for _, index, start, end in stack:
        rows[index][2] = True
        spans.append((start + 1, end))
    return [tuple(row) for row in rows], merge_ranges(spans)


def merge_ranges(spans):
    result = []
    for start, end in sorted(spans):
        if start >= end:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return result


def scan_quotes(blocks):
    """Compatibility API for delimiter-only diagnostics."""
    return scan_quote_details(blocks)[0]


def content_ranges(blocks, rows, spans):
    """Split ranges by paragraph and exclude delimiters/inline objects.

    Nonoverlapping selections preserve individual quote colors and never
    select paragraph separators or table/frame boundaries.
    """
    delimiters = {pos for pos, _, _ in rows}
    index = 0
    for base, text in blocks:
        end = base + len(text.encode("utf-16-le", errors="surrogatepass")) // 2
        while index < len(spans) and spans[index][1] <= base:
            index += 1
        if index >= len(spans) or spans[index][0] >= end:
            continue
        current = index
        pos = base
        run = None
        for ch in text:
            width = 2 if ord(ch) > 0xffff else 1
            while current < len(spans) and spans[current][1] <= pos:
                current += 1
            inside = current < len(spans) and spans[current][0] <= pos < spans[current][1]
            colored = inside and pos not in delimiters and ch != "\ufffc"
            if colored:
                if run is None:
                    run = pos
            elif run is not None:
                yield run, pos
                run = None
            pos += width
        if run is not None:
            yield run, pos
        index = current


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
        self.content_selections = []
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
        self.content_selections = []
        self.suspect_count = 0
        self.straight_count = 0
        if self.enabled:
            doc = self.editor.document()
            blocks = list(document_blocks(doc))
            rows, spans = scan_quote_details(blocks)
            content_format = QTextCharFormat()
            content_format.setForeground(QColor(CONTENT_COLOR))
            for start, end in content_ranges(blocks, rows, spans):
                cursor = QTextCursor(doc)
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                selection = QTextEdit.ExtraSelection()
                selection.cursor = cursor
                selection.format = content_format
                self.content_selections.append(selection)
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
