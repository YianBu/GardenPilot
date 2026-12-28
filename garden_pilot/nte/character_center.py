"""异环（NTE）· 角色中心数据桥接与战斗角色循环状态。

角色中心数据库保存角色、特征图、文本/外置出招表和队伍方案。
战斗引擎读取其中的固定队伍方案或特征匹配结果，本模块负责统一访问入口和运行日志。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from .assets import nte_asset

TEAM_SLOT_COUNT = 4
FIXED_PRESET_NAME = "异环固定阵容"

# Original community team-workshop endpoints (kept compatible with the upstream catalog).
WORKSHOP_GITHUB_INDEX = "https://raw.githubusercontent.com/BnanZ0/ok-nte-char-code/main/teams.json"
WORKSHOP_GITHUB_BASE = "https://raw.githubusercontent.com/BnanZ0/ok-nte-char-code/main"
WORKSHOP_CNB_INDEX = "https://cnb.cool/BnanZ0/ok-nte-char-code/-/git/raw/main/teams.json"
WORKSHOP_CNB_BASE = "https://cnb.cool/BnanZ0/ok-nte-char-code/-/git/raw/main"
WORKSHOP_UPLOAD_URL = "https://github.com/BnanZ0/ok-nte-char-code"

_LOCK = threading.RLock()


def _runtime():
    from .combat_runner import _prepare_path

    _prepare_path()
    from nte_combat.char.core.CharRegistry import char_registry
    from nte_combat.char.custom.CustomCharManager import CustomCharManager

    return char_registry, CustomCharManager


def _manager():
    _registry, manager_cls = _runtime()
    return manager_cls()


def character_manager():
    """Return the shared character-center manager, initializing runtime paths."""
    with _LOCK:
        _runtime()
        return _manager()


def rescan_external_characters() -> None:
    """Rediscover external character scripts after files were edited or imported."""
    with _LOCK:
        registry, _manager_cls = _runtime()
        registry.rescan_external()


def workshop_repository():
    """Build the original GitHub/CNB-backed team workshop repository client."""
    with _LOCK:
        _runtime()
        from nte_combat.char.workshop.repository import IndexSource, WorkshopRepository

        return WorkshopRepository(
            IndexSource("GitHub", WORKSHOP_GITHUB_INDEX, WORKSHOP_GITHUB_BASE),
            IndexSource("CNB", WORKSHOP_CNB_INDEX, WORKSHOP_CNB_BASE),
        )


def workshop_service(manager=None):
    """Build the team workshop installer/exporter for the live character database."""
    with _LOCK:
        _runtime()
        from nte_combat.char.workshop.service import WorkshopPackageService

        return WorkshopPackageService(manager or character_manager())


def _emit(on_log: Callable[[str], None] | None, message: str) -> None:
    if on_log is None:
        return
    try:
        on_log(message)
    except Exception:
        pass


def available_characters() -> list[tuple[str, str]]:
    """Return ``(显示名, impl_id)`` for built-in and external character implementations."""
    try:
        registry, _manager_cls = _runtime()
        items: list[tuple[str, str]] = []
        for entry in registry.get_all():
            label = entry.cn_name or entry.en_name or entry.impl_id
            if entry.source == "external":
                label = f"{label}（外置）"
            items.append((label, entry.impl_id))
        return items
    except Exception:
        return []


def character_impl_options() -> list[tuple[str, str]]:
    """Return labels and IDs for built-in, external and text-combo implementations."""
    try:
        registry, manager_cls = _runtime()
        manager = manager_cls()
        options: list[tuple[str, str]] = []
        seen: set[str] = set()
        for entry in registry.get_all():
            name = entry.cn_name or entry.en_name or entry.impl_id
            if entry.source == "builtin":
                label = f"[内置代码] {name}"
            else:
                folder = f" - {entry.external_folder_name}" if entry.external_folder_name else ""
                label = f"[外置代码] {name}{folder}"
            options.append((label, entry.impl_id))
            seen.add(entry.impl_id)
        for name, impl_id in manager.get_all_impl_items():
            if impl_id and impl_id not in seen:
                options.append((str(name), str(impl_id)))
                seen.add(str(impl_id))
        return options
    except Exception:
        return []


def impl_display_name(impl_id: str, manager=None, *, with_source: bool = False) -> str:
    impl_id = "" if impl_id is None else str(impl_id)
    if not impl_id:
        return ""
    try:
        registry, _manager_cls = _runtime()
        entry = registry.get(impl_id)
        if entry is not None:
            name = entry.cn_name or entry.en_name or impl_id
            if not with_source:
                return name
            return f"[内置代码] {name}" if entry.source == "builtin" else f"[外置代码] {name}"
        if manager is None:
            manager = _manager()
        return manager.get_impl_name(impl_id, with_source_prefix=with_source) or impl_id
    except Exception:
        return impl_id


def _fixed_team_summary(manager, fixed: dict) -> str:
    slots = fixed.get("slots") or []
    names = []
    for index in range(TEAM_SLOT_COUNT):
        slot = slots[index] if index < len(slots) and isinstance(slots[index], dict) else {}
        char_id = str(slot.get("char_id") or "").strip()
        impl_id = str(slot.get("impl_id") or "").strip()
        if char_id:
            name = manager.get_character_impl_name_by_id(char_id)
            if not name:
                info = manager.get_character_info_by_id(char_id)
                name = str(info.get("char_name") or "") if info else ""
        elif impl_id:
            name = impl_display_name(impl_id, manager)
        else:
            name = "自动识别"
        names.append(f"{index + 1}号位 {name or '自动识别'}")
    return " / ".join(names)


def sync_character_center(settings=None, on_log: Callable[[str], None] | None = None) -> dict:
    """Read the active character-center configuration and report the rotation source."""
    try:
        with _LOCK:
            manager = _manager()
            selection = manager.get_team_selection()
            if selection["fixed_slots"]:
                fixed = {"slots": selection["fixed_slots"]}
                detail = _fixed_team_summary(manager, fixed)
                _emit(on_log, f"角色循环：角色中心固定阵容 {detail}")
                slots = [
                    str(slot.get("impl_id") or "").strip()
                    if isinstance(slot, dict)
                    else ""
                    for slot in (fixed.get("slots") or [])[:TEAM_SLOT_COUNT]
                ]
                return {"mode": "fixed", "slots": slots}

            characters = manager.get_all_characters()
            feature_count = sum(
                len(profile.get("feature_ids") or [])
                for profile in characters.values()
                if isinstance(profile, dict)
            )
            if feature_count > 0:
                if selection["auto_match"]:
                    _emit(on_log, "角色循环：按全队成员自动匹配方案，未匹配时使用角色默认出招表")
                _emit(
                    on_log,
                    "角色循环：角色中心特征自动识别"
                    f"（已录入 {len(characters)} 个角色、{feature_count} 张特征图）",
                )
                return {
                    "mode": "feature",
                    "characters": len(characters),
                    "features": feature_count,
                }

            _emit(
                on_log,
                "角色循环：角色中心未配置固定队伍或特征图，本场将使用通用循环；"
                "请在异环→角色中心配置角色或固定队伍方案。",
            )
            return {"mode": "generic"}
    except Exception as error:  # noqa: BLE001 - surfaced to the task log
        _emit(on_log, f"角色循环：读取角色中心数据失败，将使用通用循环（{error}）")
        return {"mode": "error", "error": str(error)}


def import_character_center_data(path: str | Path) -> int:
    """Import a character-center ZIP archive and refresh the live registry/database."""
    with _LOCK:
        registry, _manager_cls = _runtime()
        manager = _manager()
        imported = manager.import_custom_data(path)
        registry.rescan_external()
        manager.load_db()
        manager.validate_db()
        return imported


def export_character_center_data(path: str | Path) -> bool:
    """Export character-center data (characters, features, combos and team presets)."""
    with _LOCK:
        if not nte_asset("custom_chars", "db.json").is_file():
            return False
        return bool(_manager().export_custom_data(path))
