"""全局设置页与快捷键录制控件。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .app_settings import AppSettings
from .hotkeys import HotkeySettings
from .ui_theme import FAILED, TEXT_MUTED
from .notifications import ServerChanSettings


def _qt_modifier_names(modifiers) -> list[str]:
    parts = []
    if modifiers & Qt.ControlModifier:
        parts.append("Ctrl")
    if modifiers & Qt.AltModifier:
        parts.append("Alt")
    if modifiers & Qt.ShiftModifier:
        parts.append("Shift")
    if modifiers & Qt.MetaModifier:
        parts.append("Win")
    return parts


_QT_KEY_NAMES = {
    Qt.Key_Space: "Space",
    Qt.Key_Tab: "Tab",
    Qt.Key_Escape: "Esc",
    Qt.Key_Insert: "Insert",
    Qt.Key_Delete: "Delete",
    Qt.Key_Home: "Home",
    Qt.Key_End: "End",
    Qt.Key_PageUp: "PageUp",
    Qt.Key_PageDown: "PageDown",
    Qt.Key_Up: "Up",
    Qt.Key_Down: "Down",
    Qt.Key_Left: "Left",
    Qt.Key_Right: "Right",
    Qt.Key_Pause: "Pause",
    Qt.Key_Print: "Print",
    Qt.Key_ScrollLock: "ScrollLock",
    Qt.Key_NumLock: "NumLock",
    Qt.Key_CapsLock: "CapsLock",
    Qt.Key_Backspace: "Backspace",
    Qt.Key_Return: "Enter",
    Qt.Key_Enter: "Enter",
}


def _qt_key_name(key: int) -> str | None:
    if Qt.Key_F1 <= key <= Qt.Key_F24:
        return f"F{key - Qt.Key_F1 + 1}"
    if Qt.Key_A <= key <= Qt.Key_Z:
        return chr(key)
    if Qt.Key_0 <= key <= Qt.Key_9:
        return chr(key)
    return _QT_KEY_NAMES.get(key)


class HotkeyEdit(QLineEdit):
    """Read-only field that records a key combination while focused."""

    recording_started = Signal()
    recording_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(190)
        self.setPlaceholderText("点击后按下组合键")
        self._hotkey = ""

    def set_hotkey(self, text: str) -> None:
        self._hotkey = text or ""
        self.setText(self._hotkey)

    def hotkey(self) -> str:
        return self._hotkey

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        self.recording_started.emit()
        self.selectAll()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusOutEvent(event)
        self.setText(self._hotkey)
        self.recording_finished.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            parts = _qt_modifier_names(modifiers)
            if parts:
                self.setText("+".join(parts) + "+…")
            return
        token = _qt_key_name(key)
        if token is None:
            return
        parts = [*_qt_modifier_names(modifiers), token]
        self._hotkey = "+".join(parts)
        self.setText(self._hotkey)
        self.selectAll()
        event.accept()


class SettingsPage(QWidget):
    """Global settings, diagnostics and config backup."""

    apply_requested = Signal(object)
    recording_changed = Signal(bool)
    diagnostics_requested = Signal()
    copy_diagnostics_requested = Signal()
    export_diagnostics_requested = Signal()
    backup_config_requested = Signal()
    restore_config_requested = Signal()
    serverchan_test_requested = Signal(object)

    def __init__(
        self,
        settings: HotkeySettings,
        app_settings: AppSettings | None = None,
        serverchan_settings: ServerChanSettings | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        app_settings = app_settings or AppSettings()
        serverchan_settings = serverchan_settings or ServerChanSettings()
        self.setObjectName("settingsPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        panel = QFrame()
        panel.setObjectName("panel")
        panel.setMaximumWidth(820)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(12)

        title = QLabel("全局快捷键")
        title.setObjectName("sectionTitle")
        panel_layout.addWidget(title)
        hint = QLabel(
            "快捷键在 GardenPilot 运行期间生效，游戏全屏或窗口未激活时也能使用。"
            "设置保存在 config/hotkeys.json。"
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
        self.toggle_edit.set_hotkey(settings.toggle)
        form.addWidget(QLabel("启动 / 停止"), 0, 0)
        form.addLayout(self._binding_row(self.toggle_edit), 0, 1)
        toggle_hint = QLabel("空闲时启动当前页面的任务；有脚本运行时停止全部任务。")
        toggle_hint.setObjectName("hint")
        toggle_hint.setWordWrap(True)
        form.addWidget(toggle_hint, 1, 1)

        self.stop_edit = HotkeyEdit()
        self.stop_edit.set_hotkey(settings.stop)
        form.addWidget(QLabel("仅停止"), 2, 0)
        form.addLayout(self._binding_row(self.stop_edit), 2, 1)
        stop_hint = QLabel("只停止正在运行的脚本，不会启动任务，适合作为紧急停止键。")
        stop_hint.setObjectName("hint")
        stop_hint.setWordWrap(True)
        form.addWidget(stop_hint, 3, 1)
        panel_layout.addLayout(form)

        self.status_label = QLabel("尚未应用")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        panel_layout.addWidget(self.status_label)

        buttons = QHBoxLayout()
        self.apply_button = QPushButton("保存并应用")
        self.apply_button.setObjectName("start")
        self.apply_button.clicked.connect(self._apply)
        self.reset_button = QPushButton("恢复默认")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self._reset)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        panel_layout.addLayout(buttons)

        note = QLabel(
            "提示：点击快捷键输入框后直接按下组合键。若提示快捷键被占用，"
            "请换一组组合键再点「保存并应用」。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        panel_layout.addWidget(note)

        background = QGroupBox("后台与启动")
        background_layout = QGridLayout(background)
        background_layout.setHorizontalSpacing(12)
        background_layout.setVerticalSpacing(8)
        background_layout.addWidget(QLabel("关闭窗口时"), 0, 0)
        self.close_action_combo = QComboBox()
        for label, value in (
            ("每次询问（退出、重启或缩小到托盘）", "ask"),
            ("缩小到托盘继续运行", "tray"),
            ("直接退出 GardenPilot", "exit"),
        ):
            self.close_action_combo.addItem(label, value)
        close_index = self.close_action_combo.findData(app_settings.close_action)
        self.close_action_combo.setCurrentIndex(max(0, close_index))
        background_layout.addWidget(self.close_action_combo, 0, 1)
        self.autostart_check = QCheckBox("开机自动启动 GardenPilot（后台托盘）")
        self.autostart_check.setChecked(bool(app_settings.autostart_enabled))
        background_layout.addWidget(self.autostart_check, 1, 0, 1, 2)
        self.background_schedule_check = QCheckBox("按计划任务时间自动执行（含托盘后台）")
        self.background_schedule_check.setChecked(bool(app_settings.background_schedule))
        background_layout.addWidget(self.background_schedule_check, 2, 0, 1, 2)
        background_layout.addWidget(QLabel("错过计划后补跑"), 3, 0)
        self.catch_up_spin = QSpinBox()
        self.catch_up_spin.setRange(0, 60)
        self.catch_up_spin.setValue(max(0, int(app_settings.catch_up_minutes)))
        self.catch_up_spin.setSuffix(" 分钟")
        background_layout.addWidget(self.catch_up_spin, 3, 1)
        background_layout.addWidget(QLabel("每日刷新时间"), 4, 0)
        self.reset_hour_spin = QSpinBox()
        self.reset_hour_spin.setRange(0, 23)
        self.reset_hour_spin.setValue(max(0, min(23, int(app_settings.daily_reset_hour))))
        self.reset_hour_spin.setSuffix(":00")
        background_layout.addWidget(self.reset_hour_spin, 4, 1)
        background_layout.setColumnStretch(1, 1)
        background_hint = QLabel(
            "开机自启会写入 Windows 任务计划程序的 GardenPilot 文件夹；"
            "启动计划由 GardenPilot 按启动时间执行；程序未运行时会先自动拉起到托盘。"
        )
        background_hint.setObjectName("hint")
        background_hint.setWordWrap(True)
        background_layout.addWidget(background_hint, 5, 0, 1, 2)
        panel_layout.addWidget(background)

        self.notify_check = QCheckBox("任务结束后显示托盘通知")
        self.notify_check.setChecked(bool(app_settings.notify_on_finish))
        background_layout.addWidget(self.notify_check, 6, 0, 1, 2)

        serverchan = QGroupBox("Server酱通知")
        serverchan_layout = QGridLayout(serverchan)
        serverchan_layout.setHorizontalSpacing(12)
        serverchan_layout.setVerticalSpacing(8)
        self.serverchan_check = QCheckBox("启用 Server酱通知")
        self.serverchan_check.setChecked(bool(serverchan_settings.enabled))
        serverchan_layout.addWidget(self.serverchan_check, 0, 0, 1, 3)

        serverchan_layout.addWidget(QLabel("API URL"), 1, 0)
        self.serverchan_url_edit = QLineEdit()
        self.serverchan_url_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.serverchan_url_edit.setText(serverchan_settings.api_url)
        self.serverchan_url_edit.setPlaceholderText(
            "https://…/send 或 https://sctapi.ftqq.com/….send"
        )
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        url_row.addWidget(self.serverchan_url_edit, 1)
        self.serverchan_show_check = QCheckBox("显示")
        self.serverchan_show_check.toggled.connect(self._toggle_serverchan_url)
        url_row.addWidget(self.serverchan_show_check)
        serverchan_layout.addLayout(url_row, 1, 1, 1, 2)

        serverchan_hint = QLabel(
            "在 Server酱3 控制台复制 API URL（不是 SendKey 本身）。"
            "地址只保存在本机 config/notifications.json。"
        )
        serverchan_hint.setObjectName("hint")
        serverchan_hint.setWordWrap(True)
        serverchan_layout.addWidget(serverchan_hint, 2, 0, 1, 3)

        self.serverchan_bypass_check = QCheckBox("发送时绕过系统代理")
        self.serverchan_bypass_check.setChecked(bool(serverchan_settings.bypass_proxy))
        serverchan_layout.addWidget(self.serverchan_bypass_check, 3, 0, 1, 3)

        serverchan_layout.addWidget(QLabel("通知时机"), 4, 0)
        self.serverchan_mode_combo = QComboBox()
        for label, value in (
            ("仅自动计划", "auto"),
            ("每次运行结束", "always"),
            ("仅失败或有问题", "failure"),
        ):
            self.serverchan_mode_combo.addItem(label, value)
        mode_index = self.serverchan_mode_combo.findData(serverchan_settings.notify_on)
        self.serverchan_mode_combo.setCurrentIndex(max(0, mode_index))
        serverchan_layout.addWidget(self.serverchan_mode_combo, 4, 1, 1, 2)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.serverchan_save_button = QPushButton("保存通知设置")
        self.serverchan_save_button.setObjectName("start")
        self.serverchan_save_button.clicked.connect(
            lambda: self.apply_requested.emit(self.values())
        )
        test_row.addWidget(self.serverchan_save_button)
        self.serverchan_test_button = QPushButton("发送测试")
        self.serverchan_test_button.setObjectName("ghost")
        self.serverchan_test_button.clicked.connect(
            lambda: self.serverchan_test_requested.emit(self.serverchan_values())
        )
        test_row.addWidget(self.serverchan_test_button)
        self.serverchan_status_label = QLabel("未发送")
        self.serverchan_status_label.setObjectName("hint")
        self.serverchan_status_label.setWordWrap(True)
        test_row.addWidget(self.serverchan_status_label, 1)
        serverchan_layout.addLayout(test_row, 5, 0, 1, 3)
        panel_layout.addWidget(serverchan)

        diagnostics = QGroupBox("运行环境")
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(12, 14, 12, 10)
        diagnostics_layout.setSpacing(8)
        diagnostics_hint = QLabel(
            "检查管理员权限、游戏窗口、WGC/PrintWindow 截图、OCR、模板、快捷键、启动计划、"
            "磁盘空间和日志目录。诊断只读，不会启动游戏或任务。"
        )
        diagnostics_hint.setObjectName("hint")
        diagnostics_hint.setWordWrap(True)
        diagnostics_layout.addWidget(diagnostics_hint)
        diagnostics_buttons = QHBoxLayout()
        self.diagnose_button = QPushButton("检查环境")
        self.diagnose_button.setObjectName("start")
        self.diagnose_button.clicked.connect(lambda: self.diagnostics_requested.emit())
        diagnostics_buttons.addWidget(self.diagnose_button)
        copy_diagnostics = QPushButton("复制诊断")
        copy_diagnostics.setObjectName("ghost")
        copy_diagnostics.clicked.connect(lambda: self.copy_diagnostics_requested.emit())
        diagnostics_buttons.addWidget(copy_diagnostics)
        export_diagnostics = QPushButton("导出诊断")
        export_diagnostics.setObjectName("ghost")
        export_diagnostics.clicked.connect(lambda: self.export_diagnostics_requested.emit())
        diagnostics_buttons.addWidget(export_diagnostics)
        diagnostics_buttons.addStretch(1)
        diagnostics_layout.addLayout(diagnostics_buttons)
        self.diagnostics_view = QPlainTextEdit()
        self.diagnostics_view.setObjectName("log")
        self.diagnostics_view.setReadOnly(True)
        self.diagnostics_view.setMinimumHeight(180)
        self.diagnostics_view.setPlaceholderText(
            "点击「检查环境」后，这里会列出通过项、警告项和错误项。"
        )
        diagnostics_layout.addWidget(self.diagnostics_view)
        panel_layout.addWidget(diagnostics)

        backup = QGroupBox("配置备份")
        backup_layout = QHBoxLayout(backup)
        backup_layout.setContentsMargins(12, 14, 12, 10)
        backup_layout.setSpacing(8)
        backup_hint = QLabel(
            "备份 config 目录里的每日、异环、快捷键、后台设置和启动计划。"
            "恢复前会自动生成一份当前配置备份。"
        )
        backup_hint.setObjectName("hint")
        backup_hint.setWordWrap(True)
        backup_layout.addWidget(backup_hint, 1)
        backup_button = QPushButton("备份配置")
        backup_button.clicked.connect(lambda: self.backup_config_requested.emit())
        backup_layout.addWidget(backup_button)
        restore_button = QPushButton("恢复配置")
        restore_button.setObjectName("ghost")
        restore_button.clicked.connect(lambda: self.restore_config_requested.emit())
        backup_layout.addWidget(restore_button)
        panel_layout.addWidget(backup)

        behavior = QGroupBox("快捷键会做什么")
        behavior_grid = QGridLayout(behavior)
        behavior_grid.setHorizontalSpacing(14)
        behavior_grid.setVerticalSpacing(6)
        behavior_rows = (
            ("鸣潮 · 每日任务", "启动登录、刷取、领奖的完整流程"),
            ("鸣潮 · 周常任务", "运行「周常任务」中选中的项目"),
            ("异环", "按当前分段运行每日任务、周常任务或羁遇赠礼"),
            ("运行中", "再次切换或按「仅停止」会停止全部脚本"),
        )
        for row, (label, text) in enumerate(behavior_rows):
            name = QLabel(label)
            name.setObjectName("sectionTitle")
            behavior_grid.addWidget(name, row, 0)
            detail = QLabel(text)
            detail.setObjectName("hint")
            detail.setWordWrap(True)
            behavior_grid.addWidget(detail, row, 1)
        behavior_grid.setColumnStretch(1, 1)
        panel_layout.addWidget(behavior)

        scope = QLabel("在「设置」或「计划任务」页按快捷键时，会运行最近打开的鸣潮 / 异环页面。")
        scope.setObjectName("hint")
        scope.setWordWrap(True)
        panel_layout.addWidget(scope)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(panel)
        outer.addWidget(scroll, 1)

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

    def _toggle_serverchan_url(self, shown: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.serverchan_url_edit.setEchoMode(mode)

    def serverchan_values(self) -> dict:
        return {
            "serverchan_enabled": self.serverchan_check.isChecked(),
            "serverchan_api_url": self.serverchan_url_edit.text().strip(),
            "serverchan_bypass_proxy": self.serverchan_bypass_check.isChecked(),
            "serverchan_notify_on": self.serverchan_mode_combo.currentData() or "auto",
        }

    def values(self) -> dict:
        values = {
            "enabled": self.enabled_check.isChecked(),
            "toggle": self.toggle_edit.hotkey(),
            "stop": self.stop_edit.hotkey(),
            "close_action": self.close_action_combo.currentData(),
            "autostart_enabled": self.autostart_check.isChecked(),
            "background_schedule": self.background_schedule_check.isChecked(),
            "catch_up_minutes": self.catch_up_spin.value(),
            "notify_on_finish": self.notify_check.isChecked(),
            "daily_reset_hour": self.reset_hour_spin.value(),
        }
        values.update(self.serverchan_values())
        return values

    def diagnostics_text(self) -> str:
        return self.diagnostics_view.toPlainText()

    def set_diagnostics(self, text: str) -> None:
        self.diagnostics_view.setPlainText(text)

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )

    def set_serverchan_status(self, message: str, error: bool = False) -> None:
        self.serverchan_status_label.setText(message)
        self.serverchan_status_label.setStyleSheet(
            f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )

    def _apply(self) -> None:
        self.apply_requested.emit(self.values())

    def _reset(self) -> None:
        defaults = HotkeySettings()
        self.enabled_check.setChecked(defaults.enabled)
        self.toggle_edit.set_hotkey(defaults.toggle)
        self.stop_edit.set_hotkey(defaults.stop)
        self.apply_requested.emit(self.values())
