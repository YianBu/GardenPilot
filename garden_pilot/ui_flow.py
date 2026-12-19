"""Shared direction-A flow widgets: step glyphs, step rows and status dots."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .ui_icons import badge_radius, paint_badge, step_badge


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
        painter.setBrush(self._color)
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
            fill, mark = {
                "done": ("#DCFCE7", "#16A34A"),
                "failed": ("#FEE2E2", "#DC2626"),
                "stopped": ("#E7E5E4", "#78716C"),
            }[state]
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
            pen = QPen(QColor("#4F46E5"))
            pen.setWidthF(2.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ring)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#4F46E5"))
            painter.drawEllipse(QPointF(w / 2.0, w / 2.0), w * 0.16, w * 0.16)
            return
        pen = QPen(QColor("#D4D4DB"))
        pen.setWidthF(1.4)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(ring)


class StepBadge(QWidget):
    """Direction-B step icon: a tinted badge tile with a state ring or corner mark."""

    _MARKERS = {
        "done": "#16A34A",
        "failed": "#DC2626",
        "stopped": "#A1A1AA",
    }

    def __init__(self, step_key: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(32, 32)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._glyph, self._tone = step_badge(step_key)
        self._state = "pending"

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        badge = QRectF(1.0, 1.0, 26.0, 26.0)
        state = self._state
        if state == "pending":
            painter.setOpacity(0.62)
            paint_badge(painter, badge, self._glyph, self._tone)
            painter.end()
            return
        paint_badge(painter, badge, self._glyph, self._tone)
        if state == "running":
            pen = QPen(QColor("#4F46E5"))
            pen.setWidthF(1.8)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            radius = badge_radius(28.0)
            painter.drawRoundedRect(QRectF(0.2, 0.2, 27.6, 27.6), radius, radius)
            painter.end()
            return
        color = self._MARKERS.get(state)
        if color is None:
            painter.end()
            return
        cx, cy = 25.2, 25.2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QPointF(cx, cy), 6.6, 6.6)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(cx, cy), 5.2, 5.2)
        pen = QPen(QColor("#FFFFFF"))
        pen.setWidthF(1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if state == "done":
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(
                QPolygonF(
                    [
                        QPointF(cx - 2.5, cy + 0.1),
                        QPointF(cx - 0.7, cy + 1.9),
                        QPointF(cx + 2.7, cy - 1.8),
                    ]
                )
            )
        elif state == "failed":
            painter.drawLine(QPointF(cx - 1.9, cy - 1.9), QPointF(cx + 1.9, cy + 1.9))
            painter.drawLine(QPointF(cx + 1.9, cy - 1.9), QPointF(cx - 1.9, cy + 1.9))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawRoundedRect(QRectF(cx - 1.7, cy - 1.7, 3.4, 3.4), 0.9, 0.9)
        painter.end()


class StepRow(QFrame):
    """One hairline row of a flow card: badge, title, detail."""

    def __init__(self, step_key: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("daStep")
        self.setProperty("state", "pending")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(10)
        self.glyph = StepBadge(step_key)
        layout.addWidget(self.glyph, 0, Qt.AlignmentFlag.AlignVCenter)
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
