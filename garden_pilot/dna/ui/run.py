"""二重螺旋（DNA）· 每日完整流程运行页（方向 A 运行台布局）。

步骤流水线由引擎阶段状态驱动：`engine_main.set_state(...)` 写出的阶段名经
`engine_runner` 的 `on_status` 送到 GardenWindow，再进到本页的 `set_status`：
starting / running / 每日入口 … / 等待进入大世界 / 已进入大世界 / 每日战斗 … /
每日领奖 / 吟游诗集领奖 / 协会领奖 / 周一检查迷津进度；整轮结束后的
「已完成 / 运行失败 / 已停止」收尾。
"""

from __future__ import annotations

import time

import numpy as np

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui_art import LogView
from ...ui_common import append_log_line
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from .options import DnaDailyOptions

_TONE_COLORS = {
    "idle": "#C9C2B0",
    "running": "#D97706",
    "done": "#2F7D5B",
    "failed": "#9F1C1C",
    "stopped": "#A8A293",
}
_STEP_ORDER = ("launch", "login", "monthly", "battle", "claim", "bard", "guild", "mijin")
_STEP_LABELS = {
    "launch": "游戏启动",
    "login": "大世界",
    "monthly": "月卡",
    "battle": "夜航手册",
    "claim": "今日行程",
    "bard": "吟游诗集",
    "guild": "协会奖励",
    "mijin": "迷津",
}
_STEP_DETAILS = {
    "launch": "正在启动游戏并等待登录…",
    "login": "等待进入大世界",
    "monthly": "发现月卡提示时自动领取",
    "battle": "按所选目标完成夜航手册 3 轮",
    "claim": "打开今日行程并领取全部奖励",
    "bard": "领取吟游诗集的转述见闻与见闻报酬奖励",
    "guild": "领取协会考察奖励与 1500 活跃礼物盒",
    "mijin": "本周未完成时检查迷津进度",
}


