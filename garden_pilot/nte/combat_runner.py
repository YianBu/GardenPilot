"""Run the vendored NTE combat engine on top of the bundled gpcore runtime."""

from __future__ import annotations

import re
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from ..paths import ASSETS_DIR, CONFIG_DIR, LOG_DIR
from ..window import ensure_game_window_size, watch_game_window_size
from .assets import ensure_nte_home, nte_home

VENDOR_ROOT = Path(__file__).resolve().parent / "combat_vendor"
RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"
COMBAT_ASSETS = Path(__file__).resolve().parent / "combat_assets"
NTE_HOME = nte_home()
NTE_ASSETS = NTE_HOME / "assets"
NTE_ENTRY = NTE_HOME / "garden_app.py"
ENGINE_LOG = LOG_DIR / "nte_engine.log"

# The vendored engine logs every template lookup, frame timing and wait poll.
# Those lines are kept in nte_engine.log but would bury the actual progress in
# the UI, so only meaningful messages are forwarded.
_ENGINE_LINE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} (?P<level>[A-Z]+) (?P<thread>\S+) "
    r"(?P<logger>[\w.]+):(?P<message>.*)$"
)
_ENGINE_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_ENGINE_NOISE_RE = re.compile(
    r"wait_until timeout|targeting enemy|combat_once loop|read_from_json"
    r"|find_one_feature|info_set |hwnd changed|do_update_window_size"
    r"|gpu_driver_settings|async infer requests|cache_dir|device candidates"
    r"|onnxocr init|ocr_lib init|default ocr init|start execute"
    r"|queued onetime_task|get queued|use WGC capture|capture method"
    r"|skip start_device|Width and height changed|do_start: call do_refresh"
    r"|set next monthly card start time|screenshot saved|GardenPilot init"
    r"|do_init|install headless translations|update_pc_device|first start use first"
    r"|SoundCombatContext|task finished without ui|frame_arrived_callback"
    r"|run one-time task|Traceback \(most recent call last\)"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_CHAR_LOAD_HINT_RE = re.compile(
    r"load chars?|fixed char|fixed implementation|unknown character implementation"
    r"|no match found for char|using basechar",
    re.IGNORECASE,
)


def simplify_engine_line(line: str) -> str | None:
    """Return a short progress message, or None for mechanical debug lines."""
    text = line.strip()
    if not text:
        return None
    match = _ENGINE_LINE_RE.match(text)
    if match is None:
        # Tracebacks and other multi-line dumps carry the engine timestamp but
        # no logger format; they belong to nte_engine.log only.
        if _ENGINE_TIMESTAMP_RE.match(text):
            return None
        return text[:220]
    level = match.group("level")
    message = match.group("message").strip()
    if not message or _ENGINE_NOISE_RE.search(message):
        return None
    if (
        level not in ("WARNING", "ERROR")
        and not _CJK_RE.search(message)
        and not _CHAR_LOAD_HINT_RE.search(message)
    ):
        return None
    return message[:220]

DEFAULT_ONETIME_TASKS = (
    ["nte_combat.tasks.AnomalyTask", "AnomalyTask"],
    ["nte_combat.tasks.AnomalyPilgrimage", "AnomalyPilgrimage"],
    ["nte_combat.tasks.AnomalyHunter", "AnomalyHunter"],
)
DEFAULT_TRIGGER_TASKS = (
    ["nte_combat.tasks.trigger.AutoLoginTask", "AutoLoginTask"],
    ["nte_combat.tasks.trigger.AutoCombatTask", "AutoCombatTask"],
)

# Weekly roster layout at 1920x1080: first row, first two cards (主控 + 队友).
# Both team slots start empty and each card fills one of them.
WEEKLY_PLAYER_POINTS = ((0.617, 0.21), (0.707, 0.21))

# 一咖舍只领取累计收益; 补货、购买与商品优化交给玩家自己决定.
COFFEE_CLAIM_ONLY_UPDATES = {
    "模式": "自动化",
    "领取收益": True,
    "补货货物": False,
    "购买货物送货上门": False,
    "优化商品": False,
}


_PREPARE_LOCK = threading.RLock()


def _prepare_path() -> None:
    # External NTE character scripts import ``src.*``; if a WuWa engine run
    # already loaded the real ``src`` package, move it out of the way so the
    # NTE alias finder can resolve those imports.  The WuWa bridge does the
    # symmetric cleanup before it imports its own tasks.
    with _PREPARE_LOCK:
        for name in list(sys.modules):
            if name != "src" and not name.startswith("src."):
                continue
            module = sys.modules.get(name)
            loader = getattr(getattr(module, "__spec__", None), "loader", None)
            if type(loader).__name__ != "_ExternalAliasLoader":
                sys.modules.pop(name, None)
        for path in (str(VENDOR_ROOT), str(RUNTIME_DIR)):
            if path not in sys.path:
                sys.path.insert(0, path)
        _install_audio_stub()
        ensure_nte_home()


def _install_audio_stub() -> None:
    """Combat runs without sound dodging; stub the optional audio probe."""
    try:
        import sounddevice  # noqa: F401

        return
    except ImportError:
        pass
    import types

    module = types.ModuleType("sounddevice")
    module.query_devices = lambda: []
    module.query_hostapis = lambda: []
    module.default = types.SimpleNamespace(device=(None, None))
    sys.modules.setdefault("sounddevice", module)


def prime_combat_runtime() -> None:
    """Create the vendor runtime on the GUI main thread before any worker runs."""
    _prepare_path()
    from nte_combat.globals import prime_runtime_services  # noqa: PLC0415

    prime_runtime_services()


def shutdown_combat_runtime() -> None:
    _prepare_path()
    from nte_combat.globals import shutdown_runtime_services  # noqa: PLC0415

    shutdown_runtime_services()


def build_config(onetime_tasks=None, trigger_tasks=None) -> dict:
    """Return a headless gpcore config for the NTE client."""
    _prepare_path()
    import nte_combat.config as nte_config  # noqa: PLC0415 - after sys.path setup

    config = dict(nte_config.config)
    config.pop("gui", None)
    (CONFIG_DIR / "nte_engine").mkdir(parents=True, exist_ok=True)
    config.update(
        {
            "use_gui": False,
            "debug": False,
            "check_mutex": False,
            "plugin": False,
            "custom_tasks": False,
            "disable_console_log": True,
            "config_folder": str(CONFIG_DIR / "nte_engine"),
            "screenshots_folder": str(LOG_DIR / "screenshots"),
            "gui_icon": str(ASSETS_DIR / "icon.png"),
            "log_file": str(ENGINE_LOG),
            "error_log_file": str(LOG_DIR / "nte_engine_error.log"),
            "links": {},
            "about": "GardenPilot 异环战斗引擎",
            "version": "GardenPilot",
            # Keep the game at one fixed 16:9 size for stable template
            # matching and player-selection clicks.  Without this the
            # vendored engine picks 2560x1440 on a 2K desktop.
            "supported_resolution": {
                "ratio": "16:9",
                "min_size": (1920, 1080),
                "resize_to": [(1920, 1080)],
            },
            "onetime_tasks": [
                list(item)
                for item in (DEFAULT_ONETIME_TASKS if onetime_tasks is None else onetime_tasks)
            ],
            "trigger_tasks": [
                list(item)
                for item in (DEFAULT_TRIGGER_TASKS if trigger_tasks is None else trigger_tasks)
            ],
        }
    )
    template_matching = dict(config.get("template_matching") or {})
    template_matching["coco_feature_json"] = str(NTE_ASSETS / "coco_annotations.json")
    template_matching["template_folder"] = str(COMBAT_ASSETS / "templates")
    config["template_matching"] = template_matching
    windows = dict(config.get("windows") or {})
    windows.update({"exe": "HTGame.exe", "start_exe": False})
    config["windows"] = windows
    return config


def _tail_log(path: Path, start: int, on_log: Callable[[str], None], stop: threading.Event) -> None:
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
        except Exception:
            continue


def _wait_capture_ready(app, on_log: Callable[[str], None]) -> None:
    """Mirror LauncherTask's final step when the game is already running."""
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            method = app.device_manager.capture_method
            if method is not None:
                method.get_frame()
            if app.task_executor.connected():
                break
            app.device_manager.refresh()
        except Exception:
            pass
        time.sleep(0.3)
    try:
        app.task_executor.scene.set_game_capture_ready(True)
        on_log("游戏画面已就绪")
    except Exception as error:
        on_log(f"标记异环游戏捕获就绪失败：{error}")


def _prewarm_target_detector() -> None:
    """Compile the target model in the background before the first fight."""

    def load() -> None:
        try:
            from gpcore import og  # noqa: PLC0415

            if og.my_app is not None:
                og.my_app.get_openvino_detector("target")
        except Exception:
            pass

    threading.Thread(target=load, daemon=True, name="NteTargetPrewarm").start()


class _EngineSink:
    """Silence vendor prints without losing the engine log file."""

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


def _task_entry(task_class) -> list[str]:
    return [task_class.__module__, task_class.__name__]


def _task_error(task) -> str:
    """Return the error text gpcore recorded for a finished task, if any."""
    if getattr(task, "_fatal_error", None):
        return str(task._fatal_error)
    info = getattr(task, "info", None)
    if not info:
        return ""
    try:
        return str(info.get("Error") or "")
    except Exception:
        return ""


class _HeadlessEngineSession:
    """Own process-global engine state for one headless GPCore run."""

    def __init__(self, config: dict) -> None:
        self.config = config
        self.app = None
        self.tail_stop = threading.Event()
        self._stdout = None
        self._stderr = None
        self._argv = None

    def open(self):
        _prepare_path()
        import gpcore  # noqa: PLC0415

        self._stdout, self._stderr = sys.stdout, sys.stderr
        self._argv = list(sys.argv)
        sys.stdout = _EngineSink()
        sys.stderr = _EngineSink()
        sys.argv = [str(NTE_ENTRY)]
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
        self.tail_stop.set()
        self._restore()
        if self.app is not None:
            try:
                self.app.quit()
            except Exception:
                pass
            self.app = None


def volleyball_replay_operations(
    player1: tuple[float, float] | list[float],
    player2: tuple[float, float] | list[float],
) -> list[dict]:
    """Build the two recorded player clicks used by the weekly match."""

    def _click(point) -> dict:
        x = min(1.0, max(0.0, float(point[0])))
        y = min(1.0, max(0.0, float(point[1])))
        return {
            "type": "click",
            "x": x,
            "y": y,
            "button": "left",
            "down_time": 0.02,
            "delay": 0.0,
        }

    first = _click(player1)
    second = _click(player2)
    second["delay"] = 1.0
    return [first, second]


def ensure_nte_window_before_run(on_log: Callable[[str], None]) -> None:
    """固定异环客户区为 1920x1080；引擎在窗口已是 16:9 且不小于最低分辨率时不会自行缩放。"""
    try:
        ensure_game_window_size("nte", on_log)
    except Exception:
        pass


def start_nte_window_watch(on_log: Callable[[str], None]) -> threading.Event:
    """运行期间持续把异环窗口拉回 1920x1080：游戏登录/读图/切场景后会自己改回 2K。"""
    stop = threading.Event()

    def _watch() -> None:
        try:
            watch_game_window_size("nte", on_log, stop)
        except Exception:
            pass

    threading.Thread(target=_watch, name="nte-window-watch", daemon=True).start()
    return stop


def _run_headless_task(
    label: str,
    task_class,
    config: dict,
    prepare,
    on_log: Callable[[str], None],
    stop_requested: Callable[[], bool],
    max_seconds: float = 0,
    result_out: dict | None = None,
    idle_timeout: float = 600.0,
) -> bool:
    """Create a headless gpcore app, configure one vendor task, and run it."""
    config["locale"] = "zh_CN"
    session = _HeadlessEngineSession(config)
    tail_stop = session.tail_stop
    finished = threading.Event()
    watchdog_stopped = threading.Event()
    app = None
    last_activity = [time.time()]
    original_on_log = on_log

    def _activity_log(message: str) -> None:
        last_activity[0] = time.time()
        original_on_log(message)

    on_log = _activity_log
    window_watch_stop = None
    try:
        ensure_nte_window_before_run(on_log)
        window_watch_stop = start_nte_window_watch(original_on_log)
        app = session.open()
        on_log(f"异环原版任务：{label} 初始化…")
        try:
            app.headless_app.tr(label)
        except Exception:
            pass
        task = app.get_task(task_class)[0]
        prepare(task)
        if result_out is not None:
            result_out["task"] = task
        app.start_runtime()
        _wait_capture_ready(app, on_log)
        if not app.task_executor.connected():
            on_log(f"{label}未连接异环游戏窗口，请先进入大世界并保持窗口可见")
            return False
        initial_size = (
            int(getattr(app.device_manager, "width", 0) or 0),
            int(getattr(app.device_manager, "height", 0) or 0),
        )

        ENGINE_LOG.parent.mkdir(parents=True, exist_ok=True)
        start = ENGINE_LOG.stat().st_size if ENGINE_LOG.is_file() else 0
        threading.Thread(
            target=_tail_log, args=(ENGINE_LOG, start, on_log, tail_stop), daemon=True
        ).start()
        deadline = time.time() + max_seconds if max_seconds > 0 else None
        next_resolution_retry = 0.0

        def stop_later() -> None:
            nonlocal next_resolution_retry
            while not finished.is_set():
                try:
                    current_size = (
                        int(getattr(app.device_manager, "width", 0) or 0),
                        int(getattr(app.device_manager, "height", 0) or 0),
                    )
                except Exception:
                    current_size = initial_size
                if (
                    initial_size[0] > 0
                    and initial_size[1] > 0
                    and current_size[0] > 0
                    and current_size[1] > 0
                    and current_size != initial_size
                    and time.time() >= next_resolution_retry
                ):
                    on_log(
                        f"{label}检测到分辨率变化："
                        f"{initial_size[0]}x{initial_size[1]} -> "
                        f"{current_size[0]}x{current_size[1]}，连续尝试恢复固定分辨率"
                    )
                    recovered = False
                    for attempt in range(1, 6):
                        if finished.is_set():
                            break
                        try:
                            capture = app.device_manager.capture_method
                            hwnd_window = getattr(capture, "hwnd_window", None)
                            if hwnd_window is not None and hasattr(
                                hwnd_window, "try_resize_to"
                            ):
                                hwnd_window.try_resize_to([initial_size])
                        except Exception as error:
                            on_log(
                                f"{label}第 {attempt}/5 次恢复失败：{error}"
                            )
                        recover_deadline = time.time() + 1.5
                        while time.time() < recover_deadline and not finished.is_set():
                            try:
                                now_size = (
                                    int(getattr(app.device_manager, "width", 0) or 0),
                                    int(getattr(app.device_manager, "height", 0) or 0),
                                )
                            except Exception:
                                now_size = current_size
                            if now_size == initial_size:
                                on_log(
                                    f"{label}分辨率已恢复为 "
                                    f"{initial_size[0]}x{initial_size[1]}，继续运行"
                                )
                                recovered = True
                                break
                            time.sleep(0.2)
                        if recovered:
                            break
                        on_log(
                            f"{label}第 {attempt}/5 次仍未恢复，继续尝试"
                        )
                    if recovered:
                        next_resolution_retry = 0.0
                    else:
                        on_log(
                            f"{label}暂未恢复固定分辨率，继续按当前分辨率运行，"
                            "10 秒后重试"
                        )
                        next_resolution_retry = time.time() + 10.0
                if idle_timeout > 0 and time.time() - last_activity[0] > idle_timeout:
                    on_log(f"{label} 已 {int(idle_timeout // 60)} 分钟没有进度，自动结束当前任务")
                    watchdog_stopped.set()
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:
                        pass
                    try:
                        app.quit()
                    except Exception:
                        pass
                    return
                timed_out = deadline is not None and time.time() >= deadline
                if stop_requested() or timed_out:
                    if timed_out:
                        on_log(f"{label}达到设定运行时长")
                    try:
                        app.task_executor.stop_current_task()
                    except Exception:
                        pass
                    try:
                        app.quit()
                    except Exception:
                        pass
                    return
                time.sleep(0.2)

        threading.Thread(target=stop_later, daemon=True).start()
        on_log(f"异环原版任务：{label} 开始执行")
        app.run_task(task)
        if stop_requested():
            return False
        if watchdog_stopped.is_set():
            on_log(f"{label}因长时间无进度中止")
            return False
        error = _task_error(task)
        if error:
            on_log(f"{label}未完成：{error}")
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        if stop_requested():
            on_log(f"{label}已停止")
        else:
            on_log(f"{label}原版任务失败：{exc}")
        return False
    finally:
        if window_watch_stop is not None:
            window_watch_stop.set()
        finished.set()
        tail_stop.set()
        session.close()


def run_fishing_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool]
) -> bool:
    """Run the complete vendored fishing scene flow."""
    _prepare_path()
    from nte_combat.tasks.FishingTask import FishingTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.AutoLoginTask import AutoLoginTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask  # noqa: PLC0415

    config = build_config(
        onetime_tasks=[_task_entry(FishingTask)],
        trigger_tasks=[_task_entry(AutoLoginTask), _task_entry(SkipDialogTask)],
    )
    mode = "点按" if str(getattr(settings, "fishing_control_mode", "hold")).lower() in {
        "tap",
        "点按",
    } else "长按"
    multiplier = max(0.01, float(getattr(settings, "fishing_tap_multiplier", 1.0)))
    casts = max(0, int(getattr(settings, "fishing_casts", 0)))
    auto_bait = bool(getattr(settings, "fishing_auto_bait", True))
    on_log(
        f"钓鱼参数：{mode}控条，倍率 {multiplier:g}，"
        + (f"{casts} 轮" if casts else "持续运行")
        + ("，自动补饵" if auto_bait else "，关闭自动补饵")
    )

    def prepare(task) -> None:
        task.config["循环次数"] = casts
        task.config["控条模式"] = mode
        task.config["点按时长倍率"] = multiplier
        task.config["自动补饵卖鱼"] = auto_bait
        task.config["Exit After Task"] = False

    return _run_headless_task("异环-钓鱼", FishingTask, config, prepare, on_log, stop_requested)


