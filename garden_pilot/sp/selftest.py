"""白银之城（SP）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..selftest_kit import qt_app as _qt_app


def check_sp_assets() -> None:
    from garden_pilot.sp.assets import ASSETS_DIR, ENGINE_SOURCE_DIR, I18N_DIR, LICENSES_DIR, sp_assets_ready

    assert sp_assets_ready()
    assert (ENGINE_SOURCE_DIR / "tasks" / "DailyUnifiedTask.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "ActivityTask.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "HotelTask.py").is_file()
    assert (ENGINE_SOURCE_DIR / "tasks" / "WeeklyReviewTask.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "coffee.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "hotel.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "weekly_review_runner.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "menu_rewards.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "training_run.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "garden_weekly_review.py").is_file()
    assert (ENGINE_SOURCE_DIR / "monthly_card.py").is_file()
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "mode_prompt.py").is_file()
    assert (I18N_DIR / "zh_CN" / "LC_MESSAGES" / "gardenpilot.mo").is_file()
    assert (LICENSES_DIR / "LICENSE").is_file()
    assert (LICENSES_DIR / "THIRD_PARTY.md").is_file()
    assert (ASSETS_DIR / "features.json").is_file()
    assert len(list((ASSETS_DIR / "templates").glob("*.png"))) >= 300
    assert (ASSETS_DIR / "chars").is_dir()


def check_sp_settings() -> None:
    from garden_pilot.sp.settings import (
        CORE_TASK_KEYS,
        DAILY_TASK_KEYS,
        EXTRA_TASK_KEYS,
        TRAINING_CATEGORIES,
        TRAINING_DUNGEONS,
        TRAINING_OFF,
        TRAINING_TARGETS,
        WEEKLY_REVIEW_DUNGEONS,
        SpSettings,
        daily_actions,
        load_settings,
        save_settings,
        training_dungeon_valid,
        training_selected,
        weekly_review_configured,
        weekly_review_due,
    )

    # 每日主任务 = 体力刷本：重案回顾（每周 3 次）→ 历练（培养目标/分类副本）；其余模块是每日任务后运行的附加任务。
    assert CORE_TASK_KEYS == ("sp_weekly_review", "sp_training")
    assert EXTRA_TASK_KEYS == ("sp_estate", "sp_mail", "sp_roam", "sp_detective")
    assert DAILY_TASK_KEYS == (
        "sp_weekly_review",
        "sp_training",
        "sp_estate",
        "sp_mail",
        "sp_roam",
        "sp_detective",
    )
    assert TRAINING_CATEGORIES == ("日常筹备", "潜质探索", "行装整顿", "手法积累")
    assert TRAINING_TARGETS == (TRAINING_OFF, *TRAINING_CATEGORIES)
    assert "重案回顾" not in TRAINING_DUNGEONS
    assert WEEKLY_REVIEW_DUNGEONS == ("永恒与瞬息", "告别与焚毁")
    defaults = SpSettings()
    assert defaults.daily_tasks == ["sp_weekly_review"]
    assert defaults.extra_tasks == ["sp_estate", "sp_mail", "sp_roam"]
    assert defaults.training_target == TRAINING_OFF
    assert defaults.training_by_goal is False and defaults.training_goal_only is True
    assert defaults.weekly_review_enabled is True
    assert defaults.weekly_review_dungeon == "永恒与瞬息"
    assert defaults.weekly_review_timeout == 600
    assert defaults.schema_version == 2
    # 重案回顾旧字段（消耗方式/两个周本次数/阶段）与已移除的用户配置项都不再存在。
    for removed in (
        "weekly_review_mode",
        "weekly_review_eternal",
        "weekly_review_farewell",
        "weekly_review_stage",
        "training_allow_stamina",
        "training_multiplier",
        "training_max_runs",
        "training_budget",
        "training_reserve",
        "coffee_claims",
        "coffee_next_stage",
        "coffee_current_last",
        "coffee_last_extra",
    ):
        assert not hasattr(defaults, removed), removed
    assert defaults.combat_hold_attack is True and defaults.combat_parry is False
    assert defaults.combat_dodge is True
    assert defaults.coffee_timeout == 1800
    # 每日免费奖励默认开启；旅馆与重案回顾默认配置。
    assert defaults.claim_reputation is True and defaults.claim_achievement is True
    assert (defaults.hotel_level, defaults.hotel_difficulty, defaults.hotel_policy_mode) == (
        "辉煌岁月", "最低", "生存优先")
    assert defaults.hotel_mode == "off"
    assert defaults.hotel_run_count == 1 and defaults.hotel_claim_reward is False
    assert defaults.hotel_timeout == 1800 and defaults.hotel_rewards == {}
    assert not hasattr(defaults, "hotel_weekly") and not hasattr(defaults, "hotel_reward_mult")
    assert not training_dungeon_valid(defaults)
    assert "日常筹备" in TRAINING_DUNGEONS and len(TRAINING_DUNGEONS["日常筹备"]) == 3
    # 「配置了要打重案回顾」= 勾了重案回顾 或 勾了培养目标。
    assert weekly_review_configured(defaults) is True
    assert weekly_review_configured(SpSettings(weekly_review_enabled=False)) is False
    assert weekly_review_configured(SpSettings(weekly_review_enabled=False, training_by_goal=True)) is True
    assert training_selected(SpSettings()) is False
    assert training_selected(SpSettings(training_by_goal=True)) is True
    assert training_selected(SpSettings(training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"})) is True
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sp.json"
        assert load_settings(path) == defaults
        custom = SpSettings(
            daily_tasks=["sp_estate", "sp_training", "unknown"],
            extra_tasks=["sp_roam", "sp_training", "sp_home", "sp_estate"],
            training_target="日常筹备",
            training_dungeons={"日常筹备": "实战锻炼", "潜质探索": "不存在"},
            training_by_goal=True,
            training_goal_only=False,
            weekly_review_enabled=True,
            weekly_review_dungeon="告别与焚毁",
            combat_parry=True,
            combat_dodge=False,
            coffee_timeout=20,
            hotel_rewards={
                "辉煌岁月": "荒岛生存记,莫戈街惨案",
                "窃语与秘辛": "不存在,变虫记",
                "摩登时代": "杀死汝爱,杀死汝爱",
            },
        )
        save_settings(custom, path)
        loaded = load_settings(path)
        assert loaded.hotel_rewards == {"辉煌岁月": "荒岛生存记,莫戈街惨案"}
        assert loaded.daily_tasks == ["sp_weekly_review", "sp_training"]
        assert loaded.extra_tasks == ["sp_estate", "sp_roam"]
        assert loaded.training_goal_only is False  # 新版配置（schema_version=2）保留用户选择
        assert loaded.weekly_review_dungeon == "告别与焚毁"
        assert loaded.training_target == "日常筹备"
        assert loaded.training_dungeons == {"日常筹备": "实战锻炼"}
        assert loaded.training_by_goal is True
        assert loaded.coffee_timeout == 30
        assert loaded.combat_parry is True and loaded.combat_dodge is False
        # 新增/非法选项回落默认、整数按范围截断。
        path.write_text(
            '{"schema_version": 2, "hotel_mode": " Daily ", "hotel_level": "不存在", "hotel_difficulty": "最高", '
            '"hotel_run_count": 500, "hotel_timeout": 5, "hotel_claim_reward": true, '
            '"hotel_reward_mult": "双倍领取", "weekly_review_dungeon": "不存在", '
            '"weekly_review_timeout": 9999}',
            encoding="utf-8",
        )
        extra = load_settings(path)
        assert extra.hotel_level == "辉煌岁月" and extra.hotel_difficulty == "最高"
        assert extra.hotel_run_count == 99 and extra.hotel_timeout == 60
        assert extra.hotel_claim_reward is True and extra.hotel_mode == "daily"
        assert not hasattr(extra, "hotel_reward_mult")
        assert extra.weekly_review_dungeon == "永恒与瞬息"
        assert extra.weekly_review_timeout == 3600
        assert extra.weekly_review_enabled is True
        # 旅馆三档开关的旧配置迁移：旧 hotel_weekly=true → hotel_mode="weekly"；非法值回落关闭。
        path.write_text('{"schema_version": 2, "hotel_weekly": true, "hotel_claim_reward": true}', encoding="utf-8")
        assert load_settings(path).hotel_mode == "weekly"
        path.write_text('{"schema_version": 2, "hotel_weekly": false}', encoding="utf-8")
        assert load_settings(path).hotel_mode == "off"
        path.write_text('{"schema_version": 2, "hotel_mode": "???"}', encoding="utf-8")
        assert load_settings(path).hotel_mode == "off"
        # 旧版配置迁移：旧的消耗方式/次数/阶段弃用；「仅显示当前危情等级所需材料」旧值不沿用、按默认打开；
        # 旧的「重案回顾」历练分类副本带到重案回顾副本下拉。
        path.write_text(
            '{"daily_tasks": ["sp_training"], "training_target": "手法积累", '
            '"training_dungeons": {"手法积累": "凶手的执意", "重案回顾": "永恒与瞬息"}, '
            '"training_by_goal": false, "training_goal_only": false, '
            '"weekly_review_mode": "全部消耗", "weekly_review_eternal": 0, '
            '"weekly_review_farewell": 0, "weekly_review_stage": "三阶", "weekly_review_timeout": 900}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.training_goal_only is True
        assert legacy.weekly_review_enabled is True
        assert legacy.weekly_review_dungeon == "永恒与瞬息"
        assert legacy.weekly_review_timeout == 900
        assert legacy.training_target == "手法积累"
        assert legacy.training_dungeons == {"手法积累": "凶手的执意"}
        assert legacy.daily_tasks == ["sp_weekly_review", "sp_training"]
        assert legacy.schema_version == 2
        # 旧版把「重案回顾」当历练分类：迁移为不刷 + 重案回顾；旧周本次数只填了告别与焚毁时沿用该副本。
        path.write_text(
            '{"daily_tasks": ["sp_training"], "training_target": "重案回顾", '
            '"training_dungeons": {"重案回顾": "永恒与瞬息"}, '
            '"weekly_review_mode": "次数消耗", "weekly_review_eternal": 0, "weekly_review_farewell": 2}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.training_target == "不刷"
        assert legacy.weekly_review_dungeon == "告别与焚毁"
        assert legacy.daily_tasks == ["sp_weekly_review"]
        # 旧版只有一个 daily_tasks：非主任务拆到 extra_tasks。
        path.write_text(
            '{"daily_tasks": ["sp_estate", "sp_mail", "sp_training"], '
            '"training_allow_stamina": true, "training_multiplier": "双倍（60精力）", "coffee_claims": 3}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.extra_tasks == ["sp_estate", "sp_mail"]
        assert legacy.combat_dodge is True and legacy.coffee_timeout == 1800
        assert legacy.training_by_goal is False and legacy.training_goal_only is True
        assert legacy.daily_tasks == ["sp_weekly_review"]
        # 旧配置未选历练时只有附加任务（重案回顾默认开启）。
        path.write_text('{"daily_tasks": ["sp_estate"]}', encoding="utf-8")
        legacy = load_settings(path)
        assert legacy.extra_tasks == ["sp_estate"] and legacy.daily_tasks == ["sp_weekly_review"]
        path.write_text("not json", encoding="utf-8")
        assert load_settings(path) == defaults
    # daily_actions：重案回顾（本周未完成）→ 历练 → 附加任务 → 免费奖励 → 到期咖啡/旅馆。
    import types

    import garden_pilot.weekly as weekly_module

    original_due, original_done = weekly_module.weekly_due, weekly_module.weekly_done
    original_state = sys.modules.get("garden_pilot.sp.hotel_state")
    base = SpSettings(
        extra_tasks=["sp_mail"],
        claim_reputation=False,
        claim_achievement=False,
        training_target="日常筹备",
        training_dungeons={"日常筹备": "实战锻炼"},
    )
    try:
        weekly_module.weekly_due = lambda key, moment=None: key in ("sp_coffee", "sp_hotel")
        weekly_module.weekly_done = lambda key, moment=None: False
        assert daily_actions(base) == ["sp_weekly_review", "sp_daily", "sp_mail", "sp_coffee"]
        # 本周重案回顾已完成：每日跳过。
        weekly_module.weekly_done = lambda key, moment=None: key == "sp_weekly_review"
        assert daily_actions(base) == ["sp_daily", "sp_mail", "sp_coffee"]
        assert weekly_review_due(base) is False and weekly_review_configured(base) is True
        # 只勾培养目标（没勾重案回顾、没选分类）：培养目标仍参与，重案回顾照常先检查。
        goal_only = SpSettings(
            extra_tasks=[], claim_reputation=False, claim_achievement=False,
            weekly_review_enabled=False, training_by_goal=True,
        )
        weekly_module.weekly_done = lambda key, moment=None: False
        assert daily_actions(goal_only) == ["sp_weekly_review", "sp_daily", "sp_coffee"]
        # 都没勾：只剩到期的咖啡工坊。
        empty = SpSettings(
            extra_tasks=[], claim_reputation=False, claim_achievement=False,
            weekly_review_enabled=False,
        )
        weekly_module.weekly_due = lambda key, moment=None: False
        assert daily_actions(empty) == []
        # 旅馆接管日（hotel_state.hotel_takes_over 为真）：主任务槽只有旅馆，不排重案回顾/历练。
        weekly_module.weekly_due = lambda key, moment=None: key in ("sp_coffee", "sp_hotel")
        fake_state = types.ModuleType("garden_pilot.sp.hotel_state")
        fake_state.hotel_takes_over = lambda settings, moment=None: True
        sys.modules["garden_pilot.sp.hotel_state"] = fake_state
        try:
            assert daily_actions(base) == ["sp_hotel", "sp_mail", "sp_coffee"]
            fake_state.hotel_takes_over = lambda settings, moment=None: False
            assert daily_actions(base) == ["sp_weekly_review", "sp_daily", "sp_mail", "sp_coffee"]
        finally:
            if original_state is None:
                sys.modules.pop("garden_pilot.sp.hotel_state", None)
            else:
                sys.modules["garden_pilot.sp.hotel_state"] = original_state
    finally:
        weekly_module.weekly_due, weekly_module.weekly_done = original_due, original_done
    # 旅馆周状态（临时日志目录）：进度、达标日、重案回顾日与接管判定。
    from datetime import datetime as _datetime

    import garden_pilot.sp.hotel_state as hotel_state

    assert hotel_state.parse_progress_text("2700/3000") == 2700
    assert hotel_state.parse_progress_text("3000/3000") == 3000
    assert hotel_state.parse_progress_text(None) is None
    assert hotel_state.parse_progress_text("1200/2000") is None
    old_log_dir = hotel_state.LOG_DIR
    with tempfile.TemporaryDirectory() as folder:
        hotel_state.LOG_DIR = Path(folder)
        try:
            monday = _datetime(2026, 12, 28, 10, 0)
            assert hotel_state.state_path(monday).name == "weekly_hotel_2026-12-28.json"
            fresh = hotel_state.load_hotel_week_state(monday)
            assert fresh["week"] == "2026-12-28" and fresh["progress"] is None
            assert fresh["reached_on"] is None and fresh["review_day"] is None and fresh["source"] == "hotel"
            weekly_settings = SpSettings(hotel_mode="weekly")
            daily_settings = SpSettings(hotel_mode="daily")
            assert hotel_state.hotel_takes_over(weekly_settings, monday) is True
            assert hotel_state.hotel_takes_over(daily_settings, monday) is True
            assert hotel_state.hotel_takes_over(SpSettings(hotel_mode="off"), monday) is False
            assert hotel_state.hotel_takes_over(SpSettings(), monday) is False  # 默认关闭
            weekly_module.weekly_done = lambda key, moment=None: False
            # 未达标：只记录进度，不写达标日。
            assert hotel_state.record_result(
                progress=2700, weekly_status="已领取", settings=weekly_settings, moment=monday) is False
            state = hotel_state.load_hotel_week_state(monday)
            assert state["progress"] == 2700 and state["reached_on"] is None and state["review_day"] is None
            # 进度 3000 但每周报酬未确认领完：仍不算达标。
            assert hotel_state.record_result(
                progress=3000, weekly_status="没认出可领的奖励", settings=weekly_settings, moment=monday) is False
            assert hotel_state.load_hotel_week_state(monday)["reached_on"] is None
            # 进度 3000 且领完每周报酬：写达标日与次日重案回顾日（默认勾了重案回顾）。
            tuesday = _datetime(2026, 12, 29, 20, 0)
            assert hotel_state.record_result(
                progress=3000, weekly_status="无红点", settings=weekly_settings, moment=tuesday) is True
            state = hotel_state.load_hotel_week_state(tuesday)
            assert state["reached_on"] == "2026-12-29" and state["review_day"] == "2026-12-30"
            assert state["progress"] == 3000 and state["updated_at"]
            # 达标当天保留旅馆步骤，次日才切换到重案回顾。
            assert hotel_state.hotel_takes_over(weekly_settings, tuesday) is True
            assert hotel_state.hotel_takes_over(daily_settings, tuesday) is True
            wednesday = _datetime(2026, 12, 30, 9, 0)
            assert hotel_state.hotel_takes_over(weekly_settings, wednesday) is False
            assert hotel_state.hotel_takes_over(daily_settings, wednesday) is False
            assert hotel_state.hotel_review_day(daily_settings, wednesday) == "2026-12-30"
            weekly_module.weekly_done = lambda key, moment=None: key == "sp_weekly_review"
            assert hotel_state.hotel_takes_over(daily_settings, wednesday) is True
            weekly_module.weekly_done = lambda key, moment=None: False
            # 未配置重案回顾：达标次日仍接管旅馆。
            no_review = SpSettings(hotel_mode="daily", weekly_review_enabled=False, training_by_goal=False)
            assert hotel_state.hotel_review_day(no_review, wednesday) is None
            assert hotel_state.hotel_takes_over(no_review, wednesday) is True
            # 周一 05:00 换周：新的一周状态全新，重新接管。
            next_monday = _datetime(2027, 1, 4, 10, 0)
            assert hotel_state.load_hotel_week_state(next_monday)["reached_on"] is None
            assert hotel_state.hotel_takes_over(weekly_settings, next_monday) is True
            assert hotel_state.hotel_takes_over(daily_settings, next_monday) is True
        finally:
            hotel_state.LOG_DIR = old_log_dir
            weekly_module.weekly_done = original_done
    with tempfile.TemporaryDirectory() as folder:
        hotel_state.LOG_DIR = Path(folder)
        try:
            weekly_module.weekly_done = lambda key, moment=None: False
            # 周日达标：不设重案回顾日（次日周一重案回顾同步刷新），当天日常模式仍接管。
            sunday = _datetime(2027, 1, 3, 15, 0)
            assert hotel_state.record_result(
                progress=3000, weekly_status="已领取", settings=SpSettings(hotel_mode="weekly"), moment=sunday) is True
            state = hotel_state.load_hotel_week_state(sunday)
            assert state["reached_on"] == "2027-01-03" and state["review_day"] is None
            assert hotel_state.hotel_takes_over(SpSettings(hotel_mode="daily"), sunday) is True
            assert hotel_state.hotel_review_day(SpSettings(hotel_mode="daily"), sunday) is None
        finally:
            hotel_state.LOG_DIR = old_log_dir
            weekly_module.weekly_done = original_done


def check_sp_runtime_mapping() -> None:
    import json

    from garden_pilot.sp import runtime
    from garden_pilot.sp.settings import (
        COFFEE_AUTO_CLAIMS,
        TRAINING_CATEGORIES,
        WEEKLY_REVIEW_DUNGEONS,
        WEEKLY_REVIEW_MAX_COUNT,
        WEEKLY_REVIEW_STAGE,
        SpSettings,
        training_selected,
    )

    settings = SpSettings(
        daily_tasks=["sp_training"],
        extra_tasks=["sp_estate", "sp_mail", "sp_roam"],
        training_target="日常筹备",
        training_dungeons={"日常筹备": "实战锻炼"},
        combat_parry=True,
        combat_dodge=False,
    )
    assert runtime.training_ready(settings)
    # 每日主任务只启用历练（体力刷本）；其余模块作为附加任务各自独立运行。
    config = runtime.daily_unified_config(settings, "daily")
    for key in ("城市地产", "邮件", "声望奖励", "成就奖励", "城中漫游/足迹", "侦探行令",
                "每日送礼", "希尔伯特旅馆", "咖啡工坊", "红藤秘弈", "自动悬赏", "自动重案回顾"):
        assert config[key] is False, key
    assert config["历练目标"] == "日常筹备"
    assert config["日常筹备"] == "实战锻炼"
    # 历练 = 全部消耗（自动倍率：余额≥60 双倍、30–59 单倍、不足 30 停），逐场按实读余额核验；
    # 不使用体力药、不设预留。
    assert config["自动历练"] is True
    assert config["历练精力消耗"] == "全部消耗"
    assert json.loads(config["_历练全部消耗清单"]) == [{"target": "实战锻炼"}]
    assert json.loads(config["_历练次数消耗清单"]) == []
    assert config["允许消耗精力领奖"] is True
    assert config["体力药上限（每次运行，0不用）"] == 0
    assert config["预留精力（0不预留）"] == 0
    assert config["跨任务共享预算"] is False
    assert config["右键格挡（时缓中央化解提示）"] is True
    assert config["Shift 闪避（时缓中央闪避提示）"] is False
    assert config["左键长按普攻"] is True
    assert config["按培养目标选副本"] is False
    assert config["仅显示当前危情等级所需材料"] is True  # 新默认打开
    goal_settings = SpSettings(
        daily_tasks=["sp_training"],
        extra_tasks=["sp_estate"],
        training_target="日常筹备",
        training_dungeons={"日常筹备": "实战锻炼"},
        training_by_goal=True,
        training_goal_only=True,
    )
    assert runtime.training_ready(goal_settings)
    goal_config = runtime.daily_unified_config(goal_settings, "daily")
    assert goal_config["历练目标"] == "日常筹备" and goal_config["日常筹备"] == "实战锻炼"
    assert goal_config["按培养目标选副本"] is True
    assert goal_config["仅显示当前危情等级所需材料"] is True
    assert runtime.daily_unified_config(SpSettings(), "daily")["按培养目标选副本"] is False
    assert runtime.daily_unified_config(SpSettings(), "daily")["仅显示当前危情等级所需材料"] is True
    assert config["保存执行报告"] is False
    assert runtime.daily_unified_config(SpSettings(), "daily")["Shift 闪避（时缓中央闪避提示）"] is True
    default_core = runtime.daily_unified_config(SpSettings(), "daily")
    assert default_core["自动历练"] is False
    assert default_core["允许消耗精力领奖"] is False
    # 只勾培养目标、没选分类与副本：仍算历练就绪；空清单表示不回退。
    goal_only = SpSettings(
        daily_tasks=["sp_training"], extra_tasks=["sp_estate"],
        training_by_goal=True, training_target="不刷",
    )
    assert training_selected(goal_only) is True and runtime.training_ready(goal_only) is True
    goal_only_config = runtime.daily_unified_config(goal_only, "daily")
    assert goal_only_config["自动历练"] is True
    assert goal_only_config["按培养目标选副本"] is True
    assert goal_only_config["历练目标"] == "日常筹备"
    assert goal_only_config["日常筹备"] == "请选择副本"
    assert json.loads(goal_only_config["_历练全部消耗清单"]) == []
    # 未选好副本且未勾培养目标时不启用历练，也不会顺带启用其他模块。
    no_dungeon = SpSettings(
        daily_tasks=["sp_training"],
        extra_tasks=["sp_estate"],
        training_target="日常筹备",
        training_dungeons={},
    )
    assert not runtime.training_ready(no_dungeon)
    config = runtime.daily_unified_config(no_dungeon, "daily")
    assert config["自动历练"] is False and config["允许消耗精力领奖"] is False
    assert config["城市地产"] is False and config["邮件"] is False
    assert config["城中漫游/足迹"] is False and config["侦探行令"] is False
    # 单模块（附加任务）模式：仅启用对应模块。
    module_config = runtime.daily_unified_config(settings, "module:estate")
    assert module_config["城市地产"] is True
    assert module_config["邮件"] is False and module_config["城中漫游/足迹"] is False
    assert module_config["自动历练"] is False
    mail_config = runtime.daily_unified_config(settings, "module:mail")
    assert mail_config["邮件"] is True and mail_config["城市地产"] is False
    assert mail_config["自动历练"] is False
    roam_config = runtime.daily_unified_config(settings, "module:roam")
    assert roam_config["城中漫游/足迹"] is True and roam_config["邮件"] is False
    detective_config = runtime.daily_unified_config(settings, "module:detective")
    assert detective_config["侦探行令"] is True and detective_config["自动历练"] is False
    reputation_config = runtime.daily_unified_config(settings, "module:reputation")
    assert reputation_config["声望奖励"] is True and reputation_config["成就奖励"] is False
    assert reputation_config["邮件"] is False and reputation_config["自动历练"] is False
    achievement_config = runtime.daily_unified_config(settings, "module:achievement")
    assert achievement_config["成就奖励"] is True and achievement_config["声望奖励"] is False
    train_config = runtime.daily_unified_config(settings, "module:training")
    assert train_config["历练目标"] == "日常筹备"
    assert train_config["允许消耗精力领奖"] is True
    assert train_config["城市地产"] is False and train_config["邮件"] is False
    assert train_config["测试模式（不消耗精力）"] is False
    test_config = runtime.daily_unified_config(settings, "daily", test_mode=True)
    assert test_config["测试模式（不消耗精力）"] is True
    # 旅馆达标后补跑历练：入场下限（剩 0~59 不进入战斗）。
    assert runtime.TRAINING_MIN_ENTRY_KEY == "最低入场精力（0不用）"
    assert "最低入场精力（0不用）" not in runtime.daily_unified_config(settings, "daily")
    reached_run = runtime.daily_unified_config(settings, "daily", min_entry_energy=60)
    assert reached_run["最低入场精力（0不用）"] == 60
    from garden_pilot.sp import engine_config

    engine_config.prepare_paths()
    from garden_pilot.sp.engine.daily_flow.modules import training_run

    assert training_run.MIN_ENTRY == runtime.TRAINING_MIN_ENTRY_KEY
    assert training_run.minimum_entry(__import__("types").SimpleNamespace(config={})) == 0
    assert training_run.minimum_entry(__import__("types").SimpleNamespace(config={training_run.MIN_ENTRY: 60})) == 60
    # 咖啡工坊：自动领取哨兵（按当前关实际标价核验，直到不足单笔消耗）。
    coffee = runtime.coffee_config(SpSettings())
    assert coffee["领取次数"] == COFFEE_AUTO_CLAIMS == "自动（剩余行程≥单笔消耗）"
    assert coffee["领取次数"] != 0
    assert coffee["通关后进入下一关"] is False
    assert coffee["当前关为末关"] is False and coffee["末关额外次数"] == 0
    assert coffee["总超时（秒）"] == 1800
    assert coffee["Exit After Task"] is False
    coffee_test = runtime.coffee_config(SpSettings(), test_mode=True)
    assert coffee_test["领取次数"] == 0 and coffee_test["当前关为末关"] is True
    assert coffee_test["通关后进入下一关"] is False
    # 希尔伯特旅馆（三档模式：关闭 / 周常 / 周常+日常）。
    hotel_settings = SpSettings(
        hotel_level="窃语与秘辛", hotel_difficulty="最高-X", hotel_difficulty_offset=2,
        hotel_policy_mode="输出优先",
        hotel_run_count=3, hotel_claim_reward=True,
        hotel_four_floor=True, hotel_auto_roster=True, hotel_auto_register=False,
        hotel_lineup="灰姑娘,小红帽", hotel_perks=False, hotel_free=False, hotel_timeout=2400,
        hotel_mode="off",
        hotel_rewards={"窃语与秘辛": "变虫记,少年的烦恼"},
    )
    hotel = runtime.hotel_config(hotel_settings)
    assert hotel["旅馆层级"] == "窃语与秘辛" and hotel["旅馆难度"] == "最高-X"
    assert hotel["X（降低档数）"] == 2
    assert json.loads(hotel["选择通关奖励"]) == {"窃语与秘辛": ["变虫记", "少年的烦恼"]}
    assert runtime.hotel_config(SpSettings())["选择通关奖励"] == ""
    # 旅馆选项必须与内置引擎的可选值一致（避免写入引擎不认识的值）。
    from garden_pilot.sp import engine_config

    engine_config.prepare_paths()
    from garden_pilot.sp.engine.daily_flow.modules import hotel_difficulty, hotel_policy, hotel_special
    from garden_pilot.sp.settings import (
        HOTEL_DIFFICULTIES, HOTEL_LEVELS, HOTEL_MODE_LABELS, HOTEL_MODES, HOTEL_POLICIES,
        HOTEL_REWARD_CHARACTERS, HOTEL_REWARD_CHOICES,
    )
    from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

    assert tuple(HOTEL_LEVELS) == hotel_difficulty.LEVELS
    assert set(HOTEL_DIFFICULTIES) <= set(hotel_difficulty.OPTIONS)
    from garden_pilot.sp.engine.daily_flow.modules import hotel_reward_pick

    assert {level: tuple(names) for level, names in HOTEL_REWARD_CHOICES.items()} == hotel_reward_pick.LEVEL_REWARDS
    assert {level: len(names) for level, names in HOTEL_REWARD_CHARACTERS.items()} == {"辉煌岁月": 7, "窃语与秘辛": 7, "摩登时代": 7}
    assert hotel_reward_pick.slot_index("辉煌岁月", "III") is None
    assert hotel_reward_pick.slot_index("辉煌岁月", "IV") == 4
    assert hotel_reward_pick.slot_index("辉煌岁月", "V") == 3
    assert hotel_reward_pick.slot_index("窃语与秘辛", "II") is None
    assert hotel_reward_pick.slot_index("窃语与秘辛", "III") == 4
    assert hotel_reward_pick.slot_index("摩登时代", "IV") == 3
    assert hotel_reward_pick.parse_picks(hotel["选择通关奖励"]) == {"窃语与秘辛": ("变虫记", "少年的烦恼")}
    assert tuple(HOTEL_POLICIES) == hotel_policy.OPTIONS
    assert tuple(HOTEL_MODES) == ("off", "weekly", "daily")
    assert HOTEL_MODE_LABELS == {"off": "关闭", "weekly": "周常", "daily": "周常+日常"}
    assert WEEKLY_REVIEW_STAGE == weekly_review_runner.STAGE == "最高已解锁"
    from garden_pilot.sp.engine.daily_flow.modules.training_catalog import GROUPS
    from garden_pilot.sp.settings import TRAINING_DUNGEONS

    assert TRAINING_CATEGORIES == tuple(k for k in GROUPS if k != "重案回顾")
    assert {k: tuple(v) for k, v in TRAINING_DUNGEONS.items()} == {
        k: tuple(v) for k, v in GROUPS.items() if k != "重案回顾"}
    assert hotel["旅馆选牌策略"] == "输出优先" and hotel["刷取次数"] == 3
    assert hotel["自动领取宝箱奖励"] is True and "领奖倍率" not in hotel
    assert hotel["四层速刷"] is True and hotel["旅馆自动选人"] is True
    assert hotel["选人后自动登记"] is False and hotel["旅馆目标阵容"] == "灰姑娘,小红帽"
    assert hotel["自动点会员特权"] is False and hotel["领取旅馆免费奖励"] is False
    assert hotel["总超时（秒）"] == 2400 and hotel["Exit After Task"] is False
    assert hotel["接管策略"] == "关闭" and hotel["完成后返回大世界"] is False
    assert hotel["每周报酬目标"] == 3000 and hotel["本周已达标"] is False
    # 自动按实时精力选择住宿激励倍率：≥120 双倍 120、60~119 单倍 60、<60 放弃。
    from garden_pilot.sp.engine.daily_flow.modules import hotel_reward

    assert hotel_reward.AUTO_MULT == "自动（按实时精力）"
    assert hotel_reward.MIN_COST == 60
    assert hotel_reward.choose_multiple(240) == "双倍领取"
    assert hotel_reward.choose_multiple(120) == "双倍领取"
    assert hotel_reward.choose_multiple(119) == "单倍领取"
    assert hotel_reward.choose_multiple(60) == "单倍领取"
    assert hotel_reward.choose_multiple(59) is None
    # 12/12 首领房：「进度」被大字「首领战斗」盖住，只剩裸 12/12 也要认出来。
    from garden_pilot.sp.engine.daily_flow.modules import hotel_door

    assert hotel_door.parse_progress(("进关领战斗", "12/12", "1060", "辉煌岁月层级难度IV")) == (12, 12)
    assert hotel_door.parse_progress(("进度", "5/12", "辉煌岁月层级难度IV")) == (5, 12)
    assert hotel_door.parse_progress(("进度", "3/8", "辉煌岁月层级难度IV")) == (3, 8)
    assert hotel_door.parse_progress(("10/10", "辉煌岁月层级难度IV")) is None  # 战斗计数不是房号
    assert hotel_door.parse_progress(("12/12", "1060")) is None  # 没有层级 HUD 不算
    assert hotel_door._counter_text("进领占12/12") == (12, 12)
    assert hotel_door._counter_text("进度5/12") == (5, 12)
    assert hotel_door._counter_text("12/12") == (12, 12)
    assert hotel_door._counter_text("进度3/8") == (3, 8)
    assert hotel_door._counter_text("10/10") is None
    # 旅馆每周状态与接管模式：周常 / 周常+日常配置固定完整 1 轮、自动领奖、关闭四层速刷、回大世界。
    import garden_pilot.sp.hotel_state as hotel_state

    old_log_dir = hotel_state.LOG_DIR
    with tempfile.TemporaryDirectory() as folder:
        hotel_state.LOG_DIR = Path(folder)
        try:
            for mode, policy in (("weekly", "周常"), ("daily", "周常+日常")):
                guide = runtime.hotel_config(SpSettings(
                    hotel_mode=mode, hotel_run_count=5, hotel_claim_reward=False,
                    hotel_four_floor=True, hotel_free=False, hotel_timeout=2400,
                ))
                assert guide["接管策略"] == policy
                assert guide["刷取次数"] == 1 and guide["自动领取宝箱奖励"] is False
                assert guide["领取旅馆免费奖励"] is False and guide["四层速刷"] is False
                assert guide["完成后返回大世界"] is True and guide["本周已达标"] is False
                assert guide["总超时（秒）"] == 2400 and "领奖倍率" not in guide
                # 接管模式下两项领奖设置解除锁定，按勾选值原样传递。
                chosen = runtime.hotel_config(SpSettings(
                    hotel_mode=mode, hotel_claim_reward=True, hotel_free=True))
                assert chosen["自动领取宝箱奖励"] is True and chosen["领取旅馆免费奖励"] is True
            hotel_state.record_result(
                progress=3000, weekly_status="已领取", settings=SpSettings(hotel_mode="weekly"))
            assert runtime.hotel_config(SpSettings(hotel_mode="daily"))["本周已达标"] is True
        finally:
            hotel_state.LOG_DIR = old_log_dir
    # 重案回顾（每周）：每周最多 3 次、一次只打一种本；阶段固定最高已解锁。
    assert WEEKLY_REVIEW_MAX_COUNT == 3 and WEEKLY_REVIEW_DUNGEONS == ("永恒与瞬息", "告别与焚毁")
    review_settings = SpSettings(
        weekly_review_dungeon="告别与焚毁", weekly_review_timeout=900,
        training_by_goal=True, training_goal_only=True,
        combat_parry=True, combat_dodge=False,
    )
    review = runtime.weekly_review_config(review_settings)
    assert review["重案回顾精力消耗"] == "次数消耗"
    assert review["永恒与瞬息次数"] == 0 and review["告别与焚毁次数"] == 3
    assert review["重案回顾阶段"] == "最高已解锁"
    assert review["保存执行报告"] is False and review["重案回顾自动一键装配"] is False
    assert review["总超时（秒）"] == 900 and review["Exit After Task"] is False
    assert review["按培养目标选副本"] is True and review["仅显示当前危情等级所需材料"] is True
    assert review["右键格挡（时缓中央化解提示）"] is True
    assert review["Shift 闪避（时缓中央闪避提示）"] is False
    default_review = runtime.weekly_review_config(SpSettings())
    assert default_review["永恒与瞬息次数"] == 3 and default_review["告别与焚毁次数"] == 0
    assert default_review["重案回顾阶段"] == "最高已解锁"
    assert default_review["按培养目标选副本"] is False
    # 重案回顾结果口径：进度文本作步骤证据；待核验不算完成。
    from garden_pilot.sp.runtime import _weekly_review_outcome

    done = _weekly_review_outcome({
        "ok": True,
        "info": {"任务结果": "一键日常 · 完成 · 动作 3 / 已核验 3 · 返回主界面 是",
                 "重案回顾本周完成": "是",
                 "重案回顾进度": "重案回顾（每周）· 告别与焚毁：本周次数已打完（本次核验领取 3 场）"},
    })
    assert done["ok"] is True and done["info"]["重案回顾本周完成"] == "是"
    assert done["info"]["任务结果"].startswith("重案回顾（每周）· 告别与焚毁")
    assert done["info"]["已安全返回"] is True and done["info"]["待核验"] is False
    partial = _weekly_review_outcome({
        "ok": True,
        "info": {"任务结果": "一键日常 · 完成 · 动作 1 / 已核验 1 · 返回主界面 是",
                 "重案回顾本周完成": "否",
                 "重案回顾进度": "重案回顾（每周）· 永恒与瞬息：本次核验领取 1 场，本周尚未打完"},
    })
    assert partial["ok"] is True and partial["info"]["重案回顾本周完成"] == "否"
    assert partial["info"]["待核验"] is False
    uncertain = _weekly_review_outcome({
        "ok": True,
        "info": {"任务结果": "一键日常 · 结果待核验 · 动作 1 / 已核验 0 · 返回主界面 否",
                 "结论": "一键日常 · 重案回顾（每周）｜已提交待核验：没有核验结果｜建议：先核对",
                 "重案回顾本周完成": "是",
                 "结果 · 重案回顾（每周）": "待核验（结果不明）：没有核验结果"},
    })
    assert uncertain["ok"] is False and uncertain["info"]["重案回顾本周完成"] == "否"
    assert uncertain["info"]["待核验"] is True
    # 旅馆结果口径：周状态写入、达标/兜底后补跑历练、硬兜底关闭白银之城客户端。
    from garden_pilot.sp.runtime import _hotel_outcome

    import garden_pilot.sp.hotel_state as hotel_state

    old_log_dir = hotel_state.LOG_DIR
    closed_games = []
    original_close = runtime._close_sp_game
    with tempfile.TemporaryDirectory() as folder:
        hotel_state.LOG_DIR = Path(folder)
        try:
            training_settings = SpSettings(
                hotel_mode="weekly", training_target="日常筹备",
                training_dungeons={"日常筹备": "实战锻炼"},
            )
            done = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜已结束：旅馆已完成，无。住宿激励已领取 2 次。已退回大世界。",
                         "旅馆功绩进度": "2700/3000", "旅馆每周报酬": "已领取"},
            }, training_settings, lambda _m: None)
            assert done["ok"] is True and done["info"]["已安全返回"] is True
            assert done["info"]["旅馆达标"] == "否" and "旅馆需补跑历练" not in done["info"]
            assert hotel_state.load_hotel_week_state()["progress"] == 2700
            # 周常达标日：写达标日，并标记补跑普通历练（入场下限 60，剩 0~59 跳过）。
            reached = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜已结束：旅馆已完成，无。已退回大世界。",
                         "旅馆功绩进度": "3000/3000", "旅馆每周报酬": "已领取"},
            }, training_settings, lambda _m: None)
            assert reached["ok"] is True and reached["info"]["旅馆达标"] == "是"
            assert reached["info"]["旅馆需补跑历练"] == "是" and reached["info"]["补跑历练最低精力"] == 60
            state = hotel_state.load_hotel_week_state()
            assert state["reached_on"] is not None and state["progress"] == 3000
            # 日常模式：达标后继续跑旅馆，不补跑普通历练。
            daily = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜已结束：旅馆已完成，无。已退回大世界。",
                         "旅馆功绩进度": "3000/3000", "旅馆每周报酬": "无红点"},
            }, SpSettings(hotel_mode="daily", training_target="日常筹备",
                          training_dungeons={"日常筹备": "实战锻炼"}), lambda _m: None)
            assert daily["ok"] is True and "旅馆需补跑历练" not in daily["info"]
            # 5/12 精力不足放弃退出本局：已结束（ok），不补跑历练。
            short = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜已结束：旅馆中止：住宿激励精力不足，已放弃本局并退出（精力 40 不够单倍的 60，未领取住宿激励）",
                         "旅馆功绩进度": "2700/3000", "旅馆每周报酬": "无红点",
                         "旅馆中止": "精力 40 不够单倍的 60，未领取住宿激励"},
            }, training_settings, lambda _m: None)
            assert short["ok"] is True and short["info"]["已安全返回"] is True
            assert "旅馆需补跑历练" not in short["info"]
            # 保留进度兜底回大世界：失败但可继续，并补跑今日普通历练（无入场下限）。
            soft = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜运行停止：未确认旅馆下一步，已停止输入，已保留进度并退回大世界｜建议：检查",
                         "旅馆功绩进度": "2700/3000", "旅馆兜底": "已保留进度并退回大世界"},
            }, training_settings, lambda _m: None)
            assert soft["ok"] is False and soft["info"]["已安全返回"] is True
            assert soft["info"]["已退回大世界"] == "是"
            assert soft["info"]["旅馆需补跑历练"] == "是" and soft["info"]["补跑历练最低精力"] == 0
            # 保留进度与退回大世界都失败：不可继续，并关闭白银之城客户端（仅 SP）。
            runtime._close_sp_game = lambda _log: closed_games.append("sp") or True
            hard = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜运行停止：未确认旅馆下一步，保留进度和退回大世界都失败｜建议：检查",
                         "旅馆兜底失败": "回到暂停页超时"},
            }, training_settings, lambda _m: None)
            assert hard["ok"] is False and hard["info"]["已安全返回"] is False
            assert closed_games == ["sp"] and hard["info"]["已退出游戏"] == "是"
            assert "旅馆需补跑历练" not in hard["info"]
            # 关闭模式不写周状态、不补跑历练；软兜底仍可继续后续任务。
            before = hotel_state.load_hotel_week_state()
            off = _hotel_outcome({
                "ok": True,
                "info": {"结果": "希尔伯特旅馆（实验） · 本轮结束｜运行停止：未确认旅馆下一步，已退回大世界｜建议：检查",
                         "旅馆功绩进度": "3000/3000", "旅馆每周报酬": "已领取", "旅馆兜底": "已退回大世界"},
            }, SpSettings(hotel_mode="off", training_target="日常筹备",
                          training_dungeons={"日常筹备": "实战锻炼"}), lambda _m: None)
            assert off["ok"] is False and off["info"]["已安全返回"] is True
            assert "旅馆需补跑历练" not in off["info"]
            assert hotel_state.load_hotel_week_state() == before
        finally:
            hotel_state.LOG_DIR = old_log_dir
            runtime._close_sp_game = original_close


def check_sp_engine() -> None:
    from garden_pilot.sp import engine_config

    engine_config.prepare_paths()
    config = engine_config.build_engine_config()
    assert config["use_gui"] is False and config["check_mutex"] is False
    assert Path(config["config_folder"]).is_absolute()
    assert Path(config["template_matching"]["template_folder"]).is_dir()
    assert Path(config["template_matching"]["coco_feature_json"]).is_file()
    assert config["windows"]["exe"] == ["SilverPalaceClient-Win64-Shipping.exe"]
    assert config["windows"]["hwnd_class"] == "UnrealWindow"
    assert config["windows"]["start_exe"] is False
    assert len(config["onetime_tasks"]) == 7
    assert config["my_app"] == ["garden_pilot.sp.engine.preview", "Preview"]
    for key in engine_config.TASK_CLASSES:
        assert engine_config.load_task_class(key) is not None
    assert engine_config.task_mode("sp_coffee") == "coffee"
    assert engine_config.task_mode("sp_estate") == "module:estate"
    assert engine_config.task_mode("sp_hotel") == "hotel"
    assert engine_config.task_mode("sp_weekly_review") == "weekly_review"
    assert engine_config.task_mode("sp_reputation") == "module:reputation"
    assert engine_config.task_mode("sp_achievement") == "module:achievement"

    # 上游任务默认配置包含一键日常的所有模块与咖啡工坊设置。
    import inspect

    import garden_pilot.sp.engine.tasks.ActivityTask as activity_module
    import garden_pilot.sp.engine.tasks.DailyUnifiedTask as daily_module

    import garden_pilot.sp.engine.daily_flow.modules.training_run as training_run_module

    daily_src = inspect.getsource(daily_module)
    for key in ("城市地产", "邮件", "城中漫游/足迹", "侦探行令", "保存执行报告"):
        assert key in daily_src, key
    assert "历练目标" in inspect.getsource(training_run_module)
    activity_src = inspect.getsource(activity_module)
    assert "领取次数" in activity_src and "CoffeeTask" in activity_src
    # 上游 DailyUnifiedTask 支持「保存执行报告」键（GardenPilot 固定设为 False）。
    assert "保存执行报告" in daily_src
    # GardenPilot 兼容区：历练实时自动倍率与咖啡自动领取哨兵。
    from garden_pilot.sp.engine.daily_flow import reward_budget

    from garden_pilot.sp.settings import COFFEE_AUTO_CLAIMS, TRAINING_AUTO_RATE

    # 上游 v0.0.39+：历练改为「消耗计划」（次数消耗 / 全部消耗），一键日常用全部消耗 = 自动倍率。
    from garden_pilot.sp.engine.daily_flow import consumption_plan as consumption
    from garden_pilot.sp.engine.daily_flow.modules import training_options

    assert training_options.AUTO == "自动历练"
    assert consumption.TRAIN_MODE_KEY == "历练精力消耗"
    assert consumption.MODE_ALL == "全部消耗"
    assert consumption.training_auto_charges(102) == (60, 30)
    assert consumption.training_auto_charges(90) == (60, 30)
    assert consumption.training_auto_charges(29) == ()
    assert training_run_module.PREVIEW_ONLY == "测试模式（不消耗精力）"
    assert issubclass(training_run_module.TrainingPreview, RuntimeError)
    assert training_run_module.NEAR_SECONDS == 60
    assert training_run_module.ENERGY_REGEN_MAX == 2
    from garden_pilot.sp.engine.daily_flow.modules import training_reward_vision

    assert callable(training_reward_vision.glow_marker)
    assert callable(training_reward_vision.key_inside)
    # 2026-12-25 移植上游 v0.0.37：战斗/历练识别、漫游到账、咖啡领奖重读与按培养目标选副本。
    from garden_pilot.sp.assets import ASSETS_DIR, ENGINE_SOURCE_DIR
    from garden_pilot.sp.engine.daily_flow.modules import combat, fight_icon, finisher, qte, training_goal, daily_training

    assert training_run_module.ENTRANCE_WAIT == 5
    assert callable(training_run_module.regenerated)
    assert training_run_module.regenerated(30, 32) is True
    assert training_run_module.regenerated(30, 33) is False
    assert training_run_module.regenerated(30, 29) is False
    # 不使用体力药：GardenPilot 固定把「体力药上限（每次运行，0不用）」传 0。
    assert (ENGINE_SOURCE_DIR / "daily_flow" / "modules" / "energy_refill.py").is_file()
    assert combat.PROMPT_SOLID == .90 and 0 < combat.SECOND_LOOK < 1
    assert combat.FINISH == "红圈 F 追击"
    assert callable(getattr(combat, "any_ultimate", None))
    assert callable(getattr(combat, "any_skill", None))
    for module in (fight_icon, finisher, qte):
        assert module is not None
    for name in ("visible", "simple_mode", "single", "cleared", "full"):
        assert callable(getattr(fight_icon, name, None)), name
    assert training_goal.GOAL == "按培养目标选副本"
    assert training_goal.ONLY == "仅显示当前危情等级所需材料"
    assert callable(training_goal.choose) and callable(training_goal.leave)
    assert callable(training_goal.Selection.run)
    assert callable(daily_training.DailyTrainingAll.use_goal)
    # GardenPilot 兼容区：重案回顾（每周）每周最多 3 次、一次只打一种本；培养目标重案回顾行识别与优先选本。
    from garden_pilot.sp.engine.daily_flow.modules import garden_weekly_review, weekly_plan_runner

    assert callable(garden_weekly_review.GardenWeeklyReviewModule)
    assert garden_weekly_review.WEEKLY_MAX == 3 and garden_weekly_review.WEEKLY_COST == 60
    assert weekly_plan_runner.WeeklyPlanModule is not None
    import garden_pilot.sp.engine.tasks.WeeklyReviewTask as weekly_task_module

    assert "GardenWeeklyReviewModule" in inspect.getsource(weekly_task_module.WeeklyReviewTask.build_modules)
    # GardenPilot 回归：WeeklyReviewTask 新增的 default_config 选项必须归类进 task_settings.arrange，
    # 否则引擎初始化 onetime_tasks 时会抛「设置项未归类」导致所有 SP 任务无法启动。
    weekly_init_src = inspect.getsource(weekly_task_module.WeeklyReviewTask.__init__)
    weekly_arrange_src = weekly_init_src[weekly_init_src.index("task_settings.arrange("):]
    for key in ("按培养目标选副本", "仅显示当前危情等级所需材料"):
        assert f"'{key}'" in weekly_init_src and f"'{key}'" in weekly_arrange_src, key
    assert training_goal.WEEKLY_DUNGEONS == ("永恒与瞬息", "告别与焚毁")
    assert callable(training_goal.prefer_weekly)
    assert hasattr(training_run_module, "TrainingPreview")
    templates = ASSETS_DIR / "templates"
    for name in (
        "sp_auto_fight_icon_1920x1080_38_258.png",
        "sp_auto_fight_simple_1920x1080_1814_497.png",
        "sp_auto_fight_single_1920x1080_222_259.png",
        "sp_auto_fight_slash_1920x1080_234_260.png",
        "sp_auto_combat_e_small_1920x1080_1760_891.png",
        "sp_auto_achievement_entry_1920x1080_1442_413.png",
        "sp_auto_rep_entry_1920x1080_935_266.png",
        "sp_auto_menu_arrow_1920x1080_226_503.png",
    ):
        assert (templates / name).is_file(), name
    # 旅馆与重案回顾模板随上游 v0.0.39 包提供。
    assert list(templates.glob("sp_auto_hotel_*_1920x1080_*.png"))
    assert (ASSETS_DIR / "models" / "yolox_nano.onnx").is_file()
    from garden_pilot.sp.engine.daily_flow.modules import roam, coffee_reward
    from garden_pilot.sp.engine import estate_live, config as sp_config

    assert callable(roam.Arrival) and roam.SWEPT == "swept"
    assert coffee_reward.REREADS == 6 and callable(coffee_reward._claimable)
    assert coffee_reward.COSTS == (4, 6, 15, 20)
    assert callable(coffee_reward.price) and callable(coffee_reward.balance)
    assert "why" in inspect.signature(coffee_reward.read_reward).parameters
    assert "read(why=why)" in inspect.getsource(coffee_reward.claim_once)
    for name in ("goal_scroll", "option_scroll", "center_cursor", "view_turn", "run"):
        assert callable(getattr(estate_live.LiveInput, name, None)), name
    assert sp_config.host_input_ready(None) is True
    # 上游 v0.0.35 的战斗统一：闪避选项改名，提示复发重装甲与遮挡复核。
    from garden_pilot.sp.engine.daily_flow.modules import combat

    assert combat.OPTIONAL["dodge"] == "Shift 闪避（时缓中央闪避提示）"
    assert combat.OPTIONAL["parry"] == "右键格挡（时缓中央化解提示）"
    assert combat.RENAMED["Shift 闪避（需本地预警模板）"] == combat.OPTIONAL["dodge"]
    assert combat.PROMPT_REARM < combat.PROMPT_RENEW
    assert callable(getattr(combat.Player, "_dim_objective", None))
    # 上游 v0.0.35 的地产与城中漫游改动。
    from garden_pilot.sp.engine import estate_run

    for name in ("_accrual_ok", "_grown", "_bonus_paid"):
        assert callable(getattr(estate_run, name, None)), name
    from garden_pilot.sp.engine.daily_flow.modules import roam_paging

    assert roam_paging.SCROLL_ENABLED is False
    from garden_pilot.sp.engine import resolution

    assert callable(resolution.scale_point) and callable(resolution.source_size)
    assert resolution.scale_point((960, 540), (1920, 1080)) == (960, 540)
    assert reward_budget.AUTO_CLAIMS == COFFEE_AUTO_CLAIMS
    assert reward_budget.AUTO_IDLE_MAX_CLAIMS == 75
    assert reward_budget.claim_allowed({"领取次数": COFFEE_AUTO_CLAIMS}, 20, 20, max_count=75) is True
    assert reward_budget.claim_allowed({"领取次数": COFFEE_AUTO_CLAIMS}, 0, 20) is False
    from garden_pilot.sp.engine.daily_flow.modules import coffee_reward

    assert "auto_count" in inspect.getsource(
        __import__("garden_pilot.sp.engine.daily_flow.activities", fromlist=["_play"])._play
    )
    # 新功能模板/模块：声望与成就奖励、模式切换弹窗、月卡弹窗、旅馆与重案回顾。
    from garden_pilot.sp.engine.daily_flow import mode_prompt
    from garden_pilot.sp.engine import monthly_card
    from garden_pilot.sp.engine.daily_flow.modules import menu_rewards, hotel, weekly_review_runner, weekly_plan_runner, hotel_difficulty, hotel_reward_pick

    assert callable(mode_prompt.next_frame) and callable(monthly_card.MonthlyCard)
    assert hasattr(menu_rewards, "ReputationModule") and hasattr(menu_rewards, "AchievementModule")
    assert callable(hotel.run_hotel) and callable(weekly_review_runner.WeeklyReviewModule)
    assert callable(weekly_plan_runner.WeeklyPlanModule)
    assert hotel_difficulty.LEVELS == ("辉煌岁月", "窃语与秘辛", "摩登时代")
    assert callable(hotel_reward_pick.entry_action) and callable(hotel_reward_pick.open_point)
    from garden_pilot.sp.engine.daily_flow.modules import training_reward_walk, marker_walk
    from garden_pilot.sp.engine.daily_flow import turn_rate, key_vision
    assert callable(training_reward_walk.walk_reward) and hasattr(turn_rate, "TURN")
    assert callable(getattr(marker_walk, "walk_to", None)) and hasattr(key_vision, "hud_key")
    from garden_pilot.sp.engine.daily_flow.modules import training_reward_vision

    assert callable(training_reward_vision.take_label)
    assert (training_reward_vision.GLOW_BOX[3], training_reward_vision.SIDE_BOX[3]) == (920, 585)

    # GardenPilot 兼容区：后台键鼠（参考异环）。失焦不再中止读帧与窗口消息点击；
    # 真实键鼠仍要求前台；点击走 WM_ACTIVATE/WM_MOUSEMOVE/按下/抬起，Esc 投递窗口消息。
    from garden_pilot.sp.engine import estate_live
    from garden_pilot.sp.engine.daily_flow.window_retry import INTERRUPTIONS, WindowTemporarilyBlocked

    assert hasattr(estate_live, "MANUAL_KEYS")
    native = object.__new__(estate_live.LiveInput)
    native.target = 12345
    native.size = (1920, 1080)
    native.point = None
    native.is_background = False
    state = {"foreground": 0, "cursor": (500, 400), "events": [], "moves": [], "held": 0}
    gui, api = estate_live.win32gui, estate_live.win32api
    saved = (
        gui.GetForegroundWindow, gui.GetCursorPos, gui.ClientToScreen, gui.PostMessage,
        gui.WindowFromPoint, api.GetAsyncKeyState, api.MapVirtualKey, api.SetCursorPos,
        estate_live.LiveInput._check_binding, INTERRUPTIONS.blocked, INTERRUPTIONS.hard_stop,
    )
    gui.GetForegroundWindow = lambda: state["foreground"]
    gui.GetCursorPos = lambda: state["cursor"]
    gui.ClientToScreen = lambda hwnd, point: (point[0] + 100, point[1] + 200)
    gui.WindowFromPoint = lambda pos: 12345
    gui.PostMessage = lambda hwnd, msg, wp=0, lp=0: state["events"].append((hwnd, msg, wp, lp))
    api.GetAsyncKeyState = (
        lambda vk: 0x8000 if state["held"] and vk in (1, 2, 4, 17, 18, 27) else 0
    )
    api.MapVirtualKey = lambda vk, flag: 1

    def _set_cursor(pos):
        state["moves"].append(pos)
        state["cursor"] = pos

    api.SetCursorPos = _set_cursor
    estate_live.LiveInput._check_binding = lambda self: None
    INTERRUPTIONS.clear()
    try:
        # 失焦且有手动按键：读帧检查放行，真实键鼠检查才抛可恢复的 blocked。
        state["held"] = 1
        native.check()
        try:
            native.check_foreground()
        except WindowTemporarilyBlocked:
            pass
        else:
            raise AssertionError("真实键鼠操作在失焦时应抛出 WindowTemporarilyBlocked")
        assert INTERRUPTIONS.hard_stop is None, INTERRUPTIONS.hard_stop
        assert INTERRUPTIONS.blocked is not None
        INTERRUPTIONS.clear()

        # 后台点击：WM_ACTIVATE → 光标落位 → WM_MOUSEMOVE/LBUTTONDOWN/LBUTTONUP → 光标还原。
        state["cursor"] = (500, 400)
        state["events"].clear()
        state["moves"].clear()
        native.post_click((300, 200))
        lparam = 300 | (200 << 16)
        assert [event[1] for event in state["events"]] == [
            0x0006, 0x0200, 0x0201, 0x0202], state["events"]
        assert all(event[0] == 12345 for event in state["events"])
        assert state["events"][0][2] == 1  # WA_ACTIVE
        assert state["events"][1][3] == lparam and state["events"][2][2] == 1
        assert state["events"][2][3] == lparam and state["events"][3][2] == 0
        assert state["events"][3][3] == lparam
        assert state["moves"] == [(400, 400), (500, 400)], state["moves"]

        # 点击期间用户自己挪走鼠标：不把光标抢回原位。
        state["cursor"] = (500, 400)
        state["events"].clear()
        state["moves"].clear()
        original_post = gui.PostMessage

        def _user_moves(hwnd, msg, wp=0, lp=0):
            original_post(hwnd, msg, wp, lp)
            if msg == 0x0202:
                state["cursor"] = (900, 900)

        gui.PostMessage = _user_moves
        try:
            native.post_click((300, 200))
        finally:
            gui.PostMessage = original_post
        assert state["cursor"] == (900, 900)
        assert state["moves"] == [(400, 400)], state["moves"]

        # 后台 Esc：直接投递 WM_KEYDOWN/WM_KEYUP 给游戏窗口，不碰系统键盘。
        state["events"].clear()
        native.post_key(0x1B, down_time=0)
        down = (1 << 16) | 1
        up = down | (1 << 30) | (1 << 31)
        assert state["events"] == [
            (12345, 0x0006, 1, 0),
            (12345, 0x0100, 0x1B, down),
            (12345, 0x0101, 0x1B, up),
        ], state["events"]

        # 前台内真实键鼠路径仍拦截手动按键。
        state["foreground"] = 12345
        try:
            native.clickable()
        except RuntimeError as error:
            assert "检测到按键或鼠标按下" in str(error), error
        else:
            raise AssertionError("真实键鼠路径应拦截手动按键")
        assert INTERRUPTIONS.hard_stop is not None
    finally:
        (
            gui.GetForegroundWindow, gui.GetCursorPos, gui.ClientToScreen, gui.PostMessage,
            gui.WindowFromPoint, api.GetAsyncKeyState, api.MapVirtualKey, api.SetCursorPos,
            estate_live.LiveInput._check_binding, INTERRUPTIONS.blocked, INTERRUPTIONS.hard_stop,
        ) = saved


def check_sp_menu_esc_retry() -> None:
    """主菜单转场期间 Esc 被游戏忽略时：城市地产与国服奖励流程会补按 Esc 返回大世界。"""
    from garden_pilot.sp.engine import estate_run
    from garden_pilot.sp.engine.estate import HOME, MENU, View
    from garden_pilot.sp.engine.daily_flow.modules import pc_cycle
    from garden_pilot.sp.engine.daily_flow.modules.reward_cycle import UnstableEvidence
    from garden_pilot.sp.engine.daily_flow.modules.reward_ui import ESC, Snapshot, Target

    # 城市地产返回：主菜单上首按 Esc 被忽略，到时仍在主菜单则补按，随后确认主界面。
    flow = estate_run.EstateRun(0.0, stop_uncertain=True, income_status_only=True)
    flow.resume_return(MENU, 0.0)
    clock = 0.2
    actions = []
    while len(actions) < 2:
        action = flow.tick(View(MENU), clock)
        if action:
            actions.append(action)
        clock += 0.3
    assert actions == [estate_run.ESC, estate_run.ESC], actions
    assert flow.esc_retries == 1 and not flow.finished and not flow.home
    assert flow.expected == HOME
    flow.tick(View(HOME), clock)
    flow.tick(View(HOME), clock + 0.3)
    assert flow.finished and flow.home and flow.esc_retries == 1, (flow.finished, flow.home)

    # 补按次数用尽后仍停在主菜单：按原逻辑停止并说明未确认主界面。
    stuck = estate_run.EstateRun(0.0, stop_uncertain=True, income_status_only=True)
    stuck.resume_return(MENU, 0.0)
    clock = 0.2
    actions = []
    for _ in range(200):
        action = stuck.tick(View(MENU), clock)
        if action:
            actions.append(action)
        clock += 0.3
        if stuck.finished:
            break
    assert actions == [estate_run.ESC] * 3, actions
    assert stuck.esc_retries == estate_run.ESC_RETRIES and stuck.finished and not stuck.home
    assert any('未确认主界面' in note for note in stuck.notes), stuck.notes

    # 国服奖励流程（侦探行令等）离开主菜单：沿用 leave_with_retry，首按被忽略时补按后守候确认。
    menu = Snapshot(MENU, (Target(ESC, None),))
    home = Snapshot(HOME, (Target(ESC, None),))
    script = [menu] * 18 + [home] * 60

    class _Journal:
        @staticmethod
        def has_pending():
            return False

    class _Gateway:
        journal = _Journal()

    index = 0

    def fake_stable(predicate, budget=12, same=None, equal=None):
        nonlocal index
        previous = None
        for _ in range(budget):
            view = script[min(index, len(script) - 1)]
            index += 1
            if predicate(view):
                if previous == view:
                    return view
                previous = view
            else:
                previous = None
        raise UnstableEvidence('fake stable exhausted')

    sent = []

    def fake_send(before, key):
        assert key == ESC
        sent.append(before.page)

    view, pressed = pc_cycle.leave_with_retry(menu, {HOME}, fake_stable, fake_send, _Gateway())
    assert view == home and pressed == 1, (view.page, pressed)
    assert sent == [MENU, MENU], sent


def check_sp_page() -> None:
    import garden_pilot.weekly as weekly_module
    from garden_pilot.sp.settings import SpSettings, TRAINING_CATEGORIES
    from garden_pilot.sp.ui import SpPage, daily as sp_daily_ui

    app = _qt_app()
    saved: list[SpSettings] = []
    original_load = sp_daily_ui.load_settings
    original_save = sp_daily_ui.save_settings
    original_due, original_done = weekly_module.weekly_due, weekly_module.weekly_done
    sp_daily_ui.load_settings = lambda: SpSettings()
    sp_daily_ui.save_settings = lambda settings: saved.append(settings)
    weekly_module.weekly_due = lambda key, moment=None: key == "sp_coffee"
    weekly_module.weekly_done = lambda key, moment=None: False
    page = SpPage()
    try:
        assert [button.text() for button in page.tab_buttons] == [
            "日常任务",
            "周常任务",
        ]
        assert len(page.panels) == 2
        assert page.primary_board is page.daily
        # 周常页只剩咖啡工坊与旅馆（重案回顾已移到每日主任务）。
        assert [key for key, _t, _s in page.weekly.TASKS] == ["sp_coffee", "sp_hotel"]
        assert set(page.weekly.rows) == {"sp_coffee", "sp_hotel"}
        assert not hasattr(page.weekly, "weekly_review_settings")
        assert page.weekly.selected_keys() == ["sp_coffee"]
        # 默认：重案回顾勾选、未选培养目标/分类 → 主任务只有重案回顾；之后是附加任务、免费奖励、到期咖啡。
        daily_keys = page.daily.selected_keys()
        assert daily_keys == [
            "sp_weekly_review", "sp_estate", "sp_mail", "sp_roam",
            "sp_reputation", "sp_achievement", "sp_coffee",
        ], daily_keys
        options = page.daily.options
        assert options.weekly_review_check.isChecked() is True
        assert options.weekly_review_dungeon.isEnabled() is True
        assert [options.weekly_review_dungeon.itemData(i)
                for i in range(options.weekly_review_dungeon.count())] == ["永恒与瞬息", "告别与焚毁"]
        assert options.training_by_goal.isChecked() is False
        # 「仅显示当前危情等级所需材料」默认打开；未勾培养目标时灰显但保持勾选。
        assert options.training_goal_only.isChecked() is True
        assert options.training_goal_only.isEnabled() is False
        assert set(options.training_checks) == set(TRAINING_CATEGORIES) == {
            "日常筹备", "潜质探索", "行装整顿", "手法积累"}
        assert not any(check.isChecked() for check in options.training_checks.values())
        # 布局顺序：培养目标 → 重案回顾（+副本）→ 四个分类 → 副本下拉 → 另起一行的「仅显示…」。
        training_layout = options._training_layout
        by_goal_index = training_layout.indexOf(options.training_by_goal)
        weekly_index = training_layout.indexOf(options.weekly_row)
        grid_index = next(
            index
            for index in range(training_layout.count())
            if (item := training_layout.itemAt(index)).layout() is not None
            and item.layout().indexOf(options.training_checks["日常筹备"]) >= 0
        )
        detail_index = training_layout.indexOf(options.training_detail)
        goal_only_index = training_layout.indexOf(options.goal_only_row)
        assert by_goal_index >= 0
        assert by_goal_index < weekly_index < grid_index < detail_index < goal_only_index
        assert options.training_detail.isHidden() is True
        assert options.training_summary() == "✓ 重案回顾（永恒与瞬息）"
        assert page.daily.summary_training.text() == "✓ 重案回顾（永恒与瞬息）"
        assert page.daily.summary_tasks.text() == (
            "✓ 城市地产　✓ 邮件　✓ 城中漫游/足迹　免费：✓ 声望奖励　✓ 成就奖励"
        )
        # 取消重案回顾：主任务为空（不跑历练），重案回顾副本下拉灰显。
        options.weekly_review_check.setChecked(False)
        assert saved[-1].weekly_review_enabled is False
        assert saved[-1].daily_tasks == []
        assert options.weekly_review_dungeon.isEnabled() is False
        assert page.daily.summary_training.text() == "未选择（不刷）"
        assert page.daily.selected_keys() == [
            "sp_estate", "sp_mail", "sp_roam", "sp_reputation", "sp_achievement", "sp_coffee"]
        options.weekly_review_check.setChecked(True)
        assert saved[-1].weekly_review_enabled is True
        assert saved[-1].daily_tasks == ["sp_weekly_review"]
        options.weekly_review_dungeon.setCurrentIndex(
            options.weekly_review_dungeon.findData("告别与焚毁"))
        assert saved[-1].weekly_review_dungeon == "告别与焚毁"
        assert options.training_summary() == "✓ 重案回顾（告别与焚毁）"
        options.weekly_review_dungeon.setCurrentIndex(
            options.weekly_review_dungeon.findData("永恒与瞬息"))
        # 勾选培养目标：子选项可用并保持默认打开；只勾培养目标（没选分类）仍启用 sp_daily。
        options.training_by_goal.setChecked(True)
        assert saved[-1].training_by_goal is True
        assert saved[-1].training_goal_only is True
        assert options.training_goal_only.isEnabled() is True
        assert saved[-1].daily_tasks == ["sp_weekly_review", "sp_training"]
        assert options.training_summary() == (
            "✓ 重案回顾（永恒与瞬息）　✓ 培养目标（仅当前危情等级材料；无回退副本）")
        assert page.daily.selected_keys()[:2] == ["sp_weekly_review", "sp_daily"]
        options.training_goal_only.setChecked(False)
        assert saved[-1].training_goal_only is False
        assert options.training_summary() == (
            "✓ 重案回顾（永恒与瞬息）　✓ 培养目标（全部材料；无回退副本）")
        options.training_goal_only.setChecked(True)
        assert saved[-1].training_goal_only is True
        # 分类互斥 + 副本下拉：勾选分类后显示副本；切另一个分类取消前一个。
        options.training_checks["潜质探索"].setChecked(True)
        assert options.training_detail.isHidden() is False
        assert options.training_dungeon.count() == 1 + 7
        assert saved[-1].training_target == "潜质探索"
        assert options.training_summary() == (
            "✓ 重案回顾（永恒与瞬息）　✓ 培养目标（仅当前危情等级材料；回退 潜质探索 · 请选择副本）")
        options.training_dungeon.setCurrentIndex(options.training_dungeon.findData("纯化实验"))
        assert saved[-1].training_dungeons["潜质探索"] == "纯化实验"
        assert "回退 潜质探索 · 纯化实验" in options.training_summary()
        options.training_checks["行装整顿"].setChecked(True)
        assert options.training_checks["潜质探索"].isChecked() is False
        assert saved[-1].training_target == "行装整顿"
        assert options.training_dungeon.count() == 1 + 4
        options.training_checks["行装整顿"].setChecked(False)
        assert options.training_detail.isHidden() is True
        assert saved[-1].training_target == "不刷"
        assert saved[-1].daily_tasks == ["sp_weekly_review", "sp_training"]
        # 取消培养目标：仅显示开关灰显但保留勾选；没有分类时不跑历练。
        options.training_by_goal.setChecked(False)
        assert saved[-1].training_by_goal is False
        assert saved[-1].training_goal_only is True
        assert options.training_goal_only.isChecked() is True
        assert options.training_goal_only.isEnabled() is False
        assert saved[-1].daily_tasks == ["sp_weekly_review"]
        assert "sp_daily" not in page.daily.selected_keys()
        # 附加任务与免费奖励照旧。
        options.task_checks["sp_mail"].setChecked(False)
        assert saved[-1].extra_tasks == ["sp_estate", "sp_roam"]
        options.task_checks["sp_mail"].setChecked(True)
        options.free_checks["sp_reputation"].setChecked(False)
        assert saved[-1].claim_reputation is False and saved[-1].claim_achievement is True
        assert "sp_reputation" not in page.daily.selected_keys()
        options.free_checks["sp_reputation"].setChecked(True)
        assert page.daily.exit_after_check.isChecked() is True
        page.daily.exit_after_check.setChecked(False)
        assert saved[-1].exit_after_task is False
        page.daily.exit_after_check.setChecked(True)
        options.combat_dodge.setChecked(False)
        assert saved[-1].combat_dodge is False
        options.combat_dodge.setChecked(True)
        # 运行台流程：重案回顾（主任务第一步）→ 历练 → 附加任务 → 免费奖励 → 到期周常。
        options.training_checks["潜质探索"].setChecked(True)
        assert page.daily.selected_keys() == [
            "sp_weekly_review", "sp_daily", "sp_estate", "sp_mail", "sp_roam",
            "sp_reputation", "sp_achievement", "sp_coffee",
        ]
        page.daily.set_running(True)
        assert page.daily._run_step_keys == [
            "launch", "login", "monthly", "sp_weekly_review", "sp_training", "sp_estate", "sp_mail",
            "sp_roam", "sp_reputation", "sp_achievement", "sp_coffee",
        ]
        assert page.daily._current_step == "launch"
        page.daily.set_status("启动引擎")
        assert page.daily._current_step == "login"
        page.daily.set_status("白银之城-重案回顾（每周）")
        assert page.daily._step_states["launch"] == "done"
        assert page.daily._step_states["login"] == "done"
        assert page.daily._step_states["monthly"] == "skipped"
        assert page.daily._current_step == "sp_weekly_review"
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_weekly_review"] == "done"
        assert page.daily._current_step is None
        page.daily.set_status("启动引擎")
        page.daily.set_status("当前模块：历练 · 纯化实验")
        assert page.daily._current_step == "sp_training"
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_training"] == "done"
        page.daily.set_status("城市地产")
        assert page.daily._current_step == "sp_estate"
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_estate"] == "done"
        page.daily.set_status("邮件")
        page.daily.set_status("失败：邮件核验超时")
        assert page.daily._step_states["sp_mail"] == "failed"
        page.daily.set_status("声望奖励")
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_reputation"] == "done"
        page.daily.set_running(False)
        page.daily.set_status("运行失败")
        page.weekly.set_running(True)
        assert not page.weekly.run_button.isEnabled()
        page.weekly.set_running(False)
        page.daily.append_log("测试日志")
        assert "测试日志" in page.daily.log_view.toPlainText()
    finally:
        sp_daily_ui.load_settings = original_load
        sp_daily_ui.save_settings = original_save
        weekly_module.weekly_due, weekly_module.weekly_done = original_due, original_done
        page.deleteLater()
        app.processEvents()


def check_sp_module_specs() -> None:
    import types

    from garden_pilot.modules import REGISTRY
    from garden_pilot.modules.sp import SP_DAILY_KEYS, SP_TASKS, SP_WEEKLY_KEYS
    from garden_pilot.task_spec import TaskSpec
    from garden_pilot.weekly import runs_on_weekday, weekly_due

    module = REGISTRY.get("sp")
    assert [spec.key for spec in SP_TASKS] == [
        "sp_daily",
        "sp_estate",
        "sp_mail",
        "sp_training",
        "sp_roam",
        "sp_detective",
        "sp_reputation",
        "sp_achievement",
        "sp_coffee",
        "sp_hotel",
        "sp_weekly_review",
    ]
    assert module.daily_entry() == "sp_daily"
    assert module.daily_label() == "白银之城每日"
    assert module.daily_group_keys() == SP_DAILY_KEYS
    assert SP_WEEKLY_KEYS == {"sp_coffee", "sp_hotel"}
    assert {"sp_coffee", "sp_hotel", "sp_weekly_review"} <= SP_DAILY_KEYS
    assert {"sp_reputation", "sp_achievement"} <= SP_DAILY_KEYS
    import garden_pilot.sp.settings as sp_settings_module
    import garden_pilot.weekly as weekly_module

    original_runs = weekly_module.weekly_due
    original_done = weekly_module.weekly_done
    original_load = sp_settings_module.load_settings
    original_state = sys.modules.get("garden_pilot.sp.hotel_state")

    def _settings(**kwargs):
        return sp_settings_module.SpSettings(**kwargs)

    # 重案回顾（每周未完成）排第一，之后才是附加任务/免费奖励/到期周常。
    sp_settings_module.load_settings = lambda **kwargs: _settings(
        extra_tasks=["sp_mail", "sp_roam"], claim_reputation=False, claim_achievement=False,
    )
    weekly_module.weekly_due = lambda key, moment=None: key == "sp_coffee"
    weekly_module.weekly_done = lambda key, moment=None: False
    try:
        assert module.daily_expansion("sp_daily") == [
            "sp_weekly_review", "sp_mail", "sp_roam", "sp_coffee",
        ]
        assert module.daily_expansion("sp_estate") == []
        from garden_pilot.orchestration.plan import build_plan_groups

        assert build_plan_groups(["sp_daily"]) == [
            ("worker", ["sp_weekly_review", "sp_mail", "sp_roam", "sp_coffee"])
        ]
        # 本周重案回顾已完成：每日跳过。
        weekly_module.weekly_done = lambda key, moment=None: key == "sp_weekly_review"
        assert module.daily_expansion("sp_daily") == ["sp_mail", "sp_roam", "sp_coffee"]
        weekly_module.weekly_done = lambda key, moment=None: False
        # 未勾重案回顾、没勾培养目标：不排重案回顾。
        sp_settings_module.load_settings = lambda **kwargs: _settings(
            extra_tasks=["sp_mail"], claim_reputation=False, claim_achievement=False,
            weekly_review_enabled=False,
        )
        assert module.daily_expansion("sp_daily") == ["sp_mail", "sp_coffee"]
        # 只勾培养目标（重案回顾未勾）：培养目标列表里可能有重案回顾行，重案回顾仍先检查。
        sp_settings_module.load_settings = lambda **kwargs: _settings(
            extra_tasks=[], claim_reputation=False, claim_achievement=False,
            weekly_review_enabled=False, training_by_goal=True,
        )
        assert module.daily_expansion("sp_daily") == ["sp_weekly_review", "sp_coffee"]
        assert build_plan_groups(["sp_daily"]) == [("worker", ["sp_weekly_review", "sp_daily", "sp_coffee"])]
        # 旅馆接管日：主任务槽只有旅馆，不排重案回顾/历练。
        sp_settings_module.load_settings = lambda **kwargs: _settings(
            extra_tasks=["sp_mail"], claim_reputation=False, claim_achievement=False,
            training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"},
        )
        fake_state = types.ModuleType("garden_pilot.sp.hotel_state")
        fake_state.hotel_takes_over = lambda settings, moment=None: True
        sys.modules["garden_pilot.sp.hotel_state"] = fake_state
        try:
            assert module.daily_expansion("sp_daily") == ["sp_hotel", "sp_mail", "sp_coffee"]
            assert build_plan_groups(["sp_daily"]) == [("worker", ["sp_hotel", "sp_mail", "sp_coffee"])]
        finally:
            if original_state is None:
                sys.modules.pop("garden_pilot.sp.hotel_state", None)
            else:
                sys.modules["garden_pilot.sp.hotel_state"] = original_state
    finally:
        weekly_module.weekly_due = original_runs
        weekly_module.weekly_done = original_done
    # 旅馆旧逻辑：旅馆状态模块未接管（hotel_mode 关闭）时，hotel_weekly 才随周常日追加在末尾。
    if hasattr(_settings(), "hotel_weekly"):
        sp_settings_module.load_settings = lambda **kwargs: _settings(
            extra_tasks=[], claim_reputation=False, claim_achievement=False, hotel_weekly=True,
        )
        weekly_module.weekly_due = lambda key, moment=None: key == "sp_hotel"
        weekly_module.weekly_done = lambda key, moment=None: False
        try:
            assert module.daily_expansion("sp_daily") == ["sp_weekly_review", "sp_hotel"]
        finally:
            weekly_module.weekly_due = original_runs
            weekly_module.weekly_done = original_done
            sp_settings_module.load_settings = original_load
    else:
        sp_settings_module.load_settings = original_load
    assert module.hoists_daily_label() and module.collapses_daily_labels()
    # 游戏启动/任务开始后把客户区固定为 1920×1080（运行期间持续拉回）。
    assert module.keeps_window_size is True
    assert module.profile.screen == (1920, 1080)
    # 没有游戏窗口时允许通过官方启动器自动启动。
    assert module.launchable_without_window is True
    launcher = module.launch_executor(None, ["sp_daily"])
    assert launcher is not None and launcher.game_key == "sp"
    assert launcher.task_keys == ["sp_daily"]
    assert "正在启动白银之城" in launcher.start_status
    assert any("未找到白银之城窗口" in notice for notice in launcher.launch_notices)
    from garden_pilot.sp.launcher import (
        _apply_configured_launcher,
        clear_recently_launched,
        recently_launched,
    )

    _apply_configured_launcher()
    clear_recently_launched()
    assert recently_launched() is False
    assert all(isinstance(spec, TaskSpec) and spec.game == "sp" for spec in SP_TASKS)
    coffee = module.task_spec("sp_coffee")
    assert coffee is not None and coffee.weekly and coffee.weekly_day == 0
    assert coffee.group == "周常任务"
    assert runs_on_weekday("sp_coffee", 0) is True
    assert runs_on_weekday("sp_coffee", 1) is False
    # 旅馆与重案回顾每周任务都不绑定固定执行日（weekly_day=None：不走周常日补跑/不自动写完成标记）。
    for weekly_key, group in (("sp_hotel", "周常任务"), ("sp_weekly_review", "每日任务")):
        spec = module.task_spec(weekly_key)
        assert spec is not None and spec.weekly and spec.weekly_day is None, weekly_key
        assert spec.group == group, weekly_key
        assert runs_on_weekday(weekly_key, 0) is True and runs_on_weekday(weekly_key, 3) is True
        assert weekly_due(weekly_key) is False, weekly_key
    for daily_key in ("sp_reputation", "sp_achievement"):
        spec = module.task_spec(daily_key)
        assert spec is not None and not spec.weekly and spec.group == "每日任务", daily_key
    assert module.task_class("sp_daily") is not None
    assert module.task_class("sp_coffee") is not None
    from garden_pilot.modules.base import RunContext

    ctx = RunContext(game=module.profile, capture=None, input=None)
    task = module.build_task("sp_daily", ctx)
    assert task.key == "sp_daily" and task.name == "白银之城每日"
    coffee_task = module.build_task("sp_coffee", ctx)
    assert coffee_task.key == "sp_coffee" and coffee_task.name == "白银之城-咖啡工坊"
    assert coffee_task.group == "周常任务"
    hotel_task = module.build_task("sp_hotel", ctx)
    assert hotel_task.key == "sp_hotel" and hotel_task.name == "白银之城-旅馆"
    assert hotel_task.group == "周常任务"
    review_task = module.build_task("sp_weekly_review", ctx)
    assert review_task.key == "sp_weekly_review"
    assert review_task.name == "白银之城-重案回顾（每周）" and review_task.group == "每日任务"

    class _FakeWindow:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def start(self, *_args) -> None:
            self.calls.append("start")

        def stop(self, *_args) -> None:
            self.calls.append("stop")

        def stop_all(self) -> None:
            self.calls.append("stop_all")

        def snapshot(self, *_args) -> None:
            self.calls.append("snapshot")

    host = _FakeWindow()
    page = module.build_page(host)
    assert page is not None and page.primary_board is page.daily
    page.primary_board.run_requested.emit(page.primary_board)
    assert host.calls == ["start"]
    button = page.daily.start_button
    page.daily.set_running(True)
    assert button.isEnabled() and button.text() == "全部停止"
    button.click()
    page.daily.set_running(False)
    assert button.text() == "运行任务"
    assert host.calls == ["start", "stop_all"]
    assert [button.text() for button in page.tab_buttons] == [
        "日常任务",
        "周常任务",
    ]
    assert len(page.panels) == 2
    assert module.board_for_keys(page, ["sp_coffee"]) is page.panels[1]
    assert module.board_for_keys(page, ["sp_hotel"]) is page.panels[1]
    assert module.board_for_keys(page, ["sp_weekly_review"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_coffee", "sp_hotel"]) is page.panels[1]
    assert module.board_for_keys(page, ["sp_coffee", "sp_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_daily", "sp_estate", "sp_coffee"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_estate", "sp_mail"]) is page.panels[0]
    for key in ("sp_estate", "sp_mail", "sp_roam", "sp_detective", "sp_reputation",
                "sp_achievement", "sp_hotel", "sp_weekly_review"):
        assert module.task_class(key) is not None, key
    _qt_app().processEvents()
    page.deleteLater()


def check_sp_training_entry_energy() -> None:
    """历练入场精力：宽幅读取防首位截断、自然恢复容差与入场补读判定。"""
    from garden_pilot.sp.engine.daily_flow.modules import training_run, training_vision

    ok = training_run._entry_energy_ok
    # 正常同值、自然恢复 +1~2、OCR ±2 抖动都放行。
    assert ok(198, 198, 60) is True
    assert ok(200, 198, 60) is True
    assert ok(198, 200, 60) is True
    assert ok(60, None, 60) is True
    # 未读到、低于计划消耗、与列表基线差过大（截断/错读）都拒绝。
    assert ok(None, 198, 60) is False
    assert ok(59, 59, 60) is False
    assert ok(98, 198, 60) is False
    assert ok(203, 198, 60) is False
    assert ok(50, None, 60) is False
    assert training_run.ENERGY_REGEN_MAX == 2

    # 宽幅未读到（None）时退回原窄区域；宽幅读到则优先用宽幅。
    old_span, old_balance = training_vision._balance_span, training_vision._balance
    try:
        training_vision._balance_span = lambda task, frame: None
        training_vision._balance = (
            lambda task, frame, x: (187, 260) if x == 1623 else ((165, 260) if x == 1571 else (None, None))
        )
        assert training_vision._entry_balance(None, None) == (187, 260)
        assert training_vision._list_balance(None, None) == (165, 260)
        training_vision._balance_span = lambda task, frame: (201, 260)
        training_vision._balance = lambda task, frame, x: (98, 240)
        assert training_vision._entry_balance(None, None) == (201, 260)
        assert training_vision._list_balance(None, None) == (201, 260)
    finally:
        training_vision._balance_span, training_vision._balance = old_span, old_balance
    # 目标页识别与入场页识别都改用宽幅优先读数。
    import inspect

    from garden_pilot.sp.engine.daily_flow.modules import training_targets

    assert "_list_balance(" in inspect.getsource(training_targets.recognize)
    assert "_entry_balance(" in inspect.getsource(training_run._difficulty)
    assert "历练入场核对" in inspect.getsource(training_run.execute)


def check_sp_estate_reaccrual() -> None:
    """普通收益清零后立即重新累计（子会话实机显示 3 / 0）时，城市地产仍能核验到账并返回。"""
    from garden_pilot.sp import engine_config

    engine_config.prepare_paths()
    from garden_pilot.sp.engine import estate_run
    from garden_pilot.sp.engine.estate import ESTATE, View

    rates = (300, 20)
    balance_before = (551917, 355720)
    balance_after = (692177, 364048)
    before = View(ESTATE, (140229, 8328), rates, balance_before, True, None, (0, 0), 1, False, False)
    assert before.ready
    cleared = View(ESTATE, (0, 0), rates, balance_after, False, 297, (0, 0), 1, False, False)
    accrued = View(ESTATE, (3, 0), rates, balance_after, False, 296, (0, 0), 1, False, False)

    flow = estate_run.EstateRun(0.0, stop_uncertain=True, income_status_only=True)
    flow.expected = ESTATE
    flow.before = before
    flow.pending = estate_run.INCOME
    flow.pending_since = 100.0
    flow.deadline = 110.0
    assert flow.tick(cleared, 104.0) is None
    action = flow.tick(accrued, 105.5)
    assert action == estate_run.ESC and flow.returning and flow.pending is None, (action, flow.pending)
    assert any('普通收益已清零并进入冷却' in note for note in flow.notes), flow.notes

    # 超过速率上限的回升、非零速率栏的残留读数都不核验（保持待核验，不误判到账）。
    stuck = estate_run.EstateRun(0.0, stop_uncertain=True, income_status_only=True)
    stuck.expected = ESTATE
    stuck.before = before
    stuck.pending = estate_run.INCOME
    stuck.pending_since = 100.0
    stuck.deadline = 110.0
    assert stuck.tick(cleared, 104.0) is None
    assert stuck.tick(View(ESTATE, (90, 0), rates, balance_after, False, 296, (0, 0), 1, False, False), 105.5) is None
    assert stuck.pending == estate_run.INCOME
    # 上游 #404：清零后自然增长的连续两帧核验（超过速率上限 / 非零速率栏残留 / 未观测到清零都不算）。
    regrow = estate_run._post_clear_regrowth_ok
    cleared_at = [104.0, 104.0]
    assert regrow(before, cleared, accrued, cleared_at, 104.0, 105.5) is True
    assert regrow(before, cleared, View(ESTATE, (90, 0), rates, balance_after, False, 296, (0, 0), 1, False, False),
                  cleared_at, 104.0, 105.5) is False
    assert regrow(before, cleared, View(ESTATE, (0, 3), (300, 0), balance_after, False, 296, (0, 0), 1, False, False),
                  cleared_at, 104.0, 105.5) is False
    assert regrow(before, cleared, accrued, [None, 104.0], 104.0, 105.5) is False


def check_sp() -> None:
    check_sp_assets()
    check_sp_settings()
    check_sp_runtime_mapping()
    check_sp_engine()
    check_sp_menu_esc_retry()
    check_sp_training_entry_energy()
    check_sp_estate_reaccrual()
    check_sp_page()
    check_sp_module_specs()
    print("白银之城（SP）离线自检通过")


def run() -> None:
    from ..selftest_kit import isolated_daily_progress

    with isolated_daily_progress():
        check_sp()
