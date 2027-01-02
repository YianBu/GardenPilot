"""蓝色星原（AP）· 每日任务运行台页面。"""

from __future__ import annotations

import time

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui_art import LogView
from ...ui_common import SummaryLabel, append_log_line, option_row
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from .. import boss_rotation
from ..settings import (
    BOSS_COMMISSION_GROUP,
    BOSS_COMMISSION_STAGES,
    COMMISSION_DIFFICULTY_MAX,
    COMMISSION_GROUP_LABELS,
    COMMISSION_GROUPS,
    CORE_TASK_KEYS,
    DAILY_RUN_ORDER,
    DAILY_TASK_LABELS,
    EXTRA_TASK_KEYS,
    MAX_DIFFICULTY,
    ApSettings,
    commission_group,
    difficulty_label,
    load_settings,
    save_settings,
)

_TONE_COLORS = {
    "idle": "#C9C2B0",
    "running": "#D97706",
    "done": "#2F7D5B",
    "failed": "#9F1C1C",
    "stopped": "#A8A293",
}
_STEP_LABELS = {
    "launch": "游戏启动",
    "login": "大世界",
    "monthly": "月卡",
    "ap_weekly_wange": "往厄残影",
    "ap_commission_daily": "每日委托",
    "ap_home_daily": "家园",
    "ap_claim_daily": "每日奖励",
    "ap_home_production": "家园制作",
    "ap_weekly_crisis": "危机讨伐",
}
_STEP_DETAILS = {
    "launch": "正在启动游戏并等待登录…",
    "login": "等待进入大世界",
    "monthly": "发现月卡提示时自动领取",
    "ap_weekly_wange": "从每周开始日起优先执行往厄残影，按本周剩余次数与体力挑战",
    "ap_home_daily": "收菜后按家园设置买种子、调整耕作小屋、提交订单并登记制作与出售",
    "ap_commission_daily": "按体力可支付的最高倍率领取，最多 3 倍；首领挑战按设置的顺序轮换",
    "ap_claim_daily": "领取邮件、每日惊喜盒子、日常/周常活跃与大月卡奖励",
    "ap_home_production": "只做不领：按清单开工、不等完工；成品在下次家园每日收菜时顺带领取",
    "ap_weekly_crisis": "读取异辉晶钥石与晶钥石，常驻目标 3 倍领取，限时本各打一次",
}


