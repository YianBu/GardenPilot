"""设置 · 通知面板（托盘通知与 Server酱 Max）。"""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..app_settings import AppSettings
from ..notifications import SERVERCHAN_DOC_URL, ServerChanSettings
from ..ui_theme import FAILED, TEXT_MUTED, set_themed_style


class NotificationPanel(QWidget):
    """托盘通知开关与 Server酱 Max 配置、保存和测试。"""

    save_requested = Signal()
    test_requested = Signal(object)

    def __init__(
        self,
        app_settings: AppSettings,
        serverchan_settings: ServerChanSettings,
        parent=None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        tray = QGroupBox("托盘通知")
        tray_layout = QVBoxLayout(tray)
        tray_layout.setContentsMargins(16, 12, 16, 14)
        tray_layout.setSpacing(8)
        self.notify_check = QCheckBox("任务结束后显示托盘通知")
        self.notify_check.setChecked(bool(app_settings.notify_on_finish))
        tray_layout.addWidget(self.notify_check)
        tray_hint = QLabel("任务或计划运行结束后，在系统托盘弹出结果通知。")
        tray_hint.setObjectName("hint")
        tray_hint.setWordWrap(True)
        tray_layout.addWidget(tray_hint)
        layout.addWidget(tray)

        serverchan = QGroupBox("Server酱 Max 通知")
        serverchan_layout = QGridLayout(serverchan)
        serverchan_layout.setContentsMargins(16, 12, 16, 14)
        serverchan_layout.setColumnStretch(1, 1)
        serverchan_layout.setHorizontalSpacing(12)
        serverchan_layout.setVerticalSpacing(14)
        self.serverchan_check = QCheckBox("启用 Server酱 Max 通知")
        self.serverchan_check.setChecked(bool(serverchan_settings.enabled))
        serverchan_layout.addWidget(self.serverchan_check, 0, 0, 1, 3)

        serverchan_layout.addWidget(QLabel("SendKey"), 1, 0)
        self.serverchan_url_edit = QLineEdit()
        self.serverchan_url_edit.setAccessibleName("Server酱 Max SendKey")
        self.serverchan_url_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.serverchan_url_edit.setText(serverchan_settings.api_url)
        self.serverchan_url_edit.setPlaceholderText(
            "scx-<uid>-<24位字符>（Server酱 Max SendKey）"
        )
        url_row = QHBoxLayout()
        url_row.setSpacing(8)
        url_row.addWidget(self.serverchan_url_edit, 1)
        self.serverchan_show_check = QCheckBox("显示")
        self.serverchan_show_check.toggled.connect(self._toggle_url)
        url_row.addWidget(self.serverchan_show_check)
        serverchan_layout.addLayout(url_row, 1, 1, 1, 2)

        serverchan_hint = QLabel(
            "在 Server酱 Max（max.ft07.com）控制台「Key 管理」或 App 的「Key」页"
            "复制 scx- 开头的 SendKey，直接粘贴即可，会自动使用你的专属推送地址。"
            "通知栏直接显示结果摘要，不用点进 App；完整内容在 SCMax App 内查看。"
            "旧版 Server酱³（sctp…）或 Server酱 Turbo（SCT…）的 SendKey / API URL 仍可使用。"
            "SendKey 只保存在本机 config/notifications.json。"
        )
        serverchan_hint.setObjectName("hint")
        serverchan_hint.setWordWrap(True)
        serverchan_layout.addWidget(serverchan_hint, 2, 0, 1, 3)

        self.serverchan_bypass_check = QCheckBox("发送时绕过系统代理")
        self.serverchan_bypass_check.setChecked(bool(serverchan_settings.bypass_proxy))
        serverchan_layout.addWidget(self.serverchan_bypass_check, 3, 0, 1, 3)

        serverchan_layout.addWidget(QLabel("通知时机"), 4, 0)
        self.serverchan_mode_combo = QComboBox()
        self.serverchan_mode_combo.setAccessibleName("通知时机")
        for label, value in (
            ("仅自动计划", "auto"),
            ("每次运行结束", "always"),
            ("仅失败或有问题", "failure"),
        ):
            self.serverchan_mode_combo.addItem(label, value)
        mode_index = self.serverchan_mode_combo.findData(serverchan_settings.notify_on)
        self.serverchan_mode_combo.setCurrentIndex(max(0, mode_index))
        serverchan_layout.addWidget(self.serverchan_mode_combo, 4, 1, 1, 2)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.serverchan_save_button = QPushButton("保存通知设置")
        self.serverchan_save_button.setObjectName("start")
        self.serverchan_save_button.clicked.connect(lambda: self.save_requested.emit())
        test_row.addWidget(self.serverchan_save_button)
        self.serverchan_test_button = QPushButton("发送测试")
        self.serverchan_test_button.setObjectName("ghost")
        self.serverchan_test_button.clicked.connect(
            lambda: self.test_requested.emit(self.serverchan_values())
        )
        test_row.addWidget(self.serverchan_test_button)
        self.serverchan_doc_button = QPushButton("Server酱使用文档")
        self.serverchan_doc_button.setObjectName("ghost")
        self.serverchan_doc_button.setToolTip(SERVERCHAN_DOC_URL)
        self.serverchan_doc_button.clicked.connect(
            lambda: self._open(SERVERCHAN_DOC_URL)
        )
        test_row.addWidget(self.serverchan_doc_button)
        self.status_label = QLabel("未发送")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        test_row.addWidget(self.status_label, 1)
        serverchan_layout.addLayout(test_row, 5, 0, 1, 3)
        layout.addWidget(serverchan)
        layout.addStretch(1)

    @staticmethod
    def _open(url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))

    def _toggle_url(self, shown: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        self.serverchan_url_edit.setEchoMode(mode)

    def serverchan_values(self) -> dict:
        return {
            "serverchan_enabled": self.serverchan_check.isChecked(),
            "serverchan_api_url": self.serverchan_url_edit.text().strip(),
            "serverchan_bypass_proxy": self.serverchan_bypass_check.isChecked(),
            "serverchan_notify_on": self.serverchan_mode_combo.currentData() or "auto",
        }

    def values(self) -> dict:
        values = {"notify_on_finish": self.notify_check.isChecked()}
        values.update(self.serverchan_values())
        return values

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        set_themed_style(self.status_label,
            f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )
