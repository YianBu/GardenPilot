"""白银之城（SP）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..selftest_kit import qt_app as _qt_app


def check_sp_assets() -> None:
    from garden_pilot.sp.assets import ASSETS_DIR, VENDOR_DIR, VENDOR_ENGINE_DIR, sp_assets_ready

    assert sp_assets_ready()
    assert (VENDOR_ENGINE_DIR / "tasks" / "DailyUnifiedTask.py").is_file()
    assert (VENDOR_ENGINE_DIR / "tasks" / "ActivityTask.py").is_file()
    assert (VENDOR_ENGINE_DIR / "daily_flow" / "modules" / "coffee.py").is_file()
    assert (VENDOR_ENGINE_DIR / "daily_flow" / "modules" / "training_run.py").is_file()
    assert (VENDOR_DIR / "LICENSE").is_file()
    assert (VENDOR_DIR / "licenses").is_dir()
    assert (ASSETS_DIR / "features.json").is_file()
    assert len(list((ASSETS_DIR / "templates").glob("*.png"))) >= 300
    assert (ASSETS_DIR / "chars").is_dir()


def check_sp_settings() -> None:
    from garden_pilot.sp.settings import (
        CORE_TASK_KEYS,
        DAILY_TASK_KEYS,
        EXTRA_TASK_KEYS,
        TRAINING_DUNGEONS,
        TRAINING_OFF,
        SpSettings,
        load_settings,
        save_settings,
        training_dungeon_valid,
    )

    # 每日主任务 = 体力刷本（历练），其余模块是每日任务后运行的附加任务。
    assert CORE_TASK_KEYS == ("sp_training",)
    assert EXTRA_TASK_KEYS == ("sp_estate", "sp_mail", "sp_roam", "sp_detective")
    assert DAILY_TASK_KEYS == (
        "sp_training",
        "sp_estate",
        "sp_mail",
        "sp_roam",
        "sp_detective",
    )
    defaults = SpSettings()
    assert defaults.daily_tasks == []
    assert defaults.extra_tasks == ["sp_estate", "sp_mail", "sp_roam"]
    assert defaults.training_target == TRAINING_OFF
    assert defaults.training_by_goal is False and defaults.training_goal_only is False
    # 已移除用户配置项：授权/倍率/场数/预算/预留、咖啡领取次数与切关/末关选项。
    for removed in (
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
    assert not training_dungeon_valid(defaults)
    assert "日常筹备" in TRAINING_DUNGEONS and len(TRAINING_DUNGEONS["日常筹备"]) == 3
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sp.json"
        assert load_settings(path) == defaults
        custom = SpSettings(
            daily_tasks=["sp_estate", "sp_training", "unknown"],
            extra_tasks=["sp_roam", "sp_training", "sp_home", "sp_estate"],
            training_target="日常筹备",
            training_dungeons={"日常筹备": "实战锻炼", "潜质探索": "不存在"},
            training_by_goal=True,
            training_goal_only=True,
            combat_parry=True,
            combat_dodge=False,
            coffee_timeout=20,
        )
        save_settings(custom, path)
        loaded = load_settings(path)
        assert loaded.daily_tasks == ["sp_training"]
        assert loaded.extra_tasks == ["sp_estate", "sp_roam"]
        assert loaded.training_target == "日常筹备"
        assert loaded.training_dungeons == {"日常筹备": "实战锻炼"}
        assert loaded.training_by_goal is True and loaded.training_goal_only is True
        assert loaded.coffee_timeout == 30
        assert loaded.combat_parry is True and loaded.combat_dodge is False
        # 旧版配置只有一个 daily_tasks：读取时拆成主任务（历练）与附加任务。
        path.write_text(
            '{"daily_tasks": ["sp_estate", "sp_mail", "sp_training"], '
            '"training_allow_stamina": true, '
            '"training_multiplier": "双倍（60精力）", "coffee_claims": 3}',
            encoding="utf-8",
        )
        legacy = load_settings(path)
        assert legacy.daily_tasks == ["sp_training"]
        assert legacy.extra_tasks == ["sp_estate", "sp_mail"]
        assert legacy.combat_dodge is True and legacy.coffee_timeout == 1800
        assert legacy.training_by_goal is False and legacy.training_goal_only is False
        # 旧配置未选历练时，只有附加任务。
        path.write_text('{"daily_tasks": ["sp_estate"]}', encoding="utf-8")
        legacy = load_settings(path)
        assert legacy.daily_tasks == [] and legacy.extra_tasks == ["sp_estate"]
        path.write_text("not json", encoding="utf-8")
        assert load_settings(path) == defaults


def check_sp_runtime_mapping() -> None:
    from garden_pilot.sp import runtime
    from garden_pilot.sp.settings import COFFEE_AUTO_CLAIMS, TRAINING_AUTO_RATE, SpSettings

    settings = SpSettings(
        daily_tasks=["sp_training"],
        extra_tasks=["sp_estate", "sp_mail", "sp_roam"],
        training_target="日常筹备",
        training_dungeons={"日常筹备": "实战锻炼"},
        combat_parry=True,
        combat_dodge=False,
    )
    assert runtime.training_ready(settings)
    # 每日主任务只启用历练（体力刷本优先）；其余模块作为附加任务各自独立运行。
    config = runtime.daily_unified_config(settings, "daily")
    assert config["城市地产"] is False and config["邮件"] is False
    assert config["城中漫游/足迹"] is False and config["侦探行令"] is False
    assert config["历练目标"] == "日常筹备"
    assert config["日常筹备"] == "实战锻炼"
    # 消耗精力领奖固定开启；倍率/场数交给引擎按实时精力自动计算。
    assert config["允许消耗精力领奖"] is True
    assert config["领取倍率"] == TRAINING_AUTO_RATE == "自动（按实时精力）"
    assert config["预留精力（0不预留）"] == 0
    assert config["右键格挡（时缓中央化解提示）"] is True
    assert config["Shift 闪避（时缓中央闪避提示）"] is False
    assert config["按培养目标选副本"] is False
    assert config["仅显示当前危情等级所需材料"] is False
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
    assert runtime.daily_unified_config(SpSettings(), "daily")[
        "按培养目标选副本"
    ] is False
    assert runtime.daily_unified_config(SpSettings(), "daily")[
        "仅显示当前危情等级所需材料"
    ] is False
    assert config["保存执行报告"] is False
    assert runtime.daily_unified_config(SpSettings(), "daily")[
        "Shift 闪避（时缓中央闪避提示）"
    ] is True
    default_core = runtime.daily_unified_config(SpSettings(), "daily")
    assert default_core["历练目标"] == "不刷"
    assert default_core["城市地产"] is False and default_core["邮件"] is False
    # 未选好副本时不启用历练，也不会顺带启用其他模块。
    no_dungeon = SpSettings(
        daily_tasks=["sp_training"],
        extra_tasks=["sp_estate"],
        training_target="日常筹备",
        training_dungeons={},
    )
    assert not runtime.training_ready(no_dungeon)
    config = runtime.daily_unified_config(no_dungeon, "daily")
    assert config["历练目标"] == "不刷"
    assert config["城市地产"] is False and config["邮件"] is False
    assert config["城中漫游/足迹"] is False and config["侦探行令"] is False
    # 单模块（附加任务）模式：仅启用对应模块。
    module_config = runtime.daily_unified_config(settings, "module:estate")
    assert module_config["城市地产"] is True
    assert module_config["邮件"] is False and module_config["城中漫游/足迹"] is False
    assert module_config["历练目标"] == "不刷"
    mail_config = runtime.daily_unified_config(settings, "module:mail")
    assert mail_config["邮件"] is True and mail_config["城市地产"] is False
    assert mail_config["历练目标"] == "不刷"
    roam_config = runtime.daily_unified_config(settings, "module:roam")
    assert roam_config["城中漫游/足迹"] is True and roam_config["邮件"] is False
    detective_config = runtime.daily_unified_config(settings, "module:detective")
    assert detective_config["侦探行令"] is True and detective_config["历练目标"] == "不刷"
    train_config = runtime.daily_unified_config(settings, "module:training")
    assert train_config["历练目标"] == "日常筹备"
    assert train_config["允许消耗精力领奖"] is True
    assert train_config["城市地产"] is False and train_config["邮件"] is False
    coffee = runtime.coffee_config(SpSettings())
    assert coffee["领取次数"] == COFFEE_AUTO_CLAIMS
    assert coffee["领取次数"] != 0
    for removed_key in ("通关后进入下一关", "当前关为末关", "末关额外次数"):
        assert removed_key not in coffee
    assert coffee["总超时（秒）"] == 1800
    assert coffee["Exit After Task"] is False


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
    assert len(config["onetime_tasks"]) == 3
    assert config["my_app"] == ["sp_engine.preview", "Preview"]
    for key in engine_config.TASK_CLASSES:
        assert engine_config.load_task_class(key) is not None
    assert engine_config.task_mode("sp_coffee") == "coffee"
    assert engine_config.task_mode("sp_estate") == "module:estate"

    # 上游任务默认配置包含一键日常的所有模块与咖啡工坊设置。
    import inspect

    import sp_engine.tasks.ActivityTask as activity_module
    import sp_engine.tasks.DailyUnifiedTask as daily_module

    import sp_engine.daily_flow.modules.training_run as training_run_module

    daily_src = inspect.getsource(daily_module)
    for key in ("城市地产", "邮件", "城中漫游/足迹", "侦探行令", "保存执行报告"):
        assert key in daily_src, key
    assert "历练目标" in inspect.getsource(training_run_module)
    activity_src = inspect.getsource(activity_module)
    assert "领取次数" in activity_src and "CoffeeTask" in activity_src
    # 上游 DailyUnifiedTask 支持「保存执行报告」键（GardenPilot 固定设为 False）。
    assert "保存执行报告" in daily_src
    # GardenPilot 兼容区：历练实时自动倍率与咖啡自动领取哨兵。
    from sp_engine.daily_flow import reward_budget

    from garden_pilot.sp.settings import COFFEE_AUTO_CLAIMS, TRAINING_AUTO_RATE

    assert training_run_module.AUTO == TRAINING_AUTO_RATE
    assert training_run_module.auto_limit(120) == 60
    assert training_run_module.auto_limit(45) == 30
    assert training_run_module.auto_limit(25) is None
    # 上游 v0.0.35 的历练改进已合入（不采用上游的预算/预留续战，保留余额加倍率）。
    assert training_run_module.NEAR_SECONDS == 60
    assert training_run_module.ENERGY_REGEN_MAX == 2
    from sp_engine.daily_flow.modules import training_reward_vision

    assert callable(training_reward_vision.glow_marker)
    assert callable(training_reward_vision.key_inside)
    # 2026-12-25 移植上游 v0.0.37：战斗/历练识别、漫游到账、咖啡领奖重读与按培养目标选副本。
    from garden_pilot.sp.assets import ASSETS_DIR, VENDOR_ENGINE_DIR
    from sp_engine.daily_flow.modules import combat, fight_icon, finisher, qte, training_goal, daily_training

    assert training_run_module.ENTRANCE_WAIT == 5
    assert callable(training_run_module.regenerated)
    assert training_run_module.regenerated(30, 32) is True
    assert training_run_module.regenerated(30, 33) is False
    assert training_run_module.regenerated(30, 29) is False
    assert "energy_refill" not in inspect.getsource(training_run_module)
    assert not (VENDOR_ENGINE_DIR / "daily_flow" / "modules" / "energy_refill.py").exists()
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
    assert callable(getattr(daily_training.DailyTraining, "_run_by_goal", None))
    assert training_run_module.TargetUnavailable.__name__ in inspect.getsource(
        daily_training.DailyTraining._run_by_goal
    )
    templates = ASSETS_DIR / "templates"
    for name in (
        "sp_auto_fight_icon_1920x1080_38_258.png",
        "sp_auto_fight_simple_1920x1080_1814_497.png",
        "sp_auto_fight_single_1920x1080_222_259.png",
        "sp_auto_fight_slash_1920x1080_234_260.png",
        "sp_auto_combat_e_small_1920x1080_1760_891.png",
    ):
        assert (templates / name).is_file(), name
    from sp_engine.daily_flow.modules import roam, coffee_reward
    from sp_engine import estate_live, config as sp_config

    assert callable(roam.Arrival) and roam.SWEPT == "swept"
    assert coffee_reward.REREADS == 6 and callable(coffee_reward._claimable)
    assert "why" in inspect.signature(coffee_reward.read_reward).parameters
    assert "read(why=why)" in inspect.getsource(coffee_reward.claim_once)
    for name in ("goal_scroll", "option_scroll", "center_cursor", "view_turn", "run"):
        assert callable(getattr(estate_live.LiveInput, name, None)), name
    assert sp_config.host_input_ready(None) is True
    # 上游 v0.0.35 的战斗统一：闪避选项改名，提示复发重装甲与遮挡复核。
    from sp_engine.daily_flow.modules import combat

    assert combat.OPTIONAL["dodge"] == "Shift 闪避（时缓中央闪避提示）"
    assert combat.OPTIONAL["parry"] == "右键格挡（时缓中央化解提示）"
    assert combat.RENAMED["Shift 闪避（需本地预警模板）"] == combat.OPTIONAL["dodge"]
    assert combat.PROMPT_REARM < combat.PROMPT_RENEW
    assert callable(getattr(combat.Player, "_dim_objective", None))
    # 上游 v0.0.35 的地产与城中漫游改动。
    from sp_engine import estate_run

    for name in ("_accrual_ok", "_grown", "_bonus_paid"):
        assert callable(getattr(estate_run, name, None)), name
    from sp_engine.daily_flow.modules import roam_paging

    assert roam_paging.SCROLL_ENABLED is False
    from sp_engine import resolution

    assert callable(resolution.scale_point) and callable(resolution.source_size)
    assert resolution.scale_point((960, 540), (1920, 1080)) == (960, 540)
    assert reward_budget.AUTO == COFFEE_AUTO_CLAIMS
    assert reward_budget.claim_allowed({"领取次数": COFFEE_AUTO_CLAIMS}, 20, 20) is True
    assert reward_budget.claim_allowed({"领取次数": COFFEE_AUTO_CLAIMS}, 0, 20) is False
    from sp_engine.daily_flow.modules import coffee_reward

    assert coffee_reward.Reward("insufficient", 15, 0, None, 0).state == "insufficient"

    # GardenPilot 兼容区：后台键鼠（参考异环）。失焦不再中止读帧与窗口消息点击；
    # 真实键鼠仍要求前台；点击走 WM_ACTIVATE/WM_MOUSEMOVE/按下/抬起，Esc 投递窗口消息。
    from sp_engine import estate_live
    from sp_engine.daily_flow.window_retry import INTERRUPTIONS, WindowTemporarilyBlocked

    assert not hasattr(estate_live, "MANUAL_KEYS")
    native = object.__new__(estate_live.LiveInput)
    native.target = 12345
    native.size = (1920, 1080)
    native.point = None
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
    from sp_engine import estate_run
    from sp_engine.estate import HOME, MENU, View
    from sp_engine.daily_flow.modules import pc_cycle
    from sp_engine.daily_flow.modules.reward_cycle import UnstableEvidence
    from sp_engine.daily_flow.modules.reward_ui import ESC, Snapshot, Target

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
    from garden_pilot.sp.settings import SpSettings
    from garden_pilot.sp.ui import SpPage, daily as sp_daily_ui

    app = _qt_app()
    saved: list[SpSettings] = []
    original_load = sp_daily_ui.load_settings
    original_save = sp_daily_ui.save_settings
    sp_daily_ui.load_settings = lambda: SpSettings()
    sp_daily_ui.save_settings = lambda settings: saved.append(settings)
    page = SpPage()
    try:
        assert [button.text() for button in page.tab_buttons] == [
            "每日任务",
            "周常任务",
        ]
        assert len(page.panels) == 2
        assert page.primary_board is page.daily
        daily_keys = page.daily.selected_keys()
        from garden_pilot import weekly as _weekly

        # 默认未选历练：没有主任务 sp_daily，只有附加任务（周一附带咖啡工坊）。
        assert daily_keys == (
            ["sp_estate", "sp_mail", "sp_roam", "sp_coffee"]
            if _weekly.weekly_due("sp_coffee")
            else ["sp_estate", "sp_mail", "sp_roam"]
        )
        assert page.weekly.selected_keys() == ["sp_coffee"]
        assert not hasattr(page, "coffee")
        options = page.daily.options
        assert page.daily.exit_after_check.isChecked()
        page.daily.exit_after_check.setChecked(False)
        assert saved[-1].exit_after_task is False
        page.daily.exit_after_check.setChecked(True)
        assert saved[-1].exit_after_task is True
        assert set(options.task_checks) == {
            "sp_estate",
            "sp_mail",
            "sp_roam",
            "sp_detective",
        }
        assert set(options.training_checks) == {
            "日常筹备",
            "潜质探索",
            "行装整顿",
            "手法积累",
            "重案回顾",
        }
        assert not any(check.isChecked() for check in options.training_checks.values())
        # 历练选项按运行优先级排列：按培养目标选副本（含子选项）在最上，回退分类与副本在其下。
        training_layout = options.training_by_goal.parentWidget().layout()
        by_goal_index = training_layout.indexOf(options.training_by_goal)
        goal_only_index = training_layout.indexOf(options.training_goal_only)
        detail_index = training_layout.indexOf(options.training_detail)
        grid_index = next(
            index
            for index in range(training_layout.count())
            if (item := training_layout.itemAt(index)).layout() is not None
            and item.layout().indexOf(options.training_checks["日常筹备"]) >= 0
        )
        assert by_goal_index >= 0 and goal_only_index == by_goal_index + 1
        assert by_goal_index < grid_index < detail_index
        assert options.training_detail.isHidden()
        assert options.training_summary() == "不刷"
        assert options.selected_tasks() == ["sp_estate", "sp_mail", "sp_roam"]
        assert page.daily.summary_training.text() == "未选择（不刷）"
        assert page.daily.summary_tasks.text() == "✓ 城市地产　✓ 邮件　✓ 城中漫游/足迹"
        # 已移除授权/倍率/场数/预算/预留控件；战斗方式新增 Shift 闪避。
        for removed in (
            "training_allow",
            "training_multiplier",
            "training_max_runs",
            "training_budget",
            "training_reserve",
        ):
            assert not hasattr(options, removed), removed
        assert options.combat_dodge.isChecked() is True
        options.combat_dodge.setChecked(False)
        assert saved[-1].combat_dodge is False
        options.combat_dodge.setChecked(True)
        # 历练是每日主任务：勾选分类排在第一位，并启用 sp_daily。
        options.training_checks["潜质探索"].setChecked(True)
        assert options.training_detail.isHidden() is False
        assert options.training_dungeon.count() == 1 + 7
        assert options.training_summary() == "潜质探索 · 请选择副本 · 自动按实时精力消耗领奖"
        # 按培养目标选副本：默认关闭；勾选后子选项启用并写入设置；无可用目标时回退到所选分类与副本。
        assert options.training_by_goal.isChecked() is False
        assert options.training_goal_only.isEnabled() is False
        options.training_by_goal.setChecked(True)
        assert saved[-1].training_by_goal is True
        assert saved[-1].training_goal_only is False
        assert options.training_goal_only.isEnabled() is True
        assert options.training_summary() == (
            "按培养目标选副本（全部材料）· 回退 潜质探索 · 请选择副本 · 自动按实时精力消耗领奖"
        )
        options.training_goal_only.setChecked(True)
        assert saved[-1].training_goal_only is True
        assert options.training_summary() == (
            "按培养目标选副本（仅当前危情等级材料）· 回退 潜质探索 · 请选择副本 · 自动按实时精力消耗领奖"
        )
        options.training_by_goal.setChecked(False)
        assert saved[-1].training_by_goal is False and saved[-1].training_goal_only is False
        assert options.training_goal_only.isEnabled() is False
        assert options.training_goal_only.isChecked() is False
        assert options.training_summary() == "潜质探索 · 请选择副本 · 自动按实时精力消耗领奖"
        assert options.selected_tasks() == [
            "sp_training",
            "sp_estate",
            "sp_mail",
            "sp_roam",
        ]
        assert saved and saved[-1].daily_tasks == ["sp_training"]
        assert saved[-1].extra_tasks == ["sp_estate", "sp_mail", "sp_roam"]
        assert saved[-1].training_target == "潜质探索"
        assert page.daily._enabled_tasks() == [
            "sp_training",
            "sp_estate",
            "sp_mail",
            "sp_roam",
        ]
        keys = page.daily.selected_keys()
        assert keys[:4] == ["sp_daily", "sp_estate", "sp_mail", "sp_roam"]
        assert ("sp_coffee" in keys) == _weekly.weekly_due("sp_coffee")
        # 附加任务可单独取消/恢复，只影响 extra_tasks。
        options.task_checks["sp_mail"].setChecked(False)
        assert saved[-1].extra_tasks == ["sp_estate", "sp_roam"]
        assert page.daily.selected_keys()[:3] == ["sp_daily", "sp_estate", "sp_roam"]
        options.task_checks["sp_mail"].setChecked(True)
        assert saved[-1].extra_tasks == ["sp_estate", "sp_mail", "sp_roam"]
        options.training_checks["行装整顿"].setChecked(True)
        assert not options.training_checks["潜质探索"].isChecked()
        assert saved[-1].training_target == "行装整顿"
        assert options.training_dungeon.count() == 1 + 4
        # 取消全部分类回到不刷：移除主任务，附加任务照常保留。
        options.training_checks["行装整顿"].setChecked(False)
        assert options.selected_tasks() == ["sp_estate", "sp_mail", "sp_roam"]
        assert saved[-1].daily_tasks == [] and saved[-1].training_target == "不刷"
        assert options.training_detail.isHidden()
        assert "sp_daily" not in page.daily.selected_keys()
        # 运行台流程：主任务历练先执行，完成后附加任务逐个推进，单个任务结束只收尾当前步骤。
        options.training_checks["潜质探索"].setChecked(True)
        page.daily.set_running(True)
        assert page.daily._run_step_keys == [
            "sp_training",
            "sp_estate",
            "sp_mail",
            "sp_roam",
        ] + (["sp_coffee"] if _weekly.weekly_due("sp_coffee") else [])
        assert page.daily._current_step == "sp_training"
        page.daily.set_status("当前模块：历练 · 纯化实验")
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_training"] == "done"
        assert page.daily._current_step is None
        page.daily.set_status("启动引擎")
        page.daily.set_status("城市地产")
        assert page.daily._current_step == "sp_estate"
        page.daily.set_status("已完成")
        assert page.daily._step_states["sp_estate"] == "done"
        page.daily.set_status("邮件")
        page.daily.set_status("失败：邮件核验超时")
        assert page.daily._step_states["sp_mail"] == "failed"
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
        page.deleteLater()
        app.processEvents()


def check_sp_module_specs() -> None:
    from garden_pilot.modules import REGISTRY
    from garden_pilot.modules.sp import SP_DAILY_KEYS, SP_TASKS
    from garden_pilot.task_spec import TaskSpec
    from garden_pilot.weekly import runs_on_weekday

    module = REGISTRY.get("sp")
    assert [spec.key for spec in SP_TASKS] == [
        "sp_daily",
        "sp_estate",
        "sp_mail",
        "sp_training",
        "sp_roam",
        "sp_detective",
        "sp_coffee",
    ]
    assert module.daily_entry() == "sp_daily"
    assert module.daily_label() == "白银之城每日"
    assert module.daily_group_keys() == SP_DAILY_KEYS
    assert "sp_coffee" in SP_DAILY_KEYS
    import garden_pilot.sp.settings as sp_settings_module
    import garden_pilot.weekly as weekly_module

    original_runs = weekly_module.weekly_due
    original_load = sp_settings_module.load_settings

    def _fake_runs(key, weekday=None):
        return key == "sp_coffee" and (weekday is None or weekday == 0)

    sp_settings_module.load_settings = lambda **kwargs: sp_settings_module.SpSettings(
        extra_tasks=["sp_mail", "sp_roam"]
    )
    weekly_module.weekly_due = _fake_runs
    try:
        assert module.daily_expansion("sp_daily") == ["sp_mail", "sp_roam", "sp_coffee"]
        assert module.daily_expansion("sp_estate") == []
        from garden_pilot.orchestration.plan import build_plan_groups

        assert build_plan_groups(["sp_daily"]) == [
            ("worker", ["sp_mail", "sp_roam", "sp_coffee"])
        ]
    finally:
        weekly_module.weekly_due = original_runs
    weekly_module.weekly_due = lambda key, weekday=None: False
    try:
        assert module.daily_expansion("sp_daily") == ["sp_mail", "sp_roam"]
        # 历练主任务未启用时，页面只传附加任务 keys，同样编成一个 worker 步骤。
        assert build_plan_groups(["sp_mail", "sp_roam"]) == [
            ("worker", ["sp_mail", "sp_roam"])
        ]
    finally:
        weekly_module.weekly_due = original_runs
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
    assert module.task_class("sp_daily") is not None
    assert module.task_class("sp_coffee") is not None
    from garden_pilot.modules.base import RunContext

    ctx = RunContext(game=module.profile, capture=None, input=None)
    task = module.build_task("sp_daily", ctx)
    assert task.key == "sp_daily" and task.name == "白银之城每日"
    coffee_task = module.build_task("sp_coffee", ctx)
    assert coffee_task.key == "sp_coffee" and coffee_task.name == "白银之城-咖啡工坊"
    assert coffee_task.group == "周常任务"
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
    assert [button.text() for button in page.tab_buttons] == [
        "每日任务",
        "周常任务",
    ]
    assert len(page.panels) == 2
    assert module.board_for_keys(page, ["sp_coffee"]) is page.panels[1]
    assert module.board_for_keys(page, ["sp_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_daily", "sp_estate", "sp_coffee"]) is page.panels[0]
    assert module.board_for_keys(page, ["sp_estate", "sp_mail"]) is page.panels[0]
    for key in ("sp_estate", "sp_mail", "sp_roam", "sp_detective"):
        assert module.task_class(key) is not None, key
    _qt_app().processEvents()
    page.deleteLater()


def check_sp_training_entry_energy() -> None:
    """历练入场精力：宽幅读取防首位截断、自然恢复容差与入场补读判定。"""
    from sp_engine.daily_flow.modules import training_run, training_vision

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
            lambda task, frame, x: 187 if x == 1623 else (165 if x == 1571 else None)
        )
        assert training_vision._entry_balance(None, None) == 187
        assert training_vision._list_balance(None, None) == 165
        training_vision._balance_span = lambda task, frame: 201
        training_vision._balance = lambda task, frame, x: 98
        assert training_vision._entry_balance(None, None) == 201
        assert training_vision._list_balance(None, None) == 201
    finally:
        training_vision._balance_span, training_vision._balance = old_span, old_balance
    # 目标页识别与入场页识别都改用宽幅优先读数。
    import inspect

    from sp_engine.daily_flow.modules import training_targets

    assert "_list_balance(" in inspect.getsource(training_targets.recognize)
    assert "_entry_balance(" in inspect.getsource(training_run._difficulty)
    assert "历练入场核对" in inspect.getsource(training_run.execute)


def check_sp_estate_reaccrual() -> None:
    """普通收益清零后立即重新累计（子会话实机显示 3 / 0）时，城市地产仍能核验到账并返回。"""
    from garden_pilot.sp import engine_config

    engine_config.prepare_paths()
    from sp_engine import estate_run
    from sp_engine.estate import ESTATE, View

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
    assert estate_run._reaccrued_ok((0, 0), rates, 1.5) is True
    assert estate_run._reaccrued_ok((3, 0), rates, 1.5) is True
    assert estate_run._reaccrued_ok((90, 0), rates, 1.5) is False
    assert estate_run._reaccrued_ok((0, 3), (300, 0), 1.5) is False
    assert estate_run._reaccrued_ok((None, 0), rates, 1.5) is False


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
    check_sp()
