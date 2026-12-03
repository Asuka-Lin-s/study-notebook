# -*- coding: utf-8 -*-
"""User-editable, conflict-checked single-chord shortcuts."""
import json
from PySide6.QtCore import Qt, QObject, QEvent
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QScrollArea, QWidget, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QKeySequenceEdit, QDialogButtonBox, QPushButton, QMessageBox, QComboBox,
)
from config import DATA_DIR
from safe_storage import atomic_write_text
import editing_commands as edit

FILE = DATA_DIR / "shortcuts.json"
# id, label, category, default key, editor-only
SPECS = [
    ("bold","加粗","文字编辑","Ctrl+B",True),
    ("italic","斜体","文字编辑","Ctrl+I",True),
    ("underline","下划线","文字编辑","Ctrl+U",True),
    ("undo","撤销","文字编辑","Ctrl+Z",True),
    ("redo","重做","文字编辑","Ctrl+Y",True),
    ("plain_paste","纯文本粘贴","文字编辑","Ctrl+Shift+V",True),
    ("clear_format","清除字符格式","文字编辑","Ctrl+\\",True),
    ("duplicate","复制当前段落","文字编辑","Ctrl+D",True),
    ("delete","删除当前段落","文字编辑","Ctrl+Shift+K",True),
    ("move_up","上移段落","文字编辑","Alt+Up",True),
    ("move_down","下移段落","文字编辑","Alt+Down",True),
    ("size_up","增大字号","文字编辑","Ctrl+]",True),
    ("size_down","减小字号","文字编辑","Ctrl+[",True),
    ("find","查找当前笔记","查找","F3",False),
    ("replace","查找并替换","查找","Ctrl+H",False),
    ("directory_search","搜索全部笔记","查找","Ctrl+F",False),
    ("find_next","下一个匹配","查找","F4",False),
    ("find_previous","上一个匹配","查找","Shift+F4",False),
    ("find_previous_legacy","上一个匹配（兼容）","查找","Shift+F3",False),
    ("goto","跳转到标题或段落","查找","Ctrl+G",False),
    ("body","正文","标题折叠","Ctrl+0",True),
    ("h1","一级标题","标题折叠","Ctrl+1",True),
    ("h2","二级标题","标题折叠","Ctrl+2",True),
    ("h3","三级标题","标题折叠","Ctrl+3",True),
    ("fold","折叠/展开当前标题","标题折叠","Ctrl+Alt+[",False),
    ("expand","全部展开/退出大纲","标题折叠","Ctrl+Alt+]",False),
    ("collapse","全部折叠","标题折叠","Ctrl+Alt+0",False),
    ("outline1","大纲：仅一级标题","标题折叠","Ctrl+Alt+1",False),
    ("outline2","大纲：显示一至二级","标题折叠","Ctrl+Alt+2",False),
    ("outline3","大纲：显示所有标题","标题折叠","Ctrl+Alt+3",False),
    ("new_note","新建笔记","窗口与文件","Ctrl+N",False),
    ("save","保存","窗口与文件","Ctrl+S",False),
    ("close_note","关闭当前笔记","窗口与文件","Ctrl+W",False),
    ("quick_open","快速打开笔记","窗口与文件","Ctrl+P",False),
    ("new_folder","新建文件夹","窗口与文件","Ctrl+Shift+N",False),
    ("sidebar","显示/隐藏目录","窗口与文件","Ctrl+Shift+L",False),
    ("format","显示/隐藏格式栏","窗口与文件","Ctrl+Shift+F",False),
    ("backup","立即备份","窗口与文件","Ctrl+Shift+B",False),
    ("rename","重命名选中笔记","窗口与文件","F2",False),
    ("focus","全屏专注模式","窗口与文件","F11",False),
    ("settings","快捷键设置","窗口与文件","F1",False),
    ("capture","区域截图","窗口与文件","Ctrl+Shift+S",False),
    ("export","导出","窗口与文件","Ctrl+Shift+E",False),
    ("import","导入","窗口与文件","Ctrl+Shift+I",False),
]
DEFAULTS = {i: k for i, _, _, k, _ in SPECS}
EDITOR_IDS = {i for i, _, _, _, local in SPECS if local}
PORTABLE = QKeySequence.SequenceFormat.PortableText
RESERVED = {"Ctrl+A","Ctrl+C","Ctrl+X","Ctrl+V","Esc","Return","Enter","Tab","Backspace","Del","Delete","Ctrl+Shift+Z","Alt+F4"}


