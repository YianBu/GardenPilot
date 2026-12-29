"""鸣潮（WW）· 从 GardenPilot 调用内置每日任务引擎。"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Callable

import win32gui

from ..engine_scope import engine_entry
from ..game_paths import find_wuthering_kuro_launcher, find_wuthering_launcher
from ..window import find_game_window
from .launcher_start import launch_ww_via_launcher
from .paths import CONFIG_DIR, ENGINE_DIR, LOG_PATH, ROOT, RUNTIME_DIR
from .settings import (
    FARM_CULTIVATION,
    FARM_FORGERY,
    FARM_SIMULATION,
    FARM_TACET,
    prepare_configs,
    seed_engine_configs,
)


# 鸣潮（WW）冷启动时可能在启动器、登录和读图界面停留几分钟。
# 引擎默认 120 秒会在较慢的机器上提前放弃，因此这里放宽到 900 秒。
GAME_START_TIMEOUT = 900

# 鸣潮的模板与 OCR 均以 1920x1080 内容区为基准；运行前统一把窗口客户区调到该分辨率。
WINDOW_SIZE = (1920, 1080)
_WINDOW_WATCH_INTERVAL = 0.3


def ensure_window_size(on_log: Callable[[str], None]) -> bool:
    """把已存在的鸣潮窗口客户区调整为 1920x1080；窗口不存在时返回 False。"""
    window = find_game_window("wuthering")
    if window is None:
        return False
    target_width, target_height = WINDOW_SIZE
    try:
        current = window.client_rect()
        if current == (target_width, target_height):
            return True
        on_log(
            f"每日任务：鸣潮窗口当前 {current[0]}x{current[1]}，"
            f"正在调整为 {target_width}x{target_height}…"
        )
        if window.resize_client(target_width, target_height):
            on_log(f"每日任务：鸣潮窗口已调整为 {target_width}x{target_height}")
            return True
    except Exception:
        return False
    on_log(
        f"警告：鸣潮窗口未能调整到 {target_width}x{target_height}，"
        "如果游戏是全屏模式，请先在游戏内改成窗口化。"
    )
    return False


def _watch_game_window_size(on_log: Callable[[str], None], done: threading.Event) -> None:
    """运行期间持续把鸣潮窗口客户区保持在 1920x1080。

    冷启动时游戏会先建一个 1920x1080 的隐藏窗口，切到可见后又会按自身
    显示设置变成 2560x1440，所以不能调整成功一次就退出。
    """
    target_width, target_height = WINDOW_SIZE
    warned = False
    while not done.is_set():
        window = find_game_window("wuthering")
        if window is not None:
            try:
                if win32gui.IsWindowVisible(window.hwnd):
                    current = window.client_rect()
                    if current != (target_width, target_height):
                        if window.resize_client(target_width, target_height):
                            on_log(
                                f"每日任务：鸣潮窗口已调整为 {target_width}x{target_height}"
                            )
                            warned = False
                        else:
                            if not warned:
                                on_log(
                                    f"警告：鸣潮窗口未能调整到 {target_width}x{target_height}，"
                                    "如果游戏是全屏模式，请先在游戏内改成窗口化。"
                                )
                                warned = True
                            done.wait(1.0)
                            continue
            except Exception:
                pass
        done.wait(_WINDOW_WATCH_INTERVAL)


def _clear_nte_src_aliases() -> None:
    """Drop NTE's temporary ``src.*`` aliases before importing the WuWa engine."""
    for name in list(sys.modules):
        if name != "src" and not name.startswith("src."):
            continue
        module = sys.modules.get(name)
        spec = getattr(module, "__spec__", None)
        loader = getattr(spec, "loader", None)
        origin = str(getattr(spec, "origin", "") or getattr(module, "__file__", "") or "")
        paths = [str(path) for path in (getattr(module, "__path__", None) or [])]
        if type(loader).__name__ == "_ExternalAliasLoader" or any(
            "nte_combat" in value or "combat_vendor" in value for value in [origin, *paths]
        ):
            sys.modules.pop(name, None)


