"""设置 · 全局快捷键面板。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..hotkeys import HotkeySettings
from ..ui_theme import FAILED, TEXT_MUTED, set_themed_style
from .hotkey_edit import HotkeyEdit


class HotkeyPanel(QWidget):
    """全局快捷键录制、保存与行为说明。"""

    recording_changed = Signal(bool)
    save_requested = Signal()
    reset_requested = Signal()

    def __init__(self, settings: HotkeySettings, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        panel = QGroupBox("全局快捷键")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(18, 16, 18, 18)
        panel_layout.setSpacing(16)

        hint = QLabel(
            "GardenPilot 运行期间，游戏全屏或窗口未激活时也能使用快捷键。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        panel_layout.addWidget(hint)

        self.enabled_check = QCheckBox("启用全局快捷键")
        self.enabled_check.setChecked(bool(settings.enabled))
        panel_layout.addWidget(self.enabled_check)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)

        self.toggle_edit = HotkeyEdit()
        self.toggle_edit.setAccessibleName("启动或停止快捷键")
        self.toggle_edit.set_hotkey(settings.toggle)
        form.addWidget(QLabel("启动 / 停止"), 0, 0)
        form.addLayout(self._binding_row(self.toggle_edit), 0, 1)
        toggle_hint = QLabel("空闲时启动任务，执行中或等待时停止全部任务并清空队列。")
        toggle_hint.setObjectName("hint")
        toggle_hint.setWordWrap(True)
        form.addWidget(toggle_hint, 1, 1)

        self.stop_edit = HotkeyEdit()
        self.stop_edit.setAccessibleName("仅停止快捷键")
        self.stop_edit.set_hotkey(settings.stop)
        form.addWidget(QLabel("仅停止"), 2, 0)
        form.addLayout(self._binding_row(self.stop_edit), 2, 1)
        stop_hint = QLabel("停止运行中的任务，取消等待和排队。此键始终不会启动任务。")
        stop_hint.setObjectName("hint")
        stop_hint.setWordWrap(True)
        form.addWidget(stop_hint, 3, 1)
        panel_layout.addLayout(form)

        buttons = QHBoxLayout()
        self.apply_button = QPushButton("保存并应用")
        self.apply_button.setObjectName("start")
        self.apply_button.clicked.connect(lambda: self.save_requested.emit())
        self.reset_button = QPushButton("恢复默认")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(lambda: self.reset_requested.emit())
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.reset_button)
        self.status_label = QLabel("尚未应用")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        buttons.addWidget(self.status_label, 1)

        note = QLabel(
            "点击输入框后按下组合键。如果快捷键已被占用，请换一组再保存。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        panel_layout.addWidget(note)
        panel_layout.addStretch(1)
        panel_layout.addLayout(buttons)
        guide = QGroupBox("不同页面的快捷键行为")
        behavior_grid = QGridLayout(guide)
        behavior_grid.setContentsMargins(18, 16, 18, 18)
        behavior_grid.setHorizontalSpacing(14)
        behavior_grid.setVerticalSpacing(18)
        behavior_rows = (
            ("日常任务", "启动当前游戏的日常流程"),
            ("周常任务", "运行左侧选中的任务"),
            ("其他模块", "按当前分段运行羁遇赠礼、家园等任务"),
            ("测试页", "请在页面中选择单项测试，快捷键可停止正在运行的测试"),
            ("运行中", "再次切换或按「仅停止」会停止全部脚本"),
        )
        for row, (label, text) in enumerate(behavior_rows):
            name = QLabel(label)
            name.setObjectName("settingTitle")
            behavior_grid.addWidget(name, row, 0)
            detail = QLabel(text)
            detail.setObjectName("hint")
            detail.setWordWrap(True)
            behavior_grid.addWidget(detail, row, 1)
        behavior_grid.setColumnStretch(1, 1)
        scope = QLabel("在非游戏页按启动键会启动最近的游戏，测试页除外。弹窗打开时只能停止。")
        scope.setObjectName("hint")
        scope.setWordWrap(True)
        behavior_grid.addWidget(scope, len(behavior_rows), 0, 1, 2)
        self.target_label = QLabel()
        self.target_label.setWordWrap(True)
        behavior_grid.addWidget(self.target_label, len(behavior_rows) + 1, 0, 1, 2)
        columns = QHBoxLayout()
        columns.setSpacing(14)
        columns.addWidget(panel, 6)
        columns.addWidget(guide, 5)
        layout.addLayout(columns)
        layout.addStretch(1)

        for edit in (self.toggle_edit, self.stop_edit):
            edit.recording_started.connect(lambda: self.recording_changed.emit(True))
            edit.recording_finished.connect(lambda: self.recording_changed.emit(False))

    @staticmethod
    def _binding_row(edit: HotkeyEdit) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(edit, 1)
        clear = QPushButton("清除")
        clear.setObjectName("ghost")
        clear.clicked.connect(lambda: edit.set_hotkey(""))
        row.addWidget(clear)
        return row

    def values(self) -> dict:
        return {
            "enabled": self.enabled_check.isChecked(),
            "toggle": self.toggle_edit.hotkey(),
            "stop": self.stop_edit.hotkey(),
        }

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        set_themed_style(self.status_label,
            f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )
