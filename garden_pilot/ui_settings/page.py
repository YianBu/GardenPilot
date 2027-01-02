"""全局设置页：快捷键 / 后台与启动 / 子会话 / 通知 / 下载 / 运行维护 / 主题。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..app_settings import AppSettings
from ..hotkeys import HotkeySettings
from ..notifications import ServerChanSettings
from .background_panel import BackgroundPanel
from .child_session_panel import ChildSessionPanel
from .download_panel import DownloadPanel
from .hotkey_panel import HotkeyPanel
from .maintenance_panel import MaintenancePanel
from .notification_panel import NotificationPanel
from .theme_panel import ThemePanel

TAB_LABELS = ("快捷键", "后台与启动", "子会话", "通知", "下载", "运行维护", "主题")


class SettingsPage(QWidget):
    """Global settings grouped by function."""

    theme_requested = Signal(str)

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
        child_session_manager=None,
    ) -> None:
        super().__init__(parent)
        app_settings = app_settings or AppSettings()
        serverchan_settings = serverchan_settings or ServerChanSettings()
        self.setObjectName("settingsPage")
        self._apply_source = "hotkeys"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)

        tab_frame = QFrame()
        tab_frame.setObjectName("settingsTabs")
        bar = QHBoxLayout(tab_frame)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.tabs = QButtonGroup(self)
        self.tabs.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        for index, label in enumerate(TAB_LABELS):
            button = QPushButton(label)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs.addButton(button, index)
            self.tab_buttons.append(button)
            bar.addWidget(button)
        self.tab_buttons[0].setChecked(True)
        self.tabs.idClicked.connect(self.show_tab)
        bar.addStretch(1)
        outer.addWidget(tab_frame)

        hotkeys = HotkeyPanel(settings)
        background = BackgroundPanel(app_settings)
        child_session = ChildSessionPanel(child_session_manager)
        notification = NotificationPanel(app_settings, serverchan_settings)
        maintenance = MaintenancePanel()
        self.hotkey_panel = hotkeys
        self.background_panel = background
        self.child_session_panel = child_session
        self.notification_panel = notification
        self.download_panel = DownloadPanel()
        self.maintenance_panel = maintenance
        self.theme_panel = ThemePanel(
            app_settings.theme, app_settings.interface_motion, app_settings.ambient_motion
        )
        self.theme_panel.requested.connect(self.theme_requested.emit)
        self.panels = [hotkeys, background, child_session, notification, self.download_panel,
                       maintenance, self.theme_panel]

        self.stack = QStackedWidget()
        for panel in self.panels:
            self.stack.addWidget(self._scroll_wrap(panel))
        outer.addWidget(self.stack, 1)

        hotkeys.recording_changed.connect(self.recording_changed.emit)
        hotkeys.save_requested.connect(lambda: self._emit_apply("hotkeys"))
        hotkeys.reset_requested.connect(self._reset)
        background.save_requested.connect(lambda: self._emit_apply("background"))
        child_session.save_requested.connect(lambda: self._emit_apply("child_session"))
        notification.save_requested.connect(
            lambda: self._emit_apply("notifications")
        )
        notification.test_requested.connect(self.serverchan_test_requested.emit)
        maintenance.diagnostics_requested.connect(
            self.diagnostics_requested.emit
        )
        maintenance.copy_diagnostics_requested.connect(
            self.copy_diagnostics_requested.emit
        )
        maintenance.export_diagnostics_requested.connect(
            self.export_diagnostics_requested.emit
        )
        maintenance.backup_config_requested.connect(
            self.backup_config_requested.emit
        )
        maintenance.restore_config_requested.connect(
            self.restore_config_requested.emit
        )

        # 兼容入口：garden_app 与自检仍按旧属性名访问各控件。
        self.enabled_check = hotkeys.enabled_check
        self.toggle_edit = hotkeys.toggle_edit
        self.stop_edit = hotkeys.stop_edit
        self.status_label = hotkeys.status_label
        self.apply_button = hotkeys.apply_button
        self.reset_button = hotkeys.reset_button

        self.close_action_combo = background.close_action_combo
        self.autostart_check = background.autostart_check
        self.background_schedule_check = background.background_schedule_check
        self.wake_for_plans_check = background.wake_for_plans_check
        self.catch_up_spin = background.catch_up_spin
        self.reset_hour_spin = background.reset_hour_spin
        self.background_save_button = background.save_button
        self.background_status_label = background.status_label

        self.notify_check = notification.notify_check
        self.serverchan_check = notification.serverchan_check
        self.serverchan_url_edit = notification.serverchan_url_edit
        self.serverchan_show_check = notification.serverchan_show_check
        self.serverchan_bypass_check = notification.serverchan_bypass_check
        self.serverchan_mode_combo = notification.serverchan_mode_combo
        self.serverchan_save_button = notification.serverchan_save_button
        self.serverchan_test_button = notification.serverchan_test_button
        self.serverchan_doc_button = notification.serverchan_doc_button
        self.serverchan_status_label = notification.status_label

        self.diagnose_button = maintenance.diagnose_button
        self.diagnostics_view = maintenance.diagnostics_view

    @staticmethod
    def _scroll_wrap(panel: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(panel)
        return scroll

    def show_tab(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.tab_buttons):
            self.tab_buttons[index].setChecked(True)

    def current_index(self) -> int:
        return self.stack.currentIndex()

    @property
    def apply_source(self) -> str:
        """最近一次保存请求来自哪个分段（hotkeys / background / notifications）。"""
        return self._apply_source

    def _emit_apply(self, source: str = "hotkeys") -> None:
        self._apply_source = source
        self.apply_requested.emit(self.values())

    def serverchan_values(self) -> dict:
        return self.notification_panel.serverchan_values()

    def values(self) -> dict:
        values = {}
        values.update(self.hotkey_panel.values())
        values.update(self.background_panel.values())
        values["child_session"] = self.child_session_panel.values()
        values.update(self.notification_panel.values())
        return values

    def diagnostics_text(self) -> str:
        return self.maintenance_panel.diagnostics_text()

    def set_diagnostics(self, text: str) -> None:
        self.maintenance_panel.set_diagnostics(text)

    def _panel_for_source(self, source: str):
        if source == "background":
            return self.background_panel
        if source == "child_session":
            return self.child_session_panel
        if source == "notifications":
            return self.notification_panel
        return self.hotkey_panel

    def set_status(
        self, message: str, error: bool = False, *, source: str = "hotkeys"
    ) -> None:
        self._panel_for_source(source).set_status(message, error)

    def set_serverchan_status(self, message: str, error: bool = False) -> None:
        self.notification_panel.set_status(message, error)

    def _reset(self) -> None:
        defaults = HotkeySettings()
        self.enabled_check.setChecked(defaults.enabled)
        self.toggle_edit.set_hotkey(defaults.toggle)
        self.stop_edit.set_hotkey(defaults.stop)
        self._emit_apply("hotkeys")
