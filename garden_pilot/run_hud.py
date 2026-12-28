"""Floating run HUD pinned to the top-right corner of the screen.

The card mirrors the current game's timeline and offers start/stop
without leaving the game.

The HUD must never disturb the automation:

* it never activates (``Qt.WindowDoesNotAcceptFocus`` plus
  ``WS_EX_NOACTIVATE``), so keyboard focus stays with the game;
* it is an unowned top-level window (never parented to the main window) and
  re-asserts ``HWND_TOPMOST`` whenever it is revealed, so minimising or
  hiding GardenPilot to the tray never takes the card down with it;
* it lives in its own top-level window while game capture grabs the game's
  window handle (WGC / PrintWindow), so the HUD never enters the frames.
  Do not add ``WDA_EXCLUDEFROMCAPTURE``: it hides the window from remote
  desktop / streamed captures too, which is where users actually look at it;
* while a run is active and the card overlaps a game window, the caller turns
  the window click-through (``WS_EX_TRANSPARENT``) so real foreground clicks
  aimed at the game pass through it. When nothing overlaps, or after the run
  has finished, the text actions are clickable again.
"""

from __future__ import annotations

import ctypes
import sys
import time
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .themes import STAMP_COLORS
from .ui_flow import StepRow
from .ui_landscapes import landscape
from .ui_theme import current_theme
from .modules.registry import REGISTRY
from .tasks import get_spec, schedule_plan_name


@dataclass
class HudRow:
    """One line of the HUD list: a running or pending task, or the finished run."""

    title: str
    detail: str = ""
    state: str = "pending"  # done | running | pending | failed | stopped
    action: str = ""  # "stop" | "run" | ""
    timeline: bool = False


_GENERIC_DETAILS = frozenset(
    {
        "空闲",
        "待命",
        "运行中",
        "运行中…",
        "已完成",
        "运行失败",
        "已停止",
        "启动完成",
        "启动失败",
        "正在启动游戏…",
        "启动鸣潮每日流程…",
    }
)


def _clean_detail(text: str, limit: int = 22) -> str:
    text = " ".join(str(text or "").split())
    for prefix in ("当前步骤：", "步骤："):
        if text.startswith(prefix):
            text = text[len(prefix) :]
            break
    if not text or text in _GENERIC_DETAILS:
        return ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def hud_key_label(key: str) -> str:
    """User-facing task name: schedule label when one exists, else the key."""
    key = str(key or "")
    if not key:
        return ""
    return schedule_plan_name([key]) or key


def hud_group_labels(kind: str, keys) -> list[tuple[str, frozenset[str]]]:
    """Visible (label, folded keys) rows for one plan group.

    模块声明的每日入口（例如异环每日「nte_routine」）与其子任务读作一项；
    其余 key 各自保留一行，让排队中的任务始终可见。
    """
    ordered = [str(key) for key in keys if key]
    if not ordered:
        return []
    if kind == "engine":
        label = ""
        try:
            label = REGISTRY.get(get_spec(ordered[0]).game).daily_label()
        except Exception:
            label = ""
        return [(label or "鸣潮每日", frozenset(ordered))]
    rows: list[tuple[str, frozenset[str]]] = []
    folded_keys: set[str] = set()
    for module in REGISTRY.modules:
        entry = module.daily_entry()
        if not entry or entry not in ordered or not module.collapses_daily_labels():
            continue
        grouped = module.daily_group_keys()
        folded = frozenset(key for key in ordered if key in grouped)
        folded_keys.update(folded)
        rows.append((module.daily_label(), folded))
    rows.extend(
        (hud_key_label(key), frozenset((key,)))
        for key in ordered
        if key not in folded_keys
    )
    return rows


def hud_group_rows(
    kind: str,
    keys,
    *,
    state: str = "pending",
    current_key: str = "",
    detail: str = "",
) -> list[HudRow]:
    """Rows for one plan group: the running task first, then pending tasks.

    Finished tasks are dropped so the card only shows what is running and what
    still waits to run.
    """
    labels = hud_group_labels(kind, keys)
    if state != "running":
        return [HudRow(label, "", "pending", "") for label, _folded in labels]
    active_index = 0
    current_key = str(current_key or "")
    if current_key:
        for index, (_label, folded) in enumerate(labels):
            if current_key in folded:
                active_index = index
                break
    rows: list[HudRow] = []
    for index, (label, _folded) in enumerate(labels):
        if index < active_index:
            continue
        if index == active_index:
            rows.append(HudRow(label, _clean_detail(detail), "running", "stop"))
        else:
            rows.append(HudRow(label, "", "pending", ""))
    return rows


