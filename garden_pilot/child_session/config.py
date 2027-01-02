"""Windows 子会话（GardenPilot）· 配置读写。

配置文件 ``config/child_session.json`` 记录哪些游戏放到 Windows 子会话中
运行，以及子会话代理/预览的选项。二重螺旋云游戏启用子会话后，其引擎辅助
进程与 Playwright 接管的云游戏 Edge 同样在子会话内启动和运行。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import atomic_json, read_object, SettingsError

# 可放到 Windows 子会话中运行的游戏（键与 GameProfile.key 一致）。
CLIENT_GAMES: tuple[str, ...] = ("wuthering", "nte", "ap", "sp", "dna")

# 子会话登录时只在这些会话内关闭的启动项（避免重复登录/占内存）。
DEFAULT_CLOSE_APPS: tuple[str, ...] = (
    "QQ.exe",
    "QQMusic.exe",
    "WeChat.exe",
    "Weixin.exe",
    "OneDrive.exe",
    "Discord.exe",
    "Telegram.exe",
    "Magpie.exe",
    "memreduct.exe",
)

DEFAULT_RESOLUTION: tuple[int, int] = (1920, 1080)

DEFAULTS: dict = {
    "games": {key: False for key in CLIENT_GAMES},
    "elevate": True,
    "view_only": True,
    "close_on_exit": True,
    "mute_audio": True,
    "close_apps": list(DEFAULT_CLOSE_APPS),
}

_LOCK = threading.RLock()
_CACHE: dict = {"path": None, "mtime": None, "data": None}


def settings_path() -> Path:
    return Path(CONFIG_DIR) / "child_session.json"


def normalize_close_apps(values) -> list[str]:
    """规范化程序名：去空白与路径、补全 .exe、忽略大小写去重并保持顺序。"""
    result: list[str] = []
    seen: set[str] = set()
    for raw in values or ():
        name = str(raw).strip().strip('"').strip("'")
        name = name.replace("/", "\\").rsplit("\\", 1)[-1].strip()
        if not name:
            continue
        if "." not in name:
            name += ".exe"
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return result


def parse_close_apps(text) -> list[str]:
    """解析设置页输入的逗号分隔程序名（兼容中英文逗号、顿号、分号与换行）。"""
    raw = str(text or "")
    for sep in ("，", "、", ";", "；", "\n", "\r"):
        raw = raw.replace(sep, ",")
    return normalize_close_apps(raw.split(","))


def format_close_apps(values) -> str:
    """把程序名列表格式化为设置页文本。"""
    return ", ".join(normalize_close_apps(values))


def _normalize(raw) -> dict:
    data = {
        "games": dict(DEFAULTS["games"]),
        "elevate": bool(DEFAULTS["elevate"]),
        "view_only": bool(DEFAULTS["view_only"]),
        "close_on_exit": bool(DEFAULTS["close_on_exit"]),
        "mute_audio": bool(DEFAULTS["mute_audio"]),
        "close_apps": list(DEFAULTS["close_apps"]),
    }
    if not isinstance(raw, dict):
        return data
    raw_games = raw.get("games")
    if isinstance(raw_games, dict):
        for key in CLIENT_GAMES:
            if key in raw_games:
                data["games"][key] = bool(raw_games[key])
    for key in ("elevate", "view_only", "close_on_exit", "mute_audio"):
        if key in raw:
            data[key] = bool(raw[key])
    raw_apps = raw.get("close_apps")
    if isinstance(raw_apps, (list, tuple)):
        data["close_apps"] = normalize_close_apps(raw_apps)
    return data


def load_settings(path: str | Path | None = None) -> dict:
    target = Path(path) if path is not None else settings_path()
    with _LOCK:
        try:
            mtime = target.stat().st_mtime_ns
        except OSError:
            mtime = None
        if path is None and _CACHE["path"] == str(target) and _CACHE["mtime"] == mtime:
            return _normalize(_CACHE["data"])
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            raw = None
        data = _normalize(raw)
        if path is None:
            _CACHE.update(path=str(target), mtime=mtime, data=data)
        return _normalize(data)


def checked_settings(target: Path) -> dict:
    raw = read_object(target)
    if raw is None:
        return _normalize(None)
    games = raw.get("games")
    apps = raw.get("close_apps", [])
    if (not isinstance(games, dict) or any(type(v) is not bool for v in games.values())
            or any(type(raw.get(k, False)) is not bool for k in ("elevate", "view_only", "close_on_exit", "mute_audio"))
            or not isinstance(apps, list) or any(not isinstance(v, str) for v in apps)):
        raise SettingsError("子会话运行位置配置无效，请检查 child_session.json。")
    return _normalize(raw)


def save_settings(values: dict, path: str | Path | None = None) -> dict:
    """在同一把锁下读取并合并变更，界面缺省值不能覆盖损坏的配置。"""
    target = Path(path) if path is not None else settings_path()
    with _LOCK:
        data = checked_settings(target)
        games = values.get("games", {})
        if not isinstance(games, dict) or any(type(v) is not bool for v in games.values()):
            raise SettingsError("游戏运行位置应为布尔值。")
        data["games"].update({k: v for k, v in games.items() if k in CLIENT_GAMES})
        for key in ("elevate", "view_only", "close_on_exit", "mute_audio"):
            if key in values:
                if type(values[key]) is not bool:
                    raise SettingsError(f"{key} 应为布尔值。")
                data[key] = values[key]
        if "close_apps" in values:
            data["close_apps"] = _normalize(values)["close_apps"]
        atomic_json(target, data)
        reset_cache()
        return data


def reset_cache() -> None:
    with _LOCK:
        _CACHE.update(path=None, mtime=None, data=None)


def games_enabled(settings: dict | None = None) -> dict[str, bool]:
    data = settings if isinstance(settings, dict) else load_settings()
    games = data.get("games") if isinstance(data, dict) else None
    return {key: bool((games or {}).get(key)) for key in CLIENT_GAMES}


def dispatch_games() -> dict[str, bool]:
    """首次使用允许缺省配置。已存在的配置损坏时禁止猜测执行位置。"""
    with _LOCK:
        return checked_settings(settings_path())["games"]


def enabled_for(game_key: str) -> bool:
    if str(game_key) not in CLIENT_GAMES:
        return False
    return dispatch_games()[str(game_key)]


def enabled_games() -> list[str]:
    games = load_settings()["games"]
    return [key for key in CLIENT_GAMES if games.get(key)]


def enabled_for_keys(keys) -> bool:
    """一次运行里的全部任务都属于已启用子会话的同一款客户端游戏。"""
    from ..tasks import get_spec

    try:
        games = {get_spec(str(key)).game for key in keys or ()}
    except Exception:  # noqa: BLE001 - unknown keys fall back to the local path
        return False
    if len(games) != 1:
        return False
    game_key = next(iter(games))
    return enabled_for(game_key)
