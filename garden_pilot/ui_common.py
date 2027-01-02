"""GardenPilot 共享 Qt 任务组件：任务卡片、任务面板与周常任务页。"""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainterPath, QImage, QPainter, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .modules.registry import REGISTRY
from .run_reports import latest_task_result, open_report
from .tasks import TASK_SPECS
from .themes import STAMP_COLORS
from .ui_art import LogView, glyph, illustration, set_symbol, symbol_pixmap
from .ui_theme import (
    current_theme,
    motion_enabled,
    ink as theme_ink,
    set_themed_style,
    ACCENT,
    STOPPED,
    TEXT,
    TEXT_FAINT,
    badge_style,
    outcome_colors,
    page_qss,
    status_color as _theme_status_color,
)
from .weekly import is_weekly_task, weekly_done, weekly_done_at


def _show_weekly_done_badge(badge, task_key: str) -> bool:
    """当日没有运行记录时，周常任务按本周完成标记显示「本周已完成」。"""
    if not is_weekly_task(task_key) or not weekly_done(task_key):
        return False
    done_at = weekly_done_at(task_key)
    badge.setText("本周已完成")
    set_themed_style(badge, badge_style(outcome_colors("success")))
    badge.setToolTip(f"本周完成于 {done_at}" if done_at else "本周已完成")
    badge.setVisible(True)
    return True


def _daily_reset_hour() -> int:
    """每日刷新时间，与计划标记和每日报告使用同一口径。"""
    try:
        from .app_settings import load_settings

        return int(load_settings().daily_reset_hour)
    except Exception:
        return 5


def repolish(widget) -> None:
    """Re-apply the stylesheet after a dynamic property changes."""
    try:
        style = widget.style()
        style.unpolish(widget)
        style.polish(widget)
        widget.update()
    except Exception:
        pass


def log_heading(title: str, view: QPlainTextEdit) -> QHBoxLayout:
    """Keep log actions local to the board whose output they affect."""
    bar = QHBoxLayout()
    label = QLabel(title)
    label.setObjectName("daCardTitle")
    bar.addWidget(label, 1)
    view.setAccessibleName(title)
    copy = QPushButton("复制日志")
    copy.setObjectName("paperLink")
    copy.setEnabled(not view.document().isEmpty())
    copy.clicked.connect(lambda: QApplication.clipboard().setText(view.toPlainText()))
    view.textChanged.connect(lambda: copy.setEnabled(not view.document().isEmpty()))
    bar.addWidget(copy)
    return bar


class SummaryLabel(QLabel):
    """优先在配置项之间折行，单项太宽时再交给 QLabel 折行。"""

    def __init__(self):
        super().__init__()
        self._items = []
        self._empty = ""
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def set_items(self, names, empty):
        self._items = ["✓ " + name for name in names]
        self._empty = empty
        self._wrap()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._wrap()

    def _wrap(self):
        width = self.contentsRect().width() - 2 * self.margin()
        metrics = self.fontMetrics()
        lines = []
        for name in self._items:
            if lines and metrics.horizontalAdvance(lines[-1] + "　" + name) <= width:
                lines[-1] += "　" + name
            else:
                lines.append(name)
        self.setText("\n".join(lines) or self._empty)


class TaskLogPanel(QFrame):
    """Separate scrolling output from the settings and keep status visible."""

    def __init__(self, limit: int = 2000) -> None:
        super().__init__()
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 10)
        layout.setSpacing(4)
        self.view = LogView()
        self.view.setObjectName("log")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(limit)
        self.view.setFixedHeight(84)
        self.view.setPlaceholderText("运行后显示任务日志。")
        header = log_heading("运行日志", self.view)
        self.status = QLabel("空闲")
        self.status.setObjectName("status")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setTextFormat(Qt.PlainText)
        header.setSpacing(12)
        header.setStretch(0, 0)
        header.insertWidget(1, self.status, 1)
        toggle = QPushButton("收起日志")
        toggle.setObjectName("paperLink")
        toggle.setCheckable(True)
        toggle.toggled.connect(self.view.setHidden)
        toggle.toggled.connect(lambda hidden: toggle.setText("展开日志" if hidden else "收起日志"))
        header.addWidget(toggle)
        layout.addLayout(header)
        layout.addWidget(self.view)


def append_log_line(view: QPlainTextEdit, message: str) -> None:
    """Append one timestamped line, collapsing back-to-back repeats."""
    stamp = time.strftime("%H:%M:%S ")
    now = time.time()
    state = getattr(view, "_last_log_line", None)
    if (state is not None and state[0] == message and now - state[1] <= 30
            and "\n" not in message and "\r" not in message and not view.document().isEmpty()):
        count = state[2] + 1
        view._last_log_line = (message, now, count)
        cursor = view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        # BlockUnderCursor 还会选中上一段的换行符，重复刷新会逐行吞掉历史。
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(f"{stamp}{message}（×{count}）")
        view.setTextCursor(cursor)
        if getattr(view, "_auto_scroll", False):
            scrollbar = view.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())
        return
    view._last_log_line = (message, now, 1)
    view.appendPlainText(stamp + message)
    if getattr(view, "_auto_scroll", False):
        scrollbar = view.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())


