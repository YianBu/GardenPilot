"""重构基线特征测试：锁定重构前的可观察行为。

以 ``tests/golden/refactor_baseline.json`` 为基线快照，对比当前代码生成的结果：

- 模块注册表与全部 TaskSpec 字段、factory 解析出的任务类；
- ``build_plan_groups`` 在代表性 key 组合下的编译结果；
- 各游戏设置默认值、旧配置（含已移除键）的加载与保存往返；
- 引擎配置生成结果（AP / SP / DNA）与无头宿主日志翻译函数；
- 五个每日运行台页面的流程状态机轨迹（Qt offscreen，隔离配置文件）；
- 随附引擎/兼容区目录的内容摘要（sha256），防止无意改动冻结树。

常规由 ``selftest.py`` 调用 :func:`run` 对比基线；仅在明确决定行为变化后，
用 ``python -m garden_pilot.selftest_refactor --update`` 重新生成基线。
"""

from __future__ import annotations

import contextlib
import difflib
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[1]
PACKAGE_DIR = Path(__file__).resolve().parent
GOLDEN_PATH = GARDEN_DIR / "tests" / "golden" / "refactor_baseline.json"

# 冻结层：随附引擎、上游兼容区与自研引擎核心。重构适配层期间内容必须不变。
FROZEN_TREES: tuple[str, ...] = (
    "ww/engine",
    "nte/combat_vendor",
    "nte/app_home",
    "ap/engine",
    "ap/assets",
    "ap/i18n",
    "ap/licenses",
    "sp/engine",
    "sp/assets",
    "sp/i18n",
    "sp/licenses",
    "dna/engine",
)

_SETTINGS_MODULES: tuple[str, ...] = (
    "garden_pilot.ap.settings",
    "garden_pilot.sp.settings",
    "garden_pilot.nte.settings",
    "garden_pilot.dna.settings",
    "garden_pilot.ww.settings",
)

_LOG_SAMPLES: tuple[str, ...] = (
    "2026-12-24 10:00:00,123 INFO MainThread gpcore.core: 开始执行任务",
    "2026-12-24 10:00:01,000 DEBUG MainThread gpcore.device.capture: use WGC to capture",
    "2026-12-24 10:00:02,000 INFO MainThread app: 当前任务：每日任务",
    "2026-12-24 10:00:03,000 WARNING MainThread app: 找不到模板 wiki_entry",
    "2026-12-24 10:00:04,000 ERROR MainThread app: Traceback (most recent call last)",
    "2026-12-24 10:00:04,100 ERROR MainThread app: 任务执行失败：窗口丢失",
    "10:00:05 每日任务：将启动鸣潮",
    "10:00:06 步骤：领取邮件",
    "plain ascii line without chinese",
    "",
)


# ------------------------------------------------------------------ 序列化
# 快照文件位于 tests/（非兼容区），上游引擎配置里带出的品牌串整值脱敏后入库；
# 原值一旦变化，脱敏占位会变成新值，差异仍能被基线检测到。
_BRAND_RE = re.compile(r"\bok[w\-_.]", re.IGNORECASE)


def _normalize_root(text: str) -> str:
    raw = str(text).replace("\\", "/")
    return raw.replace(str(GARDEN_DIR).replace("\\", "/"), "{GARDEN_DIR}")


def _clean_text(text: str) -> str:
    if _BRAND_RE.search(text):
        return "<masked upstream-brand string>"
    return _normalize_root(text)


