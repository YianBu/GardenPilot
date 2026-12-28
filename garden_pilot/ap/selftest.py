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
    from garden_pilot.ap.assets import ASSETS_DIR, VENDOR_DIR, VENDOR_ENGINE_DIR, ap_assets_ready

    assert ap_assets_ready()
    assert (VENDOR_ENGINE_DIR / "tasks" / "onetime" / "daily_task.py").is_file()
    assert (VENDOR_ENGINE_DIR / "tasks" / "onetime" / "home_daily_task.py").is_file()
    assert (VENDOR_ENGINE_DIR / "tasks" / "onetime" / "commission_daily_task.py").is_file()
    assert (VENDOR_ENGINE_DIR / "tasks" / "onetime" / "claim_daily_task.py").is_file()
    assert (VENDOR_ENGINE_DIR / "tasks" / "onetime" / "home_order_task.py").is_file()
    assert (VENDOR_ENGINE_DIR / "compat_child_session" / "__init__.py").is_file()
    assert (VENDOR_DIR / "_shims" / "json5.py").is_file()
    assert (VENDOR_DIR / "LICENSE").is_file()
    assert (VENDOR_DIR / "NOTICE.md").is_file()
    assert len(list((ASSETS_DIR / "templates").glob("*.png"))) >= 50
    from garden_pilot.ap.launcher import LOGIN_TEMPLATE, MAIN_TEMPLATE

    assert LOGIN_TEMPLATE.is_file() and MAIN_TEMPLATE.is_file()
    assert (ASSETS_DIR / "home").is_dir()
    assert (ASSETS_DIR / "lang").is_dir()
    assert (ASSETS_DIR / "ocr_fix").is_dir()


def check_ap_settings() -> None:
    from garden_pilot.ap.settings import (
        CORE_TASK_KEYS,
        DAILY_TASK_KEYS,
        EXTRA_TASK_KEYS,
        SEED_KEYS,
        ApSettings,
        load_settings,
        save_settings,
    )

    assert DAILY_TASK_KEYS == (
        "ap_home_daily",
        "ap_commission_daily",
        "ap_claim_daily",
        "ap_home_order",
    )
    assert CORE_TASK_KEYS == ("ap_commission_daily",)
    assert EXTRA_TASK_KEYS == (
        "ap_home_daily",
        "ap_claim_daily",
        "ap_home_order",
    )
    assert len(SEED_KEYS) == 12
    defaults = ApSettings()
    assert defaults.daily_tasks == ["ap_commission_daily"]
    assert defaults.extra_tasks == [
        "ap_home_daily",
        "ap_claim_daily",
        "ap_home_order",
    ]
    assert defaults.home_auto_buy_seeds is False
    assert defaults.home_auto_add_seeds is False
    assert defaults.home_shiny_treasure is False
    assert defaults.commission_target == "银光闪闪"
    assert defaults.order_auto_craft is True
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "ap.json"
        loaded = load_settings(path)
        assert loaded == defaults
        assert path.is_file()
        custom = ApSettings(
            daily_tasks=["ap_commission_daily", "ap_home_daily", "bogus"],
            extra_tasks=["ap_home_daily", "ap_home_order", "bogus"],
            home_auto_buy_seeds=1,
            home_seeds=["红茄种子", "不存在"],
            home_auto_add_seeds=True,
            home_shiny_treasure=True,
            commission_target="祖灵战歌",
            commission_in_game_auto=True,
            order_submit_normal=True,
            order_use_kiln=True,
            order_auto_craft=False,
        )
        save_settings(custom, path)
        loaded = load_settings(path)
        assert loaded.daily_tasks == ["ap_commission_daily"]
        assert loaded.extra_tasks == ["ap_home_daily", "ap_home_order"]
        assert loaded.home_auto_buy_seeds is True
        assert loaded.home_seeds == ["红茄种子"]
        assert loaded.commission_target == "祖灵战歌"
        assert loaded.order_auto_craft is False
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
        assert legacy.extra_tasks == ["ap_home_daily", "ap_home_order"]
        path.write_text('{"home_auto_buy_seeds": "false", "commission_target": "未知"}', encoding="utf-8")
        loaded = load_settings(path)
        assert loaded.home_auto_buy_seeds is False
        assert loaded.commission_target == ""
        path.write_text("not json", encoding="utf-8")
        assert load_settings(path) == defaults


