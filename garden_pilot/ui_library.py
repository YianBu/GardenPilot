"""游戏库首页：每款游戏一张入口卡片（信号色圆点、简介与今日状态）。"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QAction, QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .ui_art import ScenicStrip, glyph, set_symbol
from .ui_common import repolish
from .ui_theme import current_theme, game_signal, motion_enabled

# 卡片右下角「运行位置」下拉框的取值（与 config/child_session.json 的 games 开关对应）。
SESSION_MODE_DESKTOP = "desktop"
SESSION_MODE_CHILD = "child_session"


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
    session_mode_changed = Signal(str, str)
    section_requested = Signal(str, str)
    pack_requested = Signal(str, str)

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
        child_session: bool = False,
        child_session_supported: bool = True,
        pack_state: str = "bundled",
    ) -> None:
        super().__init__(parent)
        self.game_key = str(game_key)
        self.title_text = str(title)
        self.daily_key = str(daily_key or "")
        self._state = "pending"
        self._detail = ""
        self._pack_state = pack_state
        self.setObjectName("libraryCard")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(184)
        self._hover = QVariantAnimation(self)
        self._hover.setDuration(200)
        self._hover.setEasingCurve(QEasingCurve.OutCubic)
        self._hover.setStartValue(0.0)
        self._hover.setEndValue(1.0)
        self._hover.valueChanged.connect(lambda _: self.update())
        self.setAccessibleName(f"进入{self.title_text}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 12)
        layout.setSpacing(5)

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
        self.pack_button = QPushButton("卸载" if pack_state in ("bundled", "installed") else "安装")
        self.pack_button.setObjectName("ghost")
        self.pack_button.setAccessibleName(f"{self.pack_button.text()}{self.title_text}游戏包")
        head.addWidget(self.pack_button)
        if pack_state == "bundled":
            self.pack_button.setEnabled(False)
            self.pack_button.setToolTip("源码版内置此游戏，分包版支持独立卸载。")
        else:
            action = "uninstall" if pack_state == "installed" else "install"
            self.pack_button.clicked.connect(lambda: self.pack_requested.emit(self.game_key, action))
            manage = QAction("管理游戏包…", self.pack_button)
            manage.triggered.connect(lambda: self.pack_requested.emit(self.game_key, "manage"))
            self.pack_button.addAction(manage)
            self.pack_button.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            self.pack_button.setToolTip("右键可选择从本地文件安装等操作。")
        layout.addLayout(head)
        layout.addStretch(1)
        # 卡片与游戏页统一使用「日常任务 / 周常任务」页签名称，点击直接跳到对应分段。
        self._section_rows = []
        for caption, value in zip(("日常任务", "周常任务"), summary):
            if value:
                line = QHBoxLayout()
                line.setSpacing(10)
                tag = QPushButton(caption)
                tag.setObjectName("librarySection")
                tag.setEnabled(value != "暂未接入" and pack_state in ("bundled", "installed"))
                tag.setAccessibleName(f"{self.title_text}{caption}")
                tag.setToolTip(f"打开{self.title_text}的{caption}页。" if tag.isEnabled() else value)
                tag.clicked.connect(
                    lambda _, tab=caption: self.section_requested.emit(self.game_key, tab)
                )
                line.addWidget(tag, 0, Qt.AlignVCenter)
                body = QLabel(value)
                body.setWordWrap(True)
                body.setObjectName("librarySub")
                line.addWidget(body, 1)
                self._section_rows.append((tag, body))
                layout.addLayout(line)
        if not any(summary):
            body = QLabel(subtitle)
            body.setWordWrap(True)
            body.setObjectName("librarySub")
            layout.addWidget(body)
        layout.addStretch(1)
        divider = QFrame()
        divider.setObjectName("paperRule")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(3)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.enter = QLabel("进入")
        self.enter.setObjectName("libraryEnter")
        foot.addWidget(self.enter)
        foot.addStretch(1)
        self.location_label = QLabel("运行位置")
        self.location_label.setObjectName("libraryCaption")
        foot.addWidget(self.location_label)
        self.child_session_supported = bool(child_session_supported)
        self.session_combo = QComboBox()
        self.session_combo.setObjectName("librarySession")
        self.session_combo.setAccessibleName(f"{self.title_text}运行位置")
        tips = [
            "主桌面：在当前桌面运行，会占用鼠标键盘。",
            (
                "子会话：在 Windows 子会话中运行，不占用当前鼠标键盘。"
                if self.child_session_supported
                else "该游戏暂不支持 Windows 子会话运行。"
            ),
        ]
        self.session_combo.setToolTip("选择该游戏的运行位置：\n· " + "\n· ".join(tips))
        self.session_combo.addItem("主桌面", SESSION_MODE_DESKTOP)
        if self.child_session_supported:
            self.session_combo.addItem("子会话", SESSION_MODE_CHILD)
        desired = (
            SESSION_MODE_CHILD
            if child_session and self.child_session_supported
            else SESSION_MODE_DESKTOP
        )
        self.session_combo.setCurrentIndex(
            max(0, self.session_combo.findData(desired))
        )
        self.session_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToContents
        )
        self.session_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.session_combo.setCursor(Qt.CursorShape.PointingHandCursor)
        self.session_combo.currentIndexChanged.connect(self._on_session_mode_changed)
        foot.addWidget(
            self.session_combo,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        if pack_state in ("absent", "invalid"):
            self.enter.hide()
            self.location_label.hide()
            self.session_combo.hide()
        layout.addLayout(foot)
        for label in self.findChildren(QLabel):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_state("pending")

    def _on_session_mode_changed(self, _index: int) -> None:
        self.session_mode_changed.emit(self.game_key, self.session_mode())

    def session_mode(self) -> str:
        data = self.session_combo.currentData()
        return str(data or SESSION_MODE_DESKTOP)

    def set_session_mode(self, mode: str, *, emit: bool = False) -> None:
        """同步卡片右下角运行位置下拉框（默认不发信号）。"""
        wanted = (
            SESSION_MODE_CHILD
            if str(mode) == SESSION_MODE_CHILD and self.child_session_supported
            else SESSION_MODE_DESKTOP
        )
        index = self.session_combo.findData(wanted)
        if index < 0:
            index = 0
        self.session_combo.blockSignals(True)
        self.session_combo.setCurrentIndex(index)
        self.session_combo.blockSignals(False)
        if emit:
            self.session_mode_changed.emit(self.game_key, self.session_mode())

    def set_child_session(self, enabled: bool, *, emit: bool = False) -> None:
        """兼容入口：按是否使用子会话设置运行位置下拉框。"""
        self.set_session_mode(
            SESSION_MODE_CHILD if enabled else SESSION_MODE_DESKTOP, emit=emit
        )

    def child_session_enabled(self) -> bool:
        return self.session_mode() == SESSION_MODE_CHILD

    def _highlight(self, target: float) -> None:
        self._hover.stop()
        self._hover.setStartValue(self._hover.currentValue())
        self._hover.setEndValue(target)
        if motion_enabled():
            self._hover.start()
        else:
            self._hover.setCurrentTime(self._hover.duration())
            self.update()

    def enterEvent(self, event):
        self._highlight(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._highlight(0.0)
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.enter.isHidden():
            return
        with QPainter(self) as painter:
            title = self.enter.geometry()
            x = title.right() + 8 + round(self._hover.currentValue() * 5)
            painter.drawPixmap(x, title.center().y() - 7, glyph("arrow", 16, current_theme().accent))

    def set_state(self, state: str, detail: str = "") -> None:
        """Update today's daily-task state pill (matches HarvestStamp states)."""
        if self._pack_state in ("absent", "invalid"):
            self.state_label.setText("未安装" if self._pack_state == "absent" else "包不可用")
            return
        if state not in self.STATE_LABELS:
            state = "pending"
        if self.state_label.text() and (self._state, self._detail) == (state, str(detail or "")):
            return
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
            event.button() != Qt.MouseButton.LeftButton
            or not self.rect().contains(event.position().toPoint())
        ):
            return
        hit = self.childAt(event.position().toPoint())
        if isinstance(hit, QPushButton) or hit is self.session_combo or (
            hit is not None and self.session_combo.isAncestorOf(hit)
        ):
            return
        point = event.position().toPoint()
        for tag, body in self._section_rows:
            if tag.geometry().united(body.geometry()).contains(point):
                tag.click()
                event.accept()
                return
        self.clicked.emit(self.game_key)
        event.accept()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            if self.pack_button.hasFocus():
                self.pack_button.click()
            else:
                self.clicked.emit(self.game_key)
            event.accept()
            return
        super().keyPressEvent(event)


