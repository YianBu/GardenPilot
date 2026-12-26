"""白银之城（SP）· 内置引擎运行桥接。

把 ``config/sp.json`` 的 GardenPilot 设置映射为上游「一键日常」/「咖啡工坊」
任务的配置键，绑定当前游戏窗口后在无窗口 ``gpcore`` 运行时里执行。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from .. import vendor_engine
from ..games import get_game
from ..orchestration.steps import LauncherStepExecutor
from ..paths import LOG_DIR
from ..window import ensure_game_window_size, find_game_window
from . import engine_config
from .settings import (
    COFFEE_AUTO_CLAIMS,
    TRAINING_OFF,
    TRAINING_AUTO_RATE,
    SpSettings,
    load_settings,
    training_dungeon_valid,
)

_DAILY_FAILURE_HINTS = (
    "有模块失败",
    "结果待核验",
    "结果未确认",
    "未确认返回",
    "总超时",
    "未授权",
    "已有任务在运行",
    "部分完成",
)


def training_ready(settings: SpSettings) -> bool:
    """Whether 历练 can run: a dungeon is chosen (stamina use is always authorized)."""
    return training_dungeon_valid(settings)


def daily_unified_config(settings: SpSettings, mode: str = "daily", *, test_mode: bool = False) -> dict:
    """Build the upstream DailyUnifiedTask config for *mode*."""
    if mode == "daily":
        # 每日主任务只跑体力刷本（历练）；城市地产/邮件/漫游/侦探行令是每日任务后的附加任务，各自独立运行。
        estate = mail = roam = detective = False
        training_selected = True
    else:
        which = mode.split(":", 1)[-1]
        estate = which == "estate"
        mail = which == "mail"
        roam = which == "roam"
        detective = which == "detective"
        training_selected = which == "training"
    training_ok = training_selected and training_ready(settings)
    config: dict = {
        "城市地产": estate,
        "邮件": mail,
        "城中漫游/足迹": roam,
        "侦探行令": detective,
        "历练目标": settings.training_target if training_ok else "不刷",
        # 按培养目标选副本：优先读游戏内培养目标列表，无可用目标时回退到上面的分类与副本。
        "按培养目标选副本": bool(settings.training_by_goal),
        "仅显示当前危情等级所需材料": bool(settings.training_goal_only),
        # 消耗精力领奖固定开启；倍率/场数由引擎按每场实时余额自动计算。
        "允许消耗精力领奖": True,
        "领取倍率": TRAINING_AUTO_RATE,
        "连续挑战上限（场）": 8,
        "本轮精力预算（0仅单场）": 480,
        "预留精力（0不预留）": 0,
        "左键长按普攻": bool(settings.combat_hold_attack),
        "右键格挡（时缓中央化解提示）": bool(settings.combat_parry),
        "Shift 闪避（时缓中央闪避提示）": bool(settings.combat_dodge),
        "保存执行报告": False,
        "总超时（秒）": int(settings.daily_timeout),
        "Exit After Task": False,
    }
    if training_ok:
        target = settings.training_target
        config[target] = settings.training_dungeons[target]
        if test_mode:
            # 测试页：只核对到入场页前，由引擎在提交进入战斗之前停止。
            config["测试模式（不消耗精力）"] = True
    return config


def coffee_config(settings: SpSettings, *, test_mode: bool = False) -> dict:
    if test_mode:
        # 测试页：领取次数 0 = 打到结算页不领奖，不消耗行程；只做一圈，不续下一关。
        return {
            "领取次数": 0,
            "通关后进入下一关": False,
            "当前关为末关": True,
            "末关额外次数": 0,
            "总超时（秒）": int(settings.coffee_timeout),
            "Exit After Task": False,
        }
    return {
        # 自动领取：每次消耗 20 空闲行程，直到剩余不足 20。
        "领取次数": COFFEE_AUTO_CLAIMS,
        "总超时（秒）": int(settings.coffee_timeout),
        "Exit After Task": False,
    }


def _bind_game_window(on_log: Callable[[str], None]) -> None:
    window = find_game_window(get_game("sp"))
    if window is None:
        on_log("白银之城：未找到游戏窗口，请先启动游戏并停留在可见的 16:9 窗口。")
        return
    try:
        # 上游模板按 1920×1080 标定：绑定前把客户区拉到基准尺寸（执行器已调整时是空操作）。
        if window.client_rect() != (1920, 1080):
            ensure_game_window_size(get_game("sp"), on_log)
            window = find_game_window(get_game("sp")) or window
    except Exception as exc:  # noqa: BLE001 - binding reports its own mismatch below
        on_log(f"白银之城：调整窗口到 1920x1080 失败：{exc}")
    try:
        import psutil
        import win32gui
        import win32process

        title = win32gui.GetWindowText(window.hwnd)
        _, pid = win32process.GetWindowThreadProcessId(window.hwnd)
        pid = int(pid or window.pid or 0)
        path = psutil.Process(pid).exe() if pid else ""
        from sp_engine import estate_live

        estate_live.bind(window.hwnd, title, path, pid)
    except Exception as exc:  # noqa: BLE001 - tasks report their own binding error
        on_log(f"白银之城：绑定游戏窗口失败：{exc}")


def _daily_outcome(result: dict) -> dict:
    info = result.get("info") or {}
    summary = str(info.get("任务结果") or "")
    unverified = bool(info.get("待核验") or info.get("执行状态") not in (None, "", "completed"))
    if not unverified and "· 完成 ·" in summary:
        return result
    if "无启用项目" in summary:
        result["ok"] = False
        result["error"] = "未启用任何每日任务模块"
        return result
    if unverified or any(hint in summary for hint in _DAILY_FAILURE_HINTS):
        details = []
        for key, value in info.items():
            key_text = str(key)
            if not key_text.startswith("结果 · "):
                continue
            value_text = str(value)
            if value_text.startswith("已完成") or value_text.startswith("已跳过"):
                continue
            details.append(f"{key_text[len('结果 · '):]}：{value_text}")
        result["ok"] = False
        result["error"] = "；".join([*details, summary or "引擎未核验本项任务"])
        return result
    if "完成" not in summary:
        result["ok"] = False
        result["error"] = summary or "一键日常未完成"
    return result


class _StopAdapter:
    """把可调用对象包装成 launcher 需要的 ``threading.Event`` 接口。"""

    def __init__(self, check: Callable[[], bool] | None) -> None:
        self._check = check

    def is_set(self) -> bool:
        return bool(self._check and self._check())

    def wait(self, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() < deadline:
            if self.is_set():
                return True
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        return self.is_set()


def run_sp_task(
    task_key: str,
    settings: SpSettings | None = None,
    *,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
    max_seconds: float = 0,
    idle_timeout: float = 900.0,
    test_mode: bool = False,
) -> dict:
    """Run one vendored 白银之城 task headlessly; returns a result dict."""
    if task_key not in engine_config.TASK_CLASSES:
        on_log(f"未知的白银之城任务：{task_key}")
        return {"ok": False, "stopped": False, "error": f"未知任务 {task_key}", "info": {}}
    settings = settings or load_settings()
    if stop_requested is None:
        stop_requested = lambda: False  # noqa: E731
    mode = engine_config.task_mode(task_key)
    _label = engine_config.TASK_CLASSES[task_key][2]

    if mode in ("daily", "module:training") and not training_ready(settings):
        message = "历练未就绪，请选择历练目标与副本。"
        on_log(message)
        return {"ok": False, "stopped": False, "error": message, "info": {"未执行": True}}

    engine_config.prepare_paths()
    engine_config.ensure_engine_dirs()
    from .launcher import clear_recently_launched, launch_sp, recently_launched

    window_running = find_game_window(get_game("sp")) is not None
    launched_cold = window_running and recently_launched()
    if not window_running:
        if not launch_sp(on_log, _StopAdapter(stop_requested)):
            message = "未能启动白银之城：请确认官方启动器可以开始游戏（可能需要手动登录或更新）"
            return {
                "ok": False,
                "stopped": bool(stop_requested()),
                "error": message,
                "info": {},
            }
        launched_cold = True
    # 冷启动得到的窗口还停在启动/标题画面，交给上游标题页识别等待并点击进入；
    # 已经在运行（大世界或主菜单）时只做只读确认。
    already_running = not launched_cold
    _bind_game_window(on_log)

    config = engine_config.build_engine_config()
    task_class = engine_config.load_task_class(task_key)
    configs = {
        "DailyUnifiedTask": daily_unified_config(settings, mode, test_mode=test_mode),
        "CoffeeTask": coffee_config(settings, test_mode=test_mode),
        "TrainingTask": {"Exit After Task": False},
    }
    previous_prepare = None

    def prepare(task, app) -> None:
        nonlocal previous_prepare
        engine_config.apply_task_config(app, configs)
        try:
            # 复用上游命令行入口：首个任务开始前确认标题页并点击进入大世界/主菜单。
            from gpcore.task.TaskExecutor import TaskExecutor
            from sp_engine.launcher import install_task_entry

            previous_prepare = TaskExecutor._prepare_task_for_run
            install_task_entry(already_running=already_running)
        except Exception as exc:  # noqa: BLE001
            message = f"白银之城：标题界面自动进入初始化失败：{exc}"
            on_log(message)
            if launched_cold:
                # 冷启动停在标题画面：初始化失败必须明确失败，不能继续执行任务操作。
                raise RuntimeError(message) from exc

    try:
        result = vendor_engine.run_headless_task(
            label=f"白银之城-{_label}",
            task_class=task_class,
            config=config,
            prepare=prepare,
            on_log=on_log,
            on_status=on_status,
            stop_requested=stop_requested,
            log_path=engine_config.ENGINE_LOG,
            max_seconds=max_seconds,
            idle_timeout=idle_timeout,
        )
    finally:
        # 上游只在首个任务真正执行时还原 _prepare_task_for_run；任务未跑起来时
        # 在这里还原，避免同一进程的下一次运行叠加标题页钩子。
        if previous_prepare is not None:
            try:
                from gpcore.task.TaskExecutor import TaskExecutor

                TaskExecutor._prepare_task_for_run = previous_prepare
            except Exception as exc:  # noqa: BLE001
                on_log(f"白银之城：还原标题页进入钩子失败：{exc}")
        clear_recently_launched()
    if result.get("stopped") or not result.get("ok"):
        return result
    info = result.get("info") or {}
    if test_mode and mode == "coffee":
        text = str(info.get("结果") or "")
        if "到达结算页" in text or "未领取" in text:
            result["evidence"] = "测试模式：" + text
            return result
        result["ok"] = False
        result["error"] = text or "咖啡工坊测试未到达结算页"
        return result
    if test_mode and mode in ("daily", "module:training"):
        preview = str(info.get("历练测试") or "")
        if preview:
            result["evidence"] = preview
            result["ok"] = True
            result["error"] = ""
            return result
        return _daily_outcome(result)
    if mode == "coffee":
        balance = info.get("已核验剩余行程")
        if type(balance) is not int or not 0 <= balance < 20:
            result["ok"] = False
            result["error"] = str(info.get("结果") or "未确认剩余行程不足 20")
        return result
    return _daily_outcome(result)


class SpLaunchWorker(QObject):
    """白银之城（SP）· 不阻塞界面的启动后台线程。"""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    def _emit(self, message: str) -> None:
        self.log.emit(message)
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with (LOG_DIR / "sp_launcher.log").open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
        except Exception:
            pass

    @Slot()
    def run(self) -> None:
        ok = False
        try:
            from .launcher import launch_sp

            ok = launch_sp(self._emit, self.stop_event)
        except Exception as exc:  # noqa: BLE001 - surfaced to the task log
            self._emit(f"启动白银之城失败：{exc}")
        self.finished.emit(bool(ok))


class SpLaunchExecutor(LauncherStepExecutor):
    """白银之城（SP）· 自动通过官方启动器启动游戏的步骤执行器。"""

    worker_type = SpLaunchWorker

    def __init__(self, owner, keys) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = "sp"
        self.start_status = "正在启动白银之城…"
        self.launch_notices = ["未找到白银之城窗口，正在通过官方启动器启动游戏…"]
        self.worker: SpLaunchWorker | None = None

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("正在等待白银之城")
