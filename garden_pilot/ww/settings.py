"""鸣潮（WW）· 每日任务设置读写与引擎配置生成。"""

from __future__ import annotations

from datetime import datetime

from .paths import CONFIG_DIR, DEFAULT_CONFIG_DIR, SETTINGS_PATH
from .engine.src.task.boss_catalog import FIELD, WEEKLY, NAMES, IDS, KEYS
from ..settings_io import SettingsError, read_object, save_object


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
    "fourc_target": "",
    "fourc_count": 10000,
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


def fourc_options():
    for group, mode in (("field", FIELD), ("weekly", WEEKLY)):
        for number, name in enumerate(NAMES[mode], 1):
            yield f"{group}:{number}", mode, number, name


def fourc_config(settings):
    key = settings.get("fourc_target", "")
    count = settings.get("fourc_count", 10000)
    if type(count) is not int or not 1 <= count <= 10000:
        raise SettingsError("4C 刷取次数应在 1 到 10000 之间。")
    target = next((row for row in fourc_options() if row[0] == key), None)
    if key != "" and not target:
        raise SettingsError("4C 图鉴目标无效，请重新选择。")
    mode, number = target[1:3] if target else (FIELD, 1)
    return {"Teleport to Boss": mode, KEYS[mode]: number, "Repeat Farm Count": count,
            **dict.fromkeys(IDS.values(), 0), IDS[mode]: number if target else 0}


def load_settings(path=None, *, strict=False) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    data = read_object(path or SETTINGS_PATH, strict=strict, defaults=settings) or {}
    settings.update({key: data[key] for key in settings if key in data})
    if strict and data and data.get("farm") not in (FARM_CULTIVATION, FARM_TACET, FARM_FORGERY, FARM_SIMULATION):
        raise SettingsError("鸣潮每日目标无效，已取消执行。")
    if strict and settings["farm_4c"]:
        fourc_config(settings)
    return settings


def save_settings(settings: dict) -> None:
    save_object(SETTINGS_PATH, settings, defaults=DEFAULT_SETTINGS)


def _read_json(name: str) -> dict:
    return read_object(CONFIG_DIR / name) or {}


def _write_json(name: str, data: dict) -> None:
    save_object(CONFIG_DIR / name, data, indent=4)


def seed_engine_configs() -> None:
    """只在首次使用时从随附引擎导入配置，保留已有的本机设置。"""
    for source in DEFAULT_CONFIG_DIR.glob("*.json"):
        target = CONFIG_DIR / source.name
        if target.exists():
            continue
        data = read_object(source)
        if data is not None:
            _write_json(source.name, data)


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
                **fourc_config(settings),
                "Boss Level": "80",
                "Combat Wait Time": 0,
                "Echo Pickup Method": "Walk",
                "Use Liberation": True,
                "Switch to Healer before and after Combat": True,
            }
        )
        _write_json("FarmEchoTask.json", echo)


_prepare_configs = prepare_configs
