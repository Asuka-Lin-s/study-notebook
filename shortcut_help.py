# -*- coding: utf-8 -*-
"""Read-only shortcut reference generated from the active shortcut registry."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QComboBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView, QPushButton,
)

DESCRIPTIONS = {
    "bold": "切换选中文字或后续输入的加粗状态。",
    "italic": "切换斜体。",
    "underline": "切换下划线。",
    "undo": "撤销最近一次正文编辑。",
    "redo": "重做已撤销的编辑。",
    "plain_paste": "仅粘贴剪贴板文字，不保留来源的富文本样式。",
    "clear_format": "恢复字符默认样式，保留标题层级和图片。",
    "duplicate": "复制光标所在的普通正文段落。",
    "delete": "删除光标所在的普通正文段落。",
    "move_up": "与上一普通正文段落交换位置。",
    "move_down": "与下一普通正文段落交换位置。",
    "size_up": "字号增加 1 pt。",
    "size_down": "字号减少 1 pt。",
    "find": "打开正文查找；有选区时预填，无选区时清空。",
    "replace": "打开当前笔记的查找替换；全部替换需确认，可整体撤销。",
    "directory_search": "打开左侧目录搜索，筛选所有笔记。",
    "find_next": "循环定位到下一处匹配。",
    "find_previous": "循环定位到上一处匹配。",
    "find_previous_legacy": "上一处匹配的兼容快捷键。",
    "goto": "按标题或段落文字筛选并跳转。",
    "body": "将当前段落或选区转换为正文。",
    "h1": "转换为一级标题。",
    "h2": "转换为二级标题。",
    "h3": "转换为三级标题。",
    "fold": "折叠或展开光标所在标题的内容。",
    "expand": "退出大纲模式，展开当前笔记所有标题。",
    "collapse": "折叠当前笔记所有标题。",
    "outline1": "仅显示一级标题，临时只读浏览。",
    "outline2": "显示一级、二级标题，临时只读浏览。",
    "outline3": "显示全部标题并隐藏正文，临时只读浏览。",
    "new_note": "新建笔记。",
    "save": "立即保存当前笔记。",
    "close_note": "保存并关闭当前笔记。",
    "quick_open": "按笔记名称或目录路径快速打开笔记。",
    "new_folder": "新建文件夹。",
    "sidebar": "切换左侧目录显示状态。",
    "format": "切换正文格式工具栏显示状态。",
    "backup": "立即创建 ZIP 备份。",
    "rename": "重命名目录中选中的笔记或文件夹。",
    "focus": "进入或退出全屏专注模式，退出时恢复原布局。",
    "settings": "打开快捷键设置，可改绑、禁用和恢复默认。",
    "capture": "开始区域截图。",
    "export": "导出笔记。",
    "import": "导入 HTML 或 TXT 笔记。",
}

FIXED_ROWS = [
    ("全选", "Ctrl+A", "选择当前编辑区域的全部内容。"),
    ("复制", "Ctrl+C", "复制选区。"),
    ("剪切", "Ctrl+X", "剪切选区。"),
    ("粘贴", "Ctrl+V", "粘贴文字、富文本或图片。"),
    ("查找下一个", "Enter", "仅在查找输入框内有效。"),
    ("查找上一个", "Shift+Enter", "仅在查找输入框内有效。"),
    ("关闭对话框", "Esc", "退出查找或其他支持 Esc 的对话框。"),
]


class ShortcutHelpDialog(QDialog):
    def __init__(self, manager, specs, parent=None, allow_settings=True):
        super().__init__(parent or manager.window)
        self.manager = manager
        self.specs = specs
        self.open_settings_requested = False
        self.setWindowTitle("快捷键说明")
        self.resize(740, 540)
        self.setMinimumSize(400, 330)
        layout = QVBoxLayout(self)
        title = QLabel("快捷键说明")
        title.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(title)
        intro = QLabel("下表显示当前实际生效的快捷键。更改绑定后，本说明会自动更新。")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        filters = QHBoxLayout()
        self.category = QComboBox()
        self.category.addItems(["全部"] + list(dict.fromkeys(s[2] for s in specs)) + ["基础操作"])
        self.query = QLineEdit()
        self.query.setPlaceholderText("搜索功能、快捷键或说明")
        self.query.setClearButtonEnabled(True)
        filters.addWidget(self.category)
        filters.addWidget(self.query, 1)
        layout.addLayout(filters)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["功能", "当前快捷键", "使用说明"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        self.note = QLabel("提示：段落移动、复制、删除只适用于普通可见正文；大纲模式下禁止编辑，退出后恢复。")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        bottom = QHBoxLayout()
        self.count = QLabel()
        bottom.addWidget(self.count)
        bottom.addStretch()
        if allow_settings:
            settings = QPushButton("自定义快捷键…")
            settings.clicked.connect(self.go_settings)
            bottom.addWidget(settings)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self.category.currentTextChanged.connect(self.refresh)
        self.query.textChanged.connect(self.refresh)
        self.refresh()

    def go_settings(self):
        self.open_settings_requested = True
        self.accept()

    def refresh(self, *args):
        category = self.category.currentText()
        query = self.query.text().strip().casefold()
        rows = [(label, self.manager.mapping.get(key, "") or "未设置",
                 DESCRIPTIONS.get(key, label), group, default)
                for key, label, group, default, _ in self.specs]
        rows += [(label, key, desc, "基础操作", key) for label, key, desc in FIXED_ROWS]
        rows = [row for row in rows if (category == "全部" or row[3] == category)
                and query in " ".join(row[:4]).casefold()]
        self.table.setRowCount(len(rows))
        for i, (label, key, desc, group, default) in enumerate(rows):
            for j, value in enumerate((label, key, desc)):
                item = QTableWidgetItem(value)
                if j == 1:
                    item.setToolTip("默认：" + default)
                self.table.setItem(i, j, item)
        self.table.resizeRowsToContents()
        self.count.setText("共 %d 项" % len(rows))
