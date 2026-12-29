"""蓝色星原（AP）· 周常任务分段（暂未接入周常任务）。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...ui_art import ScenicStrip, set_symbol
from ...ui_common import append_log_line


class ApWeeklyPage(QWidget):
    """周常任务暂未接入：保留分段页签与任务板接口。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)
    daily_requested = Signal()
    home_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "ap"
        self.last_frame = None
        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(False)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self.foreground_check.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addStretch(1)
        card = ScenicStrip()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(36, 44, 36, 44)
        card_layout.setSpacing(12)
        title = QLabel("暂未接入周常任务")
        title.setObjectName("editorTitle")
        card_layout.addWidget(title)
        hint = QLabel("委托、收菜和订单可在「日常任务」中配置。\n要管理种植或单独提交订单，请前往「家园」。")
        hint.setWordWrap(True)
        hint.setMaximumWidth(450)
        card_layout.addWidget(hint)
        card_layout.addSpacing(6)
        actions = QHBoxLayout()
        daily = QPushButton("日常任务")
        daily.setObjectName("start")
        set_symbol(daily, "calendar", color="#FFFFFF")
        daily.clicked.connect(self.daily_requested)
        actions.addWidget(daily)
        home = QPushButton("前往家园")
        home.setObjectName("ghost")
        home.clicked.connect(self.home_requested)
        actions.addWidget(home)
        actions.addStretch()
        card_layout.addLayout(actions)
        layout.addWidget(card)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        self.status_label.hide()
        layout.addWidget(self.status_label)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)
        self.log_view.setMaximumHeight(110)
        self.log_view.hide()
        layout.addWidget(self.log_view)
        layout.addStretch(2)
        self.start_button = QPushButton("运行任务")
        self.start_button.setEnabled(False)
        self.start_button.setVisible(False)
        self.stop_button = QPushButton("停止")
        self.stop_button.setEnabled(False)
        self.stop_button.setVisible(False)

    def selected_keys(self) -> list[str]:
        return []

    def append_log(self, message: str) -> None:
        self.log_view.show()
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setVisible(bool(message) and message != "空闲")
        self.status_label.setText(message)

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        return None

    def refresh_task_statuses(self) -> None:
        return None
