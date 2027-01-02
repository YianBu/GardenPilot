"""Windows 子会话（GardenPilot）· 子会话运行器（在子会话里执行自动化）。

启动方式（由宿主机子会话管理器通过一次性 SYSTEM 任务/令牌启动）::

    pythonw.exe -m garden_pilot.child_session.runner --project <项目目录> [--elevated]

它只接受当前用户在本地回环上的连接（随机端口 + 令牌写在共享状态目录），
执行宿主机派发的步骤：``run_worker``（GardenPilot 任务队列）、``run_engine``
（鸣潮每日引擎）、``launch``（游戏官方启动器）与 ``close_session``（关闭会话）。
所有截图、点击、窗口调整和引擎都发生在这个子会话里，因此宿主机桌面的鼠标
和键盘不会被占用（参考脚本管理器的子会话运行方式）。
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import importlib
import os
import secrets
import socket
import sys
import threading
import time
import traceback
from collections import deque
from contextlib import contextmanager

from . import host, protocol, proxy, win_api
from .startup_apps import StartupAppCleanup

AGENT_VERSION = protocol.AGENT_VERSION
LOG_MAX_BYTES = 2 * 1024 * 1024
_LONG_COMMANDS = ("run_worker", "run_engine", "run_test", "launch", "close_session")


def _boot_log(message: str) -> None:
    try:
        folder = protocol.state_dir()
        with open(os.path.join(folder, "runner_boot.log"), "a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + f"pid={os.getpid()} " + message + "\n")
    except OSError:
        pass


def _tcp_connect(port: int, timeout: float = 2.0) -> socket.socket:
    sock = socket.create_connection((protocol.HOST, int(port)), timeout=timeout)
    sock.settimeout(5.0)
    return sock


class _RunnerLog:
    def __init__(self, project_dir: str):
        self.folder = os.path.join(project_dir, "logs")
        os.makedirs(self.folder, exist_ok=True)
        self.path = os.path.join(self.folder, "child_session_runner.log")
        self._lock = threading.Lock()
        try:
            if os.path.getsize(self.path) > LOG_MAX_BYTES:
                os.replace(self.path, self.path + ".1")
        except OSError:
            pass

    def __call__(self, *parts) -> None:
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(part) for part in parts)
        with self._lock:
            try:
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass


def _bootstrap(project_dir: str) -> None:
    if sys.stdout is None or sys.stderr is None:
        devnull = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or devnull
        sys.stderr = sys.stderr or devnull
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or os.curdir) != here]
    if project_dir not in sys.path:
        sys.path.insert(0, project_dir)
    os.chdir(project_dir)


def _single_instance(project_dir: str):
    key = hashlib.sha1(os.path.normcase(os.path.abspath(project_dir)).encode("utf-8")).hexdigest()[:12]
    name = f"Local\\GardenPilot-child-session-runner-{key}"
    kernel = ctypes.windll.kernel32
    handle = kernel.CreateMutexW(None, False, name)
    if kernel.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return handle


def _relaunch_elevated(project_dir: str, log) -> bool:
    params = host.runner_launch_arguments(project_dir, elevate=True)
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", host.runner_executable(), params, project_dir, 0
    )
    if result > 32:
        log("relaunched elevated (UAC prompt in the child session)")
        return True
    log(f"elevated relaunch declined or failed ({result}); continuing without admin")
    return False


class RunnerServer:
    """子会话内的运行器服务端。"""

    def __init__(self, project_dir: str, log: _RunnerLog):
        self.project_dir = project_dir
        self.log = log
        self.token = secrets.token_hex(16)
        self.session = win_api.current_session_id()
        self.elevated = win_api.is_elevated()
        self.exit_event = threading.Event()
        self._lock = threading.RLock()
        self._send_lock = threading.Lock()
        self._active: dict | None = None
        self._state_file = protocol.runner_file()
        self.pipe_name = protocol.pipe_name(project_dir)
        self._port = 0
        self._startup_apps: StartupAppCleanup | None = None
        self._startup_logs: deque[str] = deque(maxlen=32)
        self._next_proxy_check = 0.0

    # ------------------------------------------------------------ helpers
    def _send_to(self, conn, message: dict, payload=None) -> bool:
        if conn is None:
            return False
        with self._send_lock:
            try:
                protocol.send_message(conn, message, payload)
                return True
            except OSError:
                return False

    def _request_stop(self, job_id, *, conn=None) -> bool:
        with self._lock:
            active = self._active
            if not job_id or not active or active["job_id"] != job_id:
                return False
            if conn is not None and active["conn"] is not conn:
                return False
            stop_event = active["stop_event"]
            if stop_event.is_set():
                return True
            stop_event.set()
            worker = active.get("worker")
        if worker is not None:
            try:
                worker.stop()
            except Exception as exc:
                self.log(f"worker stop failed: {type(exc).__name__}")
        return True

    def _windows(self) -> list[dict]:
        from garden_pilot.games import get_game
        from garden_pilot.window import find_game_window

        from . import config as child_config

        result = []
        for game_key in child_config.CLIENT_GAMES:
            try:
                window = find_game_window(get_game(game_key))
                if window is None:
                    result.append({"game": game_key, "exists": False})
                    continue
                width, height = window.client_rect()
                result.append(
                    {
                        "game": game_key,
                        "exists": True,
                        "title": window.title,
                        "hwnd": int(window.hwnd),
                        "width": int(width),
                        "height": int(height),
                    }
                )
            except Exception as exc:  # noqa: BLE001 - window probing is best effort
                result.append({"game": game_key, "exists": False, "error": str(exc)})
        return result

    # ------------------------------------------------------------ background cleanup
    def start_helpers(self) -> None:
        self._startup_apps = StartupAppCleanup(self.session, self._log_startup_app)
        self._startup_apps.sweep()
        threading.Thread(target=self._close_startup_apps, daemon=True, name="ChildRunnerStartupCleanup").start()
        threading.Thread(target=self._dismiss_system_app_errors, daemon=True, name="ChildRunnerDialogCleanup").start()

    def _close_startup_apps(self) -> None:
        fast_until = time.monotonic() + 60.0
        while not self.exit_event.wait(0.4 if time.monotonic() < fast_until else 1.0):
            self._startup_apps.sweep()

    def _log_startup_app(self, message: str) -> None:
        self.log(message)
        with self._lock:
            active = self._active
            if active is None:
                self._startup_logs.append(message)
                return
        self._send_to(active["conn"], {"event": "log", "job_id": active["job_id"], "message": message})

    def _dismiss_system_app_errors(self) -> None:
        """关闭子会话里无法运行的系统应用错误框（SystemApps 路径标题的 #32770 对话框）。"""
        try:
            import win32con
            import win32gui
        except Exception:
            return
        marker = "\\systemapps\\"
        while not self.exit_event.is_set():
            found = []

            def collect(hwnd, _param):
                try:
                    if (
                        win32gui.IsWindowVisible(hwnd)
                        and win32gui.GetClassName(hwnd) == "#32770"
                        and marker in win32gui.GetWindowText(hwnd).lower()
                    ):
                        found.append(hwnd)
                except Exception:
                    pass

            try:
                win32gui.EnumWindows(collect, None)
                for hwnd in found:
                    title = win32gui.GetWindowText(hwnd)
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    self.log("dismissed system app error box:", title.rsplit("\\", 1)[-1])
            except Exception as exc:  # noqa: BLE001
                self.log("dismiss error:", repr(exc))
            self.exit_event.wait(2.0)

    # ------------------------------------------------------------ server loop
    def _start_pipe_listener(self) -> None:
        """命名管道监听线程（宿主机与子会话之间的主通道）。"""
        threading.Thread(
            target=self._pipe_accept_loop, daemon=True, name="ChildRunnerPipeAccept"
        ).start()

    def _pipe_accept_loop(self) -> None:
        if protocol._winapi is None:  # noqa: SLF001 - Windows only feature
            self.log("named pipe unavailable on this platform")
            return
        first = True
        while not self.exit_event.is_set():
            try:
                handle = protocol.create_pipe_instance(self.pipe_name, first=first)
            except OSError as exc:
                self.log(f"pipe create failed: {exc!r}")
                self.exit_event.wait(1.0)
                continue
            first = False
            try:
                connected = protocol.accept_pipe(handle, self.exit_event)
            except OSError as exc:
                self.log(f"pipe accept failed: {exc!r}")
                connected = False
            if not connected or self.exit_event.is_set():
                try:
                    protocol._winapi.CloseHandle(handle)  # noqa: SLF001
                except Exception:
                    pass
                if connected is False and not self.exit_event.is_set():
                    self.exit_event.wait(0.1)
                continue
            conn = protocol.PipeChannel(handle, self.pipe_name)
            threading.Thread(
                target=self._serve_conn, args=(conn,), daemon=True, name="ChildRunnerConn"
            ).start()

    def _start_self_check(self) -> None:
        threading.Thread(target=self._self_check, daemon=True, name="ChildRunnerSelfCheck").start()

    def _probe(self, opener, label: str) -> str:
        """启动自检：像宿主机一样连接并完成 hello + ping。"""
        started = time.monotonic()
        try:
            conn = opener()
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            return f"{label}=failed({type(exc).__name__}: {exc})"
        try:
            conn.settimeout(5.0)
            reader = conn.makefile("rb")
            protocol.send_message(
                conn, {"cmd": "hello", "token": self.token, "version": protocol.PROTOCOL_VERSION}
            )
            reply, _ = protocol.read_message(reader)
            if not reply.get("ok"):
                return f"{label}=denied"
            protocol.send_message(conn, {"cmd": "ping", "id": "self-check"})
            pong, _ = protocol.read_message(reader)
            if not pong.get("ok"):
                return f"{label}=bad-reply"
            elapsed = int((time.monotonic() - started) * 1000)
            return f"{label}=ok({elapsed}ms)"
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            return f"{label}=failed({type(exc).__name__}: {exc})"
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _self_check(self) -> None:
        time.sleep(0.15)
        parts = [self._probe(lambda: protocol.connect_pipe(self.pipe_name, timeout=5.0), "pipe")]
        if self._port and not self.exit_event.is_set():
            parts.append(
                self._probe(
                    lambda: _tcp_connect(self._port, timeout=2.0),
                    "tcp",
                )
            )
        self.log("self-check " + " ".join(parts))

    def serve(self) -> None:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind((protocol.HOST, 0))
        server.listen(8)
        server.settimeout(1.0)
        port = server.getsockname()[1]
        self._port = port
        self._start_pipe_listener()
        protocol.write_json(
            self._state_file,
            {
                "port": port,
                "pipe": self.pipe_name,
                "token": self.token,
                "pid": os.getpid(),
                "session": self.session,
                "elevated": self.elevated,
                "version": AGENT_VERSION,
                "build": protocol.BUILD_ID,
                "started": time.time(),
                "project": self.project_dir,
            },
        )
        self.log(
            f"runner listening on {port} pipe={self.pipe_name}, session={self.session} "
            f"elevated={self.elevated}"
        )
        self._start_self_check()
        try:
            while not self.exit_event.is_set():
                try:
                    conn, _addr = server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                conn.settimeout(None)
                threading.Thread(
                    target=self._serve_conn, args=(conn,), daemon=True, name="ChildRunnerConn"
                ).start()
        finally:
            try:
                server.close()
            except OSError:
                pass
            info = protocol.read_json(self._state_file) or {}
            if info.get("pid") == os.getpid():
                try:
                    os.remove(self._state_file)
                except OSError:
                    pass
            self.log("runner stopped")

    def _serve_conn(self, conn) -> None:
        reader = conn.makefile("rb")
        authed = False
        try:
            while not self.exit_event.is_set():
                try:
                    message, _payload = protocol.read_message(reader)
                except (OSError, ValueError, ConnectionError):
                    return
                cmd = message.get("cmd")
                rid = message.get("id")
                if not authed:
                    if cmd != "hello" or message.get("token") != self.token:
                        self._send_to(conn, {"id": rid, "ok": False, "error": "unauthorized"})
                        return
                    authed = True
                    self._send_to(
                        conn,
                        {
                            "id": rid,
                            "ok": True,
                            "version": AGENT_VERSION,
                            "build": protocol.BUILD_ID,
                            "pid": os.getpid(),
                            "session": self.session,
                            "elevated": self.elevated,
                        },
                    )
                    continue
                if cmd == "ping":
                    with self._lock:
                        busy = self._active is not None
                    self._send_to(
                        conn,
                        {
                            "id": rid,
                            "ok": True,
                            "version": AGENT_VERSION,
                            "build": protocol.BUILD_ID,
                            "pid": os.getpid(),
                            "session": self.session,
                            "elevated": self.elevated,
                            "busy": busy,
                        },
                    )
                elif cmd == "status":
                    with self._lock:
                        active = dict(self._active or {})
                        busy = self._active is not None
                    self._send_to(
                        conn,
                        {"id": rid, "ok": True, "busy": busy, "command": active.get("command", "")},
                    )
                elif cmd == "windows":
                    self._send_to(conn, {"id": rid, "ok": True, "windows": self._windows()})
                elif cmd == "stop":
                    accepted = self._request_stop(message.get("job_id"), conn=conn)
                    self._send_to(conn, {"id": rid, "ok": accepted})
                elif cmd == "quit":
                    with self._lock:
                        active = self._active
                        allowed = active is None or active["conn"] is conn
                        if allowed:
                            self.exit_event.set()
                    if allowed and active is not None:
                        self._request_stop(active["job_id"], conn=conn)
                    self._send_to(conn, {"id": rid, "ok": allowed})
                    if allowed:
                        return
                elif cmd in _LONG_COMMANDS:
                    if (not isinstance(message.get("job_id"), str) or not message["job_id"]
                            or message.get("expected_session") != self.session
                            or message.get("expected_pid") != os.getpid()):
                        self._send_to(conn, {"id": rid, "ok": False, "error": "运行器身份或版本已变化，拒绝派发"})
                        continue
                    with self._lock:
                        available = self._active is None and not self.exit_event.is_set()
                        if available:
                            stop_event = threading.Event()
                            self._active = {
                                "command": cmd,
                                "job_id": message["job_id"],
                                "stop_event": stop_event,
                                "worker": None,
                                "conn": conn,
                            }
                    if not available:
                        self._send_to(conn, {"id": rid, "ok": False, "busy": True,
                                             "error": "子会话运行器正在执行其他步骤"})
                        continue
                    if not self._send_to(conn, {"id": rid, "ok": True}):
                        self._end_job(stop_event)
                        return
                    try:
                        threading.Thread(
                            target=self._execute,
                            args=(cmd, dict(message), stop_event, conn),
                            daemon=True,
                            name=f"ChildRunnerJob-{cmd}",
                        ).start()
                    except Exception as exc:
                        self._end_job(stop_event)
                        self._send_to(conn, {"event": "finished", "job_id": message["job_id"],
                                             "ok": False, "error": f"子会话线程启动失败：{exc}"})
                else:
                    self._send_to(conn, {"id": rid, "ok": False, "error": f"未知命令 {cmd}"})
        except Exception as exc:  # noqa: BLE001
            self.log(f"connection error: {exc!r}")
        finally:
            try:
                conn.close()
            except OSError:
                pass
            with self._lock:
                active = self._active
            if active is not None and active["conn"] is conn:
                self._request_stop(active["job_id"], conn=conn)

    # ------------------------------------------------------------ execute
    def _end_job(self, stop_event):
        with self._lock:
            active = self._active
            if active is not None and active.get("stop_event") is stop_event:
                self._active = None

    def _execute(self, cmd: str, req: dict, stop_event: threading.Event, conn) -> None:
        result = {"ok": False, "stopped": False, "error": "", "results": [], "failures": []}
        try:
            if not stop_event.is_set() and self._startup_apps is not None and cmd != "close_session":
                with self._lock:
                    startup_logs = tuple(self._startup_logs)
                    self._startup_logs.clear()
                for message in startup_logs:
                    self._send_to(conn, {"event": "log", "job_id": req["job_id"], "message": message})
                self._startup_apps.sweep()
                if time.monotonic() >= self._next_proxy_check:
                    self._next_proxy_check = time.monotonic() + 30.0
                    warning = proxy.loopback_proxy_warning()
                    if warning:
                        send_log, _ = self._event_sender(conn, req["job_id"])
                        send_log(warning)
            if stop_event.is_set():
                result["stopped"] = True
            elif cmd == "run_worker":
                result = self._run_worker(req, stop_event, conn)
            elif cmd == "run_test":
                result = self._run_test(req, stop_event, conn)
            elif cmd == "run_engine":
                result = self._run_engine(req, stop_event, conn)
            elif cmd == "launch":
                result = self._run_launch(req, stop_event, conn)
            elif cmd == "close_session":
                result = self._run_close(req, conn)
        except BaseException as exc:  # noqa: BLE001 - report to host instead of crashing
            self.log(f"{cmd} failed:\n{traceback.format_exc()}")
            result = {
                "ok": False,
                "stopped": bool(stop_event.is_set()),
                "error": f"子会话执行 {cmd} 失败：{exc}",
                "results": [],
                "failures": [],
            }
        finally:
            result.setdefault("stopped", False)
            result.setdefault("results", [])
            result.setdefault("failures", [])
            result.setdefault("error", "")
            message = dict(result)
            message["event"] = "finished"
            message["job_id"] = req["job_id"]
            self._end_job(stop_event)
            if stop_event.is_set():
                message.update(ok=False, stopped=True)
            self._send_to(conn, message)

    def _event_sender(self, conn, job_id):
        def send_log(message: str) -> None:
            self.log(message)
            self._send_to(conn, {"event": "log", "job_id": job_id, "message": str(message)})

        def send_status(message: str) -> None:
            self._send_to(conn, {"event": "status", "job_id": job_id, "message": str(message)})

        return send_log, send_status

    # ------------------------------------------------------------ commands
    def _send_preview(self, conn, job_id, frame):
        if frame is None:
            return
        try:
            import cv2

            h, w = frame.shape[:2]
            if w > 960:
                frame = cv2.resize(frame, (960, max(1, h * 960 // w)), interpolation=cv2.INTER_AREA)
            ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if ok:
                return self._send_to(conn, {"event": "frame", "job_id": job_id}, data.tobytes())
        except Exception as exc:
            self.log(f"preview: {exc}")

    def _checkpoint(self, capture, preview):
        """复用当前任务的截图会话。部分引擎不会主动推送预览。"""
        try:
            frame = capture.grab()
            if frame is not None and not getattr(capture, "last_black_frame", False):
                preview(frame)
        except Exception as exc:
            self.log(f"任务结束帧不可用：{exc}")

    def _run_worker(self, req: dict, stop_event: threading.Event, conn) -> dict:
        from garden_pilot.game_packs import require_available
        from garden_pilot.modules import REGISTRY
        from garden_pilot.orchestration.executor import Worker
        from garden_pilot.tasks import get_spec

        keys = [str(key) for key in (req.get("keys") or [])]
        auto_run = bool(req.get("scheduled"))
        try:
            game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
        except Exception:  # noqa: BLE001 - 未知 key 交给 Worker 走原有的失败事件
            game_keys = []
        for game_key in game_keys:
            require_available(game_key)
            REGISTRY.get(game_key).validate_run_settings()
            try:
                REGISTRY.get(game_key).prepare_run(keys, auto=auto_run)
            except Exception as exc:  # noqa: BLE001 - 与宿主机启动前钩子保持一致
                self.log(f"prepare_run({game_key}) failed: {exc!r}")
        worker = Worker(keys, bool(req.get("use_ocr")), bool(req.get("foreground")))
        worker.scheduled = bool(req.get("scheduled"))
        worker.following_client = bool(req.get("following_client"))
        if worker.scheduled and req.get("week"):
            worker.week = str(req["week"])
        with self._lock:
            if self._active is not None and self._active["stop_event"] is stop_event:
                self._active["worker"] = worker
        if stop_event.is_set():
            worker.stop_requested = True
        on_log, on_status = self._event_sender(conn, req["job_id"])
        finished = threading.Event()

        def on_failed(message: str) -> None:
            self._send_to(conn, {"event": "failed", "job_id": req["job_id"], "message": str(message)})

        last_key = ""

        def task_log(message):
            nonlocal last_key
            if worker.current_key and worker.current_key != last_key:
                last_key = worker.current_key
                self._send_to(conn, {"event": "task", "job_id": req["job_id"], "key": worker.current_key})
            on_log(message)

        from PySide6.QtCore import Qt

        # 运行器进程没有 Qt 事件循环：引擎在后台线程（日志尾随/信息轮询）发出的
        # 日志和状态若走默认的排队连接会被直接丢掉，这里改为直连。
        worker.log.connect(task_log, Qt.ConnectionType.DirectConnection)
        worker.status.connect(on_status, Qt.ConnectionType.DirectConnection)
        last_preview = 0.0

        def preview(frame):
            nonlocal last_preview
            now = time.monotonic()
            if now - last_preview >= 2:
                last_preview = now
                self._send_preview(conn, req["job_id"], frame)

        def checkpoint(capture):
            if time.monotonic() - last_preview >= 2:
                self._checkpoint(capture, preview)

        worker.capture_checkpoint = checkpoint
        worker.preview.connect(preview)
        worker.failed.connect(on_failed)
        worker.finished.connect(finished.set)
        worker.run()
        finished.wait(1.0)
        from garden_pilot.results import resolve_completion

        final = resolve_completion(
            "stopped" if worker.stop_requested else "success",
            worker.results, required=keys, failures=worker.failures,
        )
        return {
            "ok": final.outcome == "success",
            "stopped": final.outcome == "stopped",
            "error": final.error,
            "results": list(worker.results),
            "failures": list(worker.failures),
        }

    def _run_test(self, req, stop_event, conn):
        from garden_pilot.test_center import get_test_spec, run_test_spec
        from garden_pilot.modules import REGISTRY

        spec = get_test_spec(req.get("test_key"))
        if spec.game != req.get("game_key"):
            raise ValueError("测试项与子会话游戏不匹配")
        log, status = self._event_sender(conn, req["job_id"])
        if stop_event.is_set():
            return {"ok": False, "stopped": True}
        REGISTRY.get(spec.game).validate_run_settings()
        with self._sampling(req, conn, spec.game, 0.4):
            result = run_test_spec(spec, on_log=log, on_status=status, stop_check=stop_event.is_set)
        # 只传宿主构造测试报告所需的可序列化字段。
        brief = {key: result.get(key) for key in ("ok", "stopped", "outcome", "evidence", "error", "safe")}
        return {"ok": bool(result.get("ok")), "stopped": bool(result.get("stopped")),
                "error": result.get("error") or "", "test_result": brief}

    @contextmanager
    def _sampling(self, req, conn, game, interval):
        finished = threading.Event()
        log, _ = self._event_sender(conn, req["job_id"])

        last_engine = float("-inf")
        counts = {"engine": 0, "fallback": 0, "sent": 0}
        lock = threading.Lock()

        def preview(frame, *, source="engine"):
            nonlocal last_engine
            if frame is None or finished.is_set():
                return
            with lock:
                if finished.is_set() or (source == "fallback" and time.monotonic() - last_engine < interval):
                    return
                counts[source] += 1
                if self._send_preview(conn, req["job_id"], frame):
                    counts["sent"] += 1
                    if source == "engine":
                        last_engine = time.monotonic()

        def sample():
            from garden_pilot.evidence import WindowFrameSource

            source = WindowFrameSource(game)
            last_reason = None
            try:
                while not finished.is_set():
                    if time.monotonic() - last_engine < interval:
                        finished.wait(interval)
                        continue
                    frame = source()
                    reason = source.last_error
                    if reason and reason != last_reason:
                        log(f"子会话预览：{reason}")
                    last_reason = reason
                    if not finished.is_set() and frame is not None:
                        preview(frame, source="fallback")
                    finished.wait(interval)
            except Exception as exc:
                log(f"子会话预览异常：{type(exc).__name__}")
                self.log(f"engine preview: {exc}")
            finally:
                source.close()

        sampler = threading.Thread(target=sample, daemon=True, name="EnginePreview")
        sampler.start()
        try:
            yield preview
        finally:
            finished.set()
            sampler.join(timeout=2)
            log(f"子会话预览：引擎 {counts['engine']} 帧，窗口 {counts['fallback']} 帧，已发送 {counts['sent']} 帧")

    def _run_engine(self, req: dict, stop_event: threading.Event, conn) -> dict:
        from garden_pilot.ww.bridge import run_engine

        mode = str(req.get("mode") or "ww_daily")
        if mode == "daily":
            mode = "ww_daily"
        settings = dict(req.get("settings") or {})
        on_log, _on_status = self._event_sender(conn, req["job_id"])
        results: list = []
        with self._sampling(req, conn, "wuthering", 3) as preview:
            ok = bool(run_engine(
                mode, settings, on_log, stop_event, results=results,
                on_launcher_frame=preview,
            ))
        return {
            "ok": ok,
            "stopped": bool(stop_event.is_set()),
            "error": "",
            "results": list(results),
            "failures": [],
        }

    def _run_launch(self, req: dict, stop_event: threading.Event, conn) -> dict:
        game_key = str(req.get("game_key") or "")
        mapping = {
            "wuthering": ("garden_pilot.ww.launcher_start", "launch_ww_via_launcher"),
            "nte": ("garden_pilot.nte.launcher", "launch_nte"),
            "ap": ("garden_pilot.ap.launcher", "launch_ap"),
            "sp": ("garden_pilot.sp.launcher", "launch_sp"),
        }
        if game_key not in mapping:
            return {
                "ok": False,
                "stopped": False,
                "error": f"不支持在子会话中启动 {game_key}",
                "cancelled": False,
                "results": [],
                "failures": [],
            }
        module = importlib.import_module(mapping[game_key][0])
        launcher_fn = getattr(module, mapping[game_key][1])
        on_log, _on_status = self._event_sender(conn, req["job_id"])
        last_notice = ""

        def launch_log(message):
            nonlocal last_notice
            last_notice = str(message)
            on_log(message)

        def launch_update():
            self._send_to(conn, {"event": "launch_update", "job_id": req["job_id"]})

        options = {}
        if game_key == "sp":
            # 600 秒的子会话启动时限内，留出末次 UIA 查询及回传失败原因的时间。
            options["timeout"] = 570.0
        last_frame, frame_at = None, 0.0

        def remember_frame(frame):
            nonlocal last_frame, frame_at
            last_frame, frame_at = frame, time.time()

        if game_key in ("ap", "nte", "wuthering"):
            options["on_update"] = launch_update
            options["on_frame"] = remember_frame
        ok = False
        try:
            ok = bool(launcher_fn(launch_log, stop_event, **options))
        finally:
            if not ok and last_frame is not None and not stop_event.is_set():
                self._send_preview(conn, req["job_id"], last_frame)
        return {
            "frame_at": frame_at,
            "ok": ok,
            "stopped": bool(stop_event.is_set()),
            "cancelled": bool(stop_event.is_set()),
            "error": last_notice if not ok and not stop_event.is_set() else "",
            "results": [],
            "failures": [],
        }

    def _run_close(self, req: dict, conn) -> dict:
        from garden_pilot.modules import REGISTRY

        game_key = str(req.get("game_key") or "")
        after_run = bool(req.get("after_run"))
        module = REGISTRY.get(game_key)
        on_log, _on_status = self._event_sender(conn, req["job_id"])
        ok = bool(module.close_after_run(on_log) if after_run else module.close_session(on_log))
        return {"ok": ok, "stopped": False, "error": "", "results": [], "failures": []}


def run_server(project_dir: str, any_session: bool = False, elevated: bool = False, no_elevate: bool = False) -> int:
    log = _RunnerLog(project_dir)
    is_child, reason = win_api.in_child_session()
    log(
        f"runner start pid={os.getpid()} session={win_api.current_session_id()} "
        f"child={is_child} ({reason}) elevated={win_api.is_elevated()}"
    )
    if not is_child and not any_session:
        log("not in a child session, exiting")
        return 0
    if not any_session and not win_api.current_user_matches_session():
        log("子会话运行器身份与登录用户不符或登录尚未完成，拒绝接收任务")
        return 1
    config = host.read_runner_config()
    if config.get("elevate", True) and not win_api.is_elevated() and not elevated and not no_elevate:
        if _relaunch_elevated(project_dir, log):
            return 0
    mutex = _single_instance(project_dir)
    if mutex is None:
        time.sleep(3)
        mutex = _single_instance(project_dir)
        if mutex is None:
            log("another runner of this project is running in this session, exiting")
            return 0
    server = None
    try:
        server = RunnerServer(project_dir, log)
        if is_child:
            server.start_helpers()
        try:
            from garden_pilot.window import enable_dpi_awareness

            enable_dpi_awareness()
        except Exception:  # noqa: BLE001 - DPI awareness is best effort
            pass
        from PySide6.QtCore import QCoreApplication

        QCoreApplication.instance() or QCoreApplication(["GardenPilot-ChildRunner"])
        try:
            from garden_pilot.nte.combat_runner import prime_combat_runtime

            # 异环原版战斗/排球引擎的 RuntimeServices 只能在其创建线程使用；
            # 与宿主机 GardenPilot 一样在运行器主线程预先创建，工作线程只复用。
            prime_combat_runtime()
            log("nte combat runtime primed on runner main thread")
        except Exception as exc:  # noqa: BLE001 - NTE 未参与时不影响其他游戏
            log(f"prime nte combat runtime failed: {exc!r}")
        server.serve()
    except Exception:
        log("runner failed:\n" + traceback.format_exc())
        return 1
    finally:
        if server is not None:
            server.exit_event.set()
        try:
            from garden_pilot.nte.combat_runner import shutdown_combat_runtime

            shutdown_combat_runtime()
        except Exception:  # noqa: BLE001
            pass
        try:
            ctypes.windll.kernel32.CloseHandle(mutex)
        except Exception:
            pass
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="GardenPilot 子会话运行器")
    parser.add_argument("--project", required=True)
    parser.add_argument("--elevated", action="store_true", help="内部：已是提权启动")
    parser.add_argument("--no-elevate", action="store_true", help="内部：不请求管理员权限")
    parser.add_argument("--any-session", action="store_true", help="测试：允许在当前会话运行")
    parser.add_argument("--launch-in-session", type=int, default=None, help="内部：SYSTEM 助手启动进子会话")
    parser.add_argument("--launch-helper", type=int, default=None, help="内部：提权助手创建一次性 SYSTEM 任务")
    args = parser.parse_args(argv)
    project_dir = os.path.abspath(args.project)
    os.environ["GARDENPILOT_CHILD_RUNNER"] = "1"
    _boot_log(
        f"start {sys.executable} project={project_dir} elevated={args.elevated} "
        f"launch_in_session={args.launch_in_session} launch_helper={args.launch_helper}"
    )
    try:
        _bootstrap(project_dir)
        if args.launch_in_session is not None:
            from . import launcher

            deadline = time.monotonic() + 12.0
            ok, msg = False, "未尝试"
            while time.monotonic() < deadline:
                ok, _pid, msg = launcher.launch_in_session(
                    args.launch_in_session,
                    host.runner_executable(),
                    host.runner_launch_arguments(project_dir, elevate=not args.no_elevate),
                    working_dir=project_dir,
                    elevate=not args.no_elevate,
                )
                if ok:
                    break
                time.sleep(0.4)
            _boot_log(f"launch-in-session result ok={ok} msg={msg}")
            return 0 if ok else 1
        if args.launch_helper is not None:
            from . import launcher

            ok, msg = launcher.launch_via_system_task(
                args.launch_helper, project_dir, elevate=not args.no_elevate
            )
            _boot_log(f"launch-helper result ok={ok} msg={msg}")
            return 0 if ok else 1
        return run_server(
            project_dir,
            any_session=args.any_session,
            elevated=args.elevated,
            no_elevate=args.no_elevate,
        )
    except BaseException:
        _boot_log("crashed:\n" + traceback.format_exc())
        raise


if __name__ == "__main__":
    raise SystemExit(main())