def _hud_colors():
    theme = current_theme()
    seals = STAMP_COLORS[theme.key]
    return dict(card=theme.card, border=theme.edge, text=theme.text,
                secondary=theme.muted, muted=theme.muted, divider=theme.line,
                run=theme.accent, pending_ring=theme.edge,
                active_bg=seals["running"][0], failed_bg=seals["failed"][0], stopped_bg=seals["stopped"][0],
                session_on=theme.accent,
                done=theme.accent, running=seals["running"][2], failed=seals["failed"][2],
                stop=seals["failed"][2], stopped=seals["stopped"][2],
                radius=theme.radius, heading=theme.heading)


_QSS = """
QWidget#runHudRoot {{
    font-family: "Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif;
}}
QFrame#hudCard {{
    background: {card};
    border: 1px solid {border};
    border-radius: {radius}px;
}}
QLabel#hudCaption {{ color: {secondary}; font-size: 11px; }}
QLabel#hudElapsed {{
    color: {muted}; font-size: 12px; padding-right: 4px;
    font-family: "Cascadia Mono", "JetBrains Mono", Consolas, monospace;
}}
QLabel#hudTitle {{ color: {heading}; font-size: 15px; font-weight: 600; }}
QPushButton#hudStop {{
    background: {card}; color: {stop}; border: 1px solid {stop};
    border-radius: 7px; font-size: 12px; font-weight: 600;
}}
QPushButton#hudStop:hover, QPushButton#hudStop:pressed {{
    background: {stop}; color: {card};
}}
QPushButton#hudClose {{
    background: transparent; border: 0; color: {muted}; font-size: 15px; padding: 0;
}}
QPushButton#hudClose:hover {{ color: {text}; }}
QFrame#hudRow {{
    background: transparent; border: 0; border-radius: 6px;
}}
QFrame#hudRow[state="running"] {{ background: {active_bg}; }}
QFrame#hudRow[state="failed"] {{ background: {failed_bg}; }}
QFrame#hudRow[state="stopped"] {{ background: {stopped_bg}; }}
QLabel#hudRowTitle {{ color: {text}; font-size: 13px; }}
QLabel#hudRowTitle[state="running"] {{ color: {running}; font-weight: 600; }}
QLabel#hudRowTitle[state="failed"] {{ color: {failed}; font-weight: 600; }}
QLabel#hudDetail {{ color: {secondary}; font-size: 11px; }}
QLabel#hudDetail[state="running"] {{ color: {running}; }}
QLabel#hudDetail[state="failed"] {{ color: {failed}; }}
QPushButton#hudAction {{
    background: transparent; border: 0; padding: 1px 0 1px 4px;
    font-size: 12px; font-weight: 600;
}}
QPushButton#hudAction[tone="run"] {{ color: {run}; }}
QPushButton#hudAction[tone="stop"] {{ color: {stop}; }}
QFrame#hudSession {{
    background: transparent; border: 0; border-top: 1px solid {divider};
}}
QLabel#hudSessionTitle {{ color: {text}; font-size: 12px; }}
QLabel#hudSessionStatus {{ color: {secondary}; font-size: 11px; }}
QFrame#hudFooter {{
    background: transparent; border: 0; border-top: 1px solid {divider};
}}
QLabel#hudHint {{ color: {muted}; font-size: 11px; }}
"""

_CAPTIONS = {
    "running": "运行中",
    "done": "已完成",
    "failed": "运行失败",
    "stopped": "已停止",
    "idle": "待命",
}


