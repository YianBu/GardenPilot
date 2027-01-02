"""Run the 二重螺旋 engine in a helper Python process.

The desktop scripts run on a Python 3.13 install that has Playwright for the
cloud client; GardenPilot runs on its own interpreter. The engine therefore
gets its own process, and progress comes back through the engine log, a
status JSON file and periodic preview frames.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

from ..paths import APP_DIR, LOG_DIR
from ..runtime.engine.control import RunControl, StopReason
from ..runtime.engine.headless import _tail_log
from .engine_config import DNA_DIR, ENGINE_HOME, ENGINE_LOG, TASK_DEFS

_RUN_LOCK = threading.Lock()
_PYTHON_CACHE: str | None = None

_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} (?P<level>[A-Z]+) "
    r"(?P<thread>\S+) (?P<logger>[\w.]+):(?P<message>.*)$"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_NOISE_RE = re.compile(
    r"wait_until timeout|find_one_feature|find_feature|read_from_json"
    r"|FrameSource|capture method|use WGC|start_device|do_start"
    r"|update_capture|do_update_window_size|Width and height changed"
    r"|template|FeatureSet|screenshot saved|GardenPilot init|do_init"
    r"|gpu_driver_settings|async infer|onnxocr init|ocr_lib init"
    r"|start execute|queued onetime_task|run one-time task"
    r"|task finished without ui|install headless"
)


def simplify_engine_line(line: str) -> str | None:
    text = line.strip()
    if not text:
        return None
    match = _LINE_RE.match(text)
    if match is None:
        return text[:220] if _CJK_RE.search(text) else None
    level = match.group("level")
    message = match.group("message").strip()
    if not message or _NOISE_RE.search(message):
        return None
    if "check_monthly_card" in message and "ret True" in message:
        # 二重螺旋进入大世界时识别到小月卡弹窗并点击，每日页据此点亮「月卡」步骤。
        return "发现月卡提示，点击领取"
    if level not in ("WARNING", "ERROR") and not _CJK_RE.search(message):
        return None
    return message[:220]


_PROBE_CODE = (
    "import importlib.util as u; "
    "print(u.find_spec('playwright') is not None, u.find_spec('windows_capture') is not None)"
)


def _python_capabilities(candidate: str) -> tuple[bool, bool]:
    """(has playwright, has windows_capture) for the DNA engine interpreter."""
    if not candidate or not Path(candidate).is_file():
        return False, False
    try:
        result = subprocess.run(
            [candidate, "-c", _PROBE_CODE],
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        parts = result.stdout.split()
        if result.returncode != 0 or len(parts) != 2:
            return False, False
        return parts[0] == "True", parts[1] == "True"
    except Exception:
        return False, False


def find_dna_python() -> str:
    global _PYTHON_CACHE
    if _PYTHON_CACHE:
        return _PYTHON_CACHE
    candidates = [
        os.environ.get("GARDENPILOT_DNA_PYTHON", ""),
        sys.executable,
    ]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(
            str(Path(local) / "Programs" / "Python" / "Python313" / "python.exe")
        )
    for name in ("python.exe", "python3.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    seen = set()
    fallback = None
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        playwright, window_capture = _python_capabilities(candidate)
        if playwright and window_capture:
            _PYTHON_CACHE = candidate
            return candidate
        if playwright and fallback is None:
            fallback = candidate
    if fallback is not None:
        # 没有带 windows-capture 的解释器时仍使用带 playwright 的版本，
        # 由引擎启动时报出明确的截图方式缺失原因。
        _PYTHON_CACHE = fallback
        return fallback
    raise RuntimeError(
        "没有找到带 Playwright 的 Python。请为二重螺旋安装 playwright 与 windows-capture"
        "（pip install playwright windows-capture），或用环境变量 GARDENPILOT_DNA_PYTHON 指定解释器。"
    )


def _read_json(path: Path) -> dict | None:
    try:
        raw = path.read_text(encoding="utf-8")
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except Exception:
        return None


_STAGE_LABELS = {
    "wait main": "等待进入大世界",
    "in main": "已进入大世界",
}


def _stage_text(value: str) -> str:
    text = str(value or "").strip()
    return _STAGE_LABELS.get(text.lower(), text)


def run_dna_task(
    task_key: str,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None = None,
    on_frame: Callable[[object], None] | None = None,
    stop_check: Callable[[], bool] | None = None,
    close_on_finish: bool = False,
    results: list | None = None,
    skip_steps: list[str] | tuple[str, ...] = (),
) -> bool:
    if task_key not in TASK_DEFS:
        on_log(f"未知的二重螺旋任务：{task_key}")
        return False
    if not _RUN_LOCK.acquire(blocking=False):
        on_log("二重螺旋引擎已在运行，请先停止当前任务")
        return False
    try:
        return _run_locked(
            task_key, on_log, on_status, on_frame, stop_check, close_on_finish, results,
            skip_steps=skip_steps,
        )
    finally:
        _RUN_LOCK.release()


def _run_locked(
    task_key: str,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None,
    on_frame: Callable[[object], None] | None,
    stop_check: Callable[[], bool] | None,
    close_on_finish: bool,
    results: list | None = None,
    skip_steps: list[str] | tuple[str, ...] = (),
) -> bool:
    label = TASK_DEFS[task_key][2]
    control = RunControl(stop_check or (lambda: False))
    if control.reason() is StopReason.CANCELLED:
        return False
    if getattr(sys, "frozen", False):
        entry = [sys.executable, "--dna-engine"]
    else:
        try:
            python = find_dna_python()
        except RuntimeError as exc:
            on_log(str(exc))
            return False
        entry = [python, "-u", str(DNA_DIR / "engine_main.py")]

    run_dir = LOG_DIR / "dna_runtime"
    run_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    stop_file = run_dir / f"stop_{token}.flag"
    frame_file = run_dir / f"frame_{token}.jpg"
    status_file = run_dir / f"status_{token}.json"
    for path in (stop_file, frame_file, status_file, status_file.with_suffix(".ack")):
        try:
            path.unlink()
        except OSError:
            pass

    engine_log_start = ENGINE_LOG.stat().st_size if ENGINE_LOG.is_file() else 0
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        item for item in (str(APP_DIR), env.get("PYTHONPATH", "")) if item
    )
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    command = [
        *entry,
        "--task",
        task_key,
        "--stop-file",
        str(stop_file),
        "--frame-file",
        str(frame_file),
        "--status-file",
        str(status_file),
    ]
    if close_on_finish:
        command.append("--close-on-finish")
    skip = [str(step).strip() for step in (skip_steps or ()) if str(step).strip()]
    if skip:
        command.extend(["--skip", ",".join(skip)])
    if on_frame is not None:
        command.append("--preview")
    on_log(f"二重螺旋引擎：{label} 开始（云游戏 Edge 会自动启动）")
    on_log(f"二重螺旋引擎：执行入口 {entry[0]}")

    done = threading.Event()
    tail_stop = threading.Event()
    tail_thread = threading.Thread(
        target=_tail_log,
        args=(ENGINE_LOG, engine_log_start, on_log, tail_stop, simplify_engine_line),
        daemon=True,
    )
    tail_thread.start()

    process = None
    final_status: dict = {}
    try:
        process = subprocess.Popen(
            command,
            cwd=str(ENGINE_HOME),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        control.begin()

        def stdout_reader() -> None:
            try:
                assert process.stdout is not None
                for line in process.stdout:
                    if done.is_set():
                        return
                    text = line.strip()
                    if text and _CJK_RE.search(text) and not _NOISE_RE.search(text):
                        on_log(text[:220])
            except Exception:
                pass

        threading.Thread(target=stdout_reader, daemon=True).start()

        last_seq = 0
        last_status: dict = {}
        last_info: dict = {}
        last_frame_mtime = 0.0
        stop_sent_at = None
        if on_frame is not None:
            import cv2
            import numpy as np
        while not done.wait(0.25):
            status = _read_json(status_file)
            if (status and status.get("run") == status_file.stem and status.get("task") == task_key
                    and status.get("seq", 0) > last_seq):
                last_seq = status["seq"]
                if status.get("state") == "finished" and control.reason() is None:
                    status_file.with_suffix(".ack").touch()
                stage = _stage_text(status.get("stage", ""))
                state = status.get("state")
                if stage and stage != last_status.get("stage"):
                    last_status["stage"] = stage
                    if on_status is not None:
                        try:
                            on_status(stage)
                        except Exception:
                            pass
                    on_log(f"步骤：{stage}")
                info = status.get("info") or {}
                if isinstance(info, dict):
                    for key, value in info.items():
                        if key in ("current task",) or value in ("", None):
                            continue
                        if not isinstance(value, (str, int, float, bool)):
                            continue
                        if last_info.get(key) == value:
                            continue
                        last_info[key] = value
                        if _CJK_RE.search(str(key)):
                            on_log(f"{key}：{value}")
                if state == "error" and status.get("error"):
                    last_status["error"] = str(status.get("error"))

            if frame_file.is_file() and on_frame is not None:
                try:
                    mtime = frame_file.stat().st_mtime
                    if mtime > last_frame_mtime:
                        last_frame_mtime = mtime
                        data = np.fromfile(str(frame_file), dtype=np.uint8)
                        frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
                        if frame is not None:
                            on_frame(frame)
                except Exception:
                    pass

            stopping = control.reason() is StopReason.CANCELLED
            if process.poll() is not None:
                break
            if stopping and stop_sent_at is None:
                stop_sent_at = time.monotonic()
                try:
                    stop_file.write_text("1", encoding="utf-8")
                except OSError:
                    pass
                on_log(f"二重螺旋：正在停止 {label}…")
            if stop_sent_at is not None and time.monotonic() - stop_sent_at >= 30:
                on_log(
                    f"二重螺旋：{label} 未在 30 秒内退出，只结束引擎进程，"
                    "保留云游戏窗口"
                )
                _terminate_process_only(process)
                break

        code = process.wait()
        reason = control.finish()
    except Exception as exc:  # noqa: BLE001 - reported to the task log
        on_log(f"二重螺旋引擎启动失败：{exc}")
        if process is not None:
            _terminate_process_only(process)
        return False
    finally:
        done.set()
        tail_stop.set()
        tail_thread.join(timeout=1)
        final_status = _read_json(status_file) or {}
        for path in (stop_file, frame_file, status_file, status_file.with_suffix(".ack")):
            try:
                path.unlink()
            except OSError:
                pass

    valid = (final_status.get("run") == status_file.stem and final_status.get("task") == task_key
             and final_status.get("seq", 0) >= max(1, last_seq))
    rows = final_status.get("results", []) if valid else []
    if results is not None:
        results.extend(rows)
    if reason is StopReason.CANCELLED:
        on_log(f"二重螺旋：{label} 已停止")
        return False
    error = str(final_status.get("error") or last_status.get("error") or "").strip()
    if (code == 0 and not error and valid and final_status.get("state") == "finished"
            and rows and all(row["outcome"] in ("success", "already", "empty") for row in rows)):
        from ..results import confirm_weekly

        for row in rows:
            if task_key == "dna_daily" and row["key"] == "dna_mijin" and row.get("outcome") in ("success", "already"):
                confirm_weekly(row)
        on_log(f"二重螺旋：{label} 已完成")
        return True
    stage = last_status.get("stage", "")
    reason = error or ("缺少有效的结束回执" if not valid or not rows else "未确认全部步骤完成")
    on_log(f"二重螺旋：{label} 未完成 - {reason}（退出码 {code}，最后阶段：{stage or '未知'}）")
    return False


def _terminate_process_only(process: subprocess.Popen) -> None:
    """手动停止兜底：只结束 Python 引擎，不连同 Edge/云游戏一起杀掉。"""
    if process.poll() is not None:
        return
    try:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
    finally:
        # Child exit is the boundary for releasing this step to the next game.
        process.wait()