def run_volleyball_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool]
) -> bool:
    """Run the complete vendored volleyball flow, including weekly matches."""
    _prepare_path()
    import nte_combat.tasks.RecordTask as record_module  # noqa: PLC0415
    from nte_combat.tasks.VolleyballTask import VolleyballTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.AutoLoginTask import AutoLoginTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask  # noqa: PLC0415

    record_module.RECORD_CONFIG_FOLDER = str(CONFIG_DIR / "nte_engine" / "records")
    RECORD_OPERATIONS_KEY = record_module.RECORD_OPERATIONS_KEY

    config = build_config(
        onetime_tasks=[_task_entry(VolleyballTask)],
        trigger_tasks=[_task_entry(AutoLoginTask), _task_entry(SkipDialogTask)],
    )
    mode_key = str(getattr(settings, "volleyball_mode", "wc")).strip().lower()
    test_mode = mode_key == "test"
    if mode_key not in {"wc", "test"}:
        on_log("排球模式未知，本次按自动周赛运行")
    mode = "测试" if test_mode else "自动周赛"
    minutes = max(1.0, float(getattr(settings, "volleyball_minutes", 15.0)))
    # Player slots are part of the game layout, not a user preference.
    p1, p2 = WEEKLY_PLAYER_POINTS
    auto_chase = bool(getattr(settings, "volleyball_auto_chase", True))
    on_log(
        f"排球参数：{mode}，运行 {minutes:g} 分钟；"
        f"自动追球：{'开' if auto_chase else '关'}"
    )

    def prepare(task) -> None:
        task.config["模式"] = "自动周赛"
        task._wc_completed = False
        task.config["测试模式"] = test_mode
        task.config["自动追球"] = auto_chase
        task.record_config[RECORD_OPERATIONS_KEY] = volleyball_replay_operations(p1, p2)

    result_out = {}
    ok = _run_headless_task(
        "异环-排球之星",
        VolleyballTask,
        config,
        prepare,
        on_log,
        stop_requested,
        max_seconds=minutes * 60,
        result_out=result_out,
    )
    return ok and (test_mode or bool(getattr(result_out.get("task"), "_wc_completed", False)))