def check_ap_engine() -> None:
    from garden_pilot.ap import engine_config, runtime
    from garden_pilot.ap.settings import ApSettings

    engine_config.prepare_paths()
    config = engine_config.build_engine_config()
    assert config["use_gui"] is False
    assert config["check_mutex"] is False
    assert Path(config["config_folder"]).is_absolute()
    assert Path(config["template_matching"]["template_folder"]).is_dir()
    assert config["windows"]["exe"] == ["AzurPromilia.exe", "AzurPromiliaJP.exe"]
    assert config["windows"]["hwnd_class"] == "UnityWndClass"
    assert len(config["onetime_tasks"]) >= 8
    assert config["my_app"] == ["ap_engine.globals", "Globals"]

    for key in engine_config.TASK_CLASSES:
        task_class = engine_config.load_task_class(key)
        assert task_class is not None

    from ap_engine.data.char_templates import BUILTIN_CHAR_PORTRAITS_DIR, load_builtin_char_templates
    from ap_engine.image.team_portraits import PORTRAIT_SIZE, portrait_score
    import json

    portraits = load_builtin_char_templates()
    index = json.loads((BUILTIN_CHAR_PORTRAITS_DIR / "index.json").read_text(encoding="utf-8"))
    assert len(portraits) == len(index) and sum(p.char_name == "Starborn" for p in portraits) >= 2
    assert all(p.image.shape == (PORTRAIT_SIZE, PORTRAIT_SIZE, 4) for p in portraits)
    assert all(portrait_score(p.image[:, :, :3], p.image) > .99 for p in portraits)

    from ap_engine.core.base_game_task import BaseGameTask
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
        home_seeds=["红茄种子", "云棉种子"],
        home_auto_add_seeds=True,
        home_shiny_treasure=True,
        commission_in_game_auto=True,
        order_submit_normal=True,
        order_use_kiln=True,
        order_auto_craft=False,
    )
    configs = runtime.task_configs(settings)
    daily = configs["DailyTask"]
    # 核心一键日常只跑委托每日；附加任务由各自任务类执行。
    assert daily["委托每日"] is True
    assert daily["家园每日"] is False
    assert daily["每日收菜"] is False and daily["一键家园订单"] is False
    assert daily["更新背包库存"] is False
    assert daily["生成汇总文件"] is False and daily["自动打开汇总文件"] is False
    without_core = runtime.task_configs(ApSettings(daily_tasks=[], extra_tasks=["ap_home_daily"]))
    assert without_core["DailyTask"]["委托每日"] is False
    home = configs["HomeDailyTask"]
    assert home["自动孵蛋"] is False
    assert home["自动买种子"] is True and home["自动添加种子"] is True
    assert home["闪亮奇珍"] is True
    seeds = configs["SeedShopTask"]
    assert seeds["红茄种子"] is True and seeds["云棉种子"] is True
    assert seeds["金麦种子"] is False
    assert configs["CommissionDailyTask"]["使用游戏内自动战斗"] is True
    # 每日收菜不删除已读邮件：固定关闭上游默认开启的「删除已读邮件」。
    assert configs["ClaimDailyTask"]["删除已读邮件"] is False
    assert configs["HomeOrderTask"]["提交普通订单"] is True
    assert configs["HomeOrderTask"]["自动开始制作并提交"] is False
    for values in configs.values():
        assert values["Exit After Task"] is False

    # 没有勾选种子时自动买种子不启用。
    no_seed = runtime.task_configs(ApSettings(home_auto_buy_seeds=True, home_seeds=[]))
    assert no_seed["HomeDailyTask"]["自动买种子"] is False
    assert all(value is False for value in no_seed["SeedShopTask"].values())