class GameLibraryPage(QWidget):
    """游戏库页：卡片网格，点击卡片进入对应游戏页面。"""

    game_selected = Signal(str)
    session_mode_changed = Signal(str, str)
    section_requested = Signal(str, str)
    session_settings_requested = Signal()
    pack_requested = Signal(str, str)

    COLUMNS = 2

    def __init__(
        self,
        games,
        parent=None,
        *,
        child_session_games=None,
        session_specs=None,
        pack_states=None,
    ) -> None:
        super().__init__(parent)
        self.cards: dict[str, GameLibraryCard] = {}
        session_states = dict(child_session_games or {})
        specs = dict(session_specs or {})
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(14)
        entries = [tuple(item) for item in games]
        for index, (key, title, subtitle, *rest) in enumerate(entries):
            daily_key = rest[0] if rest else ""
            child_session_supported = bool(specs.get(key, True))
            card = GameLibraryCard(
                key, title, subtitle, daily_key,
                summary=rest[1] if len(rest) > 1 else ("", ""),
                child_session=bool(session_states.get(key, False)),
                child_session_supported=child_session_supported,
                pack_state=(pack_states or {}).get(key, "bundled"),
            )
            card.clicked.connect(self.game_selected)
            card.section_requested.connect(self.section_requested)
            card.session_mode_changed.connect(self.session_mode_changed)
            card.pack_requested.connect(self.pack_requested)
            grid.addWidget(card, index // self.COLUMNS, index % self.COLUMNS)
            self.cards[card.game_key] = card
        for column in range(self.COLUMNS):
            grid.setColumnStretch(column, 1)
        for row in range((len(entries) + self.COLUMNS - 1) // self.COLUMNS):
            grid.setRowStretch(row, 1)
        self.location_summary = None
        if len(entries) % self.COLUMNS:
            tile = ScenicStrip()
            body = QVBoxLayout(tile)
            body.setContentsMargins(22, 18, 0, 14)
            title = QLabel("运行位置")
            title.setObjectName("libraryName")
            body.addWidget(title)
            self.location_summary = QLabel()
            self.location_summary.setObjectName("librarySub")
            body.addWidget(self.location_summary)
            body.addStretch()
            settings = QPushButton("子会话设置")
            settings.setObjectName("ghost")
            set_symbol(settings, "settings")
            settings.clicked.connect(self.session_settings_requested)
            body.addWidget(settings, 0, Qt.AlignLeft)
            grid.addWidget(tile, *divmod(len(entries), self.COLUMNS))
            self.session_mode_changed.connect(self._update_locations)
            self._update_locations()
        if not entries:
            empty = QLabel("暂无游戏模块。")
            empty.setObjectName("hint")
            grid.addWidget(empty, 0, 0)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    def _update_locations(self):
        if self.location_summary is not None:
            remote = sum(card.child_session_enabled() for card in self.cards.values())
            self.location_summary.setText(f"主桌面 {len(self.cards) - remote} 款   ·   子会话 {remote} 款")

    def set_states(self, states: dict) -> None:
        """Apply today's harvest states keyed by daily task key."""
        for card in self.cards.values():
            state, detail = (states or {}).get(card.daily_key, ("pending", ""))
            card.set_state(state, detail)

    def set_session_mode(self, game_key: str, mode: str, *, emit: bool = False) -> None:
        card = self.cards.get(str(game_key))
        if card is not None:
            card.set_session_mode(str(mode), emit=emit)
            self._update_locations()

    def session_mode(self, game_key: str) -> str:
        card = self.cards.get(str(game_key))
        return card.session_mode() if card is not None else SESSION_MODE_DESKTOP

    def set_child_session(self, game_key: str, enabled: bool, *, emit: bool = False) -> None:
        card = self.cards.get(str(game_key))
        if card is not None:
            card.set_child_session(bool(enabled), emit=emit)
            self._update_locations()

    def set_child_session_states(self, states: dict) -> None:
        """Sync the bottom-right run-location dropdowns without emitting changes."""
        for game_key, enabled in (states or {}).items():
            self.set_child_session(game_key, bool(enabled))