def canonical(value):
    return QKeySequence.fromString(str(value), PORTABLE).toString(PORTABLE)


def validate(mapping):
    used = {}
    for key, label, _, _, _ in SPECS:
        raw = mapping.get(key, "")
        seq = QKeySequence.fromString(str(raw), PORTABLE)
        value = seq.toString(PORTABLE)
        if not raw:
            if key == 'focus':
                raise ValueError('全屏专注模式必须保留退出快捷键')
            continue
        if not value or seq.count() != 1:
            raise ValueError(label + "：仅支持单组有效快捷键")
        if value in RESERVED:
            raise ValueError(label + "：该按键为系统或基础编辑保留")
        # Avoid swallowing ordinary typing or cursor navigation.
        combo = seq[0]
        if not combo.keyboardModifiers() and not (Qt.Key.Key_F1 <= combo.key() <= Qt.Key.Key_F35):
            raise ValueError(label + "：请使用功能键或带修饰键的组合键")
        if value in used:
            raise ValueError(label + " 与 " + used[value] + " 的快捷键冲突：" + value)
        used[value] = label


class Picker(QDialog):
    def __init__(self, window, title, entries):
        super().__init__(window)
        self.setWindowTitle(title)
        self.resize(440, 370)
        self.entries = entries
        self.result_value = None
        layout = QVBoxLayout(self)
        self.input = QLineEdit()
        self.input.setPlaceholderText("输入关键词筛选")
        self.list = QListWidget()
        layout.addWidget(self.input)
        layout.addWidget(self.list, 1)
        self.input.textChanged.connect(self.populate)
        self.input.returnPressed.connect(self.choose)
        self.list.itemDoubleClicked.connect(lambda _: self.choose())
        self.list.itemActivated.connect(lambda _: self.choose())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.choose)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.populate("")
        self.input.setFocus()

    def populate(self, query):
        self.list.clear()
        for label, value in self.entries:
            if query.casefold() in label.casefold():
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, value)
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def choose(self):
        item = self.list.currentItem()
        if item:
            self.result_value = item.data(Qt.ItemDataRole.UserRole)
            self.accept()


def quick_open(w):
    entries = []
    for nid, info in w.notes_index.items():
        if info.get("type") != "note":
            continue
        path = [info.get("title", "未命名")]
        seen = {nid}
        parent = info.get("parent")
        while parent in w.notes_index and parent not in seen:
            seen.add(parent)
            p = w.notes_index[parent]
            path.insert(0, p.get("title", "未命名"))
            parent = p.get("parent")
        entries.append((" / ".join(path), nid))
    d = Picker(w, "快速打开笔记", sorted(entries))
    if d.exec() == QDialog.DialogCode.Accepted:
        w.open_note_exclusive(d.result_value)


def goto_heading(w):
    e = w.current_editor()
    if e is None:
        return
    entries = []
    b = e.document().begin()
    while b.isValid():
        level = e.heading_level(b)
        if level:
            entries.append(("  " * (level - 1) + "H%d  %s" % (level, b.text()), b.position()))
        elif b.text().strip() and not edit.fold_break_level(b):
            entries.append(("段落 %d  %s" % (b.blockNumber() + 1, b.text()[:60]), b.position()))
        b = b.next()
    d = Picker(w, "跳转到标题或段落", entries)
    if d.exec() == QDialog.DialogCode.Accepted and w.current_editor() is e:
        from PySide6.QtGui import QTextCursor
        e.expand_for_position(d.result_value)
        c = QTextCursor(e.document())
        c.setPosition(d.result_value)
        e.setTextCursor(c)
        e.ensureCursorVisible()
        e.setFocus()