def _tail_log(path: Path, start: int, on_log: Callable[[str], None], stop: threading.Event) -> None:
    position = start
    while not stop.wait(0.25):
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
                    text = line.rstrip()
                    if text and _wants_raw_log_line(text):
                        on_log(text)
                position = handle.tell()
        except Exception:
            continue


# 启动阶段 gpcore 探测截图方式时会反复打 ERROR/WARNING，直到游戏窗口可以截取；
# 真正的启动失败由 _StartupReporter 和任务结果兜底，这些瞬时探测日志不写入流程
# 日志和运行报告的问题列表。
_STARTUP_PROBE_NOISE = (
    "windows_graphics:",
    "Windows Graphics Capture did not produce a frame within",
    "waiting for game to start error Selected capture method is not supported",
    "waiting for game to start error Capture failed, please check game window",
    "check_device_error: try_capture_a_frame returned None",
    "time out try_capture_a_frame",
    "capture_by_bitblt exception",
)


def _wants_raw_log_line(text: str) -> bool:
    """保留异常、启动和嵌套任务的阵亡恢复进度。"""
    if any(marker in text for marker in _STARTUP_PROBE_NOISE):
        return False
    if " ERROR " in text or " WARNING " in text:
        return True
    return "process:try execute" in text or (" INFO TaskExecutor " in text and "信标" in text)


_STAGE_LABELS = {
    "claim daily": "领取每日任务奖励",
    "claim mail": "领取邮件",
    "check weekly garden": "检查每周乐园",
    "check discarded echo": "检查并融合声骸",
    "checking daily activity after claiming rewards": "检查日常活跃度（声骸箱子）",
    "looking for an echo box on the current page": "查找声骸箱子",
    "opening the bag and locating the special tab": "打开背包并定位特殊分类",
    "scrolling the bag category sidebar": "滚动背包分类栏",
    "reading the item name and quantity": "读取物品名称与数量",
    "using one echo box": "使用声骸箱子",
    "claiming daily rewards after using one echo box": "使用声骸箱子后领取每日奖励",
}

_LOG_LABELS = {
    "monthly_card found click": "发现月卡提示，点击领取",
    "Daily Task Completed": "每日任务已完成",
    "open_daily": "打开每日任务",
    "battle pass": "领取先约电台奖励",
    "check weekly garden": "检查每周乐园任务",
    "claim daily reward via  coordinate": "通过坐标领取每日奖励",
    "Click the Login button!": "点击登录按钮!",
    "Close the notice!": "关闭公告!",
    "Game update completed; the game will restart": "游戏更新完成，即将重启",
    "used all stamina": "体力已用尽",
    "Checking daily activity after claiming rewards": "检查日常活跃度（声骸箱子）",
    "Looking for an Echo box on the current page": "查找声骸箱子",
    "No Echo boxes found on the current page.": "当前页没有声骸箱子",
    "Opening the Bag and locating the Special tab": "打开背包并定位特殊分类",
    "Scrolling the Bag category sidebar": "滚动背包分类栏",
    "Reading the item name and quantity": "读取物品名称与数量",
    "Using one Echo box": "使用声骸箱子",
    "Used one Echo box and verified its consumption.": "已使用一个声骸箱子并确认消耗",
    "Could not read daily activity. No Echo box was used.": "未能读取日常活跃度，未使用声骸箱子",
    "Claiming daily rewards after using one Echo box": "使用声骸箱子后领取每日奖励",
    "Echo box skipped: unsupported game language.": "当前游戏语言不支持声骸箱子，已跳过",
    "Could not find the Special tab in the Bag.": "未在背包中找到特殊分类",
    "Could not reliably read the item name and quantity. No box was used.": "未能可靠读取物品名称与数量，未使用声骸箱子",
    "Could not uniquely locate an Echo box button.": "未能唯一定位声骸箱子按钮",
    "Keep the game in the foreground while scrolling the Bag categories.": "滚动背包分类时请保持游戏在前台",
    "Echo box result is uncertain. Check the Bag before running again; no retry was sent.": "声骸箱子使用结果不确定，请先检查背包再运行（不会自动重试）",
}