def is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def frame_to_pixmap(frame: np.ndarray) -> QPixmap:
    """Convert a BGR frame into a Qt pixmap without a channel-swap copy.

    QImage borrows the numpy buffer, so the buffer stays referenced until
    QPixmap.fromImage (which copies into Qt's own storage) has returned.
    """
    data = np.ascontiguousarray(frame)
    height, width = data.shape[:2]
    if data.ndim == 3 and data.shape[2] == 4:
        image = QImage(data.data, width, height, int(data.strides[0]), QImage.Format_BGRA8888)
    elif data.ndim == 3 and data.shape[2] == 3:
        image = QImage(data.data, width, height, int(data.strides[0]), QImage.Format_BGR888)
    else:
        rgb = np.ascontiguousarray(data[:, :, ::-1])
        image = QImage(rgb.data, width, height, int(rgb.strides[0]), QImage.Format_RGB888)
    pixmap = QPixmap.fromImage(image)
    del image, data
    return pixmap


def scaled_to_label(pixmap: QPixmap, label) -> QPixmap:
    """Scale a preview pixmap only when it is larger than the label."""
    target = label.size()
    if pixmap.width() > target.width() or pixmap.height() > target.height():
        return pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pixmap


def setting_row(
    title: str,
    hint: str,
    widget: QWidget,
    *,
    margins: tuple[int, int, int, int] = (14, 9, 14, 9),
    min_width: int = 180,
    max_width: int = 240,
) -> QFrame:
    """Build one shared setting row while preserving per-board dimensions."""
    row = QFrame()
    row.setObjectName("settingRow")
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(*margins)
    row_layout.setSpacing(12)
    text = QVBoxLayout()
    text.setSpacing(2)
    label = QLabel(title)
    label.setObjectName("settingTitle")
    label.setWordWrap(True)
    label.setBuddy(widget)
    if not widget.accessibleName():
        widget.setAccessibleName(title)
    if hint and not widget.accessibleDescription():
        widget.setAccessibleDescription(hint)
    text.addWidget(label)
    if hint:
        hint_label = QLabel(hint)
        hint_label.setObjectName("settingHint")
        hint_label.setWordWrap(True)
        text.addWidget(hint_label)
    row_layout.addLayout(text, 1)
    widget.setMinimumWidth(min_width)
    widget.setMaximumWidth(max_width)
    row_layout.addWidget(widget, 0, Qt.AlignVCenter)
    return row


def status_color(
    message: str,
    *,
    fallback: str = ACCENT,
    stopped: str = STOPPED[0],
) -> str:
    """Map one status message to the shared status palette."""
    return _theme_status_color(message, fallback=fallback, stopped=stopped)


def option_row(
    title: str,
    widget: QWidget,
    *,
    label_width: int = 96,
    margins: tuple[int, int, int, int] = (0, 0, 0, 0),
    spacing: int = 12,
    min_width: int = 190,
    max_width: int = 240,
) -> QWidget:
    """Build one compact label/control row used by option panels."""
    row = QWidget()
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(*margins)
    row_layout.setSpacing(spacing)
    label = QLabel(title)
    label.setMinimumWidth(label_width)
    label.setBuddy(widget)
    if not widget.accessibleName():
        widget.setAccessibleName(title)
    row_layout.addWidget(label, 0)
    widget.setMinimumWidth(min_width)
    widget.setMaximumWidth(max_width)
    row_layout.addWidget(widget, 1)
    return row


