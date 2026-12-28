"""白银之城（SP）· 内置引擎配置与任务目录。

上游项目基于脚本框架；GardenPilot 把完整上游源码放在
``garden_pilot/sp/vendor/sp_engine`` 并以重命名后的 ``gpcore`` 运行时启动。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from ..engine_scope import preparing_imports
from ..paths import CONFIG_DIR, LOG_DIR
from .assets import ASSETS_DIR, VENDOR_DIR

ENGINE_DIR = CONFIG_DIR / "sp" / "engine"
CONFIGS_DIR = ENGINE_DIR / "configs"
SCREENSHOTS_DIR = ENGINE_DIR / "screenshots"
CACHE_DIR = ENGINE_DIR / "cache"
ENGINE_LOG = LOG_DIR / "sp_engine.log"
ENGINE_ERROR_LOG = LOG_DIR / "sp_engine_error.log"
RUNTIME_DIR = Path(__file__).resolve().parents[1] / "runtime"

# GardenPilot 任务 key → (vendor 模块, 类名, 显示名, 运行模式)
# 运行模式：daily = 一键日常全部启用项；module:<id> = 仅运行该功能模块；
# coffee = 咖啡工坊独立活动任务。
TASK_CLASSES: dict[str, tuple[str, str, str, str]] = {
    "sp_daily": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "一键日常",
        "daily",
    ),
    "sp_estate": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "城市地产",
        "module:estate",
    ),
    "sp_mail": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "邮件",
        "module:mail",
    ),
    "sp_training": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "历练",
        "module:training",
    ),
    "sp_roam": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "城中漫游/足迹",
        "module:roam",
    ),
    "sp_detective": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "侦探行令",
        "module:detective",
    ),
    "sp_coffee": (
        "sp_engine.tasks.ActivityTask",
        "CoffeeTask",
        "咖啡工坊",
        "coffee",
    ),
    "sp_reputation": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "声望奖励",
        "module:reputation",
    ),
    "sp_achievement": (
        "sp_engine.tasks.DailyUnifiedTask",
        "DailyUnifiedTask",
        "成就奖励",
        "module:achievement",
    ),
    "sp_hotel": (
        "sp_engine.tasks.HotelTask",
        "HotelTask",
        "希尔伯特旅馆",
        "hotel",
    ),
    "sp_weekly_review": (
        "sp_engine.tasks.WeeklyReviewTask",
        "WeeklyReviewTask",
        "重案回顾（每周）",
        "weekly_review",
    ),
}

ONETIME_TASKS: tuple[tuple[str, str], ...] = (
    ("sp_engine.tasks.DailyUnifiedTask", "DailyUnifiedTask"),
    ("sp_engine.tasks.ActivityTask", "CoffeeTask"),
    ("sp_engine.tasks.HotelTask", "HotelTask"),
    ("sp_engine.tasks.WeeklyReviewTask", "WeeklyReviewTask"),
    ("sp_engine.tasks.TrainingTask", "TrainingTask"),
    ("sp_engine.tasks.StreetHuntTask", "StreetHuntTask"),
    ("sp_engine.tasks.ActivityTask", "CoffeeIdleTask"),
)

_PREPARE_LOCK = threading.Lock()


def prepare_paths() -> None:
    """Make ``gpcore`` and the vendored ``sp_engine`` importable."""
    with preparing_imports(), _PREPARE_LOCK:
        for path in (str(RUNTIME_DIR), str(VENDOR_DIR)):
            while path in sys.path:
                sys.path.remove(path)
            sys.path.insert(0, path)
        for name in list(sys.modules):
            module = sys.modules.get(name)
            loader = getattr(getattr(module, "__spec__", None), "loader", None)
            if type(loader).__name__ == "_ExternalAliasLoader" and name.split(".", 1)[0] in (
                "src",
                "ok",
            ):
                sys.modules.pop(name, None)


def ensure_engine_dirs() -> None:
    for folder in (
        ENGINE_DIR,
        CONFIGS_DIR,
        SCREENSHOTS_DIR,
        CACHE_DIR,
        LOG_DIR,
    ):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


def load_task_class(task_key: str):
    module_path, class_name = TASK_CLASSES[task_key][:2]
    import importlib

    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def task_mode(task_key: str) -> str:
    return TASK_CLASSES[task_key][3]


def build_engine_config() -> dict:
    """Return the headless gpcore configuration for the vendored engine."""
    prepare_paths()
    ensure_engine_dirs()
    import sp_engine.config as sp_config
    from sp_engine import windows as sp_windows

    config = sp_config.build_config(sp_config.GAME_EXE, sp_config.GAME_CLASS)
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
            "about": "GardenPilot 白银之城引擎",
            "onetime_tasks": [list(item) for item in ONETIME_TASKS],
            "trigger_tasks": [],
            "supported_resolution": {"ratio": "16:9", "min_size": (1280, 720)},
            "template_matching": {
                "coco_feature_json": str(ASSETS_DIR / "features.json"),
                "template_folder": str(ASSETS_DIR / "templates"),
            },
            "windows": {
                "exe": [sp_config.GAME_EXE],
                "start_exe": False,
                "hwnd_class": sp_config.GAME_CLASS,
                "capture_method": ["WGC", "BitBlt_RenderFull", "BitBlt"],
                "require_bg": False,
                "interaction": [sp_windows.地产前台键鼠],
            },
            "my_app": ["sp_engine.preview", "Preview"],
        }
    )
    try:
        sp_windows.configure(config)
    except Exception:  # noqa: BLE001 - optional window metadata restriction
        pass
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