def run_volleyball_energy_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool],
    *, probe_only=False, can_start=lambda: True, progress=None,
) -> dict:
    """Run the rookie-volleyball energy clearing loop until it is empty.

    Returns a small status dictionary instead of a bare bool so the caller can
    distinguish completion from a request to relaunch the client and retry.
    """
    _prepare_path()
    import nte_combat.tasks.RecordTask as record_module  # noqa: PLC0415
    from nte_combat.tasks.VolleyballEnergyTask import VolleyballEnergyTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.AutoLoginTask import AutoLoginTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask  # noqa: PLC0415

    record_module.RECORD_CONFIG_FOLDER = str(CONFIG_DIR / "nte_engine" / "records")
    config = build_config(
        onetime_tasks=[_task_entry(VolleyballEnergyTask)],
        trigger_tasks=[_task_entry(AutoLoginTask), _task_entry(SkipDialogTask)],
    )
    auto_chase = bool(getattr(settings, "volleyball_auto_chase", True))
    on_log(
        "排球清活力：新秀赛事「热身时间 01」，胜利消耗 40，失败不扣活力；"
        f"自动追球：{'开' if auto_chase else '关'}"
    )

    def prepare(task) -> None:
        task.config["模式"] = "自动周赛"
        task.config["测试模式"] = False
        task.config["自动追球"] = auto_chase
        task.probe_only = probe_only
        task.can_start = can_start
        task.energy_progress = progress
        # RecordTask.run() shows a blocking recording prompt when this list is
        # empty.  This task selects players directly and never replays these
        # operations, so a harmless placeholder keeps the headless run quiet.
        task.record_config[record_module.RECORD_OPERATIONS_KEY] = (
            volleyball_replay_operations((0.5, 0.5), (0.5, 0.5))
        )

    result_out: dict = {}
    ok = _run_headless_task(
        "异环-排球清活力",
        VolleyballEnergyTask,
        config,
        prepare,
        on_log,
        stop_requested,
        max_seconds=0,
        result_out=result_out,
    )
    task = result_out.get("task")
    info = getattr(task, "info", {}) or {}
    completed = bool(info.get("EnergyCompleted"))
    need_relaunch = bool(info.get("EnergyNeedRelaunch"))
    reason = str(info.get("EnergyReason") or "")
    error = _task_error(task) if task is not None else ""
    return {
        "ok": bool(ok) and not need_relaunch,
        "completed": completed and ok and not stop_requested(),
        "balance": info.get("EnergyBalance"),
        "need_relaunch": need_relaunch,
        "stopped": bool(stop_requested()),
        "reason": reason,
        "error": error,
    }


