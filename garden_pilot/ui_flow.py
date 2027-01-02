"""Shared direction-A flow widgets: step glyphs, step rows and status dots."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from . import daily_progress
from .ui_art import glyph, set_symbol
from .themes import STAMP_COLORS
from .ui_common import log_heading
from .ui_theme import current_theme, ink, motion_enabled


class FlowProgress(QWidget):
    """One segment for each visible step, in execution order."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(5)
        self.states = ()
        self._changed = ()
        self._fill = QVariantAnimation(self)
        self._fill.setDuration(240)
        self._fill.setEasingCurve(QEasingCurve.OutCubic)
        self._fill.setStartValue(0.0)
        self._fill.setEndValue(1.0)
        self._fill.valueChanged.connect(lambda _: self.update())

    def set_steps(self, keys, states):
        steps = tuple(states.get(key, "pending") for key in keys)
        if steps != self.states:
            self._fill.stop()
            self._changed = ()
            if self.isVisible() and len(steps) == len(self.states) and motion_enabled():
                self._changed = tuple(i for i, state in enumerate(steps)
                                      if state == "done" and self.states[i] == "running")
                if self._changed:
                    self._fill.start()
            self.states = steps
            self.update()

    def paintEvent(self, event):
        if not self.states:
            return
        theme = current_theme()
        colors = STAMP_COLORS[theme.key]
        step = (self.width() + 4) / len(self.states)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            for i, state in enumerate(self.states):
                if state == "skipped":
                    color = theme.muted
                elif state == "pending":
                    color = theme.line
                else:
                    color = colors.get(state, colors["pending"])[1]
                rect = QRectF(i * step, 0, max(1, step - 4), 5)
                if i in self._changed:
                    painter.setBrush(QColor(colors["running"][1]))
                    painter.drawRoundedRect(rect, 2.5, 2.5)
                    rect.setWidth(rect.width() * self._fill.currentValue())
                painter.setBrush(QColor(color))
                painter.drawRoundedRect(rect, 2.5, 2.5)


