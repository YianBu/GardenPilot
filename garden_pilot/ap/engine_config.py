"""蓝色星原（AP）· 内置引擎配置与任务目录。

上游项目基于脚本框架；GardenPilot 把完整上游源码放在
``garden_pilot/ap/vendor/ap_engine`` 并以重命名后的 ``gpcore`` 运行时启动。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from ..engine_scope import preparing_imports
from ..paths import CONFIG_DIR, LOG_DIR
from .assets import ASSETS_DIR, VENDOR_DIR, VENDOR_ENGINE_DIR

ENGINE_DIR = CONFIG_DIR / "ap" / "engine"
CONFIGS_DIR = ENGINE_DIR / "configs"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
USER_DATA_DIR = ENGINE_DIR / "user_data"
ENGINE_LOG = LOG_DIR / "ap_engine.log"
ENGINE_ERROR_LOG = LOG_DIR / "ap_engine_error.log"
RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"
SHIMS_DIR = VENDOR_DIR / "_shims"

# GardenPilot 任务 key → (vendor 模块, 类名, 日志用显示名)
TASK_CLASSES: dict[str, tuple[str, str, str]] = {
    "ap_daily": ("ap_engine.tasks.onetime.daily_task", "DailyTask", "一键日常"),
    "ap_home_daily": (
        "ap_engine.tasks.onetime.home_daily_task",
        "HomeDailyTask",
        "家园每日",
    ),
    "ap_commission_daily": (
        "ap_engine.tasks.onetime.commission_daily_task",
        "CommissionDailyTask",
        "委托每日",
    ),
    "ap_claim_daily": (
        "ap_engine.tasks.onetime.claim_daily_task",
        "ClaimDailyTask",
        "每日收菜",
    ),
    "ap_home_order": (
        "ap_engine.tasks.onetime.home_order_task",
        "HomeOrderTask",
        "一键家园订单",
    ),
}

# 一次性任务注册表（上游 config.onetime_tasks 的精简版）。
ONETIME_TASKS: tuple[tuple[str, str], ...] = (
    ("ap_engine.tasks.onetime.daily_task", "DailyTask"),
    ("ap_engine.tasks.onetime.home_daily_task", "HomeDailyTask"),
    ("ap_engine.tasks.onetime.home_hatch_task", "HomeHatchTask"),
    ("ap_engine.tasks.onetime.home_incubate_task", "HomeIncubateTask"),
    ("ap_engine.tasks.onetime.commission_daily_task", "CommissionDailyTask"),
    ("ap_engine.tasks.onetime.claim_daily_task", "ClaimDailyTask"),
    ("ap_engine.tasks.onetime.home_order_task", "HomeOrderTask"),
    ("ap_engine.tasks.onetime.seed_shop_task", "SeedShopTask"),
    ("ap_engine.tasks.onetime.home_inventory_task", "HomeProductionTask"),
    ("ap_engine.tasks.onetime.home_inventory_task", "HomeInventoryTask"),
)

_PREPARE_LOCK = threading.Lock()
_PREPARED = False


def prepare_paths() -> None:
    """Make ``gpcore`` and the vendored ``ap_engine`` importable."""
    global _PREPARED
    with preparing_imports(), _PREPARE_LOCK:
        for path in (str(RUNTIME_DIR), str(VENDOR_DIR)):
            while path in sys.path:
                sys.path.remove(path)
            sys.path.insert(0, path)
        shims = str(SHIMS_DIR)
        if shims in sys.path:
            sys.path.remove(shims)
        sys.path.append(shims)
        # 清理可能与另一个随附脚本运行时冲突的顶层别名。
        for name in list(sys.modules):
            module = sys.modules.get(name)
            loader = getattr(getattr(module, "__spec__", None), "loader", None)
            if type(loader).__name__ == "_ExternalAliasLoader" and name.split(".", 1)[0] in (
                "src",
                "ok",
            ):
                sys.modules.pop(name, None)
        _PREPARED = True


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
    """Return the headless gpcore configuration for the vendored engine."""
    prepare_paths()
    ensure_engine_dirs()
    import ap_engine.config as ap_config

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
    config["my_app"] = ["ap_engine.globals", "Globals"]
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