_PROGRESS_KEYS = (
    "current task",
    "Log",
    "Warning",
    "Error",
    "current daily progress",
    "total daily points",
    "current_stamina",
    "used stamina",
)

_FARM_LABELS = {
    FARM_CULTIVATION: "培养目标",
    FARM_TACET: "凝素领域（声骸）",
    FARM_FORGERY: "铸境研炼",
    FARM_SIMULATION: "模拟领域",
}


def _stage_text(value) -> str:
    text = str(value).strip()
    lowered = text.lower()
    if lowered.startswith("wait main"):
        return "等待进入大世界"
    if lowered.startswith("in main"):
        return "已进入大世界"
    return _STAGE_LABELS.get(lowered, text)


def _log_text(value) -> str:
    text = str(value).strip()
    if text.startswith("wait_login") or text.startswith("等待登录"):
        return "等待登录界面"
    if text.startswith("Click Start Game!") or text.startswith("点击开始游戏"):
        return "点击开始游戏"
    if text.startswith("start_device end") or text.startswith("设备启动结束"):
        return "游戏启动结束"
    if text.startswith("Echo box daily completion failed; continuing daily tasks:"):
        return "声骸箱子补足日常失败，继续后续日常：" + text.split(":", 1)[1].strip()
    if text.startswith("Could not return to the open world after the Echo box step:"):
        return "声骸箱子步骤结束后未能返回大世界：" + text.split(":", 1)[1].strip()
    return _LOG_LABELS.get(text, text)


def _is_noisy_log(text: str) -> bool:
    return text.startswith(
        (
            "angle:",
            "angle：",
            "changed direction",
            "find_function not found",
            "not on the wall",
            "on the wall",
            "yolo found echo",
            "start walk_to_treasure",
            "开始走向奖励",
        )
    )


def _engine_error_text(error) -> str:
    text = str(error).strip()
    if text.startswith("Start task failed:"):
        return "任务启动失败：" + text.split(":", 1)[1].strip()
    return text


class _StartupReporter:
    """Mirror the engine's launch/login wait state into the UI log."""

    def __init__(self, on_log: Callable[[str], None]) -> None:
        self.on_log = on_log
        self.last_remaining = None
        self.ready = False
        self.error = ""

    def __call__(self, done, error, seconds_left) -> None:
        if error:
            self.error = "每日任务：游戏启动或登录失败 - " + str(error)
            self.on_log(self.error)
            self.last_remaining = None
            return
        if done:
            if not self.ready:
                self.on_log("每日任务：游戏窗口已就绪，开始执行")
                self.ready = True
                self.error = ""
            self.last_remaining = None
            return
        try:
            remaining = int(seconds_left)
        except (TypeError, ValueError):
            remaining = 0
        if remaining <= 0:
            return
        if self.last_remaining is None or self.last_remaining - remaining >= 30:
            self.on_log(f"每日任务：等待游戏启动/登录，剩余约 {remaining} 秒…")
            self.last_remaining = remaining


def _watch_task_progress(task, on_log: Callable[[str], None], stop: threading.Event,
                         executor=None, on_frame=None) -> None:
    """Turn the engine task's info dictionary into readable progress lines."""
    last = {}
    next_preview = 0.0
    while not stop.wait(0.2):
        if on_frame and time.monotonic() >= next_preview:
            next_preview = time.monotonic() + 3.0
            try:
                image = executor.recent_preview()
                if image is not None and image.size and image[::8, ::8, :3].max() > 5:
                    on_frame(image)
            except Exception as exc:
                on_log(f"引擎预览不可用：{type(exc).__name__}")
                on_frame = None
        info = getattr(task, "info", None)
        if not isinstance(info, dict):
            continue
        for key in _PROGRESS_KEYS:
            if key not in info:
                last.pop(key, None)
                continue
            value = info[key]
            if value is None or value == "" or last.get(key) == value:
                continue
            last[key] = value
            if key == "current task":
                on_log("步骤：" + _stage_text(value))
            elif key == "Log":
                text = _log_text(value)
                if not _is_noisy_log(text):
                    on_log(text)
            elif key == "Warning":
                on_log("警告：" + str(value))
            elif key == "Error":
                on_log("错误：" + str(value))
            elif key == "current daily progress":
                on_log(f"今日已用体力：{value}/180")
            elif key == "total daily points":
                on_log(f"今日活跃度：{value}/100")
            elif key == "current_stamina":
                on_log(f"当前体力：{value}")
            elif key == "used stamina":
                on_log(f"本次已用体力：{value}")