def _jsonable(value):
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, Path):
        return _clean_text(str(value))
    if isinstance(value, (bytes, bytearray)):
        return f"<bytes {len(value)}>"
    if isinstance(value, dict):
        return {
            (key if isinstance(key, str) else str(key)): _jsonable(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_jsonable(item) for item in value),
            key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True),
        )
    if hasattr(value, "default_config") and hasattr(value, "show_at_tab"):
        icon = getattr(value, "icon", None)
        return {
            "name": _jsonable(getattr(value, "name", "")),
            "default_config": _jsonable(getattr(value, "default_config", {})),
            "description": _jsonable(getattr(value, "description", "")),
            "config_type": _jsonable(getattr(value, "config_type", None)),
            "show_at_tab": bool(getattr(value, "show_at_tab", False)),
            "icon": str(getattr(icon, "name", icon)),
        }
    if callable(value):
        return (
            "<callable "
            f"{getattr(value, '__module__', '')}.{getattr(value, '__qualname__', type(value).__name__)}>"
        )
    return f"<{type(value).__module__}.{type(value).__qualname__}>"


# ------------------------------------------------------------------ 上下文
@contextlib.contextmanager
def _isolated_config(tmp: Path):
    """把各游戏设置模块的配置路径指向临时目录，避免读取或写入真实用户配置。"""
    patches: list[tuple[object, str, object]] = []
    for name in _SETTINGS_MODULES:
        module = importlib.import_module(name)
        game = name.split(".")[1]
        for attr, replacement in (
            ("SETTINGS_PATH", tmp / f"missing_{game}.json"),
            ("CONFIG_DIR", tmp / f"config_{game}_missing"),
        ):
            if hasattr(module, attr):
                patches.append((module, attr, getattr(module, attr)))
                setattr(module, attr, replacement)
    from . import daily_progress, weekly

    patches.append((weekly, "LOG_DIR", weekly.LOG_DIR))
    weekly.LOG_DIR = tmp / "weekly"
    patches.append((daily_progress, "STORE_PATH", daily_progress.STORE_PATH))
    daily_progress.STORE_PATH = tmp / "daily_progress.json"
    try:
        yield
    finally:
        for module, attr, old in reversed(patches):
            setattr(module, attr, old)


@contextlib.contextmanager
def _fixed_weekday():
    """固定周常判断：让依赖星期的展开/流程在所有日子生成同一份快照。"""
    import garden_pilot.weekly as weekly

    from .nte import energy

    cap = energy.cap_day
    energy.cap_day = lambda now=None: None
    guard = energy.in_refresh_guard
    energy.in_refresh_guard = lambda now=None: False
    old = weekly.weekly_due
    weekly.weekly_due = lambda key, moment=None: True  # type: ignore[assignment]
    try:
        yield
    finally:
        energy.cap_day = cap
        energy.in_refresh_guard = guard
        weekly.weekly_due = old  # type: ignore[assignment]


# ------------------------------------------------------------------ 注册表与任务规格
def _registry_snapshot() -> dict:
    from garden_pilot.modules import REGISTRY

    modules = list(REGISTRY.modules)
    registry = {
        "module_keys": [module.key for module in modules],
        "cloud_client": {module.key: module.cloud_client for module in modules},
        "daily_entries": list(REGISTRY.daily_entries()),
        "daily_task_keys": sorted(REGISTRY.daily_task_keys()),
        "daily_game_keys": list(REGISTRY.daily_game_keys()),
        "schedule_modules": {
            module.key: [list(item) for item in module.schedule_modules()]
            for module in modules
        },
        "daily_label": {module.key: module.daily_label() for module in modules},
        "daily_group_keys": {
            module.key: sorted(module.daily_group_keys()) for module in modules
        },
        "collapses_daily_labels": {
            module.key: bool(module.collapses_daily_labels()) for module in modules
        },
        "hoists_daily_label": {
            module.key: bool(module.hoists_daily_label()) for module in modules
        },
        "keeps_window_size": {
            module.key: bool(module.keeps_window_size) for module in modules
        },
        "launchable_without_window": {
            module.key: bool(module.launchable_without_window) for module in modules
        },
        "owns_game_session": {
            module.key: bool(module.owns_game_session) for module in modules
        },
        "tray_enabled": {module.key: bool(module.tray_enabled) for module in modules},
    }
    specs = []
    for module in modules:
        for spec in module.task_specs():
            resolved = None
            if spec.factory is not None:
                try:
                    task_class = module.task_class(spec.key)
                    resolved = (
                        f"{task_class.__module__}.{task_class.__qualname__}"
                        if task_class is not None
                        else None
                    )
                except Exception as exc:  # noqa: BLE001 - surfaced in snapshot
                    resolved = f"<error {type(exc).__name__}: {exc}>"
            factory = spec.factory
            if callable(factory):
                factory = f"{factory.__module__}.{factory.__qualname__}"
            specs.append(
                {
                    "module": module.key,
                    "key": spec.key,
                    "name": spec.name,
                    "description": spec.description,
                    "badge": spec.badge,
                    "group": spec.group,
                    "game": spec.game,
                    "kind": spec.kind,
                    "requires_ocr": bool(spec.requires_ocr),
                    "requires_foreground": bool(spec.requires_foreground),
                    "weekly": bool(spec.weekly),
                    "weekly_day": spec.weekly_day,
                    "factory": factory,
                    "resolved_class": resolved,
                }
            )
    return {"registry": registry, "task_specs": specs}


