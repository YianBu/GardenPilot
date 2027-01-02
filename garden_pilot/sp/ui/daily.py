"""白银之城（SP）· 每日任务运行台页面（一键日常模块）。"""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_art import LogView, set_symbol
from ...ui_common import append_log_line, option_row
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from ..settings import (
    CORE_TASK_KEYS,
    DAILY_RESULT_KEYS,
    DAILY_TASK_KEYS,
    DAILY_TASK_LABELS,
    EXTRA_TASK_KEYS,
    FREE_REWARD_KEYS,
    TRAINING_CATEGORIES,
    TRAINING_DUNGEON_PLACEHOLDER,
    TRAINING_DUNGEONS,
    TRAINING_OFF,
    WEEKLY_REVIEW_COST,
    WEEKLY_REVIEW_DUNGEONS,
    WEEKLY_REVIEW_MAX_COUNT,
    WEEKLY_TASK_KEYS,
    SpSettings,
    load_settings,
    remaining_daily_actions,
    save_settings,
    training_selected,
    weekly_review_configured,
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
    "sp_weekly_review": "重案回顾",
    "sp_roam": "城中漫游",
    "sp_hotel": "旅馆",
}
_STEP_DETAILS = {
    "launch": "正在启动游戏并等待登录…",
    "login": "等待进入大世界",
    "monthly": "发现月卡提示时自动领取",
    "sp_weekly_review": "按培养目标或所选副本完成重案回顾",
    "sp_training": "按培养目标或所选分类刷取体力副本",
    "sp_estate": "进入城中动向 → 地产领取收益",
    "sp_mail": "打开邮件并领取附件",
    "sp_roam": "领取城中漫游任务与足迹奖励",
    "sp_detective": "进入侦探行令收取纪事 / 行录奖励",
    "sp_reputation": "领取可领的免费声望奖励",
    "sp_achievement": "领取免费成就奖励",
    "sp_coffee": "按订单制作并领取空闲行程奖励",
    "sp_hotel": "按所选层级与难度刷取旅馆",
}


