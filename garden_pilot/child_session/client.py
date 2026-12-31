"""Windows 子会话（GardenPilot）· 宿主机连接子会话运行器的客户端。

一条连接上同时收发：请求带 ``id``，应答带回同样的 ``id``；运行中的步骤通过
不带 ``id`` 的事件推送日志、状态、失败与结束信息。读线程统一分发应答与事件，
``run_command`` 在调用线程里等待 ``finished`` 事件。
"""

from __future__ import annotations

import socket
import threading
import time
import uuid

from . import protocol
from .protocol import AgentError

CONNECT_TIMEOUT = 3.0
CALL_TIMEOUT = 15.0
COMMAND_TIMEOUTS = {"launch": 600.0, "close_session": 30.0}
# 启动器确认更新后才允许等待 30 分钟，额外留出收尾和回传时间。
LAUNCH_UPDATE_TIMEOUT = 1800.0 + 30.0


def command_failure(error="", *, stopped=False):
    return {"ok": False, "error": error, "stopped": stopped, "results": [], "failures": []}


class RunnerClient:
    """线程安全的运行器客户端；断线后按需重连。"""

    def __init__(self, state_file=None):
        self._state_file = state_file or protocol.runner_file
        self._lock = threading.RLock()
        self._connect_lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._command_lock = threading.Lock()
        self._uncertain = False
        self._sock: socket.socket | None = None
        self._reader = None
        self._info: dict = {}
        self._next_id = 1
        self._pending: dict[int, dict] = {}
        self._handler = None
        self._active_stop = None
        self._reader_thread: threading.Thread | None = None
        self._closed = True
        self.last_error = ""

    # ------------------------------------------------------------ state
    @property
    def info(self) -> dict:
        with self._lock:
            return dict(self._info)

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._sock is not None and not self._closed

    def state_info(self):
        """运行器写在共享目录里的状态文件（端口、令牌、PID、会话）。"""
        return protocol.read_json(self._state_file())

    # ------------------------------------------------------------ connect
    def connect(self, timeout: float = CONNECT_TIMEOUT):
        with self._connect_lock:
            info = self.state_info()
            if not info or (not info.get("port") and not info.get("pipe")):
                raise AgentError("子会话运行器未运行")
            with self._lock:
                if (
                    self._sock is not None
                    and not self._closed
                    and self._info.get("pid") == info.get("pid")
                    and self._info.get("port") == info.get("port")
                    and self._info.get("pipe") == info.get("pipe")
                ):
                    return dict(self._info)
            self.close()
            conn, errors = self._open_channel(info, timeout)
            if conn is None:
                raise AgentError("；".join(errors) or "子会话运行器未运行")
            reader = conn.makefile("rb")
            try:
                protocol.send_message(
                    conn,
                    {"cmd": "hello", "token": info.get("token"), "version": protocol.PROTOCOL_VERSION},
                )
                reply, _ = protocol.read_message(reader)
            except (OSError, ValueError, ConnectionError, TimeoutError) as exc:
                try:
                    conn.close()
                except OSError:
                    pass
                raise AgentError(f"子会话运行器握手失败：{exc}") from exc
            if reply.get("error"):
                try:
                    conn.close()
                except OSError:
                    pass
                raise AgentError(str(reply["error"]))
            try:
                conn.settimeout(None)  # 读线程阻塞等待事件推送，连接空闲不应被超时断开
            except OSError:
                pass
            with self._lock:
                self._sock = conn
                self._reader = reader
                transport = "pipe" if info.get("pipe") and isinstance(conn, protocol.PipeChannel) else "tcp"
                self._info = dict(
                    info,
                    **{
                        key: reply.get(key)
                        for key in ("pid", "session", "elevated", "version", "build")
                        if key in reply
                    },
                )
                self._info["transport"] = transport
                self._closed = False
                self._pending.clear()
                self._reader_thread = threading.Thread(
                    target=self._read_loop,
                    args=(conn, reader),
                    name="ChildRunnerReader",
                    daemon=True,
                )
                self._reader_thread.start()
                return dict(self._info)

    def _open_channel(self, info: dict, timeout: float):
        """优先连接命名管道（跨会话可靠），失败再退回本地回环 TCP。"""
        errors: list[str] = []
        pipe = str(info.get("pipe") or "")
        if pipe and protocol._winapi is not None:  # noqa: SLF001 - transport capability check
            try:
                return protocol.connect_pipe(pipe, timeout=timeout), errors
            except Exception as exc:  # noqa: BLE001 - fall back to TCP
                errors.append(str(exc))
        port = info.get("port")
        if port:
            try:
                sock = socket.create_connection((protocol.HOST, int(port)), timeout=timeout)
                sock.settimeout(CALL_TIMEOUT)
                return sock, errors
            except OSError as exc:
                errors.append(f"无法连接子会话运行器：{exc}")
        return None, errors

    def close(self):
        with self._lock:
            sock = self._sock
            self._sock = None
            self._reader = None
            self._closed = True
            pending = list(self._pending.items())
            self._pending.clear()
            handler = self._handler
        if handler is not None:
            handler({"event": "disconnected", "error": "子会话运行器连接已关闭"}, b"")
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        for _key, entry in pending:
            entry["result"] = {"ok": False, "error": "子会话运行器连接已关闭"}
            entry["event"].set()

    # ------------------------------------------------------------ reader
    def _read_loop(self, sock, reader):
        error = ""
        try:
            while True:
                message, payload = protocol.read_message(reader)
                with self._lock:
                    if self._sock is not sock:
                        return
                    if "event" in message:
                        handler = self._handler
                    else:
                        handler = None
                        entry = self._pending.pop(message.get("id"), None)
                        if entry is not None:
                            entry["result"] = message
                            entry["event"].set()
                            continue
                if handler is not None:
                    try:
                        handler(message, payload)
                    except Exception:
                        pass
        except Exception as exc:  # noqa: BLE001 - connection lifecycle
            error = str(exc) or type(exc).__name__
        finally:
            with self._lock:
                if self._sock is sock:
                    self._sock = None
                    self._reader = None
                    self._closed = True
                    pending = list(self._pending.items())
                    self._pending.clear()
                    handler = self._handler
                    self.last_error = error
                    for _key, entry in pending:
                        entry["result"] = {"ok": False, "error": f"子会话运行器已断开：{error}"}
                        entry["event"].set()
                    if handler is not None:
                        try:
                            handler({"event": "disconnected", "error": error or "连接已断开"}, b"")
                        except Exception:
                            pass
            try:
                sock.close()
            except OSError:
                pass

    # ------------------------------------------------------------ send
    def _send(self, message: dict) -> None:
        with self._lock:
            sock = self._sock
            if sock is None or self._closed:
                raise AgentError("子会话运行器未连接")
            next_id = self._next_id
            self._next_id += 1
        message = dict(message, id=next_id)
        try:
            with self._send_lock:
                protocol.send_message(sock, message)
        except OSError as exc:
            raise AgentError(f"发送子会话命令失败：{exc}") from exc

    def call(self, cmd: str, timeout: float = CALL_TIMEOUT, *, cancelled=None, **params) -> dict:
        if not self.connected:
            self.connect()
        with self._lock:
            sock = self._sock
            if sock is None:
                raise AgentError("子会话运行器未连接")
            request_id = self._next_id
            self._next_id += 1
            entry = {"event": threading.Event(), "result": None}
            self._pending[request_id] = entry
        message = dict(params, cmd=cmd, id=request_id)
        try:
            with self._send_lock:
                if cancelled is not None and cancelled():
                    with self._lock:
                        self._pending.pop(request_id, None)
                    return command_failure(stopped=True)
                protocol.send_message(sock, message)
        except OSError as exc:
            with self._lock:
                self._pending.pop(request_id, None)
            self.close()
            raise AgentError(f"发送子会话命令失败：{exc}") from exc
        deadline = time.monotonic() + timeout
        while not entry["event"].wait(max(0, min(0.1, deadline - time.monotonic()))):
            stopped = cancelled is not None and cancelled()
            if stopped or time.monotonic() >= deadline:
                with self._lock:
                    self._pending.pop(request_id, None)
                if stopped:
                    raise AgentError(f"等待子会话命令 {cmd} 确认时已取消")
                raise AgentError(f"子会话命令 {cmd} 超时")
        result = entry["result"] or {"ok": False, "error": "子会话运行器没有应答"}
        if result.get("error") and result.get("ok") is None:
            raise AgentError(str(result["error"]))
        return result

    def try_call(self, cmd: str, timeout: float = 2.0, **params):
        try:
            return self.call(cmd, timeout=timeout, **params)
        except AgentError:
            return None

    def fire(self, cmd: str, **params) -> bool:
        """发送一条不需要等待应答的命令（stop / quit）。"""
        try:
            self._send(dict(params, cmd=cmd))
            return True
        except AgentError:
            return False

    @property
    def release_pending(self) -> bool:
        return self._uncertain

    def ping(self, timeout: float = 1.0):
        # 只允许在没有命令交接时，用本次探测解除隔离。迟到的空闲应答不能为下一轮放行。
        checking = self._uncertain and self._command_lock.acquire(blocking=False)
        try:
            reply = self.try_call("ping", timeout=timeout)
            if isinstance(reply, dict) and reply.get("ok"):
                if checking and reply.get("busy") is False:
                    self._uncertain = False
                return reply
            return None
        finally:
            if checking:
                self._command_lock.release()

    # ------------------------------------------------------------ long command
    def stop_active(self) -> bool:
        """只取消当前命令。由持有命令锁的线程发送带原 job_id 的 stop。"""
        with self._lock:
            if self._active_stop is None:
                return False
            self._active_stop.set()
            return True

    def run_command(
        self,
        cmd: str,
        params: dict | None = None,
        *,
        on_log=None,
        on_status=None,
        on_task=None,
        on_failed=None,
        stop_requested=None,
        ack_timeout: float = 20.0,
        queue_timeout: float = 90.0,
        execution_timeout: float | None = None,
        stop_timeout: float = 10.0,
        on_frame=None,
        location=None,
        on_active=None,
    ) -> dict:
        """执行一个长步骤并等待 ``finished`` 事件，返回运行器给的结束数据。"""
        local_stop = threading.Event()

        def cancelled():
            return local_stop.is_set() or bool(stop_requested and stop_requested())

        deadline = time.monotonic() + queue_timeout
        while True:
            if cancelled():
                return command_failure(stopped=True)
            left = deadline - time.monotonic()
            if left <= 0:
                return command_failure("子会话命令排队超时")
            if self._command_lock.acquire(timeout=min(0.1, left)):
                break
        active = False
        try:
            with self._lock:
                self._active_stop = local_stop
            if cancelled():
                return command_failure(stopped=True)
            if not self.connected:
                self.connect()
            info = self.info
            if info.get("version") != protocol.AGENT_VERSION:
                return command_failure(f"子会话运行器版本不匹配（宿主 {protocol.AGENT_VERSION}，"
                                       f"运行器 {info.get('version')}），请重启宿主和运行器")
            # 手动入口也要检查实际连接。保留同协议的关闭命令，避免升级时遗留游戏。
            if cmd != "close_session" and info.get("build") != protocol.BUILD_ID:
                return command_failure("子会话运行器版本与主程序不一致，请在当前任务结束后重新连接子会话")
            if location is not None:
                location.bind(info)
            if self._uncertain:
                reply = self.call("status", timeout=2)
                if not reply.get("ok") or reply.get("busy") is not False:
                    return command_failure("上一条子会话命令尚未确认结束，已阻止派发")
                self._uncertain = False
            if cmd == "run_test" and (location is None or not location.remote
                                      or (params or {}).get("game_key") != location.game_key):
                return command_failure("测试游戏与绑定的子会话不一致")
            if cmd == "launch" and location is not None and location.remote:
                from ..modules import REGISTRY

                if (params or {}).get("game_key") != location.game_key:
                    return command_failure("启动游戏与绑定的运行位置不一致")
                if cancelled():
                    return command_failure(stopped=True)
                try:
                    REGISTRY.get(location.game_key).prepare_child_launch(on_log or (lambda _: None), cancelled)
                except Exception as exc:
                    return command_failure(f"子会话启动准备失败：{exc}", stopped=cancelled())
                if cancelled():
                    return command_failure(stopped=True)
            job_id = uuid.uuid4().hex
            done = threading.Event()
            state: dict = {"finished": None, "error": ""}

            def handler(message, _payload):
                event = message.get("event")
                if done.is_set() or (event != "disconnected" and message.get("job_id") != job_id):
                    return
                if event == "frame" and on_frame is not None:
                    import cv2
                    import numpy as np

                    frame = cv2.imdecode(np.frombuffer(_payload, np.uint8), cv2.IMREAD_COLOR)
                    if frame is not None:
                        on_frame(frame)
                elif event == "launch_update" and cmd == "launch" and execution_timeout is None:
                    if "update_deadline" not in state:
                        state["update_deadline"] = time.monotonic() + LAUNCH_UPDATE_TIMEOUT
                        if on_log is not None:
                            on_log("子会话更新延期：已延长启动等待期限，另留 30 秒通信时间")
                elif event == "task" and on_task is not None:
                    key = str(message.get("key") or "")
                    if key in (params or {}).get("keys", ()):
                        on_task(key)
                elif event == "log":
                    if on_log is not None:
                        on_log(str(message.get("message") or ""))
                elif event == "status":
                    if on_status is not None:
                        on_status(str(message.get("message") or ""))
                elif event == "failed":
                    if on_failed is not None:
                        on_failed(str(message.get("message") or ""))
                elif event == "finished":
                    state["finished"] = message
                    done.set()
                elif event == "disconnected":
                    state["error"] = str(message.get("error") or "子会话运行器连接已断开")
                    done.set()

            with self._lock:
                self._handler = handler
            try:
                if cancelled():
                    return command_failure(stopped=True)
                args = dict(params or {}, job_id=job_id, expected_session=info.get("session"),
                            expected_pid=info.get("pid"))
                if on_active is not None:
                    active = True
                    on_active(cmd)
                reply = self.call(cmd, timeout=ack_timeout, cancelled=cancelled, **args)
                if reply.get("stopped") and not reply.get("ok"):
                    return command_failure(stopped=True)
                if not reply.get("ok"):
                    if state["error"] or reply.get("busy"):
                        self._uncertain = True
                    error = str(reply.get("error") or f"子会话命令 {cmd} 被拒绝")
                    return command_failure(error)
                if reply.get("finished"):
                    return dict(reply)
                limit = COMMAND_TIMEOUTS.get(cmd, 6 * 3600) if execution_timeout is None else execution_timeout
                deadline = time.monotonic() + limit
                stopped = timed_out = False
                while not done.wait(0.1):
                    if not stopped and not timed_out and "update_deadline" in state:
                        deadline = max(deadline, state["update_deadline"])
                    expired = time.monotonic() >= deadline
                    if stopped or timed_out:
                        if expired:
                            self._uncertain = True
                            return command_failure("子会话停止超时，未确认结束", stopped=stopped)
                    elif expired or cancelled():
                        timed_out, stopped = expired, not expired
                        self.fire("stop", job_id=job_id)
                        deadline = time.monotonic() + stop_timeout
                if state["finished"] is None:
                    self._uncertain = True
                    return command_failure(state["error"], stopped=stopped)
                if timed_out:
                    if cmd == "launch":
                        phase = "更新后" if "update_deadline" in state else "启动时"
                        return command_failure(f"子会话{phase}通信超时，未收到启动结果")
                    return command_failure("子会话执行超时")
                result = dict(state["finished"])
                if stopped or result.get("stopped"):
                    result.update(ok=False, stopped=True)
                return result
            except AgentError as exc:
                self._uncertain = True
                self.fire("stop", job_id=job_id)
                return command_failure(str(exc), stopped=cancelled())
            finally:
                with self._lock:
                    if self._handler is handler:
                        self._handler = None

        except (AgentError, ValueError) as exc:
            return command_failure(str(exc))
        finally:
            with self._lock:
                self._active_stop = None
            try:
                if active:
                    on_active("")
            finally:
                self._command_lock.release()

    def wait_reachable(self, timeout: float = 30.0, interval: float = 0.4) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() < deadline:
            if self.ping(timeout=1.0) is not None:
                return True
            time.sleep(interval)
        return False
