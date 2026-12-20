"""GardenPilot 共享 Qt 任务组件：任务卡片、任务面板与周常任务页。"""

from __future__ import annotations

import time

import numpy as np
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .run_reports import latest_task_result, open_report
from .tasks import TASK_SPECS
from .ui_theme import (
    ACCENT,
    SERIF_FONT,
    STOPPED,
    TEXT,
    TEXT_FAINT,
    badge_style,
    game_signal,
    outcome_colors,
    status_color as _theme_status_color,
)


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


def append_log_line(view: QPlainTextEdit, message: str) -> None:
    """Append one timestamped line, collapsing back-to-back repeats."""
    stamp = time.strftime("%H:%M:%S ")
    now = time.time()
    state = getattr(view, "_last_log_line", None)
    if state is not None and state[0] == message and now - state[1] <= 30:
        count = state[2] + 1
        view._last_log_line = (message, now, count)
        cursor = view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        cursor.removeSelectedText()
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
        self.report_button.setStyleSheet(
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
            self.result_badge.setVisible(False)
            self.report_button.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        text = labels.get(outcome, "今日已运行")
        self.result_badge.setText(text)
        self.result_badge.setStyleSheet(badge_style(outcome_colors(outcome)))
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
        self.status_dot.setStyleSheet(f"color: {TEXT_FAINT};")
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
        self.log_view = QPlainTextEdit()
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
        self.status_dot.setStyleSheet(f"color: {status_color(message)};")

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
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.clicked.connect(lambda: self.play_requested.emit(self.key))
        layout.addWidget(self.play)
        self.refresh_result()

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
            self.result_badge.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        label = labels.get(outcome, "今日已运行")
        self.result_badge.setText(label)
        self.result_badge.setStyleSheet(badge_style(outcome_colors(outcome)))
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
        for key, title, subtitle in self.TASKS:
            row = WeeklyTaskRow(key, title, subtitle)
            row.activated.connect(self.select_task)
            row.play_requested.connect(self._run_task)
            self.rows[key] = row
            left_layout.addWidget(row)
        left_layout.addStretch(1)
        layout.addWidget(left, 0, 0)

        right = QFrame()
        right.setObjectName("panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 18, 20, 16)
        right_layout.setSpacing(12)
        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.task_title = QLabel("")
        self.task_title.setStyleSheet(f"font-size: 19px; font-weight: 700; color: {TEXT};")
        titles.addWidget(self.task_title)
        self.task_subtitle = QLabel("")
        self.task_subtitle.setObjectName("hint")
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
        settings_bar.addWidget(settings_title)
        settings_bar.addStretch(1)
        self.reset_button = QPushButton("重置配置")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self._reset_current)
        settings_bar.addWidget(self.reset_button)
        right_layout.addLayout(settings_bar)

        self.stack = QStackedWidget()
        for key, _title, _subtitle in self.TASKS:
            self.stack.addWidget(self._build_settings_page(key))
        right_layout.addWidget(self.stack, 1)

        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        right_layout.addWidget(self.status_label)
        layout.addWidget(right, 0, 1)

        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(100)
        self.log_view.setMaximumHeight(140)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group, 1, 0, 1, 2)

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
        self.status_label.setStyleSheet(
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
    """倾斜的园圃印章：一枚代表一个游戏的今日每日任务收获。"""

    STATES = {
        "done": ("已领", "#F1F7EE", "#2F7D5B", "#1F5C40"),
        "running": ("执行中", "#FBF1DC", "#D97706", "#B45309"),
        "failed": ("未成", "#FBEAE8", "#9F1C1C", "#9F1C1C"),
        "stopped": ("已停", "#FBF0DA", "#C08A45", "#92400E"),
        "pending": ("待园", "#FBF9F3", "#C5BEA9", "#9B9585"),
    }

    def __init__(self, game_key: str, title: str, angle: float = 0.0, parent=None) -> None:
        super().__init__(parent)
        self._game_key = game_key
        self._title = title
        self._angle = float(angle)
        self._state = "pending"
        self.setFixedSize(98, 74)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_state("pending")

    def set_state(self, state: str, detail: str = "") -> None:
        if state not in self.STATES:
            state = "pending"
        self._state = state
        label = self.STATES[state][0]
        self.setToolTip(detail or f"{self._title}：{label}。")
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        label, fill, border, ink = self.STATES[self._state]
        w, h = 86.0, 64.0
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.rotate(self._angle)
        rect = QRectF(-w / 2.0, -h / 2.0, w, h)
        painter.setBrush(QColor(fill))
        pen = QPen(QColor(border))
        if self._state == "pending":
            pen.setWidthF(1.6)
            pen.setStyle(Qt.PenStyle.DashLine)
        else:
            pen.setWidthF(2.0)
        painter.setPen(pen)
        painter.drawRoundedRect(rect, 11.0, 11.0)

        title_font = QFont(SERIF_FONT)
        title_font.setPixelSize(15)
        title_font.setBold(True)
        painter.setFont(title_font)
        metrics = QFontMetrics(title_font)
        text_w = metrics.horizontalAdvance(self._title)
        dot = 6.0
        gap = 5.0
        start_x = -(text_w + dot + gap) / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(game_signal(self._game_key)))
        painter.drawEllipse(QRectF(start_x, -14.0, dot, dot))
        painter.setPen(QColor(ink))
        painter.drawText(
            QRectF(start_x + dot + gap, -24.0, text_w + 8.0, 22.0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self._title,
        )

        state_font = QFont("Microsoft YaHei UI")
        state_font.setPixelSize(11)
        state_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(state_font)
        painter.setPen(QColor(ink))
        painter.drawText(
            QRectF(-w / 2.0, 6.0, w, 18.0),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            label,
        )


class HarvestCard(QFrame):
    """计划页顶部的「今日收获」卡：三枚每日任务印章。"""

    GAMES = (
        ("wuthering", "鸣潮", "daily", -4.0),
        ("nte", "异环", "nte_routine", 2.5),
        ("dna", "二重螺旋", "dna_daily", -2.0),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("harvestCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 16, 12)
        layout.setSpacing(14)

        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = QLabel("今日收获")
        title.setObjectName("harvestTitle")
        heading.addWidget(title)
        self.meta_label = QLabel("今日尚未盖章。")
        self.meta_label.setObjectName("harvestMeta")
        heading.addWidget(self.meta_label)
        hint = QLabel("每日任务完成后在这里盖章。")
        hint.setObjectName("harvestHint")
        heading.addWidget(hint)
        heading.addStretch(1)
        layout.addLayout(heading)

        stamps = QHBoxLayout()
        stamps.setSpacing(2)
        self.stamps: dict[str, HarvestStamp] = {}
        for game_key, game_title, task_key, angle in self.GAMES:
            stamp = HarvestStamp(game_key, game_title, angle)
            self.stamps[task_key] = stamp
            stamps.addWidget(stamp)
        layout.addLayout(stamps)
        layout.addStretch(1)

    def set_harvest(self, states: dict, summary: str) -> None:
        for task_key, stamp in self.stamps.items():
            state, detail = states.get(task_key, ("pending", ""))
            stamp.set_state(state, detail)
        self.meta_label.setText(summary)