class TaskCard(QFrame):
    """Selectable task card in the daily panel."""

    def __init__(self, spec, parent=None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setObjectName("taskCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        name = QLabel(spec.name)
        name.setObjectName("sectionTitle")
        header.addWidget(name)
        header.addStretch(1)
        badge = QLabel(spec.badge)
        badge.setObjectName("badge")
        header.addWidget(badge)
        self.check = QCheckBox()
        self.check.setChecked(True)
        self.check.setCursor(Qt.PointingHandCursor)
        header.addWidget(self.check)
        layout.addLayout(header)

        description = QLabel(spec.description)
        description.setObjectName("hint")
        description.setWordWrap(True)
        layout.addWidget(description)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.result_badge = QLabel("")
        self.result_badge.setObjectName("taskResult")
        self.result_badge.setVisible(False)
        footer.addWidget(self.result_badge)
        footer.addStretch(1)
        self.report_button = QPushButton("查看报告")
        self.report_button.setObjectName("ghost")
        self.report_button.setFixedHeight(22)
        set_themed_style(self.report_button,
            "QPushButton { padding: 1px 8px; font-size: 11px; }"
        )
        self.report_button.setVisible(False)
        self.report_button.clicked.connect(self._open_latest_report)
        footer.addWidget(self.report_button)
        layout.addLayout(footer)

        self.check.toggled.connect(self._sync_selection)
        self.refresh_result()

    def refresh_result(self, reset_hour: int | None = None) -> None:
        reset_hour = _daily_reset_hour() if reset_hour is None else int(reset_hour)
        entry = latest_task_result(self.spec.key, reset_hour=reset_hour)
        if not entry:
            if not _show_weekly_done_badge(self.result_badge, self.spec.key):
                self.result_badge.setVisible(False)
            self.report_button.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        text = labels.get(outcome, "今日已运行")
        self.result_badge.setText(text)
        set_themed_style(self.result_badge, badge_style(outcome_colors(outcome)))
        self.result_badge.setToolTip(
            f"{entry.get('started_at', '')} · {text}"
        )
        self.result_badge.setVisible(True)
        self.report_button.setVisible(bool(entry.get("report_path")))
        self.report_button.setToolTip("打开最近一次运行报告")

    def _open_latest_report(self) -> None:
        entry = latest_task_result(self.spec.key, reset_hour=_daily_reset_hour())
        path = str((entry or {}).get("report_path") or "")
        if not path:
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - best effort
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def _sync_selection(self, checked: bool) -> None:
        self.setProperty("selected", bool(checked))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    @property
    def checked(self) -> bool:
        return self.check.isChecked()

    def set_checked(self, checked: bool) -> None:
        self.check.setChecked(bool(checked))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.LeftButton:
            self.check.toggle()
            event.accept()
            return
        super().mousePressEvent(event)


class TaskBoard(QWidget):
    """单个游戏的任务工作区：任务卡片、实时预览、控制与日志。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(
        self,
        game_key: str,
        title: str,
        subtitle: str,
        note: str,
        show_ocr: bool = True,
        specs=None,
        parent=None,
        spec_filter=None,
        default_selected=None,
        extra_widget=None,
        order=None,
    ) -> None:
        super().__init__(parent)
        self.game_key = game_key
        self.specs = tuple(
            specs
            if specs is not None
            else (spec for spec in TASK_SPECS if spec.game == game_key)
        )
        self.cards: dict[str, TaskCard] = {}
        self.last_frame: np.ndarray | None = None

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(292)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel(subtitle)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 4, 0)
        container_layout.setSpacing(10)
        specs = [
            spec for spec in self.specs if spec_filter is None or spec_filter(spec)
        ]
        if order:
            specs.sort(key=lambda spec: order.index(spec.key) if spec.key in order else len(order))
        for spec in specs:
            card = TaskCard(spec)
            if default_selected is not None and spec.key not in default_selected:
                card.set_checked(False)
            card.check.toggled.connect(self._update_selection_summary)
            self.cards[spec.key] = card
            container_layout.addWidget(card)
        container_layout.addStretch(1)
        scroll.setWidget(container)
        left_layout.addWidget(scroll, 1)
        if extra_widget is not None:
            left_layout.addWidget(extra_widget)
        self.selection_label = QLabel()
        self.selection_label.setObjectName("hint")
        self.selection_label.setWordWrap(True)
        left_layout.addWidget(self.selection_label)
        self._update_selection_summary()
        layout.addWidget(left, 0, 0, 2, 1)

        center = QVBoxLayout()
        center.setSpacing(8)
        preview_frame = QFrame()
        preview_frame.setObjectName("previewFrame")
        preview_layout = QVBoxLayout(preview_frame)
        preview_layout.setContentsMargins(8, 8, 8, 8)
        self.preview = QLabel("等待画面…")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(QSize(260, 150))
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_layout.addWidget(self.preview)
        center.addWidget(preview_frame, 1)

        status_row = QHBoxLayout()
        self.status_dot = QLabel("●")
        set_themed_style(self.status_dot, f"color: {TEXT_FAINT};")
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        status_hint = QLabel("实时预览 · 请勿最小化游戏窗口")
        status_hint.setObjectName("hint")
        status_row.addWidget(status_hint)
        center.addLayout(status_row)
        layout.addLayout(center, 0, 1)

        right = QVBoxLayout()
        right.setSpacing(12)
        options = QGroupBox("运行设置")
        options_layout = QVBoxLayout(options)
        self.ocr_check = QCheckBox("启用 OCR 进度判断")
        self.ocr_check.setChecked(bool(show_ocr))
        self.ocr_check.setVisible(show_ocr)
        self.foreground_check = QCheckBox("前台点击（默认后台点击）")
        options_layout.addWidget(self.ocr_check)
        options_layout.addWidget(self.foreground_check)
        if note:
            note_label = QLabel(note)
            note_label.setObjectName("hint")
            note_label.setWordWrap(True)
            options_layout.addWidget(note_label)
        right.addWidget(options)

        controls = QGroupBox("控制")
        controls_layout = QVBoxLayout(controls)
        self.start_button = QPushButton("开始运行")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(44)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        self.snap_button = QPushButton("截图测试")
        self.snap_button.clicked.connect(lambda: self.snapshot_requested.emit(self))
        controls_layout.addWidget(self.start_button)
        controls_layout.addWidget(self.stop_button)
        controls_layout.addWidget(self.snap_button)
        if not is_admin():
            self.admin_button = QPushButton("以管理员身份重启")
            self.admin_button.clicked.connect(lambda: self.window().relaunch_as_admin())
            controls_layout.addWidget(self.admin_button)
        right.addWidget(controls)
        right.addStretch(1)
        right_widget = QWidget()
        right_widget.setLayout(right)
        right_widget.setFixedWidth(252)
        layout.addWidget(right_widget, 0, 2)

        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.log_view = LogView()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(110)
        self.log_view.setMaximumHeight(150)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group, 1, 1, 1, 2)

    # ------------------------------------------------------------- reporting
    def selected_keys(self) -> list[str]:
        return [
            spec.key
            for spec in self.specs
            if spec.key in self.cards
            and self.cards[spec.key].checked
        ]

    def select_only(self, keys) -> None:
        wanted = set(keys)
        for key, card in self.cards.items():
            card.set_checked(key in wanted)

    def _update_selection_summary(self, *_args) -> None:
        selected = [
            spec
            for spec in self.specs
            if spec.key in self.cards
            and self.cards[spec.key].checked
        ]
        if selected:
            names = "、".join(spec.name for spec in selected)
            self.selection_label.setText(f"已选择 {len(selected)} 项")
            self.selection_label.setToolTip(names)
        else:
            self.selection_label.setText("尚未选择任务")
            self.selection_label.setToolTip("")

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def refresh_task_statuses(self) -> None:
        reset_hour = _daily_reset_hour()
        for card in self.cards.values():
            card.refresh_result(reset_hour=reset_hour)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        set_themed_style(self.status_dot, f"color: {status_color(message)};")

    def show_frame(self, frame: np.ndarray) -> None:
        self.last_frame = frame
        pixmap = frame_to_pixmap(frame)
        self.preview.setPixmap(scaled_to_label(pixmap, self.preview))

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.start_button.setText("运行中…" if running else "开始运行")
        self.start_button.setProperty("running", running)
        repolish(self.start_button)
        self.stop_button.setEnabled(running)
        self.snap_button.setEnabled(not running)


class WeeklyTaskRow(QFrame):
    """Clickable row in a weekly task list."""

    activated = Signal(str)
    play_requested = Signal(str)

    def __init__(self, key: str, title: str, subtitle: str, parent=None) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("taskCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"选择{title}")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(8)

        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel(title)
        name.setObjectName("sectionTitle")
        text.addWidget(name)
        hint = QLabel(subtitle)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        text.addWidget(hint)
        self.result_badge = QLabel("")
        self.result_badge.setVisible(False)
        text.addWidget(self.result_badge)
        layout.addLayout(text, 1)

        self.play = QPushButton("▶")
        self.play.setObjectName("play")
        self.play.setFixedSize(30, 30)
        self.play.setToolTip("运行这个任务")
        self.play.setAccessibleName(f"运行{title}")
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.clicked.connect(lambda: self.play_requested.emit(self.key))
        layout.addWidget(self.play)
        self.refresh_result()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.activated.emit(self.key)
            event.accept()
            return
        super().keyPressEvent(event)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def refresh_result(self, reset_hour: int | None = None) -> None:
        reset_hour = _daily_reset_hour() if reset_hour is None else int(reset_hour)
        entry = latest_task_result(self.key, reset_hour=reset_hour)
        if not entry:
            if not _show_weekly_done_badge(self.result_badge, self.key):
                self.result_badge.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        label = labels.get(outcome, "今日已运行")
        self.result_badge.setText(label)
        set_themed_style(self.result_badge, badge_style(outcome_colors(outcome)))
        self.result_badge.setToolTip(f"{entry.get('started_at', '')} · {label}")
        self.result_badge.setVisible(True)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.key)
            event.accept()
            return
        super().mousePressEvent(event)


class WeeklyTasksPage(QWidget):
    """游戏周常任务页：任务列表与选中任务的设置。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    game_key = ""
    TASKS: tuple[tuple[str, str, str], ...] = ()
    TASK_PAGE: dict[str, int] = {}
    SECTION_TITLE = "周常任务"
    SECTION_HINT = "点击任务查看并调整设置，点右侧 ▶ 直接运行。"

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.current_key = self.TASKS[0][0] if self.TASKS else ""
        self.last_frame = None
        self._never_exit = QCheckBox(self)
        self._never_exit.setChecked(False)
        self._never_exit.setVisible(False)

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(10)
        heading = QLabel(self.SECTION_TITLE)
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel(self.SECTION_HINT)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)
        self.rows: dict[str, WeeklyTaskRow] = {}
        self.task_scroll = QScrollArea()
        self.task_scroll.setWidgetResizable(True)
        self.task_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.task_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows_host = QWidget()
        rows_layout = QVBoxLayout(rows_host)
        rows_layout.setContentsMargins(0, 0, 0, 0)
        rows_layout.setSpacing(10)
        for key, title, subtitle in self.TASKS:
            row = WeeklyTaskRow(key, title, subtitle)
            row.activated.connect(self.select_task)
            row.play_requested.connect(self._run_task)
            self.rows[key] = row
            rows_layout.addWidget(row)
        rows_layout.addStretch(1)
        self.task_scroll.setWidget(rows_host)
        left_layout.addWidget(self.task_scroll, 1)
        layout.addWidget(left, 0, 0)

        right = QFrame()
        right.setObjectName("panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 18, 20, 16)
        right_layout.setSpacing(8)
        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.task_title = QLabel("")
        set_themed_style(self.task_title, f"font-size: 19px; font-weight: 700; color: {TEXT};")
        titles.addWidget(self.task_title)
        self.task_subtitle = QLabel("")
        self.task_subtitle.setObjectName("hint")
        self.task_subtitle.setWordWrap(True)
        titles.addWidget(self.task_subtitle)
        header.addLayout(titles, 1)
        self.run_button = QPushButton("运行任务")
        self.run_button.setObjectName("start")
        self.run_button.setMinimumHeight(38)
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self))
        header.addWidget(self.run_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.stop_button)
        right_layout.addLayout(header)

        settings_bar = QHBoxLayout()
        settings_title = QLabel("设置")
        settings_title.setObjectName("sectionTitle")
        self.settings_title = settings_title
        settings_bar.addWidget(settings_title)
        settings_bar.addStretch(1)
        self.reset_button = QPushButton("重置配置")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self._reset_current)
        settings_bar.addWidget(self.reset_button)
        right_layout.addLayout(settings_bar)

        self.stack = QStackedWidget()
        for key, _title, _subtitle in self.TASKS:
            page = self._build_settings_page(key)
            if not isinstance(page, QScrollArea):
                page = self._wrap_settings_scroll(page)
            self.stack.addWidget(page)
        right_layout.addWidget(self.stack, 1)

        layout.addWidget(right, 0, 1)
        log_panel = TaskLogPanel(limit=3000)
        self.status_label = log_panel.status
        self.log_view = log_panel.view
        layout.addWidget(log_panel, 1, 0, 1, 2)

        # Hidden controls kept for the shared start() contract.  Subclasses
        # may provide visible controls instead.
        if not hasattr(self, "ocr_check"):
            self.ocr_check = QCheckBox()
            self.ocr_check.setChecked(False)
            self.ocr_check.setVisible(False)
        if not hasattr(self, "foreground_check"):
            self.foreground_check = QCheckBox()
            self.foreground_check.setChecked(False)
            self.foreground_check.setVisible(False)

        self.select_task(self.current_key)

    # ------------------------------------------------------------ settings
    @staticmethod
    def _setting_row(title: str, hint: str, widget: QWidget) -> QFrame:
        return setting_row(title, hint, widget)

    @staticmethod
    def _wrap_settings_scroll(page: QWidget) -> QScrollArea:
        """设置项较多或窗口高度较低时，让设置区可以纵向滚动。"""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _build_settings_page(self, key: str) -> QWidget:
        raise NotImplementedError

    def _on_task_selected(self, key: str) -> None:
        return None

    def _reset_task(self, key: str) -> None:
        return None

    # ------------------------------------------------------------- actions
    def select_task(self, key: str) -> None:
        if key not in self.rows:
            return
        self.current_key = key
        for row_key, row in self.rows.items():
            row.set_selected(row_key == key)
        keys = [item[0] for item in self.TASKS]
        index = keys.index(key)
        self.stack.setCurrentIndex(self.TASK_PAGE.get(key, index))
        _key, title, subtitle = self.TASKS[index]
        self.task_title.setText(title)
        self.task_subtitle.setText(subtitle)
        self._on_task_selected(key)

    def _run_task(self, key: str) -> None:
        self.select_task(key)
        self.run_requested.emit(self)

    def _reset_current(self) -> None:
        self._reset_task(self.current_key)

    def selected_keys(self) -> list[str]:
        return [self.current_key]

    @property
    def exit_after_check(self):
        return self._never_exit

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_label.setToolTip(message)
        set_themed_style(self.status_label,
            f"color: {status_color(message, fallback=ACCENT)};"
        )

    def show_frame(self, frame: np.ndarray) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.run_button.setEnabled(not running)
        self.run_button.setText("运行中…" if running else "运行任务")
        self.run_button.setProperty("running", running)
        repolish(self.run_button)
        self.stop_button.setEnabled(running)
        for key, row in self.rows.items():
            row.play.setEnabled(not running)
            active = running and key == self.current_key
            row.play.setText("●" if active else "▶")
            row.play.setProperty("running", active)
            row.play.setToolTip("正在运行" if active else "运行这个任务")
            repolish(row.play)

    def refresh_task_statuses(self) -> None:
        reset_hour = _daily_reset_hour()
        for row in self.rows.values():
            row.refresh_result(reset_hour=reset_hour)


