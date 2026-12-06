"""Run the vendored daily-task engine from GardenPilot."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .game_paths import find_wuthering_launcher
from .window import find_game_window


ENGINE_DIR = Path(__file__).resolve().parent / "engine"
ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ENGINE_DIR.parents[1]
os.environ.setdefault("GARDENPILOT_ENGINE_DIR", str(ENGINE_DIR))
os.environ.setdefault("GARDENPILOT_ROOT", str(ROOT))
CONFIG_DIR = ENGINE_DIR / "configs"
LOG_PATH = ROOT / "logs" / "daily_engine.log"
SETTINGS_PATH = ROOT / "config" / "daily_settings.json"

# Wuthering Waves can spend several minutes in the launcher, login and
# loading screens on a cold start.  The engine default of 120 seconds gives
# up long before the game window is ready on slower machines.
GAME_START_TIMEOUT = 900

FARM_CULTIVATION = "Cultivation Target"
FARM_TACET = "Tacet Suppression"
FARM_FORGERY = "Forgery Challenge"
FARM_SIMULATION = "Simulation Challenge"

ADDITIONAL_CHECK_GARDEN = "Check Weekly Garden"
ADDITIONAL_MERGE_ECHO = "Merge Echo If discarded > 1000"
ADDITIONAL_FARM_4C = "Teleport and Farm 4C Echo"

DEFAULT_SETTINGS = {
    "farm": FARM_CULTIVATION,
    "tacet_index": 1,
    "forgery_index": 1,
    "material": "Shell Credit",
    "check_garden": True,
    "merge_echo": False,
    "farm_4c": False,
    "exit_after": False,
    "auto_target": True,
    "use_liberation": True,
    "switch_healer": True,
    "iuno_c6": False,
    "roccia_c6": False,
    "chisa_dps": False,
    "suoming_dps": False,
    "loop_seconds": 60,
}


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        if SETTINGS_PATH.is_file():
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                settings.update({key: data[key] for key in settings if key in data})
    except Exception:
        pass
    return settings


def save_settings(settings: dict) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _read_json(name: str) -> dict:
    path = CONFIG_DIR / name
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _write_json(name: str, data: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    (CONFIG_DIR / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8"
    )


def _prepare_configs(settings: dict) -> None:
    daily = _read_json("DailyTask.json")
    daily.update(
        {
            "Which to Farm": settings.get("farm", FARM_CULTIVATION),
            "Which Tacet Suppression to Farm": int(settings.get("tacet_index", 1)),
            "Which Forgery Challenge to Farm": int(settings.get("forgery_index", 1)),
            "Material Selection": settings.get("material", "Shell Credit"),
            "Additional Tasks to Run After Daily Task": [
                name
                for name, enabled in (
                    (ADDITIONAL_CHECK_GARDEN, settings.get("check_garden", True)),
                    (ADDITIONAL_MERGE_ECHO, settings.get("merge_echo", False)),
                    (ADDITIONAL_FARM_4C, settings.get("farm_4c", False)),
                )
                if enabled
            ],
            "Exit After Task": bool(settings.get("exit_after", False)),
        }
    )
    daily.pop("Farm Nightmare Nest for Daily Echo", None)
    _write_json("DailyTask.json", daily)

    characters = _read_json("Character Config.json")
    characters.update(
        {
            "Iuno C6": bool(settings.get("iuno_c6", False)),
            "Roccia C6": bool(settings.get("roccia_c6", False)),
            "Chisa DPS": bool(settings.get("chisa_dps", False)),
            "Suoming DPS": bool(settings.get("suoming_dps", False)),
        }
    )
    _write_json("Character Config.json", characters)

    combat = _read_json("AutoCombatTask.json")
    combat.update(
        {
            "_enabled": True,
            "Auto Target": bool(settings.get("auto_target", True)),
            "Use Liberation": bool(settings.get("use_liberation", True)),
            "Check Levitator": True,
            "Switch to Healer before and after Combat": bool(settings.get("switch_healer", True)),
        }
    )
    _write_json("AutoCombatTask.json", combat)

    if settings.get("farm_4c", False):
        echo = _read_json("FarmEchoTask.json")
        echo.update(
            {
                "Teleport to Boss": "Boss Challenge",
                "Which Boss Challenge to Teleport": 1,
                "Boss Level": "80",
                "Repeat Farm Count": 10000,
                "Combat Wait Time": 0,
                "Echo Pickup Method": "Walk",
                "Use Liberation": True,
                "Switch to Healer before and after Combat": True,
            }
        )
        _write_json("FarmEchoTask.json", echo)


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


def _wants_raw_log_line(text: str) -> bool:
    """Keep the flow log readable: only surface problems and launch details."""
    if "windows_graphics:" in text:
        return False
    if " ERROR " in text or " WARNING " in text:
        return True
    return "process:try execute" in text


_STAGE_LABELS = {
    "claim daily": "领取每日任务奖励",
    "claim mail": "领取邮件",
    "check weekly garden": "检查每周乐园",
    "check discarded echo": "检查并融合声骸",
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
    "used all stamina": "体力已用尽",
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

    def __call__(self, done, error, seconds_left) -> None:
        if error:
            self.on_log("每日任务：游戏启动或登录失败 - " + str(error))
            self.last_remaining = None
            return
        if done:
            if not self.ready:
                self.on_log("每日任务：游戏窗口已就绪，开始执行")
                self.ready = True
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


def _watch_task_progress(task, on_log: Callable[[str], None], stop: threading.Event) -> None:
    """Turn the engine task's info dictionary into readable progress lines."""
    last = {}
    while not stop.wait(0.2):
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
    windows = dict(cfg.get("windows") or {})
    original_calculate = windows.get("calculate_pc_exe_path")

    def _calculate_pc_exe_path(running_path=None):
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
    cfg["windows"] = windows
    cfg.pop("gui", None)
    cfg["use_gui"] = False
    cfg["locale"] = "zh_CN"
    cfg["debug"] = False
    cfg["check_mutex"] = False
    cfg["start_timeout"] = GAME_START_TIMEOUT
    cfg["mcp"] = {"enabled": False}
    cfg["disable_console_log"] = True
    cfg["log_file"] = str(LOG_PATH)
    cfg["error_log_file"] = str(ROOT / "logs" / "daily_engine_error.log")
    cfg["echo_model_path"] = str(ENGINE_DIR / "assets" / "echo_model" / "echo.onnx")
    return cfg


