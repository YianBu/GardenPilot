"""蓝色星原（AP）· 周常任务页（往厄残影 / 危机讨伐的配置与单独运行）。"""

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
    DEFAULT_WANGE_START_DAY,
    MAX_DIFFICULTY,
    WANGE_STAGES,
    WANGE_WEEKDAYS,
    crisis_limited_multipliers,
    difficulty_label,
    load_settings,
    save_settings,
)


class ApWeeklyWangeSettings(QWidget):
    """往厄残影设置：副本、难度、每周开始日、自动战斗与测试选项。"""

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

        self.start_day_combo = QComboBox()
        self.start_day_combo.addItems(list(WANGE_WEEKDAYS))
        start_day = (
            self.settings.weekly_wange_start_day
            if self.settings.weekly_wange_start_day in WANGE_WEEKDAYS
            else DEFAULT_WANGE_START_DAY
        )
        self.start_day_combo.setCurrentText(start_day)
        group_layout.addWidget(option_row("每周开始日", self.start_day_combo))

        self.auto_check = QCheckBox("使用游戏内自动战斗")
        self.auto_check.setChecked(bool(self.settings.weekly_wange_in_game_auto))
        group_layout.addWidget(self.auto_check)

        self.no_claim_test_check = QCheckBox("测试选项：打完选择「不领取结算」（不消耗体力与本周次数）")
        self.no_claim_test_check.setChecked(bool(self.settings.weekly_wange_test_no_claim))
        group_layout.addWidget(self.no_claim_test_check)

        hint = QLabel(
            "参照异环「异象巡礼」：从「每周开始日」起运行到周日（周一 05:00 换周），本周更早的日期自动跳过；"
            "每日任务页也提供同名勾选项「往厄残影」，勾选后随每日流程优先执行，与委托每日互不影响。"
            "每周奖励次数以游戏内「本周剩余次数」为准：次数或体力不足一次时停止。"
            "三个副本为暗焰兽 / 双翼之舞 / 灾陨者，难度 I～VI（未解锁的档位无法切换）。"
            "每周奖励次数为 3 次（委托页「往厄残影」卡片可见「本周剩余：x/3」，打到 0 次后直接跳过）。"
            "每次领取固定消耗 40 体力，无多倍：通关后在打开宝箱弹窗直接点「领取结算」。"
            "进本前切到所选难度，进入、战斗与其他逻辑同委托每日。"
            "「使用游戏内自动战斗」关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励；"
            "勾选后由游戏内自动战斗（F1 托管）全程完成挑战，需要该副本已解锁自动战斗；"
            "未解锁自动战斗的副本没有 F1 图标，仍由脚本战斗并自动开箱。"
            "勾选测试选项后只打一场并在结算界面点「不领取结算」，用于验证流程，正式运行请关闭。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        group_layout.addWidget(hint)
        layout.addWidget(group)
        layout.addStretch(1)

        self.target_combo.currentIndexChanged.connect(self._save)
        self.difficulty_combo.currentIndexChanged.connect(self._save)
        self.start_day_combo.currentIndexChanged.connect(self._save)
        self.auto_check.toggled.connect(self._save)
        self.no_claim_test_check.toggled.connect(self._save)
        self._loading = False

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self.settings = replace(
            load_settings(),
            weekly_wange_target=str(self.target_combo.currentData() or ""),
            weekly_wange_difficulty=int(self.difficulty_combo.currentData() or 0),
            weekly_wange_start_day=self.start_day_combo.currentText(),
            weekly_wange_in_game_auto=self.auto_check.isChecked(),
            weekly_wange_test_no_claim=self.no_claim_test_check.isChecked(),
        )
        save_settings(self.settings)


class ApWeeklyCrisisSettings(QWidget):
    """危机讨伐设置：常驻目标、两个限时本名称、自动战斗与测试选项。"""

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
        self.limited_first_edit.setPlaceholderText("留空跳过；默认 拿它们热身（3 倍领取，消耗 3 枚异辉晶钥石）")
        self.limited_first_edit.setAccessibleName("限时本一")
        group_layout.addWidget(self._edit_row("限时本一", self.limited_first_edit))

        self.limited_second_edit = QLineEdit(self.settings.weekly_crisis_limited_second)
        self.limited_second_edit.setMaxLength(40)
        self.limited_second_edit.setPlaceholderText("留空跳过；默认 已确认目标（2 倍领取，消耗 2 枚异辉晶钥石）")
        self.limited_second_edit.setAccessibleName("限时本二")
        group_layout.addWidget(self._edit_row("限时本二", self.limited_second_edit))

        self.auto_check = QCheckBox("使用游戏内自动战斗")
        self.auto_check.setChecked(bool(self.settings.weekly_crisis_in_game_auto))
        group_layout.addWidget(self.auto_check)

        self.no_claim_test_check = QCheckBox("测试选项：打完选择「不领取结算」（不消耗异辉晶钥石/晶钥石）")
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
            "进入危机讨伐后直接读取界面右上角的异辉晶钥石（x/5）与晶钥石（x/10）数量，无需先去活跃页领奖："
            "常驻目标在晶钥石 ≥3 时直接以 3 倍领取，一直打到晶钥石少于 3；"
            "两个异辉晶钥石限时本每周各打一次，按上方本周倍率领取，名称留空则跳过对应限时本。"
            "打过一次的副本会移到列表最下面，任务会自动滚动查找。"
            "每日任务页也提供同名勾选项「危机讨伐」，勾选后作为附加任务排在每日流程最后执行。"
            "「使用游戏内自动战斗」关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励；"
            "勾选后由游戏内自动战斗（F1 托管）全程完成挑战，需要该副本已解锁自动战斗；"
            "未解锁自动战斗的副本没有 F1 图标，仍由脚本战斗并自动开箱。"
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
        self.auto_check.toggled.connect(self._save)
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
            weekly_crisis_in_game_auto=self.auto_check.isChecked(),
            weekly_crisis_test_no_claim=self.no_claim_test_check.isChecked(),
        )
        save_settings(self.settings)


class ApWeeklyPage(WeeklyTasksPage):
    """蓝色星原（AP）· 周常任务页：往厄残影与危机讨伐的详细配置与单独运行。"""

    game_key = "ap"
    TASKS = (
        (
            "ap_weekly_wange",
            "蓝色星原-往厄残影",
            "配置副本、I～VI 难度、每周开始日与自动战斗；每日任务页勾选「往厄残影」后随每日流程优先执行（同异环异象巡礼）。",
        ),
        (
            "ap_weekly_crisis",
            "蓝色星原-危机讨伐",
            "配置常驻目标、两个异辉晶钥石限时本与自动战斗；每日任务页勾选「危机讨伐」后作为附加任务排在最后执行。",
        ),
    )
    SECTION_TITLE = "周常任务"
    SECTION_HINT = (
        "往厄残影与危机讨伐的详细配置在这里；在「每日任务」页勾选同名选项即可随每日流程执行"
        "（往厄残影从每周开始日起优先，危机讨伐排最后）。点击任务调整设置，点右侧 ▶ 直接运行。"
    )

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
