"""设置 · 后台与启动面板。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..app_settings import AppSettings
from ..ui_theme import FAILED, TEXT_MUTED, set_themed_style


class BackgroundPanel(QWidget):
    """关闭行为、开机自启、后台计划与每日刷新时间。"""

    save_requested = Signal()

    def __init__(self, app_settings: AppSettings, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        background = QGroupBox("后台与启动")
        background_layout = QGridLayout(background)
        background_layout.setContentsMargins(16, 12, 16, 14)
        background_layout.setHorizontalSpacing(12)
        background_layout.setVerticalSpacing(14)
        background_layout.addWidget(QLabel("关闭窗口时"), 0, 0)
        self.close_action_combo = QComboBox()
        self.close_action_combo.setAccessibleName("关闭窗口时")
        for label, value in (
            ("每次询问（退出、重启或缩小到托盘）", "ask"),
            ("缩小到托盘继续运行", "tray"),
            ("直接退出 GardenPilot", "exit"),
        ):
            self.close_action_combo.addItem(label, value)
        close_index = self.close_action_combo.findData(app_settings.close_action)
        self.close_action_combo.setCurrentIndex(max(0, close_index))
        background_layout.addWidget(self.close_action_combo, 0, 1)
        self.autostart_check = QCheckBox("开机自动启动 GardenPilot 并显示主窗口")
        self.autostart_check.setChecked(bool(app_settings.autostart_enabled))
        background_layout.addWidget(self.autostart_check, 1, 0, 1, 3)
        background_layout.setColumnStretch(2, 1)
        layout.addWidget(background)
        schedule = QGroupBox("计划执行")
        schedule_layout = QGridLayout(schedule)
        schedule_layout.setContentsMargins(16, 12, 16, 14)
        schedule_layout.setHorizontalSpacing(12)
        schedule_layout.setVerticalSpacing(12)
        self.background_schedule_check = QCheckBox("按计划任务时间自动执行（含托盘后台）")
        self.background_schedule_check.setChecked(bool(app_settings.background_schedule))
        schedule_layout.addWidget(self.background_schedule_check, 0, 0, 1, 3)
        self.wake_for_plans_check = QCheckBox("计划到点自动唤醒电脑（睡眠/休眠）")
        self.wake_for_plans_check.setChecked(bool(app_settings.wake_for_plans))
        self.wake_for_plans_check.setToolTip(
            "开启后，电脑处于睡眠或休眠时会在计划时间自动唤醒并启动 GardenPilot；"
            "完全关机无法由软件唤醒，夜间请用「休眠」代替关机。"
            "唤醒后需保持桌面未锁屏（控制面板 → 电源选项 → 系统设置 → 唤醒时需要密码：否），"
            "否则自动任务无法操作。"
        )
        schedule_layout.addWidget(self.wake_for_plans_check, 1, 0, 1, 3)
        schedule_layout.addWidget(QLabel("错过计划后补跑"), 2, 0)
        self.catch_up_spin = QSpinBox()
        self.catch_up_spin.setAccessibleName("错过计划后补跑")
        self.catch_up_spin.setRange(0, 60)
        self.catch_up_spin.setValue(max(0, int(app_settings.catch_up_minutes)))
        self.catch_up_spin.setSuffix(" 分钟")
        schedule_layout.addWidget(self.catch_up_spin, 2, 1)
        schedule_layout.addWidget(QLabel("每日刷新时间"), 3, 0)
        self.reset_hour_spin = QSpinBox()
        self.reset_hour_spin.setAccessibleName("每日刷新时间")
        self.reset_hour_spin.setRange(0, 23)
        self.reset_hour_spin.setValue(max(0, min(23, int(app_settings.daily_reset_hour))))
        self.reset_hour_spin.setSuffix(":00")
        schedule_layout.addWidget(self.reset_hour_spin, 3, 1)
        schedule_layout.setColumnStretch(2, 1)
        background_hint = QLabel(
            "开机自启会写入 Windows 任务计划程序的 GardenPilot 文件夹；"
            "启动计划由 GardenPilot 按启动时间执行；程序未运行时会先自动拉起到托盘。"
            "开启自动唤醒后，电脑需处于睡眠或休眠（非完全关机），并保持「允许使用唤醒定时器」，"
            "且唤醒后不锁屏（唤醒时需要密码设为「否」）。"
        )
        background_hint.setObjectName("hint")
        background_hint.setWordWrap(True)
        schedule_layout.addWidget(background_hint, 4, 0, 1, 3)
        layout.addWidget(schedule)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.save_button = QPushButton("保存后台设置")
        self.save_button.setObjectName("start")
        self.save_button.clicked.connect(lambda: self.save_requested.emit())
        actions.addWidget(self.save_button)
        self.status_label = QLabel("尚未应用")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        actions.addWidget(self.status_label, 1)
        layout.addLayout(actions)
        layout.addStretch(1)

    def values(self) -> dict:
        return {
            "close_action": self.close_action_combo.currentData(),
            "autostart_enabled": self.autostart_check.isChecked(),
            "background_schedule": self.background_schedule_check.isChecked(),
            "wake_for_plans": self.wake_for_plans_check.isChecked(),
            "catch_up_minutes": self.catch_up_spin.value(),
            "daily_reset_hour": self.reset_hour_spin.value(),
        }

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        set_themed_style(self.status_label,
            f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )
