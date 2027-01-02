"""Shared headless gpcore sessions for internal game engines.

This module owns the process-wide pieces the modules need: creating one headless
``GPCore`` session, forwarding the engine log to GardenPilot's task log,
stopping/timeout handling and reading back the task error.
"""

from __future__ import annotations

import logging
import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .control import RunControl, StopReason

_log = logging.getLogger(__name__)

_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} (?P<level>[A-Z]+) (?P<thread>\S+) "
    r"(?P<logger>[\w.]+):(?P<message>.*)$"
)
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# Mechanical framework chatter kept in the engine log file only.
_NOISE_RE = re.compile(
    r"wait_until timeout|find_one_feature|find_feature|read_from_json"
    r"|FrameSource|capture method|use WGC|start_device|do_start"
    r"|update_capture|do_update_window_size|Width and height changed"
    r"|FeatureSet|screenshot saved|GardenPilot init|do_init"
    r"|gpu_driver_settings|async infer|onnxocr init|ocr_lib init"
    r"|start execute|queued onetime_task|run one-time task"
    r"|task finished without ui|install headless|wait main|in main"
    r"|load_config|set next monthly card|targeting|put queue|start task"
    r"|process:try execute|stop_current_task|switch focus|reset scene"
    r"|start controller|check device|notification|tray"
)

# Info keys surfaced to the GardenPilot status label when they change.
STATUS_INFO_KEYS = ("当前模块", "当前任务", "当前步骤", "步骤", "阶段", "结果")


def simplify_engine_line(line: str) -> str | None:
    """Return one readable progress line, or None for mechanical debug lines."""
    text = str(line).strip()
    if not text:
        return None
    match = _LINE_RE.match(text)
    if match is None:
        if _TIMESTAMP_RE.match(text):
            return None
        return text[:220] if _CJK_RE.search(text) else None
    level = match.group("level")
    message = match.group("message").strip()
    if not message or _NOISE_RE.search(message):
        return None
    if "Page switch:" in message and "page_small_month_card" in message:
        # 蓝色星原进入游戏时的小月卡弹窗：点击空白领取 / 关闭，每日页据此点亮「月卡」步骤。
        return "发现月卡提示，点击领取"
    if level not in ("WARNING", "ERROR") and not _CJK_RE.search(message):
        return None
    if level == "ERROR" and "Traceback" in message:
        return None
    return message[:220]


def task_error(task) -> str:
    """Return the error text gpcore recorded for a finished task, if any."""
    info = getattr(task, "info", None)
    if not isinstance(info, dict):
        return ""
    try:
        return str(info.get("Error") or "")
    except Exception:  # noqa: BLE001
        return ""


class _EngineSink:
    """Silence engine stdout/stderr prints without losing the engine log file."""

    encoding = "utf-8"
    errors = "replace"

    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


def rejected_task(stopped, error):
    return {"ok": False, "stopped": stopped, "error": error, "info": {}}


