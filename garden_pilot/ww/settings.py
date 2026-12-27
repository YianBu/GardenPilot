"""鸣潮（WW）· 每日任务设置读写与引擎配置生成。"""

from __future__ import annotations

import json
from datetime import datetime

from .paths import CONFIG_DIR, SETTINGS_PATH


FARM_CULTIVATION = "Cultivation Target"
FARM_TACET = "Tacet Suppression"
FARM_FORGERY = "Forgery Challenge"
FARM_SIMULATION = "Simulation Challenge"

ADDITIONAL_CHECK_GARDEN = "Check Weekly Garden"
ADDITIONAL_MERGE_ECHO = "Merge Echo If discarded > 1000"
ADDITIONAL_FARM_4C = "Teleport and Farm 4C Echo"


def should_check_weekly_garden(now: datetime | None = None) -> bool:
    """新周首个每日开始检查，未满则本周继续核验。"""
    from ..weekly import weekly_due

    return weekly_due("garden", now)


DEFAULT_SETTINGS = {
    "farm": FARM_CULTIVATION,
    "tacet_index": 1,
    "forgery_index": 1,
    "material": "Shell Credit",
    "check_garden": True,
    "merge_echo": False,
    "farm_4c": False,
    "echo_box": False,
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


def prepare_configs(settings: dict) -> None:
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
                    (
                        ADDITIONAL_CHECK_GARDEN,
                        bool(settings.get("check_garden", True)) and should_check_weekly_garden(),
                    ),
                    (ADDITIONAL_MERGE_ECHO, settings.get("merge_echo", False)),
                    (ADDITIONAL_FARM_4C, settings.get("farm_4c", False)),
                )
                if enabled
            ],
            "Exit After Task": bool(settings.get("exit_after", False)),
            "Use Echo Box for Daily Echo": bool(settings.get("echo_box", False)),
            # GardenPilot：当天已完成、本次运行直接跳过的步骤（见 daily_progress）。
            "GardenPilot Skip Steps": [
                str(step) for step in (settings.get("_skip_steps") or ()) if step
            ],
        }
    )
    daily.pop("Farm Nightmare Nest for Daily Echo", None)
    daily.pop("Claim Version Rewards", None)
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


_prepare_configs = prepare_configs
