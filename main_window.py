# -*- coding: utf-8 -*-
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QSizeGrip, QTreeWidget, QSplitter, QTabWidget, QComboBox,
    QAbstractItemView, QFontComboBox, QSpinBox, QToolButton, QSizePolicy
)
from config import DISPLAY_NAME
from widgets import TitleBar, SearchLineEdit
from mixin_search import SearchMixin
from mixin_notes import NotesMixin
from mixin_save import SaveCaptureMixin
from mixin_window import WindowMixin
from mixin_format import FormatMixin


class MainWindow(SearchMixin, NotesMixin, SaveCaptureMixin, WindowMixin, FormatMixin, QMainWindow):
    SNAP_DISTANCE = 22
    HIDDEN_STRIP = 7

    def __init__(self):
        super().__init__()
        self.edge = None
        self.is_edge_hidden = False
        self.last_inside_time = time.time()
        self.snip = None
        self.notes_index = {}
        self.open_editors = {}
        self.search_positions = {}
        self.search_indices = {}
        self.tree_items = {}

        self.setWindowTitle(DISPLAY_NAME)
        self.setMinimumSize(430, 300)
        self.resize(980, 700)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)

        root = QWidget()
        root.setObjectName("root")
        root.setStyleSheet("""
            QWidget#root {
                background: #fbfbfb;
                border: 1px solid #cfcfcf;
            }
        """)
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.titlebar = TitleBar(self)
        outer.addWidget(self.titlebar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        # Persistent sidebar toggle, independent of the title bar and splitter.
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(0)
        self.sidebar_rail = QToolButton()
        self.sidebar_rail.setObjectName("sidebarRail")
        self.sidebar_rail.setFixedWidth(18)
        self.sidebar_rail.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.sidebar_rail.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.sidebar_rail.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_rail.setStyleSheet("""
            QToolButton#sidebarRail {
                background: #f1f4f8; border: none;
                border-right: 1px solid #dce3ec; padding: 0;
            }
            QToolButton#sidebarRail:hover { background: #dce8f7; }
            QToolButton#sidebarRail:pressed { background: #c8d9ee; }
        """)
        self.sidebar_rail.clicked.connect(
            lambda: self.titlebar.sidebar_btn.setChecked(not self.titlebar.sidebar_btn.isChecked())
        )
        self.titlebar.sidebar_btn.toggled.connect(self.sync_sidebar_rail)
        content_row.addWidget(self.sidebar_rail)
        content_row.addWidget(self.splitter, 1)
        outer.addLayout(content_row, 1)

        self.sidebar = QWidget()
        self.sidebar.setMinimumWidth(210)
        self.sidebar.setMaximumWidth(380)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(8, 8, 8, 8)
        sidebar_layout.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.search_box = SearchLineEdit()
        self.search_box.setPlaceholderText("搜索标题或正文…")
        self.search_box.setClearButtonEnabled(True)
        self.search_prev_btn = QPushButton("↑")
        self.search_prev_btn.setFixedWidth(34)
        self.search_prev_btn.setToolTip("上一个匹配  Shift+Enter")
        self.search_next_btn = QPushButton("↓")
        self.search_next_btn.setFixedWidth(34)
        self.search_next_btn.setToolTip("下一个匹配  Enter")
        search_row.addWidget(self.search_box, 1)
        search_row.addWidget(self.search_prev_btn)
        search_row.addWidget(self.search_next_btn)
        sidebar_layout.addLayout(search_row)

        create_row = QHBoxLayout()
        self.sidebar_new_btn = QPushButton("+ 笔记")
        self.folder_btn = QPushButton("+ 文件夹")
        create_row.addWidget(self.sidebar_new_btn)
        create_row.addWidget(self.folder_btn)
        sidebar_layout.addLayout(create_row)

        manage_row = QHBoxLayout()
        self.rename_btn = QPushButton("重命名")
        self.delete_btn = QPushButton("删除")
        manage_row.addWidget(self.rename_btn)
        manage_row.addWidget(self.delete_btn)
        sidebar_layout.addLayout(manage_row)

        self.note_list = QTreeWidget()
        self.note_list.setHeaderHidden(True)
        self.note_list.setIndentation(18)
        self.note_list.setAnimated(True)
        self.note_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.note_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.note_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.note_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.note_list.setStyleSheet("""
            QTreeWidget {
                border: 1px solid #d8d8d8;
                background: #f7f7f7;
                outline: none;
            }
            QTreeWidget::item {
                min-height: 28px;
                padding: 3px 5px;
            }
            QTreeWidget::item:selected {
                background: #dbeafe;
                color: #111;
            }
        """)
        sidebar_layout.addWidget(self.note_list, 1)
        self.splitter.addWidget(self.sidebar)

        editor_panel = QWidget()
        editor_layout = QVBoxLayout(editor_panel)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(0)

        format_bar = QWidget()
        format_bar.setFixedHeight(42)
        format_bar.setStyleSheet("""
            QWidget { background: #f3f3f3; border-bottom: 1px solid #dddddd; }
            QComboBox, QFontComboBox, QSpinBox { padding: 4px 6px; }
            QPushButton { padding: 4px 8px; }
            QLabel { color: #555; }
        """)
        format_layout = QHBoxLayout(format_bar)
        format_layout.setContentsMargins(8, 4, 8, 4)
        format_layout.setSpacing(5)

        format_layout.addWidget(QLabel("段落"))
        self.heading_combo = QComboBox()
        self.heading_combo.addItems(["正文", "H1 一级标题", "H2 二级标题", "H3 三级标题"])
        self.heading_combo.setToolTip("Ctrl+0 正文 / Ctrl+1~3 标题")
        self.heading_combo.setMinimumWidth(110)
        format_layout.addWidget(self.heading_combo)

        format_layout.addWidget(QLabel("字体"))
        self.font_combo = QFontComboBox()
        self.font_combo.setMinimumWidth(135)
        self.font_combo.setMaximumWidth(190)
        self.font_combo.setToolTip("修改选中文字的字体；没有选区时修改后续输入字体")
        format_layout.addWidget(self.font_combo)

        self.font_size_box = QSpinBox()
        self.font_size_box.setRange(6, 96)
        self.font_size_box.setValue(11)
        self.font_size_box.setSuffix(" pt")
        self.font_size_box.setFixedWidth(72)
        self.font_size_box.setToolTip("文字字号")
        format_layout.addWidget(self.font_size_box)

        self.text_color_btn = QPushButton("颜色")
        self.text_color_btn.setToolTip("修改文字颜色")
        self.text_color_btn.setFixedWidth(58)
        format_layout.addWidget(self.text_color_btn)

        self.fold_btn = QPushButton("折叠/展开")
        self.fold_btn.setToolTip("折叠或展开当前标题  Ctrl+Alt+[")
        self.expand_all_btn = QPushButton("全部展开")
        self.expand_all_btn.setToolTip("展开当前笔记全部标题  Ctrl+Alt+]")
        format_layout.addWidget(self.fold_btn)
        format_layout.addWidget(self.expand_all_btn)
        format_layout.addStretch()
        editor_layout.addWidget(format_bar)

        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        editor_layout.addWidget(self.tabs)

        self.splitter.addWidget(editor_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([255, 725])

        bottom = QWidget()
        bottom.setFixedHeight(26)
        bottom_layout = QHBoxLayout(bottom)
        bottom_layout.setContentsMargins(10, 0, 2, 1)
        self.status = QLabel("自动保存已开启")
        self.status.setStyleSheet("color: #777; font-size: 12px;")
        bottom_layout.addWidget(self.status)
        bottom_layout.addStretch()
        from quote_aid import read_enabled, LEGEND
        self.quote_aid_btn = QPushButton("引号辅助", bottom)
        self.quote_aid_btn.setObjectName("quoteAidButton")
        self.quote_aid_btn.setCheckable(True)
        self.quote_aid_btn.setChecked(read_enabled())
        self.quote_aid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quote_aid_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.quote_aid_btn.setToolTip(LEGEND)
        self.quote_aid_btn.setStyleSheet("""
            QPushButton#quoteAidButton {
                border: none; background: transparent;
                color: #64748b; padding: 2px 7px; font-size: 12px;
            }
            QPushButton#quoteAidButton:checked {
                background: #e6edf6; border-radius: 4px; color: #254f85;
            }
            QPushButton#quoteAidButton:hover {
                background: #dbe7f5; border-radius: 4px;
            }
        """)
        self.quote_aid_btn.toggled.connect(self.toggle_quote_aid)
        bottom_layout.addWidget(self.quote_aid_btn)
        self.shortcut_help_btn = QPushButton("快捷键说明", bottom)
        self.shortcut_help_btn.setObjectName("shortcutHelpButton")
        self.shortcut_help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shortcut_help_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.shortcut_help_btn.setToolTip("查看全部快捷键及使用方法")
        self.shortcut_help_btn.setStyleSheet("""
            QPushButton#shortcutHelpButton {
                border: none; background: transparent;
                color: #526b8a; padding: 2px 8px; font-size: 12px;
            }
            QPushButton#shortcutHelpButton:hover {
                background: #e6edf6; border-radius: 4px; color: #254f85;
            }
        """)
        self.shortcut_help_btn.clicked.connect(lambda: self.shortcut_manager.show_help())
        bottom_layout.addWidget(self.shortcut_help_btn)
        self.grip = QSizeGrip(bottom)
        self.grip.setFixedSize(20, 20)
        bottom_layout.addWidget(self.grip)
        outer.addWidget(bottom)

        self.autosave_timer = QTimer(self)
        self.autosave_timer.setSingleShot(True)
        self.autosave_timer.setInterval(800)
        self.autosave_timer.timeout.connect(self.save_all_open_notes)

        self.edge_timer = QTimer(self)
        self.edge_timer.setInterval(120)
        self.edge_timer.timeout.connect(self.check_edge_behavior)
        self.edge_timer.start()

        self.sidebar_new_btn.clicked.connect(self.create_new_note)
        self.folder_btn.clicked.connect(self.create_new_folder)
        self.rename_btn.clicked.connect(self.rename_selected_note)
        self.delete_btn.clicked.connect(self.delete_selected_note)
        self.search_box.textChanged.connect(self.on_search_text_changed)
        self.search_box.search_next.connect(self.search_next_match)
        self.search_box.search_previous.connect(self.search_previous_match)
        self.search_prev_btn.clicked.connect(self.search_previous_match)
        self.search_next_btn.clicked.connect(self.search_next_match)
        self.note_list.itemClicked.connect(self.open_note_from_item)
        self.note_list.customContextMenuRequested.connect(self.show_note_context_menu)
        self.note_list.itemExpanded.connect(self.on_tree_item_expanded)
        self.note_list.itemCollapsed.connect(self.on_tree_item_collapsed)
        self.note_list.model().rowsMoved.connect(self.sync_tree_hierarchy)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.sync_list_selection_to_tab)
        self.tabs.currentChanged.connect(self.sync_heading_combo)
        self.tabs.currentChanged.connect(self.sync_text_format_controls)
        self.tabs.currentChanged.connect(self.sync_quote_aid_button)

        self.heading_combo.activated.connect(self.apply_heading_level)
        self.font_combo.currentFontChanged.connect(self.apply_font_family)
        self.font_size_box.valueChanged.connect(self.apply_font_size)
        self.text_color_btn.clicked.connect(self.choose_text_color)
        self.fold_btn.clicked.connect(self.toggle_current_heading_fold)
        self.expand_all_btn.clicked.connect(self.expand_all_headings)

        self._last_sidebar_width = 255
        self.create_resize_handles()

        self.install_shortcuts()
        self.load_settings()
        self.sync_sidebar_rail(self.titlebar.sidebar_btn.isChecked())
        self.load_index()
        self.migrate_legacy_note()
        self.refresh_note_list()
        self.open_initial_note()

    def toggle_quote_aid(self, enabled):
        from quote_aid import write_enabled
        for editor in self.open_editors.values():
            editor.set_quote_aid_enabled(enabled)
        try:
            write_enabled(enabled)
        except OSError as exc:
            self.status.setText("引号辅助设置保存失败：" + str(exc))
        self.sync_quote_aid_button()

    def sync_quote_aid_button(self, *args):
        from quote_aid import LEGEND
        button = self.quote_aid_btn
        editor = self.current_editor()
        enabled = button.isChecked()
        suspect = editor.quote_aid.suspect_count if enabled and editor is not None else 0
        straight = editor.quote_aid.straight_count if enabled and editor is not None else 0
        button.setText("引号辅助 · %d" % suspect if suspect else "引号辅助")
        detail = "\n当前笔记：%d 个疑似未配对符号；%d 个英文直双引号。" % (suspect, straight)
        button.setToolTip(("已开启" if enabled else "已关闭") + " · 点击切换\n" + LEGEND + (detail if enabled else ""))

    def sync_sidebar_rail(self, visible):
        self.sidebar_rail.setArrowType(Qt.ArrowType.LeftArrow if visible else Qt.ArrowType.RightArrow)
        label = "收起目录" if visible else "展开目录"
        self.sidebar_rail.setToolTip(label + "  Ctrl+Shift+L")
        self.sidebar_rail.setAccessibleName(label)

    def install_shortcuts(self):
        from shortcut_manager import install_shortcuts
        install_shortcuts(self)