class HeadlessEngineSession:
    """Own process-global gpcore state for one headless engine run."""

    def __init__(self, config: dict, *, entry=None) -> None:
        self.config = dict(config)
        self.entry = str(entry or config.get("log_file") or "garden_pilot_engine")
        self.app = None
        self.tail_stop = threading.Event()
        self._saved = None
        self._threads = []

    def open(self):
        import gpcore  # noqa: PLC0415 - only available after sys.path setup

        if self._saved is not None or self.tail_stop.is_set():
            raise RuntimeError("引擎会话只能打开一次。")
        self._saved = (sys.argv, sys.stdout, sys.stderr)
        sys.stdout = _EngineSink()
        sys.stderr = _EngineSink()
        sys.argv = [self.entry]
        try:
            self.app = gpcore.GPCore(self.config)
        except BaseException:
            self.close()
            raise
        return self.app

    def background(self, target, *args, name="GardenEngineWatch"):
        """Own each observer until the session closes."""
        thread = threading.Thread(target=target, args=args, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)
        return thread

    def request_stop(self):
        app = self.app
        if app is not None:
            app.exit_event.set()
            executor = app.task_executor
            if executor is not None:
                executor.stop_current_task()

    def execute(self, task, control, *, observe=None, on_stop=None):
        control.begin()
        done = threading.Event()

        def watch():
            control.watch(done, self.request_stop, on_stop=on_stop)

        def monitor():
            try:
                while not done.is_set():
                    observe()
                    done.wait(0.2)
            except Exception:
                _log.exception("引擎进度观察失败")

        watcher = self.background(watch)
        if observe is not None:
            self.background(monitor, name="GardenEngineProgress")
        try:
            if control.reason() is None:
                self.app.run_task(task)
        finally:
            reason = control.finish()
            done.set()
            watcher.join()
        thread = getattr(self.app.task_executor, "thread", None)
        if self.app.exit_event.is_set() and isinstance(thread, threading.Thread):
            thread.join()
        return reason

    def close(self) -> None:
        self.tail_stop.set()
        app, self.app = self.app, None
        try:
            if app is not None:
                try:
                    app.quit()
                except Exception:  # noqa: BLE001 - restore process state even if teardown reports an error
                    pass
            for thread in self._threads:
                if thread is not threading.current_thread():
                    thread.join()
        finally:
            if self._saved is not None:
                sys.argv, sys.stdout, sys.stderr = self._saved
                self._saved = None


def _tail_log(
    path: Path,
    start: int,
    on_log: Callable[[str], None],
    stop: threading.Event,
    simplify=simplify_engine_line,
) -> None:
    position = start
    last_message = None
    while not stop.wait(0.3):
        try:
            if not path.is_file():
                continue
            size = path.stat().st_size
            if size < position:
                position = 0
            if size == position:
                continue
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(position)
                for line in handle:
                    message = simplify(line)
                    if not message or message == last_message:
                        continue
                    last_message = message
                    on_log(message)
                position = handle.tell()
        except Exception:  # noqa: BLE001 - tailing must never abort the run
            continue


