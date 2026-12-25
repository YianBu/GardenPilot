"""游戏库首页：每款游戏一张入口卡片（信号色圆点、简介与今日状态）。"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .ui_art import illustration, set_symbol
from .ui_common import repolish
from .ui_theme import game_signal


def signal_dot_pixmap(color: str, diameter: int = 10) -> QPixmap:
    """Antialiased round game signal dot for library cards."""
    scale = 2
    pixmap = QPixmap(diameter * scale, diameter * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(scale)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(QRectF(0.0, 0.0, float(diameter), float(diameter)))
    painter.end()
    return pixmap


class GameLibraryCard(QFrame):
    """One game entry in the library grid; click or Enter opens its page."""

    clicked = Signal(str)

    STATE_LABELS = {
        "done": "今日已领",
        "running": "执行中",
        "failed": "运行失败",
        "stopped": "已停止",
        "pending": "待执行",
    }

    def __init__(
        self,
        game_key: str,
        title: str,
        subtitle: str,
        daily_key: str = "",
        parent=None,
        *,
        summary: tuple[str, str] = ("", ""),
        flower: str = "left",
    ) -> None:
        super().__init__(parent)
        self.game_key = str(game_key)
        self.title_text = str(title)
        self.daily_key = str(daily_key or "")
        self._state = "pending"
        self._detail = ""
        self.setObjectName("libraryCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(184)
        self._flower = flower
        self.setAccessibleName(f"进入{self.title_text}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(23, 18, 23, 18)
        layout.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(9)
        dot = QLabel()
        dot.setObjectName("libraryDot")
        dot.setFixedSize(10, 10)
        dot.setPixmap(signal_dot_pixmap(game_signal(self.game_key)))
        dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(dot)
        name = QLabel(self.title_text)
        name.setObjectName("libraryName")
        name.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        head.addWidget(name)
        head.addStretch(1)
        self.state_mark = QLabel()
        head.addWidget(self.state_mark)
        self.state_label = QLabel()
        self.state_label.setObjectName("libraryState")
        head.addWidget(self.state_label)
        layout.addLayout(head)
        layout.addSpacing(3)
        for caption, value in zip(("每日", "周常"), summary):
            if value:
                line = QHBoxLayout()
                line.setSpacing(16)
                tag = QLabel(caption)
                tag.setObjectName("libraryCaption")
                line.addWidget(tag, 0, Qt.AlignTop)
                body = QLabel(value)
                body.setWordWrap(True)
                body.setObjectName("librarySub")
                line.addWidget(body, 1)
                layout.addLayout(line)
        if not any(summary):
            body = QLabel(subtitle)
            body.setWordWrap(True)
            body.setObjectName("librarySub")
            layout.addWidget(body)
        layout.addStretch()
        enter = QLabel("进入  →")
        enter.setObjectName("libraryEnter")
        layout.addWidget(enter)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_state("pending")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setClipRect(self.rect().adjusted(2, 2, -2, -2))
            painter.setOpacity(.23)
            illustration(self._flower).render(
                painter, QRectF(self.width() - 138, self.height() - 96, 128, 118)
            )

    def set_state(self, state: str, detail: str = "") -> None:
        """Update today's daily-task state pill (matches HarvestStamp states)."""
        if state not in self.STATE_LABELS:
            state = "pending"
        self._state = state
        self._detail = str(detail or "")
        set_symbol(self.state_mark, state)
        self.state_label.setText(self.STATE_LABELS[state])
        self.state_label.setProperty("state", state)
        repolish(self.state_label)
        self._apply_tooltip()

    def _apply_tooltip(self) -> None:
        label = self.STATE_LABELS[self._state]
        text = self._detail or label
        self.setToolTip(f"{self.title_text}：{text}。")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().mouseReleaseEvent(event)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self.game_key)
            event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self.clicked.emit(self.game_key)
            event.accept()
            return
        super().keyPressEvent(event)


class GameLibraryPage(QWidget):
    """游戏库页：卡片网格，点击卡片进入对应游戏页面。"""

    game_selected = Signal(str)

    COLUMNS = 2

    def __init__(self, games, parent=None) -> None:
        super().__init__(parent)
        self.cards: dict[str, GameLibraryCard] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setSpacing(14)
        entries = [tuple(item) for item in games]
        for index, (key, title, subtitle, *rest) in enumerate(entries):
            daily_key = rest[0] if rest else ""
            card = GameLibraryCard(
                key, title, subtitle, daily_key,
                summary=rest[1] if len(rest) > 1 else ("", ""),
                flower="right" if index % 2 else "left",
            )
            card.clicked.connect(self.game_selected)
            grid.addWidget(card, index // self.COLUMNS, index % self.COLUMNS)
            self.cards[card.game_key] = card
        for column in range(self.COLUMNS):
            grid.setColumnStretch(column, 1)
        grid.setRowStretch((len(entries) + self.COLUMNS - 1) // self.COLUMNS, 1)
        if not entries:
            empty = QLabel("暂无游戏模块。")
            empty.setObjectName("hint")
            grid.addWidget(empty, 0, 0)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    def set_states(self, states: dict) -> None:
        """Apply today's harvest states keyed by daily task key."""
        for card in self.cards.values():
            state, detail = (states or {}).get(card.daily_key, ("pending", ""))
            card.set_state(state, detail)
