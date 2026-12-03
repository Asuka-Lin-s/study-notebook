# -*- coding: utf-8 -*-
"""把正文格式栏改成可停靠、可悬浮、可隐藏的 QToolBar。"""
import json
import base64
from safe_storage import atomic_write_text
from PySide6.QtCore import Qt, QByteArray
from PySide6.QtWidgets import QToolBar, QLabel, QPushButton
from config import SETTINGS_FILE
from main_window import MainWindow


_original_init = MainWindow.__init__
_original_save_settings = MainWindow.save_settings


def _read_toolbar_state():
    try:
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return (
                bool(data.get("format_toolbar_visible", True)),
                data.get("format_toolbar_state", ""),
            )
    except Exception:
        pass
    return True, ""


def _save_settings_with_toolbar(self):
    if getattr(self, '_focus_mode_state', None) is not None:
        return
    _original_save_settings(self)
    if not hasattr(self, "format_toolbar"):
        return
    try:
        data = {}
        if SETTINGS_FILE.exists():
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        data["format_toolbar_visible"] = not self.format_toolbar.isHidden()
        data["format_toolbar_floating"] = self.format_toolbar.isFloating()
        data["format_toolbar_state"] = base64.b64encode(bytes(self.saveState())).decode("ascii")
        atomic_write_text(SETTINGS_FILE, json.dumps(data, ensure_ascii=False, indent=2))
    except Exception:
        pass


def _floating_init(self, *args, **kwargs):
    visible, saved_state = _read_toolbar_state()
    _original_init(self, *args, **kwargs)

    # 原来的固定格式栏只是控件容器；把控件迁移到 QToolBar 后移除它。
    old_bar = self.heading_combo.parentWidget()
    if old_bar is None:
        return
    old_layout_parent = old_bar.parentWidget()
    old_layout = old_layout_parent.layout() if old_layout_parent else None

    toolbar = QToolBar("正文格式", self)
    toolbar.setObjectName("formatToolbar")
    toolbar.setMovable(True)
    toolbar.setFloatable(True)
    toolbar.setAllowedAreas(
        Qt.ToolBarArea.TopToolBarArea |
        Qt.ToolBarArea.BottomToolBarArea |
        Qt.ToolBarArea.LeftToolBarArea |
        Qt.ToolBarArea.RightToolBarArea
    )
    toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    toolbar.setStyleSheet("""
        QToolBar#formatToolbar {
            spacing: 6px;
            padding: 6px 10px;
            background: #f8fafc;
            border: none;
            border-bottom: 1px solid #dbe2ea;
        }
        QToolBar#formatToolbar::separator {
            background: #dbe2ea;
            width: 1px; height: 1px;
            margin: 4px 3px;
        }
        QToolBar#formatToolbar QLabel {
            color: #667085; font-size: 12px; padding: 0 1px;
        }
        QToolBar#formatToolbar QComboBox,
        QToolBar#formatToolbar QFontComboBox,
        QToolBar#formatToolbar QSpinBox {
            background: #ffffff;
            color: #344054;
            border: 1px solid #d7dfe9;
            border-radius: 5px;
            padding: 4px 7px;
            min-height: 20px;
        }
        QToolBar#formatToolbar QComboBox:hover,
        QToolBar#formatToolbar QSpinBox:hover {
            border-color: #9db5d2;
        }
        QToolBar#formatToolbar QPushButton {
            background: #ffffff; color: #344054;
            border: 1px solid #d7dfe9; border-radius: 5px;
            padding: 4px 9px; min-height: 20px;
        }
        QToolBar#formatToolbar QPushButton:hover {
            background: #eaf1fa; border-color: #9db5d2;
        }
        QToolBar#formatToolbar QPushButton:pressed {
            background: #dce8f7;
        }
        QToolBar#formatToolbar QToolButton:hover {
            background: #eaf1fa; border-radius: 4px;
        }
    """)

    # QToolBar 在空间不足时会自动出现 » 扩展按钮，不会增加高度。
    self.heading_combo.setParent(toolbar)
    self.heading_combo.setMinimumWidth(110)
    self.heading_combo.setToolTip("段落样式 · Ctrl+0 / 1 / 2 / 3")
    toolbar.addWidget(self.heading_combo)

    toolbar.addSeparator()
    self.font_combo.setParent(toolbar)
    self.font_combo.setMinimumWidth(125)
    self.font_combo.setMaximumWidth(175)
    toolbar.addWidget(self.font_combo)

    self.font_size_box.setParent(toolbar)
    self.font_size_box.setFixedWidth(74)
    toolbar.addWidget(self.font_size_box)

    self.text_color_btn.setParent(toolbar)
    toolbar.addWidget(self.text_color_btn)

    from paragraph_spacing import show_spacing_dialog
    self.spacing_btn = QPushButton("间距", toolbar)
    self.spacing_btn.setToolTip("调整段前、段后、行距；统一当前笔记的标题间距")
    self.spacing_btn.clicked.connect(lambda: show_spacing_dialog(self))
    toolbar.addWidget(self.spacing_btn)

    toolbar.addSeparator()
    self.fold_btn.setParent(toolbar)
    self.fold_btn.setText("折叠 / 展开")
    toolbar.addWidget(self.fold_btn)

    self.expand_all_btn.setParent(toolbar)
    toolbar.addWidget(self.expand_all_btn)

    if old_layout is not None:
        old_layout.removeWidget(old_bar)
    old_bar.hide()
    old_bar.deleteLater()

    self.addToolBar(Qt.ToolBarArea.TopToolBarArea, toolbar)
    self.format_toolbar = toolbar

    # 标题栏始终留一个“格式”开关；工具栏隐藏后也能随时叫回来。
    format_btn = QPushButton("格式", self.titlebar)
    format_btn.setCheckable(True)
    format_btn.setToolTip("显示/隐藏正文格式栏；格式栏也可以拖出窗口悬浮")
    self.titlebar.layout().insertWidget(
        max(0, self.titlebar.layout().indexOf(self.titlebar.sidebar_btn)),
        format_btn,
    )
    self.titlebar.format_btn = format_btn

    format_btn.toggled.connect(toolbar.setVisible)
    toolbar.visibilityChanged.connect(format_btn.setChecked)
    toolbar.visibilityChanged.connect(lambda _=False: self.save_settings())
    toolbar.topLevelChanged.connect(lambda _=False: self.save_settings())

    format_btn.blockSignals(True)
    format_btn.setChecked(visible)
    format_btn.blockSignals(False)
    toolbar.setVisible(visible)

    # 恢复悬浮状态。位置由 Qt 自己选择，避免保存无效的屏幕坐标。
    if saved_state:
        try:
            self.restoreState(QByteArray(base64.b64decode(saved_state, validate=True)))
        except (ValueError, TypeError):
            pass
    toolbar.setVisible(visible)
    format_btn.setChecked(visible)

    self.format_toolbar_toggle_action = toolbar.toggleViewAction()


MainWindow.save_settings = _save_settings_with_toolbar
MainWindow.__init__ = _floating_init