def _wait_capture_ready(app, stop_requested: Callable[[], bool], timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    executor = app.task_executor
    while True:
        if stop_requested():
            return False
        try:
            capture = app.device_manager.capture_method
            if capture is not None:
                capture.get_frame()
        except Exception:
            pass
        if stop_requested():
            return False
        try:
            connected = executor.connected()
        except Exception:
            connected = False
        if connected:
            # Capture readiness also applies to engines that have no scene.
            scene = getattr(executor, "scene", None)
            notify = getattr(scene, "set_game_capture_ready", None)
            if callable(notify):
                try:
                    notify(True)
                except Exception:
                    _log.warning("无法通知引擎场景截图已就绪", exc_info=True)
            return not stop_requested()
        if time.monotonic() >= deadline:
            return False
        try:
            app.device_manager.refresh()
        except Exception:
            pass
        time.sleep(max(0.0, min(0.3, deadline - time.monotonic())))


def _poll_task_info(
    task,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None,
    stop: threading.Event,
) -> None:
    """Forward meaningful task.info changes (e.g. 当前模块/结果) as log lines."""
    seen: dict = {}
    while not stop.wait(0.4):
        info = getattr(task, "info", None)
        if not isinstance(info, dict):
            continue
        try:
            items = list(info.items())
        except Exception:  # noqa: BLE001
            continue
        for key, value in items:
            if value is None or isinstance(value, (dict, list, tuple)):
                continue
            text = str(value)
            if not text or seen.get(key) == text:
                continue
            seen[key] = text
            key_text = str(key)
            if key_text in ("Log", "Error", "current task"):
                continue
            if _CJK_RE.search(key_text) or key_text in STATUS_INFO_KEYS:
                if len(text) > 160:
                    text = text[:159] + "…"
                on_log(f"{key_text}：{text}")
            if on_status is not None and key_text in STATUS_INFO_KEYS:
                try:
                    on_status(text if key_text in ("结果", "阶段") else f"{key_text}：{text}")
                except Exception:  # noqa: BLE001
                    pass


def require_task_config(task, expected_class, expected):
    """关键参数必须在真正执行的实例上生效，包括静默拒写的配置容器。"""
    if type(task).__name__ != expected_class:
        raise ValueError(f"任务实例不匹配，已取消执行：{expected_class}")
    for key, value in expected.items():
        actual = task.config.get(key)
        if type(actual) is not type(value) or actual != value:
            raise ValueError(f"无法确认任务设置「{key}」，已取消执行")


def run_headless_task(
    *,
    label: str,
    task_class,
    config: dict,
    prepare,
    on_log: Callable[[str], None],
    stop_requested: Callable[[], bool],
    log_path: Path,
    on_status: Callable[[str], None] | None = None,
    max_seconds: float = 0,
    idle_timeout: float = 0,
    entry=None,
    simplify_log=simplify_engine_line,
    before_ready=None,
    observe=None,
    report_info=True,
) -> dict:
    """Open, prepare, wait for capture, execute, and release one engine session."""
    from garden_pilot.run_timing import TaskTiming

    timing = TaskTiming()
    timing.enter("引擎加载")
    result = {"ok": False, "stopped": False, "error": "", "info": {}, "timings": timing.samples}
    session = HeadlessEngineSession(config, entry=entry)
    control = RunControl(stop_requested, max_seconds=max_seconds, idle_timeout=idle_timeout)

    def log(message):
        control.activity()
        on_log(message)

    def interrupted(reason):
        if reason is StopReason.CANCELLED:
            result["stopped"] = True
        elif reason is not None:
            result["error"] = reason.value
            result["timeout"] = reason is StopReason.DEADLINE
        return reason is not None

    def announce_stop(reason):
        if reason is not StopReason.CANCELLED:
            on_log(f"{label}：{reason.value}")

    try:
        if interrupted(control.reason()):
            return result
        log_path.parent.mkdir(parents=True, exist_ok=True)
        app = session.open()
        if interrupted(control.reason()):
            return result
        task = app.get_task(task_class)[0]
        prepare(task, app)
        if interrupted(control.reason()):
            return result
        task._garden_preview_receipt = None
        task._garden_phase = timing.enter
        app.task_executor._garden_phase = timing.enter
        timing.enter("连接窗口")
        app.start_runtime()
        if before_ready is not None and control.reason() is None:
            before_ready(session, app)
        ready = _wait_capture_ready(app, stop_requested)
        if interrupted(control.reason()):
            return result
        if not ready:
            result["error"] = "未连接游戏窗口"
            on_log(f"{label}未连接游戏窗口，请先启动游戏并保持窗口可见")
            return result
        start = log_path.stat().st_size if log_path.is_file() else 0
        session.background(_tail_log, log_path, start, log, session.tail_stop, simplify_log,
                           name="GardenEngineLog")
        if report_info:
            session.background(_poll_task_info, task, log, on_status, session.tail_stop, name="GardenEngineInfo")
        poll = observe(task, app, log) if observe is not None else None
        log(f"{label} 开始执行")
        timing.enter("任务准备与执行")
        reason = session.execute(task, control, observe=poll, on_stop=announce_stop)
        result["info"] = dict(getattr(task, "info", {}) or {})
        result["preview_receipt"] = task._garden_preview_receipt
        if interrupted(reason):
            return result
        error = str(getattr(task, "_fatal_error", "") or task_error(task))
        if error:
            result["error"] = error
            on_log(f"{label}未完成：{error}")
            return result
        result["ok"] = True
        return result
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        if not result["stopped"] and not result["error"] and not interrupted(control.reason()):
            result["error"] = str(exc)
            on_log(f"{label}引擎任务失败：{exc}")
        return result
    finally:
        timing.enter("引擎退出")
        session.close()
        timing.enter()