def _engine_config() -> dict:
    import config  # noqa: PLC0415 - engine module

    cfg = dict(config.config)
    cfg["config_folder"] = str(CONFIG_DIR)
    windows = dict(cfg.get("windows") or {})
    original_calculate = windows.get("calculate_pc_exe_path")

    def _calculate_pc_exe_path(running_path=None):
        # 鸣潮现在必须经库洛官方启动器启动，直启游戏 exe 会崩溃或点击失效。
        launcher_exe = find_wuthering_kuro_launcher()
        if launcher_exe:
            return launcher_exe
        path = None
        if callable(original_calculate):
            try:
                path = original_calculate(running_path)
            except Exception:
                path = None
        if path and Path(path).is_file():
            return path
        return find_wuthering_launcher() or path

    windows["calculate_pc_exe_path"] = _calculate_pc_exe_path
    # 游戏窗口出现后只等 2 秒确认尺寸稳定（默认 5 秒），随后设备就绪检查会继续重试。
    windows["window_stable_seconds"] = 2
    cfg["windows"] = windows
    cfg.pop("gui", None)
    cfg["use_gui"] = False
    # 宿主直接管理任务列表，不让引擎在工作目录创建/扫描 gp_tasks。
    cfg["custom_tasks"] = False
    cfg["locale"] = "zh_CN"
    cfg["debug"] = False
    cfg["check_mutex"] = False
    cfg["start_timeout"] = GAME_START_TIMEOUT
    # 任务完成退出游戏时不再固定等待两段 5 秒。
    cfg["exit_after_delay"] = 0.5
    cfg["exit_after_stop_delay"] = 5
    cfg["mcp"] = {"enabled": False}
    cfg["disable_console_log"] = True
    cfg["log_file"] = str(LOG_PATH)
    cfg["error_log_file"] = str(ROOT / "logs" / "daily_engine_error.log")
    cfg["echo_model_path"] = str(ENGINE_DIR / "assets" / "echo_model" / "echo.onnx")
    return cfg


