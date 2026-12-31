"""蓝色星原（AP）· 周常任务页（往厄残影 / 危机讨伐）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import WeeklyTasksPage, option_row
from ..settings import (
    CRISIS_PERMANENT_BOSSES,
    MAX_DIFFICULTY,
    WANGE_STAGES,
    crisis_limited_multipliers,
    difficulty_label,
    load_settings,
    save_settings,
)


class ApWeeklyWangeSettings(QWidget):
    """往厄残影设置：三个副本之一、I～VI 难度与测试选项。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox("往厄残影")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(16, 16, 16, 14)
        group_layout.setSpacing(8)

        self.target_combo = QComboBox()
        for stage in WANGE_STAGES:
            self.target_combo.addItem(stage, stage)
        index = self.target_combo.findData(self.settings.weekly_wange_target)
        if index >= 0:
            self.target_combo.setCurrentIndex(index)
        else:
            self.target_combo.setPlaceholderText("副本已失效，请重新选择")
            self.target_combo.setCurrentIndex(-1)
        group_layout.addWidget(option_row("挑战副本", self.target_combo))

        self.difficulty_combo = QComboBox()
        self.difficulty_combo.addItem("不指定（保持游戏内当前）", 0)
        for level in range(1, MAX_DIFFICULTY + 1):
            self.difficulty_combo.addItem(difficulty_label(level), level)
        index = self.difficulty_combo.findData(self.settings.weekly_wange_difficulty)
        self.difficulty_combo.setCurrentIndex(index if index >= 0 else 0)
        group_layout.addWidget(option_row("挑战难度", self.difficulty_combo))

        self.no_claim_test_check = QCheckBox("测试选项：打完选择「不领取结算」（不消耗体力与本周次数）")
        self.no_claim_test_check.setChecked(bool(self.settings.weekly_wange_test_no_claim))
        group_layout.addWidget(self.no_claim_test_check)

        hint = QLabel(
            "每周奖励次数以游戏内「本周剩余次数」为准：次数或体力不足一次时停止。"
            "三个副本为暗焰兽 / 双翼之舞 / 灾陨者，难度 I～VI（未解锁的档位无法切换）。"
            "逻辑同委托每日：进本前切到所选难度，战斗完成后按体力选择最高倍率领取（最多 3 倍）。"
            "勾选测试选项后只打一场并在结算界面点「不领取结算」，用于验证流程，正式运行请关闭。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        group_layout.addWidget(hint)
        layout.addWidget(group)
        layout.addStretch(1)

        self.target_combo.currentIndexChanged.connect(self._save)
        self.difficulty_combo.currentIndexChanged.connect(self._save)
        self.no_claim_test_check.toggled.connect(self._save)
        self._loading = False

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self.settings = replace(
            load_settings(),
            weekly_wange_target=str(self.target_combo.currentData() or ""),
            weekly_wange_difficulty=int(self.difficulty_combo.currentData() or 0),
            weekly_wange_test_no_claim=self.no_claim_test_check.isChecked(),
        )
        save_settings(self.settings)


class ApWeeklyCrisisSettings(QWidget):
    """危机讨伐设置：常驻目标、两个限时本名称与测试选项。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        group = QGroupBox("危机讨伐")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(16, 16, 16, 14)
        group_layout.setSpacing(8)

        self.target_combo = QComboBox()
        for name in CRISIS_PERMANENT_BOSSES:
            self.target_combo.addItem(name, name)
        index = self.target_combo.findData(self.settings.weekly_crisis_target)
        if index >= 0:
            self.target_combo.setCurrentIndex(index)
        else:
            self.target_combo.setPlaceholderText("目标已失效，请重新选择")
            self.target_combo.setCurrentIndex(-1)
        group_layout.addWidget(option_row("常驻目标", self.target_combo))

        self.limited_first_edit = QLineEdit(self.settings.weekly_crisis_limited_first)
        self.limited_first_edit.setMaxLength(40)
        self.limited_first_edit.setPlaceholderText("留空跳过；默认 拿它们热身（3 倍领取，消耗 3 蓝石）")
        self.limited_first_edit.setAccessibleName("限时本一")
        group_layout.addWidget(self._edit_row("限时本一", self.limited_first_edit))

        self.limited_second_edit = QLineEdit(self.settings.weekly_crisis_limited_second)
        self.limited_second_edit.setMaxLength(40)
        self.limited_second_edit.setPlaceholderText("留空跳过；默认 已确认目标（2 倍领取，消耗 2 蓝石）")
        self.limited_second_edit.setAccessibleName("限时本二")
        group_layout.addWidget(self._edit_row("限时本二", self.limited_second_edit))

        self.no_claim_test_check = QCheckBox("测试选项：打完选择「不领取结算」（不消耗蓝石/晶钥石）")
        self.no_claim_test_check.setChecked(bool(self.settings.weekly_crisis_test_no_claim))
        group_layout.addWidget(self.no_claim_test_check)

        first_mult, second_mult = crisis_limited_multipliers()
        rotation = QLabel(
            f"限时本倍率按周交替（周一 05:00 换周）：本周限时本一 {first_mult} 倍 + 限时本二 {second_mult} 倍，下周互换。"
        )
        rotation.setObjectName("hint")
        rotation.setWordWrap(True)
        group_layout.addWidget(rotation)

        hint = QLabel(
            "先领取周常活跃宝箱（周一另发 5 个晶钥石/5 个蓝石）："
            "常驻目标在晶钥石 ≥3 时直接以 3 倍领取，一直打到晶钥石少于 3；"
            "两个蓝石限时本每周各打一次，按上方本周倍率领取，名称留空则跳过对应限时本。"
            "打过一次的副本会移到列表最下面，任务会自动滚动查找。"
            "勾选测试选项后只打一场常驻目标并在结算界面点「不领取结算」，正式运行请关闭。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        group_layout.addWidget(hint)
        layout.addWidget(group)
        layout.addStretch(1)

        self.target_combo.currentIndexChanged.connect(self._save)
        self.limited_first_edit.textChanged.connect(self._save)
        self.limited_second_edit.textChanged.connect(self._save)
        self.no_claim_test_check.toggled.connect(self._save)
        self._loading = False

    @staticmethod
    def _edit_row(title: str, widget: QLineEdit) -> QWidget:
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(12)
        label = QLabel(title)
        label.setMinimumWidth(96)
        label.setBuddy(widget)
        row_layout.addWidget(label, 0)
        row_layout.addWidget(widget, 1)
        return row

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self.settings = replace(
            load_settings(),
            weekly_crisis_target=str(self.target_combo.currentData() or ""),
            weekly_crisis_limited_first=self.limited_first_edit.text().strip(),
            weekly_crisis_limited_second=self.limited_second_edit.text().strip(),
            weekly_crisis_test_no_claim=self.no_claim_test_check.isChecked(),
        )
        save_settings(self.settings)


class ApWeeklyPage(WeeklyTasksPage):
    """蓝色星原（AP）· 周常任务页：往厄残影与危机讨伐（独立模块，不接入每日流程）。"""

    game_key = "ap"
    TASKS = (
        (
            "ap_weekly_wange",
            "蓝色星原-往厄残影",
            "选择三个副本之一与 I～VI 难度，按本周剩余次数消耗体力挑战；逻辑同委托每日。",
        ),
        (
            "ap_weekly_crisis",
            "蓝色星原-危机讨伐",
            "先领周常活跃宝箱，再用晶钥石 3 倍领取常驻目标（≥3 枚时重复）；蓝石限时本各打一次（3 倍 + 2 倍）。",
        ),
    )
    SECTION_TITLE = "周常任务"
    SECTION_HINT = "独立周常模块，暂不接入每日流程；点击任务调整设置，点右侧 ▶ 直接运行。"

    def __init__(self, parent=None) -> None:
        self.pages: dict[str, QWidget] = {}
        super().__init__(parent)
        self.reset_button.setVisible(False)

    def _build_settings_page(self, key: str) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        if key == "ap_weekly_crisis":
            self.crisis_settings = ApWeeklyCrisisSettings()
            layout.addWidget(self.crisis_settings)
            self.pages[key] = self.crisis_settings
        else:
            self.wange_settings = ApWeeklyWangeSettings()
            layout.addWidget(self.wange_settings)
            self.pages[key] = self.wange_settings
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _reset_task(self, key: str) -> None:
        return None
