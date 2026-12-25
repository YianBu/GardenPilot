"""Shared direction-A flow widgets: step glyphs, step rows and status dots."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .ui_theme import AMBER, FAILED, SUCCESS, ink

_GLYPH_COLORS = {
    "done": (SUCCESS[0], "#FFFFFF"),
    "failed": (FAILED[0], "#FFFFFF"),
    "stopped": ("#D8D1BE", "#6B6455"),
}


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
    """日志只推进当前步骤。执行器返回的逐项结论优先于日志提示。"""

    result_keys = {}

    def apply_results(self, rows):
        from .results import UNRESOLVED

        if not self._flow_started:
            return
        for row in rows:
            key = self.result_keys.get(row["key"], row["key"])
            if key not in self._run_step_keys:
                continue
            state = row["outcome"]
            if state in ("blocked", "unstarted", "deferred"):
                self._step_states[key] = "pending"
            elif state in UNRESOLVED:
                self._step_states[key] = "failed"
            elif state == "stopped":
                self._step_states[key] = "stopped"
            else:
                self._step_states[key] = "done"
        self._render_flow()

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
        if self._step_states.get(self._current_step) == "running" and current < target:
            self._step_states[self._current_step] = "done"
        if self._step_states.get(key) not in ("failed", "stopped", "done"):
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
            if self._step_states.get(self._current_step) == "running":
                self._step_states[self._current_step] = "done"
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
        self.setFixedSize(18, 18)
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
        if state in ("done", "failed", "stopped"):
            fill, mark = _GLYPH_COLORS[state]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawEllipse(QRectF(0, 0, w, w))
            pen = QPen(QColor(mark))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if state == "done":
                painter.drawPolyline(
                    QPolygonF(
                        [
                            QPointF(w * 0.30, w * 0.52),
                            QPointF(w * 0.44, w * 0.67),
                            QPointF(w * 0.70, w * 0.36),
                        ]
                    )
                )
            elif state == "failed":
                painter.drawLine(QPointF(w * 0.35, w * 0.35), QPointF(w * 0.65, w * 0.65))
                painter.drawLine(QPointF(w * 0.65, w * 0.35), QPointF(w * 0.35, w * 0.65))
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(mark))
                painter.drawRoundedRect(QRectF(w * 0.34, w * 0.34, w * 0.32, w * 0.32), 1.2, 1.2)
            return
        if state == "running":
            pen = QPen(QColor(ink(AMBER)))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ring)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ink(AMBER)))
            painter.drawEllipse(QPointF(w / 2.0, w / 2.0), w * 0.16, w * 0.16)
            return
        pen = QPen(QColor(ink("#C9C2B0")))
        pen.setWidthF(1.4)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring)


class StepRow(QFrame):
    """One hairline row of a flow card: glyph, title, detail."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("daStep")
        self.setProperty("state", "pending")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(10)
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
        labels.addWidget(self.title)
        labels.addWidget(self.detail)
        layout.addLayout(labels, 1)
        self._state = "pending"
        self._title_text = ""
        self._detail_text = ""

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
