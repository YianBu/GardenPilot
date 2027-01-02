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
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(REPO_ROOT))

from garden_pilot.runtime.engine.scope import prepare_runtime
from garden_pilot.weekly import week_key, weekly_due
from garden_pilot.results import result
from garden_pilot.run_timing import TaskTiming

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
        return str(getattr(task, "_fatal_error", None) or info.get("Error") or "")
    except Exception:
        return ""


def _quit_runtime(app, *, close_requested: bool, stopped: bool) -> None:
    # app.quit() 经设备管理器关闭采集会话。任务报错也要执行退出设置，手动停止优先。
    capture = getattr(getattr(app, "device_manager", None), "capture_method", None)
    if capture is not None:
        capture.keep_browser_on_close = stopped or not close_requested
        if not capture.keep_browser_on_close:
            print("任务结束，正在关闭二重螺旋云游戏窗口。", flush=True)
    try:
        app.quit()
    except Exception as exc:
        print(f"退出二重螺旋引擎失败：{exc}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True)
    parser.add_argument("--stop-file", required=True)
    parser.add_argument("--frame-file", required=True)
    parser.add_argument("--status-file", required=True)
    parser.add_argument("--close-on-finish", action="store_true")
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--skip", default="")
    args = parser.parse_args()
    skip_steps = {
        part.strip() for part in str(args.skip or "").split(",") if part.strip()
    }
    run_week = week_key()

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
    state = {"value": "starting", "seq": 0}
    rows = []
    status_lock = threading.Lock()

    def publish(payload, *, progress=False):
        with status_lock:
            if state["value"] in ("finished", "error", "stopped"):
                return
            if progress and payload["state"] != state["value"]:
                return
            state["value"] = payload["state"]
            state["seq"] += 1
            _write_json(status_file, dict(payload, seq=state["seq"], run=status_file.stem,
                                          results=list(rows)))

    def set_state(value: str, error: str = "") -> None:
        publish({"state": value, "task": args.task, "label": label, "error": error})

    app = None
    task = None
    gpcore = None
    success = False
    force_close = False
    original_argv = list(sys.argv)
    try:
        prepare_runtime()
        import gpcore as gpcore_module

        gpcore = gpcore_module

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
            device_manager.config["chosen"] = "browser"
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
                    publish(payload, progress=True)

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

        def run_mijin(weekly):
            started, tick = datetime.now(), time.monotonic()
            task_holder["task"] = weekly
            timing = TaskTiming()
            timing.enter("迷津进度核对")
            weekly.record_phase = timing.enter
            weekly.weekly_progress_check = True
            set_state("检查迷津进度")
            try:
                _run_task_keep_runtime(app, weekly, stop_file, done)
                if stop_file.exists():
                    return
                error = _task_error(weekly)
                if error or not weekly.info.get("迷津周常已核验"):
                    raise RuntimeError(error or "迷津周进度或奖励未确认")
            except Exception as exc:
                timing.enter()
                rows.append(dict(result("dna_mijin", "迷津", "uncertain", exc, game="dna", weekly=True,
                                        started=started, seconds=time.monotonic() - tick), timings=timing.samples))
                raise
            timing.enter()
            rows.append(dict(result("dna_mijin", "迷津", "success", "36000/36000，行迹奖励已核验", game="dna",
                                    weekly=True, started=started, seconds=time.monotonic() - tick), timings=timing.samples))

        if args.task == "dna_daily":
            from garden_pilot.dna.engine.daily import (
                DnaBardPoemClaimTask,
                DnaClientEntryTask,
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

            dna_settings = load_dna_settings(strict=True)
            force_close = bool(dna_settings.exit_after)
            target_modes = [
                MODE_HEDGE if target == DNA_HEDGE else MODE_DEFENCE
                for target in (dna_settings.targets or [DNA_HEDGE])
            ]

            claims = (
                ("claim", "今日行程", DnaDailyClaimTask, "daily_claimed"),
                ("bard", "吟游诗集", DnaBardPoemClaimTask, "bard_claimed"),
                ("guild", "协会", DnaGuildClaimTask, "guild_claimed"),
            )
            mijin_scheduled = (
                "mijin" in dna_settings.extra_tasks
                and run_week == week_key()
                and weekly_due("dna_mijin")
            )
            battle_skip = "battle" in skip_steps
            mijin_pending = mijin_scheduled and "mijin" not in skip_steps
            if battle_skip:
                print("夜航手册今日已完成，跳过战斗。", flush=True)
                rows.append(result("battle", "夜航手册", "already", "今日已完成，已跳过", game="dna", seconds=0))
                target_modes = []

            entry = task
            for target_mode in target_modes:
                started, tick = datetime.now(), time.monotonic()
                battle_timing = TaskTiming()
                completed = False
                rounds = 0
                counted = False
                for attempt in range(1, 6):
                    if stop_file.exists():
                        set_state("stopped")
                        return
                    entry.forced_mode = target_mode
                    entry.daily_mode = None
                    entry.recovering = attempt > 1
                    task_holder["task"] = entry
                    label = "避险" if target_mode == MODE_HEDGE else "扼守"
                    battle_timing.enter(f"{label}入口")
                    set_state(f"每日入口 {label} {attempt}/5")
                    try:
                        _run_task_keep_runtime(app, entry, stop_file, done)
                    except Exception as error:
                        print(f"每日入口第 {attempt} 次失败：{error}", flush=True)
                        continue
                    if _task_error(entry):
                        print(f"每日入口第 {attempt} 次报错：{_task_error(entry)}", flush=True)
                        continue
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
                    combat.daily_rounds = rounds
                    combat._daily_settlement_counted = counted
                    if mode == MODE_DEFENCE:
                        combat.config["轮次"] = 3
                    task_holder["task"] = combat
                    battle_timing.enter(f"{label}战斗与结算")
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
                    combat_error = ""
                    try:
                        _run_task_keep_runtime(app, combat, stop_file, done)
                    except Exception as error:  # noqa: BLE001 - retry below
                        combat_error = str(error)
                        print(f"每日战斗第 {attempt} 次异常：{error}", flush=True)
                    finally:
                        watchdog_stop.set()
                    if stop_file.exists():
                        set_state("stopped")
                        return
                    rounds = max(rounds, int(getattr(combat, "daily_rounds", 0)))
                    counted = getattr(combat, "_daily_settlement_counted", False)
                    if getattr(combat, "daily_done", False) and not (combat_error or _task_error(combat)):
                        battle_timing.enter()
                        rows.append(dict(result("battle", label, "success", "已完成 3 轮", game="dna", attempts=attempt,
                                                started=started, seconds=time.monotonic() - tick),
                                         timings=battle_timing.samples))
                        completed = True
                        break
                    print(f"每日战斗第 {attempt} 次未打满 3 轮，重试", flush=True)
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:
                        pass

                if not completed:
                    battle_timing.enter()
                    rows.append(dict(result("battle", label, "failed", "重试后未确认 3 轮", game="dna", attempts=5,
                                            started=started, seconds=time.monotonic() - tick),
                                     timings=battle_timing.samples))
                    raise RuntimeError(f"每日{label}重试 5 次仍未完成")

            claims_pending = [
                key for key, _name, _cls, _flag in claims if key not in skip_steps
            ]
            if battle_skip and (claims_pending or mijin_pending):
                # 战斗已跳过：只要登录进入大世界/主菜单，后续领奖与迷津自行导航。
                client = app.get_onetime_task(DnaClientEntryTask)
                task_holder["task"] = client
                set_state("等待进入大世界")
                _run_task_keep_runtime(app, client, stop_file, done)
                if stop_file.exists():
                    set_state("stopped")
                    return 0
                if _task_error(client):
                    raise RuntimeError(_task_error(client))
                set_state("已进入大世界")

            for index, (key, name, cls, flag) in enumerate(claims):
                if key in skip_steps:
                    print(f"{name}今日已完成，跳过领奖。", flush=True)
                    rows.append(result(key, name, "already", "今日已完成，已跳过", game="dna", seconds=0))
                    continue
                started, tick = datetime.now(), time.monotonic()
                claim = app.get_onetime_task(cls)
                task_holder["task"] = claim
                set_state("每日领奖" if key == "claim" else name + "领奖")
                for attempt in range(1, 4):
                    if stop_file.exists():
                        set_state("stopped")
                        return 0
                    try:
                        claim.info.pop(flag, None)
                        _run_task_keep_runtime(app, claim, stop_file, done)
                        if stop_file.exists():
                            set_state("stopped")
                            return 0
                        error = _task_error(claim)
                        if error or not claim.info.get(flag):
                            raise RuntimeError(error or "缺少领奖确认")
                    except Exception as exc:
                        print(f"{name}第 {attempt} 次未确认：{exc}", flush=True)
                        if attempt < 3 and not claim.info.get(flag) and not getattr(claim, "claim_pending", False):
                            continue
                        rows.append(result(key, name, "uncertain", exc, game="dna", attempts=attempt,
                                           started=started, seconds=time.monotonic() - tick))
                        rows.extend(result(k, n, "blocked", "上一项未核验", game="dna", attempts=0, seconds=0)
                                    for k, n, _, _ in claims[index+1:] if k not in skip_steps)
                        raise
                    rows.append(result(key, name, "success", "领奖流程已核验", game="dna", attempts=attempt,
                                       started=started, seconds=time.monotonic() - tick))
                    break

            if mijin_scheduled:
                if "mijin" in skip_steps:
                    print("迷津今日已完成，跳过。", flush=True)
                    rows.append(result(
                        "dna_mijin", "迷津", "already", "今日已完成，已跳过",
                        game="dna", weekly=True, seconds=0,
                    ))
                else:
                    from garden_pilot.dna.engine.mijin import DnaMijinWeeklyTask
                    from garden_pilot.dna.settings import load_mijin_task_config

                    weekly = app.get_onetime_task(DnaMijinWeeklyTask)
                    # 周常任务是 AutoMijinTask 的子类，gpcore 会读它自己那份旧配置
                    # （DnaMijinWeeklyTask.json）。设置页改的是 AutoMijinTask.json，
                    # 这里以设置页那份为准覆盖，轮次/超时/手法才跟界面一致。
                    for key, value in load_mijin_task_config(strict=True).items():
                        weekly.config[key] = value
                        if weekly.config.get(key) != value:
                            raise RuntimeError(f"迷津设置未生效：{key}")
                    run_mijin(weekly)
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
            run_mijin(task)
            success = not stop_file.exists() and not _task_error(task)
        else:
            app.run_task(task)
            success = not stop_file.exists() and not _task_error(task)
        task = task_holder.get("task", task)
        error = _task_error(task)
        if stop_file.exists():
            set_state("stopped")
            return 0
        if error or not success:
            set_state("error", error or "未确认任务完成")
            return 2
        set_state("finished")
        # 等父进程确认最终快照，任务结果与云游戏窗口的清理分开处理。
        ack = status_file.with_suffix(".ack")
        deadline = time.monotonic() + 5
        while not ack.exists() and time.monotonic() < deadline and not stop_file.exists():
            time.sleep(0.1)
        if not ack.exists() or stop_file.exists():
            return 2
        return 0
    except Exception as exc:  # noqa: BLE001 - reported to the parent
        traceback.print_exc()
        set_state("error", str(exc))
        return 2
    finally:
        done.set()
        sys.argv = original_argv
        if app is not None:
            _quit_runtime(app, close_requested=args.close_on_finish or force_close,
                          stopped=stop_file.exists())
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
