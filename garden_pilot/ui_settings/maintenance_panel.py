"""设置 · 运行维护面板（环境自检与配置备份）。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class MaintenancePanel(QWidget):
    """运行环境诊断与配置备份恢复。"""

    diagnostics_requested = Signal()
    copy_diagnostics_requested = Signal()
    export_diagnostics_requested = Signal()
    backup_config_requested = Signal()
    restore_config_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMaximumWidth(820)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        diagnostics = QGroupBox("运行环境")
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(16, 12, 16, 14)
        diagnostics_layout.setSpacing(8)
        diagnostics_hint = QLabel(
            "检查管理员权限、游戏窗口、WGC/PrintWindow 截图、OCR、模板、快捷键、启动计划、"
            "磁盘空间和日志目录。诊断只读，不会启动游戏或任务。"
        )
        diagnostics_hint.setObjectName("hint")
        diagnostics_hint.setWordWrap(True)
        diagnostics_layout.addWidget(diagnostics_hint)
        diagnostics_buttons = QHBoxLayout()
        self.diagnose_button = QPushButton("检查环境")
        self.diagnose_button.setObjectName("start")
        self.diagnose_button.clicked.connect(lambda: self.diagnostics_requested.emit())
        diagnostics_buttons.addWidget(self.diagnose_button)
        copy_diagnostics = QPushButton("复制诊断")
        copy_diagnostics.setObjectName("ghost")
        copy_diagnostics.clicked.connect(
            lambda: self.copy_diagnostics_requested.emit()
        )
        diagnostics_buttons.addWidget(copy_diagnostics)
        export_diagnostics = QPushButton("导出诊断")
        export_diagnostics.setObjectName("ghost")
        export_diagnostics.clicked.connect(
            lambda: self.export_diagnostics_requested.emit()
        )
        diagnostics_buttons.addWidget(export_diagnostics)
        diagnostics_buttons.addStretch(1)
        diagnostics_layout.addLayout(diagnostics_buttons)
        self.diagnostics_view = QPlainTextEdit()
        self.diagnostics_view.setObjectName("log")
        self.diagnostics_view.setReadOnly(True)
        self.diagnostics_view.setMinimumHeight(180)
        self.diagnostics_view.setPlaceholderText(
            "点击「检查环境」后，这里会列出通过项、警告项和错误项。"
        )
        diagnostics_layout.addWidget(self.diagnostics_view)
        for action in (copy_diagnostics, export_diagnostics):
            action.setEnabled(False)
            self.diagnostics_view.textChanged.connect(
                lambda button=action: button.setEnabled(not self.diagnostics_view.document().isEmpty())
            )
        layout.addWidget(diagnostics)

        backup = QGroupBox("配置备份")
        backup_layout = QHBoxLayout(backup)
        backup_layout.setContentsMargins(16, 12, 16, 14)
        backup_layout.setSpacing(8)
        backup_hint = QLabel(
            "备份日常设置、游戏路径、快捷键、后台设置和计划。通知地址、登录凭据、截图和引擎缓存不导出。"
            "恢复前会自动生成一份当前配置备份。"
        )
        backup_hint.setObjectName("hint")
        backup_hint.setWordWrap(True)
        backup_layout.addWidget(backup_hint, 1)
        backup_button = QPushButton("备份配置")
        backup_button.clicked.connect(lambda: self.backup_config_requested.emit())
        backup_layout.addWidget(backup_button)
        restore_button = QPushButton("恢复配置")
        restore_button.setObjectName("ghost")
        restore_button.clicked.connect(lambda: self.restore_config_requested.emit())
        backup_layout.addWidget(restore_button)
        layout.addWidget(backup)
        layout.addStretch(1)

    def diagnostics_text(self) -> str:
        return self.diagnostics_view.toPlainText()

    def set_diagnostics(self, text: str) -> None:
        self.diagnostics_view.setPlainText(text)