# ------------------------------------------------------------------ 计划编译
def _plan_snapshot() -> dict:
    from garden_pilot.orchestration.plan import (
        build_plan_groups,
        plan_target_game,
        worker_execution_order,
    )

    cases = {
        "ww_daily": ["ww_daily"],
        "ww_daily_and_garden": ["ww_daily", "garden"],
        "nte_claim_daily": ["nte_claim_daily"],
        "nte_claim_daily_with_weeklies": ["nte_claim_daily", "nte_fishing", "nte_volleyball"],
        "dna_daily": ["dna_daily"],
        "dna_daily_and_mijin": ["dna_daily", "dna_mijin"],
        "ap_daily": ["ap_daily"],
        "ap_daily_and_home_production": ["ap_daily", "ap_home_production"],
        "sp_daily": ["sp_daily"],
        "sp_daily_and_coffee": ["sp_daily", "sp_coffee"],
        "mixed_client_games": ["ww_daily", "nte_claim_daily", "ap_daily", "sp_daily"],
        "mixed_with_cloud": ["ww_daily", "dna_daily", "sp_coffee"],
    }
    result = {}
    for name, keys in cases.items():
        steps = build_plan_groups(list(keys))
        result[name] = {
            "keys": list(keys),
            "steps": [[kind, list(group)] for kind, group in steps],
            "targets": [
                plan_target_game(kind, list(group)) for kind, group in steps
            ],
            "worker_order": worker_execution_order(keys),
        }
    return result


