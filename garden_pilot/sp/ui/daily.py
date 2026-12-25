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
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import append_log_line, option_row
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from ..settings import (
    CORE_TASK_KEYS,
    DAILY_TASK_KEYS,
    DAILY_TASK_LABELS,
    EXTRA_TASK_KEYS,
    TRAINING_DUNGEON_PLACEHOLDER,
    TRAINING_DUNGEONS,
    TRAINING_OFF,
    TRAINING_TARGETS,
    SpSettings,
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
_STEP_DETAILS = {
    "sp_training": "每日主任务（体力优先）：按所选分类与副本直达历练、自动战斗并按实时精力自动领取",
    "sp_estate": "进入城中动向 → 地产，按核验流程领取普通收益",
    "sp_mail": "打开邮件只在「领取全部」按钮核验通过后领取一次",
    "sp_roam": "读取城中漫游任务行与足迹档位，领取已完成项目",
    "sp_detective": "进入侦探行令 → 纪事 / 行录，按核验条件一键收取",
}


class SpDailyOptions(QWidget):
    """每日主任务（历练）与每日任务后运行的附加任务、战斗方式。"""

    MODULE_KEYS: tuple[str, ...] = EXTRA_TASK_KEYS
    CATEGORIES: tuple[str, ...] = tuple(
        target for target in TRAINING_TARGETS if target != TRAINING_OFF
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._loading = True
        self.settings = load_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        training_group = QGroupBox("每日主任务：历练（体力刷本，优先执行）")
        training_layout = QVBoxLayout(training_group)
        training_layout.setContentsMargins(16, 18, 16, 12)
        training_layout.setSpacing(8)
        target_grid = QGridLayout()
        target_grid.setHorizontalSpacing(12)
        target_grid.setVerticalSpacing(8)
        self.training_checks: dict[str, QCheckBox] = {}
        for index, category in enumerate(self.CATEGORIES):
            check = QCheckBox(category)
            self.training_checks[category] = check
            target_grid.addWidget(check, index // 3, index % 3)
        training_layout.addLayout(target_grid)
        training_hint = QLabel(
            "一次只刷一种历练类型；都不勾选时不执行历练。"
            "选好副本后自动按实时精力消耗领奖：余额 ≥60 用双倍，≥30 用单倍，直到不足 30；不会使用稳定剂。"
            "勾选「按培养目标选副本」后优先读游戏内「培养目标」列表选第一个可打的副本，"
            "没有可用目标时回退到上方所选分类与副本。"
        )
        training_hint.setObjectName("hint")
        training_hint.setWordWrap(True)
        training_layout.addWidget(training_hint)
        self.training_detail = QWidget()
        detail_layout = QVBoxLayout(self.training_detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        detail_layout.setSpacing(8)
        self.training_dungeon = QComboBox()
        detail_layout.addWidget(option_row("副本", self.training_dungeon))
        training_layout.addWidget(self.training_detail)
        self.training_by_goal = QCheckBox(
            "按培养目标选副本（优先；没有可用目标时回退到所选分类与副本）"
        )
        self.training_by_goal.setChecked(bool(self.settings.training_by_goal))
        training_layout.addWidget(self.training_by_goal)
        self.training_goal_only = QCheckBox("仅显示当前危情等级所需材料（同步游戏内同名开关）")
        self.training_goal_only.setChecked(
            bool(self.settings.training_goal_only) and bool(self.settings.training_by_goal)
        )
        self.training_goal_only.setEnabled(self.training_by_goal.isChecked())
        training_layout.addWidget(self.training_goal_only)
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
        extras_hint = QLabel("完成历练后按勾选顺序执行；全不选时只执行历练主任务。")
        extras_hint.setObjectName("hint")
        extras_hint.setWordWrap(True)
        extras_layout.addWidget(extras_hint)
        self.exit_after_check = QCheckBox("完成后退出游戏并关闭启动器")
        self.exit_after_check.setChecked(bool(self.settings.exit_after_task))
        self.exit_after_check.toggled.connect(self._save)
        extras_layout.addWidget(self.exit_after_check)
        layout.addWidget(extras_group)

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

        # 恢复保存的选择：历练分类互斥，未勾选任何分类即不刷历练。
        active = (
            "sp_training" in self.settings.daily_tasks
            and self.settings.training_target in self.training_checks
        )
        if active:
            self.training_checks[self.settings.training_target].setChecked(True)
        initial = self.settings.training_target if active else self.CATEGORIES[0]
        self._populate_dungeons(initial)
        self.training_detail.setVisible(active)

        for check in self.task_checks.values():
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
        self.training_dungeon.currentIndexChanged.connect(self._save)
        self.daily_timeout.valueChanged.connect(self._save)
        self._loading = False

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
        self.training_goal_only.setEnabled(checked)
        if not checked and self.training_goal_only.isChecked():
            blocker = QSignalBlocker(self.training_goal_only)
            self.training_goal_only.setChecked(False)
            del blocker
        self._save()

    def _save(self, *_args) -> None:
        if self._loading:
            return
        category = self._selected_category()
        dungeons = dict(self.settings.training_dungeons or {})
        dungeon = self.training_dungeon.currentData()
        if category in TRAINING_DUNGEONS and dungeon:
            dungeons[category] = dungeon
        tasks = [key for key in CORE_TASK_KEYS if key == "sp_training" and category]
        extras = [
            key for key in EXTRA_TASK_KEYS if self.task_checks[key].isChecked()
        ]
        self.settings = replace(
            load_settings(),
            daily_tasks=tasks,
            extra_tasks=extras,
            exit_after_task=self.exit_after_check.isChecked(),
            training_target=category or TRAINING_OFF,
            training_dungeons=dungeons,
            training_by_goal=self.training_by_goal.isChecked(),
            training_goal_only=self.training_goal_only.isChecked(),
            combat_hold_attack=self.combat_hold.isChecked(),
            combat_parry=self.combat_parry.isChecked(),
            combat_dodge=self.combat_dodge.isChecked(),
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
        if category:
            enabled.update(CORE_TASK_KEYS)
        return [key for key in DAILY_TASK_KEYS if key in enabled]

    def training_summary(self) -> str:
        category = self._selected_category()
        if not category:
            return "不刷"
        dungeon = self.training_dungeon.currentData() or TRAINING_DUNGEON_PLACEHOLDER
        if self.training_by_goal.isChecked():
            only = "仅当前危情等级材料" if self.training_goal_only.isChecked() else "全部材料"
            return (
                f"按培养目标选副本（{only}）· 回退 {category} · {dungeon} · "
                "自动按实时精力消耗领奖"
            )
        return f"{category} · {dungeon} · 自动按实时精力消耗领奖"


class SpDailyRunPage(DailyFlowMixin, QWidget):
    """白银之城（SP）· 一键日常运行页（方向 A 运行台布局）。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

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
        self._step_widgets: dict[str, tuple[QFrame, StepRow]] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(12)

        action_bar = QFrame()
        action_bar.setObjectName("daActionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(12, 10, 16, 10)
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
        action_layout.addStretch(1)
        shortcut_hint = QLabel("每日任务 · 白银之城")
        shortcut_hint.setObjectName("daMuted")
        action_layout.addWidget(shortcut_hint)
        outer.addWidget(action_bar, 0)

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
            "每日主任务先执行历练（体力刷本优先），完成后按勾选顺序执行附加任务："
            "城市地产、邮件、城中漫游/足迹、侦探行令。默认不保存执行报告。"
        )
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("daCaption")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(8)
        for key in (*DAILY_TASK_KEYS, "sp_coffee"):
            sep = QFrame()
            sep.setObjectName("daSep")
            sep.setFixedHeight(1)
            row = StepRow()
            flow_layout.addWidget(sep)
            flow_layout.addWidget(row)
            self._step_widgets[key] = (sep, row)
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
        self.edit_button = QPushButton("编辑")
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
        left_col.addWidget(config_card, 0)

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
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        self.elapsed_label = QLabel("")
        self.elapsed_label.setObjectName("daElapsed")
        self.elapsed_label.setVisible(False)
        status_row.addWidget(self.elapsed_label)
        log_layout.addLayout(status_row)
        log_title = QLabel("流程日志")
        log_title.setObjectName("daCardTitle")
        log_layout.addWidget(log_title)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        log_layout.addWidget(self.log_view, 1)
        body.addWidget(log_card, 2)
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
        self._reset_flow_to_config()
        self._refresh_config_summary()

    # ------------------------------------------------------------ 配置面板
    def _on_config_changed(self) -> None:
        self._refresh_config_summary()

    def _toggle_editor(self) -> None:
        self._editing = not self._editing
        self.summary.setVisible(not self._editing)
        self.editor.setVisible(self._editing)
        self.edit_button.setText("收起" if self._editing else "编辑")
        if self._editing:
            QTimer.singleShot(
                0, lambda: self._left_scroll.ensureWidgetVisible(self.editor, 0, 16)
            )
        else:
            self._refresh_config_summary()

    def _enabled_tasks(self) -> list[str]:
        return list(self.options.selected_tasks())

    def _refresh_config_summary(self) -> None:
        tasks = self._enabled_tasks()
        training = self.options.training_summary()
        self.summary_training.setText(
            f"✓ 历练（{training}）"
            if "sp_training" in tasks
            else "未选择（不刷）"
        )
        labels = [
            DAILY_TASK_LABELS[key] for key in tasks if key in EXTRA_TASK_KEYS
        ]
        self.summary_tasks.setText(
            "　".join("✓ " + name for name in labels) if labels else "无附加任务"
        )
        if not self._running:
            self._reset_flow_to_config()

    def selected_keys(self) -> list[str]:
        from ..settings import daily_actions

        return daily_actions(self._enabled_tasks())

    # ------------------------------------------------------------ 执行流程
    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._live_detail = None
        self._step_states = {}
        self._run_step_keys = [self.result_keys.get(key, key) for key in self.selected_keys()]
        self._render_flow()

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key, (sep, row) in self._step_widgets.items():
            visible = key in keys
            sep.setVisible(visible)
            row.setVisible(visible)
        done = 0
        for key in keys:
            state = self._step_states.get(key, "pending")
            if state == "done":
                done += 1
            detail = ""
            if state == "running":
                detail = (
                    self._live_detail
                    if key == self._current_step and self._live_detail
                    else _STEP_DETAILS.get(key, "进行中…")
                )
            elif state in ("failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key][1].update_step(
                DAILY_TASK_LABELS.get(key, key), state, detail
            )
        total = len(keys)
        if self._flow_started:
            self.flow_count.setText(f"{done} / {total} 完成")
        else:
            self.flow_count.setText(f"共 {total} 步")

    daily_entry_key = "sp_daily"
    result_keys = {"sp_daily": "sp_training"}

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
    }
    _LABEL_TO_KEY = {label: key for key, label in DAILY_TASK_LABELS.items()}

    def set_status(self, message: str) -> None:
        text = str(message or "")
        self.status_label.setText(text)
        tone = status_tone(text)
        self._apply_tone(tone)
        if not self._running:
            if tone == "done":
                self._finish_steps("done")
            elif tone == "failed":
                self._finish_steps("failed")
            elif tone == "stopped":
                self._finish_steps("stopped")
            return
        if text in self._LABEL_TO_KEY:
            # 附加任务以自身名称作为步骤状态，推进到对应步骤。
            self._advance_to(self._LABEL_TO_KEY[text])
            return
        if text.startswith("当前模块："):
            title = text[len("当前模块：") :].strip()
            if title.startswith("历练"):
                self._advance_to("sp_training")
                self._live_detail = title
                self._render_flow()
                return
            key = self._TITLE_TO_KEY.get(title)
            if key is not None:
                self._advance_to(key)
                self._live_detail = title
                self._render_flow()
                return
        if tone == "done":
            # 每个独立任务结束都会报「已完成」，只收尾当前步骤，
            # 等整个任务队列结束后再由 set_running(False) 后的状态统一收尾。
            self._complete_current()
        elif tone == "failed":
            self._fail_current()
        elif tone == "stopped":
            return
        elif "启动引擎" in text:
            return
        else:
            self._live_detail = text
            self._render_flow()

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.start_button.setText("运行中…" if running else "运行任务")
        self.start_button.setProperty("running", running)
        repolish(self.start_button)
        self.stop_button.setEnabled(running)
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._started_at = time.monotonic()
            self.elapsed_label.setText("00:00")
            self.elapsed_label.setVisible(True)
            self._run_step_keys = [self.result_keys.get(key, key) for key in self.selected_keys()]
            self._step_states = {}
            self._current_step = None
            self._live_detail = None
            self._flow_started = True
            self._flow_finished = False
            if self._run_step_keys:
                self._advance_to(self._run_step_keys[0])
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
