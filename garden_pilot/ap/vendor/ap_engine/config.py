"""蓝色星原 vendored engine configuration (GardenPilot adaptation).

Adapted from the upstream project's ``src/config.py``.  GardenPilot builds its
own headless gpcore configuration, so the upstream launcher patches / child
session plumbing are intentionally not installed here.  Paths are absolute and
point at the vendored assets and GardenPilot's ``config/ap/engine`` runtime
folder.
"""

from __future__ import annotations

from ._paths import (
    ASSETS_DIR,
    CACHE_DIR,
    CONFIGS_DIR,
    SCREENSHOTS_DIR,
    USER_DATA_DIR,
)
from .audio.settings import SOUND_DETECTION_OPTION
from .interaction.game_interaction import GameInteraction

version = "v0.11.7"

GAME_EXE = ["AzurPromilia.exe", "AzurPromiliaJP.exe"]
GAME_CLASS = "UnityWndClass"


def _launch_arguments() -> str:
    return "-start=azurpromilia_launcher"


config: dict = {
    "custom_tasks": True,
    "plugin": True,
    "debug": False,
    "gui": {"type": "qt"},
    "window_size": {"width": 1200, "height": 800, "min_width": 600, "min_height": 450},
    "config_folder": str(CONFIGS_DIR),
    "global_configs": [SOUND_DETECTION_OPTION],
    "gui_icon": str(ASSETS_DIR.parent / "ap_engine" / "ui" / "icon.png"),
    "ocr": {
        "default": {
            "lib": "onnxocr",
            "params": {"use_openvino": True, "use_npu": True},
        },
    },
    "item_map": {
        "summary_json": str(ASSETS_DIR / "items" / "map" / "summary.json"),
        "item_names_json": str(ASSETS_DIR / "items" / "map" / "item_names.json"),
    },
    "windows": {
        "exe": list(GAME_EXE),
        "launch_arguments": _launch_arguments,
        "start_method": "os.startfile",
        "hwnd_class": GAME_CLASS,
        "interaction": [GameInteraction],
        "capture_method": ["WGC", "BitBlt_RenderFull"],
        "check_hdr": False,
        "force_no_hdr": False,
    },
    "start_timeout": 60,
    "supported_resolution": {
        "ratio": "16:9",
        "min_size": (1920, 1080),
    },
    "screenshots_folder": str(SCREENSHOTS_DIR),
    "gui_title": "GardenPilot 蓝色星原引擎",
    "template_matching": {
        "template_folder": str(ASSETS_DIR / "templates"),
        "default_horizontal_variance": 0.002,
        "default_vertical_variance": 0.002,
        "default_threshold": 0.8,
    },
    "version": version,
    "my_app": ["ap_engine.globals", "Globals"],
    "onetime_tasks": [
        ["ap_engine.tasks.onetime.daily_task", "DailyTask"],
        ["ap_engine.tasks.onetime.home_daily_task", "HomeDailyTask"],
        ["ap_engine.tasks.onetime.home_hatch_task", "HomeHatchTask"],
        ["ap_engine.tasks.onetime.home_incubate_task", "HomeIncubateTask"],
        ["ap_engine.tasks.onetime.commission_daily_task", "CommissionDailyTask"],
        ["ap_engine.tasks.onetime.claim_daily_task", "ClaimDailyTask"],
        ["ap_engine.tasks.onetime.home_order_task", "HomeOrderTask"],
        ["ap_engine.tasks.onetime.seed_shop_task", "SeedShopTask"],
        ["ap_engine.tasks.onetime.home_inventory_task", "HomeProductionTask"],
        ["ap_engine.tasks.onetime.home_inventory_task", "HomeInventoryTask"],
    ],
    "custom_tabs": [],
    "trigger_tasks": [],
}

# 运行时写入的额外路径（由 GardenPilot 初始化时使用）。
RUNTIME_CACHE_DIR = CACHE_DIR
RUNTIME_USER_DATA_DIR = USER_DATA_DIR
