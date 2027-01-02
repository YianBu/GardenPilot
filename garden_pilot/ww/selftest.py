"""鸣潮（WW）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..selftest_kit import qt_app as _qt_app



def check_ww() -> None:
    """WuWa package split: paths, settings, bridge helpers and offscreen UI."""
    import tempfile
    from datetime import datetime

    from garden_pilot import daily_bridge
    from garden_pilot.ww import (
        DEFAULT_SETTINGS,
        ENGINE_DIR,
        FARM_CULTIVATION,
        FARM_FORGERY,
        FARM_SIMULATION,
        FARM_TACET,
        GAME_START_TIMEOUT,
        RUNTIME_DIR,
        load_settings,
        prepare_configs,
        save_settings,
        should_check_weekly_garden,
    )
    from garden_pilot.ww import bridge
    from garden_pilot.ww import settings as ww_settings
    from garden_pilot.ww.runtime import WwEngineWorker
    from garden_pilot.runner import GardenRunner as LegacyGardenRunner
    from garden_pilot.ww.runner import GardenRunner

    assert ENGINE_DIR == GARDEN_DIR / "garden_pilot" / "ww" / "engine"
    assert RUNTIME_DIR == GARDEN_DIR / "garden_pilot" / "runtime"
    assert daily_bridge.ENGINE_DIR == ENGINE_DIR
    assert daily_bridge.RUNTIME_DIR == RUNTIME_DIR
    assert daily_bridge.GAME_START_TIMEOUT == GAME_START_TIMEOUT == 900
    assert (ENGINE_DIR / "config.py").is_file()
    assert (ENGINE_DIR / "assets" / "echo_model" / "echo.onnx").is_file()
    assert (RUNTIME_DIR / "gpcore" / "__init__.py").is_file()
    assert (RUNTIME_DIR / "pyappify" / "__init__.py").is_file()
    assert LegacyGardenRunner is GardenRunner

    assert should_check_weekly_garden(datetime(2026, 12, 14, 9, 0)) is True
    assert should_check_weekly_garden(datetime(2026, 12, 18, 9, 0)) is True
    assert bridge._stage_text("wait main") == "等待进入大世界"
    assert bridge._stage_text("in main") == "已进入大世界"
    assert bridge._stage_text("Checking daily activity after claiming rewards") == "检查日常活跃度（声骸箱子）"
    assert bridge._stage_text("Using one Echo box") == "使用声骸箱子"
    # 版本活动赠礼已移除：旧文案不再翻译，保持原样透传。
    assert bridge._stage_text("check version rewards") == "check version rewards"
    assert bridge._log_text("Used one Echo box and verified its consumption.") == "已使用一个声骸箱子并确认消耗"
    assert bridge._log_text("Claiming event gift: 签到赠礼") == "Claiming event gift: 签到赠礼"
    assert bridge._log_text("Skipping event gifts: boom") == "Skipping event gifts: boom"
    assert bridge._log_text("Skipping version mail: boom") == "Skipping version mail: boom"
    assert bridge._log_text("Game update completed; the game will restart") == "游戏更新完成，即将重启"
    echo_box_templates = (
        "echo_box_item_1", "echo_box_item_2", "echo_box_item_3", "echo_box_item_4",
        "echo_box_item_5", "echo_box_item_6", "echo_box_item_7", "echo_box_item_1_selected",
        "echo_box_sidebar_anchor", "echo_box_special_normal", "echo_box_special_hover",
        "echo_box_special_selected",
    )
    template_names = {
        "_".join(path.name.split("_")[:-3])
        for path in (ENGINE_DIR / "assets" / "templates").glob("echo_box_*.png")
    }
    for name in echo_box_templates:
        assert name in template_names, name
    assert bridge._log_text("wait_login") == "等待登录界面"
    assert bridge._log_text("Click Start Game!") == "点击开始游戏"
    assert bridge._log_text("Daily Task Completed") == "每日任务已完成"
    assert bridge._is_noisy_log("angle: 1")
    assert bridge._engine_error_text("Start task failed: boom") == "任务启动失败：boom"
    assert bridge._wants_raw_log_line("2026 ERROR boom")
    assert not bridge._wants_raw_log_line("windows_graphics: frame")
    assert bridge._FARM_LABELS[FARM_CULTIVATION] == "培养目标"
    assert bridge._FARM_LABELS[FARM_TACET] == "凝素领域（声骸）"
    assert bridge._FARM_LABELS[FARM_FORGERY] == "铸境研炼"
    assert bridge._FARM_LABELS[FARM_SIMULATION] == "模拟领域"
    assert bridge.WINDOW_SIZE == (1920, 1080)
    assert callable(bridge.ensure_window_size) and callable(bridge._watch_game_window_size)
    engine_config_text = (ENGINE_DIR / "config.py").read_text(encoding="utf-8")
    assert "'resize_to': [(1920, 1080)" in engine_config_text

    # 窗口中“最大化”判断走 user32.IsZoomed：pywin32 的 win32gui 没有 IsZoomed，
    # 之前调用它抛 AttributeError 被吞掉，导致异环窗口一直调不到 1920x1080。
    import inspect as _window_inspect

    from garden_pilot import window as window_module

    assert callable(window_module.watch_game_window_size)
    assert callable(window_module.ensure_game_window_size)
    assert callable(window_module._is_zoomed)
    resize_src = _window_inspect.getsource(window_module.GameWindow.resize_client)
    assert "win32gui.IsZoomed" not in resize_src
    assert "_show_title_bar" in resize_src

    with tempfile.TemporaryDirectory(prefix="gp_ww_check_") as temp:
        root = Path(temp)
        old_settings_path = ww_settings.SETTINGS_PATH
        old_config_dir = ww_settings.CONFIG_DIR
        old_week_check = ww_settings.should_check_weekly_garden
        try:
            ww_settings.SETTINGS_PATH = root / "config" / "daily_settings.json"
            ww_settings.CONFIG_DIR = root / "configs"
            assert ww_settings.load_settings() == DEFAULT_SETTINGS
            custom = dict(DEFAULT_SETTINGS)
            custom.update(
                {
                    "farm": FARM_FORGERY,
                    "tacet_index": 7,
                    "forgery_index": 9,
                    "material": "Resonator EXP",
                    "check_garden": True,
                    "merge_echo": True,
                    "farm_4c": True,
                    "echo_box": True,
                    "exit_after": True,
                    "auto_target": False,
                    "use_liberation": False,
                    "switch_healer": False,
                    "iuno_c6": True,
                    "roccia_c6": True,
                    "chisa_dps": True,
                    "suoming_dps": True,
                }
            )
            ww_settings.save_settings(custom)
            assert ww_settings.load_settings()["farm"] == FARM_FORGERY
            ww_settings.should_check_weekly_garden = lambda _now=None: True
            # 旧配置里残留的已移除键应在生成引擎配置时被清掉。
            ww_settings.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            (ww_settings.CONFIG_DIR / "DailyTask.json").write_text(
                json.dumps(
                    {"Claim Version Rewards": True, "Farm Nightmare Nest for Daily Echo": 1},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            ww_settings.prepare_configs(custom)
            daily = json.loads(
                (ww_settings.CONFIG_DIR / "DailyTask.json").read_text(encoding="utf-8")
            )
            assert daily["Which to Farm"] == FARM_FORGERY
            assert daily["Which Tacet Suppression to Farm"] == 7
            assert daily["Which Forgery Challenge to Farm"] == 9
            assert daily["Material Selection"] == "Resonator EXP"
            assert daily["Additional Tasks to Run After Daily Task"] == [
                "Check Weekly Garden",
                "Merge Echo If discarded > 1000",
                "Teleport and Farm 4C Echo",
            ]
            assert daily["Exit After Task"] is True
            assert daily["Use Echo Box for Daily Echo"] is True
            assert "Claim Version Rewards" not in daily
            assert "Farm Nightmare Nest for Daily Echo" not in daily
            chars = json.loads(
                (ww_settings.CONFIG_DIR / "Character Config.json").read_text(encoding="utf-8")
            )
            assert all(
                chars[key] is True
                for key in ("Iuno C6", "Roccia C6", "Chisa DPS", "Suoming DPS")
            )
            combat = json.loads(
                (ww_settings.CONFIG_DIR / "AutoCombatTask.json").read_text(encoding="utf-8")
            )
            assert combat["_enabled"] is True
            assert combat["Auto Target"] is False
            assert combat["Use Liberation"] is False
            assert combat["Switch to Healer before and after Combat"] is False
            echo = json.loads(
                (ww_settings.CONFIG_DIR / "FarmEchoTask.json").read_text(encoding="utf-8")
            )
            assert echo["Teleport to Boss"] == "Boss Challenge"
            assert echo["Repeat Farm Count"] == 10000
        finally:
            ww_settings.SETTINGS_PATH = old_settings_path
            ww_settings.CONFIG_DIR = old_config_dir
            ww_settings.should_check_weekly_garden = old_week_check

    # 本周完成标记写入后，每日引擎配置不再附带乐园检查，当周后续几天直接跳过。
    from garden_pilot import weekly as weekly_mod

    with tempfile.TemporaryDirectory(prefix="gp_ww_weekly_") as temp:
        root = Path(temp)
        old_log_dir = weekly_mod.LOG_DIR
        old_config_dir = ww_settings.CONFIG_DIR
        old_week_check = ww_settings.should_check_weekly_garden
        stamp = datetime(2026, 12, 26, 9, 0)
        marker = root / f"weekly_{weekly_mod.week_key(stamp)}_garden.done"
        marker.write_text("2026-12-21 09:00:00\n周积分 6000/6000", encoding="utf-8")
        try:
            weekly_mod.LOG_DIR = root
            ww_settings.CONFIG_DIR = root / "configs"
            ww_settings.should_check_weekly_garden = (
                lambda now=None: weekly_mod.weekly_due("garden", now or stamp)
            )
            assert ww_settings.should_check_weekly_garden() is False
            ww_settings.prepare_configs(dict(custom, check_garden=True))
            daily = json.loads(
                (ww_settings.CONFIG_DIR / "DailyTask.json").read_text(encoding="utf-8")
            )
            assert "Check Weekly Garden" not in daily["Additional Tasks to Run After Daily Task"]
            marker.unlink()
            assert ww_settings.should_check_weekly_garden() is True
            ww_settings.prepare_configs(dict(custom, check_garden=True))
            daily = json.loads(
                (ww_settings.CONFIG_DIR / "DailyTask.json").read_text(encoding="utf-8")
            )
            assert "Check Weekly Garden" in daily["Additional Tasks to Run After Daily Task"]
        finally:
            weekly_mod.LOG_DIR = old_log_dir
            ww_settings.CONFIG_DIR = old_config_dir
            ww_settings.should_check_weekly_garden = old_week_check

    worker = WwEngineWorker("ww_daily", {"farm": FARM_CULTIVATION})
    assert not worker.stop_event.is_set()
    worker.stop()
    assert worker.stop_event.is_set()

    # 鸣潮只能经库洛官方启动器启动：解析 launcher.exe、点「进入游戏」与桥接接入。
    import threading

    from garden_pilot import game_paths
    from garden_pilot.ww import launcher_start

    assert bridge.launch_ww_via_launcher is launcher_start.launch_ww_via_launcher
    with tempfile.TemporaryDirectory(prefix="gp_ww_launcher_") as temp:
        root = Path(temp) / "Wuthering Waves"
        game_exe = root / "Wuthering Waves Game" / "Wuthering Waves.exe"
        game_exe.parent.mkdir(parents=True)
        game_exe.write_bytes(b"MZ")
        assert game_paths._resolve_kuro_launcher(root) is None
        launcher_exe = root / "launcher.exe"
        launcher_exe.write_bytes(b"MZ")
        assert game_paths._resolve_kuro_launcher(root) == str(launcher_exe)
        assert game_paths._resolve_kuro_launcher(game_exe) == str(launcher_exe)
        assert game_paths._resolve_kuro_launcher(launcher_exe) == str(launcher_exe)
        versioned_root = Path(temp) / "Versioned"
        versioned = versioned_root / "3.2.0.2" / "launcher.exe"
        versioned.parent.mkdir(parents=True)
        versioned.write_bytes(b"MZ")
        assert game_paths._resolve_kuro_launcher(versioned_root) == str(versioned)
    size = (1920, 1080)
    start_dets = [("活动公告", 300, 200, 120, 30), ("进入游戏", 1600, 950, 160, 44)]
    picked = launcher_start.pick_button(start_dets, size)
    assert picked == ("start", (1680.0, 972.0), "进入游戏"), picked
    update_dets = [("正在更新", 1600, 950, 160, 44)]
    assert launcher_start.pick_button(update_dets, size)[0] == "update"
    both = [("立即更新", 1600, 1000, 160, 44), ("进入游戏", 1600, 950, 160, 44)]
    assert launcher_start.pick_button(both, size)[0] == "start"
    assert launcher_start.pick_button([("进入游戏", 100, 100, 80, 30)], size) is None
    real_find = launcher_start.find_game_window
    try:
        launcher_start.find_game_window = lambda *_a, **_k: object()
        assert launcher_start.launch_ww_via_launcher(lambda _m: None, threading.Event()) is True
    finally:
        launcher_start.find_game_window = real_find

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QGroupBox,
        QLabel,
        QPushButton,
        QRadioButton,
    )

    from garden_pilot.ww.ui import WwDailyPage, WwMiscPage, WwPage, WwWeeklyPage

    app = _qt_app()
    page = WwPage()
    assert [button.text() for button in page.tab_buttons] == ["日常任务", "周常任务", "杂项"]
    assert page.current_index() == 0
    page.show_tab(1)
    assert page.current_index() == 1 and page.tab_buttons[1].isChecked()
    page.show_tab(2)
    assert page.current_index() == 2 and page.tab_buttons[2].isChecked()
    assert page.stack.currentWidget() is page.misc
    page.show_tab(0)
    assert page.weekly.TASKS[0][0] == "garden"
    assert isinstance(page.daily, WwDailyPage)
    assert isinstance(page.weekly, WwWeeklyPage)
    assert isinstance(page.misc, WwMiscPage)
    assert page.misc not in page.panels and page.primary_board is page.weekly
    from PySide6.QtWidgets import QScrollArea

    assert isinstance(page.weekly.task_scroll, QScrollArea)
    assert isinstance(page.weekly.stack.widget(0), QScrollArea)
    daily = page.daily
    # 配置改动即写盘，无需等运行任务或创建计划。
    with tempfile.TemporaryDirectory(prefix="gp_ww_live_") as temp:
        live_path = Path(temp) / "daily_settings.json"
        old_path = ww_settings.SETTINGS_PATH
        ww_settings.SETTINGS_PATH = live_path
        try:
            original = daily.fourc_check.isChecked()
            daily.fourc_check.setChecked(not original)
            saved = json.loads(live_path.read_text(encoding="utf-8"))
            assert saved["farm_4c"] is (not original)
            daily.fourc_check.setChecked(original)
        finally:
            ww_settings.SETTINGS_PATH = old_path
    assert sorted(button.text() for button in daily.findChildren(QPushButton)) == [
        "停止",
        "复制日志",
        "编辑配置",
        "运行任务",
    ]
    assert not hasattr(daily, "fusion_button")
    misc = page.misc
    assert misc.current_key == "ww_fusion" and list(misc.rows) == ["ww_fusion"]
    assert misc.SECTION_TITLE == "杂项" and misc.settings_title.text() == "说明"
    assert misc.task_title.text() == "鸣潮-手动标准融合"
    assert misc.run_button.text() == "运行任务" and misc.run_button.objectName() == "start"
    assert misc.run_button.isEnabled() and not misc.stop_button.isEnabled()
    assert misc.reset_button.isHidden()
    assert misc.rows["ww_fusion"].play.text() == "▶"
    misc.append_log("融合测试日志")
    assert "融合测试日志" in misc.log_view.toPlainText()
    # 方向 A 运行台：原有 QGroupBox 换成卡片与步骤流水线。
    assert not daily.findChildren(QGroupBox)
    from PySide6.QtWidgets import QFrame

    card_names = [
        frame.objectName()
        for frame in daily.findChildren(QFrame)
        if frame.objectName() in ("daCard", "daActionBar")
    ]
    assert card_names.count("daCard") == 3 and card_names.count("daActionBar") == 1
    assert [radio.text() for radio in daily.findChildren(QRadioButton)] == [
        "培养目标",
        "凝素领域（声骸）",
        "铸境研炼",
        "模拟领域",
    ]
    assert [box.text() for box in daily.findChildren(QCheckBox)] == [
        "检查每周乐园",
        "已弃置声骸超过 1000 时融合",
        "传送并刷取 4C 声骸",
        "活跃度不足时使用声骸箱子",
        "完成后退出游戏并关闭启动器",
    ]
    assert hasattr(daily, "echo_box_check")
    assert not hasattr(daily, "version_rewards_check")
    assert "echo_box" in daily.settings()
    assert "version_rewards" not in daily.settings()
    # 已移除版本活动赠礼步骤：流程只列一次邮件，不再出现「版本赠礼」。
    daily.set_running(True)
    assert "version" not in daily._run_step_keys
    assert daily._run_step_keys.count("mail") == 1
    assert daily._run_step_keys.index("farm") < daily._run_step_keys.index("mail")
    daily.set_running(False)
    hints = [label.text() for label in daily.findChildren(QLabel)]
    assert "登录后领取月卡、日常奖励和邮件，并按所选目标刷取体力副本。" in hints
    assert "流程日志" in hints
    # 配置默认折叠为摘要，点「编辑配置」展开 / 收起。
    assert daily.editor.isHidden() and not daily.summary.isHidden()
    daily.edit_button.click()
    assert not daily.editor.isHidden() and daily.summary.isHidden()
    daily.edit_button.click()
    assert daily.editor.isHidden() and not daily.summary.isHidden()
    # 步骤流水线：由日志行与状态文本驱动。
    daily.log_view.clear()
    daily.set_running(True)
    assert daily._step_states.get("launch") == "running"
    daily.log_view.appendPlainText("07:12:04 每日任务：等待进入大世界…")
    assert daily._step_states.get("launch") == "done"
    assert daily._step_states.get("login") == "running"
    daily.log_view.appendPlainText("07:12:40 打开每日任务")
    assert daily._step_states.get("farm") == "running"
    # 没有出现月卡提示：月卡记为无需完成，不阻塞后续步骤。
    assert daily._step_states.get("monthly") == "skipped"
    daily.log_view.appendPlainText("07:15:00 步骤：领取每日任务奖励")
    assert daily._step_states.get("farm") == "done"
    assert daily._step_states.get("reward") == "running"
    daily.status_label.setText("已完成")
    assert daily._step_states["reward"] == "done"
    assert daily._step_states.get("mail", "pending") == "pending"
    daily.apply_results([{"key": "farm", "outcome": "uncertain"}, {"key": "mail", "outcome": "success"}])
    assert daily._step_states["farm"] == "failed" and daily._step_states["mail"] == "done"
    daily.set_running(False)
    # 今日完成进度保留：重跑时已完成的步骤保持完成，未完成的步骤继续。
    from ..daily_progress import clear as clear_daily_progress, done_steps
    done = done_steps("wuthering")
    assert {"launch", "login", "reward", "mail"} <= set(done), done
    assert "farm" not in done, done
    assert daily.skip_steps_for_engine() == ["reward", "mail"], daily.skip_steps_for_engine()
    daily.set_running(True)
    for key in ("launch", "login", "reward", "mail"):
        assert daily._step_states.get(key) == "done", (key, daily._step_states)
    assert daily._step_states.get("monthly") == "skipped"
    assert daily._step_states.get("farm") == "running"
    daily.set_running(False)
    clear_daily_progress("wuthering")
    daily._reset_flow_to_config()
    daily.set_running(True)
    assert daily._step_states.get("launch") == "running"
    daily.status_label.setText("运行失败")
    assert daily._step_states.get("launch") == "failed"
    daily.set_running(False)
    daily.status_label.setText("空闲")
    daily.log_view.clear()
    clicked: list[str] = []
    daily.run_requested.connect(lambda: clicked.append("run"))
    daily.run_button.click()
    daily.stop_requested.connect(lambda: clicked.append("stop"))
    daily.stop_button.setEnabled(True)
    daily.stop_button.click()
    assert clicked == ["run", "stop"]
    page.deleteLater()
    app.processEvents()
    print("鸣潮模块结构、设置与界面自检通过")


def check_world_samples() -> None:
    """有本机历史留样时，回放启动画面与三人队伍大世界。"""
    from types import SimpleNamespace

    import cv2
    import numpy as np

    from ..modules import REGISTRY
    from .runner import GardenRunner

    folder = GARDEN_DIR / "logs/reports/20261224-060005-7975d3-run/frames"
    if not folder.is_dir():
        return
    templates = REGISTRY.get("wuthering").load_templates(GARDEN_DIR / "assets/templates", (1920, 1080))
    for name, expected in (("frame_003_060138.jpg", False), ("frame_013_060411.jpg", True)):
        file = folder / name
        if not file.is_file():
            continue
        frame = cv2.imdecode(np.fromfile(file, dtype=np.uint8), cv2.IMREAD_COLOR)
        assert frame is not None
        capture = SimpleNamespace(grab=lambda: frame, last_black_frame=False)
        runner = GardenRunner(templates, capture, None)
        assert runner.detect_world() == expected, name
        assert runner.in_team() == expected, name
        print(f"鸣潮历史画面 {name} 通过")


def run() -> None:
    from ..selftest_kit import isolated_daily_progress

    with isolated_daily_progress():
        check_ww()
    check_world_samples()
