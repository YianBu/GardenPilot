"""蓝色星原（AP）· 内置引擎配置与任务目录。"""

from __future__ import annotations

from garden_pilot.runtime.engine.scope import prepare_runtime as prepare_paths
from ..paths import CONFIG_DIR, LOG_DIR
from .assets import ASSETS_DIR, I18N_DIR
from .translations import load_catalog

ENGINE_DIR = CONFIG_DIR / "ap" / "engine"
CONFIGS_DIR = ENGINE_DIR / "configs"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
USER_DATA_DIR = ENGINE_DIR / "user_data"
ENGINE_LOG = LOG_DIR / "ap_engine.log"
ENGINE_ERROR_LOG = LOG_DIR / "ap_engine_error.log"

# GardenPilot 任务 key → (引擎模块, 类名, 日志用显示名)
TASK_CLASSES: dict[str, tuple[str, str, str]] = {
    "ap_daily": ("garden_pilot.ap.engine.tasks.onetime.daily_task", "DailyTask", "一键日常"),
    "ap_home_daily": (
        "garden_pilot.ap.engine.tasks.onetime.home_daily_task",
        "HomeDailyTask",
        "家园每日",
    ),
    "ap_commission_daily": (
        "garden_pilot.ap.engine.tasks.onetime.commission_daily_task",
        "CommissionDailyTask",
        "委托每日",
    ),
    "ap_claim_daily": (
        "garden_pilot.ap.engine.tasks.onetime.claim_daily_task",
        "ClaimDailyTask",
        "每日收菜",
    ),
    "ap_home_production": (
        "garden_pilot.ap.engine.tasks.onetime.home_inventory_task",
        "HomeProductionTask",
        "制作出售",
    ),
    "ap_shiny_treasure": (
        "garden_pilot.ap.engine.tasks.onetime.shiny_treasure_task",
        "ShinyTreasureTask",
        "闪亮奇珍",
    ),
    "ap_weekly_wange": (
        "garden_pilot.ap.engine.tasks.onetime.weekly_task",
        "WeeklyWangeTask",
        "往厄残影",
    ),
    "ap_weekly_crisis": (
        "garden_pilot.ap.engine.tasks.onetime.weekly_task",
        "WeeklyCrisisTask",
        "危机讨伐",
    ),
    "ap_weekly_wange_unlock": (
        "garden_pilot.ap.engine.tasks.onetime.weekly_task",
        "WeeklyWangeUnlockTask",
        "往厄残影解锁难度",
    ),
}

# 一次性任务注册表（上游 config.onetime_tasks 的精简版）。
ONETIME_TASKS: tuple[tuple[str, str], ...] = (
    ("garden_pilot.ap.engine.tasks.onetime.daily_task", "DailyTask"),
    ("garden_pilot.ap.engine.tasks.onetime.home_daily_task", "HomeDailyTask"),
    ("garden_pilot.ap.engine.tasks.onetime.home_hatch_task", "HomeHatchTask"),
    ("garden_pilot.ap.engine.tasks.onetime.home_incubate_task", "HomeIncubateTask"),
    ("garden_pilot.ap.engine.tasks.onetime.commission_daily_task", "CommissionDailyTask"),
    ("garden_pilot.ap.engine.tasks.onetime.claim_daily_task", "ClaimDailyTask"),
    ("garden_pilot.ap.engine.tasks.onetime.shiny_treasure_task", "ShinyTreasureTask"),
    ("garden_pilot.ap.engine.tasks.onetime.home_inventory_task", "HomeProductionTask"),
    ("garden_pilot.ap.engine.tasks.onetime.home_inventory_task", "HomeInventoryTask"),
    ("garden_pilot.ap.engine.tasks.onetime.weekly_task", "WeeklyWangeTask"),
    ("garden_pilot.ap.engine.tasks.onetime.weekly_task", "WeeklyCrisisTask"),
    ("garden_pilot.ap.engine.tasks.onetime.weekly_task", "WeeklyWangeUnlockTask"),
)

def ensure_engine_dirs() -> None:
    for folder in (
        ENGINE_DIR,
        CONFIGS_DIR,
        SCREENSHOTS_DIR,
        USER_DATA_DIR,
        USER_DATA_DIR / "configs",
        USER_DATA_DIR / "home",
        USER_DATA_DIR / "reports",
        USER_DATA_DIR / "combat",
        ENGINE_DIR / "cache",
        LOG_DIR,
    ):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def load_task_class(task_key: str):
    module_path, class_name, _label = TASK_CLASSES[task_key]
    import importlib

    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def build_engine_config() -> dict:
    """Return the headless gpcore configuration for the built-in engine."""
    prepare_paths()
    ensure_engine_dirs()
    import garden_pilot.ap.engine.config as ap_config

    config = dict(ap_config.config)
    config.pop("gui", None)
    config.update(
        {
            "use_gui": False,
            "debug": False,
            "check_mutex": False,
            "plugin": False,
            "custom_tasks": False,
            "disable_console_log": True,
            "locale": "zh_CN",
            "i18n_dir": str(I18N_DIR),
            "translation_loader": load_catalog,
            "config_folder": str(CONFIGS_DIR),
            "screenshots_folder": str(SCREENSHOTS_DIR),
            "log_file": str(ENGINE_LOG),
            "error_log_file": str(ENGINE_ERROR_LOG),
            "links": {},
            "about": "GardenPilot 蓝色星原引擎",
            "supported_resolution": {"ratio": "16:9", "min_size": (1920, 1080)},
            "onetime_tasks": [list(item) for item in ONETIME_TASKS],
            "custom_tabs": [],
            "trigger_tasks": [],
        }
    )
    template_matching = dict(config.get("template_matching") or {})
    template_matching["template_folder"] = str(ASSETS_DIR / "templates")
    config["template_matching"] = template_matching
    windows = dict(config.get("windows") or {})
    windows.update(
        {
            "exe": list(ap_config.GAME_EXE),
            "hwnd_class": ap_config.GAME_CLASS,
            "start_exe": False,
        }
    )
    config["windows"] = windows
    config["my_app"] = ["garden_pilot.ap.engine.globals", "Globals"]
    return config


def apply_task_config(app, configs: dict[str, dict]) -> None:
    """Apply per-class config values to the instantiated onetime tasks."""
    for task in getattr(app.task_executor, "onetime_tasks", ()) or ():
        values = configs.get(type(task).__name__)
        if not values:
            continue
        for key, value in values.items():
            try:
                task.config[key] = value
            except Exception as exc:
                raise ValueError(f"无法写入任务设置「{key}」，已取消执行") from exc