class DnaDailyRunPage(DailyFlowMixin, QWidget):
    """二重螺旋（DNA）· 每日完整流程运行页。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)
    progress_game = "dna"
    daily_live_steps = ("launch", "login", "monthly")
    _MONTHLY_LOG_MARKERS = ("发现月卡提示",)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dnaDaily")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("dnaDaily"))
        self.game_key = "dna"
        self.last_frame = None
        self.options = DnaDailyOptions()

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

        # ------------------------------------------------------ 运行控制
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

        # ------------------------------------------------------ 执行流程卡片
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
        flow_hint = QLabel("避险 / 扼守二选一；夜航手册 3 轮后结算并依次领取今日行程、吟游诗集与协会奖励，迷津作为每日附加任务。")
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("flowCount")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(12)
        for key in _STEP_ORDER:
            row = StepRow()
            flow_layout.addWidget(row)
            self._step_widgets[key] = row
        flow_layout.addStretch(1)
        left_col.addWidget(flow_card, 1)

        # ------------------------------------------------------ 本次配置卡片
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
        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        target_caption = QLabel("目标")
        target_caption.setObjectName("daCaption")
        target_row.addWidget(target_caption)
        self.summary_target = QLabel("")
        self.summary_target.setObjectName("daChip")
        target_row.addWidget(self.summary_target)
        target_row.addStretch(1)
        summary_layout.addLayout(target_row)
        extra_row = QHBoxLayout()
        extra_row.setSpacing(8)
        extra_caption = QLabel("附加")
        extra_caption.setObjectName("daCaption")
        extra_row.addWidget(extra_caption)
        self.summary_extras = QLabel("")
        self.summary_extras.setObjectName("daSummaryExtra")
        self.summary_extras.setWordWrap(True)
        extra_row.addWidget(self.summary_extras, 1)
        summary_layout.addLayout(extra_row)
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

        # ------------------------------------------------------ 状态与日志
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
        self.cloud_state = QLabel()
        self.cloud_state.setObjectName("paperHint")
        log_layout.addWidget(self.cloud_state)
        self._cloud_status("启动时检查云游戏")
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

        opts = self.options
        for radio in opts.target_checks.values():
            radio.toggled.connect(self._on_config_changed)
        for widget in (opts.timeout, opts.mode, opts.forward):
            signal = (
                getattr(widget, "valueChanged", None)
                or getattr(widget, "currentIndexChanged", None)
                or getattr(widget, "toggled", None)
            )
            signal.connect(self._on_config_changed)
        for widget in (opts.random, opts.combat, opts.mijin_check, opts.exit_check):
            widget.toggled.connect(self._on_config_changed)
        self.edit_button.clicked.connect(self._toggle_editor)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh_elapsed)

        self._apply_tone("idle")
        self._refresh_config_summary()

    # ------------------------------------------------------------ 配置面板
    def _cloud_status(self, state):
        from ... import child_session

        location = getattr(self.window(), "_run_location", None)
        remote = (location.remote if self._running and location and location.game_key == "dna"
                  else child_session.enabled_for("dna"))
        self.cloud_state.setText(("子会话" if remote else "主桌面") + " · " + state)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._running:
            self._cloud_status("启动时检查云游戏")

    def _on_config_changed(self, *_args) -> None:
        self._refresh_config_summary()

    def _target_summary(self) -> str:
        opts = self.options
        targets = [
            text for text, radio in opts.target_checks.items() if radio.isChecked()
        ]
        label = " / ".join(targets) if targets else "未选择目标"
        return f"{label} · 超时 {opts.timeout.value()} 秒 · {opts.mode.currentText()}"

    def _plan_steps(self) -> list[str]:
        steps = ["launch", "login", "monthly", "battle", "claim", "bard", "guild"]
        from ...weekly import weekly_due

        if self.options.mijin_check.isChecked() and weekly_due("dna_mijin"):
            steps.append("mijin")
        return steps

    def _refresh_config_summary(self) -> None:
        self.summary_target.setText(self._target_summary())
        extras: list[str] = []
        if self.options.mijin_check.isChecked():
            extras.append("检查每周迷津")
        if self.options.exit_check.isChecked():
            extras.append("完成后退出游戏")
        self.summary_extras.setText(
            "　".join("✓ " + name for name in extras) if extras else "无附加任务"
        )
        if not self._running:
            self._reset_flow_to_config()

    def selected_keys(self) -> list[str]:
        return ["dna_daily"]

    # ------------------------------------------------------------ 执行流程
    _WORK_STEPS = ("battle", "claim", "bard", "guild", "mijin")

    def remaining_daily_keys(self, keys) -> list[str]:
        """今日已完成的工作步骤不再派发；普通步骤由引擎按 --skip 跳过。"""
        keys = list(keys)
        if "dna_daily" not in keys:
            return keys
        done = self._daily_done()
        work = [key for key in self._plan_steps() if key in self._WORK_STEPS]
        if work and all(key in done for key in work):
            return [key for key in keys if key != "dna_daily"]
        return keys

    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._live_detail = None
        self._run_step_keys = self._plan_steps()
        self._step_states = self._restore_daily_states(self._run_step_keys)
        self._render_flow()

    def _battle_summary(self) -> str:
        """夜航手册当前所选目标，空闲时与进行中显示在步骤下方（同鸣潮「体力副本」）。"""
        target = next(
            (text for text, radio in self.options.target_checks.items() if radio.isChecked()),
            "",
        )
        return f"{target} · 3 轮" if target else "3 轮"

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key in keys:
            state = self._step_states.get(key, "pending")
            detail = ""
            if state == "skipped":
                detail = self.optional_skip_detail
            elif key == "battle":
                summary = self._battle_summary()
                if state == "pending":
                    detail = summary
                elif state == "running":
                    detail = "正在刷取：" + summary
                elif state in ("failed", "stopped"):
                    detail = _STEP_DETAILS.get(key, "")
            elif state in ("running", "failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key].update_step(_STEP_LABELS[key], state, detail)
        self._refresh_timeline()

    result_keys = {"dna_mijin": "mijin"}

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

    def _apply_running_status(self, text: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        if text in ("starting", "running"):
            self._advance_to("launch")
            return
        if text in ("stopped", "error", "finished"):
            return
        if "每日战斗" in text or "战斗" in text:
            self._advance_to_step("battle")
            return
        # 「吟游诗集领奖」「协会领奖」也含「领奖」，必须排在通用领奖分支之前
        if "吟游诗集" in text:
            self._advance_to_step("bard")
            return
        if "协会" in text:
            self._advance_to_step("guild")
            return
        if "每日领奖" in text or "领奖" in text:
            self._advance_to_step("claim")
            return
        if "迷津" in text:
            self._advance_to_step("mijin")
            return
        if "已进入大世界" in text or "等待进入大世界" in text:
            self._advance_to("login")
            return
        if "每日入口" in text or "启动云游戏" in text or "登录" in text:
            self._advance_to("launch")
            return

    def set_status(self, message: str) -> None:
        text = str(message or "")
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        tone = status_tone(text)
        self._apply_tone(tone)
        if self._running:
            self._apply_running_status(text)
            if "已进入大世界" in text or self._current_step in self._WORK_STEPS:
                self._cloud_status("云游戏已就绪")
            elif "登录" in text or "等待进入大世界" in text:
                self._cloud_status("等待登录并进入大世界")
        elif tone == "done":
            self._finish_steps("done")
        elif tone == "failed":
            self._finish_steps("failed")
        elif tone == "stopped":
            self._finish_steps("stopped")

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
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._cloud_status("正在检查云游戏")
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
            self._cloud_status("启动时检查云游戏")
            self._timer.stop()
            if self._started_at is not None:
                self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))

    def refresh_task_statuses(self) -> None:
        return None
