"""二重螺旋（DNA）· 路径与无界面 gpcore 配置。"""

from __future__ import annotations

import gettext
import os
from pathlib import Path

from ..paths import CONFIG_DIR, ICON_PATH, LOG_DIR

DNA_DIR = Path(__file__).resolve().parent
ASSETS_DIR = DNA_DIR / "assets"
CONFIG_HOME = CONFIG_DIR / "dna"
ENGINE_HOME = CONFIG_HOME / "home"
SCREENSHOT_DIR = LOG_DIR / "screenshots"
ENGINE_LOG = LOG_DIR / "dna_engine.log"
ENGINE_ERROR_LOG = LOG_DIR / "dna_engine_error.log"

CLOUD_URL = "https://dna.yingxiong.com/cloudgame/"
RESOLUTION = (1600, 900)

TASK_DEFS = {
    "dna_daily": (
        "garden_pilot.dna.engine.daily",
        "DnaDailyEntryTask",
        "二重螺旋每日",
    ),
    "dna_mijin": (
        "garden_pilot.dna.engine.mijin",
        "AutoMijinTask",
        "二重螺旋-迷津",
    ),
}


def ensure_home() -> Path:
    ENGINE_HOME.mkdir(parents=True, exist_ok=True)
    CONFIG_HOME.mkdir(parents=True, exist_ok=True)
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    return ENGINE_HOME


def task_entry(task_key: str) -> list[str]:
    module, class_name, _label = TASK_DEFS[task_key]
    return [module, class_name]


def build_config() -> dict:
    from .engine.process_feature import process_feature

    onetime_tasks = [
        ["garden_pilot.dna.engine.config_tasks", "CommissionConfig"],
        ["garden_pilot.dna.engine.daily", "DnaDailyEntryTask"],
        ["garden_pilot.dna.engine.daily", "DnaClientEntryTask"],
        ["garden_pilot.dna.engine.daily", "DnaDailyClaimTask"],
        ["garden_pilot.dna.engine.daily", "DnaBardPoemClaimTask"],
        ["garden_pilot.dna.engine.daily", "DnaGuildClaimTask"],
        ["garden_pilot.dna.engine.hedge", "AutoHedge"],
        ["garden_pilot.dna.engine.defence", "Auto65ArtifactTask_Fast"],
        ["garden_pilot.dna.engine.mijin", "DnaMijinWeeklyTask"],
    ]
    onetime_tasks.extend(
        task_entry(key)
        for key in TASK_DEFS
        if key != "dna_daily"
    )

    return {
        "debug": False,
        "check_mutex": False,
        "custom_tasks": False,
        "use_gui": False,
        "config_folder": str(CONFIG_HOME),
        "locale": "zh_CN",
        "translation_loader": gettext.NullTranslations,  # 引擎直接提供中文文案
        "game_name": "二重螺旋",
        "gui_icon": str(ICON_PATH),
        "global_configs": _global_configs(),
        "template_matching": {
            "coco_feature_json": str(ASSETS_DIR / "coco_annotations.json"),
            "template_folder": str(ASSETS_DIR / "templates"),
            "default_horizontal_variance": 0.004,
            "default_vertical_variance": 0.004,
            "default_threshold": 0.8,
            "feature_processor": process_feature,
        },
        "ocr": {
            "lib": "onnxocr",
            "params": {"use_openvino": True},
        },
        "wait_until_before_delay": 0,
        "wait_until_check_delay": 0.2,
        "wait_until_settle_time": 0,
        # 短睡眠后复用当前帧的最大时长；超过后自动重新抓帧。
        "frame_reuse_ttl": 0.35,
        "windows": {
            "exe": ["EM-Win64-Shipping.exe"],
            "hwnd_class": "UnrealWindow",
            "interaction": "PostMessage",
            "capture_method": ["WGC", "BitBlt_RenderFull"],
            "check_hdr": False,
            "force_no_hdr": False,
        },
        "browser": {
            "url": CLOUD_URL,
            "resolution": RESOLUTION,
            "lock_viewport": True,
            "channels": ["msedge", "chrome", "chromium"],
            "capture": "wgc",
            # 独立进程启动 Edge 并经 CDP 接管：手动停止时只断开连接，云游戏窗口保留。
            "detachable": True,
            "cdp_port": 19333,
            "fake_pointer_lock": False,
            "fake_keyboard_lock": True,
            "navigation_timeout": 15,
            "navigation_wait_until": "domcontentloaded",
            "nick": "二重螺旋云游戏",
        },
        "start_timeout": 120,
        "window_size": {
            "width": 1200,
            "height": 800,
            "min_width": 1200,
            "min_height": 800,
        },
        "supported_resolution": {
            "ratio": None,
            "min_size": None,
            "resize_to": None,
        },
        "links": {},
        "about": "GardenPilot 二重螺旋引擎",
        "screenshots_folder": str(SCREENSHOT_DIR),
        "gui_title": "GardenPilot 二重螺旋",
        "log_file": str(ENGINE_LOG),
        "error_log_file": str(ENGINE_ERROR_LOG),
        "version": "GardenPilot",
        "onetime_tasks": onetime_tasks,
        "trigger_tasks": [],
        "scene": ["garden_pilot.dna.engine.scene", "DNAScene"],
        "my_app": ["garden_pilot.dna.runtime", "DnaApp"],
    }


def _global_configs():
    from gpcore import ConfigOption, Icon

    key_config = ConfigOption(
        "Game Hotkey Config",
        {
            "Interact Key": "f",
            "Combat Key": "e",
            "Ultimate Key": "q",
            "Geniemon Key": "z",
            "Dodge Key": "lshift",
            "HelixLeap Key": "4",
            "Normal Attack Key": "鼠标左键",
            "Shoot Key": "鼠标右键",
            "Lock Key": "鼠标中键",
        },
        description="In Game Hotkey for Skills",
        config_type={"Interact Key": {"type": "drop_down", "options": ["f", "e"]}},
        show_at_tab=True,
        icon=Icon.GAME,
    )
    sensitivity = ConfigOption(
        "Game Sensitivity Config",
        {
            "Game Sensitivity Switch": False,
            "X-axis sensitivity": 1.0,
            "Y-axis sensitivity": 1.0,
            "Aim X-axis sensitivity": 1.0,
            "Aim Y-axis sensitivity": 1.0,
        },
        description="Game Sensitivity Description",
        show_at_tab=True,
        icon=Icon.APPLICATION,
    )
    afk = ConfigOption(
        "挂机设置",
        {
            "提示音": True,
            "提示音次数": 2,
            "弹出通知": True,
            "防止鼠标干扰": True,
            "鼠标抖动": True,
            "鼠标抖动锁定在窗口范围": True,
        },
        description="挂机相关设置",
    )
    monthly = ConfigOption(
        "Monthly Card Config",
        {"Check Monthly Card": False, "Monthly Card Time": 5},
        description="Turn on to avoid interruption by monthly card",
    )
    return [key_config, sensitivity, afk, monthly]
