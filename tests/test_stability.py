import os
import tempfile
import unittest
from pathlib import Path

sandbox = tempfile.TemporaryDirectory()
os.environ["APPDATA"] = sandbox.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import app
from widgets import NoteEditor
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QTextCursor, QTextBlockFormat, QWheelEvent
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtTest import QTest
from fold_fix import fold_break_level, clean_fold_breaks, make_fold_break_text
from safe_storage import atomic_write_text, save_index_atomic, recover_index
from paragraph_spacing import (apply_spacing, all_blocks, ParagraphSpacingDialog,
                               repair_fold_spacing, tables_in_frame)

def blocks(editor):
    b = editor.document().begin()
    result = []
    while b.isValid():
        result.append(b)
        b = b.next()
    return result

class FoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.e = NoteEditor("test")
        self.e.resize(360, 240)
        self.e.show()
        self.qt.processEvents()

    def tearDown(self):
        self.e.close()
        self.e.deleteLater()
        self.qt.processEvents()

    def load(self, html):
        self.e.setHtml(html)
        self.e.set_folded_heading_keys([])
        self.qt.processEvents()

    def test_quote_aid_directions_pairing_and_non_destructive_overlays(self):
        from quote_aid import scan_quotes, COLORS, WARNING
        from PySide6.QtGui import QColor, QTextCharFormat
        from PySide6.QtWidgets import QTextEdit
        e = self.e
        # Emoji exercises Qt UTF-16 positions, not Python character offsets.
        rows = scan_quotes([(0, "😀“甲‘乙’丙”"), (20, "”错“"), (30, '"English" don’t')])
        self.assertEqual(rows[0], (2, "left", False))
        self.assertEqual([x[1:] for x in rows], [
            ("left", False), ("left", False), ("right", False), ("right", False),
            ("right", True), ("left", True), ("straight", False), ("straight", False),
        ])
        self.load("<p>😀“甲</p><h2>折叠</h2><p>乙”</p><h2>其他</h2><p>”错“</p><p>English &quot;quote&quot;</p>")
        heading = next(b for b in blocks(e) if b.text() == "折叠")
        e.toggle_heading_fold(heading)
        html = e.toHtml()
        plain = e.toPlainText()
        e.document().setModified(False)
        cursor = e.textCursor()
        undo_steps = e.document().availableUndoSteps()
        e.quote_aid.refresh()
        self.assertEqual(e.quote_aid.suspect_count, 2)
        self.assertEqual(e.quote_aid.straight_count, 2)
        marked = e.quote_aid.selections
        self.assertEqual([x.cursor.selectedText() for x in marked], ["“", "”", "”", "“", '"', '"'])
        self.assertEqual(marked[0].format.foreground().color(), QColor(COLORS["left"]))
        self.assertEqual(marked[1].format.foreground().color(), QColor(COLORS["right"]))
        self.assertEqual(marked[2].format.underlineColor(), QColor(WARNING))
        self.assertEqual(marked[2].format.underlineStyle(), QTextCharFormat.UnderlineStyle.WaveUnderline)
        search = QTextEdit.ExtraSelection()
        search.cursor = e.document().find("甲")
        search.format.setBackground(QColor("yellow"))
        e.setExtraSelections([search])
        self.assertEqual(len(e.extraSelections()), len(marked) + len(e.quote_aid.content_selections) + 1)
        e.set_quote_aid_enabled(False)
        self.assertEqual(len(e.extraSelections()), 1)
        e.set_quote_aid_enabled(True)
        self.assertEqual(len(e.extraSelections()), len(marked) + len(e.quote_aid.content_selections) + 1)
        self.assertEqual(e.toHtml(), html)
        self.assertEqual(e.toPlainText(), plain)
        self.assertEqual(e.textCursor().position(), cursor.position())
        self.assertEqual(e.document().availableUndoSteps(), undo_steps)
        self.assertFalse(e.document().isModified())
        e.setExtraSelections([])
        e.setPlainText("“完整”")
        QTest.qWait(180)
        self.assertEqual(e.quote_aid.suspect_count, 0)
        self.assertEqual(len(e.extraSelections()), 3)

    def test_quote_content_colors_nested_multiline_and_unfinished(self):
        from quote_aid import CONTENT_COLOR
        from PySide6.QtGui import QColor
        e = self.e
        e.setPlainText('旁白“甲😀‘乙’丙\n下一段”结束。"English"\n“未写完\n后续旁白')
        html = e.toHtml()
        e.document().setModified(False)
        e.quote_aid.refresh()
        ranges = e.quote_aid.content_selections
        self.assertEqual([s.cursor.selectedText() for s in ranges],
                         ["甲😀", "乙", "丙", "下一段", "English", "未写完"])
        self.assertTrue(all(s.format.foreground().color() == QColor(CONTENT_COLOR) for s in ranges))
        self.assertEqual(e.quote_aid.suspect_count, 1)
        self.assertEqual(e.quote_aid.straight_count, 2)
        self.assertEqual(e.toHtml(), html)
        self.assertFalse(e.document().isModified())
        e.set_quote_aid_enabled(False)
        self.assertEqual(e.extraSelections(), [])
        self.assertEqual(e.toHtml(), html)
        e.set_quote_aid_enabled(True)
        self.assertEqual(len(e.quote_aid.content_selections), 6)
        e.setPlainText('旁白“新对话”旁白')
        QTest.qWait(180)
        self.assertEqual([s.cursor.selectedText() for s in e.quote_aid.content_selections], ["新对话"])
        self.assertEqual(e.quote_aid.suspect_count, 0)

    def test_fold_gutter_wheel_scrolls_document(self):
        e = self.e
        self.load("".join("<h2>Section %d</h2><p>Body %d</p>" % (i, i)
                          for i in range(60)))
        headings = [b for b in blocks(e) if e.heading_level(b) == 2]
        for h in headings:
            e.toggle_heading_fold(h)
        self.qt.processEvents()
        bar = e.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum() // 2)
        before = bar.value()
        cursor = e.textCursor()
        keys = set(e.folded_heading_keys)

        def wheel(widget, delta):
            p = widget.rect().center()
            ev = QWheelEvent(QPointF(p), QPointF(widget.mapToGlobal(p)),
                             QPoint(), QPoint(0, delta),
                             Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                             Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(widget, ev)
            self.qt.processEvents()

        wheel(e.fold_gutter, -120)
        after = bar.value()
        self.assertGreater(after, before)
        wheel(e.fold_gutter, 120)
        self.assertLess(bar.value(), after)
        self.assertEqual(e.textCursor().position(), cursor.position())
        self.assertEqual(e.textCursor().anchor(), cursor.anchor())
        self.assertEqual(e.folded_heading_keys, keys)

    def test_click_wrapped_body(self):
        e = self.e
        self.load("<h1>Parent</h1><h2>First</h2><p>hidden</p><h2>Second</h2><p>" + "wrapped words " * 30 + "</p>")
        first, body = blocks(e)[1], blocks(e)[4]
        e.toggle_heading_fold(first)
        c = QTextCursor(body)
        c.setPosition(body.position() + 80)
        e.setTextCursor(c)
        e.ensureCursorVisible()
        self.qt.processEvents()
        self.assertGreater(body.layout().lineCount(), 1)
        QTest.mouseClick(e.viewport(), Qt.MouseButton.LeftButton, pos=e.cursorRect(c).center())
        self.qt.processEvents()
        self.assertEqual(e.textCursor().block(), body)
        self.assertTrue(e.textCursor().block().isVisible())

    def test_click_gap_between_collapsed_headings(self):
        e = self.e
        self.load("".join("<h2>Section %d</h2><p>Hidden body %d</p>" % (i, i)
                          for i in range(30)))
        headings = [b for b in blocks(e) if e.heading_level(b) == 2]
        for heading in headings:
            e.toggle_heading_fold(heading)
        e.setTextCursor(QTextCursor(headings[18]))
        e.ensureCursorVisible()
        self.qt.processEvents()
        # Use the gap directly between two visible headings, away from
        # the document start, matching the reported failure.
        a, b = headings[17], headings[18]
        ra, rb = e.cursorRect(QTextCursor(a)), e.cursorRect(QTextCursor(b))
        self.assertGreater(rb.top(), ra.bottom() + 1)
        y = (ra.bottom() + rb.top()) // 2
        self.assertTrue(0 <= y < e.viewport().height())
        scroll = e.verticalScrollBar().value()
        point = QPoint(80, y)
        QTest.mouseClick(e.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.qt.processEvents()
        self.assertIn(e.textCursor().block().position(), (a.position(), b.position()))
        self.assertTrue(e.textCursor().block().isVisible())
        self.assertEqual(e.verticalScrollBar().value(), scroll)
        QTest.mouseDClick(e.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.qt.processEvents()
        self.assertIn(e.textCursor().block().position(), (a.position(), b.position()))
        self.assertEqual(e.verticalScrollBar().value(), scroll)

    def test_normalize_existing_heading_spacing(self):
        e = self.e
        self.load("<h2>One</h2><p>Body A</p><h2>Two</h2><p>Body B</p>")
        headings = list(all_blocks(e, headings_only=True))
        for heading, margin, height in zip(headings, (40, 60), (150, 200)):
            c = QTextCursor(heading)
            f = c.blockFormat()
            f.setTopMargin(margin)
            f.setBottomMargin(margin)
            f.setLineHeight(height, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            c.setBlockFormat(f)
            e.toggle_heading_fold(heading)
        before = e.toPlainText()
        before_keys = set(e.folded_heading_keys)
        apply_spacing(e, headings)
        self.assertEqual(e.toPlainText(), before)
        self.assertEqual(e.folded_heading_keys, before_keys)
        for heading in headings:
            f = heading.blockFormat()
            self.assertEqual(f.topMargin(), 5)
            self.assertEqual(f.bottomMargin(), 4)
            self.assertEqual(f.lineHeight(), 100)
            self.assertEqual(f.headingLevel(), 2)
        # Confirm actual visible heading-to-heading distance after normalizing.
        e.document().documentLayout().documentSize()
        self.qt.processEvents()
        self.assertTrue(all(b.isVisible() for b in headings))
        apply_spacing(e, headings, (2, 3, 120))
        self.assertEqual(headings[0].blockFormat().lineHeight(), 120)
        self.assertEqual(headings[1].blockFormat().bottomMargin(), 3)
        dialog = ParagraphSpacingDialog(e)
        self.assertEqual(dialog.scope.count(), 3)
        dialog.close()

    def test_heading_spacing_defaults_after_html_roundtrip(self):
        e = self.e
        self.load("<h2 style='margin-top:40px;line-height:200%'>Heading</h2><p>Body</p>")
        apply_spacing(e, list(all_blocks(e, headings_only=True)))
        html = e.toHtml()
        self.load(html)
        f = blocks(e)[0].blockFormat()
        self.assertEqual(f.headingLevel(), 2)
        self.assertEqual(f.topMargin(), 5)
        self.assertEqual(f.bottomMargin(), 4)
        # Qt can serialize single spacing as a default line-height.
        self.assertIn(f.lineHeight(), (0, 100))

    def test_folded_table_spacing_repair(self):
        e = self.e
        def table(rows):
            return ('<table border="0" cellspacing="2" cellpadding="0" '
                    'style="margin:0px">' +
                    "".join("<tr><td><p style='margin:0px'>A</p></td>"
                            "<td><p style='margin:0px'>B</p></td></tr>"
                            for _ in range(rows)) + "</table>")
        # Synthetic fixture: same row counts as the reported layout,
        # no user text. Mix tables, nested headings and lists.
        self.load("<h1>Profile</h1>"
                  "<h2><span style='font-size:11pt'>One</span></h2>" + table(10) +
                  "<h2>Two</h2>" + table(6) +
                  "<h2>Three</h2><h3>Child</h3><ul><li>Item</li></ul>"
                  "<h2>Four</h2><ol><li>Item</li></ol>"
                  "<h2>Five</h2>" + table(6) +
                  "<h2>Six</h2><p>End</p>")
        headings = [b for b in blocks(e) if e.heading_level(b) == 2]
        self.assertEqual(len(headings), 6)
        tables = list(tables_in_frame(e.document().rootFrame()))
        self.assertEqual([t.rows() for t in tables], [10, 6, 6])
        before = e.toPlainText()
        for h in headings:
            e.toggle_heading_fold(h)
        keys = set(e.folded_heading_keys)
        e.document().documentLayout().documentSize()
        self.qt.processEvents()
        old_heights = [e.document().documentLayout().frameBoundingRect(t).height() for t in tables]
        self.assertEqual(repair_fold_spacing(e), 3)
        self.qt.processEvents()
        layout = e.document().documentLayout()
        layout.documentSize()
        new_heights = [layout.frameBoundingRect(t).height() for t in tables]
        self.assertTrue(all(h <= 2.0 for h in new_heights), (old_heights, new_heights))
        self.assertEqual(e.toPlainText(), before)
        self.assertEqual(e.folded_heading_keys, keys)
        self.assertTrue(all(t.format().cellSpacing() == 0 for t in tables))
        for h in headings:
            c = QTextCursor(h)
            c.movePosition(QTextCursor.MoveOperation.NextCharacter)
            self.assertEqual(c.charFormat().fontPointSize(), 16.0)
        e.expand_all_headings()
        self.assertEqual(e.toPlainText(), before)
        self.assertEqual([t.rows() for t in tables], [10, 6, 6])
        self.assertTrue(all(layout.frameBoundingRect(t).height() > 2 for t in tables))
        html = e.toHtml()
        self.load(html)
        self.assertEqual(e.toPlainText(), before)
        self.assertEqual([t.rows() for t in tables_in_frame(e.document().rootFrame())], [10, 6, 6])

    def test_hidden_cursor(self):
        e = self.e
        self.load("<h1>Parent</h1><h2>Child</h2><p>Body</p><h1>Next</h1>")
        head, child, body, _ = blocks(e)
        e.setTextCursor(QTextCursor(body))
        e.toggle_heading_fold(head)
        self.assertFalse(child.isVisible())
        self.assertFalse(body.isVisible())
        self.assertTrue(e.textCursor().block().isVisible())
        e.expand_all_headings()
        self.assertTrue(body.isVisible())

    def test_enter_preserves_next_heading(self):
        e = self.e
        self.load("<h1>Parent</h1><h2>One</h2><p>Body</p><h2>Two</h2><p>Next</p>")
        one = blocks(e)[1]
        e.toggle_heading_fold(one)
        c = QTextCursor(one)
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        e.setTextCursor(c)
        QTest.keyClick(e, Qt.Key.Key_Return)
        self.qt.processEvents()
        two = next(b for b in blocks(e) if b.text() == "Two")
        self.assertEqual(e.heading_level(two), 2)
        self.assertTrue(two.isVisible())
        self.assertEqual(e.heading_level(e.textCursor().block()), 0)
        self.assertTrue(e.textCursor().block().isVisible())
        self.assertTrue(any(fold_break_level(b) for b in blocks(e)))

    def test_marker_cleanup(self):
        self.assertEqual(clean_fold_breaks("A\n" + make_fold_break_text(2) + "\nB"), "A\nB")

    def test_insert_heading_keeps_fold(self):
        e = self.e
        self.load("<h1>Parent</h1><h2>First</h2><p>A</p><h2>Second</h2><p>B</p>")
        second = blocks(e)[3]
        e.toggle_heading_fold(second)
        c = QTextCursor(blocks(e)[1])
        c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        c.insertBlock()
        c.insertText("Inserted")
        self.assertTrue(e.is_heading_folded(second))

class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_f3_find_dialog_selection_and_empty_input(self):
        w = app.MainWindow()
        w.backup_on_close = False
        w.backup_timer.stop()
        try:
            note_id = w.create_note_record("Find regression")
            w.open_note_exclusive(note_id)
            w.show()
            self.qt.processEvents()
            e = w.current_editor()
            e.setHtml("<h2>First</h2><p>关键词 first</p>"
                      "<h2>Second</h2><p>关键词 second</p>")
            e.set_folded_heading_keys([])
            headings = [b for b in blocks(e) if e.heading_level(b) == 2]
            e.toggle_heading_fold(headings[1])
            w.titlebar.sidebar_btn.setChecked(False)
            self.assertTrue(w.sidebar.isHidden())
            original_sidebar_query = w.search_box.text()
            first = e.document().find("关键词")
            e.setTextCursor(first)
            self.assertEqual(w.find_action.shortcut().toString(), "F3")
            w.find_action.trigger()
            self.qt.processEvents()
            d = w.find_dialog
            self.assertTrue(d.isVisible())
            self.assertEqual(d.input.text(), "关键词")
            self.assertEqual(len(d.matches(e)), 2)
            self.assertEqual(w.search_box.text(), original_sidebar_query)
            self.assertTrue(w.sidebar.isHidden())

            # Enter locates the next occurrence, including a folded section.
            QTest.keyClick(d.input, Qt.Key.Key_Return)
            self.qt.processEvents()
            self.assertEqual(e.textCursor().selectedText(), "关键词")
            self.assertGreater(e.textCursor().selectionStart(), first.selectionStart())
            self.assertTrue(e.textCursor().block().isVisible())
            self.assertFalse(e.is_heading_folded(headings[1]))
            QTest.keyClick(d.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(e.textCursor().selectionStart(), first.selectionStart())
            QTest.keyClick(d.input, Qt.Key.Key_Escape)
            self.qt.processEvents()
            self.assertFalse(d.isVisible())

            # An unselected cursor must not reuse the previous query.
            cursor = e.textCursor()
            cursor.clearSelection()
            e.setTextCursor(cursor)
            w.find_action.trigger()
            self.qt.processEvents()
            self.assertTrue(d.isVisible())
            self.assertEqual(d.input.text(), "")
            self.assertFalse(d.next_btn.isEnabled())
            self.assertEqual(w.search_box.text(), original_sidebar_query)
            # Qt find is case-insensitive by default: the heading "Second"
            # and the body "second" are both legitimate matches.
            d.input.setText("second")
            self.assertEqual(len(d.matches(e)), 2)
            d.input.setText("关键词 second")
            self.assertEqual(len(d.matches(e)), 1)
            d.next_match()
            self.assertEqual(e.textCursor().selectedText(), "关键词 second")
            d.reject()
        finally:
            if hasattr(w, "find_dialog"):
                w.find_dialog.close()
            w.close()
            w.deleteLater()
            self.qt.processEvents()

    def test_v22_keyboard_commands_replace_and_outline(self):
        from shortcut_manager import DEFAULTS, validate, ShortcutDialog, Picker
        from PySide6.QtGui import QFont
        w = app.MainWindow()
        w.backup_on_close = False
        w.backup_timer.stop()
        m = w.shortcut_manager
        try:
            note_id = w.create_note_record("Keyboard regression")
            w.open_note_exclusive(note_id)
            w.show()
            self.qt.processEvents()
            e = w.current_editor()
            e.setPlainText("alpha\nbeta\ngamma")
            e.set_folded_heading_keys([])
            e.setTextCursor(QTextCursor(blocks(e)[1]))
            e.setFocus()
            m.invoke("duplicate")
            self.assertEqual(e.toPlainText(), "alpha\nbeta\nbeta\ngamma")
            m.invoke("undo")
            self.assertEqual(e.toPlainText(), "alpha\nbeta\ngamma")
            e.setTextCursor(QTextCursor(blocks(e)[1]))
            m.invoke("move_up")
            self.assertEqual(e.toPlainText(), "beta\nalpha\ngamma")
            m.invoke("undo")
            self.assertEqual(e.toPlainText(), "alpha\nbeta\ngamma")
            e.setTextCursor(e.document().find("beta"))
            w.activateWindow()
            e.setFocus()
            self.qt.processEvents()
            QTest.keyClick(e, Qt.Key.Key_B, Qt.KeyboardModifier.ControlModifier)
            c = e.document().find("beta")
            self.assertGreaterEqual(c.charFormat().fontWeight(), int(QFont.Weight.Bold))
            m.invoke("clear_format")
            self.assertLess(e.document().find("beta").charFormat().fontWeight(), int(QFont.Weight.Bold))
            e.setHtml("<h1>Parent</h1><p>keyword</p><h2>Child</h2><p>keyword</p><h3>Deep</h3><p>body</p>")
            e.set_folded_heading_keys([])
            original = e.toPlainText()
            m.invoke("outline2")
            self.assertTrue(e.isReadOnly())
            visible = [b.text() for b in blocks(e) if b.isVisible()]
            self.assertEqual(visible, ["Parent", "Child"])
            self.assertEqual(e.toPlainText(), original)
            self.assertEqual(e.folded_heading_keys, set())
            m.invoke("expand")
            self.assertFalse(e.isReadOnly())
            self.assertTrue(all(b.isVisible() for b in blocks(e)))
            e.setTextCursor(e.document().find("keyword"))
            m.invoke("replace")
            d = w.find_dialog
            self.assertEqual(d.input.text(), "keyword")
            self.assertFalse(d.replace_panel.isHidden())
            d.replace_input.setText("changed")
            self.assertEqual(d.replace_all(confirm=False), 2)
            self.assertEqual(e.toPlainText().count("changed"), 2)
            d.reject()
            m.invoke("undo")
            self.assertEqual(e.toPlainText(), original)
            # Duplicate and reserved keys must be rejected.
            bad = DEFAULTS.copy()
            bad["bold"] = bad["find"]
            with self.assertRaises(ValueError):
                validate(bad)
            bad["bold"] = "Ctrl+C"
            with self.assertRaises(ValueError):
                validate(bad)
            bad = DEFAULTS.copy()
            bad["focus"] = ""
            with self.assertRaises(ValueError):
                validate(bad)
            custom = DEFAULTS.copy()
            custom["find"] = "F6"
            m.save(custom)
            self.assertEqual(w.find_action.shortcut().toString(), "F6")
            self.assertEqual(d.local_shortcuts["find"].key().toString(), "F6")
            e.textCursor().clearSelection()
            w.activateWindow()
            e.setFocus()
            self.qt.processEvents()
            QTest.keyClick(e, Qt.Key.Key_F6)
            self.qt.processEvents()
            self.assertTrue(d.isVisible())
            d.reject()
            settings = ShortcutDialog(m)
            self.assertEqual(settings.fields["find"].keySequence().toString(), "F6")
            settings.close()
            picker = Picker(w, "Test", [("Alpha", "a"), ("Beta", "b")])
            picker.input.setText("Beta")
            picker.choose()
            self.assertEqual(picker.result_value, "b")
            # Fullscreen restores the prior sidebar/toolbar state.
            t = w.titlebar
            t.sidebar_btn.setChecked(True)
            t.format_btn.setChecked(True)
            m.invoke("focus")
            self.assertTrue(w.titlebar.isHidden())
            self.assertTrue(w.sidebar.isHidden())
            self.assertTrue(w.format_toolbar.isHidden())
            m.invoke("focus")
            self.assertFalse(w.titlebar.isHidden())
            self.assertFalse(w.sidebar.isHidden())
            self.assertFalse(w.format_toolbar.isHidden())
        finally:
            m.save(DEFAULTS)
            if hasattr(w, "find_dialog"):
                w.find_dialog.close()
            w.close()
            w.deleteLater()
            self.qt.processEvents()

    def test_quote_aid_preference_and_status_button(self):
        from quote_aid import read_enabled, write_enabled
        old = read_enabled()
        write_enabled(True)
        w = app.MainWindow()
        w.backup_on_close = False
        w.backup_timer.stop()
        try:
            nid = w.create_note_record("Quote aid regression")
            w.open_note_exclusive(nid)
            w.show()
            self.qt.processEvents()
            e = w.current_editor()
            e.setPlainText("”测试")
            e.quote_aid.refresh()
            self.assertTrue(w.quote_aid_btn.isVisible())
            self.assertIn("1", w.quote_aid_btn.text())
            w.quote_aid_btn.click()
            self.assertFalse(e.quote_aid.enabled)
            self.assertFalse(read_enabled())
            w.quote_aid_btn.click()
            self.assertTrue(e.quote_aid.enabled)
            self.assertTrue(read_enabled())
        finally:
            w.close()
            w.deleteLater()
            self.qt.processEvents()
            write_enabled(old)

    def test_shortcut_help_matches_active_registry(self):
        from shortcut_manager import DEFAULTS, SPECS
        from shortcut_help import ShortcutHelpDialog, DESCRIPTIONS, FIXED_ROWS
        w = app.MainWindow()
        w.backup_on_close = False
        w.backup_timer.stop()
        m = w.shortcut_manager
        try:
            w.show()
            self.qt.processEvents()
            self.assertTrue(w.shortcut_help_btn.isVisible())
            self.assertIn(m.help_action, w.titlebar.actions())
            self.assertEqual(set(DESCRIPTIONS), set(DEFAULTS))
            d = ShortcutHelpDialog(m, SPECS)
            self.assertEqual(d.table.rowCount(), len(SPECS) + len(FIXED_ROWS))
            d.query.setText("查找当前笔记")
            self.assertEqual(d.table.rowCount(), 1)
            self.assertEqual(d.table.item(0, 1).text(), m.mapping["find"])
            custom = DEFAULTS.copy()
            custom["find"] = "F6"
            custom["bold"] = ""
            m.save(custom)
            d.refresh()
            self.assertEqual(d.table.item(0, 1).text(), "F6")
            d.query.setText("加粗")
            self.assertEqual(d.table.item(0, 1).text(), "未设置")
            d.query.clear()
            d.category.setCurrentText("基础操作")
            self.assertEqual(d.table.rowCount(), len(FIXED_ROWS))
            d.close()
        finally:
            m.save(DEFAULTS)
            w.close()
            w.deleteLater()
            self.qt.processEvents()

    def test_responsive_file_actions_and_sidebar_rail(self):
        w = app.MainWindow()
        w.backup_on_close = False
        w.backup_timer.stop()
        try:
            w.show()
            w.resize(1300, 700)
            self.qt.processEvents()
            t = w.titlebar
            self.assertEqual(len(t._responsive_actions), 4)
            self.assertTrue(all(not b.isHidden() and b.isEnabled()
                                for _, b in t._responsive_actions))
            self.assertTrue(t.more_btn.isHidden())
            w.resize(430, 500)
            self.qt.processEvents()
            hidden = [(a, b) for a, b in t._responsive_actions if b.isHidden()]
            self.assertTrue(hidden)
            self.assertFalse(t.more_btn.isHidden())
            self.assertTrue(all(a in t.more_menu.actions() for a, _ in hidden))
            w.resize(1300, 700)
            self.qt.processEvents()
            self.assertTrue(all(not b.isHidden() and b.isEnabled()
                                for _, b in t._responsive_actions))
            t.sidebar_btn.setChecked(True)
            w.sidebar_rail.click()
            self.assertTrue(w.sidebar.isHidden())
            self.assertFalse(t.sidebar_btn.isChecked())
            self.assertEqual(w.sidebar_rail.arrowType(), Qt.ArrowType.RightArrow)
            w.sidebar_rail.click()
            self.assertFalse(w.sidebar.isHidden())
            self.assertTrue(t.sidebar_btn.isChecked())
            self.assertEqual(w.sidebar_rail.arrowType(), Qt.ArrowType.LeftArrow)
            t.format_btn.setChecked(False)
            self.assertTrue(w.format_toolbar.isHidden())
            t.format_btn.setChecked(True)
            self.assertFalse(w.format_toolbar.isHidden())
        finally:
            w.close()
            w.deleteLater()
            self.qt.processEvents()


class StorageTests(unittest.TestCase):
    def test_corrupt_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            index = root / "index.json"
            notes = root / "notes"
            notes.mkdir()
            atomic_write_text(notes / "a.html", "<p>A</p>")
            atomic_write_text(notes / "b.html", "<p>B</p>")
            data = {"a": {"type": "note", "title": "Original"}}
            save_index_atomic(index, data)
            save_index_atomic(index, data)
            atomic_write_text(index, "{broken")
            recovered, flag = recover_index(index, notes)
            self.assertTrue(flag)
            self.assertEqual(recovered["a"]["title"], "Original")
            self.assertIn("b", recovered)
            self.assertTrue(list(root.glob("index.json.corrupt-*")))
            self.assertEqual((notes / "a.html").read_text(encoding="utf-8"), "<p>A</p>")