class HarvestStamp(QWidget):
    """倾斜的园圃印章：一枚代表一个游戏的今日每日任务收获，点击打开对应游戏页。"""

    clicked = Signal(str)

    STATES = {
        "done": "已领", "running": "执行中", "failed": "失败",
        "stopped": "已停", "pending": "待执行",
    }

    def __init__(self, game_key: str, title: str, angle: float = 0.0, parent=None) -> None:
        super().__init__(parent)
        self._game_key = game_key
        self._title = title
        self._angle = float(angle)
        self._imprint = QVariantAnimation(self)
        self._imprint.setDuration(280)
        self._imprint.setEasingCurve(QEasingCurve.OutCubic)
        self._imprint.setStartValue(0.0)
        self._imprint.setEndValue(1.0)
        self._imprint.valueChanged.connect(lambda _: self.update())
        self._state = "pending"
        self._hover = False
        self.setMinimumWidth(78)
        self.setFixedHeight(100)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_state("pending")

    def set_state(self, state: str, detail: str = "") -> None:
        if state not in self.STATES:
            state = "pending"
        if state != self._state:
            self._imprint.stop()
            if state == "done" and self.isVisible() and motion_enabled():
                self._imprint.start()
        self._state = state
        label = self.STATES[state]
        self.setAccessibleName(f"{self._title}，{label}" if self._title else f"盖章预览，{label}")
        info = detail or f"{self._title}：{label}。"
        self.setToolTip(f"{info}\n点击打开{self._title}页面" if self._title else "")
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit(self._game_key)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self._game_key)
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        label = self.STATES[self._state]
        fill, border, ink = STAMP_COLORS[current_theme().key][self._state]
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.save()
            painter.translate(self.width() / 2, 34)
            if self._imprint.state() == QVariantAnimation.Running:
                amount = self._imprint.currentValue()
                scale = 0.76 + 0.24 * amount
                painter.scale(scale, scale)
                painter.rotate(-12 * (1 - amount))
                painter.setOpacity(0.55 + 0.45 * amount)
            painter.rotate(0 if self._state == "pending" else self._angle)
            painter.setBrush(QColor(fill))
            pen = QPen(QColor(border))
            pen.setWidthF(2.6 if self._hover or self.hasFocus() else 1.5)
            if self._state == "pending":
                pen.setStyle(Qt.DashLine)
            painter.setPen(pen)
            painter.drawEllipse(QRectF(-30, -30, 60, 60))
            if self._state != "pending":
                pen.setWidthF(.8)
                painter.setPen(pen)
                painter.drawEllipse(QRectF(-26, -26, 52, 52))
            if self._state == "done":
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                painter.drawPixmap(-10, -21, glyph("harvest", 20, ink))
            else:
                painter.drawPixmap(-8, -19, symbol_pixmap(self._state, 16, ink))
            font = QFont(current_theme().font)
            font.setPixelSize(13)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(ink))
            painter.drawText(QRectF(-28, -3, 56, 22), Qt.AlignCenter, label)
            painter.restore()
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(14)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(theme_ink(TEXT)))
            painter.drawText(0, 69, self.width(), 27, Qt.AlignCenter, self._title)


