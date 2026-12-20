"""Offline checks that do not require the game to be running."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

GARDEN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(GARDEN_DIR))

from garden_pilot.features import TemplateSet
from garden_pilot.paths import TEMPLATE_DIR
from garden_pilot.ww.runner import GardenRunner
from garden_pilot.vision import Matcher
from garden_pilot.window import find_game_window

# 让 QApplication 实例在整个进程期间存活，避免检查函数返回后 Qt 对象提前析构导致退出时崩溃。
_QT_APP = None


def _qt_app():
    global _QT_APP
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    _QT_APP = app
    return app


def check_templates() -> TemplateSet:
    templates = TemplateSet(TEMPLATE_DIR)
    garden = [name for name in templates.names() if name.startswith("garden_")]
    print(f"模板总数 {len(templates.names())}，乐园模板 {len(garden)}")
    assert len(templates.names()) >= 20, "template folder looks empty"
    assert "garden_get_skip" in templates, "garden templates missing"
    return templates


def check_matching(templates: TemplateSet) -> None:
    matcher = Matcher(templates)
    template = templates.get("garden_get_skip")
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[template.y : template.y + template.height, template.x : template.x + template.width] = template.image
    box = matcher.find("garden_get_skip", frame)
    assert box is not None and box.confidence > 0.99
    assert (box.x, box.y) == (template.x, template.y)
    print(f"匹配通过：{box}")

    widened = matcher.find("garden_get_gold", frame)
    assert widened is None, "unrelated template should not match"

    gold = templates.get("garden_get_gold")
    shifted = np.zeros((1080, 1920, 3), np.uint8)
    shifted[gold.y : gold.y + gold.height, gold.x + 30 : gold.x + 30 + gold.width] = gold.image
    assert matcher.find("garden_get_gold", shifted) is None
    assert matcher.find("garden_get_gold", shifted, horizontal_variance=0.9) is not None
    print("搜索范围放大逻辑通过")

    small = templates.get("garden_not_interested")
    multi = np.zeros((1080, 1920, 3), np.uint8)
    multi[small.y : small.y + small.height, small.x : small.x + small.width] = small.image
    multi[small.y + 80 : small.y + 80 + small.height, small.x : small.x + small.width] = small.image
    boxes = matcher.find("garden_not_interested", multi, vertical_variance=0.4, limit=0)
    assert isinstance(boxes, list) and len(boxes) == 2
    print("多目标匹配通过")


def _paste(frame: np.ndarray, template) -> None:
    frame[template.y : template.y + template.height, template.x : template.x + template.width] = template.image


class FakeCapture:
    def __init__(self, frame: np.ndarray) -> None:
        self.frame = frame
        self.last_black_frame = False

    def grab(self) -> np.ndarray:
        return self.frame

    def close(self) -> None:
        pass


class FakeInput:
    def __init__(self) -> None:
        self.clicks: list[tuple[int, int]] = []

    def client_size(self) -> tuple[int, int]:
        return 1920, 1080

    def click_px(self, x, y, down_time=0.2, after_sleep=0.0) -> None:
        self.clicks.append((x, y))

    def click_norm(self, x_ratio, y_ratio, down_time=0.2, after_sleep=0.0) -> None:
        self.clicks.append((round(x_ratio * 1920), round(y_ratio * 1080)))

    def send_key(self, name, down_time=0.05) -> None:
        pass

    def back(self) -> None:
        pass

    def alt_click_norm(self, x_ratio, y_ratio, after_sleep=0.0) -> None:
        pass


def check_logic(templates: TemplateSet) -> None:
    frame = np.zeros((1080, 1920, 3), np.uint8)
    for name in ("char_1_text", "char_2_text", "garden_get_skip", "garden_get_confirm_gray"):
        _paste(frame, templates.get(name))
    runner = GardenRunner(templates, FakeCapture(frame), FakeInput(), preview_interval=10)
    assert runner.in_team(), "team HUD detection failed"
    best = runner.find_best_garden_feature()
    assert best is not None and best.name == "garden_get_skip", best
    assert runner.is_garden_done(["6000", "6000"]), "double 6000 should mean finished"
    assert not runner.is_garden_done(["6000"]), "single 6000 should mean not finished"
    from garden_pilot.ww import garden_logic as gl
    assert gl.is_weekly_garden_completed(["6000/6000"])
    assert gl.is_weekly_garden_completed(["本周 6000/6000"])
    assert not gl.is_weekly_garden_completed(["0/6000"])
    assert not gl.is_weekly_garden_completed(["16000/16000"])
    assert not gl.is_weekly_garden_completed(["6000/60000"])
    assert gl.is_garden_settlement_done(["6000/6000"])
    assert gl.is_garden_settlement_done(["16000/16000"])
    assert not gl.is_garden_settlement_done(["100/6000"])
    runner.click_box(best)
    assert runner.input.clicks, "click was not forwarded"

    class _StaticRunner(GardenRunner):
        def ensure_main(self, time_out=60.0):
            return None

        def open_garden_weekly_page(self):
            return None

        def is_weekly_completed(self, frame=None):
            return False

    logs: list[str] = []
    static = _StaticRunner(
        templates,
        FakeCapture(np.zeros((1080, 1920, 3), np.uint8)),
        FakeInput(),
        on_log=logs.append,
        inactivity_timeout=0.25,
        max_runtime_seconds=10,
    )
    try:
        static.run()
        raise AssertionError("static garden screen should trip inactivity watchdog")
    except RuntimeError as exc:
        assert "没有进度" in str(exc), exc
    assert any("没有进度" in line for line in logs)

    from garden_pilot.tasks.base import PilotTask, TextBox
    from garden_pilot.vision import Box

    task = PilotTask(FakeCapture(frame), FakeInput())
    task.width, task.height = 1920, 1080
    task.click(box=Box(100, 200, 40, 20, 1.0, "template"))
    task.click(box=TextBox("ocr", 300, 400, 50, 10))
    assert len(task.input.clicks) == 2, "template and OCR box clicks must both work"
    print("状态机核心逻辑通过")


def check_daily_tasks() -> None:
    from garden_pilot.scheduler import (
        AUTOSTART_TASK_NAME,
        WAKE_TASK_NAME,
        _parse_time,
        _start_boundary,
        background_arguments,
        build_wake_task_xml,
        task_arguments,
    )
    from garden_pilot.tasks import TASK_SPECS, get_spec, report_task_label

    keys = [spec.key for spec in TASK_SPECS]
    assert keys == [
        "garden",
        "nte_routine",
        "nte_fishing",
        "nte_volleyball",
        "nte_volleyball_energy",
        "nte_daily",
        "nte_coffee",
        "nte_store",
        "nte_cinema",
        "nte_gift",
        "nte_city_delivery",
        "nte_anomaly_domain",
        "nte_pilgrimage",
        "nte_hunter",
        "dna_daily",
        "dna_mijin",
    ], keys
    spec = get_spec("garden")
    assert spec.name == "鸣潮-周常乐园"
    assert spec.group == "周常任务"
    assert get_spec("daily").name == "鸣潮每日"
    assert get_spec("nte_routine").name == "异环每日"
    assert get_spec("dna_daily").name == "二重螺旋每日"
    assert get_spec("nte_volleyball").name == "异环-排球之星"
    assert get_spec("nte_volleyball_energy").name == "异环-排球清活力"
    assert get_spec("nte_fishing").name == "异环-钓鱼"
    assert get_spec("nte_city_delivery").name == "运通全城"
    assert get_spec("dna_mijin").name == "二重螺旋-迷津"

    assert _parse_time("09:30") == (9, 30)
    assert _start_boundary(9, 30)
    assert task_arguments(["garden"]).endswith("--tasks garden")
    assert task_arguments(["daily", "nte_routine"]).endswith(
        "--tasks daily,nte_routine"
    )
    assert task_arguments(["garden"], wait_previous=True).endswith(
        "--tasks garden --wait-prev"
    )

    from garden_pilot.runlock import AutoRunLock

    lock_name = f"Local\\GardenPilot.Selftest.{os.getpid()}"
    first_lock = AutoRunLock(lock_name)
    assert first_lock.try_acquire(), "first run lock should acquire"
    blocked = []

    def try_second_lock():
        second_lock = AutoRunLock(lock_name)
        blocked.append(second_lock.try_acquire())
        second_lock.release()

    worker = threading.Thread(target=try_second_lock)
    worker.start()
    worker.join(2)
    assert blocked == [False], blocked
    first_lock.release()

    from garden_pilot.runlock import SingleInstance

    instance_name = f"Local\\GardenPilot.Instance.Selftest.{os.getpid()}"
    first_instance = SingleInstance(instance_name)
    assert first_instance.acquire(), "first UI instance should acquire"
    instance_results = []

    def try_second_instance():
        second_instance = SingleInstance(instance_name)
        instance_results.append(second_instance.acquire())
        second_instance.release()

    worker = threading.Thread(target=try_second_instance)
    worker.start()
    worker.join(2)
    assert instance_results == [False], instance_results
    first_instance.release()
    third_instance = SingleInstance(instance_name)
    assert third_instance.acquire(), "instance mutex should be reusable"
    third_instance.release()

    from garden_pilot.scheduler import TaskScheduler

    captured = {}

    class FakeFolder:
        def RegisterTask(self, name, xml, flags, user, password, logon):
            captured["name"] = name
            captured["xml"] = xml

    scheduler = TaskScheduler()
    scheduler._ensure_folder = lambda: FakeFolder()
    assert task_arguments(["daily"], exit_after=True).endswith("--tasks daily -e")
    assert task_arguments(["daily"], wait_previous=True).endswith("--tasks daily --wait-prev")
    assert "--background" in background_arguments()
    scheduler.create_logon_task()
    assert captured["name"] == AUTOSTART_TASK_NAME
    assert "LogonTrigger" in captured["xml"]
    assert "--background" in captured["xml"]

    wake_xml = build_wake_task_xml(
        ["07:00", "10:00", "07:00"],
        r"C:\GardenPilot\GardenPilot.exe",
        r"C:\GardenPilot",
    )
    assert wake_xml.count("<CalendarTrigger>") == 2
    assert wake_xml.count("<ScheduleByDay>") == 2
    assert "<ScheduleByWeek>" not in wake_xml
    assert "--background" in wake_xml
    assert "--tasks" not in wake_xml
    scheduler.sync_wake_task(["07:00"])
    assert captured["name"] == WAKE_TASK_NAME
    assert "--tasks" not in captured["xml"]
    assert "--background" in captured["xml"]

    class FakeAction:
        def __init__(self, path="", arguments=""):
            self.Path = path
            self.Arguments = arguments

    class FakeActions:
        def __init__(self, items=()):
            self.items = list(items)
            self.Count = len(self.items)

        def Item(self, index):
            return self.items[index - 1]

    class FakeDefinition:
        def __init__(self, path="", arguments=""):
            self.Actions = FakeActions([FakeAction(path, arguments)])

    class FakeTask:
        def __init__(self, name, enabled=True, definition=None):
            self.Name = name
            self.Enabled = enabled
            self.Definition = definition or FakeDefinition()

    class FakeTasks:
        def __init__(self, items):
            self.items = items
            self.Count = len(items)

        def Item(self, index):
            return self.items[index - 1]

    class FakeTaskFolder:
        def __init__(self, items, refuse=()):
            self.items = list(items)
            self.refuse = set(refuse)
            self.deleted = []

        def GetTasks(self, flags):
            return FakeTasks(self.items)

        def DeleteTask(self, name, flags):
            if name in self.refuse:
                raise RuntimeError("delete denied")
            self.deleted.append(name)
            self.items = [item for item in self.items if str(item.Name) != name]

    class FakeTaskService:
        def __init__(self, root, plan):
            self.root = root
            self.plan = plan

        def GetFolder(self, path):
            if path == "\\":
                return self.root
            raise RuntimeError(path)

    root_folder = FakeTaskFolder(
        [
            FakeTask(
                "旧计划",
                definition=FakeDefinition(
                    r"C:\GardenPilot\GardenPilot.exe", "--auto --tasks daily"
                ),
            ),
            FakeTask("其他软件", definition=FakeDefinition(r"C:\Other\tool.exe")),
        ]
    )
    plan_folder = FakeTaskFolder(
        [
            FakeTask("每日任务"),
            FakeTask(WAKE_TASK_NAME),
            FakeTask(AUTOSTART_TASK_NAME),
            FakeTask("锁定任务"),
        ],
        refuse={"锁定任务"},
    )
    root_folder.GetFolder = lambda name: plan_folder if name == "GardenPilot" else None

    legacy_scheduler = TaskScheduler()
    legacy_scheduler._connect = lambda: FakeTaskService(root_folder, plan_folder)
    assert legacy_scheduler.cleanup_legacy_plan_tasks() == [
        "\\旧计划",
        "\\GardenPilot\\每日任务",
        "\\GardenPilot\\锁定任务",
    ]
    assert [task.Name for task in root_folder.items] == ["其他软件"]
    assert [task.Name for task in plan_folder.items] == [
        WAKE_TASK_NAME,
        AUTOSTART_TASK_NAME,
        "锁定任务",
    ]
    assert plan_folder.items[-1].Enabled is False

    from garden_pilot.app_settings import (
        AppSettings,
        load_settings as load_app_settings,
        save_settings as save_app_settings,
    )

    app_path = Path(__file__).resolve().parent / "logs" / "app_settings_test.json"
    save_app_settings(AppSettings(close_action="exit", autostart_enabled=True), app_path)
    loaded_app = load_app_settings(app_path)
    assert loaded_app.close_action == "exit"
    assert loaded_app.autostart_enabled is True
    app_path.unlink(missing_ok=True)

    from garden_pilot.tasks.base import PilotTask

    class FakeCapture:
        def grab(self):
            return np.zeros((100, 200, 3), np.uint8)

    class FakeInput:
        hwnd = 0
        clicks: list = []

        def client_size(self):
            return 200, 100

        def click_norm(self, x, y, down_time=0.2, after_sleep=0.0):
            self.clicks.append((x, y))

    class FakeOcr:
        def detections(self, image):
            return [("测试", 10, 5, 20, 10)]

    task = PilotTask(FakeCapture(), FakeInput(), ocr=FakeOcr(), preview_interval=10)
    task.refresh()
    boxes = task.ocr(0.5, 0.5, 1.0, 1.0, match="测试")
    assert boxes and (boxes[0].x, boxes[0].y) == (110, 55), boxes
    assert not task.ocr(0.5, 0.5, 1.0, 1.0, match="开始挑战")
    task.click(boxes[0])
    assert task.input.clicks[-1] == ((110 + 10) / 200, (55 + 5) / 100)

    from garden_pilot.ww import ENGINE_DIR, GAME_START_TIMEOUT
    from garden_pilot.daily_bridge import ENGINE_DIR as LEGACY_ENGINE_DIR
    from garden_pilot.tasks import (
        SCHEDULE_MODULES,
        schedule_plan_name,
    )

    assert LEGACY_ENGINE_DIR == ENGINE_DIR
    assert (ENGINE_DIR / "assets" / "echo_model" / "echo.onnx").is_file()
    assert len(list((ENGINE_DIR / "assets" / "templates").glob("*.png"))) >= 250
    assert not (ENGINE_DIR / "src" / "task" / "NightmareNestTask.py").exists()
    assert [key for key, _label, _description in SCHEDULE_MODULES] == [
        "daily",
        "nte_routine",
        "dna_daily",
    ]
    assert schedule_plan_name(["daily"]) == "鸣潮每日"
    assert schedule_plan_name(["nte_routine"]) == "异环每日"
    assert schedule_plan_name(["garden"]) == "鸣潮-周常乐园"
    assert schedule_plan_name(["nte_volleyball"]) == "异环-排球之星"
    assert schedule_plan_name(["nte_volleyball_energy"]) == "异环-排球清活力"
    assert schedule_plan_name(["nte_fishing"]) == "异环-钓鱼"
    assert schedule_plan_name(["dna_mijin"]) == "二重螺旋-迷津"
    assert schedule_plan_name(["daily", "nte_routine"]) == "鸣潮每日 → 异环每日"
    assert report_task_label(["nte_routine", "nte_gift"]) == "异环每日"
    assert report_task_label(["nte_routine", "nte_cinema"]) == "异环每日"
    assert report_task_label(["nte_routine", "nte_city_delivery"]) == "异环每日"
    assert report_task_label(["nte_routine", "nte_volleyball"]) == "异环每日"
    assert report_task_label(["nte_routine", "nte_volleyball_energy"]) == "异环每日"
    assert report_task_label(["nte_hunter", "nte_daily"]) == "异象追猎、每日领取"
    assert report_task_label(["daily"]) == "鸣潮每日"
    from garden_pilot.run_reports import entry_display_label

    assert entry_display_label(
        {
            "label": "每日任务（完整流程）、羁遇赠礼",
            "task_keys": ["nte_routine", "nte_gift"],
        }
    ) == "异环每日"
    assert task_arguments(["daily"]).endswith("--tasks daily")
    assert GAME_START_TIMEOUT >= 600
    for config_name in (
        "AutoLoginTask.json",
        "AutoDialogTask.json",
        "AutoPickTask.json",
        "MouseResetTask.json",
    ):
        config = json.loads(
            (ENGINE_DIR / "configs" / config_name).read_text(encoding="utf-8-sig")
        )
        assert config.get("_enabled") is True, config_name
    print("每日任务与计划任务核心逻辑通过")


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
    from garden_pilot.ww.runtime import WwEngineController, WwEngineWorker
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
    assert should_check_weekly_garden(datetime(2026, 12, 18, 9, 0)) is False
    assert bridge._stage_text("wait main") == "等待进入大世界"
    assert bridge._stage_text("in main") == "已进入大世界"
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

    worker = WwEngineWorker("daily", {"farm": FARM_CULTIVATION})
    assert not worker.stop_event.is_set()
    worker.stop()
    assert worker.stop_event.is_set()
    controller = WwEngineController()
    assert controller.worker is None and controller.thread is None
    assert controller.stop() is False
    assert controller.shutdown(10) is True

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QGroupBox,
        QLabel,
        QPushButton,
        QRadioButton,
    )

    from garden_pilot.ww.ui import WwDailyPage, WwPage, WwWeeklyPage

    app = _qt_app()
    page = WwPage()
    assert [button.text() for button in page.tab_buttons] == ["每日任务", "周常任务"]
    assert page.current_index() == 0
    page.show_tab(1)
    assert page.current_index() == 1 and page.tab_buttons[1].isChecked()
    assert page.weekly.TASKS[0][0] == "garden"
    assert isinstance(page.daily, WwDailyPage)
    assert isinstance(page.weekly, WwWeeklyPage)
    daily = page.daily
    assert sorted(button.text() for button in daily.findChildren(QPushButton)) == [
        "停止",
        "编辑",
        "运行任务",
    ]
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
        "完成后退出游戏",
    ]
    hints = [label.text() for label in daily.findChildren(QLabel)]
    assert "登录后领取月卡、日常奖励和邮件，并按所选目标刷取体力副本。" in hints
    assert "流程日志" in hints
    # 配置默认折叠为摘要，点「编辑」展开 / 收起。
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
    daily.log_view.appendPlainText("07:15:00 步骤：领取每日任务奖励")
    assert daily._step_states.get("farm") == "done"
    assert daily._step_states.get("reward") == "running"
    daily.status_label.setText("已完成")
    assert all(daily._step_states[key] == "done" for key in daily._run_step_keys)
    daily.set_running(False)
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


def check_nte_ui() -> None:
    """NTE UI package split, shared config page factory and launcher helper."""
    from copy import deepcopy

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication

    from garden_pilot.nte import runtime as nte_runtime
    from garden_pilot.nte.character_center_ui import (
        NteCharacterCenterPanel as LegacyNteCharacterCenterPanel,
    )
    from garden_pilot.nte.settings import NteSettings
    from garden_pilot.nte.ui import (
        NTE_DAILY_ORDER,
        NTE_DAILY_STEPS,
        NteDailyPage,
        NteGiftPanel,
        NtePage,
        NteWeeklyPage,
    )
    from garden_pilot.nte.ui import daily as nte_daily_ui
    from garden_pilot.nte.ui.character_center import NteCharacterCenterPanel
    from garden_pilot.nte.runtime import NteLaunchWorker, launch_nte_thread
    from garden_pilot.ui_common import frame_to_pixmap

    assert LegacyNteCharacterCenterPanel is NteCharacterCenterPanel
    assert NTE_DAILY_STEPS["nte_gift"] == "gift"
    assert NTE_DAILY_ORDER[0] == "nte_pilgrimage"
    assert len(NTE_DAILY_STEPS) == 9
    sample = frame_to_pixmap(np.zeros((8, 12, 3), dtype=np.uint8))
    assert sample.width() == 12 and sample.height() == 8
    colour_frame = np.zeros((4, 4, 3), dtype=np.uint8)
    colour_frame[:, :] = (10, 20, 30)  # BGR
    colour = frame_to_pixmap(colour_frame).toImage().pixelColor(0, 0)
    assert (colour.red(), colour.green(), colour.blue()) == (30, 20, 10)

    app = _qt_app()
    old_load, old_save = nte_daily_ui.load_nte_settings, nte_daily_ui.save_nte_settings
    saved: list[NteSettings] = []
    nte_daily_ui.load_nte_settings = lambda: NteSettings()
    nte_daily_ui.save_nte_settings = lambda settings: saved.append(deepcopy(settings))
    try:
        page = NtePage()
        assert [button.text() for button in page.tab_buttons] == [
            "每日任务",
            "周常任务",
            "羁遇赠礼",
            "角色中心",
        ]
        assert page.current_index() == 0 and page.current_board is page.daily
        assert page.stack.count() == 4
        assert isinstance(page.daily, NteDailyPage)
        assert isinstance(page.weekly, NteWeeklyPage)
        assert isinstance(page.gift, NteGiftPanel)
        assert page._character_center is None, "character center must be lazy"
        assert isinstance(page.character_center, NteCharacterCenterPanel)
        assert page.panels == [page.daily, page.weekly, page.gift]

        assert page.daily.target_buttons["nte_anomaly_domain"].isChecked()
        assert not page.daily.target_buttons["nte_hunter"].isChecked()
        keys = page.daily.selected_keys()
        assert keys[0] == "nte_routine"
        assert saved[-1].routine_steps == ["domain", "coffee", "claim"]
        assert saved[-1].extra_tasks == [
            "nte_gift",
            "nte_cinema",
            "nte_store",
            "nte_volleyball",
            "nte_volleyball_energy",
        ]
        assert saved[-1].anomaly_domain_type == "exp"
        assert saved[-1].pilgrimage_target
        assert saved[-1].hunter_target == "音霸魔王"
        assert hasattr(page.daily, "domain_type")
        assert hasattr(page.daily, "pil_target")
        assert hasattr(page.daily, "hunter_target")

        page.daily.target_buttons["nte_pilgrimage"].setChecked(True)
        page.daily.target_buttons["nte_hunter"].setChecked(True)
        assert not page.daily.target_buttons["nte_anomaly_domain"].isChecked()
        assert saved[-1].routine_steps == [
            "pilgrimage",
            "hunter",
            "coffee",
            "claim",
        ]
        page.daily.city_limit_spin.setValue(7)
        page.daily.exit_after_check.setChecked(True)
        assert saved[-1].city_delivery_limit == 7
        assert saved[-1].exit_after_task is True

        emitted: list[tuple[str, object]] = []
        page.run_requested.connect(lambda board: emitted.append(("run", board)))
        page.stop_requested.connect(lambda board: emitted.append(("stop", board)))
        page.snapshot_requested.connect(lambda board: emitted.append(("snap", board)))
        page.daily.start_button.click()
        page.weekly.run_requested.emit(page.weekly)
        page.gift.run_requested.emit(page.gift)
        page.daily.snapshot_requested.emit(page.daily)
        page.daily.stop_requested.emit(page.daily)
        assert emitted == [
            ("run", page.daily),
            ("run", page.weekly),
            ("run", page.gift),
            ("snap", page.daily),
            ("stop", page.daily),
        ], emitted

        page.show_tab(3)
        assert page.current_board is page.daily
        page.show_tab(1)
        assert page.current_board is page.weekly
        page.show_tab(2)
        assert page.current_board is page.gift
        page.show_tab(3)
        assert page.current_board is page.gift
        page.deleteLater()
        app.processEvents()
    finally:
        nte_daily_ui.load_nte_settings = old_load
        nte_daily_ui.save_nte_settings = old_save

    real_launch = nte_runtime.launch_nte
    calls: list[str] = []
    dones: list[bool] = []
    thread_done: list[bool] = []

    def fake_launch(log, stop_event):
        log("hello launcher")
        return True

    def on_launcher_finished(ok):
        dones.append(ok)
        loop.quit()

    def on_launcher_thread_done():
        thread_done.append(True)

    nte_runtime.launch_nte = fake_launch
    try:
        loop = QEventLoop()
        thread, worker = launch_nte_thread(
            None,
            log_targets=(calls.append,),
            finished_targets=(on_launcher_finished,),
            thread_finished=on_launcher_thread_done,
        )
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(3000)
        loop.exec()
        timer.stop()
        deadline = time.time() + 2.0
        while not thread_done and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert calls == ["hello launcher"], calls
        assert dones == [True], dones
        assert thread_done == [True], thread_done
        worker = None
        thread = None
    finally:
        nte_runtime.launch_nte = real_launch

    worker = NteLaunchWorker()
    assert not worker.stop_event.is_set()
    worker.stop()
    assert worker.stop_event.is_set()
    print("异环模块结构、配置页与界面自检通过")


class FakeKeyInput:
    def __init__(self) -> None:
        self.keys: list[str] = []
        self.clicks: list[tuple[int, int]] = []

    def client_size(self) -> tuple[int, int]:
        return 1920, 1080

    def press(self, name, times=1, interval=0.12, down_time=0.05) -> None:
        self.keys.extend([name] * times)

    def send_key(self, name, down_time=0.05) -> None:
        self.keys.append(name)

    def key_down(self, name) -> None:
        self.keys.append("+" + name)

    def key_up(self, name) -> None:
        self.keys.append("-" + name)

    def click_norm(self, x, y, down_time=0.2, after_sleep=0.0) -> None:
        self.clicks.append((round(x * 1920), round(y * 1080)))

    def click_px(self, x, y, down_time=0.2, after_sleep=0.0) -> None:
        self.clicks.append((x, y))

    def right_click_norm(self, x, y, down_time=0.08, after_sleep=0.0) -> None:
        self.clicks.append((round(x * 1920), round(y * 1080)))

    def scroll_px(self, x, y, notches) -> None:
        pass

    def hold(self, name, seconds, stop=None) -> None:
        pass


def check_nte() -> None:
    from garden_pilot.errors import StopRequested
    from garden_pilot.games import GAMES, get_game
    from garden_pilot.nte.base import NteTask, color_percentage
    from garden_pilot.nte.settings import NteSettings, load_settings, save_settings
    from garden_pilot.nte.tasks.daily import _white_rectangles
    from garden_pilot.nte.tasks.fishing import BAR_BOX, NteFishingTask
    from garden_pilot.nte.tasks.anomaly import pilgrimage_runs_today
    from garden_pilot.nte.vision import detect_bar_state, is_valid_bar_state
    from garden_pilot.paths import TEMPLATE_DIR
    from garden_pilot.tasks import group_by_game, group_task_keys

    assert [game.name for game in GAMES] == ["鸣潮", "异环", "二重螺旋"]
    nte_profile = get_game("nte")
    assert nte_profile.exe_names[0] == "htgame.exe"
    assert nte_profile.matches("other.exe", "nte-client", "Qt6QWindowIcon") <= 50
    assert group_by_game(["garden", "nte_fishing"]) == [
        ("wuthering", ["garden"]),
        ("nte", ["nte_fishing"]),
    ]
    assert group_task_keys(
        ["nte_volleyball", "garden", "nte_volleyball_energy", "dna_mijin"]
    ) == ["nte_volleyball", "nte_volleyball_energy", "garden", "dna_mijin"]
    assert group_task_keys(
        ["garden", "nte_fishing", "dna_mijin", "nte_volleyball"]
    ) == ["garden", "nte_fishing", "nte_volleyball", "dna_mijin"]
    from garden_pilot.plans import (
        Plan,
        normalize_plan_keys,
        split_plan_lanes,
        task_lane,
    )

    legacy_plan = Plan.from_dict(
        {
            "name": "旧版每周任务",
            "time_text": "08:00",
            "repeat": "每周",
            "days": [0],
            "task_keys": ["nte_volleyball", "garden", "nte_volleyball_energy"],
        }
    )
    assert legacy_plan.task_keys == ["nte_volleyball", "nte_volleyball_energy", "garden"]
    assert "repeat" not in legacy_plan.to_dict() and "days" not in legacy_plan.to_dict()
    dual_plan = Plan.from_dict(
        {
            "name": "双行计划",
            "time_text": "06:00",
            "task_keys": ["dna_daily", "daily", "nte_routine"],
            "parallel_cloud": True,
        }
    )
    assert dual_plan.task_keys == ["daily", "nte_routine", "dna_daily"]
    assert dual_plan.client_task_keys == ["daily", "nte_routine"]
    assert dual_plan.cloud_task_keys == ["dna_daily"]
    assert "parallel_cloud" not in dual_plan.to_dict()
    assert normalize_plan_keys(["dna_mijin", "garden", "dna_daily"]) == [
        "garden",
        "dna_mijin",
        "dna_daily",
    ]
    assert task_lane("dna_daily") == "cloud"
    assert task_lane("dna_mijin") == "cloud"
    assert task_lane("daily") == "client"
    assert task_lane("nte_routine") == "client"
    assert split_plan_lanes(["daily", "nte_routine", "dna_daily"]) == (
        ["dna_daily"],
        ["daily", "nte_routine"],
    )
    assert split_plan_lanes(["dna_mijin", "garden", "dna_daily"]) == (
        ["dna_mijin", "dna_daily"],
        ["garden"],
    )
    from datetime import datetime as _dt

    from garden_pilot.plans import OneOffPlan, one_off_games_on, strip_one_off_games

    off = OneOffPlan(
        id="oneoff-test", game="nte", date_text="2026-12-21", time_text="12:30"
    )
    assert off.module_key == "nte_routine" and off.task_key == "nte_routine"
    assert off.applies_on("2026-12-21") and not off.applies_on("2026-12-22")
    assert off.weekday_text == "周一"
    assert off.due(_dt(2026, 12, 21, 12, 35), 10)
    assert not off.due(_dt(2026, 12, 21, 12, 45), 10)
    assert not off.due(_dt(2026, 12, 21, 12, 0), 10)
    assert not off.due(_dt(2026, 12, 22, 12, 30), 10)
    assert one_off_games_on("2026-12-21", [off]) == {"nte"}
    assert one_off_games_on("2026-12-22", [off]) == set()
    assert strip_one_off_games(["daily", "nte_routine", "dna_daily"], {"nte"}) == (
        ["daily", "dna_daily"],
        ["nte_routine"],
    )
    assert strip_one_off_games(["daily", "dna_daily"], set()) == (
        ["daily", "dna_daily"],
        [],
    )
    restored = OneOffPlan.from_dict(off.to_dict())
    assert restored.module_key == "nte_routine" and restored.name.startswith("异环一次性")
    assert restored.wait_previous is False
    waited = OneOffPlan(
        id="o2", game="dna", date_text="2026-12-22", time_text="08:00", wait_previous=True
    )
    assert OneOffPlan.from_dict(waited.to_dict()).wait_previous is True
    try:
        OneOffPlan(id="bad", game="unknown", date_text="2026-12-21", time_text="12:00")
        raise AssertionError("unknown game must be rejected")
    except ValueError:
        pass
    from garden_pilot.run_reports import RunReportRecorder

    first_report = RunReportRecorder("二重螺旋每日", ["dna_daily"], ["dna"])
    second_report = RunReportRecorder("鸣潮每日", ["daily"], ["wuthering"])
    assert first_report.report_id != second_report.report_id

    nte_templates = TemplateSet(TEMPLATE_DIR / "nte")
    assert len(nte_templates.names()) >= 30
    assert "fish_start" in nte_templates and "skip_dialog" in nte_templates
    for name in (
        "f5_panel",
        "f5_coffee_panel",
        "f4_panel",
        "event_999nights_store",
        "buy_max",
        "teleport",
        "map_zoom_in",
        "bookshop_icon",
        "fountain_icon",
        "close_button",
        "unlimit_gift",
    ):
        assert name in nte_templates, name

    # 羁遇赠礼「被占用格子」识别：在构造帧的一个格子里贴上无限赠礼徽章，
    # _blocked_slots 应能识别出来。
    from garden_pilot.nte.ui.gift import GiftEditorWidget

    class _StubGiftEditor:
        _gift_templates = None
        _blocked_slots = GiftEditorWidget._blocked_slots
        _slot_crop = staticmethod(GiftEditorWidget._slot_crop)

    badge = nte_templates.get("unlimit_gift").image
    badge_frame = np.full((1080, 1920, 3), 128, np.uint8)
    slot = GiftEditorWidget._slot_crop(badge_frame, 0)
    assert slot is not None and slot.shape[0] >= badge.shape[0] and slot.shape[1] >= badge.shape[1]
    slot[: badge.shape[0], : badge.shape[1]] = badge
    assert _StubGiftEditor()._blocked_slots(badge_frame) == [0]

    from garden_pilot.nte.tasks.routine import ROUTINE_STEPS

    from garden_pilot.nte import launcher as nte_launcher

    combat_templates = TemplateSet(nte_launcher.COMBAT_TEMPLATES)
    for name in (
        "volleyball_menu_city_tycoon",
        "volleyball_menu_city_fun",
        "volleyball_city_fun_title",
        "volleyball_tile",
        "volleyball_weekly",
        "volleyball_teleport",
        "volleyball_start_prompt",
        "volleyball_energy_difficulty",
        "volleyball_energy_stage",
        "volleyball_energy_players",
        "volleyball_result_leave",
        "fishing_tile",
        "fishing_booth",
        "fishing_booth_panel",
        "fishing_spot",
        "fishing_panel_market",
        "fishing_track",
    ):
        assert name in combat_templates, name

    from garden_pilot.nte import combat_runner as nte_combat_runner

    # The weekly roster starts with both team slots empty: first click the
    # 主控 card, then the 队友 card in the first row.
    assert 0.60 < nte_combat_runner.WEEKLY_PLAYER_POINTS[0][0] < 0.64
    assert 0.69 < nte_combat_runner.WEEKLY_PLAYER_POINTS[1][0] < 0.72
    replay = nte_combat_runner.volleyball_replay_operations(
        *nte_combat_runner.WEEKLY_PLAYER_POINTS
    )
    assert [step["type"] for step in replay] == ["click", "click"]
    assert replay[0]["x"] < replay[1]["x"]

    class _StartupCapture:
        def grab(self):
            return np.zeros((180, 320, 3), np.uint8)

    class _StartupInput:
        hwnd = 0

        def client_size(self):
            return 320, 180

    class _TextOcr:
        def __init__(self, text):
            self.text = text

        def detections(self, _image):
            return [(self.text, 5, 5, 20, 10)]

    startup_task = NteTask(
        _StartupCapture(), _StartupInput(), ocr=_TextOcr("版本1.0.0资源校验中"),
        preview_interval=10,
    )
    startup_task.refresh()
    assert startup_task.is_startup_screen()
    world_task = NteTask(
        _StartupCapture(), _StartupInput(), ocr=_TextOcr("UID:214078368098"),
        preview_interval=10,
    )
    world_task.refresh()
    assert not world_task.is_startup_screen()

    class _FrameCapture:
        def __init__(self, frame):
            self.frame = frame

        def grab(self):
            return self.frame.copy()

    slash = nte_templates.get("health_bar_slash")
    false_world = np.zeros((1080, 1920, 3), np.uint8)
    false_world[887 : 887 + slash.height, 277 : 277 + slash.width] = slash.image
    false_task = NteTask(
        _FrameCapture(false_world), _StartupInput(), ocr=_TextOcr(""),
        templates=nte_templates, preview_interval=10,
    )
    false_task.refresh()
    assert not false_task.is_in_team(), "version-line slash must not look like the HP bar"
    real_world = np.zeros((1080, 1920, 3), np.uint8)
    real_world[
        slash.y : slash.y + slash.height, slash.x : slash.x + slash.width
    ] = slash.image
    real_task = NteTask(
        _FrameCapture(real_world), _StartupInput(), ocr=_TextOcr(""),
        templates=nte_templates, preview_interval=10,
    )
    real_task.refresh()
    assert real_task.is_in_team()

    launcher_frame = np.zeros((1080, 1920, 3), np.uint8)
    for name, finder in (
        (nte_launcher.LAUNCHER_START, nte_launcher._template_start_point),
        (nte_launcher.LAUNCHER_UPDATE, nte_launcher._template_update_point),
    ):
        launcher_frame[:] = 0
        template = combat_templates.get(name)
        launcher_frame[
            template.y : template.y + template.height,
            template.x : template.x + template.width,
        ] = template.image
        assert finder(launcher_frame) is not None, name
    launcher_frame[:] = 0
    popup = combat_templates.get(nte_launcher.LAUNCHER_POPUP_CLOSE)
    launcher_frame[
        popup.y : popup.y + popup.height,
        popup.x : popup.x + popup.width,
    ] = popup.image
    assert (
        nte_launcher._template_point(
            launcher_frame,
            nte_launcher.LAUNCHER_POPUP_CLOSE,
            0.8,
            nte_launcher.POPUP_TEMPLATE_BOX,
        )
        is not None
    ), "popup close template should scale to the capture"

    assert [key for key, _, _ in ROUTINE_STEPS] == [
        "pilgrimage",
        "domain",
        "hunter",
        "coffee",
        "claim",
        "cinema",
        "gift",
        "store",
    ]
    from garden_pilot.nte.tasks.routine import ordered_routine_keys

    assert ordered_routine_keys(["domain", "pilgrimage", "coffee"]) == [
        "pilgrimage",
        "domain",
        "coffee",
    ]
    assert pilgrimage_runs_today("周五", 4)
    assert not pilgrimage_runs_today("周五", 3)
    assert pilgrimage_runs_today("周五", 6)
    assert pilgrimage_runs_today("周一", 0)
    assert pilgrimage_runs_today("", 0)

    from garden_pilot.nte import gifts as nte_gifts

    probe = np.full((1080, 1920, 3), 200, np.uint8)
    masked = nte_gifts.mask_account_ids(probe)
    assert not masked[int(0.968 * 1080) :, : int(0.16 * 1920)].any(), "UID strip not masked"
    assert masked[: int(0.96 * 1080)].min() == 200, "mask touched the gift panel"

    settings = NteSettings(
        fishing_casts=1,
        fishing_control_mode="tap",
        fishing_tap_multiplier=1.15,
        exit_after_task=True,
    )
    path = Path(__file__).resolve().parent / "logs" / "nte_settings_test.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.fishing_casts == 1
    assert loaded.fishing_control_mode == "tap"
    assert loaded.fishing_tap_multiplier == 1.15
    assert loaded.exit_after_task is True
    path.unlink(missing_ok=True)

    legacy_path = Path(__file__).resolve().parent / "logs" / "nte_legacy_test.json"
    legacy_path.write_text(
        '{"routine_steps": ["domain"], "extra_tasks": ["nte_daily"]}',
        encoding="utf-8",
    )
    migrated = load_settings(legacy_path)
    assert migrated.routine_steps == ["domain", "coffee", "claim"], migrated.routine_steps
    assert migrated.extra_tasks == [], migrated.extra_tasks
    legacy_path.write_text(
        '{"routine_steps": ["domain", "claim", "coffee"], "extra_tasks": []}',
        encoding="utf-8",
    )
    migrated = load_settings(legacy_path)
    assert migrated.routine_steps == ["domain", "claim", "coffee"], migrated.routine_steps
    assert migrated.extra_tasks == [], migrated.extra_tasks
    legacy_path.write_text(
        '{"routine_steps": ["domain"], "extra_tasks": ["nte_coffee", "nte_daily", "nte_gift"]}',
        encoding="utf-8",
    )
    migrated = load_settings(legacy_path)
    assert migrated.routine_steps == ["domain", "coffee", "claim"], migrated.routine_steps
    assert migrated.extra_tasks == ["nte_gift"], migrated.extra_tasks
    legacy_path.write_text('{"routine_steps": [], "extra_tasks": []}', encoding="utf-8")
    migrated = load_settings(legacy_path)
    assert migrated.routine_steps == ["coffee", "claim"], migrated.routine_steps
    assert migrated.extra_tasks == [], migrated.extra_tasks
    legacy_path.unlink(missing_ok=True)

    city_path = Path(__file__).resolve().parent / "logs" / "nte_city_test.json"
    city_path.write_text(
        '{"routine_steps": ["domain", "city_delivery"], "extra_tasks": [], "city_delivery_limit": 99}',
        encoding="utf-8",
    )
    migrated = load_settings(city_path)
    assert migrated.city_delivery_limit == 20, migrated.city_delivery_limit
    assert "nte_city_delivery" in migrated.extra_tasks, migrated.extra_tasks
    city_path.write_text('{"city_delivery_limit": 0}', encoding="utf-8")
    assert load_settings(city_path).city_delivery_limit == 1
    city_path.unlink(missing_ok=True)

    from garden_pilot.nte.settings import (
        active_nte_extras,
        nte_extra_runs_on,
        normalize_pilgrimage_target,
        pilgrimage_target_label,
        pilgrimage_target_options,
    )

    assert nte_extra_runs_on("nte_volleyball", 0)
    assert not nte_extra_runs_on("nte_volleyball", 1)
    assert nte_extra_runs_on("nte_volleyball_energy", 6)
    assert not nte_extra_runs_on("nte_volleyball_energy", 0)
    assert nte_extra_runs_on("nte_gift", 2)
    assert active_nte_extras(
        ["nte_gift", "nte_volleyball", "nte_volleyball_energy"], weekday=0
    ) == ["nte_gift", "nte_volleyball"]
    assert active_nte_extras(
        ["nte_gift", "nte_volleyball", "nte_volleyball_energy"], weekday=6
    ) == ["nte_gift", "nte_volleyball_energy"]
    assert active_nte_extras(
        ["nte_gift", "nte_volleyball", "nte_volleyball_energy"], weekday=3
    ) == ["nte_gift"]

    options = pilgrimage_target_options()
    assert len(options) == 4, options
    assert "Good Boy Stamp" in [key for _label, key in options], options
    assert normalize_pilgrimage_target("墨菲克斯") == "Good Boy Stamp"
    assert normalize_pilgrimage_target("Eternal Memory") == "Eternal Memory"
    assert pilgrimage_target_label("Hollowflower Seeds") == "贵腐巢母"
    pilgrim_path = Path(__file__).resolve().parent / "logs" / "nte_pilgrim_test.json"
    pilgrim_path.write_text(
        '{"pilgrimage_targets": ["墨菲克斯"], '
        '"pilgrimage_start_date": "2026-01-01", '
        '"routine_steps": ["domain", "pilgrimage"], "extra_tasks": []}',
        encoding="utf-8",
    )
    migrated = load_settings(pilgrim_path)
    assert migrated.pilgrimage_target == "Good Boy Stamp", migrated.pilgrimage_target
    assert "domain" in migrated.routine_steps and "pilgrimage" in migrated.routine_steps
    assert not hasattr(migrated, "pilgrimage_start_date")
    pilgrim_path.unlink(missing_ok=True)

    from garden_pilot.nte.combat_runner import (
        COFFEE_CLAIM_ONLY_UPDATES,
        volleyball_replay_operations,
    )

    assert COFFEE_CLAIM_ONLY_UPDATES["领取收益"] is True
    assert not any(
        COFFEE_CLAIM_ONLY_UPDATES[key]
        for key in ("补货货物", "购买货物送货上门", "优化商品")
    ), COFFEE_CLAIM_ONLY_UPDATES

    operations = volleyball_replay_operations((0.51, 0.52), (0.63, 0.54))
    assert [item["type"] for item in operations] == ["click", "click"]
    assert (operations[0]["x"], operations[0]["y"]) == (0.51, 0.52)
    assert (operations[1]["x"], operations[1]["y"]) == (0.63, 0.54)
    assert operations[1]["delay"] == 1.0

    frame = np.zeros((1080, 1920, 3), np.uint8)
    for name in ("fish_bait", "fish_start"):
        template = nte_templates.get(name)
        frame[template.y : template.y + template.height, template.x : template.x + template.width] = template.image
    bar_height, bar_width = frame.shape[:2]
    left, top = round(BAR_BOX[0] * bar_width), round(BAR_BOX[1] * bar_height)
    right, bottom = round(BAR_BOX[2] * bar_width), round(BAR_BOX[3] * bar_height)
    frame[top:bottom, left + 250 : left + 450] = (50, 200, 50)
    frame[top:bottom, left + 320 : left + 330] = (90, 220, 220)

    class FakeCapture:
        last_black_frame = False

        def __init__(self, image):
            self.image = image

        def grab(self):
            return self.image

        def close(self):
            pass

    login_frame = np.full((1080, 1920, 3), 25, np.uint8)
    login_template = nte_templates.get("login_setting")
    login_frame[
        login_template.y : login_template.y + login_template.height,
        login_template.x : login_template.x + login_template.width,
    ] = login_template.image
    login_probe = NteTask(
        FakeCapture(login_frame),
        FakeKeyInput(),
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    login_probe.next_frame()
    assert login_probe.is_login_screen(), "login gear should be detected"

    login_input = FakeKeyInput()
    login_input.use_foreground = True
    login_clicker = NteTask(
        FakeCapture(login_frame.copy()),
        login_input,
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    login_clicker.next_frame()
    assert login_clicker.handle_login_prompt(), "login prompt should be handled"
    assert login_input.clicks[-1] == (
        round(0.499 * 1920),
        round(0.865 * 1080),
    ), login_input.clicks

    stop_probe = NteTask(
        FakeCapture(login_frame),
        FakeKeyInput(),
        templates=nte_templates,
        settings=settings,
        stop_check=lambda: True,
        preview_interval=10,
    )
    try:
        stop_probe.check_stop()
    except StopRequested:
        pass
    else:
        raise AssertionError("nested stop callback should stop the task")

    team_frame = np.full((1080, 1920, 3), 25, np.uint8)
    team_template = nte_templates.get("health_bar_slash")
    team_frame[
        team_template.y : team_template.y + team_template.height,
        team_template.x : team_template.x + team_template.width,
    ] = team_template.image
    team_probe = NteTask(
        FakeCapture(team_frame),
        FakeKeyInput(),
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    team_probe.next_frame()
    assert team_probe.is_in_team(), "team health bar should be detected"

    team_with_card = team_frame.copy()
    monthly_template = nte_templates.get("monthly_card")
    team_with_card[
        monthly_template.y : monthly_template.y + monthly_template.height,
        monthly_template.x : monthly_template.x + monthly_template.width,
    ] = monthly_template.image
    monthly_input = FakeKeyInput()
    monthly_input.use_foreground = True
    monthly_probe = NteTask(
        FakeCapture(team_with_card),
        monthly_input,
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    monthly_probe.next_frame()
    assert not monthly_probe.handle_monthly_card(), (
        "monthly card must not be handled after the team bar is visible"
    )
    assert not monthly_input.clicks, monthly_input.clicks

    class SequenceCapture(FakeCapture):
        def __init__(self, frames):
            self.frames = list(frames)
            self.index = 0

        def grab(self):
            frame = self.frames[min(self.index, len(self.frames) - 1)]
            self.index += 1
            return frame

    class TimedSwitchCapture(FakeCapture):
        """Return the login frame long enough for the resolution check."""

        def __init__(self, first, second, switch_after: float):
            self.first = first
            self.second = second
            self.switch_after = switch_after
            self.started = time.time()

        def grab(self):
            if time.time() - self.started < self.switch_after:
                return self.first
            return self.second

    auto_input = FakeKeyInput()
    auto_input.use_foreground = True
    auto_login = NteTask(
        TimedSwitchCapture(login_frame.copy(), team_frame.copy(), 3.5),
        auto_input,
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    auto_login.ensure_main(time_out=5)
    assert auto_input.clicks, "ensure_main should click the login button"
    assert auto_login.is_in_team(), "ensure_main should return to the world"

    monthly_frame = np.full((1080, 1920, 3), 25, np.uint8)
    monthly_frame[
        monthly_template.y : monthly_template.y + monthly_template.height,
        monthly_template.x : monthly_template.x + monthly_template.width,
    ] = monthly_template.image
    blank_frame = np.full((1080, 1920, 3), 25, np.uint8)
    monthly_success_input = FakeKeyInput()
    monthly_success_input.use_foreground = True
    monthly_success = NteTask(
        SequenceCapture(
            [
                monthly_frame.copy(),
                monthly_frame.copy(),
                blank_frame.copy(),
                blank_frame.copy(),
            ]
        ),
        monthly_success_input,
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    monthly_success.next_frame()
    assert monthly_success.handle_monthly_card(), "monthly card should be claimed once"
    assert monthly_success_input.clicks, "monthly card claim should click the button"

    task = NteFishingTask(
        FakeCapture(frame),
        FakeKeyInput(),
        templates=nte_templates,
        settings=settings,
        preview_interval=10,
    )
    task.next_frame()
    assert task.ready_to_cast(), "bait + start should mean ready to cast"
    state = detect_bar_state(task.frame_crop(BAR_BOX))
    assert is_valid_bar_state(state), state
    assert state["zone_left"] <= state["pointer_center"] <= state["zone_right"]
    task.press("f")
    assert task.input.keys == ["f"]

    pink = np.zeros((40, 40, 3), np.uint8)
    pink[:, :] = (142, 80, 240)
    assert color_percentage(pink, {"r": (235, 250), "g": (75, 85), "b": (140, 145)}) > 0.95

    reward = np.zeros((100, 200, 3), np.uint8)
    reward[40:60, 120:180] = 255
    rects = _white_rectangles(reward)
    assert rects and rects[0].x >= 115, rects
    print("异环模块核心逻辑通过")


def check_ocr() -> None:
    from garden_pilot.ocr import TextRecognizer

    image = Image.new("RGB", (900, 200), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 120)
    draw.text((40, 20), "6000", fill=(240, 240, 240), font=font)
    recognizer = TextRecognizer()
    texts = recognizer.texts(np.array(image)[:, :, ::-1])
    print("OCR 结果：", texts)
    assert any("6000" in text for text in texts), "OCR did not read 6000"


def check_hotkeys() -> None:
    from garden_pilot.hotkeys import (
        MOD_ALT,
        MOD_CONTROL,
        MOD_SHIFT,
        MOD_WIN,
        HotkeySettings,
        load_settings,
        parse_hotkey,
        save_settings,
    )

    spec = parse_hotkey("  ctrl + shift + f9 ")
    assert spec is not None
    assert spec.modifiers == MOD_CONTROL | MOD_SHIFT
    assert spec.vk == 0x78
    assert spec.text == "Ctrl+Shift+F9"

    spec = parse_hotkey("win+alt+F10")
    assert spec is not None
    assert spec.modifiers == MOD_WIN | MOD_ALT
    assert spec.vk == 0x79
    assert spec.text == "Alt+Win+F10"
    assert parse_hotkey("F24").vk == 0x87
    assert parse_hotkey("") is None

    for bad in ("Ctrl", "Ctrl+Shift", "F25", "Ctrl+NoSuchKey"):
        try:
            parse_hotkey(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)

    path = Path(__file__).resolve().parent / "logs" / "hotkey_settings_test.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = HotkeySettings(enabled=True, toggle="Ctrl+Alt+F8", stop="")
    save_settings(settings, path)
    assert load_settings(path) == settings
    path.write_text('{"enabled": false, "toggle": "bad+key", "stop": "F11"}', encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.enabled is False
    assert loaded.toggle == "F9"
    assert loaded.stop == "F11"
    path.unlink(missing_ok=True)
    print("全局快捷键配置通过")


def check_nte_claim_pills() -> None:
    """The exploration panel's pink claim pills must be found left to right."""
    import cv2

    for path in (
        str(GARDEN_DIR),
        str(GARDEN_DIR / "garden_pilot" / "nte" / "combat_vendor"),
        str(GARDEN_DIR / "garden_pilot" / "runtime"),
    ):
        if path not in sys.path:
            sys.path.insert(0, path)

    from gpcore import Box
    from nte_combat.tasks.daily.DailyClaimTask import DailyClaimTask

    frame = np.full((1440, 2560, 3), (20, 15, 12), np.uint8)
    for x in (406, 710, 1130, 1550):
        cv2.rectangle(frame, (x, 1069), (x + 257, 1140), (200, 60, 200), -1)
    # Selected card border: tall and thin relative to the pills, must be ignored.
    cv2.rectangle(frame, (1064, 467), (1446, 1032), (200, 60, 200), 6)

    class Probe(DailyClaimTask):
        def __init__(self, image):
            self._image = image

        @property
        def frame(self):
            return self._image

        @property
        def width(self):
            return self._image.shape[1]

        @property
        def height(self):
            return self._image.shape[0]

        def next_frame(self):
            return self.frame

        def box_of_screen(self, x, y, to_x, to_y):
            return Box(
                round(x * self.width),
                round(y * self.height),
                round((to_x - x) * self.width),
                round((to_y - y) * self.height),
            )

        def get_box_by_name(self, name):
            return Box(877, 289, 1354, 65)

    pills = Probe(frame)._claim_pills()
    assert [pill.x for pill in pills] == [406, 710, 1130, 1550], pills
    assert all(pill.width == 258 and pill.height == 72 for pill in pills), pills

    # Locked milestone icons are dark; a lit icon on the activity track is found.
    track = np.full((1440, 2560, 3), (20, 15, 12), np.uint8)
    cv2.rectangle(track, (877, 289), (2231, 354), (45, 42, 40), -1)
    for x in (890, 1210, 1532, 1852, 2172):
        cv2.circle(track, (x, 295), 21, (60, 55, 50), -1)
    assert Probe(track).activity_reward_boxes() == []
    cv2.circle(track, (1210, 295), 21, (240, 240, 240), -1)
    icons = Probe(track).activity_reward_boxes()
    assert len(icons) == 1, icons
    assert abs(icons[0].x + icons[0].width // 2 - 1210) <= 3, icons
    print("活跃度领取按钮识别通过")


def check_nte_boss_phase_detection() -> None:
    """Boss banner/health bar must keep combat alive across phase transitions."""
    from garden_pilot.nte.combat_runner import _prepare_path

    _prepare_path()
    from nte_combat.combat.CombatCheck import CombatCheck

    class Probe:
        def __init__(self, *, health_bar=False, boss=False, combat=False):
            self._health_bar = health_bar
            self._boss = boss
            self._combat = combat

        def has_health_bar(self):
            return self._health_bar

        def is_boss(self):
            return self._boss

        def combat_detect(self, lv=True):
            return self._combat

    assert CombatCheck._boss_or_combat_visible(Probe()) is False
    for flags in (
        {"health_bar": True},
        {"boss": True},
        {"combat": True},
    ):
        assert CombatCheck._boss_or_combat_visible(Probe(**flags)) is True
    print("异象巡礼 Boss 转阶段战斗保持检查通过")


def check_nte_character_center() -> None:
    """Vendored built-in rotations and fixed-team selection must load correctly."""
    import tempfile

    from garden_pilot.nte import character_center
    from garden_pilot.nte.combat_runner import _prepare_path, simplify_engine_line

    _prepare_path()
    import nte_combat.char.custom.CustomCharManager as manager_mod
    from nte_combat.char.BaseChar import BaseChar
    from nte_combat.char.core.CharRegistry import char_registry
    from nte_combat.char.custom.CustomCharDb import CustomCharDb

    from nte_combat.tasks.city_delivery.core import (
        OrderRow,
        is_order_name,
        is_status_text,
        parse_countdown,
        pick_row,
    )

    assert is_order_name("甜点派送")
    assert not is_order_name("今日派送")
    assert is_status_text("派遣中")
    assert parse_countdown("2小时11分钟") == 131
    rows = [
        OrderRow(0, "占用单", 0, 0, 5, True),
        OrderRow(1, "低星单", 0, 0, 3, False),
        OrderRow(2, "高星单", 0, 0, 4, False),
    ]
    assert pick_row(rows).index == 2
    assert pick_row(rows, exclude={2}).index == 1
    assert pick_row(rows, exclude_names={"高星单"}).index == 1
    from nte_combat.tasks.CityDeliveryTask import CityDeliveryTask

    assert CityDeliveryTask.TASK_NAME == "运通全城"
    assert CityDeliveryTask.DAILY_LIMIT_RANGE == (1, 20)
    # 地图入口首次点击可能被吞：进入都市闲趣必须验证界面并重试。
    import inspect as _inspect

    from nte_combat.tasks.city_delivery.flow import CityDeliveryMixin

    open_src = _inspect.getsource(CityDeliveryMixin.enter_city_delivery)
    assert "_cd_open_pastime_panel" in open_src
    panel_src = _inspect.getsource(CityDeliveryMixin._cd_open_pastime_panel)
    assert "range(1, 6)" in panel_src

    entries = char_registry.get_all()
    ids = {entry.impl_id for entry in entries}
    assert len(ids) >= 20, sorted(ids)
    assert not any(
        type(
            getattr(getattr(sys.modules.get(name), "__spec__", None), "loader", None)
        ).__name__
        == "_ExternalAliasLoader"
        for name in list(sys.modules)
        if name == "src" or name.startswith("src.")
    ), "NTE external character aliases leaked into sys.modules['src']"
    for expected in ("builtin:adler", "builtin:hotori", "builtin:zero"):
        assert expected in ids, expected
    from nte_combat.char.core.CharFactory import get_char_by_impl_id

    probe_char = get_char_by_impl_id(object(), 0, "builtin:adler")
    assert probe_char.__class__.__name__ == "Adler", probe_char
    assert probe_char.impl_id == "builtin:adler", probe_char.impl_id

    line = simplify_engine_line(
        "2026-12-17 07:00:00,000 INFO MainThread nte_combat.combat.BaseCombatTask:"
        "load char success Adler 阿德勒 1.00 red"
    )
    assert line and "load char success" in line, line
    assert simplify_engine_line(
        "2026-12-17 07:00:00,000 INFO MainThread nte_combat.char.core.CharFactory:"
        "No match found for char 0 set as default char"
    )

    path_attrs = (
        "CUSTOM_CHARS_DIR",
        "FEATURES_DIR",
        "DB_PATH",
        "EXTERNAL_CHARS_DIR",
    )
    originals = {name: getattr(manager_mod, name) for name in path_attrs}
    with tempfile.TemporaryDirectory(prefix="gp_nte_char_center_") as temp:
        root = Path(temp)
        try:
            manager_mod.CUSTOM_CHARS_DIR = str(root)
            manager_mod.FEATURES_DIR = str(root / "features")
            manager_mod.DB_PATH = str(root / "db.json")
            manager_mod.EXTERNAL_CHARS_DIR = str(root / "external_chars")
            manager_mod.CustomCharManager._instance = None
            CustomCharDb.reset_instance()

            manager = character_center.character_manager()
            combo_id = manager.add_combo("测试连招", "skill, wait(0.5)")
            assert combo_id and manager.is_custom_combo_exist(combo_id), combo_id
            option_ids = {impl_id for _label, impl_id in character_center.character_impl_options()}
            assert "builtin:adler" in option_ids and combo_id in option_ids

            char_id = manager.create_character("测试角色", combo_id)
            assert char_id, char_id
            manager.add_feature_to_character(
                char_id,
                np.zeros((40, 30, 3), np.uint8),
                width=1920,
                height=1080,
            )
            info = manager.get_character_info_by_id(char_id)
            assert info and len(info["feature_ids"]) == 1, info

            feature_logs: list[str] = []
            state = character_center.sync_character_center(None, feature_logs.append)
            assert state["mode"] == "feature", state
            assert any("特征自动识别" in entry for entry in feature_logs), feature_logs

            preset = manager.create_team_preset("固定测试")
            slots = [
                {"char_id": "", "impl_id": "builtin:adler"},
                {"char_id": "", "impl_id": "builtin:hotori"},
                {"char_id": "", "impl_id": ""},
                {"char_id": "", "impl_id": ""},
            ]
            assert manager.update_team_preset(preset["id"], slots=slots)
            assert manager.apply_team_preset(preset["id"], fixed=True) is not None
            fixed_logs: list[str] = []
            state = character_center.sync_character_center(None, fixed_logs.append)
            assert state["mode"] == "fixed", state
            fixed = manager.get_fixed_team()
            assert fixed["enabled"] is True, fixed
            assert [slot["impl_id"] for slot in fixed["slots"]] == [
                "builtin:adler",
                "builtin:hotori",
                "",
                "",
            ], fixed
            assert any("固定阵容" in entry for entry in fixed_logs), fixed_logs

            from nte_combat.char.workshop.models import PackageSlot, TeamPackage

            workshop = character_center.workshop_service(manager)
            package = TeamPackage(
                "固定测试",
                "测试导出",
                "tester",
                "1.0.0",
                (
                    PackageSlot(
                        0, "builtin", {"zh_CN": "阿德勒", "en_US": "Adler"}, impl_id="builtin:adler"
                    ),
                    PackageSlot(
                        1, "builtin", {"zh_CN": "浔", "en_US": "Hotori"}, impl_id="builtin:hotori"
                    ),
                ),
            )
            archive_path = root / "workshop_export.zip"
            workshop.export_preset(preset["id"], package, archive_path)
            assert archive_path.is_file()
            contents = workshop.load_archive(archive_path)
            imported_package = workshop.install_contents(
                contents, "工坊导入测试", "workshop_import_test"
            )
            assert imported_package.preset_name == "工坊导入测试"
            imported_preset = next(
                item
                for item in manager.get_team_presets()
                if item["id"] == imported_package.preset_id
            )
            assert [slot["impl_id"] for slot in imported_preset["slots"][:2]] == [
                "builtin:adler",
                "builtin:hotori",
            ]

            alias_dir = root / "external_chars" / "alias_test"
            alias_dir.mkdir(parents=True, exist_ok=True)
            (alias_dir / "alias_char.py").write_text(
                "from src.char.Adler import Adler as StockAdler\n"
                "from src.combat.planner import Planner\n\n"
                "class AliasProbeChar(StockAdler):\n"
                "    cn_name = '外置别名测试'\n"
                "    en_name = 'AliasProbeChar'\n",
                encoding="utf-8",
            )
            character_center.rescan_external_characters()
            alias_entry = char_registry.get("external:alias_test/alias_char")
            assert alias_entry is not None, char_registry.get_external_errors()
            assert issubclass(alias_entry.char_cls, BaseChar)

            assert manager.clear_fixed_team_preset() is True
            manager.delete_character(char_id)
            generic_logs: list[str] = []
            state = character_center.sync_character_center(None, generic_logs.append)
            assert state["mode"] == "generic", state
            assert any("通用循环" in entry for entry in generic_logs), generic_logs
        finally:
            for name, value in originals.items():
                setattr(manager_mod, name, value)
            manager_mod.CustomCharManager._instance = None
            CustomCharDb.reset_instance()
            char_registry.rescan_external()

    print("异环角色循环与固定阵容通过")


def check_volleyball_energy_rules() -> None:
    """The stamina target maths must match the documented examples."""
    for path in (
        str(GARDEN_DIR),
        str(GARDEN_DIR / "garden_pilot" / "nte" / "combat_vendor"),
        str(GARDEN_DIR / "garden_pilot" / "runtime"),
    ):
        if path not in sys.path:
            sys.path.insert(0, path)

    from nte_combat.tasks.VolleyballEnergyTask import (  # noqa: PLC0415
        PLAYER_POINTS,
        SELECTED_RING_INNER,
        SELECTED_RING_OUTER,
        VolleyballEnergyTask,
        parse_stamina_text,
        stamina_target,
    )
    import cv2

    assert stamina_target(500) == 13
    assert stamina_target(700) == 18
    assert stamina_target(0) == 0
    assert stamina_target(20) == 1
    assert stamina_target(40) == 1
    assert stamina_target(41) == 2
    assert parse_stamina_text("0/700") == (0, 700)
    assert parse_stamina_text(" 500 / 700 ") == (500, 700)
    assert parse_stamina_text("750/700") == (700, 700)
    assert parse_stamina_text("128/360") == (128, 360)
    assert parse_stamina_text("没有数字") is None

    # The selection ring covers only a few percent of the annulus at
    # 1920x1080; the old 0.12 threshold rejected every real selection.
    selected = np.zeros((1080, 1920, 3), np.uint8)
    cx = int(1920 * PLAYER_POINTS[0][0])
    cy = int(1080 * PLAYER_POINTS[0][1])
    radius = int(1080 * (SELECTED_RING_INNER + SELECTED_RING_OUTER) / 2)
    cv2.circle(selected, (cx, cy), radius, (150, 80, 255), thickness=5)

    class _PlayerFrame:
        def __init__(self, frame):
            self.frame = frame

        def next_frame(self):
            return self.frame

    assert VolleyballEnergyTask._player_selected(_PlayerFrame(selected), 0)
    assert not VolleyballEnergyTask._player_selected(
        _PlayerFrame(np.zeros((1080, 1920, 3), np.uint8)), 0
    )

    # 清活力开局先按 M 读图（0/700 直接完成），两个排球流程都改用 F5 进都市大亨。
    import inspect as _inspect

    from nte_combat.tasks.VolleyballTask import VolleyballTask

    cycle_src = _inspect.getsource(VolleyballEnergyTask._cycle)
    assert "_prepare_batch(initial=True)" in cycle_src
    assert "initial" in _inspect.signature(VolleyballEnergyTask._prepare_batch).parameters
    tycoon_src = _inspect.getsource(VolleyballTask._goto_city_tycoon)
    assert "_open_city_tycoon_f5" in tycoon_src
    assert tycoon_src.index("_open_city_tycoon_f5") < tycoon_src.index("_open_esc_menu")
    f5_src = _inspect.getsource(VolleyballTask._open_city_tycoon_f5)
    assert 'send_key("f5"' in f5_src

    from garden_pilot.window import ensure_game_window_size

    assert callable(ensure_game_window_size)
    print("排球清活力规则通过")


def check_nte_hunter_selection() -> None:
    """Hunter selection must match OCR rows instead of trusting scroll offsets."""
    for path in (
        str(GARDEN_DIR),
        str(GARDEN_DIR / "garden_pilot" / "nte" / "combat_vendor"),
        str(GARDEN_DIR / "garden_pilot" / "runtime"),
    ):
        if path not in sys.path:
            sys.path.insert(0, path)

    from gpcore import Box
    from nte_combat.tasks.AnomalyHunter import (
        hunter_text_match_score,
        pick_hunter_action_button,
        pick_hunter_target_row,
    )

    # The game's OCR reads 围巢鸟 as 囿巢鸟 on the recorded second page.
    rows = [
        Box(514, 332, 136, 41, name="塞润尼缇"),
        Box(574, 369, 78, 34, name="Lv. 80"),
        Box(820, 375, 36, 24, name="300"),
        Box(544, 488, 108, 52, name="黑之书"),
        Box(573, 529, 78, 35, name="Lv.80"),
        Box(578, 653, 74, 44, name="海囚"),
        Box(546, 814, 104, 42, name="囿巢鸟"),
    ]
    matched = pick_hunter_target_row(rows, "围巢鸟")
    assert matched is not None
    assert matched.y == 814 and matched.height == 42, matched
    assert hunter_text_match_score("囿巢鸟", "围巢鸟") >= 0.6
    assert pick_hunter_target_row(rows, "斑蝶") is None

    buttons = [
        Box(1751, 286, 49, 82, name="teleport"),
        Box(1751, 446, 49, 82, name="teleport"),
        Box(1751, 606, 49, 82, name="teleport"),
        Box(1751, 766, 49, 82, name="teleport"),
    ]
    chosen = pick_hunter_action_button(buttons, matched, 1080 * 0.09)
    assert chosen is not None and chosen.y == 766, chosen
    assert pick_hunter_action_button(
        buttons, Box(546, 120, 104, 42), 1080 * 0.09
    ) is None
    print("异象追猎目标选择规则通过")


def check_dna() -> None:
    import json
    from pathlib import Path

    from garden_pilot.games import get_game
    from garden_pilot.modules import REGISTRY
    from garden_pilot.tasks import get_spec

    profile = get_game("dna")
    assert profile.name == "二重螺旋"
    assert profile.screen == (1600, 900)
    module = REGISTRY.get("dna")
    assert getattr(module, "owns_game_session", False)
    for key in ("dna_daily", "dna_mijin"):
        spec = get_spec(key)
        assert spec.game == "dna", spec
        assert spec.kind == "task", spec
        assert spec.requires_ocr is False, spec
    dna_dir = Path(__file__).resolve().parent / "garden_pilot" / "dna"
    coco = dna_dir / "assets" / "coco_annotations.json"
    assert coco.is_file()
    labels = {
        item.get("name")
        for item in json.loads(coco.read_text(encoding="utf-8")).get("categories", [])
    }
    for name in ("lv_text", "track_point", "letter_select_not_use", "open_world_top_ui"):
        assert name in labels, name
    for name in ("0.png", "3.png", "19_open_world_ui.png"):
        assert (dna_dir / "assets" / "images" / name).is_file(), name
    from garden_pilot.dna.engine_runner import run_dna_task

    assert callable(run_dna_task)
    print("二重螺旋模块规则通过")


def check_dna_ui() -> None:
    """DNA UI package split, shared helpers and config-backed settings pages."""
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from garden_pilot.dna import settings as dna_settings
    from garden_pilot.dna.settings import DnaDailySettings
    from garden_pilot.dna.ui import (
        DnaDailyOptions,
        DnaDailyRunPage,
        DnaPage,
        DnaWeeklyPage,
    )
    from garden_pilot.ui_common import option_row, status_color
    from garden_pilot.ui_theme import FAILED as _theme_failed
    from garden_pilot.ui_theme import STOPPED as _theme_stopped

    assert status_color("已停止") == _theme_stopped[0]
    assert status_color("已停止", stopped="#217a5c") == "#217a5c"
    assert status_color("运行失败") == _theme_failed[0]
    assert status_color("运行中", fallback="#2b7785") == "#2b7785"
    assert option_row is not None

    app = _qt_app()
    page = DnaPage()
    assert [button.text() for button in page.tab_buttons] == ["每日任务", "周常任务"]
    assert page.current_index() == 0 and page.current_board is page.daily
    assert page.stack.count() == 2
    assert page.panels == [page.daily, page.weekly]
    assert isinstance(page.daily, DnaDailyRunPage)
    assert isinstance(page.weekly, DnaWeeklyPage)
    assert page.daily.game_key == "dna" and page.weekly.game_key == "dna"

    emitted: list[tuple[str, object]] = []
    page.run_requested.connect(lambda board: emitted.append(("run", board)))
    page.stop_requested.connect(lambda board: emitted.append(("stop", board)))
    page.snapshot_requested.connect(lambda board: emitted.append(("snap", board)))
    page.daily.start_button.click()
    page.weekly.run_requested.emit(page.weekly)
    page.daily.stop_requested.emit(page.daily)
    page.daily.snapshot_requested.emit(page.daily)
    assert emitted == [
        ("run", page.daily),
        ("run", page.weekly),
        ("stop", page.daily),
        ("snap", page.daily),
    ], emitted
    page.show_tab(1)
    assert page.current_index() == 1 and page.current_board is page.weekly
    assert page.tab_buttons[1].isChecked() and not page.tab_buttons[0].isChecked()
    page.show_tab(0)
    assert page.current_board is page.daily

    page.daily.set_status("已停止")
    assert page.daily.status_label.property("tone") == "stopped"
    page.daily.set_status("运行中")
    assert page.daily.status_label.property("tone") == "running"
    page.daily.set_status("运行失败")
    assert page.daily.status_label.property("tone") == "failed"
    # 方向 A 运行台：引擎阶段状态驱动步骤流水线。
    daily = page.daily
    daily.set_running(True)
    daily.set_status("每日入口 避险 1/5")
    assert daily._step_states.get("launch") == "running"
    daily.set_status("等待进入大世界")
    assert daily._step_states.get("launch") == "done"
    assert daily._step_states.get("login") == "running"
    daily.set_status("每日战斗 避险 1/5")
    assert daily._step_states.get("login") == "done"
    assert daily._step_states.get("battle") == "running"
    daily.set_status("每日领奖")
    assert daily._step_states.get("battle") == "done"
    assert daily._step_states.get("claim") == "running"
    # 新状态含「领奖」，必须走各自步骤而不是被通用领奖分支吞掉
    daily.set_status("吟游诗集领奖")
    assert daily._step_states.get("claim") == "done"
    assert daily._step_states.get("bard") == "running"
    daily.set_status("协会领奖")
    assert daily._step_states.get("bard") == "done"
    assert daily._step_states.get("guild") == "running"
    daily.set_running(False)
    daily.set_status("已完成")
    assert all(daily._step_states[key] == "done" for key in daily._run_step_keys)
    daily.set_status("空闲")

    panel = None
    page.deleteLater()
    app.processEvents()

    with tempfile.TemporaryDirectory(prefix="gp_dna_ui_check_") as temp:
        root = Path(temp)
        old_config_dir = dna_settings.CONFIG_DIR
        old_load, old_save = dna_settings.load_settings, dna_settings.save_settings
        saved_settings: list[DnaDailySettings] = []

        def fake_load(path=None):
            return DnaDailySettings(targets=["避险"], extra_tasks=["mijin"], exit_after=False)

        def fake_save(settings, path=None):
            saved_settings.append(settings)
            return root / "dna_daily.json"

        dna_settings.CONFIG_DIR = root
        dna_settings.load_settings = fake_load
        dna_settings.save_settings = fake_save
        try:
            options = DnaDailyOptions()
            assert options.target_checks["避险"].isChecked()
            assert not options.target_checks["扼守"].isChecked()
            assert options.combat.isChecked(), "default combat detection should match engine"
            options.target_checks["扼守"].setChecked(True)
            options.timeout.setValue(123)
            options.mode.setCurrentIndex(options.mode.findData("自动前进到开战"))
            options.forward.setValue(6.5)
            options.random.setChecked(True)
            options.combat.setChecked(True)
            options.mijin_check.setChecked(False)
            options.exit_check.setChecked(True)
            assert saved_settings[-1].targets == ["扼守"], saved_settings[-1]
            assert saved_settings[-1].extra_tasks == [], saved_settings[-1]
            assert saved_settings[-1].exit_after is True
            for name in ("AutoHedge", "Auto65ArtifactTask_Fast"):
                cfg = json.loads(
                    (root / "dna" / f"{name}.json").read_text(encoding="utf-8")
                )
                assert cfg["超时时间"] == 123, (name, cfg)
                assert cfg["随机游走"] is True, (name, cfg)
                assert cfg["挂机模式"] == "自动前进到开战", (name, cfg)
                assert cfg["开局向前走"] == 6.5, (name, cfg)
                assert cfg["战斗侦测"] is True, (name, cfg)
                assert cfg["角色"] == "黎瑟", (name, cfg)

            weekly = DnaWeeklyPage()
            assert weekly.TASKS[0][0] == "dna_mijin"
            assert weekly.mijin_timeout.value() == 180
            assert weekly.mijin_rounds.value() == 5
            assert weekly.mijin_role.currentText() == "止流"
            weekly.mijin_rounds.setValue(7)
            weekly.mijin_settle.setValue(1.5)
            mijin = json.loads(
                (root / "dna" / "AutoMijinTask.json").read_text(encoding="utf-8")
            )
            assert mijin["轮次"] == 7, mijin
            assert mijin["进本等待(秒)"] == 1.5, mijin
            assert mijin["使用角色"] == "止流", mijin
            assert mijin["超时时间"] == 180, mijin
        finally:
            dna_settings.CONFIG_DIR = old_config_dir
            dna_settings.load_settings, dna_settings.save_settings = old_load, old_save
    print("二重螺旋模块结构、设置页与界面自检通过")


def check_run_report_helpers() -> None:
    from datetime import date, timedelta

    from garden_pilot import run_reports

    yesterday = (date.today() - timedelta(days=1)).isoformat()
    day_before = (date.today() - timedelta(days=2)).isoformat()
    entry = {
        "task_keys": ["daily"],
        "outcome": "success",
        "started_at": f"{yesterday}T03:00:00",
    }
    assert run_reports._entry_logical_day(entry["started_at"], 5) == day_before
    assert run_reports._entry_logical_day(entry["started_at"], 0) == yesterday
    assert (
        run_reports.latest_task_result(
            "daily", day=day_before, reset_hour=5, history=[entry]
        )
        is entry
    )
    assert (
        run_reports.latest_task_result(
            "daily", day=day_before, reset_hour=0, history=[entry]
        )
        is None
    )
    assert (
        run_reports.latest_task_result(
            "daily", day=yesterday, reset_hour=0, history=[entry]
        )
        is entry
    )
    assert (
        run_reports.latest_plan_result(["daily"], reset_hour=5, history=[entry])
        is run_reports.latest_task_result(
            "daily", reset_hour=5, history=[entry]
        )
    )
    print("运行报告口径检查通过")


def check_gui_pages() -> None:
    """Split settings/log/report/schedule page modules still assemble in the app."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    import garden_app
    from garden_pilot.hotkeys import HotkeySettings
    from garden_pilot.plans import Plan
    from garden_pilot.ui_logs import LOG_SOURCES, LogsPage
    from garden_pilot.ui_reports import ReportsPage
    from garden_pilot.ui_schedule import (
        ModuleChip,
        ModuleLink,
        OneOffDialog,
        ScheduleCard,
        ScheduleDialog,
    )
    from garden_pilot.ui_settings import HotkeyEdit, SettingsPage

    assert garden_app.LogsPage is LogsPage and garden_app.LOG_SOURCES is LOG_SOURCES
    assert garden_app.ReportsPage is ReportsPage
    assert garden_app.SettingsPage is SettingsPage
    assert garden_app.ScheduleDialog is ScheduleDialog
    assert garden_app.ScheduleCard is ScheduleCard
    assert garden_app.OneOffDialog is OneOffDialog
    from garden_pilot.plans import OneOffPlan as _OneOff
    from garden_app import GardenWindow as _GardenWindow

    _off = _OneOff(id="o1", game="dna", date_text="2026-12-21", time_text="07:30")
    assert _GardenWindow._wake_entries([], [_off], "2026-12-21") == ["07:30"]
    assert _GardenWindow._wake_entries([], [_off], "2026-12-22") == []
    # Windows 通知必须登记自己的 AppUserModelID 和当前图标，不能落进 pythonw 的旧缓存。
    import inspect as _inspect

    identity_src = _inspect.getsource(garden_app._register_notification_identity)
    assert garden_app.APP_USER_MODEL_ID == "GardenPilot.GardenPilot"
    assert "SetCurrentProcessExplicitAppUserModelID" in identity_src
    assert "IconUri" in identity_src
    from garden_pilot.paths import ASSETS_DIR

    notifier_src = (
        ASSETS_DIR.parent
        / "garden_pilot"
        / "runtime"
        / "gpcore"
        / "notification"
        / "system.py"
    ).read_text(encoding="utf-8")
    assert "_register_app_user_model_id" in notifier_src and "IconUri" in notifier_src
    assert garden_app.GardenWindow._plan_target_game("engine", ["daily"]) == "wuthering"
    assert garden_app.GardenWindow._plan_target_game("worker", ["nte_routine"]) == "nte"
    assert garden_app.GardenWindow._plan_target_game("worker", ["dna_daily"]) == "dna"
    assert garden_app.GardenWindow._plan_target_game("worker", ["daily"]) == "wuthering"
    assert garden_app.GardenWindow._plan_target_game("worker", []) == ""

    class _SummaryStub:
        _latest_summary_path = staticmethod(garden_app.GardenWindow._latest_summary_path)

    summary = garden_app.GardenWindow._build_run_summary(
        _SummaryStub(),
        label="计划任务",
        outcome="failed",
        summaries=[
            {"issues": 2, "seconds": 5, "report_path": "a.html"},
            {"issues": 1, "seconds": 7, "daily_report_path": "d.html"},
        ],
        tasks=["每日"],
        started_at="2026-12-19 09:00:00",
        seconds=12,
        errors=["失败：x"],
        failures=[{"game": "异环", "module": "每日", "flow": "每日", "error": "x"}],
    )
    assert summary["issues"] == 3 and summary["seconds"] == 12
    assert summary["report_path"] == "a.html"
    assert summary["daily_report_path"] == "d.html"
    assert summary["failures"][0]["game"] == "异环"

    # 三模块每日页流程步骤统一为简短名词短语，同类步骤同名。
    from garden_pilot.dna.ui.run import _STEP_LABELS as DNA_STEPS
    from garden_pilot.nte.ui.daily import _STEP_LABELS as NTE_STEPS
    from garden_pilot.ww.daily_page import _STEP_LABELS as WW_STEPS

    assert WW_STEPS["launch"] == DNA_STEPS["launch"] == "游戏启动"
    assert WW_STEPS["login"] == DNA_STEPS["login"] == "大世界"
    verbs = (
        "启动",
        "登录",
        "进入",
        "领取",
        "刷取",
        "挑战",
        "检查",
        "融合",
        "赠送",
        "完成",
        "购买",
        "派送",
        "清空",
    )
    for labels in (WW_STEPS, NTE_STEPS, DNA_STEPS):
        for label in labels.values():
            assert "·" not in label and not label.endswith("领奖"), label
            assert not label.startswith(verbs), label
            assert len(label) <= 6, label

    # 悬浮窗同时列出正在执行和待执行的任务，行名沿用计划模块名。
    from garden_pilot.run_hud import HudRow, hud_group_labels, hud_group_rows

    assert hud_group_labels("engine", ["daily"]) == [
        ("鸣潮每日", frozenset({"daily"}))
    ]
    assert [label for label, _folded in hud_group_labels(
        "worker", ["nte_routine", "nte_gift", "nte_volleyball"]
    )] == ["异环每日"]
    rows = hud_group_rows(
        "worker",
        ["nte_volleyball", "nte_fishing"],
        state="running",
        current_key="nte_volleyball",
        detail="运行中",
    )
    assert [(r.title, r.state, r.detail, r.action) for r in rows] == [
        ("异环-排球之星", "running", "", "stop"),
        ("异环-钓鱼", "pending", "", ""),
    ]
    rows = hud_group_rows(
        "worker",
        ["nte_volleyball", "nte_fishing"],
        state="running",
        current_key="nte_fishing",
        detail="正在抛竿 → 第 3 次",
    )
    assert [(r.title, r.detail) for r in rows] == [("异环-钓鱼", "正在抛竿 → 第 3 次")]
    rows = hud_group_rows(
        "worker", ["dna_daily", "dna_mijin"], state="pending"
    )
    assert [(r.title, r.state) for r in rows] == [
        ("二重螺旋每日", "pending"),
        ("二重螺旋-迷津", "pending"),
    ]

    from types import SimpleNamespace

    class _HudStub:
        _hud_short = staticmethod(garden_app.GardenWindow._hud_short)
        _hud_worker_keys = staticmethod(garden_app.GardenWindow._hud_worker_keys)
        _hud_queued_rows = garden_app.GardenWindow._hud_queued_rows
        _hud_parallel_snapshot = garden_app.GardenWindow._hud_parallel_snapshot
        _hud_running_snapshot = garden_app.GardenWindow._hud_running_snapshot
        _hud_final_snapshot = garden_app.GardenWindow._hud_final_snapshot

    def _hud_stub(**values):
        stub = _HudStub()
        defaults = dict(
            _parallel_run=None,
            _background_plan_name="",
            ww_engine_worker=None,
            nte_launch_worker=None,
            worker=None,
            _active_run_label="",
            _last_schedule_status="",
            _nte_launch_keys=[],
            active_ww_engine_status_label=None,
            _active_ww_engine_label="",
            _auto_sequence_active=False,
            _active_auto_step=None,
            _auto_plans=[],
            _auto_release_pending=False,
            _auto_run_failed=False,
            _run_failed=False,
            _schedule_queue=[],
            _lane_release_pending=set(),
            _run_hud_stop_requested=False,
        )
        defaults.update(values)
        for key, value in defaults.items():
            setattr(stub, key, value)
        return stub

    auto_snap = _hud_stub(
        _background_plan_name="晚间日常",
        _auto_sequence_active=True,
        _active_auto_step=("worker", ["nte_volleyball", "nte_volleyball_energy"]),
        _auto_plans=[("worker", ["nte_fishing"]), ("worker", ["dna_daily"])],
    )._hud_running_snapshot()
    assert auto_snap["title"] == "晚间日常"
    assert [(r.title, r.state) for r in auto_snap["rows"]] == [
        ("异环-排球之星", "running"),
        ("异环-排球清活力", "pending"),
        ("异环-钓鱼", "pending"),
        ("二重螺旋每日", "pending"),
    ]
    worker_snap = _hud_stub(
        worker=SimpleNamespace(
            task_keys=["nte_routine", "nte_gift"], current_key="nte_routine"
        ),
        _active_run_label="异环每日",
        _last_schedule_status="正在领取奖励",
    )._hud_running_snapshot()
    assert worker_snap["title"] == ""
    assert [(r.title, r.detail, r.state, r.action) for r in worker_snap["rows"]] == [
        ("异环每日", "正在领取奖励", "running", "stop")
    ]
    assert worker_snap["final_title"] == "异环每日"
    lane = SimpleNamespace(
        lane_id="client",
        label="客户端轨",
        task_keys=["nte_volleyball", "nte_fishing"],
        groups=[("worker", ["dna_daily"])],
        current_kind="worker",
        current_keys=["nte_volleyball", "nte_fishing"],
        active_kind="worker",
        active_label="异环-排球之星",
        worker=SimpleNamespace(current_key="nte_volleyball"),
        last_status="正在接发球",
        failed=False,
        done=False,
        stopping=False,
    )
    run = SimpleNamespace(
        plan_name="早间日常",
        auto_keys=["nte_volleyball", "nte_fishing", "dna_daily"],
        lanes={"client": lane},
    )
    parallel_snap = _hud_stub(_parallel_run=run)._hud_running_snapshot()
    assert parallel_snap["title"] == "早间日常"
    assert [(r.title, r.state) for r in parallel_snap["rows"]] == [
        ("异环-排球之星", "running"),
        ("异环-钓鱼", "pending"),
        ("二重螺旋每日", "pending"),
    ]
    final_stub = _hud_stub(
        _last_schedule_status="运行失败", _run_failed=True
    )
    final_snap = final_stub._hud_final_snapshot(worker_snap)
    assert final_snap["caption"] == "failed"
    assert final_snap["title"] == "异环每日"
    assert final_snap["rows"] == [HudRow("本次运行", "运行失败", "failed", "run")]

    app = _qt_app()
    widgets = []
    try:
        settings_page = SettingsPage(HotkeySettings())
        assert [button.text() for button in settings_page.tab_buttons] == [
            "快捷键",
            "后台与启动",
            "通知",
            "运行维护",
        ]
        settings_page.show_tab(2)
        assert (
            settings_page.current_index() == 2
            and settings_page.tab_buttons[2].isChecked()
            and not settings_page.tab_buttons[0].isChecked()
        )
        settings_page.show_tab(0)
        assert settings_page.values()["toggle"] == HotkeySettings().toggle
        apply_sources = []
        settings_page.apply_requested.connect(
            lambda _values: apply_sources.append(settings_page.apply_source)
        )
        settings_page.background_save_button.click()
        settings_page.serverchan_save_button.click()
        settings_page.apply_button.click()
        assert apply_sources == ["background", "notifications", "hotkeys"]
        settings_page.hotkey_panel.set_status("快捷键已保存")
        settings_page.set_status("通知已保存", source="notifications")
        settings_page.set_status("后台已保存", source="background")
        assert settings_page.status_label.text() == "快捷键已保存"
        assert settings_page.serverchan_status_label.text() == "通知已保存"
        assert settings_page.background_status_label.text() == "后台已保存"

        # 每个分段只保存自己的配置：后台不动通知开关，通知不动后台字段，快捷键不碰其余两类。
        from garden_pilot.app_settings import AppSettings as _AppSettings
        from garden_pilot.notifications import ServerChanSettings as _ServerChanSettings

        save_calls = {"hotkey": [], "serverchan": [], "app": [], "apply": []}
        saved_functions = (
            garden_app.save_hotkey_settings,
            garden_app.save_serverchan_settings,
            garden_app.save_app_settings,
        )
        garden_app.save_hotkey_settings = lambda s: save_calls["hotkey"].append(s)
        garden_app.save_serverchan_settings = lambda s: save_calls["serverchan"].append(s)
        garden_app.save_app_settings = lambda s: save_calls["app"].append(s)
        try:
            class _SettingsOwner:
                pass

            for _name in (
                "_apply_hotkey_settings_from_ui",
                "_apply_hotkeys_from_ui",
                "_apply_background_settings_from_ui",
                "_apply_notification_settings_from_ui",
                "_serverchan_from_values",
            ):
                setattr(_SettingsOwner, _name, _GardenWindow.__dict__[_name])
            owner = _SettingsOwner()
            owner.settings_page = settings_page
            owner.hotkey_settings = HotkeySettings()
            owner.app_settings = _AppSettings(close_action="tray", notify_on_finish=True)
            owner.serverchan_settings = _ServerChanSettings()
            owner._apply_hotkey_settings = lambda s: (
                save_calls["apply"].append(s) or ("已启用", False)
            )
            owner._apply_app_settings = lambda s: (
                save_calls["app"].append(s) or (True, "后台设置已保存。")
            )
            values = dict(settings_page.values())
            values["notify_on_finish"] = False
            values["close_action"] = "exit"
            settings_page._apply_source = "background"
            owner._apply_hotkey_settings_from_ui(dict(values))
            assert save_calls["app"] and not save_calls["hotkey"]
            assert not save_calls["serverchan"] and not save_calls["apply"]
            assert save_calls["app"][-1].notify_on_finish is True
            assert save_calls["app"][-1].close_action == "exit"
            assert settings_page.background_status_label.text() == "已保存后台与启动设置。"
            save_calls["app"].clear()
            settings_page._apply_source = "notifications"
            owner._apply_hotkey_settings_from_ui(dict(values))
            assert save_calls["serverchan"] and save_calls["app"]
            assert not save_calls["hotkey"] and not save_calls["apply"]
            assert save_calls["app"][-1].close_action == "tray"
            assert save_calls["app"][-1].notify_on_finish is False
            assert settings_page.serverchan_status_label.text() == "已保存通知设置。"
            save_calls["app"].clear()
            save_calls["serverchan"].clear()
            settings_page._apply_source = "hotkeys"
            owner._apply_hotkey_settings_from_ui(dict(values))
            assert save_calls["hotkey"] and save_calls["apply"]
            assert not save_calls["serverchan"] and not save_calls["app"]
            assert settings_page.status_label.text() == "已保存快捷键设置。"
        finally:
            (
                garden_app.save_hotkey_settings,
                garden_app.save_serverchan_settings,
                garden_app.save_app_settings,
            ) = saved_functions
        logs_page = LogsPage()
        logs_page.append("任务", "界面拆分检查")
        assert len(logs_page.entries) == 1
        reports_page = ReportsPage()
        assert reports_page.tree.columnCount() == 6
        dialog = ScheduleDialog()
        assert dialog.values()["tasks"] == ["daily"]
        assert "repeat" not in dialog.values() and "days" not in dialog.values()
        plan = Plan.from_dict(
            {
                "name": "界面检查",
                "time_text": "09:00",
                "task_keys": ["daily", "dna_daily"],
            }
        )
        card = ScheduleCard(plan)
        assert card.row is plan
        chip = ModuleChip(0, "daily", "每日")
        link = ModuleLink()
        edit = HotkeyEdit()
        edit.set_hotkey("F9")
        assert edit.hotkey() == "F9"
        from garden_pilot.ui_rail import RailGardenArt

        rail_art = RailGardenArt()
        assert rail_art.height() == 236
        widgets = [
            settings_page,
            logs_page,
            reports_page,
            dialog,
            card,
            chip,
            link,
            edit,
            rail_art,
        ]
    finally:
        for widget in widgets:
            widget.deleteLater()
        app.processEvents()
    print("界面模块拆分检查通过")


def check_logs_and_backup() -> None:
    import tempfile
    import time as _time
    import zipfile
    from pathlib import Path

    from garden_pilot import config_backup, run_reports

    old_log_dir = run_reports.LOG_DIR
    with tempfile.TemporaryDirectory() as tmp:
        log_dir = Path(tmp) / "logs"
        log_dir.mkdir()
        old_rotated = log_dir / "nte_engine.2020-01-01.log"
        fresh_rotated = log_dir / "nte_engine.2026-12-18.log"
        active = log_dir / "nte_engine.log"
        old_rotated.write_text("old", encoding="utf-8")
        fresh_rotated.write_text("fresh", encoding="utf-8")
        active.write_text("active", encoding="utf-8")
        shots = log_dir / "screenshots"
        shots.mkdir()
        old_shot = shots / "old.png"
        new_shot = shots / "new.png"
        old_shot.write_text("old", encoding="utf-8")
        new_shot.write_text("new", encoding="utf-8")
        old_time = _time.time() - 30 * 86400
        os.utime(old_rotated, (old_time, old_time))
        now_time = _time.time()
        os.utime(fresh_rotated, (now_time, now_time))
        os.utime(active, (old_time, old_time))
        os.utime(old_shot, (old_time, old_time))
        os.utime(new_shot, (now_time, now_time))
        run_reports.LOG_DIR = log_dir
        try:
            result = run_reports.prune_logs()
        finally:
            run_reports.LOG_DIR = old_log_dir
        assert not old_rotated.exists() and fresh_rotated.exists() and active.exists()
        assert not old_shot.exists() and new_shot.exists()
        assert result["files"] == 2, result

    old_config = config_backup.CONFIG_DIR
    old_log = config_backup.LOG_DIR
    with tempfile.TemporaryDirectory() as tmp:
        config_dir = Path(tmp) / "config"
        out_dir = Path(tmp) / "logs"
        cache_file = config_dir / "dna" / "home" / "cache" / "blob.bin"
        user_file = config_dir / "dna" / "home" / "profile.json"
        cache_file.parent.mkdir(parents=True)
        user_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_bytes(b"cache")
        user_file.write_text('{"keep": true}', encoding="utf-8")
        config_backup.CONFIG_DIR = config_dir
        config_backup.LOG_DIR = out_dir
        try:
            archive_path = config_backup.export_config()
            with zipfile.ZipFile(archive_path) as archive:
                names = set(archive.namelist())
            assert "config/dna/home/profile.json" in names, names
            assert not any("/cache/" in name for name in names), names
            (config_dir / "dna" / "home" / "profile.json").write_text("old", encoding="utf-8")
            backup_path = config_backup.restore_config(archive_path)
            assert backup_path.is_file()
            assert user_file.read_text(encoding="utf-8") == '{"keep": true}'
        finally:
            config_backup.CONFIG_DIR = old_config
            config_backup.LOG_DIR = old_log
    print("日志保留与配置备份检查通过")


def check_notifications() -> None:
    from garden_pilot.notifications import build_payload

    title, desp = build_payload(
        {
            "label": "每日计划",
            "outcome": "failed",
            "seconds": 1010,
            "tasks": ["二重螺旋每日 → 异环每日"],
            "task_results": [
                {"name": "二重螺旋每日", "outcome": "success"},
                {
                    "name": "异环每日",
                    "outcome": "failed",
                    "flow": "运通全城",
                    "error": "运通全城未完成",
                },
            ],
            "started_at": "2026-12-20 08:07:30",
            "error": "运通全城未完成",
            "failures": [
                {
                    "game": "异环",
                    "module": "异环每日",
                    "flow": "运通全城",
                    "error": "运通全城未完成",
                }
            ],
        }
    )
    assert "运行失败" in title, title
    lines = desp.splitlines()
    assert lines[0] == "- **任务**：", lines
    assert lines[1].strip() == "1. 二重螺旋每日 成功", lines
    assert lines[2].strip() == "2. 异环每日 失败 运通全城未完成", lines
    assert lines[3] == "- **开始**：2026-12-20 8:07", lines
    assert lines[4] == "- **用时**：16分50秒", lines
    print("通知格式检查通过")


def main() -> int:
    templates = check_templates()
    check_matching(templates)
    check_logic(templates)
    check_daily_tasks()
    check_ww()
    check_nte_ui()
    check_nte()
    check_nte_character_center()
    check_nte_claim_pills()
    check_nte_boss_phase_detection()
    check_volleyball_energy_rules()
    check_nte_hunter_selection()
    check_dna_ui()
    check_dna()
    check_hotkeys()
    check_run_report_helpers()
    check_gui_pages()
    check_logs_and_backup()
    check_notifications()
    if "--ocr" in sys.argv:
        check_ocr()
    window = find_game_window()
    print("游戏窗口：", window.title if window else "未找到")
    _shutdown_qt()
    print("离线自检通过")
    return 0


def _shutdown_qt() -> None:
    """在 QApplication 仍存活时处理挂起的删除事件，避免退出阶段 Qt 析构崩溃。"""
    app = _QT_APP
    if app is None:
        return
    try:
        from PySide6.QtCore import QEvent

        for widget in list(app.topLevelWidgets()):
            try:
                widget.close()
                widget.deleteLater()
            except Exception:
                pass
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    except Exception:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