def check_ap_page() -> None:
    from garden_pilot.ap.settings import ApSettings
    from garden_pilot.ap.ui import ApPage, daily as ap_daily_ui
    from garden_pilot.ap.ui.daily import ApDailyRunPage
    from garden_pilot.ap.ui.home import ApHomePage

    app = _qt_app()
    saved: list[ApSettings] = []
    original_load = ap_daily_ui.load_settings
    original_save = ap_daily_ui.save_settings
    ap_daily_ui.load_settings = lambda: ApSettings()
    ap_daily_ui.save_settings = lambda settings: saved.append(settings)
    page = ApPage()
    try:
        assert [button.text() for button in page.tab_buttons] == [
            "日常任务",
            "周常任务",
            "家园",
        ]
        assert len(page.panels) == 3
        assert page.daily is not page.panels[1]
        assert page.primary_board is page.daily
        assert page.daily.selected_keys() == [
            "ap_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_order",
        ]
        assert isinstance(page.daily, ApDailyRunPage)
        assert isinstance(page.home, ApHomePage)
        assert page.home.selected_keys() == ["ap_home_daily"]
        assert page.weekly.selected_keys() == []
        options = page.daily.options
        assert page.daily.exit_after_check.isChecked()
        page.daily.exit_after_check.setChecked(False)
        assert saved[-1].exit_after_task is False
        page.daily.exit_after_check.setChecked(True)
        assert saved[-1].exit_after_task is True
        assert set(options.extra_checks) == {
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_order",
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
        assert options.selected_tasks() == [
            "ap_commission_daily",
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_order",
        ]
        assert "委托每日（基础材料 · 银光闪闪）" in options.summary_labels()
        # 附加任务按配置切换：取消后不再出现在运行键里。
        options.extra_checks["ap_home_order"].setChecked(False)
        assert options.selected_tasks() == [
            "ap_commission_daily",
            "ap_home_daily",
            "ap_claim_daily",
        ]
        assert page.daily.selected_keys() == [
            "ap_daily",
            "ap_home_daily",
            "ap_claim_daily",
        ]
        assert saved and saved[-1].extra_tasks == [
            "ap_home_daily",
            "ap_claim_daily",
        ]
        options.extra_checks["ap_home_order"].setChecked(True)
        # 委托分类互斥：勾选另一类会自动取消原分类并切换关卡列表。
        options.commission_checks["daily_boss"].setChecked(True)
        assert options.commission_checks["daily_boss"].isChecked()
        assert not options.commission_checks["daily_material"].isChecked()
        assert options.commission_combo.count() == 7
        assert options.commission_combo.currentData() == "无惧之战砧"
        assert saved and saved[-1].commission_target == "无惧之战砧"
        assert saved[-1].daily_tasks == ["ap_commission_daily"]
        # 取消全部分类后不执行委托每日，附加任务仍作为独立任务运行。
        options.commission_checks["daily_boss"].setChecked(False)
        assert "ap_commission_daily" not in options.selected_tasks()
        assert saved[-1].daily_tasks == []
        assert options.commission_detail.isHidden()
        assert page.daily.selected_keys() == [
            "ap_home_daily",
            "ap_claim_daily",
            "ap_home_order",
        ]
        options.commission_checks["daily_material"].setChecked(True)
        assert "ap_commission_daily" in options.selected_tasks()
        assert options.commission_combo.currentData() == "银光闪闪"
        assert page.daily.selected_keys()[0] == "ap_daily"
        assert len(page.home.seed_checks) == 12
        # 运行台状态映射：委托每日先收尾，附加任务依次推进，单个任务「已完成」不会提前结束整个流程。
        page.daily.set_running(True)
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
        page.daily.set_status("一键家园订单")
        page.daily.set_status("已完成")
        page.daily.set_running(False)
        page.daily.set_status("已完成")
        assert all(
            state == "done" for state in page.daily._step_states.values()
        )
        page.daily.append_log("测试日志")
        assert "测试日志" in page.daily.log_view.toPlainText()
        page.home.set_running(True)
        page.home.set_running(False)
        page.weekly.set_status("空闲")
    finally:
        ap_daily_ui.load_settings = original_load
        ap_daily_ui.save_settings = original_save
        page.deleteLater()
        app.processEvents()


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
        "ap_home_order",
    ]
    assert module.daily_entry() == "ap_daily"
    assert module.daily_label() == "蓝色星原每日"
    assert module.daily_group_keys() == AP_DAILY_KEYS
    # 每日入口按配置展开附加任务（与异环一致）。
    from garden_pilot.ap import settings as ap_settings_module
    from garden_pilot.ap.settings import ApSettings

    original_loader = ap_settings_module.load_settings
    ap_settings_module.load_settings = lambda **kwargs: ApSettings(
        extra_tasks=["ap_home_daily", "ap_home_order"]
    )
    try:
        assert module.daily_expansion("ap_daily") == ["ap_home_daily", "ap_home_order"]
        assert module.daily_expansion("ap_home_daily") == []
        ap_settings_module.load_settings = lambda **kwargs: ApSettings(extra_tasks=[])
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
    assert module.task_class("ap_home_order") is not None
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
    assert [button.text() for button in page.tab_buttons] == ["日常任务", "周常任务", "家园"]
    assert module.board_for_keys(page, ["ap_home_daily"]) in page.panels
    assert module.board_for_keys(page, ["ap_daily"]) is page.panels[0]
    # 每日展开后的附加任务一起执行时仍定位到每日页。
    assert module.board_for_keys(page, ["ap_daily", "ap_home_daily"]) is page.panels[0]
    assert module.board_for_keys(page, ["ap_home_order"]) is page.panels[2]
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
    from ap_engine.core.base_mixin.framework_override_mixin import FrameworkOverrideMixin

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
    from ap_engine.home.reading import ratio_candidates
    from ap_engine.interaction.game_interaction import GameInteraction

    assert ratio_candidates("0/60") == [("0", 60)]
    # OCR 把斜杠读成 1 时仍应能给出可核对的候选读法。
    assert any(
        current.isdecimal() and int(current) < total == 60
        for current, total in ratio_candidates("0160")
    )
    assert ratio_candidates("O/6O") == [("0", 60)]
    assert ratio_candidates("0/0") == []

    # 家园订单看板：卡片右上角刷新按钮坐标固定；普通（tier 1）材料不足的订单会被点刷新。
    import numpy as np

    import ap_engine.home.orders.board as board_mod
    from ap_engine.home.planner import Order, plan_items
    from ap_engine.image.home_order_board import Card as OrderCard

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
    tier1_card = OrderCard(793, 323, 1, False)
    real_board_row = board_mod.board_row
    real_reference = board_mod.reference_frame
    real_recognize = board_mod.recognize
    real_ratios = board_mod.ratio_candidates

    def _fake_recognize(task, crops):
        if crops and crops[0].shape[0] == 45:
            return ["材料不足"]
        if crops and crops[0].shape[0] == 39:
            if crops[0].shape[1] == 37:
                return [str(6 - len(task.clicks)), ""]
            return ["0/25", "0/83"]
        return ["1/15" if crop.shape[0] == 29 else "" for crop in crops]

    board_mod.board_row = lambda image: [tier1_card]
    board_mod.reference_frame = lambda frame: frame
    board_mod.recognize = _fake_recognize
    board_mod.ratio_candidates = lambda text: [("0", int(text.split("/")[1]))] if "/" in text else []
    try:
        board = board_mod.OrderBoard(fake_task)
        assert board.refresh_infeasible({}, max_count=1) == 1
    finally:
        board_mod.board_row = real_board_row
        board_mod.reference_frame = real_reference
        board_mod.recognize = real_recognize
        board_mod.ratio_candidates = real_ratios
    assert fake_task.clicks and fake_task.clicks[0][0] == tier1_card.refresh_button, fake_task.clicks
    assert any("刷新后重新检查提交按钮" in line for line in fake_task.logs)
    # 连续三帧无回执、重启仍是同一余额时，合计只能提交一次。
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from garden_pilot import weekly

    ready = OrderCard(793, 323, 1, True)
    with (TemporaryDirectory() as folder,
          patch.object(weekly, "LOG_DIR", Path(folder)),
          patch.object(board_mod, "board_row", return_value=[ready])):
        task = _FakeOrderBoardTask()
        for _ in range(2):
            board = board_mod.OrderBoard(task)
            board._count = lambda image: 3
            try:
                board._submit(ready, 3, None)
                raise AssertionError("剩余订单数没变不能算成功")
            except (board_mod.HomeReadError, RuntimeError):
                pass
        assert len(task.clicks) == 1
        counts = iter([2, 1])
        board._count = lambda image: next(counts)
        assert board._submit(ready, 2, None)[0]
        assert len(task.clicks) == 2
    # 家园每日不再进入孵化界面。
    home_daily = (
        Path(__file__).resolve().parent
        / "vendor"
        / "ap_engine"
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

    import ap_engine.interaction.game_interaction as gi

    cursor = [(5, 5)]
    events = []

    class _Window:
        hwnd = 0x1234
        top_hwnd = 0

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
    real_get, real_set = gi.win32api.GetCursorPos, gi.win32api.SetCursorPos
    real_c2s = gi.win32gui.ClientToScreen
    real_s2c = gi.win32gui.ScreenToClient
    try:
        gi.win32api.GetCursorPos = lambda: cursor[0]
        gi.win32api.SetCursorPos = lambda point: (cursor.__setitem__(0, tuple(point)), events.append(("cursor", tuple(point))))
        gi.win32gui.ClientToScreen = lambda hwnd, point: (100 + point[0], 200 + point[1])
        gi.win32gui.ScreenToClient = lambda hwnd, point: (point[0] - 100, point[1] - 200)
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
    finally:
        gi.win32api.GetCursorPos, gi.win32api.SetCursorPos = real_get, real_set
        gi.win32gui.ClientToScreen = real_c2s
        gi.win32gui.ScreenToClient = real_s2c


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