def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class _HudHeader(QWidget):
    """Blend the landscape into the leading edge, yielding space to the title."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(48)
        self.title = QLabel(self)
        self.title.setObjectName("hudTitle")
        self.title.setWordWrap(True)
        self.title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event):
        theme = current_theme()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()).adjusted(0, 0, 0, theme.radius),
                                theme.radius - 1, theme.radius - 1)
            painter.setClipPath(clip)
            painter.fillRect(self.rect(), QColor(theme.banner))
            right = self.title.x()
            # Keep the preview's aspect ratio and crop the edges, never the text.
            width = self.height() * 320 / 135
            art = QRectF((right - width) / 2, 0, width, self.height())
            landscape(theme, "preview").render(painter, art)
            fade = QLinearGradient(right * .52, 0, right, 0)
            color = QColor(theme.banner)
            fade.setColorAt(1, color)
            color.setAlpha(0)
            fade.setColorAt(0, color)
            # 用渐变自身不透明的底色盖住右侧，而不是在标题处硬裁剪：
            # 分数缩放（125%/150%/175%）下硬裁剪边缘会漏出一条竖向分界线。
            painter.fillRect(art, fade)


class _Dot(QWidget):
    """Small status dot next to the elapsed time or final caption."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(6, 6)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._color = QColor(_hud_colors()["muted"])

    def set_color(self, color) -> None:
        color = QColor(color)
        if color != self._color:
            self._color = color
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(QRectF(0, 0, self.width(), self.height()))


