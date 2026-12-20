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
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import append_log_line
from ...ui_flow import StatusDot, StepRow, format_elapsed, repolish, status_tone
from ...ui_theme import page_qss
from .options import DnaDailyOptions

_TONE_COLORS = {
    "idle": "#C9C2B0",
    "running": "#D97706",
    "done": "#2F7D5B",
    "failed": "#9F1C1C",
    "stopped": "#A8A293",
}
_STEP_ORDER = ("launch", "login", "battle", "claim", "bard", "guild", "mijin")
_STEP_LABELS = {
    "launch": "游戏启动",
    "login": "大世界",
    "battle": "夜航手册",
    "claim": "今日行程",
    "bard": "吟游诗集",
    "guild": "协会奖励",
    "mijin": "迷津",
}
_STEP_DETAILS = {
    "launch": "启动云游戏并完成登录",
    "login": "等待登录后进入大世界",
    "battle": "按所选目标（避险 / 扼守）完成 3 轮",
    "claim": "打开今日行程并领取全部奖励",
    "bard": "返回 ESC 主菜单进入吟游诗集，点击全部领取并关闭奖励弹窗",
    "guild": "进入协会任务逐个领取每日 / 每周考察奖励，并领取 1500 活跃礼物盒",
    "mijin": "每周一自动检查迷津进度，其余日期跳过",
}


class DnaDailyRunPage(QWidget):
    """二重螺旋（DNA）· 每日完整流程运行页。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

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
        self._step_widgets: dict[str, tuple[QFrame, StepRow]] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(12)

        # ------------------------------------------------------ 顶部操作条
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
        shortcut_hint = QLabel("F9 运行 · F10 停止")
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
        self.flow_count.setObjectName("daCaption")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(8)
        for key in _STEP_ORDER:
            sep = QFrame()
            sep.setObjectName("daSep")
            sep.setFixedHeight(1)
            row = StepRow()
            flow_layout.addWidget(sep)
            flow_layout.addWidget(row)
            self._step_widgets[key] = (sep, row)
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
        left_col.addWidget(config_card, 0)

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
    def _on_config_changed(self, *_args) -> None:
        self._refresh_config_summary()

    def _toggle_editor(self) -> None:
        self._editing = not self._editing
        self.summary.setVisible(not self._editing)
        self.editor.setVisible(self._editing)
        self.edit_button.setText("收起" if self._editing else "编辑")
        if self._editing:
            QTimer.singleShot(0, lambda: self._left_scroll.ensureWidgetVisible(self.editor, 0, 16))
        else:
            self._refresh_config_summary()

    def _target_summary(self) -> str:
        opts = self.options
        targets = [
            text for text, radio in opts.target_checks.items() if radio.isChecked()
        ]
        label = " / ".join(targets) if targets else "未选择目标"
        return f"{label} · 超时 {opts.timeout.value()} 秒 · {opts.mode.currentText()}"

    def _plan_steps(self) -> list[str]:
        steps = ["launch", "login", "battle", "claim", "bard", "guild"]
        if self.options.mijin_check.isChecked():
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
    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._live_detail = None
        self._step_states = {}
        self._run_step_keys = self._plan_steps()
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
                if key == self._current_step and self._live_detail:
                    detail = self._live_detail
                else:
                    detail = _STEP_DETAILS.get(key, "进行中…")
            elif state in ("failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key][1].update_step(_STEP_LABELS[key], state, detail)
        total = len(keys)
        if self._flow_started:
            self.flow_count.setText(f"{done} / {total} 完成")
        else:
            self.flow_count.setText(f"共 {total} 步")

    def _advance_to(self, key: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        if key not in keys:
            return
        target = keys.index(key)
        current = keys.index(self._current_step) if self._current_step in keys else -1
        if target < current:
            return
        for index in range(target):
            if self._step_states.get(keys[index], "pending") not in ("failed", "stopped"):
                self._step_states[keys[index]] = "done"
        if self._step_states.get(key) not in ("failed", "stopped"):
            self._step_states[key] = "running"
        if key != self._current_step:
            self._live_detail = None
        self._current_step = key
        self._render_flow()

    def _complete_current(self) -> None:
        if not self._flow_started or self._flow_finished:
            return
        if self._current_step in self._run_step_keys:
            self._step_states[self._current_step] = "done"
            self._current_step = None
            self._live_detail = None
            self._render_flow()

    def _fail_current(self) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        if self._current_step in keys:
            self._step_states[self._current_step] = "failed"
        else:
            pending = next(
                (key for key in keys if self._step_states.get(key, "pending") == "pending"),
                None,
            )
            if pending is not None:
                self._step_states[pending] = "failed"
        self._current_step = None
        self._live_detail = None
        self._render_flow()

    def _finish_steps(self, final_state: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        if final_state == "done":
            for key in keys:
                if self._step_states.get(key) not in ("failed", "stopped"):
                    self._step_states[key] = "done"
        else:
            already = any(self._step_states.get(key) == final_state for key in keys)
            if self._current_step in keys:
                self._step_states[self._current_step] = final_state
            elif not already:
                pending = next(
                    (key for key in keys if self._step_states.get(key, "pending") == "pending"),
                    None,
                )
                if pending is not None:
                    self._step_states[pending] = final_state
        self._flow_finished = True
        self._current_step = None
        self._live_detail = None
        self._render_flow()

    # ------------------------------------------------------------ 运行状态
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
            self._advance_to("battle")
            self._live_detail = text
            self._render_flow()
            return
        # 「吟游诗集领奖」「协会领奖」也含「领奖」，必须排在通用领奖分支之前
        if "吟游诗集" in text:
            self._advance_to("bard")
            return
        if "协会" in text:
            self._advance_to("guild")
            return
        if "每日领奖" in text or "领奖" in text:
            self._advance_to("claim")
            return
        if "迷津" in text:
            self._advance_to("mijin")
            self._live_detail = text
            self._render_flow()
            return
        if "已进入大世界" in text or "等待进入大世界" in text:
            self._advance_to("login")
            self._live_detail = text
            self._render_flow()
            return
        if "每日入口" in text or "启动云游戏" in text or "登录" in text:
            self._advance_to("launch")
            self._live_detail = text
            self._render_flow()
            return

    def set_status(self, message: str) -> None:
        text = str(message or "")
        self.status_label.setText(text)
        tone = status_tone(text)
        self._apply_tone(tone)
        if self._running:
            self._apply_running_status(text)
        elif tone == "done":
            self._finish_steps("done")
        elif tone == "failed":
            self._finish_steps("failed")
        elif tone == "stopped":
            self._finish_steps("stopped")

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
            self._run_step_keys = self._plan_steps()
            self._step_states = {}
            self._current_step = None
            self._live_detail = None
            self._flow_started = True
            self._flow_finished = False
            self._advance_to("launch")
            self._apply_tone("running")
            if not self._timer.isActive():
                self._timer.start()
            return
        if self._running:
            self._running = False
            self._timer.stop()
            if self._started_at is not None:
                self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))

    def refresh_task_statuses(self) -> None:
        return None