def focus_mode(w):
    state = getattr(w, "_focus_mode_state", None)
    if state is None:
        widgets = [w.titlebar, w.sidebar, w.sidebar_rail, w.format_toolbar]
        state = (w.geometry(), w.windowState(), [(x, not x.isHidden()) for x in widgets],
                 w.edge_timer.isActive())
        w._focus_mode_state = state
        w.edge_timer.stop()
        for widget, _ in state[2]:
            blocked = widget.blockSignals(True)
            widget.hide()
            widget.blockSignals(blocked)
        w.showFullScreen()
        w.status.setText("专注模式：再次按全屏快捷键退出")
    else:
        geometry, window_state, widgets, timer_active = state
        w._focus_mode_state = None
        w.showNormal()
        w.setGeometry(geometry)
        w.setWindowState(window_state)
        for widget, visible in widgets:
            blocked = widget.blockSignals(True)
            widget.setVisible(visible)
            widget.blockSignals(blocked)
        if timer_active:
            w.edge_timer.start()
        w.status.setText("已退出专注模式")


class ShortcutDialog(QDialog):
    def __init__(self, manager):
        super().__init__(manager.window)
        self.manager = manager
        self.setWindowTitle("快捷键设置")
        self.resize(520, 580)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("点击快捷键框后按组合键。清空表示禁用；保存前自动检查冲突。"))
        self.category = QComboBox()
        self.category.addItems(["全部"] + list(dict.fromkeys(x[2] for x in SPECS)))
        layout.addWidget(self.category)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        form = QFormLayout(content)
        self.fields = {}
        self.labels = {}
        for key, label, category, _, _ in SPECS:
            row = QHBoxLayout()
            field = QKeySequenceEdit(QKeySequence(manager.mapping[key]))
            if hasattr(field, "setMaximumSequenceLength"):
                field.setMaximumSequenceLength(1)
            clear = QPushButton("清空")
            clear.clicked.connect(field.clear)
            row.addWidget(field, 1)
            row.addWidget(clear)
            holder = QWidget()
            holder.setLayout(row)
            lab = QLabel(label)
            form.addRow(lab, holder)
            self.fields[key] = field
            self.labels[key] = (lab, holder, category)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        self.category.currentTextChanged.connect(self.filter_rows)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        help_button = buttons.addButton("快捷键说明", QDialogButtonBox.ButtonRole.HelpRole)
        help_button.clicked.connect(self.show_help)
        reset = buttons.addButton("恢复默认", QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(self.reset)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def show_help(self):
        from shortcut_help import ShortcutHelpDialog
        ShortcutHelpDialog(self.manager, SPECS, parent=self, allow_settings=False).exec()

    def filter_rows(self, category):
        for lab, holder, group in self.labels.values():
            visible = category == "全部" or group == category
            lab.setVisible(visible)
            holder.setVisible(visible)

    def reset(self):
        for key, field in self.fields.items():
            field.setKeySequence(QKeySequence(DEFAULTS[key]))

    def save(self):
        mapping = {k: f.keySequence().toString(PORTABLE) for k, f in self.fields.items()}
        try:
            self.manager.save(mapping)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "无法保存快捷键", str(exc))
            return
        self.accept()