# ------------------------------------------------------------------ 设置
def _settings_snapshot(tmp: Path) -> dict:
    from dataclasses import asdict

    from garden_pilot.ap import settings as ap_settings
    from garden_pilot.dna import settings as dna_settings
    from garden_pilot.nte import settings as nte_settings
    from garden_pilot.sp import settings as sp_settings
    from garden_pilot.ww import settings as ww_settings

    out = {
        "defaults": {
            "ap": _jsonable(asdict(ap_settings.load_settings(tmp / "missing_ap.json"))),
            "sp": _jsonable(asdict(sp_settings.load_settings(tmp / "missing_sp.json"))),
            "nte": _jsonable(asdict(nte_settings.load_settings(tmp / "missing_nte.json"))),
            "dna": _jsonable(asdict(dna_settings.load_settings(tmp / "missing_dna.json"))),
            "ww": _jsonable(ww_settings.load_settings()),
        }
    }

    samples = {
        "ap": (
            ap_settings,
            {
                "daily_tasks": ["ap_commission_daily"],
                "extra_tasks": ["ap_home_daily", "ap_claim_daily"],
                "claim_delete_mail": True,
                "home_auto_buy_seeds": True,
                "home_seed_limits": {"红茄种子": 20},
                "home_orders": True,
                "order_submit_normal": True,
                "order_refresh_insufficient": True,
                "home_craft": True,
                "home_craft_items": {"-18202002": 3},
                "home_sell": True,
                "home_sale_items": ["9001401", "9001402"],
                "home_sell_increased_only": False,
                "commission_target": "不存在的关卡",
                "unknown_key": 123,
            },
        ),
        "sp": (
            sp_settings,
            {
                "daily_tasks": ["sp_estate", "sp_training"],
                "training_target": "日常筹备",
                "training_dungeons": {"日常筹备": "动机分析", "不存在分类": "x"},
                "coffee_claims": "自动",
                "combat_dodge": False,
                "unknown_key": 1,
            },
        ),
        "nte": (
            nte_settings,
            {
                "extra_tasks": ["nte_gift", "nte_cinema"],
                "routine_steps": ["domain", "coffee", "claim"],
                "fishing_casts": 7,
                "unknown_key": 1,
            },
        ),
        "dna": (
            dna_settings,
            {
                "targets": ["扼守", "无效目标"],
                "extra_tasks": ["mijin", "未知"],
                "exit_after": True,
                "unknown_key": 1,
            },
        ),
    }
    legacy = {}
    for game, (module, payload) in samples.items():
        source = tmp / f"legacy_{game}.json"
        source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        loaded = module.load_settings(source)
        entry = {"loaded": _jsonable(asdict(loaded))}
        target = tmp / f"saved_{game}.json"
        module.save_settings(loaded, target)
        entry["reloaded"] = _jsonable(asdict(module.load_settings(target)))
        entry["saved_json"] = _jsonable(
            json.loads(target.read_text(encoding="utf-8"))
        )
        legacy[game] = entry

    ww_path = tmp / "legacy_ww.json"
    ww_path.write_text(
        json.dumps(
            {"farm": "Tacet Suppression", "echo_box": True, "version_rewards": False, "unknown_key": 5},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    old_path = ww_settings.SETTINGS_PATH
    try:
        ww_settings.SETTINGS_PATH = ww_path
        loaded = ww_settings.load_settings()
        ww_settings.save_settings(loaded)
        legacy["ww"] = {
            "loaded": _jsonable(loaded),
            "reloaded": _jsonable(ww_settings.load_settings()),
            "saved_json": _jsonable(json.loads(ww_path.read_text(encoding="utf-8"))),
        }
    finally:
        ww_settings.SETTINGS_PATH = old_path
    out["legacy"] = legacy
    return out


# ------------------------------------------------------------------ 打包清单
def _bundle_snapshot() -> dict:
    from garden_pilot.build_manifest import PACKAGE_ROOT, module_bundle_entries

    datas, hidden, collect, pathex = module_bundle_entries()
    root = Path(PACKAGE_ROOT).resolve()

    def rel(path) -> str:
        resolved = Path(path).resolve()
        try:
            return resolved.relative_to(root).as_posix()
        except ValueError:
            return _normalize_root(str(resolved))

    return {
        "datas": [[rel(source), destination] for source, destination in datas],
        "hiddenimports": list(hidden),
        "collect_packages": list(collect),
        "pathex": [rel(item) for item in pathex],
    }


# ------------------------------------------------------------------ 引擎配置与日志翻译
def _engine_config_snapshot() -> dict:
    from garden_pilot.ap import engine_config as ap_engine
    from garden_pilot.ap import runtime as ap_runtime
    from garden_pilot.ap import settings as ap_settings
    from garden_pilot.dna import engine_config as dna_engine
    from garden_pilot.sp import engine_config as sp_engine
    from garden_pilot.sp import runtime as sp_runtime
    from garden_pilot.sp import settings as sp_settings

    out: dict = {}

    ap_engine.prepare_paths()
    out["ap_engine_config"] = _jsonable(ap_engine.build_engine_config())
    out["ap_task_configs_default"] = _jsonable(
        ap_runtime.task_configs(ap_settings.ApSettings())
    )
    out["ap_task_configs_custom"] = _jsonable(
        ap_runtime.task_configs(
            ap_settings.ApSettings(
                daily_tasks=[],
                extra_tasks=["ap_home_daily"],
                home_auto_buy_seeds=True,
                home_seed_limits={"红茄种子": 20, "云棉种子": 1000},
                home_orders=True,
                order_submit_normal=True,
                order_refresh_insufficient=True,
                order_use_kiln=True,
                home_craft=True,
                home_craft_items={"-18202002": 2, "-18203602": 0},
                home_sell=True,
                home_sale_items=["9001401", "9002605"],
                home_sell_increased_only=False,
            )
        )
    )

    sp_engine.prepare_paths()
    out["sp_engine_config"] = _jsonable(sp_engine.build_engine_config())
    sp_default = sp_settings.SpSettings()
    out["sp_daily_unified_default"] = _jsonable(
        sp_runtime.daily_unified_config(sp_default, "daily")
    )
    modes = sorted(
        {entry[3] for entry in sp_engine.TASK_CLASSES.values() if entry[3].startswith("module:")}
    )
    out["sp_module_configs_default"] = {
        mode: _jsonable(sp_runtime.daily_unified_config(sp_default, mode))
        for mode in modes
    }
    out["sp_coffee_config_default"] = _jsonable(sp_runtime.coffee_config(sp_default))
    out["sp_training_ready_default"] = bool(sp_runtime.training_ready(sp_default))
    sp_custom = sp_settings.SpSettings(
        daily_tasks=["sp_estate", "sp_training", "sp_detective"],
        training_target="日常筹备",
        training_dungeons={"日常筹备": "动机分析"},
        combat_parry=True,
        combat_dodge=False,
    )
    out["sp_daily_unified_custom"] = _jsonable(
        sp_runtime.daily_unified_config(sp_custom, "daily")
    )
    out["sp_training_ready_custom"] = bool(sp_runtime.training_ready(sp_custom))

    runtime_dir = str(PACKAGE_DIR / "runtime")
    if runtime_dir not in sys.path:
        sys.path.insert(0, runtime_dir)
    out["dna_build_config"] = _jsonable(dna_engine.build_config())
    out["dna_task_entries"] = {
        key: dna_engine.task_entry(key) for key in dna_engine.TASK_DEFS
    }
    return out


def _log_translation_snapshot() -> dict:
    from garden_pilot.runtime.engine import headless as headless_engine
    from garden_pilot.dna import engine_runner
    from garden_pilot.nte import combat_runner
    from garden_pilot.ww import bridge

    out = {
        name: [_jsonable(func(line)) for line in _LOG_SAMPLES]
        for name, func in (
            ("headless_engine", headless_engine.simplify_engine_line),
            ("nte_combat_runner", combat_runner.simplify_engine_line),
            ("dna_engine_runner", engine_runner.simplify_engine_line),
        )
    }
    out["ww_bridge_stage_text"] = [
        _jsonable(bridge._stage_text(value))
        for value in (
            "wait main",
            "in main",
            "claim daily",
            "claim mail",
            "unknown stage",
        )
    ]
    out["ww_bridge_log_text"] = [
        _jsonable(bridge._log_text(value))
        for value in (
            "monthly_card found click",
            "Daily Task Completed",
            "open_daily",
            "battle pass",
            "wait_login_x",
            "Click Start Game!",
            "start_device end",
            "plain text",
        )
    ]
    out["ww_bridge_noisy_log"] = [
        bool(bridge._is_noisy_log(value))
        for value in ("angle: 1", "changed direction", "yolo found echo", "normal line")
    ]
    out["ww_bridge_raw_log"] = [
        bool(bridge._wants_raw_log_line(value))
        for value in (
            "windows_graphics: frame",
            "2026 WARNING something",
            "process:try execute task",
            "ordinary line",
        )
    ]
    return out


# ------------------------------------------------------------------ 运行台页面状态机
_PAGES: dict[str, tuple[str, str]] = {
    "ap": ("garden_pilot.ap.ui.daily", "ApDailyRunPage"),
    "sp": ("garden_pilot.sp.ui.daily", "SpDailyRunPage"),
    "dna": ("garden_pilot.dna.ui.run", "DnaDailyRunPage"),
    "nte": ("garden_pilot.nte.ui.daily", "NteDailyPage"),
    "ww": ("garden_pilot.ww.daily_page", "WwDailyPage"),
}

_PAGE_TRACES: dict[str, dict[str, list[tuple]]] = {
    "ap": {
        "success": [
            ("run", True),
            ("status", "启动引擎"),
            ("status", "委托每日"),
            ("status", "家园每日"),
            ("status", "每日收菜"),
            ("status", "已完成"),
            ("status", "制作出售"),
            ("status", "已完成"),
            ("run", False),
        ],
        "failure": [
            ("run", True),
            ("status", "委托每日"),
            ("status", "家园每日"),
            ("status", "失败：连接超时"),
            ("status", "已停止"),
            ("run", False),
        ],
        "stop_while_running": [
            ("run", True),
            ("status", "委托每日"),
            ("status", "已停止"),
            ("run", False),
        ],
        "launcher": [
            ("run", True),
            ("status", "正在检查蓝色星原更新并进入游戏…"),
            ("status", "启动完成"),
            ("run", False),
            ("run", True),
            ("status", "运行中"),
            ("status", "启动引擎"),
            ("log", "发现月卡提示，点击领取"),
            ("status", "委托每日"),
            ("status", "已完成"),
            ("run", False),
        ],
        "idle_done": [("status", "已完成")],
    },
    "sp": {
        "success": [
            ("run", True),
            ("status", "启动引擎"),
            ("status", "当前模块：城市地产"),
            ("status", "已完成"),
            ("status", "当前模块：邮件"),
            ("status", "已完成"),
            ("status", "当前模块：城中漫游/足迹"),
            ("status", "已完成"),
            ("status", "已完成"),
            ("run", False),
        ],
        "failure": [
            ("run", True),
            ("status", "当前模块：城市地产"),
            ("status", "当前模块：邮件"),
            ("status", "失败：邮件核验超时"),
            ("run", False),
        ],
        "stop_while_running": [
            ("run", True),
            ("status", "当前模块：城市地产"),
            ("status", "已停止"),
            ("run", False),
        ],
        "training_unconfigured": [
            ("run", True),
            ("status", "当前模块：历练（日常筹备 · 实战锻炼）"),
            ("status", "已完成"),
            ("run", False),
        ],
        "launcher": [
            ("run", True),
            ("status", "正在启动白银之城…"),
            ("status", "启动完成"),
            ("run", False),
            ("run", True),
            ("status", "运行中"),
            ("status", "启动引擎"),
            ("log", "领取月卡"),
            ("status", "当前模块：城市地产"),
            ("status", "已完成"),
            ("run", False),
        ],
    },
    "dna": {
        "success": [
            ("run", True),
            ("status", "starting"),
            ("status", "已进入大世界"),
            ("log", "发现月卡提示，点击领取"),
            ("status", "每日战斗开始"),
            ("status", "吟游诗集领奖"),
            ("status", "协会领奖"),
            ("status", "每日领奖"),
            ("status", "迷津开始"),
            ("status", "已完成"),
            ("run", False),
        ],
        "failure": [
            ("run", True),
            ("status", "每日入口：启动云游戏"),
            ("status", "每日战斗"),
            ("status", "失败：云游戏断开"),
            ("run", False),
        ],
        "stop_while_running": [
            ("run", True),
            ("status", "等待进入大世界"),
            ("status", "已停止"),
            ("run", False),
        ],
    },
    "nte": {
        "success": [
            ("run", True),
            ("status", "启动引擎"),
            ("status", "等待回到大世界"),
            ("status", "异环每日"),
            ("status", "异象界域"),
            ("status", "已完成"),
            ("status", "一咖舍"),
            ("status", "已完成"),
            ("status", "每日领取"),
            ("status", "已完成"),
            ("status", "羁遇赠礼"),
            ("status", "已完成"),
            ("status", "已完成"),
            ("run", False),
        ],
        "failure": [
            ("run", True),
            ("status", "异象界域"),
            ("status", "失败：异象界域未完成"),
            ("status", "已停止"),
            ("run", False),
        ],
        "extra_order": [
            ("run", True),
            ("status", "影院约会"),
            ("status", "商店购买"),
            ("status", "排球之星"),
            ("status", "排球清活力"),
            ("status", "已完成"),
            ("run", False),
        ],
        "launcher": [
            ("run", True),
            ("status", "正在启动异环…"),
            ("status", "启动完成"),
            ("run", False),
            ("run", True),
            ("status", "运行中"),
            ("status", "等待回到大世界"),
            ("log", "检测到月卡弹窗，正在自动领取"),
            ("status", "异象界域"),
            ("status", "已完成"),
            ("run", False),
        ],
    },
    "ww": {
        "success": [
            ("run", True),
            ("log", "10:00:01 每日任务：将启动鸣潮"),
            ("log", "10:00:05 步骤：等待进入大世界"),
            ("log", "10:00:10 步骤：已进入大世界"),
            ("log", "10:00:15 发现月卡提示，点击领取"),
            ("log", "10:00:20 打开每日任务"),
            ("log", "10:00:30 步骤：领取每日任务奖励"),
            ("log", "10:00:35 步骤：领取邮件"),
            ("log", "10:00:40 领取先约电台奖励"),
            ("log", "10:01:00 每日任务已完成"),
            ("run", False),
        ],
        "failure": [
            ("run", True),
            ("log", "10:00:01 每日任务：将启动鸣潮"),
            ("status", "失败：窗口丢失"),
            ("status", "已停止"),
            ("run", False),
        ],
        "idle_done": [("status", "已完成")],
    },
}


def _drive_status(page, text: str) -> None:
    setter = getattr(page, "set_status", None)
    if callable(setter):
        setter(text)
    else:
        page.status_label.setText(text)


def _drive_log(page, line: str) -> None:
    appender = getattr(page, "append_log", None)
    if callable(appender):
        appender(line)
        return
    view = page.log_view
    if hasattr(view, "appendPlainText"):
        view.appendPlainText(line)


def _snapshot_page(page) -> dict:
    from garden_pilot.ui_flow import StepRow

    rows = []
    for row in page.findChildren(StepRow):
        rows.append(
            {
                "title": row.title.text(),
                "state": str(row.property("state") or ""),
                "detail": row.detail.text(),
                "hidden": bool(row.isHidden()),
            }
        )

    def button(name: str):
        widget = getattr(page, name, None)
        if widget is None:
            return None
        return {"enabled": bool(widget.isEnabled()), "text": widget.text()}

    status_label = getattr(page, "status_label", None)
    return {
        "status": status_label.text() if status_label is not None else "",
        "tone": str(status_label.property("tone") or "") if status_label is not None else "",
        "flow_count": page.flow_count.text() if hasattr(page, "flow_count") else None,
        "run_button": button("start_button") or button("run_button"),
        "stop_button": button("stop_button"),
        "rows": rows,
    }


def _record_trace(page, actions) -> list[dict]:
    recorded = []
    for action in actions:
        kind = action[0]
        if kind == "run":
            page.set_running(bool(action[1]))
        elif kind == "status":
            _drive_status(page, action[1])
        elif kind == "log":
            _drive_log(page, action[1])
        else:
            raise ValueError(f"unknown trace action: {action!r}")
        recorded.append({"action": list(action), "state": _snapshot_page(page)})
    return recorded


def _close_page(page) -> None:
    try:
        page.set_running(False)
    except Exception:
        pass
    timer = getattr(page, "_timer", None)
    if timer is not None:
        try:
            timer.stop()
        except Exception:
            pass
    try:
        page.close()
        page.deleteLater()
    except Exception:
        pass


def _page_traces() -> dict:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from garden_pilot.selftest_kit import qt_app

    qt_app()
    out = {}
    for game, (module_name, class_name) in _PAGES.items():
        module = importlib.import_module(module_name)
        page_class = getattr(module, class_name)
        traces = {}
        for trace_name, actions in _PAGE_TRACES[game].items():
            from . import daily_progress

            try:
                daily_progress.store_path().unlink()
            except OSError:
                pass
            page = page_class()
            try:
                traces[trace_name] = _record_trace(page, actions)
            finally:
                _close_page(page)
        out[game] = traces
    return out


# ------------------------------------------------------------------ 冻结树摘要
def _tree_digest(relative: str) -> str:
    base = PACKAGE_DIR / relative
    digest = hashlib.sha256()
    files: list[tuple[str, Path]] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if "__pycache__" in rel.parts or path.suffix in (".pyc", ".pyo"):
            continue
        # 本地运行记录、玩家配置与按需下载的扩展不随源码分发。
        if "logs" in rel.parts or (relative == "ww/engine" and rel.parts[0] == "configs"):
            continue
        if relative == "nte/app_home" and rel.parts[0] in {"configs", "custom_chars", "mid_lib", "i18n"}:
            continue
        files.append((rel.as_posix(), path))
    files.sort(key=lambda item: item[0])
    for rel, path in files:
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        # Git 在不同平台检出时可能转换文本换行，二进制资源仍逐字节校验。
        data = path.read_bytes()
        if b"\0" not in data[:8192]:
            data = data.replace(b"\r\n", b"\n")
        digest.update(hashlib.sha256(data).hexdigest().encode("ascii"))
        digest.update(b"\n")
    return f"{len(files)}:{digest.hexdigest()}"


# ------------------------------------------------------------------ 快照与对比
def build_snapshot() -> dict:
    with tempfile.TemporaryDirectory(prefix="gp_refactor_") as raw:
        tmp = Path(raw)
        with _isolated_config(tmp):
            data: dict = {"schema": 1}
            data.update(_registry_snapshot())
            data["settings"] = _settings_snapshot(tmp)
            with _fixed_weekday():
                data["plans"] = _plan_snapshot()
                data["pages"] = _page_traces()
    data["bundle_manifest"] = _bundle_snapshot()
    data["engine_configs"] = _engine_config_snapshot()
    data["log_translation"] = _log_translation_snapshot()
    data["frozen_trees"] = {name: _tree_digest(name) for name in FROZEN_TREES}
    return data


def _diff_lines(expected: dict, actual: dict, limit: int = 80) -> list[str]:
    left = json.dumps(expected, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    right = json.dumps(actual, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
    diff = list(
        difflib.unified_diff(left, right, fromfile="baseline", tofile="current", lineterm="")
    )
    return diff[:limit]


def _json_roundtrip(snapshot: dict) -> dict:
    """与写入基线的 JSON 形态保持一致（元组转为列表等）。"""
    return json.loads(json.dumps(snapshot, ensure_ascii=False, sort_keys=True))


def check() -> None:
    assert GOLDEN_PATH.is_file(), (
        f"缺少重构基线快照 {GOLDEN_PATH}；请运行 python -m garden_pilot.selftest_refactor --update"
    )
    expected = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    actual = _json_roundtrip(build_snapshot())
    if expected != actual:
        diff = "\n".join(_diff_lines(expected, actual))
        raise AssertionError(
            "重构基线出现行为差异（确认是有意改动后运行 "
            "python -m garden_pilot.selftest_refactor --update 更新）：\n" + diff
        )
    print("重构基线特征测试通过")


def run() -> None:
    check()


def update() -> None:
    snapshot = _json_roundtrip(build_snapshot())
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"已写入重构基线：{GOLDEN_PATH}")


if __name__ == "__main__":
    if "--update" in sys.argv:
        update()
    else:
        check()