class HarvestCard(QFrame):
    """计划页顶部的「今日收获」卡：每款游戏一枚每日任务印章。"""

    game_clicked = Signal(str)

    # (game key, 显示名, 每日入口 task key, 印章倾角)；从模块注册表生成。
    GAMES = tuple(
        (module.key, module.profile.name, module.daily_entry(), angle)
        for module, angle in zip(
            [m for m in REGISTRY.modules if m.daily_entry()],
            (-4.0, 2.5, -2.0, 1.5, -1.5, 3.5),
        )
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("harvestCard")
        layout = QHBoxLayout(self)
        self.setFixedHeight(136)
        layout.setContentsMargins(26, 0, 24, 0)
        heading = QVBoxLayout()
        heading.setSpacing(4)
        heading.addStretch()
        title = QHBoxLayout()
        motif = QLabel()
        set_symbol(motif, "harvest", 19)
        title.addWidget(motif)
        text = QLabel("今日收获")
        text.setObjectName("harvestTitle")
        title.addWidget(text)
        title.addStretch()
        heading.addLayout(title)
        self.meta_label = QLabel()
        self.meta_label.setObjectName("harvestMeta")
        heading.addWidget(self.meta_label)
        heading.addStretch()
        layout.addLayout(heading)
        layout.addSpacing(38)
        self.stamps: dict[str, HarvestStamp] = {}
        self._layout = layout
        self._game_tasks = {
            game_key: task_key for game_key, _title, task_key, _angle in self.GAMES
        }
        self._stamp_order = [task_key for _game, _title, task_key, _angle in self.GAMES]
        self._default_order = list(self._stamp_order)
        for game_key, game_title, task_key, angle in self.GAMES:
            stamp = HarvestStamp(game_key, game_title, angle)
            stamp.clicked.connect(self.game_clicked.emit)
            self.stamps[task_key] = stamp
            layout.addWidget(stamp, 1)
        self.set_harvest({}, "今日尚未盖章。")

    def set_order(self, game_keys) -> None:
        """按计划执行顺序排列印章；未列入计划的游戏保持原顺序排在末尾。"""
        wanted: list[str] = []
        for game_key in game_keys:
            task_key = self._game_tasks.get(game_key)
            if task_key and task_key not in wanted:
                wanted.append(task_key)
        for task_key in self._default_order:
            if task_key not in wanted:
                wanted.append(task_key)
        if wanted == self._stamp_order:
            return
        self._stamp_order = wanted
        for task_key in wanted:
            self._layout.removeWidget(self.stamps[task_key])
        for offset, task_key in enumerate(wanted):
            self._layout.insertWidget(2 + offset, self.stamps[task_key], 1)

    def stamp_order(self) -> list[str]:
        """当前印章从左到右的每日入口 task key 顺序。"""
        return list(self._stamp_order)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        with QPainter(self) as painter:
            clip = QPainterPath()
            radius = current_theme().radius + 1
            clip.addRoundedRect(QRectF(self.rect()), radius, radius)
            painter.setClipPath(clip)
            illustration("hills").render(painter)

    def set_harvest(self, states: dict, summary: str) -> None:
        done = 0
        for task_key, stamp in self.stamps.items():
            state, detail = states.get(task_key, ("pending", ""))
            stamp.set_state(state, detail)
            done += state == "done"
        self.meta_label.setText(
            f'{done}<span style="font-size:22px"> / {len(self.stamps)}</span>'
        )
        self.meta_label.setToolTip(summary)


class _BoardLayout(QVBoxLayout):
    # The tab panels have their own scroll areas. Propagating their preferred
    # wrapped height to the outer scroll area pushes controls below the window.
    def hasHeightForWidth(self) -> bool:
        return False


class SegmentedGamePage(QWidget):
    """分段游戏页基类：顶部页签 + ``QStackedWidget`` + 当前任务板跟踪。

    子类按顺序调用 ``add_tab(label, widget, board=...)`` 挂载各分段，最后调用
    ``finish_tabs()``。``panels`` 是带统一任务信号（run/stop/snapshot）的任务板列表，
    ``primary_board`` 是代表该游戏的主任务板，``current_board`` 跟随当前分段
    （``tracks_current_board = False`` 的页面不跟踪当前任务板，保持单一主任务板）。
    """

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    tracks_current_board = True

    def __init__(self, page_name: str, tabs_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName(page_name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss(page_name))
        self._outer_layout = _BoardLayout(self)
        self._outer_layout.setContentsMargins(0, 0, 0, 0)
        self._outer_layout.setSpacing(10)
        self.tab_frame = QFrame()
        self.tab_frame.setObjectName(tabs_name)
        self.tab_bar = QHBoxLayout(self.tab_frame)
        self.tab_bar.setContentsMargins(0, 0, 0, 0)
        self.tab_bar.setSpacing(4)
        self.tabs = QButtonGroup(self)
        self.tabs.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        self.stack = QStackedWidget()
        self.panels: list[QWidget] = []
        self.primary_board = None
        self.current_board = None
        self._signal_forwarders: list = []

    def _forward_board_signal(self, widget: QWidget, name: str) -> None:
        """把面板信号转发为页级信号；兼容无参面板信号（如鸣潮每日页）。"""
        source = getattr(widget, name, None)
        target = getattr(self, name, None)
        if source is None or target is None:
            return

        def _emit(*_args, _widget=widget, _target=target):
            try:
                _target.emit(_widget)
            except TypeError:
                pass

        source.connect(_emit)
        self._signal_forwarders.append(_emit)

    def add_tab(self, label: str, widget: QWidget, *, board: bool = True) -> None:
        """追加一个页签与对应页面；``board=True`` 时登记为任务板并转发统一信号。"""
        index = len(self.tab_buttons)
        button = QPushButton(label)
        button.setObjectName("segment")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tabs.addButton(button, index)
        self.tab_buttons.append(button)
        self.tab_bar.addWidget(button)
        self.stack.addWidget(widget)
        if not board:
            return
        for name in ("run_requested", "stop_requested", "snapshot_requested"):
            self._forward_board_signal(widget, name)
        self.panels.append(widget)
        if self.tracks_current_board and self.current_board is None:
            self.current_board = widget

    def finish_tabs(self) -> None:
        """完成页签栏布局：默认选中第一段、连接切换信号并兜底主任务板。"""
        self.tab_bar.addStretch(1)
        self._outer_layout.addWidget(self.tab_frame)
        self._outer_layout.addWidget(self.stack, 1)
        if self.tab_buttons:
            self.tab_buttons[0].setChecked(True)
        self.tabs.idClicked.connect(self.show_tab)
        if self.primary_board is None and self.panels:
            self.primary_board = self.panels[0]

    def show_tab(self, index: int) -> None:
        if not (0 <= index < self.stack.count()):
            return
        self.stack.setCurrentIndex(index)
        if 0 <= index < len(self.tab_buttons):
            self.tab_buttons[index].setChecked(True)
        if self.tracks_current_board and 0 <= index < len(self.panels):
            self.current_board = self.panels[index]

    def current_index(self) -> int:
        return self.stack.currentIndex()


class GenericGamePage(SegmentedGamePage):
    """没有专属页面的游戏模块使用的通用分段页。

    按 ``TaskSpec.group`` 自动生成分段，默认打开「日常任务」；每个分段是一个
    ``TaskBoard``（任务卡片、实时预览、运行设置与日志）。没有分组信息时回退到
    单个任务列表。页面接口与 ``WwPage`` / ``NtePage`` / ``DnaPage`` 保持一致：
    ``panels`` / ``primary_board`` / ``current_board`` / ``show_tab`` /
    ``current_index`` / ``selected_keys`` 与转发到当前任务板的日志、状态方法。
    """

    def __init__(self, module, parent=None) -> None:
        self.module = module
        self.game_key = str(getattr(module, "key", "") or "")
        super().__init__(f"{self.game_key}Page", f"{self.game_key}Tabs", parent)

        specs = [spec for spec in module.task_specs() if spec.kind != "engine"]
        grouped: dict[str, list] = {}
        for spec in specs:
            grouped.setdefault(spec.group or "每日任务", []).append(spec)
        group_names = list(grouped)
        if "每日任务" in group_names:
            group_names.remove("每日任务")
            group_names.insert(0, "每日任务")
        if not group_names:
            group_names = ["每日任务"]
            grouped["每日任务"] = []

        profile = getattr(module, "profile", None)
        game_name = str(getattr(profile, "name", "") or self.game_key)
        self.group_boards: dict[str, TaskBoard] = {}
        group_labels = {"每日任务": "日常任务"}
        for group_name in group_names:
            board = TaskBoard(
                self.game_key,
                group_name,
                f"{game_name} · {group_name}",
                "",
                specs=tuple(grouped[group_name]),
            )
            self.group_boards[group_name] = board
            self.add_tab(group_labels.get(group_name, group_name), board)
        self.finish_tabs()
        self.primary_board = self.panels[0]
        self.settings_box = None
        self._setting_widgets: dict[str, QWidget] = {}
        schema = tuple(getattr(module, "settings_schema", lambda: ())() or ())
        if schema:
            self.settings_box = self._build_settings_box(schema)
            self._outer_layout.insertWidget(1, self.settings_box)

    # ------------------------------------------------------------ settings
    def _build_settings_box(self, schema) -> QGroupBox:
        """根据模块的 settings_schema() 自动生成设置表单，改动即保存。"""
        box = QGroupBox("模块设置")
        grid = QGridLayout(box)
        grid.setContentsMargins(14, 10, 14, 10)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        values: dict = {}
        loader = getattr(self.module, "load_settings", None)
        if callable(loader):
            try:
                values = dict(loader() or {})
            except Exception:  # noqa: BLE001 - a broken config falls back to defaults
                values = {}
        for row, field in enumerate(schema):
            kind = str(getattr(field, "kind", "bool") or "bool")
            default = getattr(field, "default", None)
            value = values.get(field.key, default)
            if kind == "bool":
                widget = QCheckBox()
                widget.setChecked(bool(value))
                widget.toggled.connect(self._save_settings)
            elif kind == "int":
                widget = QSpinBox()
                widget.setRange(-1_000_000_000, 1_000_000_000)
                if field.minimum is not None:
                    widget.setMinimum(int(field.minimum))
                if field.maximum is not None:
                    widget.setMaximum(int(field.maximum))
                if field.step:
                    widget.setSingleStep(int(field.step))
                widget.setValue(int(value if value is not None else 0))
                widget.valueChanged.connect(self._save_settings)
            elif kind == "float":
                widget = QDoubleSpinBox()
                widget.setDecimals(2)
                widget.setRange(-1_000_000_000.0, 1_000_000_000.0)
                if field.minimum is not None:
                    widget.setMinimum(float(field.minimum))
                if field.maximum is not None:
                    widget.setMaximum(float(field.maximum))
                if field.step:
                    widget.setSingleStep(float(field.step))
                widget.setValue(float(value if value is not None else 0.0))
                widget.valueChanged.connect(self._save_settings)
            elif kind == "choice":
                widget = QComboBox()
                for label, choice_value in getattr(field, "choices", ()) or ():
                    widget.addItem(str(label), str(choice_value))
                index = widget.findData(str(value))
                if index < 0 and widget.count():
                    index = 0
                if index >= 0:
                    widget.setCurrentIndex(index)
                widget.currentIndexChanged.connect(self._save_settings)
            else:
                widget = QLineEdit(str(value if value is not None else ""))
                widget.textChanged.connect(self._save_settings)
            self._setting_widgets[str(field.key)] = widget
            grid.addWidget(QLabel(str(getattr(field, "label", "") or field.key)), row, 0)
            grid.addWidget(widget, row, 1)
            hint_text = str(getattr(field, "hint", "") or "")
            if hint_text:
                hint = QLabel(hint_text)
                hint.setObjectName("hint")
                hint.setWordWrap(True)
                grid.addWidget(hint, row, 2)
        grid.setColumnStretch(1, 1)
        return box

    def settings_values(self) -> dict:
        """当前模块设置表单的取值（与 settings_schema 字段一一对应）。"""
        values: dict = {}
        for key, widget in self._setting_widgets.items():
            if isinstance(widget, QCheckBox):
                values[key] = widget.isChecked()
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                values[key] = widget.value()
            elif isinstance(widget, QComboBox):
                values[key] = widget.currentData()
            else:
                values[key] = widget.text()
        return values

    def _save_settings(self, *_args) -> None:
        if self.settings_box is None:
            return
        saver = getattr(self.module, "save_settings", None)
        if not callable(saver):
            return
        try:
            saver(self.settings_values())
        except Exception:  # noqa: BLE001 - settings form must never crash the UI
            pass

    def selected_keys(self) -> list[str]:
        return self.current_board.selected_keys()

    # ------------------------------------------------------- board forwarding
    def append_log(self, message: str) -> None:
        self.current_board.append_log(message)

    def set_status(self, message: str) -> None:
        self.current_board.set_status(message)

    def show_frame(self, frame: np.ndarray) -> None:
        self.current_board.show_frame(frame)

    def set_running(self, running: bool) -> None:
        for board in self.panels:
            board.set_running(bool(running))

    def refresh_task_statuses(self) -> None:
        for board in self.panels:
            board.refresh_task_statuses()