class ShortcutManager(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.mapping = DEFAULTS.copy()
        try:
            data = json.loads(FILE.read_text(encoding="utf-8"))
            candidate = {k: str(data.get(k, v)) for k, v in DEFAULTS.items()}
            validate(candidate)
            self.mapping = candidate
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.actions = {}
        for key, label, _, _, local in SPECS:
            if local:
                continue
            action = QAction(label, window)
            action.triggered.connect(lambda checked=False, k=key: self.invoke(k))
            window.addAction(action)
            self.actions[key] = action
        window.find_action = self.actions["find"]
        self.update_actions()
        QApplication.instance().installEventFilter(self)
        # Keep a mouse-accessible settings entry even if F1 is remapped.
        window.titlebar.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        settings = QAction("快捷键设置…", window.titlebar)
        settings.triggered.connect(self.show_settings)
        window.titlebar.addAction(settings)
        help_action = QAction("快捷键说明…", window.titlebar)
        help_action.triggered.connect(self.show_help)
        window.titlebar.addAction(help_action)
        self.help_action = help_action
        window.titlebar.setToolTip("右键标题栏可打开快捷键说明与设置")

    def update_actions(self):
        for key, action in self.actions.items():
            action.setShortcut(QKeySequence(self.mapping[key]))
        d = getattr(self.window, "find_dialog", None)
        if d is not None and hasattr(d, "sync_shortcuts"):
            d.sync_shortcuts()

    def save(self, mapping):
        validate(mapping)
        atomic_write_text(FILE, json.dumps(mapping, ensure_ascii=False, indent=2))
        self.mapping = mapping.copy()
        self.update_actions()

    def show_help(self):
        from shortcut_help import ShortcutHelpDialog
        dialog = ShortcutHelpDialog(self, SPECS)
        dialog.exec()
        if dialog.open_settings_requested:
            self.show_settings()

    def show_settings(self):
        ShortcutDialog(self).exec()

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        e = self.window.current_editor()
        focus = QApplication.focusWidget()
        if e is None or focus is None or not (focus is e or e.isAncestorOf(focus)):
            return False
        key = QKeySequence(event.keyCombination()).toString(PORTABLE)
        command = next((k for k in self.mapping if self.mapping[k] and canonical(self.mapping[k]) == key), None)
        # Suppress the old managed native editing keys if they were remapped.
        if command is None and key not in {canonical(DEFAULTS[k]) for k in EDITOR_IDS}:
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
        elif command is not None:
            self.invoke(command)
        return True

    def invoke(self, key):
        w = self.window
        # Directory and formatting actions need their visible controls.
        # Restore the normal layout first rather than altering focus-mode state.
        if key in ("directory_search", "sidebar", "format") and getattr(w, "_focus_mode_state", None) is not None:
            focus_mode(w)
        e = w.current_editor()
        if key in EDITOR_IDS and (e is None or e.isReadOnly()):
            return
        if key in ("bold","italic","underline"):
            edit.character_style(w, key)
        elif key == "undo":
            e.undo()
        elif key == "redo":
            e.redo()
        elif key == "plain_paste":
            edit.paste_plain(w)
        elif key == "clear_format":
            edit.clear_format(w)
        elif key in ("duplicate","delete","move_up","move_down"):
            edit.paragraph_command(w, {"move_up":"up","move_down":"down"}.get(key,key))
        elif key in ("size_up","size_down"):
            edit.change_size(w, 1 if key == "size_up" else -1)
        elif key in ("body","h1","h2","h3"):
            w.apply_heading_level({"body":0,"h1":1,"h2":2,"h3":3}[key])
        elif key.startswith("outline"):
            edit.set_outline(w, int(key[-1]))
        elif key == "collapse":
            edit.collapse_all(w)
        elif key in ("find_next","find_previous","find_previous_legacy"):
            d = getattr(w, "find_dialog", None)
            if d is not None and d.input.text():
                if not d.isVisible():
                    d.show()
                d.navigate(key != "find_next")
            elif key == "find_next":
                w.search_next_match()
            else:
                w.search_previous_match()
        else:
            commands = {
                "find": w.show_find_dialog,
                "replace": lambda: w.show_find_dialog(replace=True),
                "directory_search": w.focus_directory_search,
                "goto": lambda: goto_heading(w),
                "fold": w.toggle_current_heading_fold,
                "expand": w.expand_all_headings,
                "new_note": w.create_new_note,
                "save": w.save_current_note,
                "close_note": lambda: w.close_tab(w.tabs.currentIndex()) if e else None,
                "quick_open": lambda: quick_open(w),
                "new_folder": w.create_new_folder,
                "sidebar": lambda: w.titlebar.sidebar_btn.toggle(),
                "format": lambda: w.titlebar.format_btn.toggle(),
                "backup": lambda: w.create_backup(reason="manual", notify=True),
                "rename": w.rename_selected_note,
                "focus": lambda: focus_mode(w),
                "settings": self.show_settings,
                "capture": w.start_capture,
                "export": w.export_current_note,
                "import": w.import_note_file,
            }
            if key in commands:
                commands[key]()


def install_shortcuts(window):
    window.shortcut_manager = ShortcutManager(window)