@engine_entry()
def run_engine(
    mode: str,
    settings: dict,
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    max_seconds: float = 0,
    results: list | None = None,
    on_launcher_frame=None,
) -> bool:
    """Run one engine task. Manual fusion requires a fresh, non-persisted confirmation."""
    def fail(message):
        on_log(message)
        if results is not None and not stop_event.is_set():
            from ..results import result
            results.append(result("engine", "鸣潮引擎", "failed", message, game="wuthering"))
        return False

    if mode not in ("daily", "character", "ww_fusion"):
        raise ValueError("不支持的鸣潮任务")
    if mode == "ww_fusion":
        if settings.pop("_confirmed_standard_fusion", None) is not True:
            return fail("缺少本次标准融合确认，未执行。")
        if find_game_window("wuthering") is None:
            return fail("请先进入鸣潮大世界，锁定需保留的声骸后再确认。")
    _clear_nte_src_aliases()
    for path in (str(ENGINE_DIR), str(RUNTIME_DIR)):
        if path not in sys.path:
            sys.path.insert(0, path)
    # 本周乐园已完成时 prepare_configs 不会把它加入引擎附加任务，后续几天直接跳过。
    seed_engine_configs()
    if mode != "ww_fusion":
        prepare_configs(settings)
    tail_stop = threading.Event()
    watch_done = threading.Event()
    watchers = []
    progress_done = threading.Event()
    tail_thread = None
    progress_thread = None
    window_done = threading.Event()
    window_watch = None
    app = None
    communicate = None
    startup_reporter = None
    original_argv = sys.argv
    quit_lock = threading.Lock()
    quitting = False

    def quit_engine():
        nonlocal quitting
        with quit_lock:
            if app is not None and not quitting:
                quitting = True
                try:
                    app.quit()
                except Exception:
                    pass

    def start_watcher(callback):
        watcher = threading.Thread(target=callback, daemon=True)
        watcher.start()
        watchers.append(watcher)

    class _Sink:
        def write(self, _text: str) -> int:
            return 0

        def flush(self) -> None:
            return None

        def isatty(self) -> bool:
            return False

    try:
        sys.stdout = _Sink()
        sys.stderr = _Sink()
        import gpcore  # noqa: PLC0415 - after sys.path setup
        from gpcore.core.events import communicate  # noqa: PLC0415

        from src.task.AutoCombatTask import AutoCombatTask  # noqa: PLC0415
        from src.task.DailyTask import DailyTask  # noqa: PLC0415

        engine_config = _engine_config()
        if find_game_window("wuthering") is not None:
            ensure_window_size(on_log)
        elif mode == "ww_fusion":
            return fail("鸣潮窗口已关闭，已取消本次融合。")
        else:
            kuro_launcher = find_wuthering_kuro_launcher()
            if kuro_launcher:
                on_log(f"每日任务：将启动鸣潮（{kuro_launcher}）")
                last_notice = ""

                def launch_log(message):
                    nonlocal last_notice
                    last_notice = message
                    on_log(message)

                if not launch_ww_via_launcher(launch_log, stop_event, on_frame=on_launcher_frame):
                    if results is not None and not stop_event.is_set():
                        from ..results import result

                        results.append(result("launch", "游戏启动", "unstarted", last_notice,
                                              game="wuthering", failure_class="launch"))
                    return False
                ensure_window_size(on_log)
            else:
                calculate = (engine_config.get("windows") or {}).get("calculate_pc_exe_path")
                launcher = None
                if callable(calculate):
                    try:
                        launcher = calculate(None)
                    except Exception:
                        launcher = None
                if launcher:
                    on_log(f"每日任务：将启动鸣潮（{launcher}）")
                else:
                    return fail(
                        "每日任务：未找到鸣潮启动器。请确认游戏目录，"
                        "或在 config/game_paths.json 中填写 wuthering 路径。"
                    )
        if stop_event.is_set():
            return False
        # 启动时和运行全程都盯着窗口尺寸：游戏登录后可能自行改回 2K。
        window_watch = threading.Thread(
            target=_watch_game_window_size, args=(on_log, window_done), daemon=True
        )
        window_watch.start()

        on_log("每日任务引擎：初始化 OCR、模板和战斗模块…")
        sys.argv = [str(ENGINE_DIR / "garden_app.py")]
        try:
            app = gpcore.GPCore(engine_config)
            # Load translations while sys.argv points at the engine folder;
            # HeadlessApp resolves i18n relative to sys.argv[0].
            try:
                app.headless_app.tr("Daily Task Completed")
            except Exception:
                pass
        finally:
            sys.argv = original_argv

        if stop_event.is_set():
            return False
        startup_reporter = _StartupReporter(on_log)
        communicate.starting_emulator.connect(startup_reporter)

        def watch_stop() -> None:
            while not watch_done.wait(0.2):
                if stop_event.is_set():
                    quit_engine()
                    return

        start_watcher(watch_stop)

        task_class = AutoCombatTask if mode == "character" else DailyTask
        if mode == "ww_fusion":
            from src.task.MergeEchoTask import MergeEchoTask
            task_class = MergeEchoTask
        task = None
        try:
            if mode == "character":
                # AutoCombatTask 是 TriggerTask，只能走触发任务入口。
                task = app.get_trigger_task(task_class)
            else:
                task = app.get_onetime_task(task_class)
        except Exception as exc:  # noqa: BLE001 - progress is optional
            on_log("每日任务：无法连接进度监控 - " + str(exc))
            task = None
        if task is not None:
            on_log("每日任务：已连接进度监控")
            progress_thread = threading.Thread(
                target=_watch_task_progress,
                args=(task, on_log, progress_done, app.task_executor, on_launcher_frame),
                daemon=True
            )
            progress_thread.start()

        start = LOG_PATH.stat().st_size if LOG_PATH.is_file() else 0
        tail_thread = threading.Thread(
            target=_tail_log, args=(LOG_PATH, start, on_log, tail_stop), daemon=True
        )
        tail_thread.start()

        if stop_event.is_set():
            return False
        if mode == "character":
            duration = max(1.0, float(settings.get("loop_seconds", 60)))
            on_log(f"角色循环：开始自动战斗，最长 {duration:.0f} 秒")
            was_enabled = bool(getattr(task, "enabled", False))
            exit_event = getattr(app, "exit_event", None)

            def stop_later() -> None:
                deadline = time.monotonic() + duration
                while time.monotonic() < deadline and not stop_event.is_set():
                    # 引擎已退出或任务被提前禁用时不再空等到 loop_seconds。
                    if exit_event is not None and exit_event.is_set():
                        return
                    if was_enabled and not getattr(task, "enabled", True):
                        break
                    if watch_done.wait(0.2):
                        return
                if not watch_done.is_set():
                    quit_engine()

            start_watcher(stop_later)
            app.run_task(task or task_class)
        elif mode == "ww_fusion":
            if task is None:
                raise RuntimeError("未连接标准融合任务")
            task.manual_fusion_complete = False
            task.manual_fusion_requested = True
            try:
                app.run_task(task)
            finally:
                task.manual_fusion_requested = False
            if not task.manual_fusion_complete or stop_event.is_set():
                return fail("标准融合未核验结束，请在游戏内检查当前状态。")
            if results is not None:
                from ..results import result
                results.append(result(mode, "手动标准融合", "success", "已确认剩余材料不足 5 件", game="wuthering"))
            on_log("手动标准融合已结束。")
        else:
            on_log("每日任务：启动完整流程")
            farm = settings.get("farm")
            on_log("每日任务：刷取目标：" + _FARM_LABELS.get(farm, farm or "未指定"))
            on_log("每日任务：等待进入大世界…")
            app.run_task(task or task_class)
            on_log("每日任务：流程结束")

        # 引擎在线程内吞掉任务异常后 run_task 仍会正常返回；只有未捕获异常会让任务中止。
        monitored = task
        if monitored is None:
            try:
                monitored = app.task_executor.get_task_by_class(task_class)
            except Exception:
                monitored = None
        if results is not None:
            results.extend(getattr(monitored, "step_results", ()))
        fatal = getattr(monitored, "_fatal_error", None) if monitored is not None else None
        if mode == "daily" and not stop_event.is_set() and fatal is None:
            rows = getattr(monitored, "step_results", ())
            from ..results import resolve_completion

            if not rows:
                return fail(startup_reporter.error or "缺少每日任务结果")
            if resolve_completion("success", rows).outcome != "success":
                on_log("每日任务：存在未核验的步骤")
                return False
        if fatal is not None and not stop_event.is_set():
            return fail(f"每日任务：任务异常中止 - {fatal}")
        if mode == "daily" and settings.get("exit_after") and not stop_event.is_set():
            # 引擎的「完成后退出游戏」只结束游戏进程，这里把启动器一并收尾。
            try:
                from ..session import close_game_session

                closed = close_game_session("wuthering", on_log)
            except Exception as exc:
                closed = False
                on_log(f"每日任务：关闭游戏和启动器时出错：{exc}")
            if not closed:
                warning = "鸣潮任务已完成，未确认游戏和启动器退出"
                on_log(warning)
                if results:
                    results[-1]["cleanup_error"] = warning
        return True
    except Exception as exc:  # noqa: BLE001 - reported to the UI
        return fail("引擎错误：" + _engine_error_text(exc))
    finally:
        if communicate is not None and startup_reporter is not None:
            try:
                communicate.starting_emulator.disconnect(startup_reporter)
            except Exception:
                pass
        watch_done.set()
        progress_done.set()
        tail_stop.set()
        window_done.set()
        for watcher in watchers:
            watcher.join(timeout=1)
        if window_watch is not None:
            window_watch.join(timeout=1)
        if progress_thread is not None:
            progress_thread.join(timeout=1)
        if tail_thread is not None:
            tail_thread.join(timeout=1)
        quit_engine()
