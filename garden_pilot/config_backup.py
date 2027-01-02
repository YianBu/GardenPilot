"""Portable settings backups. Credentials and engine state stay on this computer."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import threading
import time
import zipfile
import zlib
from pathlib import Path

from .paths import CONFIG_DIR, LOG_DIR


_LOCK = threading.RLock()
_VERSION = 2
_MAX_FILE = 4 * 1024 * 1024
_MAX_TOTAL = 32 * 1024 * 1024
_MAX_ENTRIES = 2048
_FILES = {
    "app_settings.json", "ap.json", "child_session.json", "daily_settings.json",
    "dna_daily.json", "game_paths.json", "gift_profiles.json", "hotkeys.json",
    "notifications.json", "nte.json", "one_off_plans.json", "schedule_plans.json",
    "sp.json", "dna/home/profile.json",
    "dna/AutoHedge.json", "dna/Auto65ArtifactTask_Fast.json",
    "dna/AutoMijinTask.json", "dna/DnaMijinWeeklyTask.json",
}
_NOTIFICATION_FIELDS = {"enabled", "bypass_proxy", "notify_on", "timeout_seconds"}
_CHILD_FIELDS = {"games", "elevate", "view_only", "close_on_exit", "mute_audio", "close_apps"}


def _target() -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stem = "gardenpilot-config-backup-" + time.strftime("%Y%m%d-%H%M%S")
    candidate = LOG_DIR / f"{stem}.zip"
    counter = 2
    while candidate.exists():
        candidate = LOG_DIR / f"{stem}-{counter}.zip"
        counter += 1
    return candidate


def _destination(name):
    target = CONFIG_DIR / name
    root = CONFIG_DIR.resolve()
    if not target.resolve().is_relative_to(root) or target.is_symlink():
        raise OSError(f"配置路径超出范围或为链接：{name}")
    for parent in target.parents:
        if parent == CONFIG_DIR:
            break
        if parent.is_symlink() or parent.is_junction():
            raise OSError(f"配置子目录为链接：{name}")
    return target


_SECRET_KEYS = {
    "apikey", "apiurl", "password", "passwd", "token", "refreshtoken", "accesstoken",
    "authorization", "cookie", "cookies", "secret", "clientsecret", "credentials", "sendkey",
}


def _remove_secrets(obj):
    """Also cover nested engine profiles and legacy files with extra settings."""
    changed = False
    if isinstance(obj, list):
        for child in obj:
            changed |= _remove_secrets(child)
    elif isinstance(obj, dict):
        for key in list(obj):
            if key.lower().replace("_", "").replace("-", "") in _SECRET_KEYS:
                del obj[key]
                changed = True
            else:
                changed |= _remove_secrets(obj[key])
    return changed


def _invalid_number(value):
    raise ValueError("无效的 JSON 数字")


def _read_settings(name, data):
    try:
        obj = json.loads(data.decode("utf-8-sig"), parse_constant=_invalid_number)
        if name in ("schedule_plans.json", "one_off_plans.json"):
            from .plans import parse_rows

            parse_rows(obj, "plans" if name == "schedule_plans.json" else "one_off_plans")
        elif not isinstance(obj, dict):
            raise ValueError
        if name == "child_session.json":
            games = obj.get("games")
            apps = obj.get("close_apps", [])
            if (not isinstance(games, dict) or any(type(v) is not bool for v in games.values())
                    or not isinstance(apps, list) or any(not isinstance(app, str) for app in apps)
                    or any(type(obj.get(k, False)) is not bool for k in ("elevate", "view_only", "close_on_exit", "mute_audio"))):
                raise ValueError
        return obj
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError) as exc:
        raise OSError(f"配置格式或版本无效：{name}") from exc


def _portable(name, data, *, restoring=False):
    obj = _read_settings(name, data)
    if name == "notifications.json":
        if isinstance(obj.get("serverchan"), dict):
            obj = obj["serverchan"]
        obj = {key: obj[key] for key in _NOTIFICATION_FIELDS if key in obj}
        if (obj.get("notify_on", "auto") not in ("auto", "always", "failure")
                or type(obj.get("timeout_seconds", 10)) is not int
                or any(type(obj.get(k, False)) is not bool for k in ("enabled", "bypass_proxy"))):
            raise OSError("通知选项格式无效。")
        if restoring:
            target = _destination(name)
            current = _read_settings(name, target.read_bytes()) if target.exists() else {}
            if isinstance(current.get("serverchan"), dict):
                current = current["serverchan"]
            obj["api_url"] = current.get("api_url", "")
            if not obj["api_url"]:
                obj["enabled"] = False
    elif name == "child_session.json":
        from .child_session.config import CLIENT_GAMES

        obj = {key: obj[key] for key in _CHILD_FIELDS if key in obj}
        obj["games"] = {key: val for key, val in obj["games"].items() if key in CLIENT_GAMES}
    else:
        try:
            if not _remove_secrets(obj):
                return data
        except RecursionError as exc:
            raise OSError(f"配置嵌套过深：{name}") from exc
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def export_config(*, replacing=()) -> Path:
    with _LOCK:
        target = _target()
        with tempfile.TemporaryDirectory(dir=LOG_DIR) as tmp:
            staged = Path(tmp) / "backup.zip"
            total = 0
            with zipfile.ZipFile(staged, "w", zipfile.ZIP_DEFLATED) as archive:
                for name in sorted(_FILES):
                    path = _destination(name)
                    if not path.is_file():
                        continue
                    if path.stat().st_size > _MAX_FILE:
                        raise OSError(f"配置文件过大：{name}")
                    raw = path.read_bytes()
                    try:
                        data = _portable(name, raw)
                    except OSError:
                        if path not in replacing:
                            raise
                        # 损坏的原文件只保留在事务回滚目录中，不导出不可验证的内容。
                        continue
                    total += len(data)
                    if total > _MAX_TOTAL or len(data) > _MAX_FILE:
                        raise OSError("备份超过大小限制。")
                    archive.writestr("config/" + name, data)
                archive.writestr("CONFIG-BACKUP.txt", f"GardenPilot config backup\nversion: {_VERSION}\n")
            staged.replace(target)
        return target


def _validate_staged(name, path):
    """使用运行时的严格读取器检查临时文件，不写入实际配置。"""
    if name == "app_settings.json":
        from .app_settings import load_settings
    elif name == "ap.json":
        from .ap.settings import load_settings
    elif name == "sp.json":
        from .sp.settings import load_settings
    elif name == "nte.json":
        from .nte.settings import load_settings
    elif name == "daily_settings.json":
        from .ww.settings import load_settings
    elif name == "dna_daily.json":
        from .dna.settings import load_settings
    elif name.startswith("dna/") and name != "dna/home/profile.json":
        from .dna.settings import DAILY_COMBAT_CONFIGS, DAILY_COMBAT_DEFAULTS, MIJIN_TASK_DEFAULTS
        from .settings_io import read_object

        defaults = DAILY_COMBAT_DEFAULTS if Path(name).stem in DAILY_COMBAT_CONFIGS else MIJIN_TASK_DEFAULTS
        try:
            read_object(path, defaults=defaults)
        except ValueError as exc:
            raise OSError(f"备份中的 {name} 无法运行：{exc}") from exc
        return
    else:
        return
    try:
        load_settings(path, strict=True)
    except (ValueError, TypeError, OverflowError) as exc:
        raise OSError(f"备份中的 {name} 无法运行：{exc}") from exc


def _stage(archive, work):
    members = archive.infolist()
    if len(members) > _MAX_ENTRIES or sum(m.file_size for m in members) > _MAX_TOTAL:
        raise OSError("备份条目数或解压大小超限。")
    staged = {}
    seen = set()
    for info in members:
        name = info.filename.replace("\\", "/")
        parts = name.rstrip("/").split("/")
        if (any(part in {"", ".", ".."} or ":" in part or part.endswith((" ", ".")) for part in parts)
                or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1
                or info.file_size > _MAX_FILE or name.casefold() in seen):
            raise OSError("备份含不安全、重复、加密或过大的条目。")
        seen.add(name.casefold())
        if info.is_dir():
            continue
        if name == "CONFIG-BACKUP.txt":
            for line in archive.read(info).splitlines():
                if line.startswith(b"version:") and line.split(b":", 1)[1].strip() != str(_VERSION).encode():
                    raise OSError("不支持此备份版本。")
            continue
        if not name.startswith("config/") or name[7:] not in _FILES:
            continue  # 旧包中的缓存、凭据及未声明文件永不写入
        rel = name[7:]
        target = _destination(rel)
        temp = work / f"new-{len(staged)}"
        temp.write_bytes(_portable(rel, archive.read(info), restoring=True))
        _validate_staged(rel, temp)
        staged[target] = temp
    if not staged:
        raise OSError("备份中没有可恢复的配置。")
    return staged


def restore_config(archive_path: str | Path) -> Path:
    with _LOCK:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CONFIG_DIR, prefix=".restore-") as tmp:
            work = Path(tmp)
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    staged = _stage(archive, work)
            except (zipfile.BadZipFile, RuntimeError, zlib.error, EOFError, ValueError) as exc:
                raise OSError("备份损坏或压缩格式不受支持。") from exc
            backup = export_config(replacing=staged)
            originals = {}
            for i, path in enumerate(staged):
                original = None
                if path.exists():
                    original = work / f"old-{i}"
                    original.write_bytes(path.read_bytes())
                originals[path] = original
            applied = []
            try:
                for path, temp in staged.items():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(temp, path)
                    applied.append(path)
            except OSError as exc:
                errors = []
                for path in reversed(applied):
                    try:
                        original = originals[path]
                        if original is None:
                            path.unlink(missing_ok=True)
                        else:
                            os.replace(original, path)
                    except OSError:
                        errors.append(path.name)
                if errors:
                    raise OSError("回滚失败，请检查配置和恢复前备份：" + "、".join(errors)) from exc
                raise
            return backup
