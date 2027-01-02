"""鸣潮（WW）· 引擎、共享运行时与配置文件路径。"""

from __future__ import annotations

import os
from pathlib import Path

from ..paths import APP_DIR, RESOURCE_DIR

PACKAGE_DIR = Path(__file__).resolve().parent
ENGINE_DIR = PACKAGE_DIR / "engine"
RUNTIME_DIR = RESOURCE_DIR / "garden_pilot" / "runtime"
ROOT = APP_DIR

os.environ.setdefault("GARDENPILOT_ENGINE_DIR", str(ENGINE_DIR))
os.environ.setdefault("GARDENPILOT_RUNTIME_DIR", str(RUNTIME_DIR))
os.environ.setdefault("GARDENPILOT_ROOT", str(ROOT))

DEFAULT_CONFIG_DIR = ENGINE_DIR / "configs"
CONFIG_DIR = ROOT / "config" / "ww"
LOG_PATH = ROOT / "logs" / "daily_engine.log"
SETTINGS_PATH = ROOT / "config" / "daily_settings.json"
