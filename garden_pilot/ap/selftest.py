"""蓝色星原（AP）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..selftest_kit import qt_app as _qt_app


def check_ap_assets() -> None:
    from garden_pilot.ap.assets import ASSETS_DIR, ENGINE_SOURCE_DIR, I18N_DIR, LICENSES_DIR, ap_assets_ready

    assert ap_assets_ready()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "daily_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "home_daily_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "commission_daily_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "claim_daily_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "home_inventory_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "shiny_treasure_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "home_production.py").is_file()
    assert (ENGINE_SOURCE_DIR / "home" / "travel.py").is_file()
    # 旧版「一键家园订单 / 自动买种子」独立任务已并入家园每日与制作出售。
    assert not (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "home_order_task.py").exists()
    assert not (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "seed_shop_task.py").exists()
    assert (ENGINE_SOURCE_DIR / "tasks" / "onetime" / "weekly_task.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "trigger" / "auto_combat_task.py").is_file()
    templates = ASSETS_DIR / "templates"
    for name in (
        "commission_star_check_1920x1080_990_1008.png",
        "commission_wange_check_1920x1080_1625_880.png",
        "commission_crisis_check_1920x1080_1425_850.png",
    ):
        assert (templates / name).is_file(), name
    assert (ENGINE_SOURCE_DIR / "compat_child_session" / "__init__.py").is_file()
    assert (ENGINE_SOURCE_DIR / "_shims" / "json5.py").is_file()
    assert (I18N_DIR / "zh_CN" / "LC_MESSAGES" / "gardenpilot.mo").is_file()
    assert (LICENSES_DIR / "LICENSE").is_file()
    assert (LICENSES_DIR / "NOTICE.md").is_file()
    assert len(list((ASSETS_DIR / "templates").glob("*.png"))) >= 50
    from garden_pilot.ap.launcher import LOGIN_TEMPLATE, MAIN_TEMPLATE

    assert LOGIN_TEMPLATE.is_file() and MAIN_TEMPLATE.is_file()
    assert (ASSETS_DIR / "home").is_dir()
    assert (ASSETS_DIR / "lang").is_dir()
    assert (ASSETS_DIR / "ocr_fix").is_dir()


def check_ap_settings() -> None:
    from garden_pilot.ap import boss_rotation
    from garden_pilot.ap.settings import (
        BOSS_COMMISSION_STAGES,
        COMMISSION_DIFFICULTY_MAX,
        CORE_TASK_KEYS,
        CRISIS_LIMITED_BASELINE_WEEK,
        CRISIS_LIMITED_DEFAULT_NAMES,
        CRISIS_LIMITED_MULTIPLIERS,
        CRISIS_PERMANENT_BOSSES,
        CROP_KEYS,
        DAILY_TASK_KEYS,
        DEFAULT_CRAFT_ITEMS,
        DEFAULT_HOME_CROP_RATIOS,
        DEFAULT_SALE_ITEMS,
        DIFFICULTY_LABELS,
        EXTRA_TASK_KEYS,
        MAX_DIFFICULTY,
        SEED_KEYS,
        WANGE_STAGES,
        ApSettings,
        SettingsError,
        crisis_limited_multipliers,
        difficulty_label,
        load_settings,
        normalize_boss_order,
        save_settings,
    )

    assert DAILY_TASK_KEYS == (
        "ap_weekly_wange",
        "ap_commission_daily",
        "ap_home_daily",
        "ap_claim_daily",
        "ap_home_production",
        "ap_weekly_crisis",
    )
    assert CORE_TASK_KEYS == ("ap_commission_daily",)
    assert EXTRA_TASK_KEYS == (
        "ap_home_daily",
        "ap_claim_daily",
        "ap_home_production",
    )
    assert len(SEED_KEYS) == 12
    assert len(CROP_KEYS) == 12
    # 默认制作/出售清单与 ok-ap 一致：两道菜（优先高品质食材）及全部星级产物。
    assert DEFAULT_CRAFT_ITEMS == (-18202002, -18203602)
    assert DEFAULT_SALE_ITEMS == (9001401, 9001402, 9001403, 9001404, 9001405,
                                  9002601, 9002602, 9002603, 9002604, 9002605)
    assert BOSS_COMMISSION_STAGES == (
        "无惧之战砧",
        "凋零的挽歌",
        "温和的雷鸣",
        "深巢梦魇",
        "林间幻梦",
        "吞噬之渊",
        "焚灼之域",
    )
    assert normalize_boss_order("不是列表") == []
    assert normalize_boss_order(
        ["凋零的挽歌", "银光闪闪", "凋零的挽歌", "不存在", "无惧之战砧"]
    ) == ["凋零的挽歌", "无惧之战砧"]
    defaults = ApSettings()
    assert defaults.daily_tasks == ["ap_commission_daily"]
    assert defaults.extra_tasks == [
        "ap_home_daily",
        "ap_claim_daily",
        "ap_home_production",
    ]
    assert defaults.home_auto_buy_seeds is False
    assert defaults.home_seed_limits == {name: 1000 for name in SEED_KEYS}
    assert defaults.home_adjust_farm is False
    assert defaults.home_crop_ratios == DEFAULT_HOME_CROP_RATIOS
    assert defaults.home_orders is False
    assert defaults.order_submit_normal is False
    assert defaults.order_refresh_insufficient is False
    assert defaults.order_use_kiln is False
    assert defaults.home_craft is False
    assert defaults.home_craft_items == {str(item): 0 for item in DEFAULT_CRAFT_ITEMS}
    assert defaults.home_sell is False
    assert defaults.home_sale_items == [str(item) for item in DEFAULT_SALE_ITEMS]
    assert defaults.home_sell_increased_only is True
    assert not hasattr(defaults, "home_timed_collect_sell")
    assert not hasattr(defaults, "home_sell_lead_minutes")
    assert defaults.commission_target == "银光闪闪"
    assert defaults.commission_boss_order == []
    assert defaults.commission_difficulty == 0
    assert DIFFICULTY_LABELS == ("I", "II", "III", "IV", "V", "VI")
    assert MAX_DIFFICULTY == 6
    assert COMMISSION_DIFFICULTY_MAX == {
        "daily_material": 6,
        "daily_boss": 6,
        "daily_equipment": 5,
    }
    assert difficulty_label(1) == "I" and difficulty_label(6) == "VI"
    # 周常独立任务默认值：往厄残影三副本与 6 档难度、危机讨伐常驻目标与两个限时本名称。
    assert WANGE_STAGES == ("暗焰兽", "双翼之舞", "灾陨者")
    assert len(CRISIS_PERMANENT_BOSSES) == 10
    assert CRISIS_PERMANENT_BOSSES[0] == "白费了阳光"
    assert CRISIS_PERMANENT_BOSSES[-1] == "……本来想捡海草"
    assert CRISIS_LIMITED_DEFAULT_NAMES == ("拿它们热身", "已确认目标")
    assert CRISIS_LIMITED_MULTIPLIERS == (3, 2)
    assert CRISIS_LIMITED_BASELINE_WEEK.isoformat() == "2026-12-28"
    from datetime import datetime

    # 限时本倍率按周交替：基准周 3+2，下一周 2+3，周一 05:00 换周。
    assert crisis_limited_multipliers(datetime(2026, 12, 31, 12, 0)) == (3, 2)
    assert crisis_limited_multipliers(datetime(2027, 1, 3, 23, 0)) == (3, 2)
    assert crisis_limited_multipliers(datetime(2027, 1, 4, 5, 1)) == (2, 3)
    assert crisis_limited_multipliers(datetime(2027, 1, 11, 5, 1)) == (3, 2)
    assert defaults.weekly_wange_in_daily is True
    assert defaults.weekly_wange_start_day == "周五"
    assert defaults.weekly_wange_target == "暗焰兽"
    assert defaults.weekly_wange_difficulty == 0
    assert defaults.weekly_wange_in_game_auto is False
    assert defaults.weekly_wange_test_no_claim is False
    assert defaults.weekly_crisis_in_daily is True
    assert defaults.weekly_crisis_target == "白费了阳光"
    assert defaults.weekly_crisis_limited_first == "拿它们热身"
    assert defaults.weekly_crisis_limited_second == "已确认目标"
    assert defaults.weekly_crisis_in_game_auto is False
    assert defaults.commission_in_game_auto is False
    assert defaults.weekly_crisis_test_no_claim is False
    # 杂项 · 自动战斗（战斗模块配置）默认值，与上游 AutoCombatTask 一致。
    assert defaults.auto_combat_dodge is False
    assert defaults.auto_combat_parry is False
    assert defaults.auto_combat_detect_timer is True
    assert defaults.auto_combat_sample_hz == 60
    assert defaults.auto_combat_red_threshold == 100
    assert defaults.auto_combat_bar_fill == 55
    assert defaults.auto_combat_exit_red_threshold == 70
    assert defaults.auto_combat_exit_bar_fill == 55
    assert defaults.auto_combat_dodge_key == "lshift"
    assert defaults.auto_combat_parry_key == "mouse_right"
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "ap.json"
        loaded = load_settings(path)
        assert loaded == defaults
        assert path.is_file()
        custom = ApSettings(
            daily_tasks=["ap_commission_daily", "ap_home_daily", "bogus"],
            extra_tasks=["ap_home_daily", "ap_home_production", "bogus"],
            home_auto_buy_seeds=1,
            home_seed_limits={"红茄种子": 25, "云棉种子": 0, "不存在": 1},
            home_orders=True,
            order_submit_normal=True,
            order_refresh_insufficient=True,
            order_use_kiln=True,
            home_craft=True,
            home_craft_items={"-18202002": 4, "-18203602": 0},
            home_sell=True,
            home_sale_items=["9001401", "9002605"],
            home_sell_increased_only=False,
            commission_target="凋零的挽歌",
            commission_boss_order=["凋零的挽歌", "银光闪闪", "无惧之战砧", "凋零的挽歌"],
            commission_difficulty=6,
        )
        save_settings(custom, path)
        loaded = load_settings(path)
        assert loaded.daily_tasks == ["ap_commission_daily"]
        assert loaded.extra_tasks == ["ap_home_daily", "ap_home_production"]
        assert loaded.home_auto_buy_seeds is True
        assert loaded.home_seed_limits["红茄种子"] == 25
        assert loaded.home_seed_limits["云棉种子"] == 0
        assert loaded.home_seed_limits["金麦种子"] == 0
        assert loaded.home_orders is True and loaded.order_submit_normal is True
        assert loaded.order_refresh_insufficient is True and loaded.order_use_kiln is True
        assert loaded.home_craft is True
        assert loaded.home_craft_items == {"-18202002": 4, "-18203602": 0}
        assert loaded.home_sell is True and loaded.home_sale_items == ["9001401", "9002605"]
        assert loaded.home_sell_increased_only is False
        assert loaded.commission_target == "凋零的挽歌"
        assert loaded.commission_boss_order == ["凋零的挽歌", "无惧之战砧"]
        assert loaded.commission_difficulty == 6
        # 难度超出 0~6 或类型不对时非严格模式回落 0，严格模式报错。
        path.write_text('{"commission_difficulty": 99}', encoding="utf-8")
        assert load_settings(path).commission_difficulty == 0
        try:
            load_settings(path, strict=True)
        except SettingsError:
            pass
        else:
            raise AssertionError("超范围委托难度应报配置错误")
        path.write_text('{"commission_difficulty": "VI"}', encoding="utf-8")
        assert load_settings(path).commission_difficulty == 0
        # 旧配置只选了一个首领关卡：读取时迁成只含该关卡的顺序。
        path.write_text('{"commission_target": "无惧之战砧"}', encoding="utf-8")
        legacy_boss = load_settings(path)
        assert legacy_boss.commission_target == "无惧之战砧"
        assert legacy_boss.commission_boss_order == ["无惧之战砧"]
        # 顺序第一项与单选的委托目标保持一致。
        path.write_text(
            '{"commission_target": "凋零的挽歌", "commission_boss_order": '
            '["温和的雷鸣", "银光闪闪", "无惧之战砧", "温和的雷鸣"]}',
            encoding="utf-8",
        )
        reordered = load_settings(path)
        assert reordered.commission_boss_order == ["温和的雷鸣", "无惧之战砧"]
        assert reordered.commission_target == "温和的雷鸣"
        # 非首领目标时保留首领顺序但不用于本轮委托。
        path.write_text(
            '{"commission_target": "银光闪闪", "commission_boss_order": ["凋零的挽歌"]}',
            encoding="utf-8",
        )
        kept = load_settings(path)
        assert kept.commission_target == "银光闪闪"
        assert kept.commission_boss_order == ["凋零的挽歌"]
        with tempfile.TemporaryDirectory() as folder:
            state_path = Path(folder) / "ap_boss_rotation.json"
            assert boss_rotation.load_state(state_path) == {"next": "", "day": "", "days": {}}
            state = boss_rotation.record_clear(
                ["凋零的挽歌", "无惧之战砧"], "凋零的挽歌", path=state_path
            )
            assert state["next"] == "无惧之战砧"
            assert boss_rotation.resolve_start(["凋零的挽歌", "无惧之战砧"], state) == "无惧之战砧"
            assert boss_rotation.resolve_start(["温和的雷鸣"], state) == "温和的雷鸣"
            assert boss_rotation.today_fought(["凋零的挽歌", "无惧之战砧"], state) == ["凋零的挽歌"]
        # 旧版只有一个 daily_tasks 列表：读取时自动拆成核心任务与附加任务。
        path.write_text(
            '{"daily_tasks": ["ap_commission_daily", "ap_home_daily"]}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.daily_tasks == ["ap_commission_daily"]
        assert legacy.extra_tasks == ["ap_home_daily"]
        path.write_text(
            '{"daily_tasks": ["ap_home_daily", "ap_home_order"]}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.daily_tasks == []
        assert legacy.extra_tasks == ["ap_home_daily", "ap_home_production"]
        # 旧版家园设置迁移：买种子勾选/门槛 -> 逐种子库存上限，添加种子 -> 调整耕作小屋，
        # 一键家园订单 / 自动制作 -> 家园订单与制作开关。
        import json as _json

        path.write_text(
            _json.dumps(
                {
                    "extra_tasks": ["ap_home_daily", "ap_home_order"],
                    "home_auto_buy_seeds": True,
                    "home_seeds": ["红茄种子"],
                    "home_seed_threshold": 35,
                    "home_auto_add_seeds": True,
                    "order_submit_normal": True,
                    "order_use_kiln": False,
                    "order_auto_craft": True,
                }
            ),
            encoding="utf-8",
        )
        legacy_home = load_settings(path)
        assert legacy_home.extra_tasks == ["ap_home_daily", "ap_home_production"]
        assert legacy_home.home_seed_limits["红茄种子"] == 35
        assert legacy_home.home_seed_limits["金麦种子"] == 0
        assert legacy_home.home_adjust_farm is True
        assert legacy_home.home_orders is True and legacy_home.home_craft is True
        assert legacy_home.home_sell is False
        assert legacy_home.order_submit_normal is True
        # 新键非法时严格模式报错，非严格模式回落默认并关闭对应开关。
        path.write_text(_json.dumps({"home_seed_limits": {"金麦种子": -1}}), encoding="utf-8")
        assert load_settings(path).home_auto_buy_seeds is False
        for raw, key in (
            ({"home_seed_limits": {"金麦种子": -1}}, "种子库存"),
            ({"home_craft_items": {"999": 1}}, "制作清单"),
            ({"home_craft_items": {"-18202002": -1}}, "制作清单"),
            ({"home_sale_items": ["999"]}, "出售清单"),
            ({"home_sale_items": ["9001401", "9001401"]}, "出售清单"),
        ):
            path.write_text(
                _json.dumps({"daily_tasks": [], "extra_tasks": [], **raw}),
                encoding="utf-8",
            )
            try:
                load_settings(path, strict=True)
            except SettingsError as exc:
                assert key in str(exc), (raw, str(exc))
            else:
                raise AssertionError(f"非法家园配置应报错：{raw}")
        path.write_text(
            _json.dumps(
                {"daily_tasks": [], "extra_tasks": [],
                 "home_craft_items": {"999": 1}, "home_sale_items": ["999"],
                 "home_timed_collect_sell": True, "home_sell_lead_minutes": 0,
                 "home_craft": True, "home_sell": True}
            ),
            encoding="utf-8",
        )
        relaxed = load_settings(path)
        assert relaxed.home_craft is False and relaxed.home_sell is False
        assert relaxed.home_craft_items == {str(item): 0 for item in DEFAULT_CRAFT_ITEMS}
        assert relaxed.home_sale_items == [str(item) for item in DEFAULT_SALE_ITEMS]
        path.write_text('{"home_auto_buy_seeds": "false", "commission_target": "未知"}', encoding="utf-8")
        loaded = load_settings(path)
        assert loaded.home_auto_buy_seeds is False
        assert loaded.commission_target == ""
        path.write_text("not json", encoding="utf-8")
        assert load_settings(path) == defaults
        # 游戏内自动战斗开关（上游原版混用语义）：默认关闭，配置中的真值按布尔读出。
        path.write_text(
            '{"commission_in_game_auto": true, "weekly_wange_in_game_auto": true, '
            '"weekly_crisis_in_game_auto": true}',
            encoding="utf-8",
        )
        game_auto = load_settings(path)
        assert game_auto.commission_in_game_auto is True
        assert game_auto.weekly_wange_in_game_auto is True
        assert game_auto.weekly_crisis_in_game_auto is True
        # 周常：往厄残影副本/难度、每日开关与开始日、危机讨伐目标的读写与失效回落。
        weekly = ApSettings(
            weekly_wange_in_daily=False,
            weekly_wange_start_day="周一",
            weekly_wange_target="灾陨者",
            weekly_wange_difficulty=6,
            weekly_wange_test_no_claim=True,
            weekly_crisis_in_daily=False,
            weekly_crisis_target="卷土重来",
            weekly_crisis_limited_first="限时本甲",
            weekly_crisis_limited_second=" 限时本乙 ",
            weekly_crisis_test_no_claim=True,
        )
        path.unlink()
        save_settings(weekly, path)
        loaded = load_settings(path, strict=True)
        assert loaded.weekly_wange_in_daily is False
        assert loaded.weekly_wange_start_day == "周一"
        assert loaded.weekly_wange_target == "灾陨者"
        assert loaded.weekly_wange_difficulty == 6
        assert loaded.weekly_wange_test_no_claim is True
        assert loaded.weekly_crisis_in_daily is False
        assert loaded.weekly_crisis_target == "卷土重来"
        assert loaded.weekly_crisis_limited_first == "限时本甲"
        assert loaded.weekly_crisis_limited_second == "限时本乙"
        assert loaded.weekly_crisis_test_no_claim is True
        path.write_text(
            '{"weekly_wange_target": "不存在", "weekly_crisis_target": "银光闪闪", '
            '"weekly_wange_difficulty": 0, "weekly_wange_start_day": "周八"}',
            encoding="utf-8",
        )
        loaded = load_settings(path)
        assert loaded.weekly_wange_target == ""
        assert loaded.weekly_crisis_target == ""
        assert loaded.weekly_wange_start_day == "周五"
        # 旧配置没有新开关时按默认开启往厄残影与危机讨伐。
        assert loaded.weekly_wange_in_daily is True and loaded.weekly_crisis_in_daily is True
        # 往厄残影触发逻辑同异环异象巡礼：从每周开始日运行到周日，更早的日期跳过。
        from garden_pilot.ap.settings import wange_runs_today

        assert wange_runs_today("周五", 4) and wange_runs_today("周五", 6)
        assert not wange_runs_today("周五", 3)
        assert wange_runs_today("周一", 0)
        assert wange_runs_today("", 0) and wange_runs_today("周八", 0)
        from garden_pilot.ap.settings import daily_actions

        assert daily_actions(
            ["ap_weekly_wange", "ap_commission_daily", "ap_home_daily", "ap_weekly_crisis"]
        ) == ["ap_weekly_wange", "ap_daily", "ap_home_daily", "ap_weekly_crisis"]
        assert daily_actions(["ap_weekly_crisis", "ap_home_production"]) == [
            "ap_home_production", "ap_weekly_crisis",
        ]
        path.write_text('{"weekly_wange_difficulty": 7}', encoding="utf-8")
        assert load_settings(path).weekly_wange_difficulty == 0
        try:
            load_settings(path, strict=True)
        except SettingsError:
            pass
        else:
            raise AssertionError("超范围往厄残影难度应报配置错误")
        # 杂项 · 自动战斗设置读写、按键留空恢复默认与数值范围校验。
        auto = ApSettings(
            auto_combat_dodge=True,
            auto_combat_parry=True,
            auto_combat_detect_timer=False,
            auto_combat_sample_hz=90,
            auto_combat_red_threshold=120,
            auto_combat_bar_fill=70,
            auto_combat_exit_red_threshold=80,
            auto_combat_exit_bar_fill=65,
            auto_combat_dodge_key=" space ",
            auto_combat_parry_key="",
        )
        path.unlink()
        save_settings(auto, path)
        loaded = load_settings(path, strict=True)
        assert loaded.auto_combat_dodge is True and loaded.auto_combat_parry is True
        assert loaded.auto_combat_detect_timer is False
        assert loaded.auto_combat_sample_hz == 90
        assert loaded.auto_combat_red_threshold == 120 and loaded.auto_combat_bar_fill == 70
        assert loaded.auto_combat_exit_red_threshold == 80
        assert loaded.auto_combat_exit_bar_fill == 65
        assert loaded.auto_combat_dodge_key == "space"
        assert loaded.auto_combat_parry_key == "mouse_right"
        path.write_text(
            '{"auto_combat_sample_hz": 500, "auto_combat_red_threshold": 10, '
            '"auto_combat_bar_fill": 0, "auto_combat_exit_red_threshold": 1, '
            '"auto_combat_exit_bar_fill": 101}',
            encoding="utf-8",
        )
        relaxed_auto = load_settings(path)
        assert relaxed_auto.auto_combat_sample_hz == 60
        assert relaxed_auto.auto_combat_red_threshold == 100
        assert relaxed_auto.auto_combat_bar_fill == 55
        assert relaxed_auto.auto_combat_exit_red_threshold == 70
        assert relaxed_auto.auto_combat_exit_bar_fill == 55
        try:
            load_settings(path, strict=True)
        except SettingsError:
            pass
        else:
            raise AssertionError("超范围自动战斗阈值应报配置错误")


def check_ap_engine() -> None:
    from garden_pilot.ap import engine_config, runtime
    from garden_pilot.ap.settings import SEED_KEYS, ApSettings

    engine_config.prepare_paths()
    config = engine_config.build_engine_config()
    assert config["use_gui"] is False
    assert config["check_mutex"] is False
    assert Path(config["config_folder"]).is_absolute()
    assert Path(config["template_matching"]["template_folder"]).is_dir()
    assert config["windows"]["exe"] == ["AzurPromilia.exe", "AzurPromiliaJP.exe"]
    assert config["windows"]["hwnd_class"] == "UnityWndClass"
    assert len(config["onetime_tasks"]) >= 8
    assert config["my_app"] == ["garden_pilot.ap.engine.globals", "Globals"]

    for key in engine_config.TASK_CLASSES:
        task_class = engine_config.load_task_class(key)
        assert task_class is not None
    for key in ("ap_weekly_wange", "ap_weekly_crisis"):
        assert key in engine_config.TASK_CLASSES
        assert engine_config.load_task_class(key).__name__ in ("WeeklyWangeTask", "WeeklyCrisisTask")
    assert engine_config.TASK_CLASSES["ap_weekly_wange_unlock"][1:] == (
        "WeeklyWangeUnlockTask",
        "往厄残影解锁难度",
    )
    assert engine_config.load_task_class("ap_weekly_wange_unlock").__name__ == "WeeklyWangeUnlockTask"
    registered = {name for _module, name in engine_config.ONETIME_TASKS}
    assert {"WeeklyWangeTask", "WeeklyCrisisTask", "WeeklyWangeUnlockTask"} <= registered

    from garden_pilot.ap.engine.data.char_templates import BUILTIN_CHAR_PORTRAITS_DIR, load_builtin_char_templates
    from garden_pilot.ap.engine.image.team_portraits import PORTRAIT_SIZE, portrait_score
    import json

    portraits = load_builtin_char_templates()
    index = json.loads((BUILTIN_CHAR_PORTRAITS_DIR / "index.json").read_text(encoding="utf-8"))
    assert len(portraits) == len(index) and sum(p.char_name == "Starborn" for p in portraits) >= 2
    assert all(p.image.shape == (PORTRAIT_SIZE, PORTRAIT_SIZE, 4) for p in portraits)
    assert all(portrait_score(p.image[:, :, :3], p.image) > .99 for p in portraits)

    from garden_pilot.ap.engine.core.base_game_task import BaseGameTask
    from types import SimpleNamespace
    from unittest.mock import Mock

    probe = object.__new__(BaseGameTask)
    confirm = object()
    probe.find_confirm_button = Mock(return_value=confirm)
    probe.box_of_screen = Mock()
    probe.click = Mock()
    for checked, unchecked, expected in ((.60, .90, "checkbox"), (.85, .61, "confirm"), (.85, .84, "ambiguous")):
        probe._find_confirm_remember_icon = Mock(side_effect=[
            SimpleNamespace(confidence=checked), SimpleNamespace(confidence=unchecked)
        ])
        assert probe.confirm_dialog_action(None) == expected
    probe._find_confirm_remember_icon = Mock(return_value=SimpleNamespace(confidence=.85))
    assert not probe.handle_confirm(None)
    probe.click.assert_not_called()

    settings = ApSettings(
        daily_tasks=["ap_commission_daily"],
        extra_tasks=["ap_home_daily", "ap_claim_daily"],
        home_auto_buy_seeds=True,
        home_seed_limits={"红茄种子": 20, "云棉种子": 1000},
        home_orders=True,
        order_submit_normal=True,
        order_refresh_insufficient=True,
        order_use_kiln=True,
        home_craft=True,
        home_craft_items={"-18202002": 3, "-18203602": 0},
        home_sell=True,
        home_sale_items=["9001401", "9002605"],
        home_sell_increased_only=False,
    )
    configs = runtime.task_configs(settings)
    daily = configs["DailyTask"]
    # 核心一键日常只跑委托每日；附加任务由各自任务类执行。
    assert daily["委托每日"] is True
    assert daily["家园每日"] is False
    assert daily["每日收菜"] is False and daily["等待制作出售"] is False
    assert daily["更新背包库存"] is False
    assert daily["生成汇总文件"] is False and daily["自动打开汇总文件"] is False
    without_core = runtime.task_configs(ApSettings(daily_tasks=[], extra_tasks=["ap_home_daily"]))
    assert without_core["DailyTask"]["委托每日"] is False
    home = configs["HomeDailyTask"]
    assert home["自动买种子"] is True
    assert home["红茄种子"] == 20 and home["云棉种子"] == 1000 and home["金麦种子"] == 0
    assert home["调整耕作小屋"] is False and home["产物比例"]["金麦"] == 9
    assert home["家园订单"] is True and home["提交普通订单"] is True
    assert home["刷新材料不足订单"] is True and home["使用元素石炉转换"] is True
    assert home["制作"] is True and home["出售"] is True
    # 制作出售只做不领，定时收菜出售固定关闭（不等待到行情刷新前的时间窗）。
    assert home["仅涨价时出售"] is False and home["定时收菜出售"] is False
    assert home["提前出售分钟数"] == 30
    assert home["制作清单"] == [{"item": -18202002, "reserve": 3}, {"item": -18203602, "reserve": 0}]
    assert home["出售清单"] == [{"item": 9001401}, {"item": 9002605}]
    assert not {"自动孵蛋", "闪亮奇珍", "自动添加种子"} & set(home)
    from garden_pilot.ap.engine.tasks.daily.home_config import HomeSettings

    parsed = HomeSettings.read(home)
    assert parsed.orders and parsed.ordinary and parsed.refresh_ordinary and parsed.kiln
    assert parsed.crafts == ((-18202002, 3), (-18203602, 0))
    assert parsed.policy == "always" and parsed.sale_items == (9001401, 9002605)
    assert parsed.minutes_before_reset is None
    assert parsed.limits["红茄种子"] == 20 and parsed.limits["云棉种子"] == 1000
    production = configs["HomeProductionTask"]
    assert production["等待回访时关闭游戏"] is False and production["关闭游戏等待分钟数"] == 30
    assert configs["ShinyTreasureTask"] == {"Exit After Task": False}
    assert "HomeOrderTask" not in configs and "SeedShopTask" not in configs
    default_home = runtime.task_configs(ApSettings())["HomeDailyTask"]
    assert default_home["自动买种子"] is False and default_home["家园订单"] is False
    assert default_home["制作"] is False and default_home["出售"] is False
    parsed_default = HomeSettings.read(default_home)
    assert parsed_default.policy is None and parsed_default.crafts == () and parsed_default.limits == {}
    # 自动战斗默认由脚本完成（上游原版默认），通关后按 F1 交给游戏内托管领奖；
    # 开启「使用游戏内自动战斗」后由游戏内 F1 托管全程完成。
    assert configs["CommissionDailyTask"]["使用游戏内自动战斗"] is False
    assert (
        runtime.task_configs(ApSettings(commission_in_game_auto=True))["CommissionDailyTask"][
            "使用游戏内自动战斗"
        ]
        is True
    )
    assert configs["CommissionDailyTask"]["委托难度"] == 0
    assert runtime.task_configs(ApSettings(commission_difficulty=6))["CommissionDailyTask"]["委托难度"] == 6
    assert configs["CommissionDailyTask"]["首领挑战顺序"] == []
    assert configs["CommissionDailyTask"]["首领挑战起始"] == ""
    assert configs["CommissionDailyTask"]["首领挑战进度文件"] == ""
    # 首领挑战按顺序轮换：配置顺序、本轮起点（沿用进度文件里的下一关）与进度文件路径。
    from garden_pilot.ap import boss_rotation

    original_store = boss_rotation.STORE_PATH
    with tempfile.TemporaryDirectory() as folder:
        state_path = Path(folder) / "ap_boss_rotation.json"
        boss_rotation.STORE_PATH = state_path
        try:
            boss_settings = ApSettings(
                commission_target="凋零的挽歌",
                commission_boss_order=["凋零的挽歌", "无惧之战砧", "凋零的挽歌", "银光闪闪"],
            )
            boss_config = runtime.task_configs(boss_settings)["CommissionDailyTask"]
            assert boss_config["选择委托"] == "凋零的挽歌"
            assert boss_config["首领挑战顺序"] == ["凋零的挽歌", "无惧之战砧"]
            assert boss_config["首领挑战起始"] == "凋零的挽歌"
            assert boss_config["首领挑战进度文件"] == str(state_path)
            boss_rotation.record_clear(["凋零的挽歌", "无惧之战砧"], "凋零的挽歌", path=state_path)
            next_config = runtime.task_configs(boss_settings)["CommissionDailyTask"]
            assert next_config["首领挑战起始"] == "无惧之战砧"
            # 非首领目标不启用首领轮换。
            other = runtime.task_configs(
                ApSettings(
                    commission_target="银光闪闪",
                    commission_boss_order=["凋零的挽歌", "无惧之战砧"],
                )
            )["CommissionDailyTask"]
            assert other["首领挑战顺序"] == []
            assert other["首领挑战起始"] == ""
            assert other["首领挑战进度文件"] == ""
        finally:
            boss_rotation.STORE_PATH = original_store
    # 每日收菜不删除已读邮件：固定关闭上游默认开启的「删除已读邮件」。
    assert configs["ClaimDailyTask"]["删除已读邮件"] is False
    # 周常独立任务：配置键映射与测试模式。
    weekly = configs["WeeklyWangeTask"]
    assert weekly["选择副本"] == "暗焰兽"
    assert weekly["委托难度"] == 0
    assert weekly["使用游戏内自动战斗"] is False
    assert weekly["测试模式（不消耗体力）"] is False
    assert weekly["测试模式（不领取奖励）"] is False
    crisis = configs["WeeklyCrisisTask"]
    assert crisis["常驻目标"] == "白费了阳光"
    assert crisis["限时目标一"] == "拿它们热身" and crisis["限时目标二"] == "已确认目标"
    assert crisis["使用游戏内自动战斗"] is False
    assert crisis["测试模式（不消耗道具）"] is False
    assert crisis["测试模式（不领取奖励）"] is False
    custom_weekly = runtime.task_configs(
        ApSettings(
            weekly_wange_target="双翼之舞",
            weekly_wange_difficulty=6,
            weekly_wange_in_game_auto=True,
            weekly_wange_test_no_claim=True,
            weekly_crisis_target="太烫了，但我想吃",
            weekly_crisis_limited_first="限时本甲",
            weekly_crisis_limited_second="限时本乙",
            weekly_crisis_in_game_auto=True,
            weekly_crisis_test_no_claim=True,
        ),
        test_mode=True,
    )
    assert custom_weekly["WeeklyWangeTask"]["选择副本"] == "双翼之舞"
    assert custom_weekly["WeeklyWangeTask"]["委托难度"] == 6
    assert custom_weekly["WeeklyWangeTask"]["使用游戏内自动战斗"] is True
    assert custom_weekly["WeeklyWangeTask"]["测试模式（不消耗体力）"] is True
    assert custom_weekly["WeeklyWangeTask"]["测试模式（不领取奖励）"] is True
    assert custom_weekly["WeeklyCrisisTask"]["常驻目标"] == "太烫了，但我想吃"
    assert custom_weekly["WeeklyCrisisTask"]["限时目标一"] == "限时本甲"
    assert custom_weekly["WeeklyCrisisTask"]["限时目标二"] == "限时本乙"
    assert custom_weekly["WeeklyCrisisTask"]["使用游戏内自动战斗"] is True
    assert custom_weekly["WeeklyCrisisTask"]["测试模式（不消耗道具）"] is True
    assert custom_weekly["WeeklyCrisisTask"]["测试模式（不领取奖励）"] is True
    assert configs["WeeklyWangeUnlockTask"] == {
        "使用游戏内自动战斗": False,
        **runtime.auto_combat_config(ApSettings()),
        "Exit After Task": False,
    }
    assert runtime.task_configs(ApSettings())["WeeklyCrisisTask"]["使用游戏内自动战斗"] is False
    assert runtime.task_configs(ApSettings())["WeeklyWangeUnlockTask"]["使用游戏内自动战斗"] is False
    assert (
        runtime.task_configs(ApSettings(weekly_wange_in_game_auto=True))["WeeklyWangeUnlockTask"][
            "使用游戏内自动战斗"
        ]
        is True
    )
    # 杂项 · 自动战斗：配置键映射到脚本战斗（委托每日 / 周常）的配置键，变更后同步到各任务。
    auto_combat = runtime.auto_combat_config(ApSettings())
    assert auto_combat == {
        "自动战斗红光闪避": False,
        "自动战斗黄光弹反": False,
        "自动战斗闪光采样频率": 60,
        "自动战斗红光闪避键": "lshift",
        "自动战斗黄光弹反键": "mouse_right",
        "自动战斗红条灵敏度": 100,
        "自动战斗红条填充要求": 55,
        "自动战斗倒计时检测": True,
        "自动战斗脱战红条灵敏度": 70,
        "自动战斗脱战红条填充要求": 55,
    }
    for class_name in (
        "CommissionDailyTask",
        "WeeklyWangeTask",
        "WeeklyCrisisTask",
        "WeeklyWangeUnlockTask",
    ):
        assert configs[class_name]["自动战斗红条灵敏度"] == 100, class_name
        assert configs[class_name]["自动战斗脱战红条填充要求"] == 55, class_name
    custom_auto_all = runtime.task_configs(
        ApSettings(
            auto_combat_dodge=True,
            auto_combat_parry=True,
            auto_combat_detect_timer=False,
            auto_combat_sample_hz=90,
            auto_combat_red_threshold=120,
            auto_combat_bar_fill=70,
            auto_combat_exit_red_threshold=80,
            auto_combat_exit_bar_fill=65,
            auto_combat_dodge_key="space",
            auto_combat_parry_key="mouse_left",
        )
    )
    for class_name in (
        "CommissionDailyTask",
        "WeeklyWangeTask",
        "WeeklyCrisisTask",
        "WeeklyWangeUnlockTask",
    ):
        custom_auto = custom_auto_all[class_name]
        assert custom_auto["自动战斗红光闪避"] is True, class_name
        assert custom_auto["自动战斗黄光弹反"] is True, class_name
        assert custom_auto["自动战斗倒计时检测"] is False, class_name
        assert custom_auto["自动战斗闪光采样频率"] == 90, class_name
        assert custom_auto["自动战斗红光闪避键"] == "space", class_name
        assert custom_auto["自动战斗黄光弹反键"] == "mouse_left", class_name
        assert custom_auto["自动战斗红条灵敏度"] == 120, class_name
        assert custom_auto["自动战斗红条填充要求"] == 70, class_name
        assert custom_auto["自动战斗脱战红条灵敏度"] == 80, class_name
        assert custom_auto["自动战斗脱战红条填充要求"] == 65, class_name
    # 一次性任务配置按类名写入；未注册的 AutoCombatTask 不再是任务。
    from types import SimpleNamespace

    class _ProbeTask:
        def __init__(self):
            self.config = {"自动战斗红光闪避": False, "自动战斗红条灵敏度": 100}

    onetime_probe = _ProbeTask()
    fake_app = SimpleNamespace(
        task_executor=SimpleNamespace(onetime_tasks=[onetime_probe], trigger_tasks=[])
    )
    engine_config.apply_task_config(fake_app, configs)
    assert onetime_probe.config["自动战斗红光闪避"] is False
    assert onetime_probe.config["自动战斗红条灵敏度"] == 100
    engine_config.apply_task_config(
        fake_app, {"_ProbeTask": custom_auto_all["CommissionDailyTask"]}
    )
    assert onetime_probe.config["自动战斗红条灵敏度"] == 120
    for values in configs.values():
        assert values["Exit After Task"] is False

    # 脚本自动战斗按杂项页配置的入战 / 脱战证据阈值与闪光防御创建 Combat。
    from unittest.mock import patch

    from garden_pilot.ap.engine.combat.flash_defense import FlashDefenseSettings
    from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

    assert commission_mod.AUTO_COMBAT_DEFAULTS == {
        "自动战斗红光闪避": False,
        "自动战斗黄光弹反": False,
        "自动战斗闪光采样频率": 60,
        "自动战斗红光闪避键": "lshift",
        "自动战斗黄光弹反键": "mouse_right",
        "自动战斗红条灵敏度": 100,
        "自动战斗红条填充要求": 55,
        "自动战斗脱战红条灵敏度": 70,
        "自动战斗脱战红条填充要求": 55,
        "自动战斗倒计时检测": True,
    }
    seen = []

    def fake_battle_visible(frame, bar_threshold=0.55, red_threshold=1.0, detect_timer=True):
        seen.append((frame, bar_threshold, red_threshold, detect_timer))
        return True

    class ProbeTask(commission_mod.CommissionDailyTask):
        frame = "frame-1"

    probe_task = object.__new__(ProbeTask)
    probe_task.config = dict(commission_mod.AUTO_COMBAT_DEFAULTS)
    with patch.object(commission_mod, "Combat") as combat_cls, patch.object(
        commission_mod, "battle_visible", fake_battle_visible
    ):
        combat_cls.return_value = "combat"
        assert probe_task._new_auto_combat() == "combat"
        kwargs = combat_cls.call_args.kwargs
        assert kwargs["auto_lock_by_default"] is True
        assert kwargs["battle_visible"]() is True
        assert kwargs["keep_battle_visible"]() is True
        default_flash = kwargs["flash_settings"]()
        assert isinstance(default_flash, FlashDefenseSettings)
        assert default_flash.enabled is False
        assert default_flash.sample_hz == 60
        assert default_flash.dodge_key == "lshift" and default_flash.parry_key == "mouse_right"
    assert seen == [
        ("frame-1", 0.55, 1.0, True),
        ("frame-1", 0.55, 0.7, True),
    ]
    # 杂项页配置覆盖证据阈值、倒计时检测与闪光防御参数。
    seen.clear()
    probe_task.config = dict(custom_auto_all["CommissionDailyTask"])
    with patch.object(commission_mod, "Combat") as combat_cls, patch.object(
        commission_mod, "battle_visible", fake_battle_visible
    ):
        combat_cls.return_value = "combat"
        assert probe_task._new_auto_combat() == "combat"
        kwargs = combat_cls.call_args.kwargs
        assert kwargs["battle_visible"]() is True
        assert kwargs["keep_battle_visible"]() is True
        flash = kwargs["flash_settings"]()
        assert flash.enabled is True and flash.dodge_enabled is True and flash.parry_enabled is True
        assert flash.sample_hz == 90
        assert flash.dodge_key == "space" and flash.parry_key == "mouse_left"
    assert seen == [
        ("frame-1", 0.70, 1.2, False),
        ("frame-1", 0.65, 0.8, False),
    ]
    # 越界或类型错误的配置回落到默认值 / 边界值。
    probe_task.config = {
        "自动战斗红光闪避": "yes",
        "自动战斗黄光弹反": 1,
        "自动战斗闪光采样频率": 999,
        "自动战斗红条灵敏度": 10,
        "自动战斗红条填充要求": "x",
        "自动战斗脱战红条灵敏度": 500,
        "自动战斗脱战红条填充要求": 1,
        "自动战斗红光闪避键": "  ",
        "自动战斗黄光弹反键": "mouse_left",
        "自动战斗倒计时检测": 0,
    }
    options = probe_task._auto_combat_options()
    assert options["自动战斗红光闪避"] is False
    assert options["自动战斗黄光弹反"] is True
    assert options["自动战斗闪光采样频率"] == 120
    assert options["自动战斗红条灵敏度"] == 50
    assert options["自动战斗红条填充要求"] == 55
    assert options["自动战斗脱战红条灵敏度"] == 200
    assert options["自动战斗脱战红条填充要求"] == 30
    assert options["自动战斗红光闪避键"] == "lshift"
    assert options["自动战斗黄光弹反键"] == "mouse_left"
    assert options["自动战斗倒计时检测"] is False

    # 所有种子库存上限都为 0 时自动买种子不启用。
    no_seed = runtime.task_configs(
        ApSettings(home_auto_buy_seeds=True, home_seed_limits={name: 0 for name in SEED_KEYS})
    )
    assert no_seed["HomeDailyTask"]["自动买种子"] is False
    assert no_seed["HomeDailyTask"]["金麦种子"] == 0


def check_ap_page() -> None:
    from PySide6.QtCore import Qt

    from garden_pilot.ap import boss_rotation
    from garden_pilot.ap.settings import DEFAULT_HOME_CROP_RATIOS, DEFAULT_SALE_ITEMS, ApSettings
    from garden_pilot.ap.ui import (
        ApPage,
        daily as ap_daily_ui,
        home as ap_home_ui,
        misc as ap_misc_ui,
        weekly as ap_weekly_ui,
    )
    from garden_pilot.ap.settings import WANGE_WEEKDAYS
    from garden_pilot.ap.ui.daily import ApDailyRunPage
    from garden_pilot.ap.ui.home import ApHomePage
    from garden_pilot.ap.ui.misc import ApMiscPage

    app = _qt_app()
    saved: list[ApSettings] = []
    current = {"settings": ApSettings()}

    def fake_save(settings: ApSettings) -> None:
        saved.append(settings)
        current["settings"] = settings

    original_load = ap_daily_ui.load_settings
    original_save = ap_daily_ui.save_settings
    original_weekly_load = ap_weekly_ui.load_settings
    original_weekly_save = ap_weekly_ui.save_settings
    original_home_load = ap_home_ui.load_settings
    original_home_save = ap_home_ui.save_settings
    original_misc_load = ap_misc_ui.load_settings
    original_misc_save = ap_misc_ui.save_settings
    original_store = boss_rotation.STORE_PATH
    temp_dir = tempfile.TemporaryDirectory()
    state_path = Path(temp_dir.name) / "ap_boss_rotation.json"
    boss_rotation.STORE_PATH = state_path
    ap_daily_ui.load_settings = lambda: current["settings"]
    ap_daily_ui.save_settings = fake_save
    ap_weekly_ui.load_settings = lambda: current["settings"]
    ap_weekly_ui.save_settings = fake_save
    ap_home_ui.load_settings = lambda: current["settings"]
    # 家园页每次保存都会先读取临时当前设置再写回，避免触碰真实 config/ap.json。
    def fake_home_save(new_settings: ApSettings) -> None:
        saved.append(new_settings)
        current["settings"] = new_settings

    ap_home_ui.save_settings = fake_home_save
    ap_misc_ui.load_settings = lambda: current["settings"]
    ap_misc_ui.save_settings = fake_save
    page = ApPage()
    try:
        assert [button.text() for button in page.tab_buttons] == [
            "日常任务",
            "周常任务",
            "家园",
            "杂项",
        ]
        assert len(page.panels) == 3
        assert page.primary_board is page.daily
        assert isinstance(page.misc, ApMiscPage)
        assert not hasattr(page.misc, "run_requested") and not hasattr(page.misc, "selected_keys")
        assert not hasattr(page.misc, "run_button")
        from PySide6.QtWidgets import QPushButton as _QPushButton

        assert page.misc.task_row.objectName() == "taskCard"
        assert not any(
            button.text() in ("运行任务", "停止") for button in page.misc.findChildren(_QPushButton)
        )
        page.show_tab(3)
        assert page.current_board is None
        page.show_tab(2)
        assert page.current_board is page.home
        page.show_tab(0)
        assert page.current_board is page.daily
        assert page.daily.selected_keys() == [
            "ap_weekly_wange",
            "ap_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        assert isinstance(page.daily, ApDailyRunPage)
        assert isinstance(page.home, ApHomePage)
        assert page.home.selected_keys() == ["ap_home_daily"]
        # 每日任务页只提供两个同名勾选项；详细配置在「周常任务」页。
        options = page.daily.options
        assert options.wange_check.text() == "往厄残影" and options.wange_check.isChecked()
        assert options.crisis_check.text() == "危机讨伐" and options.crisis_check.isChecked()
        assert not hasattr(options, "wange_target_combo")
        assert not hasattr(options, "crisis_target_combo")
        options.wange_check.setChecked(False)
        assert saved[-1].weekly_wange_in_daily is False
        assert "ap_weekly_wange" not in options.selected_tasks()
        options.wange_check.setChecked(True)
        assert saved[-1].weekly_wange_in_daily is True
        assert options.selected_tasks()[0] == "ap_weekly_wange"
        options.crisis_check.setChecked(False)
        assert saved[-1].weekly_crisis_in_daily is False
        assert "ap_weekly_crisis" not in options.selected_tasks()
        options.crisis_check.setChecked(True)
        assert saved[-1].weekly_crisis_in_daily is True
        assert options.selected_tasks()[-1] == "ap_weekly_crisis"
        # 周常任务页：往厄残影 / 危机讨伐的详细配置（副本、难度、每周开始日、目标、限时本、自动战斗、测试选项）。
        assert page.weekly.selected_keys() == ["ap_weekly_wange"]
        assert set(page.weekly.rows) == {"ap_weekly_wange", "ap_weekly_crisis"}
        wange_options = page.weekly.wange_settings
        assert wange_options.target_combo.currentData() == "暗焰兽"
        assert [wange_options.target_combo.itemText(i) for i in range(3)] == [
            "暗焰兽", "双翼之舞", "灾陨者",
        ]
        assert [wange_options.difficulty_combo.itemData(i) for i in range(7)] == [0, 1, 2, 3, 4, 5, 6]
        assert [wange_options.start_day_combo.itemText(i) for i in range(7)] == list(WANGE_WEEKDAYS)
        assert wange_options.start_day_combo.currentText() == "周五"
        wange_options.target_combo.setCurrentIndex(2)
        assert saved[-1].weekly_wange_target == "灾陨者"
        wange_options.difficulty_combo.setCurrentIndex(
            wange_options.difficulty_combo.findData(6)
        )
        assert saved[-1].weekly_wange_difficulty == 6
        wange_options.start_day_combo.setCurrentText("周一")
        assert saved[-1].weekly_wange_start_day == "周一"
        assert not wange_options.auto_check.isChecked()
        wange_options.auto_check.setChecked(True)
        assert saved[-1].weekly_wange_in_game_auto is True
        wange_options.auto_check.setChecked(False)
        assert saved[-1].weekly_wange_in_game_auto is False
        assert not wange_options.no_claim_test_check.isChecked()
        wange_options.no_claim_test_check.setChecked(True)
        assert saved[-1].weekly_wange_test_no_claim is True
        wange_options.no_claim_test_check.setChecked(False)
        assert saved[-1].weekly_wange_test_no_claim is False
        page.weekly.select_task("ap_weekly_crisis")
        assert page.weekly.selected_keys() == ["ap_weekly_crisis"]
        crisis_options = page.weekly.crisis_settings
        assert crisis_options.target_combo.count() == 10
        assert crisis_options.target_combo.currentData() == "白费了阳光"
        crisis_options.target_combo.setCurrentIndex(
            crisis_options.target_combo.findData("……本来想捡海草")
        )
        assert saved[-1].weekly_crisis_target == "……本来想捡海草"
        crisis_options.limited_first_edit.setText("限时本甲")
        crisis_options.limited_second_edit.setText(" 限时本乙 ")
        assert saved[-1].weekly_crisis_limited_first == "限时本甲"
        assert saved[-1].weekly_crisis_limited_second == "限时本乙"
        assert not crisis_options.auto_check.isChecked()
        crisis_options.auto_check.setChecked(True)
        assert saved[-1].weekly_crisis_in_game_auto is True
        crisis_options.auto_check.setChecked(False)
        assert saved[-1].weekly_crisis_in_game_auto is False
        assert not crisis_options.no_claim_test_check.isChecked()
        crisis_options.no_claim_test_check.setChecked(True)
        assert saved[-1].weekly_crisis_test_no_claim is True
        crisis_options.no_claim_test_check.setChecked(False)
        assert saved[-1].weekly_crisis_test_no_claim is False
        page.weekly.select_task("ap_weekly_wange")
        assert page.weekly.selected_keys() == ["ap_weekly_wange"]
        assert not options.commission_auto.isChecked()
        options.commission_auto.setChecked(True)
        assert saved[-1].commission_in_game_auto is True
        options.commission_auto.setChecked(False)
        assert saved[-1].commission_in_game_auto is False
        assert page.daily.exit_after_check.isChecked()
        page.daily.exit_after_check.setChecked(False)
        assert saved[-1].exit_after_task is False
        page.daily.exit_after_check.setChecked(True)
        assert saved[-1].exit_after_task is True
        assert set(options.extra_checks) == {
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_production",
        }
        assert all(check.isChecked() for check in options.extra_checks.values())
        assert set(options.commission_checks) == {
            "daily_material",
            "daily_boss",
            "daily_equipment",
            "event",
        }
        assert options.commission_checks["daily_material"].isChecked()
        assert not any(
            options.commission_checks[key].isChecked()
            for key in ("daily_boss", "daily_equipment", "event")
        )
        assert options.commission_combo.count() == 3
        assert options.commission_combo.currentData() == "银光闪闪"
        assert options.boss_editor.isHidden()
        assert not options.commission_combo_row.isHidden()
        assert not options.commission_difficulty_box.isHidden()
        assert options.commission_difficulty.count() == 7
        assert options.commission_difficulty.currentData() == 0
        assert "武备获取只有 I～V" in options.commission_difficulty_hint.text()
        assert options.boss_progress.text() == "尚未勾选首领关卡。"
        assert options.selected_tasks() == [
            "ap_weekly_wange",
            "ap_commission_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        assert "委托每日（基础材料 · 银光闪闪）" in options.summary_labels()
        assert "往厄残影（灾陨者 · 难度 VI · 每周开始日 周一）" in options.summary_labels()
        assert "危机讨伐（……本来想捡海草）" in options.summary_labels()
        options.commission_difficulty.setCurrentIndex(options.commission_difficulty.findData(6))
        assert saved[-1].commission_difficulty == 6
        assert "委托每日（基础材料 · 银光闪闪 · 难度 VI）" in options.summary_labels()
        # 附加任务按配置切换：取消后不再出现在运行键里。
        options.extra_checks["ap_home_production"].setChecked(False)
        assert options.selected_tasks() == [
            "ap_weekly_wange",
            "ap_commission_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_weekly_crisis",
        ]
        assert page.daily.selected_keys() == [
            "ap_weekly_wange",
            "ap_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_weekly_crisis",
        ]
        assert saved and saved[-1].extra_tasks == [
            "ap_home_daily",
            "ap_claim_daily",
        ]
        options.extra_checks["ap_home_production"].setChecked(True)
        # 委托分类互斥：勾选另一类会自动取消原分类并切换关卡列表。
        options.commission_checks["daily_boss"].setChecked(True)
        assert options.commission_checks["daily_boss"].isChecked()
        assert not options.commission_checks["daily_material"].isChecked()
        assert options.commission_combo.count() == 7
        assert options.commission_combo.currentData() == "无惧之战砧"
        assert saved and saved[-1].commission_target == "无惧之战砧"
        assert saved[-1].daily_tasks == ["ap_commission_daily"]
        assert options.commission_difficulty.count() == 7
        assert options.commission_difficulty.currentData() == 6
        assert saved[-1].commission_difficulty == 6
        assert "委托每日（首领挑战 · 无惧之战砧 · 难度 VI）" in options.summary_labels()

        def boss_item(stage):
            for row in range(options.boss_list.count()):
                item = options.boss_list.item(row)
                if item.data(Qt.ItemDataRole.UserRole) == stage:
                    return item
            raise AssertionError(stage)

        assert not options.boss_editor.isHidden()
        assert options.commission_combo_row.isHidden()
        assert options._boss_order() == ["无惧之战砧"]
        assert saved[-1].commission_boss_order == ["无惧之战砧"]
        assert "委托每日（首领挑战 · 无惧之战砧 · 难度 VI）" in options.summary_labels()
        # 勾选多个首领并按上移 / 下移调整顺序，目标与顺序第一项同步。
        boss_item("凋零的挽歌").setCheckState(Qt.CheckState.Checked)
        boss_item("温和的雷鸣").setCheckState(Qt.CheckState.Checked)
        assert options._boss_order() == ["无惧之战砧", "凋零的挽歌", "温和的雷鸣"]
        assert saved[-1].commission_boss_order == ["无惧之战砧", "凋零的挽歌", "温和的雷鸣"]
        assert saved[-1].commission_target == "无惧之战砧"
        assert (
            "委托每日（首领挑战 · 无惧之战砧→凋零的挽歌→温和的雷鸣（轮换） · 难度 VI）"
            in options.summary_labels()
        )
        options.boss_list.setCurrentRow(options.boss_list.row(boss_item("凋零的挽歌")))
        options._move_boss(-1)
        assert options._boss_order() == ["凋零的挽歌", "无惧之战砧", "温和的雷鸣"]
        assert saved[-1].commission_target == "凋零的挽歌"
        assert boss_item("凋零的挽歌").text() == "1. 凋零的挽歌"
        assert boss_item("无惧之战砧").text() == "2. 无惧之战砧"
        assert boss_item("温和的雷鸣").text() == "3. 温和的雷鸣"
        # 进度显示读取轮换进度文件：今日已打与下一次起点。
        boss_rotation.record_clear(
            ["凋零的挽歌", "无惧之战砧", "温和的雷鸣"], "凋零的挽歌", path=state_path
        )
        options.refresh_boss_progress()
        assert "今日已打：凋零的挽歌 ×1" in options.boss_progress.text()
        assert "下次从 无惧之战砧 开始" in options.boss_progress.text()
        # 至少保留一个勾选的首领关卡；取消最后一个时自动恢复。
        boss_item("温和的雷鸣").setCheckState(Qt.CheckState.Unchecked)
        boss_item("无惧之战砧").setCheckState(Qt.CheckState.Unchecked)
        assert options._boss_order() == ["凋零的挽歌"]
        boss_item("凋零的挽歌").setCheckState(Qt.CheckState.Unchecked)
        assert options._boss_order() == ["凋零的挽歌"]
        assert saved[-1].commission_boss_order == ["凋零的挽歌"]
        boss_item("无惧之战砧").setCheckState(Qt.CheckState.Checked)
        assert options._boss_order() == ["凋零的挽歌", "无惧之战砧"]
        # 取消全部分类后不执行委托每日，附加任务仍作为独立任务运行。
        options.commission_checks["daily_boss"].setChecked(False)
        assert "ap_commission_daily" not in options.selected_tasks()
        assert saved[-1].daily_tasks == []
        assert options.commission_detail.isHidden()
        assert saved[-1].commission_boss_order == ["凋零的挽歌", "无惧之战砧"]
        assert page.daily.selected_keys() == [
            "ap_weekly_wange",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        options.commission_checks["daily_material"].setChecked(True)
        assert "ap_commission_daily" in options.selected_tasks()
        assert options.commission_combo.currentData() == "银光闪闪"
        assert page.daily.selected_keys() == [
            "ap_weekly_wange",
            "ap_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        assert options.commission_difficulty.currentData() == 6
        assert options.commission_difficulty.count() == 7
        # 武备获取只有 I～V 五档：已选 VI 时保留并按 V 执行，可改选 I～V。
        options.commission_checks["daily_equipment"].setChecked(True)
        assert options.commission_checks["daily_equipment"].isChecked()
        assert options.commission_combo.currentData() == "苍雷之卫"
        assert [
            options.commission_difficulty.itemData(index)
            for index in range(options.commission_difficulty.count())
        ] == [0, 1, 2, 3, 4, 5, 6]
        assert options.commission_difficulty.currentData() == 6
        assert "武备获取只有 I～V" in options.commission_difficulty.itemText(6)
        assert "委托每日（武备获取 · 苍雷之卫 · 难度 VI（按 V））" in options.summary_labels()
        assert saved[-1].commission_difficulty == 6
        options.commission_difficulty.setCurrentIndex(options.commission_difficulty.findData(5))
        assert saved[-1].commission_difficulty == 5
        assert "委托每日（武备获取 · 苍雷之卫 · 难度 V）" in options.summary_labels()
        # 活动委托不显示难度条，也不改写已保存的难度。
        options.commission_checks["event"].setChecked(True)
        assert options.commission_checks["event"].isChecked()
        assert not options.commission_checks["daily_equipment"].isChecked()
        assert options.commission_difficulty_box.isHidden()
        assert options.commission_combo.currentData() == "祖灵战歌"
        assert saved[-1].commission_difficulty == 5
        assert options.selected_tasks()[0] == "ap_weekly_wange"
        assert "ap_commission_daily" in options.selected_tasks()
        options.commission_checks["daily_material"].setChecked(True)
        assert not options.commission_difficulty_box.isHidden()
        assert options.commission_combo.currentData() == "银光闪闪"
        assert options.commission_difficulty.currentData() == 5
        # 家园每日页（参照 ok-ap）：五个分段、默认制作/出售清单与自动保存。
        home_page = page.home
        assert [home_page.tabs.tabText(i) for i in range(5)] == [
            "1  买种子",
            "2  调整耕作小屋",
            "3  家园订单",
            "4  制作",
            "5  出售",
        ]
        assert len(home_page.seed_limits) == 12 and home_page.seed_limits["金麦种子"].value() == 1000
        assert len(home_page.crop_ratios) == 12 and home_page.crop_ratios["金麦"].value() == 9
        assert [key for key, _spin in home_page._craft_rows] == [-18202002, -18203602]
        assert home_page._sale_items == list(DEFAULT_SALE_ITEMS)
        assert home_page.order_refresh_row.isHidden()
        assert not hasattr(home_page, "timed_collect_sell")
        assert not hasattr(home_page, "sell_lead_spin")
        home_page.auto_buy_seeds.setChecked(True)
        home_page.seed_limits["红茄种子"].setValue(40)
        assert saved[-1].home_auto_buy_seeds is True and saved[-1].home_seed_limits["红茄种子"] == 40
        home_page.home_orders_check.setChecked(True)
        home_page.order_submit_normal.setChecked(True)
        assert not home_page.order_refresh_row.isHidden()
        assert saved[-1].home_orders is True and saved[-1].order_submit_normal is True
        home_page.order_refresh_insufficient.setChecked(True)
        assert saved[-1].order_refresh_insufficient is True
        home_page.sell_increased_only.setChecked(False)
        assert saved[-1].home_sell_increased_only is False
        home_page.sell_increased_only.setChecked(True)
        # 制作/出售清单：搜索选中后添加、预留份数、上移/删除。
        picker = home_page.craft_picker
        candidates = picker.items()
        pick_index = next(i for i, item in enumerate(candidates) if "暖洋洋炖菜" in item.label and "低" in item.label)
        picker.combo.setCurrentIndex(pick_index)
        assert picker.selected_key() == candidates[pick_index].key
        assert home_page.craft_add_button.isEnabled()
        home_page.craft_add_button.click()
        added_key = candidates[pick_index].key
        assert saved[-1].home_craft_items[str(added_key)] == 0
        assert [key for key, _spin in home_page._craft_rows] == [-18202002, -18203602, added_key]
        home_page._craft_rows[0][1].setValue(5)
        assert saved[-1].home_craft_items["-18202002"] == 5
        home_page._move_craft(2, -1)
        assert [key for key, _spin in home_page._craft_rows] == [-18202002, added_key, -18203602]
        home_page._remove_craft(1)
        assert [key for key, _spin in home_page._craft_rows] == [-18202002, -18203602]
        assert str(added_key) not in saved[-1].home_craft_items
        sale_picker = home_page.sale_picker
        sale_candidates = sale_picker.items()
        sale_index = next(i for i, item in enumerate(sale_candidates) if item.key == 9004501)
        sale_picker.combo.setCurrentIndex(sale_index)
        home_page.sale_add_button.click()
        assert saved[-1].home_sale_items[-1] == "9004501"
        sale_pos = home_page._sale_items.index(9004501)
        home_page._move_sale(sale_pos, -1)
        assert saved[-1].home_sale_items[sale_pos - 1] == "9004501"
        home_page._remove_sale(sale_pos - 1)
        assert "9004501" not in saved[-1].home_sale_items
        home_page.reset_ratios_button.click()
        assert saved[-1].home_crop_ratios == DEFAULT_HOME_CROP_RATIOS
        home_page._run_production()
        assert home_page.selected_keys() == ["ap_home_production"]
        home_page._run_home_daily()
        assert home_page.selected_keys() == ["ap_home_daily"]
        # 运行台状态映射：往厄残影先收尾，委托每日与附加任务依次推进，危机讨伐最后，单个任务「已完成」不会提前结束整个流程。
        page.daily.set_running(True)
        page.daily.set_status("蓝色星原-往厄残影")
        assert page.daily._step_states.get("ap_weekly_wange") == "running"
        page.daily.set_status("已完成")
        assert page.daily._step_states.get("ap_weekly_wange") == "done"
        assert page.daily._flow_finished is False
        page.daily.set_status("委托每日")
        assert page.daily._step_states.get("ap_commission_daily") == "running"
        page.daily.set_status("已完成")
        assert page.daily._step_states.get("ap_commission_daily") == "done"
        assert page.daily._flow_finished is False
        page.daily.set_status("家园每日")
        assert page.daily._step_states.get("ap_home_daily") == "running"
        page.daily.set_status("已完成")
        page.daily.set_status("每日收菜")
        page.daily.set_status("已完成")
        page.daily.set_status("制作出售")
        assert page.daily._step_states.get("ap_home_production") == "running"
        page.daily.set_status("已完成")
        page.daily.set_status("蓝色星原-危机讨伐")
        assert page.daily._step_states.get("ap_weekly_crisis") == "running"
        page.daily.set_status("已完成")
        page.daily.set_running(False)
        page.daily.set_status("已完成")
        assert page.daily._step_states.get("monthly") == "skipped"
        assert all(
            state == "done" for key, state in page.daily._step_states.items()
            if key != "monthly"
        )
        page.daily.append_log("测试日志")
        assert "测试日志" in page.daily.log_view.toPlainText()
        page.home.set_running(True)
        page.home.set_running(False)
        # 杂项页：仅战斗模块的自动战斗配置（不运行任务），选项与上游 AutoCombatTask 一致。
        assert page.misc.game_key == "ap"
        auto_options = page.misc.auto_combat_settings
        assert not auto_options.dodge_check.isChecked()
        assert not auto_options.parry_check.isChecked()
        assert auto_options.timer_check.isChecked()
        assert auto_options.sample_hz_spin.value() == 60
        assert auto_options.red_threshold_spin.value() == 100
        assert auto_options.bar_fill_spin.value() == 55
        assert auto_options.exit_red_spin.value() == 70
        assert auto_options.exit_bar_fill_spin.value() == 55
        assert auto_options.sample_hz_spin.minimum() == 1 and auto_options.sample_hz_spin.maximum() == 120
        assert auto_options.red_threshold_spin.minimum() == 50 and auto_options.red_threshold_spin.maximum() == 200
        assert auto_options.bar_fill_spin.minimum() == 10 and auto_options.bar_fill_spin.maximum() == 100
        assert auto_options.exit_red_spin.minimum() == 30 and auto_options.exit_red_spin.maximum() == 200
        assert auto_options.exit_bar_fill_spin.minimum() == 30 and auto_options.exit_bar_fill_spin.maximum() == 100
        assert auto_options.dodge_key_edit.text() == "lshift"
        assert auto_options.parry_key_edit.text() == "mouse_right"
        auto_options.dodge_check.setChecked(True)
        assert saved[-1].auto_combat_dodge is True
        auto_options.parry_check.setChecked(True)
        assert saved[-1].auto_combat_parry is True
        auto_options.timer_check.setChecked(False)
        assert saved[-1].auto_combat_detect_timer is False
        auto_options.sample_hz_spin.setValue(90)
        auto_options.red_threshold_spin.setValue(120)
        auto_options.bar_fill_spin.setValue(70)
        auto_options.exit_red_spin.setValue(80)
        auto_options.exit_bar_fill_spin.setValue(65)
        assert saved[-1].auto_combat_sample_hz == 90
        assert saved[-1].auto_combat_red_threshold == 120
        assert saved[-1].auto_combat_bar_fill == 70
        assert saved[-1].auto_combat_exit_red_threshold == 80
        assert saved[-1].auto_combat_exit_bar_fill == 65
        auto_options.dodge_key_edit.setText("space")
        assert saved[-1].auto_combat_dodge_key == "space"
        auto_options.parry_key_edit.setText("   ")
        assert saved[-1].auto_combat_parry_key == "mouse_right"
    finally:
        ap_daily_ui.load_settings = original_load
        ap_daily_ui.save_settings = original_save
        ap_weekly_ui.load_settings = original_weekly_load
        ap_weekly_ui.save_settings = original_weekly_save
        ap_home_ui.load_settings = original_home_load
        ap_home_ui.save_settings = original_home_save
        ap_misc_ui.load_settings = original_misc_load
        ap_misc_ui.save_settings = original_misc_save
        boss_rotation.STORE_PATH = original_store
        page.deleteLater()
        app.processEvents()
        temp_dir.cleanup()


def check_ap_module_specs() -> None:
    from garden_pilot.modules import REGISTRY
    from garden_pilot.modules.ap import AP_DAILY_KEYS, AP_TASKS
    from garden_pilot.task_spec import TaskSpec

    module = REGISTRY.get("ap")
    assert [spec.key for spec in AP_TASKS] == [
        "ap_daily",
        "ap_home_daily",
        "ap_commission_daily",
        "ap_claim_daily",
        "ap_home_production",
        "ap_shiny_treasure",
        "ap_weekly_wange",
        "ap_weekly_crisis",
    ]
    from garden_pilot.modules.ap import AP_DAILY_KEYS

    weekly_specs = [spec for spec in AP_TASKS if spec.key in ("ap_weekly_wange", "ap_weekly_crisis")]
    assert [spec.key for spec in weekly_specs] == ["ap_weekly_wange", "ap_weekly_crisis"]
    assert all(
        spec.weekly and spec.weekly_day is None and spec.group == "每日任务"
        and spec.key in AP_DAILY_KEYS
        for spec in weekly_specs
    )
    assert module.daily_entry() == "ap_daily"
    assert module.daily_label() == "蓝色星原每日"
    assert module.daily_group_keys() == AP_DAILY_KEYS
    # 往厄残影（每日目标，排最前）与危机讨伐（附加任务，排最后）随每日入口展开，不单独进入计划模块；
    # 自动战斗只是战斗模块配置，不是任务。
    assert "ap_weekly_wange" not in [key for key, _name, _desc in module.schedule_modules()]
    assert "ap_weekly_crisis" not in [key for key, _name, _desc in module.schedule_modules()]
    assert "ap_auto_combat" not in [spec.key for spec in AP_TASKS]
    # 每日入口按配置展开：往厄残影最前，随后委托每日与附加任务（与异环一致），危机讨伐排最后。
    from garden_pilot.ap import settings as ap_settings_module
    from garden_pilot.ap.settings import ApSettings

    original_loader = ap_settings_module.load_settings
    ap_settings_module.load_settings = lambda **kwargs: ApSettings(
        extra_tasks=["ap_home_daily", "ap_home_production"]
    )
    try:
        assert module.daily_actions() == [
            "ap_weekly_wange",
            "ap_daily",
            "ap_home_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        assert module.daily_expansion("ap_daily") == [
            "ap_weekly_wange",
            "ap_home_daily",
            "ap_home_production",
            "ap_weekly_crisis",
        ]
        assert module.daily_expansion("ap_home_daily") == []
        ap_settings_module.load_settings = lambda **kwargs: ApSettings(extra_tasks=[])
        assert module.daily_expansion("ap_daily") == ["ap_weekly_wange", "ap_weekly_crisis"]
        ap_settings_module.load_settings = lambda **kwargs: ApSettings(
            extra_tasks=[], weekly_wange_in_daily=False, weekly_crisis_in_daily=False
        )
        assert module.daily_expansion("ap_daily") == []
    finally:
        ap_settings_module.load_settings = original_loader
    # 没有游戏窗口时允许自动拉起并进入主界面。
    assert module.launchable_without_window is True
    launcher = module.launch_executor(None, ["ap_daily"])
    assert launcher is not None and launcher.game_key == "ap"
    assert launcher.task_keys == ["ap_daily"]
    assert "正在检查蓝色星原" in launcher.start_status
    assert any("正在检查蓝色星原" in notice for notice in launcher.launch_notices)
    assert module.launch_checks_existing_window is True
    assert module.hoists_daily_label() and module.collapses_daily_labels()
    assert module.task_class("ap_daily") is not None
    assert module.task_class("ap_home_production") is not None
    assert module.task_class("ap_shiny_treasure") is not None
    assert module.task_class("ap_home_order") is None
    # 测试页：AP 声明「往厄残影解锁难度」一次性测试项。
    ap_tests = {spec.key: spec for spec in module.test_specs()}
    assert set(ap_tests) == {"ap_weekly_wange_unlock"}
    unlock_spec = ap_tests["ap_weekly_wange_unlock"]
    assert unlock_spec.game == "ap" and unlock_spec.task_key == "ap_weekly_wange_unlock"
    assert unlock_spec.runner == "garden_pilot.test_center:run_ap_engine_test"
    assert "不消耗体力" in unlock_spec.resource
    from garden_pilot.test_center import all_test_specs

    assert "ap_weekly_wange_unlock" in {spec.key for spec in all_test_specs()}
    assert all(isinstance(spec, TaskSpec) and spec.game == "ap" for spec in AP_TASKS)
    from garden_pilot.modules.base import RunContext

    ctx = RunContext(game=module.profile, capture=None, input=None)
    task = module.build_task("ap_daily", ctx)
    assert task.key == "ap_daily" and task.name == "蓝色星原每日"
    assert task.requires_ocr is False
    home_task = module.build_task("ap_home_daily", ctx)
    assert home_task.key == "ap_home_daily" and home_task.name == "家园每日"
    class _FakeWindow:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def start(self, *_args) -> None:
            self.calls.append("start")

        def stop(self, *_args) -> None:
            self.calls.append("stop")

        def snapshot(self, *_args) -> None:
            self.calls.append("snapshot")

    host = _FakeWindow()
    page = module.build_page(host)
    assert page is not None and page.primary_board is page.daily
    page.primary_board.run_requested.emit(page.primary_board)
    assert host.calls == ["start"]
    assert [button.text() for button in page.tab_buttons] == ["日常任务", "周常任务", "家园", "杂项"]
    assert len(page.panels) == 3
    assert module.board_for_keys(page, ["ap_home_daily"]) in page.panels
    assert module.board_for_keys(page, ["ap_daily"]) is page.panels[0]
    # 单独运行周常任务时显示周常任务页；随每日流程（与附加任务一起）运行时显示每日页。
    assert module.board_for_keys(page, ["ap_weekly_wange"]) is page.panels[1]
    assert module.board_for_keys(page, ["ap_weekly_crisis"]) is page.panels[1]
    assert module.board_for_keys(page, ["ap_daily", "ap_home_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["ap_weekly_wange", "ap_home_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["ap_home_production"]) is page.panels[2]
    assert module.board_for_keys(page, ["ap_home_daily"]) is page.panels[2]
    assert module.board_for_keys(page, ["ap_shiny_treasure"]) is page.panels[2]
    # 快捷键：停在每日页启动每日任务；停在杂项配置页只提示、不启动任务。
    hotkey_events: list[str] = []

    class _HotkeyWindow:
        def _current_board(self):
            return page.current_board

        def _hotkey_start_board(self, board) -> None:
            hotkey_events.append("start:" + ("daily" if board is page.daily else "other"))

        def append_log(self, message: str, *_args) -> None:
            hotkey_events.append(message)

    hotkey_host = _HotkeyWindow()
    page.show_tab(0)
    module.start_hotkey(hotkey_host, page)
    assert hotkey_events == ["start:daily"], hotkey_events
    hotkey_events.clear()
    page.show_tab(page.stack.indexOf(page.misc))
    assert page.current_board is None
    module.start_hotkey(hotkey_host, page)
    assert len(hotkey_events) == 1 and "杂项页仅用于自动战斗配置" in hotkey_events[0], hotkey_events
    _qt_app().processEvents()
    page.deleteLater()


def check_ap_launcher_resolution() -> None:
    from garden_pilot import game_paths

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "AzurPromilia"
        game = root / "AzurPromilia_Game" / "AzurPromilia.exe"
        game.parent.mkdir(parents=True)
        game.write_bytes(b"MZ")
        launcher = root / "1.0.1.1" / "launcher.exe"
        launcher.parent.mkdir(parents=True)
        launcher.write_bytes(b"MZ")
        assert game_paths._resolve_ap(root) == str(game)
        assert game_paths._resolve_ap(launcher) == str(game)
        assert game_paths._resolve_ap(game) == str(game)
        empty = Path(folder) / "empty"
        empty.mkdir()
        assert game_paths._resolve_ap(empty) is None
    # 自动发现不应抛异常；找到时必须是存在的文件。
    found = game_paths.find_ap_game_exe()
    assert found is None or Path(found).is_file()


def check_ap_find_one_api() -> None:
    """FrameworkOverrideMixin.find_one 必须与 gpcore 的 FindFeature.find_one 签名兼容。"""
    import cv2
    import numpy as np
    from garden_pilot.ap import engine_config
    from garden_pilot.ap.assets import ASSETS_DIR

    engine_config.prepare_paths()
    from gpcore.feature.FeatureSet import FeatureSet
    from gpcore.task.task import BaseTask
    from garden_pilot.ap.engine.core.base_mixin.framework_override_mixin import FrameworkOverrideMixin

    template_path = ASSETS_DIR / "templates" / "login_setting_1920x1080_1825_466.png"
    template = cv2.imread(str(template_path), cv2.IMREAD_COLOR)
    assert template is not None
    frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    x, y = 1825, 466
    th, tw = template.shape[:2]
    frame[y:y + th, x:x + tw] = template

    features = FeatureSet(
        debug=False,
        coco_json=str(ASSETS_DIR / "__no_coco__.json"),
        default_horizontal_variance=0.002,
        default_vertical_variance=0.002,
        default_threshold=0.8,
        template_folder=str(ASSETS_DIR / "templates"),
    )

    class _Method:
        width, height = 1920, 1080

    class _DeviceManager:
        supported_ratio = None

    class _Executor:
        def __init__(self) -> None:
            self.feature_set = features
            self.frame = None
            self.method = _Method()
            self.device_manager = _DeviceManager()
            self.scene = None

        def reset_scene(self, check_enabled=True):
            return None

    class _Task(FrameworkOverrideMixin, BaseTask):
        def get_feature_by_resolution(self, base_name):
            return base_name

    task = _Task(executor=_Executor(), app=None)
    hit = task.find_one("login_setting", frame=frame, threshold=0.8)
    assert hit is not None and abs(hit.x - x) <= 2 and abs(hit.y - y) <= 2
    # x/y/width/height 区域参数应折算成搜索框而不是直接透传给 gpcore。
    hit_region = task.find_one("login_setting", frame=frame, x=0.9, y=0.4, to_x=1.0, to_y=1.0, threshold=0.8)
    assert hit_region is not None
    missed = task.find_one("login_setting", frame=frame, x=0.0, y=0.0, to_x=0.1, to_y=0.1, threshold=0.8)
    assert missed is None


def check_ap_home_claim_only_and_background() -> None:
    from garden_pilot.ap import engine_config

    engine_config.prepare_paths()
    from garden_pilot.ap.engine.home.reading import ratio_candidates
    from garden_pilot.ap.engine.interaction.game_interaction import GameInteraction

    assert ratio_candidates("0/60") == [("0", 60)]
    # OCR 把斜杠读成 1 时仍应能给出可核对的候选读法。
    assert any(
        current.isdecimal() and int(current) < total == 60
        for current, total in ratio_candidates("0160")
    )
    assert ratio_candidates("O/6O") == [("0", 60)]
    assert ratio_candidates("0/0") == []

    # 家园订单看板：卡片右上角刷新按钮坐标固定；看板计数、普通订单刷新与交单回执。
    import numpy as np
    from unittest.mock import Mock, patch

    import garden_pilot.ap.engine.home.orders.board as board_mod
    from garden_pilot.ap.engine.home.planner import Order, plan_items
    from garden_pilot.ap.engine.image.home_order_board import Card as OrderCard

    refresh_card = OrderCard(793, 810, 3, False)
    assert abs(refresh_card.refresh_button[0] * 1920 - 889) < 1
    assert abs(refresh_card.refresh_button[1] * 1080 - 708) < 1
    assert plan_items([Order(1200019, 60)], {}, extra=False).missing

    class _FakeOrderBoardTask:
        def __init__(self):
            self.logs = []
            self.clicks = []
            self.scrolls = []

        def ui_ensure(self, page):
            return True

        def loop(self, timeout, yield_frame=True, raise_if_time_out=False):
            frame = np.zeros((1080, 1920, 3), np.uint8)
            for _ in range(3):
                yield frame

        def active_time(self):
            return 10.0

        def scroll_relative(self, *args, **kwargs):
            self.scrolls.append(args)

        def click(self, *args, **kwargs):
            self.clicks.append((args, kwargs))
            return True

        def sleep(self, seconds):
            return None

        def log_info(self, message):
            self.logs.append(message)

        def _ui_page_appear_in_frame(self, page, frame):
            return True

    fake_task = _FakeOrderBoardTask()
    ready = OrderCard(793, 323, 1, True)
    board = board_mod.OrderBoard(fake_task)
    with patch.object(board_mod, "recognize", return_value=["3/6"]):
        assert board._count(np.zeros((1080, 1920, 3), np.uint8)) == 3
    with patch.object(board_mod, "recognize", return_value=["7/6"]):
        assert board._count(np.zeros((1080, 1920, 3), np.uint8)) is None
    with patch.object(board_mod, "recognize", side_effect=[["6"], ["总刷新次数:6"]]):
        assert board._refresh_count(np.zeros((1080, 1920, 3), np.uint8)) == 6
    # 剩余订单数没有减少时只点击一次并报错；数量减少后立即确认。
    with patch.object(board_mod, "board_row", return_value=[ready]):
        board = board_mod.OrderBoard(fake_task)
        board._count = Mock(side_effect=[3, 3, 3])
        try:
            board._submit(ready, 3, None)
            raise AssertionError("剩余订单数没变不能算成功")
        except board_mod.HomeReadError:
            pass
        assert len(fake_task.clicks) == 1
        board._count = Mock(side_effect=[3, 2])
        assert board._submit(ready, 3, None)[0]
        assert len(fake_task.clicks) == 2
    # 普通订单缺料时先刷新同一张卡，刷成可提交或次数用完后继续扫描。
    board = board_mod.OrderBoard(fake_task)
    board._read_count = Mock(return_value=1)
    board._row = Mock(return_value=(np.zeros((1080, 1920, 3), np.uint8), [ready]))
    board._refresh_until_ready = Mock(return_value=False)
    board._submit = Mock(return_value=(False, None))
    result = board.scan(ordinary=True, refresh_ordinary=True)
    board._refresh_until_ready.assert_called_once_with(ready, 1)
    board._submit.assert_not_called()
    assert result.submitted == 0
    board._refresh_until_ready = Mock(return_value=True)
    board._submit = Mock(return_value=(True, None))
    submitted = []
    result = board.scan(ordinary=True, refresh_ordinary=True, on_submit=submitted.append)
    assert result.submitted == 1 and submitted == [1]
    # 家园每日不再进入孵化界面。
    home_daily = (
        Path(__file__).resolve().parent
        / "engine"
        / "tasks"
        / "onetime"
        / "home_daily_task.py"
    )
    source = home_daily.read_text(encoding="utf-8")
    assert "HomeHatchTask" not in source and "HomeIncubateTask" not in source
    # 鼠标默认走后台：同异环 NTEInteraction.click 的流程，点击前把系统光标移到落点，结束后恢复原位。
    assert GameInteraction.background_mouse is True
    import threading

    import win32con

    import garden_pilot.ap.engine.interaction.game_interaction as gi
    from gpcore.device.interaction_methods import post_message

    cursor = [(5, 5)]
    events = []

    class _Window:
        hwnd = 0x1234
        top_hwnd = 0
        hwnds = ()
        _identity = (1, 2)

        def get_top_window_cords(self, x, y):
            return x, y

    interaction = GameInteraction.__new__(GameInteraction)
    interaction.hwnd_window = _Window()
    interaction._held_buttons = {}
    interaction._restore_position = None
    interaction._dynamic_target_hwnd = 0
    interaction.input_lock = threading.RLock()
    interaction.try_activate = lambda force=False: None
    interaction.post = lambda message, wParam, lParam, hwnd=None: events.append(("post", message, lParam))
    def set_cursor(point):
        cursor[0] = tuple(point)
        events.append(("cursor", tuple(point)))

    with (patch.object(post_message, "window_owner",
                       side_effect=lambda hwnd: _Window._identity if hwnd == _Window.hwnd else None),
          patch.object(gi.win32api, "GetCursorPos", side_effect=lambda: cursor[0]),
          patch.object(gi.win32api, "SetCursorPos", side_effect=set_cursor),
          patch.object(gi.win32gui, "ClientToScreen", side_effect=lambda hwnd, p: (100 + p[0], 200 + p[1])),
          patch.object(gi.win32gui, "ScreenToClient", side_effect=lambda hwnd, p: (p[0] - 100, p[1] - 200))):
        interaction._move_cursor_to(30, 40)
        assert events[-1] == ("cursor", (130, 240)) and cursor[0] == (130, 240)
        assert interaction._restore_position == (5, 5)
        interaction._restore_cursor()
        assert cursor[0] == (5, 5) and interaction._restore_position is None
        # keep_cursor=True 时不保存、不恢复光标。
        interaction._move_cursor_to(30, 40, keep_cursor=True)
        assert cursor[0] == (130, 240) and interaction._restore_position is None
        interaction._restore_cursor()
        assert cursor[0] == (130, 240)
        # 默认必须走「先移动、再点击」：纯窗口消息在蓝色星原点不动活动列表。
        assert GameInteraction.use_cursor_placement is True
        cursor[0] = (5, 5)
        interaction._restore_position = None
        events.clear()
        interaction.click(30, 40, down_time=0.005)
        assert events[0] == ("cursor", (130, 240)), events
        posts = [event for event in events if event[0] == "post"]
        assert [event[1] for event in posts] == [
            win32con.WM_MOUSEMOVE,
            win32con.WM_LBUTTONDOWN,
            win32con.WM_LBUTTONUP,
        ], posts
        assert len({event[2] for event in posts}) == 1, posts
        assert events[-1] == ("cursor", (5, 5)), events
        assert [event[0] for event in events].count("cursor") == 2, events
        # 按住/松开（战斗长按攻击）同样移动光标并投递同一坐标的消息。
        events.clear()
        interaction.mouse_down(30, 40)
        interaction.mouse_up()
        assert events[0] == ("cursor", (130, 240)), events
        posts = [event for event in events if event[0] == "post"]
        assert [event[1] for event in posts] == [
            win32con.WM_MOUSEMOVE,
            win32con.WM_LBUTTONDOWN,
            win32con.WM_LBUTTONUP,
        ], posts
        assert events[-1] == ("cursor", (5, 5)), events
        # 纯窗口消息分支仍保留在开关后面作对照。
        interaction.use_cursor_placement = False
        cursor[0] = (5, 5)
        interaction._restore_position = None
        events.clear()
        interaction.click(30, 40, down_time=0.005)
        assert [event[0] for event in events] == ["post"] * 3, events
        assert [event[1] for event in events] == [
            win32con.WM_MOUSEMOVE,
            win32con.WM_LBUTTONDOWN,
            win32con.WM_LBUTTONUP,
        ], events
        assert len({event[2] for event in events}) == 1, events


def check_ap_update_prompt() -> None:
    """启动阶段识别「需要更新游戏资源」提示：确认按钮模板 + 正文 OCR 双重核对。"""
    import cv2
    import numpy as np

    from garden_pilot.ap import launcher

    template = launcher._template(launcher.CONFIRM_TEMPLATE)
    assert template is not None
    frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    x, y = 1161, 659
    th, tw = template.shape[:2]
    frame[y:y + th, x:x + tw] = template

    class _FakeOcr:
        def __init__(self, texts):
            self._texts = texts

        def texts(self, _image):
            return list(self._texts)

    prompt = launcher.find_resource_update_prompt(
        frame, _FakeOcr(["需要更新516.00M的游戏资源"])
    )
    assert prompt is not None
    assert abs(prompt[0] - (x + tw / 2)) <= 1 and abs(prompt[1] - (y + th / 2)) <= 1
    assert prompt[2] == "需要更新516.00M的游戏资源"
    # 只有确认按钮、正文不是更新提示时绝不点击。
    assert launcher.find_resource_update_prompt(frame, _FakeOcr(["确定要退出游戏吗？"])) is None
    # 没有确认按钮时即使正文像更新提示也不触发。
    blank = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    assert launcher.find_resource_update_prompt(blank, _FakeOcr(["需要更新516.00M的游戏资源"])) is None
    assert launcher.is_resource_update_text("检测到更新内容，游戏即将重启")
    assert launcher.is_resource_update_text("检测到游戏更新，请重启游戏完成更新")
    assert not launcher.is_resource_update_text("领取成功")
    # 更新提示的确认按钮模板与真实素材一致。
    assert cv2.imread(str(launcher.CONFIRM_TEMPLATE)) is not None


def check_ap_launch_update_flow() -> None:
    """启动流程：冷启动遇到资源更新提示会确认并继续等到主界面；已运行的非主界面窗口仍跳过启动。"""
    import threading

    import numpy as np

    import garden_pilot.ocr as ocr_mod
    from garden_pilot.ap import launcher

    confirm = launcher._template(launcher.CONFIRM_TEMPLATE)
    main = launcher._template(launcher.MAIN_TEMPLATE)
    assert confirm is not None and main is not None
    update_frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    x, y = 1161, 659
    th, tw = confirm.shape[:2]
    update_frame[y:y + th, x:x + tw] = confirm
    main_frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
    mh, mw = main.shape[:2]
    assert 1842 + mw <= 1920 and 32 + mh <= 1080
    main_frame[32:32 + mh, 1842:1842 + mw] = main

    class _FakeCapture:
        def __init__(self, frames):
            self.frames = list(frames)

        def grab(self):
            if len(self.frames) > 1:
                return self.frames.pop(0)
            return self.frames[0]

        def close(self):
            return None

    class _FakeWindow:
        hwnd = 1
        title = "AzurPromilia"

        def client_rect(self):
            return (1920, 1080)

    class _FakeOcr:
        def __init__(self, *args, **kwargs):
            pass

        def texts(self, _image):
            return ["需要更新516.00M的游戏资源"]

    clicks = []

    class _FakeInput:
        def __init__(self, hwnd, client_rect, use_foreground=False):
            pass

        def click_norm(self, x_ratio, y_ratio, down_time=0.2, after_sleep=0.0):
            clicks.append((x_ratio, y_ratio))

    names = (
        "find_game_window",
        "create_capture",
        "GameInput",
        "_focus_window",
        "find_ap_game_exe",
        "_start_game",
        "EXISTING_WINDOW_GRACE_SECONDS",
        "MAIN_FALLBACK_AFTER_SECONDS",
        "DIAG_SNAPSHOT_AFTER_SECONDS",
    )
    saved = {name: getattr(launcher, name) for name in names}
    old_ocr = ocr_mod.TextRecognizer
    window = _FakeWindow()
    try:
        ocr_mod.TextRecognizer = _FakeOcr
        launcher.GameInput = _FakeInput
        launcher._focus_window = lambda _window: True
        launcher.find_ap_game_exe = lambda: "AzurPromilia.exe"
        launcher._start_game = lambda _exe, _log: True
        capture = _FakeCapture([update_frame, update_frame, main_frame])
        launcher.create_capture = lambda _w, screen=None, prefer_wgc=True: (capture, "fake")
        calls = {"count": 0}

        def find_cold(game):
            calls["count"] += 1
            return None if calls["count"] == 1 else window

        launcher.find_game_window = find_cold
        logs = []
        ok = launcher.launch_ap(logs.append, threading.Event(), timeout=5.0)
        assert ok is True, logs
        assert any("检测到蓝色星原游戏更新提示：需要更新516.00M的游戏资源" in m for m in logs), logs
        assert any("已点击「确定」" in m for m in logs), logs
        assert clicks, logs
        assert abs(clicks[0][0] - (x + tw / 2) / 1920) < 0.005
        assert abs(clicks[0][1] - (y + th / 2) / 1080) < 0.005

        # 游戏已在运行但停在未识别的其它界面时，短暂观察后仍按原逻辑跳过启动。
        launcher.find_game_window = lambda _game: window
        launcher.create_capture = lambda _w, screen=None, prefer_wgc=True: (
            _FakeCapture([np.full((1080, 1920, 3), 40, dtype=np.uint8)]),
            "fake",
        )
        launcher.EXISTING_WINDOW_GRACE_SECONDS = 0.05
        logs = []
        ok = launcher.launch_ap(logs.append, threading.Event(), timeout=5.0)
        assert ok is True, logs
        assert any("跳过启动" in m for m in logs), logs

        # 点过「开始旅程」后 WGC 画面迟迟认不出主界面时，用 PrintWindow 画面兜底识别。
        login = launcher._template(launcher.LOGIN_TEMPLATE)
        assert login is not None
        lh, lw = login.shape[:2]
        assert 1825 + lw <= 1920 and 466 + lh <= 1080
        title_frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
        title_frame[466:466 + lh, 1825:1825 + lw] = login
        launcher.EXISTING_WINDOW_GRACE_SECONDS = 8.0
        launcher.MAIN_FALLBACK_AFTER_SECONDS = 0.05
        launcher.create_capture = lambda _w, screen=None, prefer_wgc=True: (
            (_FakeCapture([title_frame]), "fake-wgc")
            if prefer_wgc
            else (_FakeCapture([main_frame]), "fake-window")
        )
        launcher.find_game_window = lambda _game: window
        logs = []
        ok = launcher.launch_ap(logs.append, threading.Event(), timeout=5.0)
        assert ok is True, logs
        assert any("已点击「开始旅程」" in m for m in logs), logs
        assert any("已进入主界面" in m for m in logs), logs
    finally:
        for name, value in saved.items():
            setattr(launcher, name, value)
        ocr_mod.TextRecognizer = old_ocr


def check_ap() -> None:
    check_ap_assets()
    check_ap_settings()
    check_ap_engine()
    check_ap_find_one_api()
    check_ap_page()
    check_ap_module_specs()
    check_ap_launcher_resolution()
    check_ap_home_claim_only_and_background()
    check_ap_update_prompt()
    check_ap_launch_update_flow()
    print("蓝色星原（AP）离线自检通过")


def run() -> None:
    from ..selftest_kit import isolated_daily_progress

    with isolated_daily_progress():
        check_ap()