def repolish(widget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def status_tone(text: str) -> str:
    value = str(text or "").strip()
    if not value or value == "空闲":
        return "idle"
    if value.startswith("已完成") or value == "完成":
        return "done"
    if "失败" in value:
        return "failed"
    if "停止" in value:
        return "stopped"
    return "running"


class DailyFlowMixin:
    """日志只推进当前步骤。执行器返回的逐项结论优先于日志提示。

    已完成的步骤按逻辑日保存在 ``daily_progress``，第二天刷新时间点前一直有效；
    页面重新打开时恢复为已完成，重跑时由各页面与引擎跳过。
    可选步骤（如小月卡弹窗）出现在流程里但不是必走步骤：出现即完成；
    没有出现时记为无需完成（skipped），不计入完成步数，也不阻塞今日完成。
    """

    result_keys = {}
    # 进度保存使用的游戏 key（"" 表示不保存，供测试占位页面使用）。
    progress_game = ""
    # 没有逐项结果、只凭阶段/日志推进的步骤（启动、登录、月卡等），
    # 被下一步推进过去时同样记为今日完成。
    daily_live_steps: tuple[str, ...] = ()
    # 可选步骤：出现就完成，未出现则随流程推进或结束时记为 skipped。
    optional_steps: tuple[str, ...] = ("monthly",)
    optional_skip_detail = "未出现月卡提示"

    def hud_steps(self):
        """与运行台共用本轮已选步骤、展示名称、状态和说明。"""
        return tuple(
            (self._step_widgets[key].title.text(), self._step_states.get(key, "pending"),
             self._step_widgets[key].detail.text())
            for key in self._run_step_keys if key in self._step_widgets
        )

    # ------------------------------------------------------------ 每日进度
    def _daily_done(self) -> dict[str, str]:
        if not self.progress_game:
            return {}
        try:
            return daily_progress.done_steps(self.progress_game)
        except Exception:
            return {}

    def daily_flow_progress(self) -> tuple[int, int, str]:
        """今日执行流程完成情况：(已完成步骤数, 总步骤数, 最后完成时刻 HH:MM)。

        可选步骤只有真正出现并完成时才计入总步数；没有出现时不算未完成。
        """
        keys = list(dict.fromkeys(
            str(key) for key in getattr(self, "_run_step_keys", ()) if key
        ))
        done = self._daily_done()
        optional = set(self.optional_steps)
        counted = [key for key in keys if key not in optional or key in done]
        finished = sum(1 for key in counted if key in done)
        return finished, len(counted), max(done.values(), default="")

    def _restore_daily_states(self, keys) -> dict[str, str]:
        self._flow_day = daily_progress.logical_day()
        done = self._daily_done()
        states = {str(key): "done" for key in keys if str(key) in done}
        optional = set(self.optional_steps)
        required = [str(key) for key in keys if key not in optional]
        if required and all(states.get(key) == "done" for key in required):
            # 必走步骤已全部完成（如今日完成后重新打开页面）：未出现的可选步骤记无需完成。
            for key in keys:
                if key in optional and str(key) not in states:
                    states[str(key)] = "skipped"
        return states

    def _progress_warning(self, exc):
        from .runtime_log import append_runtime_log

        message = f"今日进度未能同步，请在重跑前核对。{exc}"
        append_runtime_log(message)
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(message)

    def _progress_today(self) -> bool:
        # 日志没有核验时间。跨过刷新点后只接受带时间的逐项回执。
        return bool(self.progress_game) and getattr(self, "_flow_day", None) == daily_progress.logical_day()

    def _accept_live_progress(self):
        return self._progress_today()

    def _persist_done(self, *keys) -> None:
        if not self._progress_today():
            return
        accept = bool(self._accept_live_progress())
        valid = [
            str(key) for key in keys
            if key and key in self._run_step_keys
            and (accept or str(key) in self.daily_live_steps)
        ]
        if not valid:
            return
        try:
            daily_progress.mark_done(self.progress_game, valid)
        except OSError as exc:
            self._progress_warning(exc)

    def _forget_done(self, *keys) -> None:
        if not self._progress_today():
            return
        accept = bool(self._accept_live_progress())
        valid = [
            str(key) for key in keys
            if key and (accept or str(key) in self.daily_live_steps)
        ]
        if not valid:
            return
        try:
            daily_progress.unmark_done(self.progress_game, valid)
        except OSError as exc:
            self._progress_warning(exc)

    def _pending_step_keys(self) -> list[str]:
        return [
            key for key in self._run_step_keys
            if key not in self.optional_steps and self._step_states.get(key) != "done"
        ]

    def _toggle_editor(self) -> None:
        self._editing = not self._editing
        self.summary.setVisible(not self._editing)
        self.editor.setVisible(self._editing)
        self.edit_button.setText("收起配置" if self._editing else "编辑配置")
        # Centering a tall editor used to skip its first controls.
        self._left_scroll.verticalScrollBar().setValue(0)
        if not self._editing:
            self._refresh_config_summary()

    def _setup_run_panel(self, layout, action_bar):
        """Keep controls and live progress above the log even when steps scroll."""
        shortcut = QLabel()
        shortcut.setObjectName("daShortcut")
        shortcut.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        shortcut.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        actions = action_bar.layout()
        set_symbol(actions.itemAt(0).widget(), "play", color="#FFFFFF")
        if actions.count() > 2:
            # The third action needs the full row at minimum window width.
            actions.addStretch(1)
            layout.itemAt(0).layout().addWidget(shortcut, 1)
        else:
            actions.addWidget(shortcut, 1)
        layout.insertLayout(layout.indexOf(self.log_view), log_heading("流程日志", self.log_view))
        layout.insertWidget(0, action_bar)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.step_caption = QLabel()
        self.step_caption.setObjectName("daProgressCaption")
        self.step_caption.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.insertWidget(2, self.step_caption)
        self.flow_progress = FlowProgress()
        layout.insertWidget(3, self.flow_progress)
        layout.insertSpacing(4, 8)

    def _refresh_timeline(self):
        keys = self._run_step_keys
        for key, row in self._step_widgets.items():
            row.setVisible(key in keys)
        states_map = {key: self._step_states.get(key, "pending") for key in keys}
        visible = [key for key in keys if states_map[key] != "skipped"]
        total = len(visible)
        for position, key in enumerate(visible, 1):
            self._step_widgets[key].set_number(position, total)
        for key in keys:
            if states_map[key] == "skipped":
                # 无需完成的步骤不占编号，灰显短横，但仍保留时间线连线。
                self._step_widgets[key].set_number(0, total)
        self.flow_progress.set_steps(keys, self._step_states)
        states = self.flow_progress.states
        visible_states = [state for state in states if state != "skipped"]
        done = visible_states.count("done")
        started = bool(self._flow_started)
        self.flow_count.setText(
            f"{done} / {total} 完成" if (started or done) else f"共 {total} 步"
        )
        if "running" in visible_states:
            index = visible_states.index("running")
            caption = f"第 {index + 1} / {total} 步   {self._step_widgets[visible[index]].title.text()}"
        elif "failed" in visible_states:
            index = visible_states.index("failed")
            caption = "未完成   " + self._step_widgets[visible[index]].title.text()
        elif total and done == total and not started:
            caption = f"今日已完成 {done} / {total} 步"
        elif started or done:
            caption = f"已完成 {done} / {total} 步"
        elif visible:
            caption = "第一步   " + self._step_widgets[visible[0]].title.text()
        else:
            caption = "暂无已启用的步骤"
        self.step_caption.setText(caption)
        self.step_caption.setToolTip(caption)

    def apply_results(self, rows):
        from .results import UNRESOLVED

        if not self._flow_started:
            return
        hour, now = daily_progress.batch_time()
        changes = {}
        for row in rows:
            key = self.result_keys.get(row["key"], row["key"])
            if key not in self._run_step_keys:
                continue
            state = row["outcome"]
            stamp = daily_progress.result_stamp(row, hour=hour, now=now)
            if (state in ("blocked", "unstarted", "deferred") or stamp is None
                    or (state == "already" and "已跳过" in str(row.get("evidence", "")))):
                # 此次没有执行，沿用今日已确认的记录。日志推进产生的临时完成状态不算。
                self._step_states[key] = "done" if key in self._daily_done() else "pending"
            elif state in UNRESOLVED or state == "stopped":
                self._step_states[key] = "stopped" if state == "stopped" else "failed"
                changes[key] = None
            elif state in ("success", "already", "empty"):
                self._step_states[key] = "done"
                changes[key] = stamp
        try:
            daily_progress.apply_changes(self.progress_game, changes, hour=hour, now=now)
        except OSError as exc:
            self._progress_warning(exc)
        self._render_flow()

    def _advance_to_step(self, key: str) -> None:
        """任务步骤开始前，先推进尚未收尾的「游戏启动」「大世界」实况步骤。"""
        keys = list(getattr(self, "_run_step_keys", ()) or ())
        if key in keys:
            target = keys.index(key)
            for phase in ("launch", "login"):
                if (phase in keys and keys.index(phase) < target
                        and self._step_states.get(phase) != "done"):
                    self._advance_to(phase)
        self._advance_to(key)

    def _advance_to(self, key: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        if key not in keys:
            return
        if key in self.optional_steps:
            # 有就完成：可选步骤（如小月卡弹窗）出现时直接记为完成，不占用当前步骤。
            if self._step_states.get(key) != "done":
                self._step_states[key] = "done"
                self._persist_done(key)
                self._render_flow()
            return
        target = keys.index(key)
        for step in keys[:target]:
            if step in self.optional_steps and self._step_states.get(step) not in ("done", "skipped"):
                # 没有出现就推进过去：记为无需完成，不计入完成步数。
                self._step_states[step] = "skipped"
        current = keys.index(self._current_step) if self._current_step in keys else -1
        if target < current:
            return
        if self._step_states.get(self._current_step) == "running" and current < target:
            self._step_states[self._current_step] = "done"
            if self._current_step in self.daily_live_steps:
                self._persist_done(self._current_step)
        if self._step_states.get(key) == "done":
            # 今日已完成并保留的步骤：引擎再次经过时保持完成，不回到运行中。
            if self._current_step == key or target > current:
                self._current_step = None
                self._live_detail = None
            self._render_flow()
            return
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
            self._persist_done(self._current_step)
            self._current_step = None
            self._live_detail = None
            self._render_flow()

    def _complete_launch(self) -> bool:
        """启动器回报「启动完成」：收尾「游戏启动」步骤，接着进入大世界。"""
        if (not self._flow_started or self._flow_finished
                or self._current_step != "launch"):
            return False
        self._complete_current()
        return True

    def _fail_current(self) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        if self._current_step in keys:
            self._step_states[self._current_step] = "failed"
            self._forget_done(self._current_step)
        else:
            pending = next(
                (
                    key for key in keys
                    if key not in self.optional_steps
                    and self._step_states.get(key, "pending") == "pending"
                ),
                None,
            )
            if pending is not None:
                self._step_states[pending] = "failed"
                self._forget_done(pending)
        self._current_step = None
        self._live_detail = None
        self._render_flow()

    def _finish_steps(self, final_state: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        keys = self._run_step_keys
        for key in keys:
            if key in self.optional_steps and self._step_states.get(key) not in ("done", "skipped"):
                # 结束时仍未出现的可选步骤（如小月卡）记为无需完成，不算未完成。
                self._step_states[key] = "skipped"
        if final_state == "done":
            if self._step_states.get(self._current_step) == "running":
                self._step_states[self._current_step] = "done"
                self._persist_done(self._current_step)
        else:
            already = any(self._step_states.get(key) == final_state for key in keys)
            if self._current_step in keys:
                self._step_states[self._current_step] = final_state
                self._forget_done(self._current_step)
            elif not already:
                pending = next(
                    (
                        key for key in keys
                        if key not in self.optional_steps
                        and self._step_states.get(key, "pending") == "pending"
                    ),
                    None,
                )
                if pending is not None:
                    self._step_states[pending] = final_state
                    self._forget_done(pending)
        self._flow_finished = True
        self._current_step = None
        self._live_detail = None
        self._render_flow()


class StatusDot(QWidget):
    """Small status dot shown next to a status caption."""

    def __init__(self, color: str = "#C4C4CC", diameter: int = 8, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(diameter, diameter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._color = QColor(color)

    def set_color(self, value: str) -> None:
        color = QColor(value)
        if color != self._color:
            self._color = color
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(ink(self._color.name())))
        painter.drawEllipse(QRectF(0, 0, self.width(), self.height()))


class StepGlyph(QWidget):
    """Step state glyph: done / running / pending / failed / stopped."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(21, 21)
        self.number = 0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._state = "pending"

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        state = self._state
        ring = QRectF(1.5, 1.5, w - 3.0, w - 3.0)
        if state == "done":
            painter.drawPixmap(0, 0, glyph("harvest", self.width()))
            return
        if state == "skipped":
            theme = current_theme()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.soft))
            painter.drawEllipse(QRectF(0, 0, w, w))
            pen = QPen(QColor(theme.muted))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(w * 0.34, w * 0.5), QPointF(w * 0.66, w * 0.5))
            return
        if state in ("failed", "stopped"):
            theme = current_theme()
            fill = STAMP_COLORS[theme.key][state][2]
            mark = theme.card
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawEllipse(QRectF(0, 0, w, w))
            pen = QPen(QColor(mark))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if state == "failed":
                painter.drawLine(QPointF(w * 0.35, w * 0.35), QPointF(w * 0.65, w * 0.65))
                painter.drawLine(QPointF(w * 0.65, w * 0.35), QPointF(w * 0.35, w * 0.65))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(mark))
                painter.drawRoundedRect(QRectF(w * 0.34, w * 0.34, w * 0.32, w * 0.32), 1.2, 1.2)
            return
        if state == "running":
            accent = QColor(STAMP_COLORS[current_theme().key]["running"][1])
            pen = QPen(accent)
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ring)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(QPointF(w / 2.0, w / 2.0), w * 0.16, w * 0.16)
            return
        theme = current_theme()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.soft))
        painter.drawEllipse(QRectF(0, 0, w, w))
        font = painter.font()
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.accent))
        painter.drawText(self.rect(), Qt.AlignCenter, str(self.number or "·"))


class StepRow(QFrame):
    """One step on the vertical timeline."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("daStep")
        self.setProperty("state", "pending")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 7, 7, 7)
        layout.setSpacing(10)
        self._last = True
        self.glyph = StepGlyph()
        layout.addWidget(self.glyph, 0, Qt.AlignmentFlag.AlignTop)
        labels = QVBoxLayout()
        labels.setContentsMargins(0, 0, 0, 0)
        labels.setSpacing(1)
        self.title = QLabel("")
        self.title.setObjectName("daStepTitle")
        self.title.setWordWrap(True)
        self.detail = QLabel("")
        self.detail.setObjectName("daStepDetail")
        self.detail.setWordWrap(True)
        self.detail.hide()
        labels.addWidget(self.title)
        labels.addWidget(self.detail)
        layout.addLayout(labels, 1)
        self._state = "pending"
        self._title_text = ""
        self._detail_text = ""

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            center = self.glyph.geometry().center()
            radius = (self.glyph.height() + 1) // 2
            painter.setPen(QColor(current_theme().line))
            if self.glyph.number > 1:
                painter.drawLine(center.x(), 0, center.x(), center.y() - radius)
            if not self._last:
                painter.drawLine(center.x(), center.y() + radius, center.x(), self.height())

    def set_number(self, number: int, total: int) -> None:
        if self.glyph.number != number or self._last != (number == total):
            self._last = number == total
            self.update()
            self.glyph.number = number
            self.glyph.update()

    def update_step(self, title: str, state: str, detail: str = "") -> None:
        if title != self._title_text:
            self._title_text = title
            self.title.setText(title)
        if detail != self._detail_text:
            self._detail_text = detail
            self.detail.setText(detail)
            self.detail.setVisible(bool(detail))
        if state != self._state:
            self._state = state
            self.glyph.set_state(state)
            for widget in (self, self.title, self.detail):
                widget.setProperty("state", state)
                repolish(widget)
