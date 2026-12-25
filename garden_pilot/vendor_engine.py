"""Shared host for running vendored script-framework game engines headlessly.

New game vendors (蓝色星原 ``ap_engine`` / 白银之城 ``sp_engine``) are full
upstream projects running on GardenPilot's ``gpcore`` runtime.  This module
owns the process-wide pieces both modules need: creating one headless
``GPCore`` session, forwarding the engine log to GardenPilot's task log,
stopping/timeout handling and reading back the task error.
"""

from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable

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


class HeadlessEngineSession:
    """Own process-global gpcore state for one headless engine run."""

    def __init__(self, config: dict) -> None:
        self.config = dict(config)
        self.app = None
        self._stdout = None
        self._stderr = None
        self._argv = None

    def open(self):
        import gpcore  # noqa: PLC0415 - only available after sys.path setup

        self._stdout, self._stderr = sys.stdout, sys.stderr
        self._argv = list(sys.argv)
        sys.stdout = _EngineSink()
        sys.stderr = _EngineSink()
        sys.argv = [str(self.config.get("log_file") or "garden_pilot_engine")]
        try:
            self.app = gpcore.GPCore(self.config)
        except BaseException:
            self.close()
            raise
        return self.app

    def _restore(self) -> None:
        if self._argv is not None:
            sys.argv = self._argv
            self._argv = None
        if self._stdout is not None:
            sys.stdout, sys.stderr = self._stdout, self._stderr
            self._stdout = self._stderr = None

    def close(self) -> None:
        self._restore()
        if self.app is not None:
            try:
                self.app.quit()
            except Exception:  # noqa: BLE001 - best effort teardown
                pass
            self.app = None


def _tail_log(
    path: Path,
    start: int,
    on_log: Callable[[str], None],
    stop: threading.Event,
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
                    message = simplify_engine_line(line)
                    if not message or message == last_message:
                        continue
                    last_message = message
                    on_log(message)
                position = handle.tell()
        except Exception:  # noqa: BLE001 - tailing must never abort the run
            continue


def _wait_capture_ready(app, on_log: Callable[[str], None], timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            method = app.device_manager.capture_method
            if method is not None:
                frame = method.get_frame()
                if frame is not None and getattr(frame, "size", 0):
                    break
            if app.task_executor.connected():
                break
            app.device_manager.refresh()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
    try:
        if app.task_executor.connected():
            app.task_executor.scene.set_game_capture_ready(True)
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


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
) -> dict:
    """Create a headless gpcore app, prepare one vendored task and run it.

    Returns ``{"ok": bool, "stopped": bool, "error": str, "info": dict}``.
    """
    result = {"ok": False, "stopped": False, "error": "", "info": {}}
    session = HeadlessEngineSession(config)
    tail_stop = threading.Event()
    info_stop = threading.Event()
    finished = threading.Event()
    watchdog_stopped = threading.Event()
    last_activity = [time.time()]
    original_on_log = on_log

    def _activity_log(message: str) -> None:
        last_activity[0] = time.time()
        original_on_log(message)

    on_log = _activity_log
    app = None
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        app = session.open()
        task = app.get_task(task_class)[0]
        prepare(task, app)
        app.start_runtime()
        if not _wait_capture_ready(app, on_log):
            if not app.task_executor.connected():
                on_log(f"{label}未连接游戏窗口，请先启动游戏并保持窗口可见")
                result["error"] = "未连接游戏窗口"
                return result
        start = log_path.stat().st_size if log_path.is_file() else 0
        threading.Thread(
            target=_tail_log, args=(log_path, start, on_log, tail_stop), daemon=True
        ).start()
        threading.Thread(
            target=_poll_task_info,
            args=(task, on_log, on_status, info_stop),
            daemon=True,
        ).start()
        deadline = time.time() + max_seconds if max_seconds and max_seconds > 0 else None

        def watchdog() -> None:
            while not finished.is_set():
                if idle_timeout and idle_timeout > 0 and time.time() - last_activity[0] > idle_timeout:
                    on_log(f"{label} 已 {int(idle_timeout // 60)} 分钟没有进度，自动结束当前任务")
                    watchdog_stopped.set()
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        app.quit()
                    except Exception:  # noqa: BLE001
                        pass
                    return
                timed_out = deadline is not None and time.time() >= deadline
                if stop_requested() or timed_out:
                    if timed_out:
                        on_log(f"{label}达到设定运行时长")
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        app.quit()
                    except Exception:  # noqa: BLE001
                        pass
                    return
                time.sleep(0.2)

        threading.Thread(target=watchdog, daemon=True).start()
        on_log(f"{label} 开始执行")
        app.run_task(task)
        result["info"] = dict(getattr(task, "info", {}) or {})
        if stop_requested():
            result["stopped"] = True
            return result
        if watchdog_stopped.is_set():
            result["error"] = "长时间无进度中止"
            return result
        error = str(getattr(task, "_fatal_error", "") or task_error(task))
        if error:
            result["error"] = error
            on_log(f"{label}未完成：{error}")
            return result
        result["ok"] = True
        return result
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        if stop_requested():
            result["stopped"] = True
            on_log(f"{label}已停止")
        else:
            result["error"] = str(exc)
            on_log(f"{label}引擎任务失败：{exc}")
        return result
    finally:
        finished.set()
        tail_stop.set()
        info_stop.set()
        session.close()
