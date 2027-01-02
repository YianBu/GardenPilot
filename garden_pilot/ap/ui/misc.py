"""蓝色星原（AP）· 杂项页：战斗模块配置（自动战斗）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import setting_row
from ...ui_theme import TEXT, set_themed_style
from ..settings import (
    AUTO_COMBAT_BAR_FILL_RANGE,
    AUTO_COMBAT_EXIT_BAR_FILL_RANGE,
    AUTO_COMBAT_EXIT_RED_THRESHOLD_RANGE,
    AUTO_COMBAT_MAX_KEY_LENGTH,
    AUTO_COMBAT_RED_THRESHOLD_RANGE,
    AUTO_COMBAT_SAMPLE_HZ_RANGE,
    load_settings,
    save_settings,
)


def _threshold_spin(value: int, bounds: tuple[int, int], name: str) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(*bounds)
    spin.setValue(max(bounds[0], min(bounds[1], int(value))))
    spin.setFixedWidth(110)
    spin.setAccessibleName(name)
    spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return spin


class ApAutoCombatSettings(QWidget):
    """自动战斗配置：入战 / 脱战判定阈值、红光闪避与黄光弹反。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        switches = QGroupBox("自动战斗")
        switches_layout = QVBoxLayout(switches)
        switches_layout.setContentsMargins(16, 16, 16, 14)
        switches_layout.setSpacing(6)

        self.dodge_check = QCheckBox()
        self.parry_check = QCheckBox()
        self.timer_check = QCheckBox()
        for title, hint, check, checked in (
            (
                "红光闪避",
                "检测到红光招式提示时自动按下闪避键；默认闪避键为左 Shift。",
                self.dodge_check,
                self.settings.auto_combat_dodge,
            ),
            (
                "黄光弹反",
                "检测到黄光招式提示时自动按下弹反键；默认弹反键为鼠标右键。",
                self.parry_check,
                self.settings.auto_combat_parry,
            ),
            (
                "倒计时检测",
                "默认开启；关闭后不再通过战斗倒计时数字进入战斗，可减少倒计时残留画面导致的误触发。"
                "危机讨伐等首领演出长时间遮挡血条时建议保持开启，否则脚本战斗可能短暂脱战站桩；"
                "使用游戏内自动战斗时不受此设置影响。",
                self.timer_check,
                self.settings.auto_combat_detect_timer,
            ),
        ):
            check.setChecked(bool(checked))
            switches_layout.addWidget(
                setting_row(title, hint, check, min_width=80, max_width=120)
            )
        switches_hint = QLabel(
            "以下设置用于蓝色星原的脚本战斗（委托每日、周常往厄残影 / 危机讨伐等）："
            "进入战斗后按内置战斗方案自动出招与切人（按队伍头像识别角色），脱战后结束战斗；"
            "红光闪避 / 黄光弹反会在脚本战斗期间按采样帧率检测闪光提示并自动按键。"
            "在每日 / 周常任务设置里开启「使用游戏内自动战斗」时由游戏托管，不经过这里的脚本战斗。"
            "更改自动保存。"
        )
        switches_hint.setObjectName("hint")
        switches_hint.setWordWrap(True)
        switches_layout.addWidget(switches_hint)
        layout.addWidget(switches)

        keys = QGroupBox("闪光防御按键")
        keys_layout = QVBoxLayout(keys)
        keys_layout.setContentsMargins(16, 16, 16, 14)
        keys_layout.setSpacing(6)
        self.dodge_key_edit = QLineEdit(str(self.settings.auto_combat_dodge_key))
        self.dodge_key_edit.setMaxLength(AUTO_COMBAT_MAX_KEY_LENGTH)
        self.dodge_key_edit.setPlaceholderText("默认 lshift")
        self.dodge_key_edit.setAccessibleName("红光闪避键")
        keys_layout.addWidget(
            setting_row(
                "红光闪避键",
                "游戏改键时填写对应键名；鼠标键可写 mouse_left、mouse_right 或 mouse_middle。",
                self.dodge_key_edit,
                min_width=150,
                max_width=220,
            )
        )
        self.parry_key_edit = QLineEdit(str(self.settings.auto_combat_parry_key))
        self.parry_key_edit.setMaxLength(AUTO_COMBAT_MAX_KEY_LENGTH)
        self.parry_key_edit.setPlaceholderText("默认 mouse_right")
        self.parry_key_edit.setAccessibleName("黄光弹反键")
        keys_layout.addWidget(
            setting_row(
                "黄光弹反键",
                "游戏改键时填写对应键名；鼠标键可写 mouse_left、mouse_right 或 mouse_middle。",
                self.parry_key_edit,
                min_width=150,
                max_width=220,
            )
        )
        keys_hint = QLabel("按键名按游戏内键位设置填写；留空恢复默认按键。")
        keys_hint.setObjectName("hint")
        keys_hint.setWordWrap(True)
        keys_layout.addWidget(keys_hint)
        layout.addWidget(keys)

        thresholds = QGroupBox("判定阈值")
        thresholds_layout = QVBoxLayout(thresholds)
        thresholds_layout.setContentsMargins(16, 16, 16, 14)
        thresholds_layout.setSpacing(6)
        self.sample_hz_spin = _threshold_spin(
            self.settings.auto_combat_sample_hz, AUTO_COMBAT_SAMPLE_HZ_RANGE, "闪光采样频率"
        )
        self.red_threshold_spin = _threshold_spin(
            self.settings.auto_combat_red_threshold, AUTO_COMBAT_RED_THRESHOLD_RANGE, "红条灵敏度"
        )
        self.bar_fill_spin = _threshold_spin(
            self.settings.auto_combat_bar_fill, AUTO_COMBAT_BAR_FILL_RANGE, "红条填充要求"
        )
        self.exit_red_spin = _threshold_spin(
            self.settings.auto_combat_exit_red_threshold,
            AUTO_COMBAT_EXIT_RED_THRESHOLD_RANGE,
            "脱战红条灵敏度",
        )
        self.exit_bar_fill_spin = _threshold_spin(
            self.settings.auto_combat_exit_bar_fill,
            AUTO_COMBAT_EXIT_BAR_FILL_RANGE,
            "脱战红条填充要求",
        )
        for title, hint, spin in (
            (
                "闪光采样频率（Hz）",
                "闪光采样的目标帧率，实际帧率取决于游戏和截图方式；60 为默认。",
                self.sample_hz_spin,
            ),
            (
                "红条灵敏度（%）",
                "入战红条检测灵敏度百分比，数值越高要求红色越纯，可减少场景红色特效造成的误触发；100 为默认。",
                self.red_threshold_spin,
            ),
            (
                "红条填充要求（%）",
                "入战判定时血条色带需要横贯的比例百分比，越高越能排除零散红色像素；55 为默认。",
                self.bar_fill_spin,
            ),
            (
                "脱战红条灵敏度（%）",
                "脱战判定时的红条灵敏度，数值越低越宽松；70 为默认，100 与入战同样严格。",
                self.exit_red_spin,
            ),
            (
                "脱战红条填充要求（%）",
                "脱战判定时血条色带需要横贯的比例百分比，不建议低于 55；55 为默认。",
                self.exit_bar_fill_spin,
            ),
        ):
            thresholds_layout.addWidget(
                setting_row(title, hint, spin, min_width=110, max_width=130)
            )
        layout.addWidget(thresholds)
        layout.addStretch(1)

        for check in (self.dodge_check, self.parry_check, self.timer_check):
            check.toggled.connect(self._save)
        for spin in (
            self.sample_hz_spin,
            self.red_threshold_spin,
            self.bar_fill_spin,
            self.exit_red_spin,
            self.exit_bar_fill_spin,
        ):
            spin.valueChanged.connect(self._save)
        self.dodge_key_edit.textChanged.connect(self._save)
        self.parry_key_edit.textChanged.connect(self._save)
        self._loading = False

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self.settings = replace(
            load_settings(),
            auto_combat_dodge=self.dodge_check.isChecked(),
            auto_combat_parry=self.parry_check.isChecked(),
            auto_combat_detect_timer=self.timer_check.isChecked(),
            auto_combat_sample_hz=int(self.sample_hz_spin.value()),
            auto_combat_red_threshold=int(self.red_threshold_spin.value()),
            auto_combat_bar_fill=int(self.bar_fill_spin.value()),
            auto_combat_exit_red_threshold=int(self.exit_red_spin.value()),
            auto_combat_exit_bar_fill=int(self.exit_bar_fill_spin.value()),
            auto_combat_dodge_key=self.dodge_key_edit.text().strip() or "lshift",
            auto_combat_parry_key=self.parry_key_edit.text().strip() or "mouse_right",
        )
        save_settings(self.settings)


