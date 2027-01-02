"""设置 · Windows 子会话面板（启用/连接/预览/登录密码/全局选项）。

各游戏是否使用子会话不在本面板：在「游戏库」页对应游戏卡片右下角的
「运行位置」下拉框里选择，选择立即生效并写入 ``config/child_session.json``。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import child_session
from ..child_session import win_api
from ..ui_theme import FAILED, TEXT_MUTED, set_themed_style


class ChildSessionPanel(QWidget):
    """Windows 子会话设置与状态面板。"""

    save_requested = Signal()

    def __init__(self, manager=None, parent=None) -> None:
        super().__init__(parent)
        self.manager = manager
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        status_group = QGroupBox("Windows 子会话")
        status_layout = QVBoxLayout(status_group)
        status_layout.setContentsMargins(16, 12, 16, 14)
        status_layout.setSpacing(6)
        hint = QLabel(
            "游戏和启动器在独立的 Windows 子会话中运行，主桌面仍可正常使用。"
            "需要 Windows 10/11 专业版或更高版本，首次启用需管理员权限，可能需要重启。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        status_layout.addWidget(hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.addWidget(QLabel("Windows 支持"), 0, 0)
        self.enabled_label = QLabel("检查中…")
        self.enabled_label.setWordWrap(True)
        grid.addWidget(self.enabled_label, 0, 1)
        self.enable_button = QPushButton("启用 Windows 子会话")
        self.enable_button.clicked.connect(self._on_enable)
        grid.addWidget(self.enable_button, 0, 2)
        grid.addWidget(QLabel("子会话状态"), 1, 0)
        self.session_label = QLabel("未连接")
        self.session_label.setWordWrap(True)
        grid.addWidget(self.session_label, 1, 1, 1, 2)
        grid.addWidget(QLabel("子会话运行器"), 2, 0)
        self.runner_label = QLabel("未启动（运行子会话游戏时自动启动）")
        self.runner_label.setWordWrap(True)
        grid.addWidget(self.runner_label, 2, 1, 1, 2)
        grid.addWidget(QLabel("登录密码"), 3, 0)
        self.password_state_label = QLabel("未保存（先尝试自动登录）")
        self.password_state_label.setWordWrap(True)
        grid.addWidget(self.password_state_label, 3, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        status_layout.addLayout(grid)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.connect_button = QPushButton("连接子会话并打开画面")
        self.connect_button.setObjectName("start")
        self.connect_button.setToolTip(
            "空闲时可连接并查看画面。运行期间请使用悬浮窗的「子会话监控」开关。"
        )
        self.connect_button.clicked.connect(self._on_connect_preview)
        actions.addWidget(self.connect_button)
        self.disconnect_button = QPushButton("关闭并注销子会话")
        self.disconnect_button.setObjectName("ghost")
        self.disconnect_button.clicked.connect(self._on_disconnect)
        actions.addWidget(self.disconnect_button)
        actions.addStretch(1)
        status_layout.addLayout(actions)
        self.status_label = QLabel("尚未检查子会话状态")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        status_layout.addWidget(self.status_label)
        layout.addWidget(status_group)

        games_group = QGroupBox("子会话选项")
        games_layout = QVBoxLayout(games_group)
        games_layout.setContentsMargins(16, 10, 16, 12)
        games_layout.setSpacing(6)
        settings = child_session.load_settings()
        games_hint = QLabel(
            "在「游戏库」中为每款游戏选择「主桌面」或「子会话」，选择后自动保存。"
            "以下选项适用于所有在子会话中运行的游戏。"
        )
        games_hint.setObjectName("hint")
        games_hint.setWordWrap(True)
        games_layout.addWidget(games_hint)
        self.elevate_check = QCheckBox(
            "以管理员身份运行子会话运行器（游戏需要管理员权限时保持开启）"
        )
        self.elevate_check.setChecked(bool(settings.get("elevate", True)))
        games_layout.addWidget(self.elevate_check)
        self.close_on_exit_check = QCheckBox(
            "退出 GardenPilot 时注销子会话并关闭其中的游戏"
        )
        self.close_on_exit_check.setChecked(bool(settings.get("close_on_exit", True)))
        games_layout.addWidget(self.close_on_exit_check)
        self.mute_audio_check = QCheckBox(
            "静音子会话（不在主桌面播放子会话里的游戏声音）"
        )
        self.mute_audio_check.setChecked(bool(settings.get("mute_audio", True)))
        self.mute_audio_check.setToolTip(
            "只在子会话连接期间静音 GardenPilot 里的子会话声音；主桌面上的游戏和其他程序不受影响。"
        )
        games_layout.addWidget(self.mute_audio_check)
        close_apps_row = QHBoxLayout()
        close_apps_row.setSpacing(10)
        close_apps_label = QLabel("在子会话中关闭")
        close_apps_row.addWidget(close_apps_label)
        self.close_apps_edit = QLineEdit()
        self.close_apps_edit.setAccessibleName("在子会话中关闭的程序")
        close_apps_label.setBuddy(self.close_apps_edit)
        self.close_apps_edit.setText(
            child_session.format_close_apps(settings.get("close_apps"))
        )
        self.close_apps_edit.setPlaceholderText("留空则不关闭任何程序")
        self.close_apps_edit.setClearButtonEnabled(True)
        self.close_apps_edit.setToolTip(
            "程序名用逗号分隔，不写 .exe 会自动补全；只在子会话里关闭，不影响主桌面。"
        )
        close_apps_row.addWidget(self.close_apps_edit, 1)
        games_layout.addLayout(close_apps_row)
        close_apps_hint = QLabel(
            "运行器在子会话内持续检查这些启动程序。用逗号分隔；留空则停止按名单清理。"
        )
        close_apps_hint.setObjectName("hint")
        close_apps_hint.setWordWrap(True)
        games_layout.addWidget(close_apps_hint)
        save_row = QHBoxLayout()
        save_row.setSpacing(10)
        self.save_button = QPushButton("保存子会话设置")
        self.save_button.setObjectName("start")
        self.save_button.clicked.connect(lambda: self.save_requested.emit())
        save_row.addWidget(self.save_button)
        save_row.addStretch(1)
        games_layout.addLayout(save_row)
        layout.addWidget(games_group)

        password_group = QGroupBox("子会话登录密码")
        password_layout = QVBoxLayout(password_group)
        password_layout.setContentsMargins(16, 10, 16, 12)
        password_layout.setSpacing(8)
        password_hint = QLabel(
            "自动登录失败时，可保存当前 Windows 账户密码（请勿填写 PIN），"
            "也可以连接子会话，取消「只读预览」后手动登录。"
        )
        password_hint.setObjectName("hint")
        password_hint.setWordWrap(True)
        password_layout.addWidget(password_hint)
        pwd_row = QHBoxLayout()
        pwd_row.setSpacing(8)
        try:
            user_name = win_api.sign_in_name()
        except Exception:  # noqa: BLE001
            user_name = ""
        self.user_label = QLabel(user_name or "当前 Windows 用户")
        self.user_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pwd_row.addWidget(self.user_label)
        self.password_edit = QLineEdit()
        self.password_edit.setAccessibleName("Windows 账户密码")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Windows 账户密码（不是 PIN）")
        pwd_row.addWidget(self.password_edit, 1)
        self.save_password_button = QPushButton("保存密码")
        self.save_password_button.clicked.connect(self._on_save_password)
        pwd_row.addWidget(self.save_password_button)
        self.forget_password_button = QPushButton("删除已存密码")
        self.forget_password_button.setObjectName("ghost")
        self.forget_password_button.clicked.connect(self._on_forget_password)
        pwd_row.addWidget(self.forget_password_button)
        password_layout.addLayout(pwd_row)
        layout.addWidget(password_group)
        layout.addStretch(1)

        if self.manager is not None:
            try:
                self.manager.status_changed.connect(
                    self._on_status_changed, Qt.ConnectionType.QueuedConnection
                )
            except Exception:  # noqa: BLE001
                pass
        self.refresh_status()

    # ------------------------------------------------------------ values
    def values(self) -> dict:
        return {
            "elevate": self.elevate_check.isChecked(),
            "close_on_exit": self.close_on_exit_check.isChecked(),
            "mute_audio": self.mute_audio_check.isChecked(),
            "close_apps": child_session.parse_close_apps(self.close_apps_edit.text()),
        }

    def apply_settings(self, settings: dict) -> None:
        if "elevate" in (settings or {}):
            self.elevate_check.setChecked(bool(settings["elevate"]))
        if "close_on_exit" in (settings or {}):
            self.close_on_exit_check.setChecked(bool(settings["close_on_exit"]))
        if "mute_audio" in (settings or {}):
            self.mute_audio_check.setChecked(bool(settings["mute_audio"]))
        if "close_apps" in (settings or {}):
            self.close_apps_edit.setText(
                child_session.format_close_apps(settings["close_apps"])
            )

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(str(message))
        set_themed_style(
            self.status_label, f"color: {FAILED[0]};" if error else f"color: {TEXT_MUTED};"
        )

    # ------------------------------------------------------------ status
    def refresh_status(self, snapshot: dict | None = None) -> None:
        if self.manager is None:
            self.enabled_label.setText("不可用")
            self.enable_button.setVisible(False)
            for control in (self.connect_button, self.disconnect_button, self.password_edit,
                            self.save_password_button, self.forget_password_button):
                control.setEnabled(False)
            self.set_status("子会话服务不可用，暂时无法连接或管理密码。", error=True)
            return
        try:
            snap = snapshot if snapshot is not None else self.manager.snapshot()
        except Exception:  # noqa: BLE001
            return
        self._render(snap)

    def _on_status_changed(self, snapshot: dict) -> None:
        self._render(snapshot)

    def _render(self, snap: dict) -> None:
        enabled = bool(snap.get("enabled"))
        admin = bool(snap.get("admin"))
        self.enabled_label.setText(
            "已启用" if enabled else "未启用（需要管理员身份启用一次，可能需要重启电脑）"
        )
        self.enable_button.setVisible(not enabled)
        self.enable_button.setEnabled(bool(admin))
        self.enable_button.setToolTip(
            "" if admin else "启用 Windows 子会话需要以管理员身份运行 GardenPilot。"
        )
        session_id = snap.get("session")
        if session_id is not None:
            state = snap.get("state") or "已连接"
            extra = "（画面预览已打开）" if snap.get("rdp_connected") else ""
            self.session_label.setText(f"子会话 #{session_id} · {state}{extra}")
        elif snap.get("connecting"):
            self.session_label.setText("正在连接子会话…")
        else:
            self.session_label.setText("未连接（运行子会话游戏时自动连接）")
        runner = snap.get("runner") or {}
        if snap.get("release_pending"):
            self.runner_label.setText("上一步结束待确认，暂不派发新任务")
        elif runner.get("pid"):
            role = "管理员" if runner.get("elevated") else "普通权限"
            self.runner_label.setText(
                f"运行中 · PID {runner['pid']} · 会话 #{runner.get('session', '?')} · {role}"
            )
        else:
            self.runner_label.setText("未启动（运行子会话游戏时自动启动）")
        if snap.get("has_saved_password"):
            self.password_state_label.setText(
                f"已保存：{snap.get('saved_user') or '当前 Windows 用户'}"
            )
        else:
            self.password_state_label.setText("未保存（先尝试自动登录）")
        self.forget_password_button.setEnabled(bool(snap.get("has_saved_password")))
        self.disconnect_button.setEnabled(session_id is not None or bool(snap.get("rdp_connected")))
        self.connect_button.setEnabled(enabled)
        error = str(snap.get("error") or "")
        if error:
            self.set_status(error, error=True)
        if self.manager is not None and hasattr(self.manager, "_update_preview_status"):
            try:
                self.manager._update_preview_status()  # noqa: SLF001
            except Exception:
                pass

    # ------------------------------------------------------------ actions
    @staticmethod
    def _error_text(exc: Exception) -> str:
        return f"子会话操作失败：{exc}"

    def _on_enable(self) -> None:
        if self.manager is None:
            self.set_status("子会话管理器不可用。", error=True)
            return
        try:
            ok, message = self.manager.enable_windows_child_sessions()
            self.set_status(message, error=not ok)
        except Exception as exc:  # noqa: BLE001
            self.set_status(self._error_text(exc), error=True)
        self.refresh_status()

    def _on_connect_preview(self) -> None:
        if self.manager is None:
            self.set_status("子会话管理器不可用。", error=True)
            return
        self.set_status("正在连接子会话并打开画面…")
        self.manager.connect_preview(show=True)
        self.refresh_status()

    def _on_disconnect(self) -> None:
        if self.manager is None:
            return
        self.manager.disconnect_session(logoff=True)
        self.set_status("已关闭并注销子会话。")
        self.refresh_status()

    def _on_save_password(self) -> None:
        if self.manager is None:
            self.set_status("子会话管理器不可用。", error=True)
            return
        ok, message = self.manager.save_password(self.password_edit.text())
        if ok:
            self.password_edit.clear()
        self.set_status(message, error=not ok)
        self.refresh_status()

    def _on_forget_password(self) -> None:
        if self.manager is None:
            return
        ok, message = self.manager.forget_password()
        self.set_status(message, error=not ok)
        self.refresh_status()