class _HudSwitch(QAbstractButton):
    """Small pill switch for the child-session monitor row."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(30, 16)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on = QColor("#2F7D5B")
        self._off = QColor("#CFC5AE")
        self._knob = QColor("#FFFDF8")

    def set_colors(self, on, off, knob) -> None:
        on, off, knob = QColor(on), QColor(off), QColor(knob)
        if (on, off, knob) == (self._on, self._off, self._knob):
            return
        self._on, self._off, self._knob = on, off, knob
        self.update()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = float(self.width())
        h = float(self.height())
        if not self.isEnabled():
            painter.setOpacity(0.45)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._on if self.isChecked() else self._off)
        painter.drawRoundedRect(QRectF(0.0, 0.0, w, h), h / 2.0, h / 2.0)
        knob_x = w - h + 2.0 if self.isChecked() else 2.0
        painter.setBrush(self._knob)
        painter.drawEllipse(QRectF(knob_x, 2.0, h - 4.0, h - 4.0))


class _HudRow(StepRow):
    action_clicked = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("hudRow")
        layout = self.layout()
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(8)
        self.glyph.setFixedSize(17, 17)
        self.title.setObjectName("hudRowTitle")
        self.detail.setObjectName("hudDetail")
        self.action = QPushButton("")
        self.action.setObjectName("hudAction")
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.action.setFlat(True)
        self.action.clicked.connect(lambda: self.action_clicked.emit(str(self._action or "")))
        layout.addWidget(self.action, 0, Qt.AlignmentFlag.AlignTop)
        self._action = ""
        self._action_text = ""

    def update_row(self, row: HudRow, interactive: bool = True, *, running=False) -> None:
        self.update_step(row.title, row.state, row.detail if row.timeline or not running else "")
        action = "" if running else row.action or ""
        self._action = action
        visible = bool(action) and interactive
        self.action.setVisible(visible)
        if visible:
            text = "停止" if action == "stop" else "运行"
            if text != self._action_text:
                self._action_text = text
                self.action.setText(text)
            tone = "stop" if action == "stop" else "run"
            if self.action.property("tone") != tone:
                self.action.setProperty("tone", tone)
                style = self.action.style()
                style.unpolish(self.action)
                style.polish(self.action)
                self.action.update()


class RunHud(QWidget):
    """Corner card: run progress rows plus start/stop text actions."""

    run_requested = Signal()
    stop_requested = Signal()
    dismissed = Signal()
    session_toggled = Signal(bool)

    CARD_WIDTH = 340
    SHADOW_PAD_X = 16
    SHADOW_PAD_TOP = 10
    SHADOW_PAD_BOTTOM = 22
    SCREEN_MARGIN = 18

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("runHudRoot")
        # 独立顶层窗口：不挂到主窗口名下，主窗口最小化或缩进托盘时
        # Windows 才不会把悬浮窗一起隐藏。
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._palette_key = ""
        self._palette = _hud_colors()
        self._running = False
        self._started_at: float | None = None
        self._frozen_elapsed = ""
        self._elapsed_text = ""
        self._click_through = False
        self._user_position: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._rows: list[_HudRow] = []
        self._caption_key = ""
        self._title_text = ""
        self._hint_text = ""
        self._session: dict | None = None
        self._session_interactive = True
        self._session_status_text = ""
        self._session_status_style = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(
            self.SHADOW_PAD_X, self.SHADOW_PAD_TOP, self.SHADOW_PAD_X, self.SHADOW_PAD_BOTTOM
        )
        outer.setSpacing(0)
        self.card = QFrame()
        self.card.setObjectName("hudCard")
        self.card.setFixedWidth(self.CARD_WIDTH)
        outer.addWidget(self.card, 0, Qt.AlignmentFlag.AlignHCenter)

        self._shadow = QGraphicsDropShadowEffect(self.card)
        self._shadow.setBlurRadius(26)
        self._shadow.setOffset(0, 5)
        self._shadow.setColor(QColor(0, 0, 0, 54))
        self.card.setGraphicsEffect(self._shadow)

        content = QVBoxLayout(self.card)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        self.header = _HudHeader()
        content.addWidget(self.header)
        header = QHBoxLayout(self.header)
        header.setContentsMargins(10, 10, 12, 10)
        header.setSpacing(6)
        art_space = QWidget()
        # Let wide fallback fonts and hour-long timers borrow the artwork's space.
        art_space.setMinimumWidth(4)
        art_space.setMaximumWidth(82)
        art_space.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        header.addWidget(art_space, 1)
        self.title = self.header.title
        header.addWidget(self.title)
        self.dot = _Dot()
        header.addWidget(self.dot)
        self.caption = QLabel(_CAPTIONS["idle"])
        self.caption.setObjectName("hudCaption")
        header.addWidget(self.caption)
        self.elapsed = QLabel("")
        self.elapsed.setObjectName("hudElapsed")
        header.addWidget(self.elapsed)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("hudStop")
        self.stop_button.setFixedSize(54, 28)
        self.stop_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.clicked.connect(lambda: self._on_row_action("stop"))
        header.addWidget(self.stop_button)
        self.close_button = QPushButton("×")
        self.close_button.setObjectName("hudClose")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setFixedSize(20, 20)
        self.close_button.setToolTip("隐藏悬浮窗，下次运行再出现")
        self.close_button.clicked.connect(self._on_close_clicked)
        header.addWidget(self.close_button)
        card_layout = QVBoxLayout()
        card_layout.setContentsMargins(16, 0, 12, 10)
        card_layout.setSpacing(0)
        content.addLayout(card_layout)

        self.rows_box = QVBoxLayout()
        self.rows_box.setContentsMargins(0, 4, 0, 4)
        self.rows_box.setSpacing(0)
        card_layout.addLayout(self.rows_box)

        self.session_row = QFrame()
        self.session_row.setObjectName("hudSession")
        session_layout = QHBoxLayout(self.session_row)
        session_layout.setContentsMargins(0, 8, 4, 0)
        session_layout.setSpacing(8)
        self.session_switch = _HudSwitch(self.session_row)
        self.session_switch.toggled.connect(self._on_session_toggled)
        session_layout.addWidget(self.session_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        self.session_title = QLabel("子会话监控")
        self.session_title.setObjectName("hudSessionTitle")
        session_layout.addWidget(self.session_title, 0, Qt.AlignmentFlag.AlignVCenter)
        session_layout.addStretch(1)
        self.session_status = QLabel("")
        self.session_status.setObjectName("hudSessionStatus")
        session_layout.addWidget(self.session_status, 0, Qt.AlignmentFlag.AlignVCenter)
        self.session_row.hide()
        card_layout.addWidget(self.session_row)

        self.footer = QFrame()
        self.footer.setObjectName("hudFooter")
        footer_layout = QHBoxLayout(self.footer)
        footer_layout.setContentsMargins(0, 9, 4, 0)
        footer_layout.setSpacing(0)
        self.hint = QLabel("F9 运行 · F10 停止")
        self.hint.setObjectName("hudHint")
        self.hint.setWordWrap(True)
        footer_layout.addWidget(self.hint, 1)
        card_layout.addWidget(self.footer)

        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh_elapsed)

        self._apply_palette()

    # ------------------------------------------------------------------ view
    def _apply_palette(self) -> dict:
        theme = current_theme()
        dark = theme.dark
        key = theme.key
        if key != self._palette_key:
            palette = _hud_colors()
            self._palette_key = key
            self._palette = palette
            self.setStyleSheet(_QSS.format(**palette))
            self.header.update()
            self.dot.set_color(palette.get(self._caption_key, palette["muted"]))
            self._shadow.setColor(QColor(0, 0, 0, 110 if dark else 54))
            for row in self._rows:
                row.glyph.update()
                row.update()
            self.session_switch.set_colors(
                palette["session_on"], palette["pending_ring"], palette["card"]
            )
            self._render_session()
            self.update()
        return self._palette

    def present(
        self,
        *,
        running: bool,
        caption: str,
        title: str,
        rows: list[HudRow],
        hint: str = "",
        passthrough: bool = False,
        session: dict | None = None,
    ) -> None:
        palette = self._apply_palette()
        self._session = dict(session) if session else None
        if running and not self._running:
            self._started_at = time.monotonic()
            self._frozen_elapsed = ""
        elif not running and self._running and self._started_at is not None:
            self._frozen_elapsed = _format_elapsed(time.monotonic() - self._started_at)
        self._running = bool(running)
        if self._running and self._started_at is None:
            self._started_at = time.monotonic()

        caption_key = caption if caption in _CAPTIONS else "idle"
        if caption_key != self._caption_key:
            self._caption_key = caption_key
            self.caption.setText(_CAPTIONS[caption_key])
            self.dot.set_color(palette.get(caption_key, palette["muted"]))

        title = title or ("准备任务" if running else "任务")
        wrap_title = not (running and rows and rows[0].timeline)
        if self.title.wordWrap() != wrap_title:
            self.title.setWordWrap(wrap_title)
        if title != self._title_text:
            self._title_text = title
            self.title.setText(title)
            self.header.update()
            self.title.setVisible(bool(title))

        interactive = not passthrough
        self.caption.setVisible(not running)
        self.stop_button.setVisible(running and interactive)
        self.footer.setVisible(not running)
        self.setToolTip(hint if running else "")
        while len(self._rows) < len(rows):
            row = _HudRow(self)
            row.action_clicked.connect(self._on_row_action)
            self._rows.append(row)
            self.rows_box.addWidget(row)
        for index, row_widget in enumerate(self._rows):
            if index < len(rows):
                row_widget.setVisible(True)
                row = rows[index]
                if row.timeline:
                    row_widget.set_number(index + 1, len(rows))
                else:
                    row_widget.set_number(0, 0)
                row_widget.update_row(row, interactive=interactive, running=running)
            else:
                row_widget.setVisible(False)

        hint_text = hint or "F9 运行 · F10 停止"
        if hint_text != self._hint_text:
            self._hint_text = hint_text
            self.hint.setText(hint_text)

        self.close_button.setVisible(interactive)
        self.set_click_through(not interactive)
        self._render_session(interactive)

        self._refresh_elapsed()
        if self._running:
            if not self._tick.isActive():
                self._tick.start()
        elif self._tick.isActive():
            self._tick.stop()
        if self.isVisible():
            layout = self.layout()
            if layout is not None:
                layout.activate()
            self.adjustSize()
            # A top-level window only picks up a shrunk layout after the
            # pending layout request has been processed.
            QTimer.singleShot(0, self.adjustSize)

    def _refresh_elapsed(self) -> None:
        if self._running and self._started_at is not None:
            text = _format_elapsed(time.monotonic() - self._started_at)
        else:
            text = self._frozen_elapsed
        if text != self._elapsed_text:
            self._elapsed_text = text
            self.elapsed.setText(text)

    def _on_row_action(self, kind: str) -> None:
        if self._click_through:
            return
        if kind == "stop":
            self.stop_requested.emit()
        elif kind == "run":
            self.run_requested.emit()

    # ------------------------------------------------------ child session
    @property
    def session_state(self) -> dict | None:
        return self._session

    def _render_session(self, interactive: bool | None = None) -> None:
        if interactive is not None:
            self._session_interactive = bool(interactive)
        session = self._session
        visible = bool(session and session.get("visible", True))
        if visible:
            if self.session_row.isHidden():
                self.session_row.show()
        elif not self.session_row.isHidden():
            self.session_row.hide()
        if not session or not visible:
            return
        text = str(session.get("status") or "")
        if text != self._session_status_text:
            self._session_status_text = text
            self.session_status.setText(text)
        tone = str(session.get("tone") or "idle")
        color_key = {"running": "running", "error": "failed", "idle": "secondary"}.get(
            tone, "muted"
        )
        style = f"color: {self._palette.get(color_key, self._palette['secondary'])};"
        if style != self._session_status_style:
            self._session_status_style = style
            self.session_status.setStyleSheet(style)
        checked = bool(session.get("checked"))
        if self.session_switch.isChecked() != checked:
            self.session_switch.blockSignals(True)
            self.session_switch.setChecked(checked)
            self.session_switch.blockSignals(False)
        enabled = bool(self._session_interactive and session.get("enabled", True))
        if self.session_switch.isEnabled() != enabled:
            self.session_switch.setEnabled(enabled)
        tooltip = str(session.get("tooltip") or "")
        if self.session_row.toolTip() != tooltip:
            self.session_row.setToolTip(tooltip)

    def _on_session_toggled(self, checked: bool) -> None:
        if self._click_through or not self._session_interactive:
            return
        self.session_toggled.emit(bool(checked))

    def _on_close_clicked(self) -> None:
        self.dismissed.emit()
        self.hide()

    # -------------------------------------------------------------- geometry
    def card_global_rect(self) -> QRect:
        top_left = self.card.mapToGlobal(self.card.rect().topLeft())
        return QRect(top_left, self.card.size())

    def _target_screen(self):
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def _clamp_position(self, pos: QPoint) -> QPoint:
        screen = QGuiApplication.screenAt(pos + QPoint(self.width() // 2, 10)) or self._target_screen()
        if screen is None:
            return pos
        geo = screen.availableGeometry()
        min_x = geo.left() - self.SHADOW_PAD_X
        max_x = geo.right() + 1 - self.width() + self.SHADOW_PAD_X
        min_y = geo.top() - self.SHADOW_PAD_TOP
        max_y = geo.bottom() + 1 - self.height() + self.SHADOW_PAD_BOTTOM
        x = pos.x() if min_x > max_x else max(min_x, min(pos.x(), max_x))
        y = pos.y() if min_y > max_y else max(min_y, min(pos.y(), max_y))
        return QPoint(x, y)

    def _default_position(self) -> None:
        screen = self._target_screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        x = geo.right() + 1 - self.width() - self.SCREEN_MARGIN + self.SHADOW_PAD_X
        y = geo.top() + self.SCREEN_MARGIN - self.SHADOW_PAD_TOP
        self.move(x, y)

    def reveal(self) -> None:
        """Show the card (top-right by default) without taking focus."""

        if not self.isVisible():
            self.adjustSize()
            if self._user_position is not None:
                self.move(self._clamp_position(self._user_position))
            else:
                self._default_position()
            self.show()
        elif self._user_position is not None:
            self.move(self._clamp_position(self._user_position))
        self.raise_()
        self._apply_native_flags()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self._apply_native_flags()

    # ------------------------------------------------------------ mouse drag
    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._click_through or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pos = event.globalPosition().toPoint() - self._drag_offset
            self.move(self._clamp_position(pos))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self._drag_offset is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self._user_position = self.pos()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # ---------------------------------------------------------- win32 flags
    def set_click_through(self, enabled: bool) -> None:
        """Let mouse input pass through to the window underneath (or stop)."""

        enabled = bool(enabled)
        if enabled == self._click_through:
            return
        self._click_through = enabled
        if self.isVisible():
            self._apply_native_flags()

    def _apply_native_flags(self) -> None:
        """Keep the window unfocusable and click-through while it overlaps
        a running game window."""

        if sys.platform != "win32" or QGuiApplication.platformName() == "offscreen":
            return
        try:
            hwnd = int(self.winId())
        except Exception:  # noqa: BLE001
            return
        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x00000020
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_LAYERED = 0x00080000
        WS_EX_NOACTIVATE = 0x08000000
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020
        HWND_TOPMOST = ctypes.c_void_p(-1)
        try:
            user32 = ctypes.windll.user32
            get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_long.argtypes = [ctypes.c_void_p, ctypes.c_int]
            get_long.restype = ctypes.c_ssize_t
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            style = get_long(hwnd, GWL_EXSTYLE)
            style |= WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW
            if self._click_through:
                style |= WS_EX_TRANSPARENT
            else:
                style &= ~WS_EX_TRANSPARENT
            set_long(hwnd, GWL_EXSTYLE, style)
            user32.SetWindowPos.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            # 每次显示都重新声明置顶，避免被其他置顶窗口或主窗口层级盖住。
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
        except Exception:  # noqa: BLE001 - never let window flags break a run
            pass