class ApMiscPage(QWidget):
    """蓝色星原（AP）· 杂项页：左侧条目列表 + 右侧配置页（默认启用，不提供运行与停止）。"""

    TASK_TITLE = "自动战斗"
    TASK_HINT = (
        "默认启用，作用于蓝色星原的脚本战斗（委托每日、周常往厄残影 / 危机讨伐等）："
        "红光闪避、黄光弹反、按键与判定阈值。"
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "ap"
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(10)
        heading = QLabel("杂项")
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel("不随每日流程运行、默认生效的战斗模块配置；点击条目在右侧调整，更改自动保存。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)
        self.task_row = QFrame()
        self.task_row.setObjectName("taskCard")
        self.task_row.setProperty("selected", True)
        self.task_row.setCursor(Qt.CursorShape.PointingHandCursor)
        row_layout = QVBoxLayout(self.task_row)
        row_layout.setContentsMargins(14, 10, 14, 10)
        row_layout.setSpacing(2)
        row_title = QLabel(self.TASK_TITLE)
        row_title.setObjectName("sectionTitle")
        row_layout.addWidget(row_title)
        row_hint = QLabel(self.TASK_HINT)
        row_hint.setObjectName("hint")
        row_hint.setWordWrap(True)
        row_layout.addWidget(row_hint)
        left_layout.addWidget(self.task_row)
        left_layout.addStretch(1)
        layout.addWidget(left, 0, 0)

        right = QFrame()
        right.setObjectName("panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 18, 20, 16)
        right_layout.setSpacing(8)
        title = QLabel(self.TASK_TITLE)
        set_themed_style(title, f"font-size: 19px; font-weight: 700; color: {TEXT};")
        right_layout.addWidget(title)
        subtitle = QLabel(
            "蓝色星原战斗模块的脚本自动战斗配置，默认启用：委托每日与周常（往厄残影 / 危机讨伐 / 解锁测试）的"
            "脚本战斗共用这里的闪避 / 弹反与判定阈值设置（包括已解锁 F1 时的脚本战斗与未解锁副本的脚本保底；"
            "在每日 / 周常任务设置里开启「使用游戏内自动战斗」时由游戏托管，不经过这些设置），无需运行或停止。更改自动保存。"
        )
        subtitle.setObjectName("hint")
        subtitle.setWordWrap(True)
        right_layout.addWidget(subtitle)

        settings_bar = QHBoxLayout()
        settings_title = QLabel("设置")
        settings_title.setObjectName("sectionTitle")
        settings_bar.addWidget(settings_title)
        settings_bar.addStretch(1)
        right_layout.addLayout(settings_bar)

        self.auto_combat_settings = ApAutoCombatSettings()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.auto_combat_settings)
        right_layout.addWidget(scroll, 1)
        layout.addWidget(right, 0, 1)
