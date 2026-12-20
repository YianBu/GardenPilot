"""Child-process entry point for the 二重螺旋 engine.

GardenPilot runs the engine in its own Python process because the desktop
scripts and GardenPilot use different interpreters (the scripts need
Playwright for the cloud client). The parent talks to this process through
three small files: a stop flag, a preview JPEG and a JSON status snapshot.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = REPO_ROOT / "garden_pilot" / "runtime"
for path in (str(REPO_ROOT), str(RUNTIME_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

PREVIEW_INTERVAL = 0.6
PREVIEW_MAX_WIDTH = 800


def _write_json(path: Path, payload: dict) -> None:
    target = path.with_name(
        path.name + f".{os.getpid()}.{threading.get_ident()}.tmp"
    )
    try:
        target.write_text(
            json.dumps(payload, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        os.replace(target, path)
    except OSError:
        pass


def _jsonable(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return str(value)


def _run_task_keep_runtime(app, task, stop_file, done) -> None:
    """顺序执行多个任务，但不让每个任务结束时结束整个引擎运行时。

    gpcore 的 app.run_task 在任务结束后会设置 exit_event 并销毁 TaskExecutor，
    每日的入口/战斗/领奖因此不能连续调用 app.run_task。
    """
    started = app.headless_app.start_controller.do_start(task, exit_after=False)
    if not started:
        raise RuntimeError(f"启动任务失败：{getattr(task, 'name', task)}")
    while not done.is_set() and not stop_file.exists():
        if not task.enabled and app.task_executor.current_task is not task:
            return
        time.sleep(0.2)


def _task_error(task) -> str:
    try:
        info = getattr(task, "info", None) or {}
        return str(info.get("Error") or "")
    except Exception:
        return ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--stop-file", required=True)
    parser.add_argument("--frame-file", required=True)
    parser.add_argument("--status-file", required=True)
    parser.add_argument("--close-on-finish", action="store_true")
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()

    stop_file = Path(args.stop_file).resolve()
    frame_file = Path(args.frame_file).resolve()
    status_file = Path(args.status_file).resolve()

    from garden_pilot.dna.engine_config import TASK_DEFS, build_config, ensure_home

    if args.task not in TASK_DEFS:
        _write_json(status_file, {"state": "error", "error": "unknown task"})
        return 3
    label = TASK_DEFS[args.task][2]
    home = ensure_home()
    os.chdir(home)
    if stop_file.exists():
        _write_json(status_file, {"state": "stopped", "task": args.task, "label": label})
        return 0

    done = threading.Event()
    state = {"value": "starting"}

    def set_state(value: str, error: str = "") -> None:
        state["value"] = value
        payload = {"state": value, "task": args.task, "label": label}
        if error:
            payload["error"] = error
        _write_json(status_file, payload)

    app = None
    task = None
    gpcore = None
    success = False
    force_close = False
    original_argv = list(sys.argv)
    try:
        import gpcore as gpcore_module

        gpcore = gpcore_module

        from garden_pilot.dna.engine_config import ENGINE_LOG
        from garden_pilot.dna.runtime import browser_resolution_lock

        set_state("starting")
        # gpcore parses sys.argv for its own -t/--task option; hide the parent
        # harness arguments while it initialises.
        sys.argv = [str(REPO_ROOT / "garden_pilot" / "dna" / "engine_main.py")]
        app = gpcore.GPCore(build_config())
        device_manager = app.device_manager
        if device_manager is not None:
            # 云游戏任务必须走浏览器采集；即使没有 devices.json 也强制选浏览器。
            device_manager.config["preferred"] = "browser"
            device_manager.config["capture"] = "browser"
            try:
                device_manager.config.save_file()
            except Exception:
                pass
        module_name, class_name, _ = TASK_DEFS[args.task]
        import importlib

        task_class = getattr(importlib.import_module(module_name), class_name)
        task = app.get_onetime_task(task_class)
        task_holder = {"task": task}
        app.start_runtime()
        set_state("running")

        def status_worker() -> None:
            lock_start = 0.0
            last_payload = None
            while not done.wait(0.5):
                current = task_holder.get("task")
                info = getattr(current, "info", None) or {}
                payload = {
                    "state": state["value"],
                    "task": args.task,
                    "label": label,
                    "info": _jsonable(info),
                    "stage": str(info.get("current task") or state["value"]),
                }
                if payload != last_payload:
                    last_payload = payload
                    _write_json(status_file, payload)
                capture = getattr(app.device_manager, "capture_method", None)
                if capture is not None and time.time() >= lock_start:
                    lock_start = time.time() + 5.0
                    try:
                        from garden_pilot.dna.engine_config import RESOLUTION

                        if not getattr(app, "_dna_resolution_stop", None):
                            stop_event = browser_resolution_lock(RESOLUTION)(capture)
                            app._dna_resolution_stop = stop_event
                            if done.is_set():
                                stop_event.set()
                    except Exception:
                        pass

        def frame_worker() -> None:
            import cv2

            last_frame = None
            while not done.wait(PREVIEW_INTERVAL):
                executor = getattr(app, "task_executor", None)
                frame = getattr(executor, "_last_frame", None) if executor else None
                if frame is None or frame is last_frame:
                    continue
                last_frame = frame
                try:
                    height, width = frame.shape[:2]
                    if width > PREVIEW_MAX_WIDTH:
                        preview = cv2.resize(
                            frame,
                            (PREVIEW_MAX_WIDTH, max(1, int(height * PREVIEW_MAX_WIDTH / width))),
                            interpolation=cv2.INTER_AREA,
                        )
                    else:
                        preview = frame
                    ok, encoded = cv2.imencode(
                        ".jpg", preview, [int(cv2.IMWRITE_JPEG_QUALITY), 70]
                    )
                    if not ok:
                        continue
                    target = frame_file.with_suffix(frame_file.suffix + ".tmp")
                    encoded.tofile(str(target))
                    os.replace(target, frame_file)
                except Exception:
                    continue

        def stop_worker() -> None:
            while not done.wait(0.25):
                if not stop_file.exists():
                    continue
                set_state("stopping")
                # 手动停止只结束任务和引擎进程，云游戏 Edge 窗口保留。
                capture = getattr(
                    getattr(app, "device_manager", None), "capture_method", None
                )
                if capture is not None:
                    try:
                        capture.keep_browser_on_close = True
                    except Exception:
                        pass
                try:
                    app.task_executor.stop_current_task()
                except Exception:
                    pass
                try:
                    app.quit()
                except Exception:
                    pass
                done.set()
                return

        workers = [status_worker, stop_worker]
        if args.preview:
            workers.insert(1, frame_worker)
        for worker in workers:
            threading.Thread(target=worker, daemon=True).start()

        print("云游戏引擎已初始化，等待 Edge 页面就绪…", flush=True)
        print("首次运行若停在登录页，请在弹出的 Edge 里登录一次；登录状态会保存在本机。", flush=True)

        if args.task == "dna_daily":
            from garden_pilot.dna.engine.daily import (
                DnaBardPoemClaimTask,
                DnaDailyClaimTask,
                DnaGuildClaimTask,
                MODE_DEFENCE,
                MODE_HEDGE,
            )
            from garden_pilot.dna.engine.defence import Auto65ArtifactTask_Fast
            from garden_pilot.dna.engine.hedge import AutoHedge
            from garden_pilot.dna.settings import DEFENCE as DNA_DEFENCE
            from garden_pilot.dna.settings import HEDGE as DNA_HEDGE
            from garden_pilot.dna.settings import load_settings as load_dna_settings

            dna_settings = load_dna_settings()
            force_close = bool(dna_settings.exit_after)
            target_modes = [
                MODE_HEDGE if target == DNA_HEDGE else MODE_DEFENCE
                for target in (dna_settings.targets or [DNA_HEDGE])
            ]

            entry = task
            for target_mode in target_modes:
                completed = False
                for attempt in range(1, 6):
                    if stop_file.exists():
                        set_state("stopped")
                        return
                    entry.forced_mode = target_mode
                    entry.daily_mode = None
                    entry.recovering = attempt > 1
                    task_holder["task"] = entry
                    label = "避险" if target_mode == MODE_HEDGE else "扼守"
                    set_state(f"每日入口 {label} {attempt}/5")
                    try:
                        _run_task_keep_runtime(app, entry, stop_file, done)
                    except Exception as error:  # noqa: BLE001 - retry below
                        print(f"每日入口第 {attempt} 次失败：{error}", flush=True)
                    if _task_error(entry):
                        print(f"每日入口第 {attempt} 次报错：{_task_error(entry)}", flush=True)
                    if stop_file.exists():
                        set_state("stopped")
                        return
                    mode = entry.daily_mode
                    if mode != target_mode:
                        print(f"每日入口第 {attempt} 次目标模式不符，重试", flush=True)
                        continue
                    combat_class = AutoHedge if mode == MODE_HEDGE else Auto65ArtifactTask_Fast
                    combat = app.get_onetime_task(combat_class)
                    combat.daily_round_limit = 3
                    combat.daily_done = False
                    combat.daily_rounds = 0
                    combat._daily_settlement_counted = False
                    if mode == MODE_DEFENCE:
                        combat.config["轮次"] = 3
                    task_holder["task"] = combat
                    set_state(f"每日战斗 {label} {attempt}/5")
                    watchdog_stop = threading.Event()

                    def combat_watchdog(current_combat=combat,
                                        stop_event=watchdog_stop) -> None:
                        deadline = time.time() + 240
                        while not done.wait(1):
                            if stop_event.is_set() or stop_file.exists():
                                return
                            if getattr(current_combat, "daily_done", False):
                                return
                            if time.time() >= deadline:
                                print("每日战斗超过 240 秒，结束本轮并重试", flush=True)
                                try:
                                    app.task_executor.stop_current_task()
                                except Exception:
                                    pass
                                return

                    threading.Thread(target=combat_watchdog, daemon=True).start()
                    try:
                        _run_task_keep_runtime(app, combat, stop_file, done)
                    except Exception as error:  # noqa: BLE001 - retry below
                        print(f"每日战斗第 {attempt} 次异常：{error}", flush=True)
                    finally:
                        watchdog_stop.set()
                    if stop_file.exists():
                        set_state("stopped")
                        return
                    if getattr(combat, "daily_done", False):
                        completed = True
                        break
                    print(f"每日战斗第 {attempt} 次未打满 3 轮，重试", flush=True)
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:
                        pass

                if not completed:
                    raise RuntimeError(f"每日{label}重试 5 次仍未完成")

            claim = app.get_onetime_task(DnaDailyClaimTask)
            task_holder["task"] = claim
            set_state("每日领奖")
            for claim_attempt in range(3):
                if stop_file.exists():
                    set_state("stopped")
                    return
                try:
                    _run_task_keep_runtime(app, claim, stop_file, done)
                    break
                except Exception as error:  # noqa: BLE001 - retry claim
                    print(f"每日领奖第 {claim_attempt + 1} 次失败：{error}", flush=True)
                    if claim_attempt == 2:
                        raise
            if _task_error(claim):
                raise RuntimeError(_task_error(claim))

            bard = app.get_onetime_task(DnaBardPoemClaimTask)
            task_holder["task"] = bard
            set_state("吟游诗集领奖")
            for bard_attempt in range(3):
                if stop_file.exists():
                    set_state("stopped")
                    return
                try:
                    _run_task_keep_runtime(app, bard, stop_file, done)
                    break
                except Exception as error:  # noqa: BLE001 - retry claim
                    print(f"吟游诗集领奖第 {bard_attempt + 1} 次失败：{error}", flush=True)
                    if bard_attempt == 2:
                        raise
            if _task_error(bard):
                raise RuntimeError(_task_error(bard))

            guild = app.get_onetime_task(DnaGuildClaimTask)
            task_holder["task"] = guild
            set_state("协会领奖")
            for guild_attempt in range(3):
                if stop_file.exists():
                    set_state("stopped")
                    return
                try:
                    _run_task_keep_runtime(app, guild, stop_file, done)
                    break
                except Exception as error:  # noqa: BLE001 - retry claim
                    print(f"协会领奖第 {guild_attempt + 1} 次失败：{error}", flush=True)
                    if guild_attempt == 2:
                        raise
            if _task_error(guild):
                raise RuntimeError(_task_error(guild))

            if "mijin" in dna_settings.extra_tasks and datetime.now().weekday() == 0:
                from garden_pilot.dna.engine.mijin import DnaMijinWeeklyTask

                weekly = app.get_onetime_task(DnaMijinWeeklyTask)
                task_holder["task"] = weekly
                set_state("周一检查迷津进度")
                try:
                    _run_task_keep_runtime(app, weekly, stop_file, done)
                except Exception as error:  # noqa: BLE001 - daily already finished
                    print(f"周一迷津检查失败：{error}", flush=True)
                if stop_file.exists():
                    set_state("stopped")
                    return
                weekly_error = _task_error(weekly)
                if weekly_error:
                    print(f"周一迷津检查报错：{weekly_error}", flush=True)
            success = True
        elif args.task == "dna_mijin":
            from garden_pilot.dna.engine.daily import DnaClientEntryTask

            entry = app.get_onetime_task(DnaClientEntryTask)
            task_holder["task"] = entry
            set_state("迷津：启动云游戏并进入大世界")
            _run_task_keep_runtime(app, entry, stop_file, done)
            if stop_file.exists():
                set_state("stopped")
                return
            if _task_error(entry):
                raise RuntimeError(_task_error(entry))
            task_holder["task"] = task
            set_state("迷津：开始自动迷津")
            _run_task_keep_runtime(app, task, stop_file, done)
            success = not stop_file.exists() and not _task_error(task)
        else:
            app.run_task(task)
            success = not stop_file.exists() and not _task_error(task)
        task = task_holder.get("task", task)
        error = ""
        info = getattr(task, "info", None) or {}
        try:
            error = str(info.get("Error") or "")
        except Exception:
            error = ""
        if stop_file.exists():
            set_state("stopped")
            return 0
        if error:
            set_state("error", error)
            return 2
        set_state("finished")
        return 0
    except Exception as exc:  # noqa: BLE001 - reported to the parent
        traceback.print_exc()
        set_state("error", str(exc))
        return 2
    finally:
        done.set()
        resolution_stop = getattr(app, "_dna_resolution_stop", None) if app is not None else None
        if resolution_stop is not None:
            try:
                resolution_stop.set()
            except Exception:
                pass
        sys.argv = original_argv
        if app is not None:
            if stop_file.exists():
                # 手动停止：保留云游戏窗口，只断开引擎与浏览器的连接。
                capture = getattr(
                    getattr(app, "device_manager", None), "capture_method", None
                )
                if capture is not None:
                    try:
                        capture.keep_browser_on_close = True
                    except Exception:
                        pass
            close_allowed = bool(
                (args.close_on_finish or force_close)
                and success
                and not stop_file.exists()
            )
            try:
                # 只有计划任务正常跑完才关闭云游戏；手动停止、报错都保留窗口。
                if close_allowed:
                    capture = getattr(app.device_manager, "capture_method", None)
                    if capture is not None:
                        capture.close()
            except Exception:
                pass
            try:
                app.quit()
            except Exception:
                pass
            my_app = (
                getattr(gpcore.og, "my_app", None)
                if app is not None and gpcore is not None
                else None
            )
            if my_app is not None:
                try:
                    my_app.stop()
                except Exception:
                    pass


if __name__ == "__main__":
    raise SystemExit(main())