def run_trackless_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool]
) -> bool:
    """Run the upstream trackless-realm (轨外之境) task from the open world."""
    _prepare_path()
    from nte_combat.tasks.TracklessRealmTask import TracklessRealmTask  # noqa: PLC0415

    config = build_config(onetime_tasks=[_task_entry(TracklessRealmTask)])
    route = str(getattr(settings, "trackless_route", "限时环线") or "限时环线")
    auto_start = bool(getattr(settings, "trackless_auto_start", True))
    start_station = max(1, min(12, int(getattr(settings, "trackless_start_station", 1) or 1)))
    station_count = max(1, min(12, int(getattr(settings, "trackless_station_count", 12) or 12)))
    upper_team = max(1, min(4, int(getattr(settings, "trackless_upper_team", 2) or 2)))
    lower_team = max(1, min(4, int(getattr(settings, "trackless_lower_team", 4) or 4)))
    claim_reward = bool(getattr(settings, "trackless_claim_reward", False))
    on_log(
        f"轨外之境参数：路线 {route}，"
        + ("从最低未满星站开始" if auto_start else f"起始站序 {start_station}")
        + f"，连打 {station_count} 站；上行线预设 {upper_team}，下行线预设 {lower_team}"
        + ("，满星后自动领取奖励" if claim_reward else "")
    )

    def prepare(task) -> None:
        task.config["目标路线"] = route
        task.config["从最低未满星站开始"] = auto_start
        task.config["起始站序"] = start_station
        task.config["连打站数"] = station_count
        task.config["上行线预设队伍"] = upper_team
        task.config["下行线预设队伍"] = lower_team
        task.config["满星后自动领取奖励"] = claim_reward

    return _run_headless_task(
        "异环-轨外之境",
        TracklessRealmTask,
        config,
        prepare,
        on_log,
        stop_requested,
        max_seconds=0,
        idle_timeout=1800.0,
    )


