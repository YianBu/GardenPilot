"""鸣潮（WW）· 设置、引擎桥接、运行控制与界面。"""

from __future__ import annotations

from .bridge import GAME_START_TIMEOUT, run_engine
from .paths import CONFIG_DIR, ENGINE_DIR, LOG_PATH, ROOT, RUNTIME_DIR, SETTINGS_PATH
from .settings import (
    ADDITIONAL_CHECK_GARDEN,
    ADDITIONAL_FARM_4C,
    ADDITIONAL_MERGE_ECHO,
    DEFAULT_SETTINGS,
    FARM_CULTIVATION,
    FARM_FORGERY,
    FARM_SIMULATION,
    FARM_TACET,
    load_settings,
    prepare_configs,
    save_settings,
    should_check_weekly_garden,
)

__all__ = [
    "ADDITIONAL_CHECK_GARDEN",
    "ADDITIONAL_FARM_4C",
    "ADDITIONAL_MERGE_ECHO",
    "CONFIG_DIR",
    "DEFAULT_SETTINGS",
    "ENGINE_DIR",
    "FARM_CULTIVATION",
    "FARM_FORGERY",
    "FARM_SIMULATION",
    "FARM_TACET",
    "GAME_START_TIMEOUT",
    "LOG_PATH",
    "ROOT",
    "RUNTIME_DIR",
    "SETTINGS_PATH",
    "load_settings",
    "prepare_configs",
    "run_engine",
    "save_settings",
    "should_check_weekly_garden",
]