class SpDailyOptions(QWidget):
    """每日主任务（培养目标 / 重案回顾 / 分类副本）、附加任务、免费奖励与战斗方式。"""

    MODULE_KEYS: tuple[str, ...] = EXTRA_TASK_KEYS
    CATEGORIES: tuple[str, ...] = TRAINING_CATEGORIES

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        training_group = QGroupBox("每日主任务（体力刷本，优先执行）")
        training_layout = QVBoxLayout(training_group)
        training_layout.setContentsMargins(16, 18, 16, 12)
        training_layout.setSpacing(8)
        self._training_layout = training_layout

        # 1) 培养目标
        self.training_by_goal = QCheckBox(
            "按游戏内培养目标选择副本（优先重案回顾）"
        )
        self.training_by_goal.setChecked(bool(self.settings.training_by_goal))
        training_layout.addWidget(self.training_by_goal)

        # 2) 重案回顾（每周最多 3 次）+ 副本下拉（阶段固定最高已解锁，不显示选项）
        self.weekly_row = QWidget()
        weekly_layout = QHBoxLayout(self.weekly_row)
        weekly_layout.setContentsMargins(0, 0, 0, 0)
        weekly_layout.setSpacing(8)
        self.weekly_review_check = QCheckBox(
            f"重案回顾（每周最多 {WEEKLY_REVIEW_MAX_COUNT} 次）"
        )
        self.weekly_review_check.setChecked(bool(self.settings.weekly_review_enabled))
        weekly_layout.addWidget(self.weekly_review_check)
        self.weekly_review_dungeon = QComboBox()
        self.weekly_review_dungeon.setAccessibleName("重案回顾副本")
        for name in WEEKLY_REVIEW_DUNGEONS:
            self.weekly_review_dungeon.addItem(name, name)
        weekly_index = self.weekly_review_dungeon.findData(self.settings.weekly_review_dungeon)
        if weekly_index >= 0:
            self.weekly_review_dungeon.setCurrentIndex(weekly_index)
        self.weekly_review_dungeon.setEnabled(self.weekly_review_check.isChecked())
        weekly_layout.addWidget(self.weekly_review_dungeon)
        cost = QLabel(f"每次 {WEEKLY_REVIEW_COST} 精力")
        cost.setObjectName("hint")
        weekly_layout.addWidget(cost)
        weekly_layout.addStretch(1)
        training_layout.addWidget(self.weekly_row)

        # 3) 普通分类：互斥四选一
        target_grid = QGridLayout()
        target_grid.setHorizontalSpacing(12)
        target_grid.setVerticalSpacing(8)
        self.training_checks: dict[str, QCheckBox] = {}
        for index, category in enumerate(self.CATEGORIES):
            check = QCheckBox(category)
            self.training_checks[category] = check
            target_grid.addWidget(check, index // len(self.CATEGORIES), index % len(self.CATEGORIES))
        training_layout.addLayout(target_grid)

        # 4) 副本下拉（对应所选分类）
        self.training_detail = QWidget()
        detail_layout = QVBoxLayout(self.training_detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)
        self.training_dungeon = QComboBox()
        detail_layout.addWidget(option_row("副本", self.training_dungeon))
        training_layout.addWidget(self.training_detail)

        # 5) 另起一行：仅显示当前危情等级所需材料（默认打开）
        self.goal_only_row = QWidget()
        goal_only_layout = QHBoxLayout(self.goal_only_row)
        goal_only_layout.setContentsMargins(0, 0, 0, 0)
        goal_only_layout.setSpacing(8)
        self.training_goal_only = QCheckBox("仅显示当前危情等级所需材料（同步游戏内开关）")
        self.training_goal_only.setChecked(bool(self.settings.training_goal_only))
        self.training_goal_only.setEnabled(self.training_by_goal.isChecked())
        goal_only_layout.addWidget(self.training_goal_only)
        goal_only_layout.addStretch(1)
        training_layout.addWidget(self.goal_only_row)

        goal_hint = QLabel(
            "培养目标里有重案回顾时，即使未勾选也会优先执行。没有时按上面的重案回顾设置执行。"
            "历练优先选首个可直达的普通副本，否则按所选分类执行，未选则跳过。"
        )
        review_hint = QLabel(
            f"两个重案回顾副本每周共用 {WEEKLY_REVIEW_MAX_COUNT} 次。一次只刷一个副本，次数用完后本周跳过。"
        )
        training_hint = QLabel("历练分类四选一。精力满 60 领双倍，满 30 领单倍，不足 30 停止，不使用稳定剂。")
        for hint in (goal_hint, review_hint, training_hint):
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            training_layout.addWidget(hint)

        def sync_hints():
            by_goal = self.training_by_goal.isChecked()
            goal_hint.setVisible(by_goal)
            review_hint.setVisible(by_goal or self.weekly_review_check.isChecked())

        self.training_by_goal.toggled.connect(sync_hints)
        self.weekly_review_check.toggled.connect(sync_hints)
        sync_hints()
        layout.addWidget(training_group)

        extras_group = QGroupBox("每日任务后运行的附加任务")
        extras_layout = QVBoxLayout(extras_group)
        extras_layout.setContentsMargins(16, 18, 16, 12)
        extras_layout.setSpacing(6)
        self.task_checks: dict[str, QCheckBox] = {}
        for key in self.MODULE_KEYS:
            check = QCheckBox(DAILY_TASK_LABELS[key])
            check.setChecked(key in self.settings.extra_tasks)
            self.task_checks[key] = check
            extras_layout.addWidget(check)
        extras_hint = QLabel("完成每日主任务后按勾选顺序执行；全不选时只执行主任务。")
        extras_hint.setObjectName("hint")
        extras_hint.setWordWrap(True)
        extras_layout.addWidget(extras_hint)
        self.roam_topup = QCheckBox("日常最后自动补到 100 足迹")
        self.roam_topup.setChecked(self.settings.roam_topup)
        extras_layout.addWidget(self.roam_topup)
        self.roam_methods = QWidget()
        methods = QVBoxLayout(self.roam_methods)
        methods.setContentsMargins(22, 0, 0, 4)
        self.roam_checks = {}
        for field_name, title in (
            ("roam_wolf", "抓 1 个狼人，不领奖"),
            ("roam_hotel", "打 1 次旅馆，不开宝箱、不用会员印章"),
            ("roam_idle", "允许速清 1 次，最多消耗 20 点空闲行程"),
            ("roam_energy", "允许刷所选历练副本，最多消耗 150 精力，不用体力药"),
        ):
            check = QCheckBox(title)
            check.setChecked(getattr(self.settings, field_name))
            self.roam_checks[field_name] = check
            methods.addWidget(check)
        hint = QLabel("优先免费任务。每次补做后回到漫游复核，进度未变就停止。补做历练须手选副本。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        methods.addWidget(hint)
        extras_layout.addWidget(self.roam_methods)
        self.task_checks["sp_roam"].toggled.connect(self._sync_roam)
        self.roam_topup.toggled.connect(self._sync_roam)
        self._sync_roam()
        self.exit_after_check = QCheckBox("完成后退出游戏并关闭启动器")
        self.exit_after_check.setChecked(bool(self.settings.exit_after_task))
        self.exit_after_check.toggled.connect(self._save)
        extras_layout.addWidget(self.exit_after_check)
        layout.addWidget(extras_group)

        free_group = QGroupBox("每日免费奖励（随每日运行）")
        free_layout = QVBoxLayout(free_group)
        free_layout.setContentsMargins(16, 18, 16, 12)
        free_layout.setSpacing(6)
        self.free_checks: dict[str, QCheckBox] = {}
        free_values = {
            "sp_reputation": bool(self.settings.claim_reputation),
            "sp_achievement": bool(self.settings.claim_achievement),
        }
        for key in FREE_REWARD_KEYS:
            check = QCheckBox(DAILY_TASK_LABELS[key])
            check.setChecked(free_values[key])
            self.free_checks[key] = check
            free_layout.addWidget(check)
        free_hint = QLabel(
            "邮件之后顺手领取主菜单里的免费声望与成就奖励，不消耗任何资源；取消勾选则不跑对应项目。"
        )
        free_hint.setObjectName("hint")
        free_hint.setWordWrap(True)
        free_layout.addWidget(free_hint)
        for check in self.free_checks.values():
            check.toggled.connect(self._save)
        layout.addWidget(free_group)

        combat_group = QGroupBox("战斗方式（原版简化模式）")
        combat_layout = QVBoxLayout(combat_group)
        combat_layout.setContentsMargins(16, 18, 16, 12)
        combat_layout.setSpacing(6)
        self.combat_hold = QCheckBox("左键长按普攻")
        self.combat_hold.setChecked(self.settings.combat_hold_attack)
        combat_layout.addWidget(self.combat_hold)
        self.combat_parry = QCheckBox("右键格挡（时缓中央化解提示）")
        self.combat_parry.setChecked(self.settings.combat_parry)
        combat_layout.addWidget(self.combat_parry)
        self.combat_dodge = QCheckBox("Shift 闪避（时缓中央闪避提示）")
        self.combat_dodge.setChecked(self.settings.combat_dodge)
        combat_layout.addWidget(self.combat_dodge)
        layout.addWidget(combat_group)

        timeout_row = QWidget()
        timeout_layout = QHBoxLayout(timeout_row)
        timeout_layout.setContentsMargins(0, 0, 0, 0)
        timeout_layout.addWidget(QLabel("一键日常总超时（秒）"))
        self.daily_timeout = QSpinBox()
        self.daily_timeout.setRange(60, 3600)
        self.daily_timeout.setValue(int(self.settings.daily_timeout))
        timeout_layout.addWidget(self.daily_timeout)
        timeout_layout.addStretch(1)
        layout.addWidget(timeout_row)

        # 恢复保存的选择：分类互斥；都不勾且未勾培养目标/重案回顾时不跑主任务。
        if self.settings.training_target in self.training_checks:
            self.training_checks[self.settings.training_target].setChecked(True)
        initial = (
            self.settings.training_target
            if self.settings.training_target in self.training_checks
            else self.CATEGORIES[0]
        )
        self._populate_dungeons(initial)
        self.training_detail.setVisible(bool(self._selected_category()))

        for check in (*self.task_checks.values(), self.roam_topup, *self.roam_checks.values()):
            check.toggled.connect(self._save)
        for category, check in self.training_checks.items():
            check.toggled.connect(
                lambda checked, name=category: self._on_category_toggled(
                    checked, name
                )
            )
        for widget in (
            self.combat_hold,
            self.combat_parry,
            self.combat_dodge,
        ):
            widget.toggled.connect(self._save)
        self.training_by_goal.toggled.connect(self._on_goal_toggled)
        self.training_goal_only.toggled.connect(self._save)
        self.weekly_review_check.toggled.connect(self._on_weekly_toggled)
        self.weekly_review_dungeon.currentIndexChanged.connect(self._save)
        self.training_dungeon.currentIndexChanged.connect(self._save)
        self.daily_timeout.valueChanged.connect(self._save)
        self._loading = False

    def _sync_roam(self) -> None:
        enabled = self.task_checks["sp_roam"].isChecked()
        self.roam_topup.setEnabled(enabled)
        self.roam_methods.setVisible(enabled and self.roam_topup.isChecked())

    def _populate_dungeons(self, category: str) -> None:
        saved = str((self.settings.training_dungeons or {}).get(category, "") or "")
        self.training_dungeon.blockSignals(True)
        self.training_dungeon.clear()
        self.training_dungeon.addItem(TRAINING_DUNGEON_PLACEHOLDER, "")
        for dungeon in TRAINING_DUNGEONS.get(category, ()):
            self.training_dungeon.addItem(dungeon, dungeon)
        index = self.training_dungeon.findData(saved)
        if index >= 0:
            self.training_dungeon.setCurrentIndex(index)
        self.training_dungeon.blockSignals(False)

    def _selected_category(self) -> str:
        for category, check in self.training_checks.items():
            if check.isChecked():
                return category
        return ""

    def _on_category_toggled(self, checked: bool, category: str) -> None:
        if self._loading:
            return
        if checked:
            for other, check in self.training_checks.items():
                if other != category and check.isChecked():
                    blocker = QSignalBlocker(check)
                    check.setChecked(False)
                    del blocker
            self._populate_dungeons(category)
            self.training_detail.setVisible(True)
        elif not self._selected_category():
            self.training_detail.setVisible(False)
        self._save()

    def _on_goal_toggled(self, checked: bool) -> None:
        # 取消勾选培养目标时保留「仅显示当前危情等级所需材料」的勾选状态（只是灰显），重新勾上即恢复。
        self.training_goal_only.setEnabled(checked)
        self._save()

    def _on_weekly_toggled(self, checked: bool) -> None:
        self.weekly_review_dungeon.setEnabled(checked)
        self._save()

    def _save(self, *_args) -> None:
        if self._loading:
            return
        category = self._selected_category()
        dungeons = dict(self.settings.training_dungeons or {})
        dungeon = self.training_dungeon.currentData()
        if category in TRAINING_DUNGEONS and dungeon:
            dungeons[category] = dungeon
        weekly_enabled = self.weekly_review_check.isChecked()
        by_goal = self.training_by_goal.isChecked()
        tasks = [
            key
            for key in CORE_TASK_KEYS
            if (key == "sp_weekly_review" and weekly_enabled)
            or (key == "sp_training" and (by_goal or bool(category)))
        ]
        extras = [
            key for key in EXTRA_TASK_KEYS if self.task_checks[key].isChecked()
        ]
        weekly_dungeon = self.weekly_review_dungeon.currentData() or WEEKLY_REVIEW_DUNGEONS[0]
        self.settings = replace(
            load_settings(),
            daily_tasks=tasks,
            extra_tasks=extras,
            roam_topup=self.roam_topup.isChecked(),
            **{name: check.isChecked() for name, check in self.roam_checks.items()},
            exit_after_task=self.exit_after_check.isChecked(),
            training_target=category or TRAINING_OFF,
            training_dungeons=dungeons,
            training_by_goal=by_goal,
            training_goal_only=self.training_goal_only.isChecked(),
            weekly_review_enabled=weekly_enabled,
            weekly_review_dungeon=weekly_dungeon,
            combat_hold_attack=self.combat_hold.isChecked(),
            combat_parry=self.combat_parry.isChecked(),
            combat_dodge=self.combat_dodge.isChecked(),
            claim_reputation=self.free_checks["sp_reputation"].isChecked(),
            claim_achievement=self.free_checks["sp_achievement"].isChecked(),
            daily_timeout=int(self.daily_timeout.value()),
        )
        save_settings(self.settings)
        changed = getattr(self, "on_changed", None)
        if callable(changed):
            changed()

    def selected_tasks(self) -> list[str]:
        category = self._selected_category()
        enabled = {
            key for key in EXTRA_TASK_KEYS if self.task_checks[key].isChecked()
        }
        if category or self.training_by_goal.isChecked():
            enabled.add("sp_training")
        if self.weekly_review_check.isChecked():
            enabled.add("sp_weekly_review")
        return [key for key in DAILY_TASK_KEYS if key in enabled]

    def training_summary(self) -> str:
        parts: list[str] = []
        if self.weekly_review_check.isChecked():
            dungeon = self.weekly_review_dungeon.currentData() or WEEKLY_REVIEW_DUNGEONS[0]
            parts.append(f"重案回顾（{dungeon}）")
        category = self._selected_category()
        dungeon = self.training_dungeon.currentData() or TRAINING_DUNGEON_PLACEHOLDER
        if self.training_by_goal.isChecked():
            only = "仅当前危情等级材料" if self.training_goal_only.isChecked() else "全部材料"
            if category:
                parts.append(f"培养目标（{only}；回退 {category} · {dungeon}）")
            else:
                parts.append(f"培养目标（{only}；无回退副本）")
        elif category:
            parts.append(f"{category} · {dungeon}")
        return "　".join("✓ " + part for part in parts) if parts else "不刷"


class SpDailyRunPage(DailyFlowMixin, QWidget):
    """白银之城（SP）· 一键日常运行页（方向 A 运行台布局）。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)
    progress_game = "sp"
    daily_live_steps = ("launch", "login", "monthly")
    _MONTHLY_LOG_MARKERS = ("领取月卡", "关闭月卡弹窗")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("spDaily")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("spDaily"))
        self.game_key = "sp"
        self.last_frame = None
        self.options = SpDailyOptions()
        self.exit_after_check = self.options.exit_after_check
        self.options.on_changed = self._on_config_changed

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
        self.start_button.clicked.connect(self._run_or_stop)
        action_layout.addWidget(self.start_button)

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
        self.flow_hint = flow_hint = QLabel()
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("flowCount")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(12)
        self._flow_layout = flow_layout
        self._first_row = flow_layout.count()
        for key in ("launch", "login", "monthly", *DAILY_TASK_KEYS, *FREE_REWARD_KEYS, *WEEKLY_TASK_KEYS):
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
        modules_row = QHBoxLayout()
        modules_row.setSpacing(8)
        main_caption = QLabel("主任务")
        main_caption.setObjectName("daCaption")
        modules_row.addWidget(main_caption)
        self.summary_training = QLabel("")
        self.summary_training.setObjectName("daSummaryExtra")
        self.summary_training.setWordWrap(True)
        modules_row.addWidget(self.summary_training, 1)
        summary_layout.addLayout(modules_row)
        training_row = QHBoxLayout()
        training_row.setSpacing(8)
        training_caption = QLabel("附加任务")
        training_caption.setObjectName("daCaption")
        training_row.addWidget(training_caption)
        self.summary_tasks = QLabel("")
        self.summary_tasks.setObjectName("daSummaryExtra")
        self.summary_tasks.setWordWrap(True)
        training_row.addWidget(self.summary_tasks, 1)
        summary_layout.addLayout(training_row)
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
    def _on_config_changed(self) -> None:
        self._refresh_config_summary()

    def _enabled_tasks(self) -> list[str]:
        return list(self.options.selected_tasks())

    def _refresh_config_summary(self) -> None:
        tasks = self._enabled_tasks()
        training = self.options.training_summary()
        self.summary_training.setText(
            training if training != "不刷" else "未选择（不刷）"
        )
        labels = [
            DAILY_TASK_LABELS[key] for key in tasks if key in EXTRA_TASK_KEYS
        ]
        current = self.options.settings
        free_labels = []
        if current.claim_reputation:
            free_labels.append(DAILY_TASK_LABELS["sp_reputation"])
        if current.claim_achievement:
            free_labels.append(DAILY_TASK_LABELS["sp_achievement"])
        parts = []
        if labels:
            parts.append("　".join("✓ " + name for name in labels))
        if free_labels:
            parts.append("免费：" + "　".join("✓ " + name for name in free_labels))
        if current.roam_topup and "sp_roam" in tasks:
            parts.append("日常最后补足迹至 100")
        self.summary_tasks.setText("　".join(parts) if parts else "无附加任务")
        if not self._running:
            self._reset_flow_to_config()

    def selected_keys(self) -> list[str]:
        from ..settings import daily_actions

        return daily_actions(self.options.settings)

    def remaining_daily_keys(self, keys) -> list[str]:
        """今日已完成的步骤不再派发（历练对应 sp_daily）。"""
        return remaining_daily_actions(keys, self._daily_done())

    def _load_flow(self) -> None:
        self._outcome_details = {}
        keys = ["launch", "login", "monthly"] + [
            self.result_keys.get(key, key) for key in self.selected_keys()
        ]
        self._run_step_keys = keys
        self._step_states = self._restore_daily_states(keys)
        # 编号、进度条和实际控件顺序必须一致，包括旅馆接管与足迹补满。
        for index, key in enumerate(keys, self._first_row):
            row = self._step_widgets[key]
            if self._flow_layout.indexOf(row) != index:
                self._flow_layout.removeWidget(row)
                self._flow_layout.insertWidget(index, row)
        current = self.options.settings
        if "sp_hotel" in keys:
            hint = "今天由旅馆替代重案回顾和历练。"
            if current.hotel_mode == "weekly" and training_selected(current):
                hint += "周常达标后，精力足够时在旅馆步骤内补跑历练。"
        elif "sp_weekly_review" in keys:
            hint = "先核对重案回顾剩余次数。" if "sp_training" not in keys else "先跑重案回顾，再用剩余精力历练。"
        elif weekly_review_configured(current):
            hint = "本周重案回顾已完成。"
        else:
            hint = ""
        if current.roam_topup and "sp_roam" in keys:
            hint += "最后补足迹至 100。"
        self.flow_hint.setText(hint + "已完成的步骤会自动跳过。")

    # ------------------------------------------------------------ 执行流程
    def _step_label(self, key: str) -> str:
        return _STEP_LABELS.get(key, DAILY_TASK_LABELS.get(key, key))

    def _target_summary(self, key: str) -> str:
        """目标步骤当前选择的配置，空闲时与进行中显示在步骤下方（同鸣潮「体力副本」）。"""
        opts = self.options
        if key == "sp_weekly_review":
            if opts.weekly_review_check.isChecked():
                return str(opts.weekly_review_dungeon.currentData() or WEEKLY_REVIEW_DUNGEONS[0])
            if opts.training_by_goal.isChecked():
                return "按培养目标"
            return ""
        if key == "sp_training":
            category = opts._selected_category()
            dungeon = opts.training_dungeon.currentData() or TRAINING_DUNGEON_PLACEHOLDER
            if opts.training_by_goal.isChecked():
                return f"培养目标 · 回退 {category}" if category else "培养目标"
            if category:
                return f"{category} · {dungeon}"
        return ""

    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._live_detail = None
        self._load_flow()
        self._render_flow()

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key in keys:
            state = self._step_states.get(key, "pending")
            detail = self._outcome_details.get(key, "")
            summary = self._target_summary(key)
            if state == "skipped":
                detail = self.optional_skip_detail
            elif state == "running":
                detail = "正在刷取：" + summary if summary else _STEP_DETAILS.get(key, "")
            elif state == "pending" and not detail and summary:
                detail = summary
            elif not detail and state in ("failed", "stopped"):
                detail = "执行失败" if state == "failed" else "已停止"
            self._step_widgets[key].update_step(
                self._step_label(key), state, detail
            )
        self._refresh_timeline()

    daily_entry_key = "sp_daily"
    result_keys = DAILY_RESULT_KEYS

    def _accept_live_progress(self):
        # 子任务内部也会上报「已完成」。仅 apply_results 收到的逐项结果可写入今日进度。
        return False

    def apply_results(self, rows):
        rows = list(rows)
        for row in rows:
            key = self.result_keys.get(row["key"], row["key"])
            if key not in self._run_step_keys:
                continue
            reason = str(row.get("evidence") or "").splitlines()
            if row["outcome"] in ("blocked", "unstarted", "deferred"):
                detail = "未执行，等待重试" if not reason else "未执行 · " + reason[0]
            elif row["outcome"] in ("failed", "uncertain", "empty", "stopped") and reason:
                detail = reason[0]
            else:
                continue
            self._outcome_details[key] = detail if len(detail) <= 85 else detail[:84] + "…"
        super().apply_results(rows)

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

    _TITLE_TO_KEY = {
        "城市地产": "sp_estate",
        "邮件": "sp_mail",
        "城中漫游/足迹": "sp_roam",
        "侦探行令": "sp_detective",
        "声望奖励": "sp_reputation",
        "成就奖励": "sp_achievement",
        "重案回顾（每周）": "sp_weekly_review",
        "自动重案回顾": "sp_weekly_review",
    }
    _LABEL_TO_KEY = {label: key for key, label in DAILY_TASK_LABELS.items()}
    _LABEL_TO_KEY.update({
        "重案回顾": "sp_weekly_review",
        "重案回顾（每周）": "sp_weekly_review",
        "咖啡工坊": "sp_coffee",
        "白银之城-咖啡工坊": "sp_coffee",
        "希尔伯特旅馆": "sp_hotel",
        "白银之城-旅馆": "sp_hotel",
        "白银之城-重案回顾（每周）": "sp_weekly_review",
        "白银之城每日": "sp_training",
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
            # 附加任务 / 周常任务以自身名称作为步骤状态，推进到对应步骤。
            self._advance_to_step(self._LABEL_TO_KEY[text])
            return
        if text == "启动引擎":
            # 「启动引擎」表示进入登录 / 进入大世界阶段。
            self._advance_to("login")
            return
        if text.startswith("当前模块："):
            title = text[len("当前模块：") :].strip()
            if title.startswith("历练"):
                self._advance_to_step("sp_training")
                return
            key = self._TITLE_TO_KEY.get(title) or self._LABEL_TO_KEY.get(title)
            if key is not None:
                self._advance_to_step(key)
            return
        if text in ("已完成", "完成"):
            # 每个独立任务结束都会报「已完成」，只收尾当前步骤，
            # 等整个任务队列结束后再由 set_running(False) 后的状态统一收尾。
            self._complete_current()
        elif text.startswith("失败："):
            self._fail_current()
        elif tone == "stopped":
            return

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)
        if any(marker in str(message) for marker in self._MONTHLY_LOG_MARKERS):
            self._advance_to("monthly")

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def _run_or_stop(self):
        if self._running:
            self.stop_requested.emit(self)
        else:
            self.run_requested.emit(self)

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setText("全部停止" if running else "运行任务")
        self.start_button.setToolTip("停止所有正在运行的任务并清空计划队列" if running else "")
        self.start_button.setProperty("stopAll", running)
        set_symbol(self.start_button, "stopped" if running else "play", color="#FFFFFF")
        repolish(self.start_button)
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._started_at = time.monotonic()
            self.elapsed_label.setText("00:00")
            self.elapsed_label.setVisible(True)
            self._load_flow()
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