def run_fish_frenzy_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool]
) -> bool:
    """Run the upstream fish-frenzy (渔获大作战) leveling loop until stopped."""
    _prepare_path()
    from nte_combat.tasks.FishFrenzyTask import FishFrenzyTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.AutoLoginTask import AutoLoginTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask  # noqa: PLC0415

    config = build_config(
        onetime_tasks=[_task_entry(FishFrenzyTask)],
        trigger_tasks=[_task_entry(AutoLoginTask), _task_entry(SkipDialogTask)],
    )
    on_log("渔获大作战：在可进行 NPC 交互的位置启动，只刷等级不自动卖鱼，运行到手动停止")

    return _run_headless_task(
        "异环-渔获大作战",
        FishFrenzyTask,
        config,
        lambda task: None,
        on_log,
        stop_requested,
        max_seconds=0,
        idle_timeout=0.0,
    )


def run_city_delivery_task(
    settings, on_log: Callable[[str], None], stop_requested: Callable[[], bool]
) -> bool:
    """Run the city-delivery activity: settle yesterday's orders and dispatch today's."""
    _prepare_path()
    from nte_combat.tasks.CityDeliveryTask import CityDeliveryTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.AutoLoginTask import AutoLoginTask  # noqa: PLC0415
    from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask  # noqa: PLC0415

    config = build_config(
        onetime_tasks=[_task_entry(CityDeliveryTask)],
        trigger_tasks=[_task_entry(AutoLoginTask), _task_entry(SkipDialogTask)],
    )
    try:
        limit = max(1, min(20, int(getattr(settings, "city_delivery_limit", 3))))
    except (TypeError, ValueError):
        limit = 3
    on_log(f"运通全城：先结算昨日派遣，今日最多派遣 {limit} 单")

    def prepare(task) -> None:
        task.config[task.CONF_DAILY_LIMIT] = limit

    result_out: dict = {}
    ok = _run_headless_task(
        "异环-运通全城",
        CityDeliveryTask,
        config,
        prepare,
        on_log,
        stop_requested,
        max_seconds=1800,
        result_out=result_out,
    )
    task = result_out.get("task")
    info = getattr(task, "info", {}) or {}
    if ok and info.get("CityDeliveryCompleted") is not True:
        error = str(info.get("Error") or "未能派出任何订单")
        on_log(f"运通全城未完成：{error}")
        return False
    return ok


