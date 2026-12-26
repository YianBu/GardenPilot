"""Windows 子会话（GardenPilot）· 子会话监控（画面预览）窗口。

日常任务在子会话里自动执行时不需要打开这个窗口；悬浮窗 RunHud 的「子会话监控」
开关或设置页「连接子会话并打开画面」都可以独立显示/隐藏它。默认只读——不把
宿主机的鼠标键盘传进子会话，取消勾选后可直接在画面里操作子会话。关闭窗口只是
隐藏画面，子会话和运行器继续工作。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .rdp import RdpView


class ChildSessionPreview(QWidget):
    disconnect_requested = Signal()
    view_only_changed = Signal(bool)
    visibility_changed = Signal(bool)

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Tool)
        self.setWindowTitle("GardenPilot · 子会话监控")
        self.resize(960, 620)
        self._closing_to_hide = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.status_label = QLabel("子会话未连接")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.view = RdpView(self)
        layout.addWidget(self.view, 1)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.view_only_check = QCheckBox("只读预览（不向子会话发送鼠标键盘）")
        self.view_only_check.setChecked(True)
        self.view_only_check.toggled.connect(self._on_view_only_toggled)
        bar.addWidget(self.view_only_check)
        bar.addStretch(1)
        self.disconnect_button = QPushButton("断开并注销子会话")
        self.disconnect_button.setObjectName("ghost")
        self.disconnect_button.clicked.connect(lambda: self.disconnect_requested.emit())
        bar.addWidget(self.disconnect_button)
        layout.addLayout(bar)

        hint = QLabel(
            "自动任务在子会话内运行，不需要打开本窗口。"
            "需要手动登录子会话时，请取消勾选「只读预览」，再在此画面中操作"
            "（Windows 账户密码，不是 PIN）。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _on_view_only_toggled(self, checked: bool) -> None:
        self.view.set_view_only(bool(checked))
        self.view_only_changed.emit(bool(checked))

    def apply_view_only(self, view_only: bool) -> None:
        self.view_only_check.blockSignals(True)
        self.view_only_check.setChecked(bool(view_only))
        self.view_only_check.blockSignals(False)
        self.view.set_view_only(bool(view_only))

    def set_status(self, text: str) -> None:
        self.status_label.setText(str(text or ""))

    def show_preview(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.view._sync_native_window()  # noqa: SLF001 - re-show native RDP window

    def hide_preview(self) -> None:
        # 只隐藏窗口，RDP 连接与子会话保持运行。
        super().hide()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def dispose(self) -> None:
        try:
            self.view.dispose()
        except Exception:
            pass
        self.close()
        self.deleteLater()
