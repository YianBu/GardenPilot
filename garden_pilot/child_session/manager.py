"""Windows 子会话（GardenPilot）· 宿主机侧的子会话管理器。

职责（对应脚本管理器的子会话管理）：
- 检查/启用 Windows 子会话，保存回环 RDP 登录凭据；
- 通过托管的本地回环 RDP 控件（``ConnectToChildSession``）登录并创建子会话；
- 把 GardenPilot 子会话运行器直接启动进子会话（令牌 / 一次性 SYSTEM 任务 / UAC 助手）；
- 向运行器派发步骤（run_worker / run_engine / launch / close_session），转发日志与停止；
- 退出或手动关闭时停止运行器、断开预览并注销子会话。
"""

from __future__ import annotations

import logging
import os
import threading
import time

from PySide6.QtCore import QEventLoop, QObject, Qt, QThread, QTimer, Signal, Slot

from . import audio, config, credentials, host, launcher, protocol, win_api
from .client import RunnerClient

logger = logging.getLogger(__name__)


def _logon_error_text(reason: int, saved_password: bool) -> str:
    base = f"子会话自动登录失败（代码 {reason}）"
    if saved_password:
        return base + "，已保存的 Windows 密码可能已失效，请先在「设置 → 子会话」忘记密码后重新保存。"
    return (
        base
        + "。请在「设置 → 子会话」填写 Windows 账户密码（不是 PIN），"
        "或打开子会话画面手动登录后再运行。"
    )


_COMMAND_LABELS = {
    "run_worker": "任务步骤",
    "run_engine": "每日引擎",
    "launch": "启动游戏",
    "close_session": "关闭游戏",
}