def run_anomaly_task(
    mode: str,
    settings,
    on_log: Callable[[str], None],
    stop_requested: Callable[[], bool],
    max_seconds: float = 3600,
) -> bool:
    """Run the vendored original anomaly task, including walking and combat."""
    _prepare_path()

    if mode == "domain":
        from nte_combat.tasks.AnomalyTask import AnomalyTask as TaskClass  # noqa: PLC0415

        type_labels = {
            "exp": "经验与甲硬币",
            "skill": "异能升级材料",
            "arc": "弧盘突破材料",
            "console": "空幕",
        }
        exp_labels = {"char": "角色经验", "arc": "弧盘经验", "coin": "甲硬币"}
        updates = {
            "任务类型": type_labels.get(settings.anomaly_domain_type, "经验与甲硬币"),
            "具体奖励目标": exp_labels.get(settings.anomaly_domain_exp_target, "角色经验"),
            "异能材料序号": max(1, int(settings.anomaly_domain_ability_id)),
            "弧盘材料序号": max(1, int(settings.anomaly_domain_arc_id)),
            "空幕序号": max(1, int(settings.anomaly_domain_console_id)),
            "领取奖励次数": max(0, int(settings.anomaly_domain_claim_count)),
            "循环模式": "停用",
        }
        label = "异象界域"
    elif mode == "pilgrimage":
        from nte_combat.tasks.AnomalyPilgrimage import AnomalyPilgrimage as TaskClass  # noqa: PLC0415

        updates = {
            "目标": [settings.pilgrimage_target],
            "每周开始运行日": settings.pilgrimage_start_day,
            "领取奖励次数": 0,
        }
        label = "异象巡礼"
    elif mode == "hunter":
        from nte_combat.tasks.AnomalyHunter import AnomalyHunter as TaskClass  # noqa: PLC0415

        updates = {
            "追猎目标": settings.hunter_target,
            "领奖失败时留在副本": bool(settings.hunter_keep_dungeon),
            "领取奖励次数": 0,
        }
        label = "异象追猎"
    else:
        on_log(f"未知异环任务模式：{mode}")
        return False

    from .character_center import sync_character_center

    sync_character_center(settings, on_log)

    config = build_config()
    config["locale"] = "zh_CN"
    session = _HeadlessEngineSession(config)
    tail_stop = session.tail_stop
    app = None
    window_watch_stop = None
    try:
        ensure_nte_window_before_run(on_log)
        window_watch_stop = start_nte_window_watch(on_log)
        app = session.open()
        on_log(f"异环原版任务：{label} 初始化…")
        try:
            app.headless_app.tr("异象界域")
        except Exception:
            pass
        task = app.get_task(TaskClass)[0]
        for key, value in updates.items():
            try:
                task.config[key] = value
            except Exception as error:
                on_log(f"设置{label}参数 {key} 失败：{error}")
        app.start_runtime()
        _prewarm_target_detector()
        _wait_capture_ready(app, on_log)

        ENGINE_LOG.parent.mkdir(parents=True, exist_ok=True)
        start = ENGINE_LOG.stat().st_size if ENGINE_LOG.is_file() else 0
        threading.Thread(
            target=_tail_log, args=(ENGINE_LOG, start, on_log, tail_stop), daemon=True
        ).start()

        deadline = time.time() + max_seconds if max_seconds > 0 else None

        def stop_later() -> None:
            while app is not None:
                if stop_requested():
                    break
                if deadline is not None and time.time() >= deadline:
                    on_log(f"{label}运行超时")
                    break
                time.sleep(0.2)
            if app is not None:
                try:
                    app.quit()
                except Exception:
                    pass

        threading.Thread(target=stop_later, daemon=True).start()
        on_log(f"异环原版任务：{label} 开始执行")
        app.run_task(task)
        if stop_requested() or (deadline is not None and time.time() >= deadline):
            return False
        error = _task_error(task)
        if error:
            on_log(f"{label}未完成：{error}")
            return False
        info = getattr(task, "info", {}) or {}
        if mode == "pilgrimage" and info.get("PilgrimageCompleted") is False:
            on_log(f"{label}未完成：未能确认巡礼领奖成功")
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        on_log(f"{label}原版任务失败：{exc}")
        return False
    finally:
        if window_watch_stop is not None:
            window_watch_stop.set()
        tail_stop.set()
        session.close()


