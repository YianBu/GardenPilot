"""蓝色星原（AP）· 周常任务分段（暂未接入周常任务）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import append_log_line


class ApWeeklyPage(QWidget):
    """周常任务暂未接入：保留分段页签与任务板接口。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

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
        card = QFrame()
        card.setObjectName("daCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(20, 18, 20, 18)
        card_layout.setSpacing(8)
        title = QLabel("暂未接入周常任务")
        title.setObjectName("sectionTitle")
        card_layout.addWidget(title)
        hint = QLabel("委托、收菜与家园订单可在「日常任务」中配置。更多家园操作请打开「家园」。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card_layout.addWidget(hint)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        self.status_label.hide()
        card_layout.addWidget(self.status_label)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)
        self.log_view.setMaximumHeight(110)
        self.log_view.hide()
        card_layout.addWidget(self.log_view)
        layout.addWidget(card)
        layout.addStretch(1)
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