def run_engine(
    mode: str,
    settings: dict,
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    max_seconds: float = 0,
) -> bool:
    """Run one engine task. mode is 'daily' or 'character'."""
    if str(ENGINE_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINE_DIR))
    _prepare_configs(settings)
    tail_stop = threading.Event()
    watch_done = threading.Event()
    progress_done = threading.Event()
    tail_thread = None
    progress_thread = None
    app = None
    communicate = None
    startup_reporter = None
    original_argv = list(sys.argv)
    original_stdout = sys.stdout
    original_stderr = sys.stderr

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
        if find_game_window("wuthering") is None:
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
                on_log(
                    "每日任务：未找到鸣潮启动器。请确认游戏目录，"
                    "或在 config/game_paths.json 中填写 wuthering 路径。"
                )
                return False

        gpcore.GPCore.exit_event.clear()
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

        startup_reporter = _StartupReporter(on_log)
        communicate.starting_emulator.connect(startup_reporter)

        def watch_stop() -> None:
            while not watch_done.is_set():
                if stop_event.wait(0.2):
                    if app is not None:
                        try:
                            app.quit()
                        except Exception:
                            pass
                    return

        threading.Thread(target=watch_stop, daemon=True).start()

        task_class = AutoCombatTask if mode == "character" else DailyTask
        task = None
        try:
            task = app.get_onetime_task(task_class)
        except Exception as exc:  # noqa: BLE001 - progress is optional
            on_log("每日任务：无法连接进度监控 - " + str(exc))
            task = None
        if task is not None:
            on_log("每日任务：已连接进度监控")
            progress_thread = threading.Thread(
                target=_watch_task_progress, args=(task, on_log, progress_done), daemon=True
            )
            progress_thread.start()

        start = LOG_PATH.stat().st_size if LOG_PATH.is_file() else 0
        tail_thread = threading.Thread(
            target=_tail_log, args=(LOG_PATH, start, on_log, tail_stop), daemon=True
        )
        tail_thread.start()

        if mode == "character":
            duration = max(1.0, float(settings.get("loop_seconds", 60)))
            on_log(f"角色循环：开始自动战斗，最长 {duration:.0f} 秒")

            def stop_later() -> None:
                deadline = time.time() + duration
                while time.time() < deadline and not stop_event.is_set():
                    time.sleep(0.2)
                if app is not None:
                    app.quit()

            threading.Thread(target=stop_later, daemon=True).start()
            app.run_task(task or AutoCombatTask)
        else:
            on_log("每日任务：启动完整流程")
            farm = settings.get("farm")
            on_log("每日任务：刷取目标：" + _FARM_LABELS.get(farm, farm or "未指定"))
            on_log("每日任务：等待进入大世界…")
            app.run_task(task or task_class)
            on_log("每日任务：流程结束")

        if max_seconds > 0:
            pass
        return True
    except Exception as exc:  # noqa: BLE001 - reported to the UI
        on_log("引擎错误：" + _engine_error_text(exc))
        return False
    finally:
        if communicate is not None and startup_reporter is not None:
            try:
                communicate.starting_emulator.disconnect(startup_reporter)
            except Exception:
                pass
        watch_done.set()
        progress_done.set()
        tail_stop.set()
        if progress_thread is not None:
            progress_thread.join(timeout=1)
        if tail_thread is not None:
            tail_thread.join(timeout=1)
        if app is not None:
            try:
                app.quit()
            except Exception:
                pass
        sys.argv = original_argv
        sys.stdout = original_stdout
        sys.stderr = original_stderr
