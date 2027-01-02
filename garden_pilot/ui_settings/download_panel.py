"""设置 · GardenPilot 下载连接方式。"""

from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from .. import updates
from ..settings_io import SettingsError
from ..ui_theme import FAILED, TEXT_MUTED, set_themed_style


class DownloadPanel(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox("下载连接")
        layout = QVBoxLayout(group)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)

        hint = QLabel("用于检查更新、下载更新包、游戏包和可选译文。游戏登录使用客户端自己的网络设置。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.mode_combo = QComboBox()
        self.mode_combo.setAccessibleName("下载连接方式")
        self.mode_combo.addItem("跟随系统代理", updates.PROXY_SYSTEM)
        self.mode_combo.addItem("直连", updates.PROXY_DIRECT)
        self.mode_combo.addItem("指定代理", updates.PROXY_CUSTOM)
        self.address_edit = QLineEdit()
        self.address_edit.setAccessibleName("下载代理地址")
        self.address_edit.setPlaceholderText("http://主机:端口")
        form.addRow("连接方式", self.mode_combo)
        form.addRow("代理地址", self.address_edit)
        layout.addLayout(form)

        actions = QHBoxLayout()
        self.save_button = QPushButton("保存下载设置")
        self.save_button.setObjectName("start")
        self.save_button.clicked.connect(self._save)
        actions.addWidget(self.save_button)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)

        mode, self._saved_address = updates.load_download_proxy()
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(mode))
        self.address_edit.setText(self._saved_address)
        self.mode_combo.currentIndexChanged.connect(self._update_address)
        self._update_address()
        outer.addWidget(group)
        outer.addStretch(1)

    def _update_address(self) -> None:
        self.address_edit.setEnabled(self.mode_combo.currentData() == updates.PROXY_CUSTOM)

    def _save(self) -> None:
        mode = self.mode_combo.currentData()
        address = self.address_edit.text() if mode == updates.PROXY_CUSTOM else self._saved_address
        try:
            _, self._saved_address = updates.save_download_proxy(mode, address)
        except (OSError, SettingsError, updates.UpdateError) as exc:
            self.status_label.setText(f"保存下载设置失败：{exc}")
            set_themed_style(self.status_label, f"color: {FAILED[0]};")
        else:
            self.address_edit.setText(self._saved_address)
            self.status_label.setText("已保存。下次检查更新或下载时生效。")
            set_themed_style(self.status_label, f"color: {TEXT_MUTED};")
        self.status_label.show()
