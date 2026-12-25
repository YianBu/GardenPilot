"""蓝色星原（AP）· 每日任务运行台页面。"""

from __future__ import annotations

import time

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
    QVBoxLayout,
    QWidget,
)

from ...ui_common import append_log_line, option_row
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from ..settings import (
    COMMISSION_GROUP_LABELS,
    COMMISSION_GROUPS,
    CORE_TASK_KEYS,
    DAILY_RUN_ORDER,
    DAILY_TASK_LABELS,
    EXTRA_TASK_KEYS,
    ApSettings,
    commission_group,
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
    "ap_home_daily": "收取家园产出；按家园设置买种子、添加种子与闪亮奇珍",
    "ap_commission_daily": "按体力可支付的最高倍率领取，最多 3 倍，体力不够再领一次时停止",
    "ap_claim_daily": "领取邮件、每日惊喜盒子、日常/周常活跃与大月卡奖励",
    "ap_home_order": "交现货、安排制作，刷新做不了的订单后再交",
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
        detail_layout.addWidget(option_row("委托关卡", self.commission_combo))
        self.commission_auto = QCheckBox("使用游戏内自动战斗")
        self.commission_auto.setChecked(self.settings.commission_in_game_auto)
        detail_layout.addWidget(self.commission_auto)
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
        extras_hint = QLabel(
            "委托每日完成后按勾选顺序作为独立任务执行；"
            "家园每日的买种子、添加种子与闪亮奇珍在「家园」页配置。"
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
        if active:
            self.commission_checks[saved_group].setChecked(True)
        self._populate_stages(
            saved_group if active else COMMISSION_GROUPS[0][0],
            self.settings.commission_target,
        )
        if active and not self.settings.commission_target:
            self.commission_combo.setPlaceholderText("委托目标已失效，请重新选择")
            self.commission_combo.setCurrentIndex(-1)
        self.commission_detail.setVisible(active)

        for check in self.extra_checks.values():
            check.toggled.connect(self._save)
        for key, check in self.commission_checks.items():
            check.toggled.connect(
                lambda checked, category=key: self._on_category_toggled(
                    checked, category
                )
            )
        self.commission_combo.currentIndexChanged.connect(self._save)
        self.commission_auto.toggled.connect(self._save)
        self._loading = False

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
            self.commission_detail.setVisible(True)
        elif not self._selected_category():
            self.commission_detail.setVisible(False)
        self._save()

    def _save(self, *_args) -> None:
        if self._loading:
            return
        category = self._selected_category()
        core = list(CORE_TASK_KEYS) if category else []
        extras = [
            key
            for key in EXTRA_TASK_KEYS
            if self.extra_checks[key].isChecked()
        ]
        self.settings = ApSettings(
            **{
                **load_settings().__dict__,
                "exit_after_task": self.exit_after_check.isChecked(),
                "daily_tasks": core,
                "extra_tasks": extras,
                "commission_target": self.commission_combo.currentData()
                or self.settings.commission_target,
                "commission_in_game_auto": self.commission_auto.isChecked(),
            }
        )
        save_settings(self.settings)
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
        return [key for key in DAILY_RUN_ORDER if key in enabled]

    def commission_summary(self) -> str:
        category = self._selected_category()
        if not category:
            return "未选择委托类型"
        label = COMMISSION_GROUP_LABELS.get(category, category)
        return f"{label} · {self.commission_combo.currentText() or self.settings.commission_target}"

    def summary_labels(self) -> list[str]:
        labels = []
        for key in self.selected_tasks():
            if key == "ap_commission_daily":
                labels.append(
                    f"{DAILY_TASK_LABELS[key]}（{self.commission_summary()}）"
                )
            else:
                labels.append(DAILY_TASK_LABELS[key])
        return labels


class ApDailyRunPage(DailyFlowMixin, QWidget):
    """蓝色星原（AP）· 每日完整流程运行页（方向 A 运行台布局）。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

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
        shortcut_hint = QLabel("每日任务 · 蓝色星原")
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
            "委托每日先执行，之后按勾选顺序执行附加任务：家园每日、每日收菜、一键家园订单。"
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
        for key in DAILY_RUN_ORDER:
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
        tasks_row = QHBoxLayout()
        tasks_row.setSpacing(8)
        tasks_caption = QLabel("模块")
        tasks_caption.setObjectName("daCaption")
        tasks_row.addWidget(tasks_caption)
        self.summary_tasks = QLabel("")
        self.summary_tasks.setObjectName("daSummaryExtra")
        self.summary_tasks.setWordWrap(True)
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

    # ------------------------------------------------------------ 配置面板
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
        labels = self.options.summary_labels()
        self.summary_tasks.setText(
            "　".join("✓ " + name for name in labels) if labels else "请选择至少一项每日任务"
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
        self._run_step_keys = self._enabled_tasks()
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
            self._advance_to(self._LABEL_TO_KEY[text])
            return
        if tone == "done":
            # 每个独立任务结束都会报「已完成」，只收尾当前步骤，
            # 等整个任务队列结束后再由 set_status(not running) 统一收尾。
            self._complete_current()
        elif tone == "failed":
            self._fail_current()
        elif tone == "stopped":
            return
        elif "启动引擎" in text or "启动任务" in text:
            # 首个勾选步骤开始前先保持待机，等“开始任务”日志切入。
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
            self._run_step_keys = self._enabled_tasks()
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
