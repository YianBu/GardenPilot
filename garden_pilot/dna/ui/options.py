"""二重螺旋（DNA）· 每日目标与选项面板。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import option_row


class DnaDailyOptions(QWidget):
    """Daily targets, target settings and post-daily extras."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from garden_pilot.dna.settings import (
            DEFENCE,
            HEDGE,
            load_daily_combat_config,
            load_settings,
        )

        self._hedge = HEDGE
        self._load_settings = load_settings
        self._load_combat_config = load_daily_combat_config
        self.settings = load_settings()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        targets = QGroupBox("日常目标")
        target_layout = QGridLayout(targets)
        target_layout.setContentsMargins(20, 18, 20, 12)
        target_layout.setHorizontalSpacing(24)
        target_layout.setVerticalSpacing(8)
        target_layout.setColumnStretch(0, 1)
        target_layout.setColumnStretch(1, 1)
        self.target_group = QButtonGroup(self)
        self.target_group.setExclusive(True)
        self.target_checks = {}
        selected_target = self.settings.targets[0] if self.settings.targets else HEDGE
        for index, text in enumerate((HEDGE, DEFENCE)):
            radio = QRadioButton(text)
            radio.setChecked(text == selected_target)
            radio.toggled.connect(self._save)
            self.target_group.addButton(radio)
            self.target_checks[text] = radio
            target_layout.addWidget(radio, 0, index, Qt.AlignLeft)
        layout.addWidget(targets)

        settings_group = QGroupBox("细分")
        settings_layout = QVBoxLayout(settings_group)
        settings_layout.setContentsMargins(14, 18, 14, 12)
        settings_layout.setSpacing(10)
        cfg = self._load_combat_config()
        self.timeout = QSpinBox()
        self.timeout.setRange(0, 9999)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(cfg.get("超时时间", 90) or 0))
        settings_layout.addWidget(self._row("超时时间", self.timeout))
        self.mode = QComboBox()
        for text in ("原地不动", "开局向前走", "自动前进到开战"):
            self.mode.addItem(text, text)
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.get("挂机模式", "开局向前走"))))
        settings_layout.addWidget(self._row("挂机模式", self.mode))
        self.forward = QDoubleSpinBox()
        self.forward.setRange(0.0, 30.0)
        self.forward.setDecimals(1)
        self.forward.setSuffix(" 秒")
        self.forward.setValue(float(cfg.get("开局向前走", 4.0) or 0.0))
        settings_layout.addWidget(self._row("开局向前走", self.forward))
        self.random = QCheckBox()
        self.random.setChecked(bool(cfg.get("随机游走", False)))
        settings_layout.addWidget(self._row("随机游走", self.random))
        self.combat = QCheckBox()
        self.combat.setChecked(bool(cfg.get("战斗侦测", True)))
        settings_layout.addWidget(self._row("战斗侦测", self.combat))
        layout.addWidget(settings_group)

        extras = QGroupBox("每日任务后运行的附加任务")
        extra_layout = QVBoxLayout(extras)
        self.mijin_check = QCheckBox("检查每周迷津")
        self.mijin_check.setChecked("mijin" in self.settings.extra_tasks)
        extra_layout.addWidget(self.mijin_check)
        self.exit_check = QCheckBox("完成后退出游戏")
        self.exit_check.setChecked(bool(self.settings.exit_after))
        extra_layout.addWidget(self.exit_check)
        layout.addWidget(extras)

        for widget in (self.timeout, self.mode, self.forward, self.random, self.combat):
            signal = getattr(widget, "valueChanged", None) or getattr(
                widget, "currentIndexChanged", None
            ) or getattr(widget, "toggled", None)
            signal.connect(self._save)
        self.mijin_check.toggled.connect(self._save)
        self.exit_check.toggled.connect(self._save)

    @staticmethod
    def _row(title, widget):
        return option_row(title, widget)

    def _save(self, *_args) -> None:
        from garden_pilot.dna.settings import (
            save_daily_combat_config,
            save_settings,
        )

        targets = [text for text, check in self.target_checks.items() if check.isChecked()]
        extras = ["mijin"] if self.mijin_check.isChecked() else []
        settings = replace(
            self.settings,
            targets=targets or [self._hedge],
            extra_tasks=extras,
            exit_after=self.exit_check.isChecked(),
        )
        self.settings = settings
        save_settings(settings)
        save_daily_combat_config(
            {
                "超时时间": self.timeout.value(),
                "随机游走": self.random.isChecked(),
                "挂机模式": self.mode.currentData(),
                "开局向前走": float(self.forward.value()),
                "战斗侦测": self.combat.isChecked(),
            }
        )