class ChildSessionManager(QObject):
    """子会话连接、运行器与预览窗口的宿主机管理器（活在主界面线程）。"""

    status_changed = Signal(dict)
    _gui_call = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._gui_call.connect(self._run_gui_call, Qt.ConnectionType.QueuedConnection)
        self._preview = None
        self._connecting = False
        self._connected = False
        self._last_error = ""
        self._used_saved = False
        self._pending_show = False
        self._startup_guard = None
        self._poll_timer: QTimer | None = None
        self._poll_deadline = 0.0
        self._runner_info: dict = {}
        self._busy = False
        self._active_command = ""
        self._ensure_lock = threading.RLock()
        self._client = RunnerClient()
        self._intentional_disconnect = False
        self._launching_runner = False
        self._shutdown_done = False
        self._cancel_gui_calls = False
        self._cancel_epoch = object()
        self._audio_timer: QTimer | None = None
        self._audio_mute_applied = False

    # ------------------------------------------------------------ GUI 线程调度
    def _is_gui_thread(self) -> bool:
        return QThread.currentThread() == self.thread()

    def cancel_pending(self) -> None:
        """退出/强制停止时取消仍在等待界面线程的子会话调用。"""
        self._cancel_gui_calls = True
        self._cancel_epoch = object()
        self.stop_active()

    def _call_gui(self, fn, timeout: float = 30.0, *, cancelled=None):
        abandoned = threading.Event()

        def stopping():
            return self._cancel_gui_calls or abandoned.is_set() or (cancelled and cancelled())

        if self._is_gui_thread():
            if stopping():
                raise TimeoutError("子会话正在关闭")
            return fn()
        result: dict = {}
        done = threading.Event()

        def wrapper() -> None:
            if stopping():
                done.set()
                return
            try:
                result["value"] = fn()
            except Exception as exc:  # noqa: BLE001 - passed back to caller
                result["error"] = exc
            finally:
                done.set()

        self._gui_call.emit(wrapper)
        deadline = time.monotonic() + max(0.1, float(timeout))
        while not done.wait(0.1):
            if stopping():
                raise TimeoutError("子会话正在关闭")
            if time.monotonic() > deadline:
                abandoned.set()
                raise TimeoutError("等待界面线程处理子会话请求超时")
        if "error" in result:
            raise result["error"]
        return result.get("value")

    @Slot(object)
    def _run_gui_call(self, fn) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001
            logger.exception("child session GUI call failed")

    # ------------------------------------------------------------ 界面/预览
    def _ensure_ui_gui(self) -> None:
        if self._preview is not None:
            return
        from .view import ChildSessionPreview

        preview = ChildSessionPreview()
        settings = config.load_settings()
        preview.apply_view_only(bool(settings.get("view_only", True)))
        preview.view_only_changed.connect(self._on_view_only_changed)
        preview.visibility_changed.connect(self._on_preview_visibility_changed)
        preview.disconnect_requested.connect(lambda: self.disconnect_session(logoff=True))
        preview.view.connected.connect(self._on_view_connected)
        preview.view.login_complete.connect(self._on_view_login_complete)
        preview.view.disconnected.connect(self._on_view_disconnected)
        preview.view.logon_error.connect(self._on_view_logon_error)
        self._preview = preview
        self._start_audio_timer()

    # ------------------------------------------------------------ 子会话静音
    def _rdp_audio_active(self) -> bool:
        preview = self._preview
        view = getattr(preview, "view", None) if preview is not None else None
        return bool(getattr(view, "session_active", False))

    def _desired_audio_mute(self) -> bool:
        if not self._rdp_audio_active():
            return False
        try:
            return bool(config.load_settings().get("mute_audio", True))
        except Exception:  # noqa: BLE001 - 读取失败时保持默认静音
            return True

    def _sync_audio_mute(self) -> None:
        """静音或恢复本进程的音频会话（子会话声音由本进程里的 RDP 控件播放）。"""
        wanted = self._desired_audio_mute()
        if not wanted and not self._audio_mute_applied:
            return
        try:
            audio.set_process_muted(wanted)
        except Exception:  # noqa: BLE001 - 静音失败不影响子会话运行
            logger.debug("子会话静音设置失败", exc_info=True)
        self._audio_mute_applied = wanted

    def _start_audio_timer(self) -> None:
        # Windows 可能重建音频会话并恢复上一次的静音状态，连接期间需反复核对。
        if self._audio_timer is None:
            self._audio_timer = QTimer(self)
            self._audio_timer.setInterval(700)
            self._audio_timer.timeout.connect(self._sync_audio_mute)
        if not self._audio_timer.isActive():
            self._audio_timer.start()

    def _on_preview_visibility_changed(self, visible: bool) -> None:
        # 监控窗口显示/隐藏（含点窗口关闭按钮）时同步给页头与悬浮窗开关。
        self._emit_status()

    def _on_view_only_changed(self, value: bool) -> None:
        try:
            config.save_settings({"view_only": bool(value)})
        except (OSError, ValueError) as exc:
            self._last_error = f"无法保存预览设置：{exc}"
            if self._preview is not None:
                self._preview.apply_view_only(True)
            logger.warning(self._last_error)
        self._emit_status()

    def _install_startup_guard(self) -> None:
        """子会话登录期间临时抑制 Run 启动项，避免在子会话里拉起整套开机启动软件。"""
        self._release_startup_guard()
        try:
            self._startup_guard = host.StartupAppsLogonGuard(timeout=20.0)
        except Exception:
            self._startup_guard = None

    def _release_startup_guard(self) -> None:
        guard = self._startup_guard
        self._startup_guard = None
        if guard is not None:
            try:
                guard.restore()
            except Exception:
                pass

    def _status_text(self) -> str:
        parts: list[str] = []
        sid = win_api.child_session_id()
        if not win_api.is_enabled():
            parts.append("Windows 子会话未启用")
        if sid is not None:
            state = win_api.session_state(sid)
            parts.append(f"子会话 #{sid} 已连接" + (f"（{state}）" if state else ""))
        elif self._connecting:
            parts.append("正在连接子会话…")
        else:
            parts.append("子会话未连接")
        if self._runner_info.get("pid"):
            role = "管理员" if self._runner_info.get("elevated") else "普通权限"
            parts.append(f"运行器 PID {self._runner_info['pid']}（{role}）")
        if self._client.release_pending:
            parts.append("上一步结束待确认，暂不派发新任务")
        elif self._busy and self._active_command:
            label = _COMMAND_LABELS.get(self._active_command, self._active_command)
            parts.append(f"正在执行：{label}")
        if self._last_error:
            parts.append(self._last_error)
        return " · ".join(parts)

    def _update_preview_status(self, text: str | None = None) -> None:
        if self._preview is None:
            return
        self._preview.set_status(self._status_text() if text is None else text)

    def _on_view_connected(self) -> None:
        self._sync_audio_mute()
        self._emit_status()

    def _on_view_login_complete(self) -> None:
        self._sync_audio_mute()
        self._emit_status()

    def _on_view_disconnected(self, reason: int) -> None:
        was_connecting = self._connecting
        self._connecting = False
        if self._poll_timer is not None:
            self._poll_timer.stop()
        self._connected = False
        self._runner_info = {}
        if not self._intentional_disconnect:
            if was_connecting and win_api.child_session_id() is None:
                self._last_error = _logon_error_text(reason, self._used_saved)
            elif win_api.child_session_id() is None:
                self._last_error = f"子会话连接已断开（原因 {reason}）。"
        self._release_startup_guard()
        self._intentional_disconnect = False
        self._sync_audio_mute()
        self._update_preview_status()
        self._emit_status()

    def _on_view_logon_error(self, code: int) -> None:
        logger.warning("child session logon error code=%s", code)
        if self._connecting and win_api.child_session_id() is None:
            self._last_error = _logon_error_text(code, self._used_saved)
            self._update_preview_status()

    # ------------------------------------------------------------ 同步连接（UI 线程）
    def _gui_sync_connect(self, timeout: float = 45.0, cancelled=None) -> tuple[bool, str]:
        self._ensure_ui_gui()
        if self._cancel_gui_calls:
            return False, "子会话正在关闭"
        if not win_api.is_enabled():
            return False, "Windows 子会话未启用：请在「设置 → 子会话」以管理员身份启用一次（如未生效请重启电脑）。"
        if win_api.child_session_id() is not None:
            self._connected = True
            return True, ""
        view = self._preview.view
        saved = credentials.load_for_connect()
        self._used_saved = saved is not None
        self._intentional_disconnect = False
        host.sync_runner_config()
        self._install_startup_guard()
        try:
            view.connect_session(
                config.DEFAULT_RESOLUTION[0],
                config.DEFAULT_RESOLUTION[1],
                *(saved if saved else (None, None)),
            )
        except Exception as exc:  # noqa: BLE001
            self._release_startup_guard()
            return False, f"无法连接子会话远程桌面：{exc}"
        self._sync_audio_mute()
        loop = QEventLoop(self)
        state = {"error": ""}
        timer = QTimer(self)
        timer.setSingleShot(True)
        poll = QTimer(self)
        poll.setInterval(150)

        def fail(message: str) -> None:
            if not state["error"]:
                state["error"] = message
            loop.quit()

        def on_timeout() -> None:
            fail("连接子会话超时，请确认本机允许远程桌面连接并已启用 Windows 子会话。")

        def on_poll() -> None:
            if self._cancel_gui_calls or (cancelled and cancelled()):
                fail("已取消子会话连接")
                return
            if win_api.child_session_id() is not None:
                loop.quit()

        def on_disconnected(reason: int) -> None:
            if win_api.child_session_id() is None and not self._intentional_disconnect:
                fail(_logon_error_text(reason, saved is not None))

        def on_logon(code: int) -> None:
            logger.warning("child session logon error during connect code=%s", code)

        timer.timeout.connect(on_timeout)
        poll.timeout.connect(on_poll)
        view.disconnected.connect(on_disconnected)
        view.logon_error.connect(on_logon)
        timer.start(int(max(5.0, float(timeout)) * 1000))
        poll.start()
        try:
            loop.exec()
        finally:
            timer.stop()
            poll.stop()
            for signal, slot in ((view.disconnected, on_disconnected), (view.logon_error, on_logon)):
                try:
                    signal.disconnect(slot)
                except Exception:
                    pass
        if win_api.child_session_id() is not None:
            self._connected = True
            self._last_error = ""
            self._release_startup_guard()
            self._emit_status()
            return True, ""
        self._connected = False
        self._release_startup_guard()
        error = state["error"] or "连接子会话失败"
        self._last_error = error
        self._update_preview_status()
        self._emit_status()
        return False, error

    # ------------------------------------------------------------ 运行器
    def _ping_runner(self, timeout: float = 1.0) -> bool:
        reply = self._client.ping(timeout=timeout)
        if (reply and reply.get("session") is not None
                and reply["session"] == win_api.child_session_id()
                and win_api.session_state(reply["session"]) == "Active"):
            self._runner_info = {
                "pid": reply.get("pid"),
                "session": reply.get("session"),
                "elevated": bool(reply.get("elevated")),
                "version": reply.get("version"),
                "build": reply.get("build"),
                "busy": bool(reply.get("busy")),
            }
            return True
        self._runner_info = {}
        return False

    def _launch_runner_and_wait(self, session_id: int, elevate, on_log=None, cancelled=None) -> tuple[bool, str]:
        if self._ping_runner():
            return True, ""
        # WTSGetChildSessionId 早于登录完成。只在后台线程等桌面，不能阻塞 RDP 控件。
        deadline = time.monotonic() + 30.0
        waiting = False
        while True:
            if cancelled and cancelled():
                return False, "已取消子会话启动"
            if win_api.child_session_id() != session_id:
                return False, "子会话已断开或切换，已取消启动"
            if win_api.session_user_sid(session_id) is not None and launcher.desktop_process_ids(session_id):
                break
            if time.monotonic() >= deadline:
                return False, "等待子会话用户登录和桌面就绪超时，未启动运行器"
            if not waiting and on_log:
                on_log("子会话：正在等待 Windows 用户登录和桌面就绪…")
            waiting = True
            time.sleep(0.4)
        if waiting and self._ping_runner():
            return True, ""
        if elevate is None:
            elevate = bool(config.load_settings().get("elevate", True))
        host.sync_runner_config()
        if cancelled and cancelled():
            return False, "已取消子会话启动"
        ok, msg = launcher.launch_runner_in_session(int(session_id), host.project_dir(), elevate=bool(elevate))
        if on_log is not None and msg:
            on_log("子会话：" + msg)
        if not ok:
            return False, f"无法在子会话中启动运行器：{msg}"
        deadline = time.monotonic() + 75.0
        last_note = 0.0
        while time.monotonic() < deadline:
            if cancelled and cancelled():
                return False, "已取消等待子会话运行器"
            if win_api.child_session_id() != session_id:
                return False, "子会话已断开或切换，已取消等待运行器"
            if self._ping_runner(timeout=1.5):
                return True, ""
            now = time.monotonic()
            if on_log is not None and now - last_note >= 10.0:
                on_log("子会话：正在等待子会话运行器就绪…")
                last_note = now
            time.sleep(0.5)
        return False, "等待子会话运行器就绪超时，请在「设置 → 子会话」打开子会话画面查看状态。"

    def ensure_ready(self, on_log=None, elevate=None, connect_timeout: float = 45.0, *, cancelled=None) -> tuple[bool, str]:
        """确保子会话已登录且运行器可达（可在任意线程调用）。"""
        if os.environ.get("GARDENPILOT_CHILD_RUNNER") == "1":
            return True, ""
        if not win_api.is_enabled():
            return False, "Windows 子会话未启用（请在「设置 → 子会话」以管理员身份启用一次）。"
        deadline = time.monotonic() + 90
        while not self._ensure_lock.acquire(timeout=0.1):
            if cancelled and cancelled():
                return False, "已取消等待子会话"
            if time.monotonic() >= deadline:
                return False, "等待子会话就绪锁超时"
        try:
            if cancelled and cancelled():
                return False, "已取消等待子会话"
            self._cancel_gui_calls = False
            self._shutdown_done = False
            if self._ping_runner():
                return True, ""
            session_id = win_api.child_session_id()
            if session_id is None:
                try:
                    ok, err = self._call_gui(
                        lambda: self._gui_sync_connect(connect_timeout, cancelled),
                        connect_timeout + 25, cancelled=cancelled,
                    )
                except Exception as exc:  # noqa: BLE001
                    return False, f"连接子会话失败：{exc}"
                if not ok:
                    if on_log is not None:
                        on_log("子会话：" + str(err))
                    return False, str(err)
                session_id = win_api.child_session_id()
            if session_id is None:
                return False, "子会话未登录"
            return self._launch_runner_and_wait(int(session_id), elevate, on_log=on_log, cancelled=cancelled)
        finally:
            self._ensure_lock.release()

    def prepare_plan(self, on_ready, on_log, cancelled) -> None:
        """连接与握手不占用界面线程，结果按顺序交回计划所在的 Qt 线程。"""
        epoch = self._cancel_epoch

        def stopping():
            return epoch is not self._cancel_epoch or cancelled()

        def log(message):
            self._gui_call.emit(lambda: on_log(message))

        def work():
            try:
                ok, err = self.ensure_ready(on_log=log, cancelled=stopping)
                info = self._runner_info
                if ok and info.get("busy"):
                    ok, err = False, "子会话仍有任务运行，未启动新计划"
                if ok and info.get("build") != protocol.BUILD_ID:
                    ok, err = False, "子会话运行器版本与主程序不一致，请在当前任务结束后重新连接子会话"
            except Exception as exc:
                ok, err = False, str(exc)

            def deliver():
                if cancelled():
                    return
                if stopping():
                    on_ready(False, "已取消子会话连接")
                elif ok and (info["session"] != win_api.child_session_id()
                             or win_api.session_state(info["session"]) != "Active"):
                    on_ready(False, "子会话已断开或切换，未启动计划")
                else:
                    on_ready(ok, err)

            if not cancelled():
                self._gui_call.emit(deliver)

        threading.Thread(target=work, name="PlanChildSession", daemon=True).start()

    def runner_connected(self) -> bool:
        return self._ping_runner(timeout=0.8)

    def run_step(
        self,
        command: str,
        params: dict | None = None,
        *,
        on_log=None,
        on_status=None,
        on_task=None,
        on_failed=None,
        stop_requested=None,
        elevate=None,
        location=None,
        on_frame=None,
    ) -> dict:
        """确保子会话就绪后把步骤交给子会话运行器执行，阻塞直到结束。"""
        if os.environ.get("GARDENPILOT_CHILD_RUNNER") == "1":
            return {"ok": False, "error": "已在子会话中运行", "stopped": False, "results": [], "failures": []}
        from .client import command_failure

        # 下一次连接会清除界面取消标志。旧批次的等待者仍须保持取消。
        epoch = self._cancel_epoch

        def cancelled():
            return epoch is not self._cancel_epoch or bool(stop_requested and stop_requested())

        if cancelled():
            return command_failure(stopped=True)
        try:
            if location is not None and location.identity is not None:
                ok = self._ping_runner()
                err = "" if ok else "已绑定的子会话运行器断开，已阻止派发"
            else:
                ok, err = self.ensure_ready(on_log=on_log, elevate=elevate, cancelled=cancelled)
            if cancelled():
                return command_failure(stopped=True)
            if not ok:
                self._last_error = err
                self._emit_status()
                return command_failure(err)
            if location is not None:
                session = win_api.child_session_id()
                info = self._runner_info
                if session is None or info.get("session") != session:
                    return command_failure("无法确认子会话身份，已阻止派发")
                location.bind(info)
        except Exception as exc:
            return command_failure(f"子会话准备失败：{exc}")

        def active_changed(current):
            self._busy = bool(current)
            self._active_command = current
            if current:
                self._last_error = ""
            self._gui_call.emit(self._update_preview_status)
            self._emit_status()

        try:
            result = self._client.run_command(
                command,
                dict(params or {}),
                on_log=on_log,
                on_status=on_status,
                on_task=on_task,
                on_failed=on_failed,
                stop_requested=cancelled,
                location=location,
                on_frame=on_frame,
                on_active=active_changed,
            )
        except Exception as exc:  # noqa: BLE001
            result = {
                "ok": False,
                "error": f"子会话执行失败：{exc}",
                "stopped": False,
                "results": [],
                "failures": [],
            }
        # 运行器正常回包时，游戏失败明细只交给任务日志和报告，不能常驻连接状态栏。
        completed = result.get("event") == "finished" or result.get("finished")
        if result.get("error") and not completed:
            self._last_error = str(result["error"])
            self._gui_call.emit(self._update_preview_status)
            self._emit_status()
        return result

    def stop_active(self) -> None:
        self._client.stop_active()

    # ------------------------------------------------------------ 界面操作
    def connect_preview(self, show: bool = True, password: str | None = None) -> None:
        """在界面线程连接子会话；需要时显示预览窗口（菜单/按钮/自动流程调用）。"""
        if not self._is_gui_thread():
            try:
                self._call_gui(lambda: self.connect_preview(show=show, password=password), 10)
            except Exception:
                pass
            return
        self._ensure_ui_gui()
        self._cancel_gui_calls = False
        self._shutdown_done = False
        if password:
            ok, message = self.save_password(password)
            if not ok:
                self._last_error = message
                self._update_preview_status()
                self._emit_status()
                return
        if not win_api.is_enabled():
            self._last_error = "Windows 子会话未启用：请先以管理员身份点击「启用 Windows 子会话」。"
            self._update_preview_status()
            self._emit_status()
            return
        if win_api.child_session_id() is not None and self._connected:
            if show:
                self._preview.show_preview()
            if not self._ping_runner():
                self._launch_runner_async()
            self._update_preview_status()
            self._emit_status()
            return
        saved = credentials.load_for_connect()
        self._used_saved = saved is not None
        host.sync_runner_config()
        self._intentional_disconnect = False
        self._pending_show = bool(show)
        self._last_error = ""
        self._install_startup_guard()
        try:
            self._preview.view.connect_session(
                config.DEFAULT_RESOLUTION[0],
                config.DEFAULT_RESOLUTION[1],
                *(saved if saved else (None, None)),
            )
        except Exception as exc:  # noqa: BLE001
            self._release_startup_guard()
            self._last_error = f"无法连接子会话：{exc}"
            self._update_preview_status()
            self._emit_status()
            return
        self._sync_audio_mute()
        self._connecting = True
        self._poll_deadline = time.monotonic() + 60.0
        if self._poll_timer is None:
            self._poll_timer = QTimer(self)
            self._poll_timer.setInterval(150)
            self._poll_timer.timeout.connect(self._poll_connect)
        self._poll_timer.start()
        self._update_preview_status("正在连接子会话…")
        self._emit_status()

    @Slot()
    def _poll_connect(self) -> None:
        if not self._connecting:
            return
        if win_api.child_session_id() is not None:
            self._connecting = False
            self._connected = True
            self._last_error = ""
            self._release_startup_guard()
            if self._poll_timer is not None:
                self._poll_timer.stop()
            self._update_preview_status("子会话已连接，正在启动运行器…")
            self._launch_runner_async()
            self._emit_status()
            return
        if time.monotonic() > self._poll_deadline:
            self._connecting = False
            if self._poll_timer is not None:
                self._poll_timer.stop()
            self._release_startup_guard()
            self._last_error = "连接子会话超时，请检查是否已启用 Windows 子会话。"
            self._update_preview_status()
            self._emit_status()

    def _launch_runner_async(self) -> None:
        if self._launching_runner:
            return
        self._launching_runner = True
        session_id = win_api.child_session_id()
        elevate = bool(config.load_settings().get("elevate", True))
        epoch = self._cancel_epoch

        def work() -> None:
            ok, err = False, ""
            try:
                if session_id is None:
                    err = "子会话未登录"
                else:
                    ok, err = self.ensure_ready(
                        elevate=elevate,
                        cancelled=lambda: epoch is not self._cancel_epoch or win_api.child_session_id() != session_id,
                    )
            except Exception as exc:  # noqa: BLE001
                err = str(exc)
            finally:
                try:
                    self._call_gui(lambda: self._runner_launch_done(ok, err), 10)
                except Exception:
                    self._launching_runner = False

        threading.Thread(target=work, daemon=True, name="ChildSessionRunnerLaunch").start()

    def _runner_launch_done(self, ok: bool, err: str) -> None:
        self._launching_runner = False
        if ok:
            self._last_error = ""
            if self._pending_show and self._preview is not None:
                self._preview.show_preview()
            self._update_preview_status()
        else:
            self._last_error = err or "启动子会话运行器失败"
            self._update_preview_status()
        self._emit_status()

    def preview_visible(self) -> bool:
        """子会话监控窗口当前是否显示。"""
        return bool(self._preview is not None and self._preview.isVisible())

    def show_preview(self) -> None:
        if not self._is_gui_thread():
            try:
                self._call_gui(self.show_preview, 5)
            except Exception:
                pass
            return
        self._ensure_ui_gui()
        self._preview.show_preview()
        self._update_preview_status()
        self._emit_status()

    def hide_preview(self) -> None:
        """只隐藏子会话监控窗口，不断开连接、不注销子会话。"""
        if not self._is_gui_thread():
            try:
                self._call_gui(self.hide_preview, 5)
            except Exception:
                pass
            return
        if self._preview is None:
            return
        self._preview.hide_preview()
        self._update_preview_status()
        self._emit_status()

    def toggle_preview(self) -> None:
        """开关子会话监控窗口；未连接时显示窗口沿用原有连接/运行器启动流程。"""
        if not self._is_gui_thread():
            try:
                self._call_gui(self.toggle_preview, 5)
            except Exception:
                pass
            return
        if self.preview_visible():
            self.hide_preview()
        else:
            self.show_preview()

    def disconnect_session(self, logoff: bool = True) -> None:
        if not self._is_gui_thread():
            try:
                self._call_gui(lambda: self._disconnect_gui(logoff), 10)
            except Exception:
                pass
            return
        self._disconnect_gui(logoff)

    def _disconnect_gui(self, logoff: bool = True) -> None:
        self._intentional_disconnect = True
        self._connecting = False
        self._release_startup_guard()
        if self._poll_timer is not None:
            self._poll_timer.stop()
        self._pending_show = False
        try:
            self._client.fire("quit")
        except Exception:
            pass
        self._client.close()
        if self._preview is not None:
            try:
                self._preview.view.disconnect_session()
            except Exception:
                pass
            self._preview.hide_preview()
        self._sync_audio_mute()
        if logoff:
            session_id = win_api.child_session_id()
            if session_id is not None:
                try:
                    if not win_api.logoff(int(session_id), wait=False):
                        self._last_error = "Windows 拒绝注销子会话。"
                except Exception as exc:  # noqa: BLE001
                    self._last_error = f"注销子会话失败：{exc}"
        self._connected = False
        self._runner_info = {}
        self._update_preview_status()
        self._emit_status()

    def logoff_for_plan(self) -> tuple[bool, str]:
        """计划完成后关闭并注销子会话（「完成后注销子会话」选项）。

        未连接子会话时不做任何操作；注销后子会话里的游戏随之关闭，
        GardenPilot 继续运行，下次需要时再自动登录子会话。
        """
        if not self._is_gui_thread():
            try:
                return self._call_gui(self.logoff_for_plan, 10)
            except Exception as exc:  # noqa: BLE001
                return False, f"注销子会话失败：{exc}"
        if (
            win_api.child_session_id() is None
            and not self._connected
            and not self._runner_info
        ):
            return False, "子会话未连接，无需注销。"
        if self._busy or self._client.release_pending:
            return False, "子会话仍有任务或结束待确认，已跳过计划注销。"
        self._last_error = ""
        self._disconnect_gui(logoff=True)
        if self._last_error:
            return False, f"注销子会话失败：{self._last_error}"
        return True, "已关闭并注销子会话。"

    def shutdown(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        try:
            if not self._is_gui_thread():
                self._call_gui(self._shutdown_gui, 10)
            else:
                self._shutdown_gui()
        except Exception:  # noqa: BLE001
            logger.exception("child session shutdown failed")

    def _shutdown_gui(self) -> None:
        close_on_exit = bool(config.load_settings().get("close_on_exit", True))
        self._disconnect_gui(logoff=close_on_exit)
        if self._audio_timer is not None:
            self._audio_timer.stop()
        # 退出前恢复本进程音频，避免 Windows 记住 GardenPilot 被静音。
        try:
            audio.set_process_muted(False)
        except Exception:  # noqa: BLE001
            pass
        self._audio_mute_applied = False
        if self._preview is not None:
            try:
                self._preview.dispose()
            except Exception:
                pass
            self._preview = None

    # ------------------------------------------------------------ 设置/状态
    def enable_windows_child_sessions(self):
        if not self._is_gui_thread():
            return self._call_gui(self.enable_windows_child_sessions, 5)
        if win_api.is_enabled():
            return True, "Windows 子会话已启用。"
        if not win_api.is_elevated():
            return False, "启用 Windows 子会话需要管理员权限：请以管理员身份运行 GardenPilot 后再试。"
        if win_api.enable(True):
            self._emit_status()
            self._update_preview_status()
            return True, "已启用 Windows 子会话（如未生效请重启电脑后重试）。"
        return False, "Windows 拒绝启用子会话。"

    def save_password(self, password: str) -> tuple[bool, str]:
        text = str(password or "")
        if not text:
            return False, "请输入 Windows 账户密码（不是 PIN）。"
        try:
            credentials.save(win_api.sign_in_name(), text)
        except Exception as exc:  # noqa: BLE001
            return False, f"保存子会话登录密码失败：{exc}"
        self._emit_status()
        return True, "已保存子会话登录密码。"

    def forget_password(self) -> tuple[bool, str]:
        credentials.forget()
        self._emit_status()
        return True, "已忘记保存的子会话登录密码。"

    def snapshot(self) -> dict:
        settings = config.load_settings()
        session_id = win_api.child_session_id()
        view_connected = bool(self._preview is not None and self._preview.view.is_connected)
        saved = credentials.load()
        return {
            "enabled": win_api.is_enabled(),
            "admin": win_api.is_elevated(),
            "session": session_id,
            "state": win_api.session_state(session_id) if session_id is not None else None,
            "rdp_connected": view_connected,
            "preview_visible": self.preview_visible(),
            "connected": bool(self._connected or view_connected or session_id is not None),
            "connecting": bool(self._connecting),
            "runner": dict(self._runner_info),
            "runner_connected": bool(self._runner_info.get("pid")),
            "error": self._last_error,
            "games": dict(settings["games"]),
            "close_on_exit": bool(settings.get("close_on_exit", True)),
            "has_saved_password": saved is not None,
            "saved_user": saved[0] if saved else "",
            "busy": bool(self._busy or self._client.release_pending),
            "release_pending": self._client.release_pending,
            "active_command": self._active_command,
        }

    def _emit_status(self) -> None:
        try:
            self.status_changed.emit(self.snapshot())
        except Exception:  # noqa: BLE001
            pass