class ApDailyOptions(QWidget):
    """每日任务配置：互斥委托分类（核心）与每日任务后的附加任务。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # 日常目标 · 往厄残影：参照异环「异象巡礼」——独立开启，从每周开始日起优先执行。
        # 详细配置（副本、难度、每周开始日、自动战斗与测试选项）仍在「周常任务」页。
        wange_box = QGroupBox("往厄残影")
        wange_layout = QVBoxLayout(wange_box)
        wange_layout.setContentsMargins(16, 18, 16, 12)
        wange_layout.setSpacing(8)
        self.wange_check = QCheckBox("往厄残影")
        self.wange_check.setChecked(bool(self.settings.weekly_wange_in_daily))
        wange_layout.addWidget(self.wange_check)
        wange_hint = QLabel(
            "参照异环「异象巡礼」：与委托每日互不影响，可同时启用；勾选后从「每周开始日」起优先执行，"
            "本周更早的日期自动跳过（周一 05:00 换周）。副本、难度、每周开始日与自动战斗等设置"
            "在「周常任务」页配置。"
        )
        wange_hint.setObjectName("hint")
        wange_hint.setWordWrap(True)
        wange_layout.addWidget(wange_hint)
        layout.addWidget(wange_box)

        commission_box = QGroupBox("委托每日")
        commission_layout = QVBoxLayout(commission_box)
        commission_layout.setContentsMargins(16, 18, 16, 12)
        commission_layout.setSpacing(8)
        target_grid = QGridLayout()
        target_grid.setHorizontalSpacing(12)
        target_grid.setVerticalSpacing(8)
        self.commission_checks: dict[str, QCheckBox] = {}
        for index, (key, label, _stages) in enumerate(COMMISSION_GROUPS):
            check = QCheckBox(label)
            self.commission_checks[key] = check
            target_grid.addWidget(check, index // 2, index % 2)
        commission_layout.addLayout(target_grid)
        commission_hint = QLabel(
            "一次只挑战一种委托类型；都不勾选时不执行委托每日。"
            "首领挑战可勾选多个关卡并按顺序轮换。"
            "活动委托会挑战游戏中当前选中的关卡，请先三星通关。"
        )
        commission_hint.setObjectName("hint")
        commission_hint.setWordWrap(True)
        commission_layout.addWidget(commission_hint)
        self.commission_detail = QWidget()
        detail_layout = QVBoxLayout(self.commission_detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)
        self.commission_combo = QComboBox()
        self.commission_combo_row = option_row("委托关卡", self.commission_combo)
        detail_layout.addWidget(self.commission_combo_row)

        self.boss_editor = QWidget()
        boss_layout = QVBoxLayout(self.boss_editor)
        boss_layout.setContentsMargins(0, 0, 0, 0)
        boss_layout.setSpacing(6)
        boss_title = QLabel("首领挑战顺序")
        boss_layout.addWidget(boss_title)
        self.boss_list = QListWidget()
        self.boss_list.setObjectName("bossList")
        self.boss_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.boss_list.setFixedHeight(196)
        self.boss_list.setToolTip("勾选要打的首领关卡，从上到下即挑战顺序")
        boss_layout.addWidget(self.boss_list)
        boss_buttons = QHBoxLayout()
        boss_buttons.setSpacing(8)
        self.boss_up = QPushButton("上移")
        self.boss_down = QPushButton("下移")
        self.boss_up.clicked.connect(lambda: self._move_boss(-1))
        self.boss_down.clicked.connect(lambda: self._move_boss(1))
        boss_buttons.addWidget(self.boss_up)
        boss_buttons.addWidget(self.boss_down)
        boss_buttons.addStretch(1)
        boss_layout.addLayout(boss_buttons)
        self.boss_progress = QLabel("")
        self.boss_progress.setObjectName("hint")
        self.boss_progress.setWordWrap(True)
        boss_layout.addWidget(self.boss_progress)
        boss_hint = QLabel(
            "勾选要打的首领关卡并排序；按顺序每打完一场退出换下一个，"
            "领取倍率与体力消耗照常，体力不够一次时停止。"
            "进度每天记录，第二天从上次打完的下一个首领继续。"
        )
        boss_hint.setObjectName("hint")
        boss_hint.setWordWrap(True)
        boss_layout.addWidget(boss_hint)
        detail_layout.addWidget(self.boss_editor)

        self.commission_difficulty = QComboBox()
        self.commission_difficulty_box = QWidget()
        difficulty_layout = QVBoxLayout(self.commission_difficulty_box)
        difficulty_layout.setContentsMargins(0, 0, 0, 0)
        difficulty_layout.setSpacing(4)
        self.commission_difficulty_row = option_row("委托难度", self.commission_difficulty)
        difficulty_layout.addWidget(self.commission_difficulty_row)
        self.commission_difficulty_hint = QLabel(
            "进本前在详情面板切换到所选难度；不指定则保持游戏内当前难度。"
            "武备获取只有 I～V 五档，基础材料和首领挑战为 I～VI；活动委托不切换难度。"
        )
        self.commission_difficulty_hint.setObjectName("hint")
        self.commission_difficulty_hint.setWordWrap(True)
        difficulty_layout.addWidget(self.commission_difficulty_hint)
        detail_layout.addWidget(self.commission_difficulty_box)

        self.commission_auto = QCheckBox("使用游戏内自动战斗")
        self.commission_auto.setChecked(bool(self.settings.commission_in_game_auto))
        detail_layout.addWidget(self.commission_auto)
        self.commission_auto_hint = QLabel(
            "关闭时由脚本战斗（闪避 / 弹反与判定阈值在「杂项」页配置），通关后开启游戏内自动战斗领取奖励；"
            "勾选后由游戏内自动战斗（F1 托管）全程完成挑战，需要该关已解锁自动战斗。"
            "未解锁自动战斗的副本不显示 F1 图标，仍由脚本战斗并自动开箱领取。"
        )
        self.commission_auto_hint.setObjectName("hint")
        self.commission_auto_hint.setWordWrap(True)
        detail_layout.addWidget(self.commission_auto_hint)

        commission_layout.addWidget(self.commission_detail)
        layout.addWidget(commission_box)

        extras_group = QGroupBox("每日任务后运行的附加任务")
        extras_layout = QVBoxLayout(extras_group)
        extras_layout.setContentsMargins(16, 18, 16, 12)
        extras_layout.setSpacing(6)
        self.extra_checks: dict[str, QCheckBox] = {}
        for key in EXTRA_TASK_KEYS:
            check = QCheckBox(DAILY_TASK_LABELS[key])
            check.setChecked(key in self.settings.extra_tasks)
            self.extra_checks[key] = check
            extras_layout.addWidget(check)
        # 危机讨伐：固定在附加任务最后执行；详细配置仍在「周常任务」页。
        self.crisis_check = QCheckBox(DAILY_TASK_LABELS["ap_weekly_crisis"])
        self.crisis_check.setChecked(bool(self.settings.weekly_crisis_in_daily))
        extras_layout.addWidget(self.crisis_check)
        extras_hint = QLabel(
            "往厄残影与委托每日完成后，按勾选顺序作为独立任务执行；危机讨伐固定排在最后。"
            "家园每日的买种子、调整耕作小屋、家园订单、制作与出售在「家园」页配置；"
            "危机讨伐的常驻目标、限时本与自动战斗在「周常任务」页配置。"
        )
        extras_hint.setObjectName("hint")
        extras_hint.setWordWrap(True)
        extras_layout.addWidget(extras_hint)
        self.exit_after_check = QCheckBox("完成后退出游戏并关闭启动器")
        self.exit_after_check.setChecked(bool(self.settings.exit_after_task))
        self.exit_after_check.toggled.connect(self._save)
        extras_layout.addWidget(self.exit_after_check)
        layout.addWidget(extras_group)

        # 恢复保存的选择：委托分类互斥，未勾选任何分类即不执行委托每日。
        active = "ap_commission_daily" in self.settings.daily_tasks
        saved_group, _stages = commission_group(self.settings.commission_target)
        boss_order = list(self.settings.commission_boss_order)
        if not boss_order and self.settings.commission_target in BOSS_COMMISSION_STAGES:
            # 旧配置只选了单个首领：显示为只勾选这一个关卡。
            boss_order = [self.settings.commission_target]
        self._populate_boss_list(boss_order)
        if active:
            self.commission_checks[saved_group].setChecked(True)
        self._populate_stages(
            saved_group if active else COMMISSION_GROUPS[0][0],
            self.settings.commission_target,
        )
        self._populate_difficulty(
            saved_group if active else COMMISSION_GROUPS[0][0],
            self.settings.commission_difficulty,
        )
        if active and not self.settings.commission_target:
            self.commission_combo.setPlaceholderText("委托目标已失效，请重新选择")
            self.commission_combo.setCurrentIndex(-1)
        self._update_detail_visibility()
        self.refresh_boss_progress()

        for check in self.extra_checks.values():
            check.toggled.connect(self._save)
        self.wange_check.toggled.connect(self._save)
        self.crisis_check.toggled.connect(self._save)
        for key, check in self.commission_checks.items():
            check.toggled.connect(
                lambda checked, category=key: self._on_category_toggled(
                    checked, category
                )
            )
        self.commission_combo.currentIndexChanged.connect(self._save)
        self.commission_difficulty.currentIndexChanged.connect(self._save)
        self.commission_auto.toggled.connect(self._save)
        self.boss_list.itemChanged.connect(self._on_boss_item_changed)
        self.boss_list.currentRowChanged.connect(self._update_boss_buttons)
        self._loading = False

    def _populate_boss_list(self, order) -> None:
        saved = [stage for stage in order if stage in BOSS_COMMISSION_STAGES]
        stages = saved + [stage for stage in BOSS_COMMISSION_STAGES if stage not in saved]
        blocker = QSignalBlocker(self.boss_list)
        self.boss_list.clear()
        for stage in stages:
            item = QListWidgetItem(stage)
            item.setData(Qt.ItemDataRole.UserRole, stage)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if stage in saved else Qt.CheckState.Unchecked
            )
            self.boss_list.addItem(item)
        del blocker
        self._refresh_boss_labels()
        if self.boss_list.currentRow() < 0 and self.boss_list.count():
            self.boss_list.setCurrentRow(0)
        self._update_boss_buttons()

    def _boss_order(self) -> list[str]:
        order: list[str] = []
        for row in range(self.boss_list.count()):
            item = self.boss_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                order.append(str(item.data(Qt.ItemDataRole.UserRole) or item.text()))
        return order

    def _refresh_boss_labels(self) -> None:
        """勾选的关卡按顺序显示 1. 2. 3. 编号，未勾选的只显示名称。"""
        blocker = QSignalBlocker(self.boss_list)
        number = 0
        for row in range(self.boss_list.count()):
            item = self.boss_list.item(row)
            stage = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
            if item.checkState() == Qt.CheckState.Checked:
                number += 1
                item.setText(f"{number}. {stage}")
            else:
                item.setText(stage)
        del blocker

    def _ensure_boss_checked(self, preferred: str = "") -> None:
        if self._boss_order():
            return
        target = preferred if preferred in BOSS_COMMISSION_STAGES else BOSS_COMMISSION_STAGES[0]
        blocker = QSignalBlocker(self.boss_list)
        for row in range(self.boss_list.count()):
            item = self.boss_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == target:
                item.setCheckState(Qt.CheckState.Checked)
                self.boss_list.setCurrentRow(row)
                break
        del blocker
        self._refresh_boss_labels()
        self._update_boss_buttons()

    def _on_boss_item_changed(self, item: QListWidgetItem) -> None:
        if self._loading:
            return
        if item.checkState() != Qt.CheckState.Checked and not self._boss_order():
            # 首领挑战至少保留一个勾选的关卡。
            blocker = QSignalBlocker(self.boss_list)
            item.setCheckState(Qt.CheckState.Checked)
            del blocker
            return
        self._refresh_boss_labels()
        self._save()

    def _move_boss(self, delta: int) -> None:
        if self._loading:
            return
        row = self.boss_list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.boss_list.count():
            return
        blocker = QSignalBlocker(self.boss_list)
        item = self.boss_list.takeItem(row)
        self.boss_list.insertItem(target, item)
        self.boss_list.setCurrentRow(target)
        del blocker
        self._refresh_boss_labels()
        self._update_boss_buttons()
        self._save()

    def _update_boss_buttons(self, *_args) -> None:
        row = self.boss_list.currentRow()
        count = self.boss_list.count()
        self.boss_up.setEnabled(row > 0)
        self.boss_down.setEnabled(0 <= row < count - 1)

    def _update_detail_visibility(self) -> None:
        category = self._selected_category()
        self.commission_detail.setVisible(bool(category))
        self.boss_editor.setVisible(category == BOSS_COMMISSION_GROUP)
        self.commission_combo_row.setVisible(category != BOSS_COMMISSION_GROUP)
        self.commission_difficulty_box.setVisible(category in COMMISSION_DIFFICULTY_MAX)

    def _populate_difficulty(self, category: str, saved: int = 0) -> None:
        max_level = COMMISSION_DIFFICULTY_MAX.get(category, 0)
        saved = saved if 0 <= saved <= MAX_DIFFICULTY else 0
        self.commission_difficulty.blockSignals(True)
        self.commission_difficulty.clear()
        self.commission_difficulty.addItem("不指定（保持游戏内当前）", 0)
        for level in range(1, max_level + 1):
            self.commission_difficulty.addItem(difficulty_label(level), level)
        if max_level and saved > max_level:
            self.commission_difficulty.addItem(
                f"{difficulty_label(saved)}（武备获取只有 I～V，按 {difficulty_label(max_level)} 执行）",
                saved,
            )
        index = self.commission_difficulty.findData(saved)
        self.commission_difficulty.setCurrentIndex(index if index >= 0 else 0)
        self.commission_difficulty.blockSignals(False)

    def refresh_boss_progress(self) -> None:
        order = self._boss_order()
        if not order:
            self.boss_progress.setText("尚未勾选首领关卡。")
            return
        state = boss_rotation.load_state()
        next_stage = boss_rotation.resolve_start(order, state)
        counts: dict[str, int] = {}
        for stage in boss_rotation.today_fought(order, state):
            counts[stage] = counts.get(stage, 0) + 1
        today = "、".join(f"{stage} ×{n}" for stage, n in counts.items()) or "暂无"
        self.boss_progress.setText(f"今日已打：{today}；下次从 {next_stage} 开始。")

    def _populate_stages(self, category: str, preferred: str = "") -> None:
        stages = next(
            (
                stages
                for key, _label, stages in COMMISSION_GROUPS
                if key == category
            ),
            (),
        )
        self.commission_combo.blockSignals(True)
        self.commission_combo.clear()
        for stage in stages:
            self.commission_combo.addItem(stage, stage)
        if preferred:
            index = self.commission_combo.findData(preferred)
            if index >= 0:
                self.commission_combo.setCurrentIndex(index)
        self.commission_combo.blockSignals(False)

    def _selected_category(self) -> str:
        for key, check in self.commission_checks.items():
            if check.isChecked():
                return key
        return ""

    def _on_category_toggled(self, checked: bool, category: str) -> None:
        if self._loading:
            return
        if checked:
            for other_key, check in self.commission_checks.items():
                if other_key != category and check.isChecked():
                    blocker = QSignalBlocker(check)
                    check.setChecked(False)
                    del blocker
            saved_group, _stages = commission_group(
                self.settings.commission_target
            )
            preferred = (
                self.settings.commission_target if saved_group == category else ""
            )
            self._populate_stages(category, preferred)
            if category == BOSS_COMMISSION_GROUP:
                self._ensure_boss_checked(preferred)
            self._populate_difficulty(category, self.settings.commission_difficulty)
        self._update_detail_visibility()
        self._save()

    def _save(self, *_args) -> None:
        if self._loading:
            return
        base = load_settings().__dict__
        category = self._selected_category()
        core = list(CORE_TASK_KEYS) if category else []
        extras = [
            key
            for key in EXTRA_TASK_KEYS
            if self.extra_checks[key].isChecked()
        ]
        boss_order = self._boss_order()
        if category == BOSS_COMMISSION_GROUP:
            target = boss_order[0] if boss_order else self.settings.commission_target
        else:
            target = self.commission_combo.currentData() or self.settings.commission_target
        if category in COMMISSION_DIFFICULTY_MAX:
            difficulty = int(self.commission_difficulty.currentData() or 0)
        else:
            # 活动或未选委托不显示难度：保留已保存的难度选择。
            difficulty = int(base.get("commission_difficulty") or 0)
        self.settings = ApSettings(
            **{
                **base,
                "exit_after_task": self.exit_after_check.isChecked(),
                "daily_tasks": core,
                "extra_tasks": extras,
                "commission_target": target,
                "commission_boss_order": boss_order,
                "commission_difficulty": difficulty,
                "commission_in_game_auto": self.commission_auto.isChecked(),
                "weekly_wange_in_daily": self.wange_check.isChecked(),
                "weekly_crisis_in_daily": self.crisis_check.isChecked(),
            }
        )
        save_settings(self.settings)
        self.refresh_boss_progress()
        changed = getattr(self, "on_changed", None)
        if callable(changed):
            changed()

    def selected_tasks(self) -> list[str]:
        enabled = {
            key
            for key in EXTRA_TASK_KEYS
            if self.extra_checks[key].isChecked()
        }
        if self._selected_category():
            enabled.update(CORE_TASK_KEYS)
        if self.wange_check.isChecked():
            enabled.add("ap_weekly_wange")
        if self.crisis_check.isChecked():
            enabled.add("ap_weekly_crisis")
        return [key for key in DAILY_RUN_ORDER if key in enabled]

    def commission_summary(self) -> str:
        category = self._selected_category()
        if not category:
            return "未选择委托类型"
        label = COMMISSION_GROUP_LABELS.get(category, category)
        suffix = ""
        max_level = COMMISSION_DIFFICULTY_MAX.get(category, 0)
        if max_level:
            level = int(self.commission_difficulty.currentData() or 0)
            if level > 0:
                if level > max_level:
                    suffix = f" · 难度 {difficulty_label(level)}（按 {difficulty_label(max_level)}）"
                else:
                    suffix = f" · 难度 {difficulty_label(level)}"
        if category == BOSS_COMMISSION_GROUP:
            order = self._boss_order()
            if not order:
                return f"{label} · 未勾选关卡{suffix}"
            text = "→".join(order)
            if len(order) > 1:
                text += "（轮换）"
            return f"{label} · {text}{suffix}"
        return (
            f"{label} · "
            f"{self.commission_combo.currentText() or self.settings.commission_target}{suffix}"
        )

    def wange_summary(self) -> str:
        settings = load_settings()
        stage = settings.weekly_wange_target or "未选择副本"
        level = int(settings.weekly_wange_difficulty or 0)
        difficulty = f" · 难度 {difficulty_label(level)}" if level > 0 else ""
        return f"{stage}{difficulty} · 每周开始日 {settings.weekly_wange_start_day}"

    def crisis_summary(self) -> str:
        return load_settings().weekly_crisis_target or "未选择常驻目标"

    def summary_labels(self) -> list[str]:
        labels = []
        for key in self.selected_tasks():
            if key == "ap_commission_daily":
                labels.append(
                    f"{DAILY_TASK_LABELS[key]}（{self.commission_summary()}）"
                )
            elif key == "ap_weekly_wange":
                labels.append(
                    f"{DAILY_TASK_LABELS[key]}（{self.wange_summary()}）"
                )
            elif key == "ap_weekly_crisis":
                labels.append(
                    f"{DAILY_TASK_LABELS[key]}（{self.crisis_summary()}）"
                )
            else:
                labels.append(DAILY_TASK_LABELS[key])
        return labels


class ApDailyRunPage(DailyFlowMixin, QWidget):
    """蓝色星原（AP）· 每日完整流程运行页（方向 A 运行台布局）。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)
    progress_game = "ap"
    daily_live_steps = ("launch", "login", "monthly")
    _MONTHLY_LOG_MARKERS = ("发现月卡提示",)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("apDaily")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("apDaily"))
        self.game_key = "ap"
        self.last_frame = None
        self.options = ApDailyOptions()
        self.exit_after_check = self.options.exit_after_check
        self.options.on_changed = self._refresh_config_summary

        self._running = False
        self._editing = False
        self._started_at: float | None = None
        self._flow_started = False
        self._flow_finished = False
        self._run_step_keys: list[str] = []
        self._step_states: dict[str, str] = {}
        self._current_step: str | None = None
        self._live_detail: str | None = None
        self._tone = ""
        self._step_widgets: dict[str, StepRow] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(12)

        action_bar = QFrame()
        action_bar.setObjectName("daActionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 0, 0, 6)
        action_layout.setSpacing(8)
        self.start_button = QPushButton("运行任务")
        self.start_button.setObjectName("start")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        action_layout.addWidget(self.start_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        action_layout.addWidget(self.stop_button)

        body = QHBoxLayout()
        body.setSpacing(14)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_container = QWidget()
        left_container.setObjectName("daLeft")
        left_col = QVBoxLayout(left_container)
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(12)
        left_scroll.setWidget(left_container)
        self._left_scroll = left_scroll
        body.addWidget(left_scroll, 3)

        flow_card = QFrame()
        flow_card.setObjectName("daCard")
        flow_layout = QVBoxLayout(flow_card)
        flow_layout.setContentsMargins(18, 14, 18, 12)
        flow_layout.setSpacing(0)
        flow_head = QHBoxLayout()
        flow_head.setSpacing(8)
        flow_titles = QVBoxLayout()
        flow_titles.setSpacing(2)
        flow_title = QLabel("执行流程")
        flow_title.setObjectName("daCardTitle")
        flow_titles.addWidget(flow_title)
        flow_hint = QLabel(
            "从每周开始日起优先执行往厄残影，再执行委托每日，最后按勾选顺序执行附加任务"
            "（危机讨伐固定排在最后）。"
        )
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("flowCount")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(12)
        for key in ("launch", "login", "monthly", *DAILY_RUN_ORDER):
            row = StepRow()
            flow_layout.addWidget(row)
            self._step_widgets[key] = row
        flow_layout.addStretch(1)
        left_col.addWidget(flow_card, 1)

        config_card = QFrame()
        config_card.setObjectName("daCard")
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(18, 14, 18, 14)
        config_layout.setSpacing(10)
        config_head = QHBoxLayout()
        config_head.setSpacing(8)
        config_title = QLabel("本次配置")
        config_title.setObjectName("daCardTitle")
        config_head.addWidget(config_title)
        config_head.addStretch(1)
        self.edit_button = QPushButton("编辑配置")
        self.edit_button.setObjectName("daLink")
        self.edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_button.setFlat(True)
        config_head.addWidget(self.edit_button)
        config_layout.addLayout(config_head)

        self.summary = QWidget()
        summary_layout = QVBoxLayout(self.summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(6)
        tasks_row = QHBoxLayout()
        tasks_row.setSpacing(8)
        tasks_caption = QLabel("模块")
        tasks_caption.setObjectName("daCaption")
        tasks_row.addWidget(tasks_caption)
        self.summary_tasks = SummaryLabel()
        self.summary_tasks.setObjectName("daSummaryExtra")
        tasks_row.addWidget(self.summary_tasks, 1)
        summary_layout.addLayout(tasks_row)
        config_layout.addWidget(self.summary)

        self.editor = QFrame()
        self.editor.setObjectName("daEditor")
        editor_layout = QVBoxLayout(self.editor)
        editor_layout.setContentsMargins(0, 12, 0, 0)
        editor_layout.setSpacing(8)
        editor_layout.addWidget(self.options)
        editor_layout.addStretch(1)
        self.editor.setVisible(False)
        config_layout.addWidget(self.editor)
        left_col.insertWidget(0, config_card, 0)

        log_card = QFrame()
        log_card.setObjectName("daCard")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 14, 16, 14)
        log_layout.setSpacing(8)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_dot = StatusDot(_TONE_COLORS["idle"])
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label, 1)
        self.elapsed_label = QLabel("")
        self.elapsed_label.setObjectName("daElapsed")
        self.elapsed_label.setVisible(False)
        status_row.addWidget(self.elapsed_label)
        log_layout.addLayout(status_row)
        self.log_view = LogView()
        self.log_view.setObjectName("log")
        self.log_view.setPlaceholderText("任务启动后，这里会显示每一步的运行记录。")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        log_layout.addWidget(self.log_view, 1)
        body.addWidget(log_card, 2)
        self._setup_run_panel(log_layout, action_bar)
        outer.addLayout(body, 1)

        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(False)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self.foreground_check.setVisible(False)

        self.edit_button.clicked.connect(self._toggle_editor)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh_elapsed)
        self._apply_tone("idle")
        self._refresh_config_summary()

    # ------------------------------------------------------------ 配置面板
    def _enabled_tasks(self) -> list[str]:
        return list(self.options.selected_tasks())

    def _refresh_config_summary(self) -> None:
        labels = self.options.summary_labels()
        self.summary_tasks.set_items(labels, "请选择至少一项每日任务")
        self.options.refresh_boss_progress()
        if not self._running:
            self._reset_flow_to_config()

    def selected_keys(self) -> list[str]:
        from ..settings import daily_actions

        return daily_actions(self._enabled_tasks())

    def remaining_daily_keys(self, keys) -> list[str]:
        """今日已完成的步骤不再派发（委托每日对应 ap_daily）。"""
        done = self._daily_done()
        return [
            key for key in keys
            if self.result_keys.get(key, key) not in done
        ]

    # ------------------------------------------------------------ 执行流程
    def _plan_steps(self) -> list[str]:
        return ["launch", "login", "monthly", *self._enabled_tasks()]

    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._live_detail = None
        self._run_step_keys = self._plan_steps()
        self._step_states = self._restore_daily_states(self._run_step_keys)
        self._render_flow()

    def _step_label(self, key: str) -> str:
        return _STEP_LABELS.get(key, DAILY_TASK_LABELS.get(key, key))

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key in keys:
            state = self._step_states.get(key, "pending")
            detail = ""
            if state == "skipped":
                detail = self.optional_skip_detail
            elif key in ("ap_weekly_wange", "ap_commission_daily", "ap_weekly_crisis"):
                if key == "ap_weekly_wange":
                    summary = self.options.wange_summary()
                elif key == "ap_commission_daily":
                    summary = self.options.commission_summary()
                else:
                    summary = "常驻目标 · " + self.options.crisis_summary()
                if state == "pending":
                    detail = summary
                elif state == "running":
                    detail = "正在刷取：" + summary
                elif state in ("failed", "stopped"):
                    detail = _STEP_DETAILS.get(key, "")
            elif state in ("running", "failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key].update_step(
                self._step_label(key), state, detail
            )
        self._refresh_timeline()

    daily_entry_key = "ap_daily"
    result_keys = {"ap_daily": "ap_commission_daily"}

    def _apply_tone(self, tone: str) -> None:
        if tone == self._tone:
            return
        self._tone = tone
        self.status_label.setProperty("tone", tone)
        repolish(self.status_label)
        self.status_dot.set_color(_TONE_COLORS.get(tone, _TONE_COLORS["idle"]))

    def _refresh_elapsed(self) -> None:
        if self._running and self._started_at is not None:
            self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))

    _LABEL_TO_KEY = {label: key for key, label in DAILY_TASK_LABELS.items()}
    _LABEL_TO_KEY.update({
        "蓝色星原-往厄残影": "ap_weekly_wange",
        "蓝色星原-危机讨伐": "ap_weekly_crisis",
    })

    def set_status(self, message: str) -> None:
        text = str(message or "")
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        tone = status_tone(text)
        self._apply_tone(tone)
        if text == "启动完成" and self._complete_launch():
            return
        if not self._running:
            if tone == "done":
                self._finish_steps("done")
            elif tone == "failed":
                self._finish_steps("failed")
            elif tone == "stopped":
                self._finish_steps("stopped")
            return
        if text in self._LABEL_TO_KEY:
            self._advance_to_step(self._LABEL_TO_KEY[text])
            return
        if tone == "done":
            # 每个独立任务结束都会报「已完成」，只收尾当前步骤，
            # 等整个任务队列结束后再由 set_status(not running) 统一收尾。
            self._complete_current()
        elif tone == "failed":
            self._fail_current()
        elif tone == "stopped":
            return
        elif "启动引擎" in text:
            # 「启动引擎」表示进入登录 / 进入大世界阶段。
            self._advance_to("login")
        elif "启动任务" in text:
            # 首个勾选步骤开始前先保持待机，等“开始任务”日志切入。
            return

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)
        if any(marker in str(message) for marker in self._MONTHLY_LOG_MARKERS):
            self._advance_to("monthly")

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.start_button.setText("运行中…" if running else "运行任务")
        self.start_button.setProperty("running", running)
        repolish(self.start_button)
        self.stop_button.setEnabled(running)
        self.options.refresh_boss_progress()
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._started_at = time.monotonic()
            self.elapsed_label.setText("00:00")
            self.elapsed_label.setVisible(True)
            self._run_step_keys = self._plan_steps()
            self._step_states = self._restore_daily_states(self._run_step_keys)
            self._current_step = None
            self._live_detail = None
            self._flow_started = True
            self._flow_finished = False
            pending = self._pending_step_keys()
            if pending:
                self._advance_to(pending[0])
            else:
                self._render_flow()
            self._apply_tone("running")
            if not self._timer.isActive():
                self._timer.start()
            return
        if self._running:
            self._running = False
            self._timer.stop()
            if self._started_at is not None:
                self.elapsed_label.setText(
                    format_elapsed(time.monotonic() - self._started_at)
                )

    def refresh_task_statuses(self) -> None:
        return None