def run_daily_nte_task(
    mode: str,
    settings,
    on_log: Callable[[str], None],
    stop_requested: Callable[[], bool],
    max_seconds: float = 1800,
    claim_results=None,
) -> bool:
    """Run one full original daily task from the vendored engine."""
    _prepare_path()

    if mode == "daily":
        from nte_combat.tasks.daily.DailyClaimTask import DailyClaimTask as TaskClass  # noqa: PLC0415

        updates = {"邮件": True, "活跃度奖励": True, "环期任务奖励": True}
        label = "每日领取"
    elif mode == "coffee":
        from nte_combat.tasks.daily.CoffeeTask import CoffeeTask as TaskClass  # noqa: PLC0415

        # Claim the accumulated income and leave restocking, purchases and
        # product optimisation to the player.  The runtime path reads the
        # individual action flags; only 领取收益 is enabled.
        updates = dict(COFFEE_CLAIM_ONLY_UPDATES)
        label = "一咖舍"
    elif mode == "store":
        from nte_combat.tasks.daily.StoreTask import StoreTask as TaskClass  # noqa: PLC0415

        updates = {"九百九十九夜": True}
        label = "商店购买"
    elif mode == "cinema":
        from nte_combat.tasks.daily.CinemaDateTask import CinemaDateTask as TaskClass  # noqa: PLC0415

        updates = {"约会目标": "", "允许约会目标兜底": True}
        label = "影院约会"
    else:
        on_log(f"未知异环日常模式：{mode}")
        return False

    # Coffee/claim/store/cinema are UI tasks that work with window messages.
    # Avoid bringing the game forward on every click; fishing and volleyball
    # keep the default foreground activation.
    interaction_class = None
    previous_auto_activate = True
    try:
        from nte_combat.interaction.NTEInteraction import NTEInteraction  # noqa: PLC0415

        interaction_class = NTEInteraction
        previous_auto_activate = NTEInteraction.allow_auto_activate
        NTEInteraction.allow_auto_activate = False
    except Exception:
        interaction_class = None

    config = build_config()
    config["locale"] = "zh_CN"
    session = _HeadlessEngineSession(config)
    tail_stop = session.tail_stop
    app = None
    window_watch_stop = None
    try:
        ensure_nte_window_before_run(on_log)
        window_watch_stop = start_nte_window_watch(on_log)
        app = session.open()
        on_log(f"异环原版任务：{label} 初始化…")
        try:
            app.headless_app.tr("每日任务")
        except Exception:
            pass
        task = app.get_task(TaskClass)[0]
        for key, value in updates.items():
            try:
                task.config[key] = value
            except Exception as error:
                on_log(f"设置{label}参数 {key} 失败：{error}")
        app.start_runtime()
        _wait_capture_ready(app, on_log)

        ENGINE_LOG.parent.mkdir(parents=True, exist_ok=True)
        start = ENGINE_LOG.stat().st_size if ENGINE_LOG.is_file() else 0
        threading.Thread(
            target=_tail_log, args=(ENGINE_LOG, start, on_log, tail_stop), daemon=True
        ).start()
        deadline = time.time() + max_seconds if max_seconds > 0 else None

        def stop_later() -> None:
            while app is not None:
                if stop_requested():
                    break
                if deadline is not None and time.time() >= deadline:
                    on_log(f"{label}运行超时")
                    break
                time.sleep(0.2)
            if app is not None:
                try:
                    app.quit()
                except Exception:
                    pass

        threading.Thread(target=stop_later, daemon=True).start()
        on_log(f"异环原版任务：{label} 开始执行")
        app.run_task(task)
        if stop_requested() or (deadline is not None and time.time() >= deadline):
            return False
        if mode == "daily":
            rows = getattr(task, "claim_results", {})
            if claim_results is not None:
                claim_results.update(rows)
            if not rows or not all(rows.values()):
                return False
        error = getattr(task, "_fatal_error", None) or _task_error(task)
        if error:
            on_log(f"{label}未完成：{error}")
            return False
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        on_log(f"{label}原版任务失败：{exc}")
        return False
    finally:
        if window_watch_stop is not None:
            window_watch_stop.set()
        tail_stop.set()
        if interaction_class is not None:
            interaction_class.allow_auto_activate = previous_auto_activate
        session.close()
