"""蓝色星原（AP）· 内置引擎运行桥接。

把 ``config/ap.json`` 的 GardenPilot 设置映射为上游任务的配置键，
然后在无窗口的 ``gpcore`` 运行时里执行对应的一次性任务。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from .. import headless_engine
from ..engine_scope import engine_entry
from ..orchestration.steps import LauncherStepExecutor
from ..paths import LOG_DIR
from . import boss_rotation, engine_config
from .settings import (
    BOSS_COMMISSION_STAGES,
    COMMISSION_TARGETS,
    CRISIS_PERMANENT_BOSSES,
    CROP_KEYS,
    MAX_DIFFICULTY,
    SEED_KEYS,
    WANGE_STAGES,
    ApSettings,
    load_settings,
    normalize_boss_order,
)


def boss_rotation_config(settings: ApSettings) -> dict:
    """首领挑战轮换的上游配置：顺序、本轮起点与进度文件。"""
    order = []
    if settings.commission_target in BOSS_COMMISSION_STAGES:
        order = normalize_boss_order(settings.commission_boss_order)
    if not order:
        return {
            "首领挑战顺序": [],
            "首领挑战起始": "",
            "首领挑战进度文件": "",
        }
    state = boss_rotation.load_state()
    return {
        "首领挑战顺序": order,
        "首领挑战起始": boss_rotation.resolve_start(order, state),
        "首领挑战进度文件": str(boss_rotation.store_path()),
    }


def home_daily_config(settings: ApSettings) -> dict:
    """家园每日（上游 HomeDailyTask）的配置键。"""
    limits = {seed: int(settings.home_seed_limits.get(seed, 0)) for seed in SEED_KEYS}
    buy_seeds = bool(settings.home_auto_buy_seeds and any(limits.values()))
    ratios = {name: int(settings.home_crop_ratios.get(name, 0)) for name in CROP_KEYS}
    crafts = [
        {"item": int(key), "reserve": int(reserve)}
        for key, reserve in settings.home_craft_items.items()
    ]
    sales = [{"item": int(key)} for key in settings.home_sale_items]
    return {
        "自动买种子": buy_seeds,
        **limits,
        "调整耕作小屋": bool(settings.home_adjust_farm),
        "产物比例": ratios,
        "家园订单": bool(settings.home_orders),
        "提交普通订单": bool(settings.order_submit_normal),
        "刷新材料不足订单": bool(settings.order_refresh_insufficient),
        "使用元素石炉转换": bool(settings.order_use_kiln),
        "制作": bool(settings.home_craft),
        "出售": bool(settings.home_sell),
        "制作清单": crafts,
        "出售清单": sales,
        "仅涨价时出售": bool(settings.home_sell_increased_only),
        "定时收菜出售": bool(settings.home_timed_collect_sell),
        "提前出售分钟数": int(settings.home_sell_lead_minutes),
    }


def task_configs(settings: ApSettings, *, test_mode: bool = False) -> dict[str, dict]:
    """Return the upstream config values for every registered task class."""
    daily_tasks = set(settings.daily_tasks)
    configs: dict[str, dict] = {
        # 核心一键日常只跑委托每日；家园每日 / 每日收菜 / 制作出售
        # 作为每日任务后的附加任务由各自的任务类单独执行。
        "DailyTask": {
            "家园每日": False,
            "委托每日": "ap_commission_daily" in daily_tasks,
            "每日收菜": False,
            "等待制作出售": False,
            "更新背包库存": False,
            "多账户模式": False,
            "多账户独立配置": False,
            "生成汇总文件": False,
            "自动打开汇总文件": False,
        },
        "HomeDailyTask": home_daily_config(settings),
        "HomeProductionTask": {
            # GardenPilot 不关闭游戏等待回访，保持游戏打开。
            "等待回访时关闭游戏": False,
            "关闭游戏等待分钟数": 30,
        },
        "ShinyTreasureTask": {},
        "HomeIncubateTask": {"孵化带特殊标志的蛋": False},
        "CommissionDailyTask": {
            "选择委托": settings.commission_target,
            # 固定由脚本自动战斗（上游默认），不提供游戏内托管配置。
            "使用游戏内自动战斗": False,
            # 测试页：到委托页核对目标、体力与挑战按钮后停在开战前，不消耗体力。
            "测试模式（不消耗体力）": bool(test_mode),
            "委托难度": max(0, min(MAX_DIFFICULTY, int(settings.commission_difficulty or 0))),
            **boss_rotation_config(settings),
        },
        "ClaimDailyTask": {"删除已读邮件": False},
        # 周常任务独立运行，不接入每日流程；测试页停在开战前不消耗体力/道具，
        # 设置里的「测试模式（不领取奖励）」则打完在结算界面选择不领取结算。
        "WeeklyWangeTask": {
            "选择副本": settings.weekly_wange_target,
            "委托难度": max(0, min(MAX_DIFFICULTY, int(settings.weekly_wange_difficulty or 0))),
            "使用游戏内自动战斗": False,
            "测试模式（不消耗体力）": bool(test_mode),
            "测试模式（不领取奖励）": bool(settings.weekly_wange_test_no_claim),
        },
        "WeeklyCrisisTask": {
            "常驻目标": settings.weekly_crisis_target,
            "限时目标一": settings.weekly_crisis_limited_first,
            "限时目标二": settings.weekly_crisis_limited_second,
            "使用游戏内自动战斗": False,
            "测试模式（不消耗道具）": bool(test_mode),
            "测试模式（不领取奖励）": bool(settings.weekly_crisis_test_no_claim),
        },
        # 测试页一次性「往厄残影解锁难度」：逐副本逐档打完选不领取结算直到 VI。
        "WeeklyWangeUnlockTask": {
            "使用游戏内自动战斗": False,
        },
    }
    for values in configs.values():
        values["Exit After Task"] = False
    return configs


@engine_entry(rejected=headless_engine.rejected_task)
def run_ap_task(
    task_key: str,
    settings: ApSettings | None = None,
    *,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
    max_seconds: float = 0,
    idle_timeout: float = 900.0,
    test_mode: bool = False,
) -> dict:
    """Run one built-in 蓝色星原 task headlessly; returns a result dict."""
    if test_mode and task_key not in (
        "ap_commission_daily",
        "ap_weekly_wange",
        "ap_weekly_crisis",
    ):
        raise ValueError("该任务没有免消耗测试入口")
    if task_key not in engine_config.TASK_CLASSES:
        on_log(f"未知的蓝色星原任务：{task_key}")
        return {"ok": False, "stopped": False, "error": f"未知任务 {task_key}", "info": {}}
    settings = settings or load_settings(strict=True)
    if stop_requested is None:
        stop_requested = lambda: False  # noqa: E731
    if task_key == "ap_daily" and "ap_commission_daily" not in settings.daily_tasks:
        on_log("未选择委托类型，请在日常任务页勾选一种委托。")
        return {"ok": False, "stopped": False, "error": "未选择委托类型", "info": {}}
    if task_key in ("ap_daily", "ap_commission_daily") and settings.commission_target not in COMMISSION_TARGETS:
        message = "委托目标已失效，请在日常任务页重新选择关卡。"
        on_log(message)
        return {"ok": False, "stopped": False, "error": message, "info": {"未执行": True}}
    if task_key == "ap_weekly_wange" and settings.weekly_wange_target not in WANGE_STAGES:
        message = "往厄残影副本已失效，请在周常任务页重新选择副本。"
        on_log(message)
        return {"ok": False, "stopped": False, "error": message, "info": {"未执行": True}}
    if task_key == "ap_weekly_crisis" and settings.weekly_crisis_target not in CRISIS_PERMANENT_BOSSES:
        message = "危机讨伐常驻目标已失效，请在周常任务页重新选择。"
        on_log(message)
        return {"ok": False, "stopped": False, "error": message, "info": {"未执行": True}}
    config = engine_config.build_engine_config()
    task_class = engine_config.load_task_class(task_key)
    label = engine_config.TASK_CLASSES[task_key][2]
    configs = task_configs(settings, test_mode=test_mode)

    def prepare(task, app) -> None:
        engine_config.apply_task_config(app, configs)
        target = engine_config.TASK_CLASSES[task_key][1]
        headless_engine.require_task_config(task, target, configs[target])
        task._garden_preview_only = test_mode

    result = headless_engine.run_headless_task(
        label=f"蓝色星原-{label}",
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
    return _task_outcome(task_key, result, test_mode=test_mode)


def _task_outcome(task_key: str, result: dict, *, test_mode: bool = False) -> dict:
    info = result.get("info") or {}
    result["evidence"] = str(
        info.get("周常结算")
        or info.get("委托每日结算")
        or info.get("家园每日结算")
        or info.get("制作出售结算")
        or ""
    )
    if test_mode and result.get("ok") and not result.get("stopped"):
        expected = {
            "ap_commission_daily": ("委托每日结算", "单人挑战按钮已识别 · 停在开战前（未消耗体力）"),
            "ap_weekly_wange": ("周常结算", "单人挑战按钮已识别 · 停在开战前（未消耗体力）"),
            "ap_weekly_crisis": ("周常结算", "单人挑战按钮已识别 · 停在开战前（未消耗道具）"),
        }
        key, receipt = expected.get(task_key, ("", ""))
        text = str(info.get(key) or "")
        if (result.get("preview_receipt") != task_key or not receipt
                or not text.startswith("测试模式：") or receipt not in text):
            result.update(ok=False, error="未确认免消耗测试通过：" + (text or "缺少预览回执"))
        result["evidence"] = text
        return result
    if task_key != "ap_daily" or not result.get("ok") or result.get("stopped"):
        return result

    status = info.get("执行结果")
    if not isinstance(status, dict) or not all(
        isinstance(status.get(state), list) for state in ("success", "failed", "aborted", "all")
    ):
        result.update(ok=False, error="未取得有效的每日任务执行结果")
        return result
    failed = [str(key) for state in ("failed", "aborted", "all") for key in status[state]]
    if failed:
        result.update(ok=False, error="未完成：" + "、".join(failed))
    elif "委托每日" not in status["success"]:
        result.update(ok=False, error="未确认委托每日完成")
    if not result["evidence"]:
        result["evidence"] = "、".join(map(str, status["success"]))
    return result


class ApLaunchWorker(QObject):
    """蓝色星原（AP）· 不阻塞界面的启动与进入游戏后台线程。"""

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
            with (LOG_DIR / "ap_launcher.log").open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
        except Exception:
            pass

    @Slot()
    def run(self) -> None:
        ok = False
        try:
            from .launcher import launch_ap

            ok = launch_ap(self._emit, self.stop_event)
        except Exception as exc:  # noqa: BLE001 - surfaced to the task log
            self._emit(f"启动蓝色星原失败：{exc}")
        self.finished.emit(bool(ok))


class ApLaunchExecutor(LauncherStepExecutor):
    """蓝色星原（AP）· 检查游戏更新、按需启动并进入主界面的步骤执行器。"""

    worker_type = ApLaunchWorker

    def __init__(self, owner, keys, *, admin: bool = False) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = "ap"
        self.start_status = "正在检查蓝色星原更新并进入游戏…"
        self.launch_notices = ["正在检查蓝色星原窗口、游戏更新与登录状态…"]
        if not admin:
            self.launch_notices.append(
                "提示：自动启动或更新蓝色星原需要管理员权限，请以管理员身份运行 GardenPilot。"
            )
        self.worker: ApLaunchWorker | None = None

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("正在等待蓝色星原")
