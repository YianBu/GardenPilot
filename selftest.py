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

from garden_pilot import selftest_kit


def _qt_app():
    return selftest_kit.qt_app()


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
    from garden_pilot.ww import garden_logic as gl

    assert runner.is_garden_done(["6000", "6000"]), "double 6000 should mean finished"
    assert runner.is_garden_done(["6000"]), "未知读数要退出并复核，不能自动再开"
    assert not gl.is_weekly_garden_completed(["6000"])
    assert gl.garden_progress(["4200/6000"]) == 4200
    assert gl.garden_progress(["4200/6000", "6000/6000"]) is None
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
    from garden_pilot.tasks import (
        TASK_SPECS,
        get_spec,
        notification_task_label,
        report_task_label,
    )

    keys = [spec.key for spec in TASK_SPECS]
    assert keys == [
        "garden",
        "nte_routine",
        "nte_fishing",
        "nte_volleyball",
        "nte_volleyball_energy",
        "nte_trackless",
        "nte_fish_frenzy",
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
        "ap_daily",
        "ap_home_daily",
        "ap_commission_daily",
        "ap_claim_daily",
        "ap_home_production",
        "ap_shiny_treasure",
        "ap_weekly_wange",
        "ap_weekly_crisis",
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
    assert get_spec("nte_trackless").name == "异环-轨外之境"
    assert get_spec("nte_fish_frenzy").name == "异环-渔获大作战"
    assert get_spec("nte_trackless").weekly and get_spec("nte_fish_frenzy").weekly
    assert get_spec("nte_city_delivery").name == "运通全城"
    assert get_spec("dna_mijin").name == "二重螺旋-迷津"
    assert get_spec("ap_daily").name == "蓝色星原每日"
    assert get_spec("ap_home_daily").name == "家园每日"
    assert get_spec("ap_commission_daily").name == "委托每日"
    assert get_spec("ap_claim_daily").name == "每日收菜"
    assert get_spec("ap_home_production").name == "制作出售"
    assert get_spec("ap_shiny_treasure").name == "闪亮奇珍"
    assert get_spec("ap_weekly_wange").name == "蓝色星原-往厄残影"
    assert get_spec("ap_weekly_wange").weekly and get_spec("ap_weekly_wange").weekly_day is None
    assert get_spec("ap_weekly_wange").group == "周常任务"
    assert get_spec("ap_weekly_crisis").name == "蓝色星原-危机讨伐"
    assert get_spec("ap_weekly_crisis").weekly and get_spec("ap_weekly_crisis").weekly_day is None
    assert get_spec("ap_weekly_crisis").group == "周常任务"
    assert get_spec("sp_daily").name == "白银之城每日"
    assert get_spec("sp_estate").name == "城市地产"
    assert get_spec("sp_mail").name == "邮件"
    assert get_spec("sp_training").name == "历练"
    assert get_spec("sp_roam").name == "城中漫游/足迹"
    assert get_spec("sp_detective").name == "侦探行令"
    assert get_spec("sp_coffee").name == "白银之城-咖啡工坊"
    assert get_spec("sp_coffee").weekly and get_spec("sp_coffee").weekly_day == 0
    assert get_spec("sp_coffee").group == "周常任务"
    assert get_spec("sp_reputation").name == "声望奖励"
    assert get_spec("sp_achievement").name == "成就奖励"
    assert get_spec("sp_hotel").name == "白银之城-旅馆"
    assert get_spec("sp_hotel").weekly and get_spec("sp_hotel").weekly_day is None
    assert get_spec("sp_hotel").group == "周常任务"
    assert get_spec("sp_weekly_review").name == "白银之城-重案回顾（每周）"
    # 重案回顾（每周最多 3 次）已并入每日主任务；不绑定周常执行日（weekly_day=None），完成由任务自己写标记。
    assert get_spec("sp_weekly_review").weekly and get_spec("sp_weekly_review").weekly_day is None
    assert get_spec("sp_weekly_review").group == "每日任务"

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
    assert "--background" not in captured["xml"]
    assert "--tray" not in captured["xml"]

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
    assert "<WakeToRun>true</WakeToRun>" in wake_xml
    no_wake_xml = build_wake_task_xml(
        ["07:00"],
        r"C:\GardenPilot\GardenPilot.exe",
        r"C:\GardenPilot",
        wake_to_run=False,
    )
    assert "<WakeToRun>false</WakeToRun>" in no_wake_xml
    source_wake_xml = build_wake_task_xml(
        ["07:00"],
        r"C:\venv\Scripts\pythonw.exe",
        r"C:\GardenPilot",
        wake_to_run=True,
        launch_args='"C:\\GardenPilot\\garden_app.py"',
    )
    assert (
        '<Arguments>"C:\\GardenPilot\\garden_app.py" --background</Arguments>'
        in source_wake_xml
    )
    scheduler.sync_wake_task(["07:00"])
    assert captured["name"] == WAKE_TASK_NAME
    assert "--tasks" not in captured["xml"]
    assert "garden_app.py\" --background</Arguments>" in captured["xml"]
    assert "<WakeToRun>true</WakeToRun>" in captured["xml"]
    scheduler.sync_wake_task(["07:00"], wake_to_run=False)
    assert "<WakeToRun>false</WakeToRun>" in captured["xml"]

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
    assert loaded_app.wake_for_plans is True
    save_app_settings(
        AppSettings(close_action="exit", autostart_enabled=True, wake_for_plans=False),
        app_path,
    )
    assert load_app_settings(app_path).wake_for_plans is False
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
        "ap_daily",
        "sp_daily",
    ]
    assert schedule_plan_name(["daily"]) == "鸣潮每日"
    assert schedule_plan_name(["nte_routine"]) == "异环每日"
    assert schedule_plan_name(["ap_daily"]) == "蓝色星原每日"
    assert schedule_plan_name(["sp_daily"]) == "白银之城每日"
    assert schedule_plan_name(["sp_coffee"]) == "白银之城-咖啡工坊"
    assert report_task_label(["ap_daily", "ap_home_daily"]) == "蓝色星原每日"
    assert report_task_label(["sp_daily", "sp_estate"]) == "白银之城每日"
    assert report_task_label(["sp_daily", "sp_coffee"]) == "白银之城每日"
    assert notification_task_label(["sp_coffee"]) == "白银之城-咖啡工坊"
    assert schedule_plan_name(["sp_hotel"]) == "白银之城-旅馆"
    assert schedule_plan_name(["sp_weekly_review"]) == "白银之城-重案回顾（每周）"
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
    assert _GardenWindow._wake_entries([], [_off], "2026-12-21") == ["2026-12-21T07:30"]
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

    # 导航解析：侧栏标签与游戏名都能定位页面 key（游戏页从游戏库进入）。
    from garden_pilot.modules import REGISTRY as _REGISTRY

    class _NavStub:
        nav_entries = [
            ("schedule", "计划任务"),
            ("library", "游戏库"),
            ("reports", "运行报告"),
            ("logs", "日志"),
            ("settings", "设置"),
            ("about", "关于"),
        ]
        game_modules = {module.key: module for module in _REGISTRY.modules}

    for label, expected in (
        ("游戏库", "library"),
        ("计划任务", "schedule"),
        ("运行报告", "reports"),
        ("关于", "about"),
        ("鸣潮", "wuthering"),
        ("异环", "nte"),
        ("二重螺旋", "dna"),
        ("蓝色星原", "ap"),
        ("白银之城", "sp"),
        ("不存在", ""),
    ):
        assert _GardenWindow._nav_key(_NavStub(), label) == expected, label

    from garden_pilot import updates as _updates, version as _version
    from garden_pilot.ui_about import AboutPage

    assert garden_app.AboutPage is AboutPage
    assert _version.version_tag() == f"v{_version.VERSION}"
    assert _version.bump_version("1.0.0") == "1.0.1"
    assert _version.bump_version("1.0.9") == "1.1.0"
    assert _version.bump_version("1.9.9") == "2.0.0"
    assert _updates.parse_release({"tag_name": "v1.2.3"})["version"] == "1.2.3"
    assert _updates.is_newer("1.0.1", "1.0.0") and not _updates.is_newer("1.0.0", "1.0.0")
    _update_release = _updates.parse_release(
        {
            "tag_name": "v9.9.9",
            "assets": [
                {
                    "name": "GardenPilot-v9.9.9-win64.zip",
                    "browser_download_url": (
                        "https://github.com/YianBu/GardenPilot/releases/download/"
                        "v9.9.9/GardenPilot-v9.9.9-win64.zip"
                    ),
                    "size": 5,
                    "digest": "sha256:" + "0" * 64,
                }
            ],
        }
    )
    assert _updates.update_target(_update_release, frozen=True)["kind"] == "package"
    assert _updates.update_target(_update_release, frozen=False)["kind"] == "source"
    assert _updates.update_target({"version": "9.9.9", "tag": "v9.9.9"}, frozen=True) is None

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

    # 悬浮窗子会话监控开关行：未连接不显示；连接中提示；已连接/运行中可开关监控窗口。
    from garden_pilot.orchestration.hud import child_session_row

    assert child_session_row(None) is None
    assert child_session_row({"session": None}, running=False, remote_run=False) is None
    connecting = child_session_row({"session": None}, running=True, remote_run=True)
    assert connecting["status"] == "正在连接子会话…" and not connecting["enabled"]
    failed = child_session_row(
        {"session": None, "error": "连接子会话超时"}, running=True, remote_run=True
    )
    assert failed["status"] == "子会话连接失败" and failed["tone"] == "error"
    idle = child_session_row({"session": 12, "busy": False, "preview_visible": False})
    assert idle["status"] == "子会话 #12 · 已连接" and idle["enabled"]
    assert idle["checked"] is False and idle["tone"] == "idle"
    active = child_session_row({"session": 12, "busy": True, "preview_visible": True})
    assert active["status"] == "子会话 #12 · 运行中" and active["tone"] == "running"
    assert active["checked"] is True and active["enabled"]
    remote = child_session_row(
        {"session": 12, "busy": False, "preview_visible": False},
        running=True,
        remote_run=True,
    )
    assert remote["status"] == "子会话 #12 · 运行中"

    from types import SimpleNamespace

    class _HudStub:
        _hud_short = staticmethod(garden_app.GardenWindow._hud_short)
        _hud_worker_keys = staticmethod(garden_app.GardenWindow._hud_worker_keys)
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
        _schedule_queue=[SimpleNamespace(name="明早计划")],
        _auto_sequence_active=True,
        _active_auto_step=("worker", ["nte_volleyball", "nte_volleyball_energy"]),
        _auto_plans=[("worker", ["nte_fishing"]), ("worker", ["dna_daily"])],
    )._hud_running_snapshot()
    assert auto_snap["title"] == "异环"
    assert [(r.title, r.state) for r in auto_snap["rows"]] == [
        ("异环-排球之星", "running"),
        ("异环-排球清活力", "pending"),
    ]
    release_snap = _hud_stub(
        _auto_sequence_active=True,
        _auto_release_pending=True,
        _active_auto_game="nte",
        _active_auto_step=("worker", ["dna_daily"]),
    )._hud_running_snapshot()
    assert release_snap["title"] == "异环"
    assert [r.title for r in release_snap["rows"]] == ["等待游戏退出…"]
    worker_snap = _hud_stub(
        worker=SimpleNamespace(
            task_keys=["nte_routine", "nte_gift"], current_key="nte_routine"
        ),
        _active_run_label="异环每日",
        _last_schedule_status="正在领取奖励",
    )._hud_running_snapshot()
    assert worker_snap["title"] == "异环"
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
    assert parallel_snap["title"] == "异环"
    assert [(r.title, r.state) for r in parallel_snap["rows"]] == [
        ("异环-排球之星", "running"),
        ("异环-钓鱼", "pending"),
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
            "子会话",
            "通知",
            "运行维护",
            "主题",
        ]
        settings_page.show_tab(2)
        assert (
            settings_page.current_index() == 2
            and settings_page.tab_buttons[2].isChecked()
            and not settings_page.tab_buttons[0].isChecked()
        )
        settings_page.show_tab(0)
        assert settings_page.values()["toggle"] == HotkeySettings().toggle
        assert not hasattr(settings_page.child_session_panel, "game_checks")
        child_values = settings_page.values()["child_session"]
        assert set(child_values) == {"elevate", "close_on_exit"}
        apply_sources = []
        settings_page.apply_requested.connect(
            lambda _values: apply_sources.append(settings_page.apply_source)
        )
        settings_page.background_save_button.click()
        settings_page.serverchan_save_button.click()
        settings_page.apply_button.click()
        assert apply_sources == ["background", "notifications", "hotkeys"]
        settings_page.child_session_panel.save_button.click()
        assert apply_sources[-1] == "child_session"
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
            owner.app_settings = _AppSettings(close_action="tray", notify_on_finish=True, theme="moon")
            owner.serverchan_settings = _ServerChanSettings()
            owner._apply_hotkey_settings = lambda s: (
                save_calls["apply"].append(s) or ("已启用", False)
            )
            owner._apply_app_settings = lambda s: (
                save_calls["app"].append(s) or (True, "后台设置已保存。")
            )
            assert settings_page.wake_for_plans_check.isChecked() is True
            values = dict(settings_page.values())
            assert values["wake_for_plans"] is True
            values["notify_on_finish"] = False
            values["close_action"] = "exit"
            values["wake_for_plans"] = False
            settings_page._apply_source = "background"
            owner._apply_hotkey_settings_from_ui(dict(values))
            assert save_calls["app"] and not save_calls["hotkey"]
            assert not save_calls["serverchan"] and not save_calls["apply"]
            assert save_calls["app"][-1].notify_on_finish is True
            assert save_calls["app"][-1].close_action == "exit"
            assert save_calls["app"][-1].wake_for_plans is False
            assert save_calls["app"][-1].theme == "moon"
            assert settings_page.background_status_label.text() == "已保存后台与启动设置。"
            save_calls["app"].clear()
            settings_page._apply_source = "notifications"
            owner._apply_hotkey_settings_from_ui(dict(values))
            assert save_calls["serverchan"] and save_calls["app"]
            assert not save_calls["hotkey"] and not save_calls["apply"]
            assert save_calls["app"][-1].close_action == "tray"
            assert save_calls["app"][-1].notify_on_finish is False
            assert save_calls["app"][-1].wake_for_plans is True
            assert save_calls["app"][-1].theme == "moon"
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
        assert dialog.values()["logoff_child_session"] is False
        assert "repeat" not in dialog.values() and "days" not in dialog.values()
        plan = Plan.from_dict(
            {
                "name": "界面检查",
                "time_text": "09:00",
                "task_keys": ["daily", "dna_daily"],
                "logoff_child_session": True,
            }
        )
        assert plan.logoff_child_session is True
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

        # 游戏库：卡片点击发出游戏 key，今日状态沿用收获印章五态。
        from garden_pilot.ui_library import GameLibraryPage

        library = GameLibraryPage(
            [
                ("wuthering", "鸣潮", "每日任务与周常任务。", "daily"),
                ("ap", "蓝色星原", "家园与委托。", "ap_daily"),
                ("plain", "测试游戏", "不支持子会话。", ""),
            ],
            child_session_games={"ap": True},
            session_specs={
                "wuthering": True,
                "ap": True,
                "plain": False,
            },
        )
        picked = []
        library.game_selected.connect(picked.append)
        library.cards["ap"].clicked.emit("ap")
        assert picked == ["ap"]
        ap_combo = library.cards["ap"].session_combo
        ww_combo = library.cards["wuthering"].session_combo
        assert [ap_combo.itemText(i) for i in range(ap_combo.count())] == [
            "主桌面",
            "子会话",
        ]
        assert [ww_combo.itemText(i) for i in range(ww_combo.count())] == [
            "主桌面",
            "子会话",
        ]
        assert library.cards["plain"].session_combo.count() == 1
        assert library.cards["plain"].session_combo.itemText(0) == "主桌面"
        assert library.cards["plain"].session_mode() == "desktop"
        assert library.cards["ap"].session_mode() == "child_session"
        assert ap_combo.currentText() == "子会话"
        assert library.cards["wuthering"].session_mode() == "desktop"
        assert ww_combo.currentText() == "主桌面"
        session_changes = []
        library.session_mode_changed.connect(
            lambda key, mode: session_changes.append((key, mode))
        )
        ww_combo.setCurrentIndex(ww_combo.findData("child_session"))
        assert session_changes == [("wuthering", "child_session")]
        assert library.cards["wuthering"].child_session_enabled() is True
        library.set_child_session_states({"wuthering": False, "ap": False})
        assert session_changes == [("wuthering", "child_session")]
        assert library.cards["wuthering"].session_mode() == "desktop"
        assert library.cards["ap"].session_mode() == "desktop"
        assert ap_combo.currentText() == "主桌面"
        library.set_child_session("ap", True, emit=True)
        assert session_changes[-1] == ("ap", "child_session")
        assert ap_combo.currentText() == "子会话"
        library.set_child_session("plain", True, emit=True)
        assert library.cards["plain"].session_mode() == "desktop"
        assert session_changes[-1] == ("plain", "desktop")
        assert library.cards["ap"].state_label.text() == "待执行"
        library.set_states({"ap_daily": ("done", "09:12 完成")})
        assert library.cards["ap"].state_label.text() == "今日已领"
        assert library.cards["ap"].state_label.property("state") == "done"
        assert library.cards["wuthering"].state_label.text() == "待执行"
        library.set_states({"ap_daily": ("running", "09:12 运行中")})
        assert library.cards["ap"].state_label.property("state") == "running"
        library.set_states({"ap_daily": ("unknown", "")})
        assert library.cards["ap"].state_label.property("state") == "pending"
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
            library,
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
        fresh_rotated = log_dir / _time.strftime("nte_engine.%Y-%m-%d.log")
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
    from garden_pilot.notifications import (
        build_payload,
        build_request_params,
        build_short,
        normalize_api_url,
        resolve_endpoint,
    )

    # 简洁格式：只保留「各游戏完成情况」与「出错位置」，不再展开时间/用时/问题流水。
    title, desp = build_payload(
        {
            "label": "每日计划",
            "outcome": "failed",
            "seconds": 1010,
            "started_at": "2026-12-20 08:07:30",
            "error": "运通全城未完成",
            "issues": 3,
            "issue_items": [
                {"at": "08:20:17", "kind": "警告", "message": "警告：示例一"},
                {"at": "08:21:00", "kind": "警告", "message": "警告：示例二"},
                {"at": "08:22:00", "kind": "警告", "message": "警告：示例三"},
            ],
            "task_results": [
                {"name": "二重螺旋每日", "outcome": "success", "game": "dna"},
                {
                    "name": "异环每日",
                    "outcome": "failed",
                    "game": "nte",
                    "error": "运通全城未完成",
                },
            ],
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
    assert title == "GardenPilot 运行失败：异环每日", title
    lines = desp.splitlines()
    assert lines[0] == "**各游戏完成情况**", lines
    assert "- 二重螺旋：已完成" in lines, lines
    assert "- 异环：异环每日 失败" in lines, lines
    assert "**出错位置**" in lines, lines
    assert "- 异环每日：运通全城未完成" in lines, lines
    for unwanted in ("**任务**", "**开始**", "**用时**", "**问题**", "示例一"):
        assert unwanted not in desp, desp

    # Server酱³：SendKey 自动转 API URL；short 是通知卡片直接显示的纯文本摘要；tags 仅 ³ 发送。
    success_summary = {
        "label": "每日计划",
        "outcome": "success",
        "task_results": [
            {"name": "鸣潮每日", "outcome": "success", "game": "wuthering"},
            {"name": "异环每日", "outcome": "success", "game": "nte"},
        ],
    }
    sc3_url = "https://1234.push.ft07.com/send/sctp1234tAbCd.send"
    assert normalize_api_url("sctp1234tAbCd") == sc3_url
    assert normalize_api_url("SCT123Tabc") == "https://sctapi.ftqq.com/SCT123Tabc.send"
    max_key = "scx-1234-AbCdEfGhIjKlMnOpQrStUvWx"
    assert normalize_api_url(max_key) == max_key
    max_target = resolve_endpoint(max_key)
    assert max_target.mode == "max"
    assert max_target.url == "https://1234.max.ft07.com/v1/send"
    assert max_target.sendkey == max_key
    compat_target = resolve_endpoint(sc3_url)
    assert compat_target.mode == "compat" and compat_target.url == sc3_url
    assert build_short(success_summary) == "鸣潮：已完成；异环：已完成"
    params = build_request_params(success_summary, sc3_url)
    assert params["title"] == "GardenPilot 运行完成：每日计划"
    assert params["desp"].startswith("**各游戏完成情况**")
    assert params["short"] == "鸣潮：已完成；异环：已完成"
    assert params["tags"] == "GardenPilot"
    assert "tags" not in build_request_params(
        success_summary, "https://sctapi.ftqq.com/SCT123Tabc.send"
    )
    failed_short = build_short(
        {
            "label": "每日计划",
            "outcome": "failed",
            "task_results": [
                {"name": "二重螺旋每日", "outcome": "success", "game": "dna"},
                {"name": "异环每日", "outcome": "failed", "game": "nte", "error": "运通全城未完成"},
            ],
        }
    )
    assert failed_short == "二重螺旋：已完成；异环：异环每日 失败\n异环每日：运通全城未完成", failed_short

    # 子步骤失败：出错位置精确到子步骤，游戏完成情况仍按顶层任务显示；成功子步骤不列出。
    title, desp = build_payload(
        {
            "label": "白银之城每日",
            "outcome": "failed",
            "task_results": [
                {"name": "白银之城每日", "outcome": "failed", "game": "sp", "error": "未完成：历练"},
                {
                    "name": "白银之城每日 · 城市地产",
                    "outcome": "success",
                    "game": "sp",
                    "key": "sp_daily:step:0",
                    "evidence": "已完成",
                },
                {
                    "name": "白银之城每日 · 历练",
                    "outcome": "failed",
                    "game": "sp",
                    "key": "sp_daily:step:1",
                    "evidence": "入场前未确认精力与授权，未进入",
                },
            ],
        }
    )
    assert title == "GardenPilot 运行失败：白银之城每日 · 历练", title
    assert "- 白银之城：白银之城每日 失败" in desp, desp
    assert "- 白银之城每日 · 历练：入场前未确认精力与授权，未进入" in desp, desp
    assert "城市地产" not in desp, desp

    # 成功但存在问题：标题标出问题数量，正文仍只列游戏完成情况与问题摘要。
    title, desp = build_payload(
        {
            "label": "异环每日",
            "outcome": "success",
            "seconds": 525,
            "tasks": ["异环每日"],
            "started_at": "2026-12-24 06:13:57",
            "issues": 1,
            "issue_items": [
                {
                    "at": "06:20:17",
                    "kind": "警告",
                    "message": "警告：未在角色列表中找到：妮夏",
                }
            ],
        }
    )
    assert title == "GardenPilot 运行完成（1 个问题）：异环每日", title
    assert "**各游戏完成情况**" in desp and "- 异环每日：已完成" in desp, desp
    assert "**出错位置**" in desp and "未在角色列表中找到：妮夏" in desp, desp
    for unwanted in ("**任务**", "**开始**", "**用时**", "**问题**"):
        assert unwanted not in desp, desp
    print("通知格式检查通过")


def check_orchestration() -> None:
    """运行编排包：计划编译、摘要聚合、状态容器与控制器转发。"""
    from datetime import datetime
    from types import SimpleNamespace

    import garden_app
    from garden_pilot.background_task import BackgroundTask
    from garden_pilot.orchestration import executor as orch_executor
    from garden_pilot.orchestration import plan as orch_plan
    from garden_pilot.orchestration import summary as orch_summary
    from garden_pilot.orchestration.lanes import ParallelLanes
    from garden_pilot.orchestration.sequence import AutoSequence
    from garden_pilot.orchestration.state import AutoLaneState, ParallelAutoRun

    # 计划编译：引擎每日单列；异环每日按配置展开附加任务；计划里已有的任务不重复展开。
    assert orch_plan.plan_target_game("engine", ["daily"]) == "wuthering"
    assert orch_plan.build_plan_groups(["daily"], nte_extras=[]) == [
        ("engine", ["daily"])
    ]
    assert orch_plan.build_plan_groups(["daily", "dna_daily"], nte_extras=[]) == [
        ("engine", ["daily"]),
        ("worker", ["dna_daily"]),
    ]
    assert orch_plan.build_plan_groups(
        ["nte_routine"], nte_extras=["nte_gift", "nte_daily"]
    ) == [("worker", ["nte_routine", "nte_gift", "nte_daily"])]
    assert orch_plan.build_plan_groups(
        ["nte_routine", "nte_gift"], nte_extras=["nte_gift"]
    ) == [("worker", ["nte_routine", "nte_gift"])]
    assert orch_plan.build_plan_groups(
        ["nte_fishing", "nte_gift"], nte_extras=[]
    ) == [("worker", ["nte_fishing", "nte_gift"])]
    assert orch_plan.worker_execution_order(
        ["nte_fishing", "dna_daily", "nte_gift"]
    ) == ["nte_fishing", "nte_gift", "dna_daily"]

    # 摘要聚合：记录器摘要带模块名、游戏名与失败流程。
    class _Recorder:
        label = "异环每日"
        task_keys = ["nte_routine"]
        game_keys = ["nte"]
        issue_count = 1
        frame_count = 2
        duration_seconds = 30
        started = datetime(2026, 12, 21, 8, 0, 0)

        def issues_snapshot(self):
            return [{"at": "08:00:05", "kind": "警告", "message": "警告：示例"}]

    summary = orch_summary.recorder_summary(_Recorder(), "failed", "运通全城未完成")
    assert summary["module"] == "异环每日" and summary["game"] == "异环"
    assert summary["flow"] == "运通全城"
    assert summary["task_results"][0]["outcome"] == "failed"
    assert summary["issue_items"][0]["message"] == "警告：示例"
    agg = orch_summary.aggregate_auto_summary(
        summaries=[summary],
        auto_keys=["nte_routine", "dna_daily"],
        background_plan_name="日常计划",
        active_auto_label="异环每日",
        started_at="2026-12-21 08:00:00",
    )
    assert agg["label"] == "日常计划" and agg["outcome"] == "failed"
    assert agg["issues"] == 1 and agg["seconds"] == 30
    assert agg["issue_items"][0]["message"] == "警告：示例"
    assert agg["tasks"] and agg["task_results"]

    # 并行轨道状态容器：两条轨道按 lane_id 建立索引。
    lane = AutoLaneState("client", "客户端轨", ["daily"], [("engine", ["daily"])])
    run = ParallelAutoRun("早间计划", "marker", ["daily", "dna_daily"], [lane])
    assert run.lanes == {"client": lane} and lane.groups == [("engine", ["daily"])]
    assert not lane.failed and not run.aborted

    # 控制器与宿主窗口互连：执行器与后台线程辅助已迁移到共享模块，窗口保留转发。
    assert garden_app.Worker is orch_executor.Worker
    assert garden_app.BackgroundTask is BackgroundTask
    assert garden_app.AutoLaneState is AutoLaneState
    assert garden_app.ParallelAutoRun is ParallelAutoRun

    class _Lock:
        def __init__(self, ok: bool) -> None:
            self.ok = ok
            self.released = 0

        def try_acquire(self) -> bool:
            return self.ok

        def release(self) -> None:
            self.released += 1

    class _SeqHost:
        def __init__(self, ok: bool) -> None:
            self._auto_started = False
            self.auto_keys: list[str] = []
            self.auto_exit = False
            self.auto_mode = False
            self.auto_wait_previous = False
            self._auto_waiting = False
            self._auto_wait_logged = 0.0
            self._auto_wait_scheduled = False
            self._auto_lock = _Lock(ok)
            self.logs: list[str] = []

        def append_log(self, message, board=None) -> None:
            self.logs.append(message)

        def _append_schedule_log(self, message, central: bool = True) -> None:
            self.logs.append(message)

        def _request_quit(self) -> None:
            pass

    busy_host = _SeqHost(ok=False)
    assert AutoSequence(busy_host).try_auto_lock() is False
    assert any("另一个 GardenPilot 自动任务正在运行" in text for text in busy_host.logs)
    assert busy_host._auto_lock.released == 1
    free_host = _SeqHost(ok=True)
    assert AutoSequence(free_host).try_auto_lock() is True
    assert free_host._auto_lock.released == 0
    idle = AutoSequence(SimpleNamespace(_auto_sequence_active=False))
    idle.advance_when_idle()
    assert idle.run is None

    # 序列启动：按计划编译结果写入窗口状态，再进入第一步调度。
    class _BeginHost:
        def __init__(self) -> None:
            self.auto_keys: list[str] = []
            self.auto_exit = True
            self.auto_mode = False
            self._active_auto_game = "x"
            self._active_auto_step = ("worker", ["y"])
            self._last_schedule_status = "z"
            self._auto_run_failed = True
            self._auto_summaries = [{"stale": 1}]
            self._auto_started_at = ""
            self._auto_error = "err"
            self._auto_plans: list = []
            self._auto_sequence_active = False
            self.logs: list[str] = []
            self.next_calls = 0

        def append_log(self, message, board=None) -> None:
            self.logs.append(message)

        def _append_schedule_log(self, message, central: bool = True) -> None:
            self.logs.append(message)

        def _run_next_auto_plan(self) -> None:
            self.next_calls += 1

    from garden_pilot import child_session as orch_child_session

    begin_host = _BeginHost()
    controller = AutoSequence(begin_host)
    # 隔离真实 child_session.json：这里验证的是主桌面串行计划的启动。
    original_dispatch = orch_child_session.dispatch_games
    orch_child_session.dispatch_games = lambda: {}
    try:
        controller.begin_sequence(["daily", "dna_daily"], exit_after=False)
    finally:
        orch_child_session.dispatch_games = original_dispatch
    assert controller.run.pending is begin_host._auto_plans
    assert controller.run.keys == ("daily", "dna_daily")
    assert begin_host.auto_keys == ["daily", "dna_daily"]
    assert begin_host.auto_exit is False and begin_host.auto_mode is True
    assert begin_host._auto_sequence_active is True
    assert begin_host._auto_plans == [
        ("engine", ["daily"]),
        ("worker", ["dna_daily"]),
    ]
    assert begin_host._auto_run_failed is False and begin_host._auto_summaries == []
    assert begin_host._auto_started_at and begin_host._active_auto_game == ""
    assert begin_host.next_calls == 1
    assert any("计划顺序" in text for text in begin_host.logs)

    lanes_host = SimpleNamespace(
        _parallel_run=None,
        _parallel_statuses={"client": "客户端轨：运行中"},
    )
    assert ParallelLanes(lanes_host).format_status() == "客户端轨：运行中"

    # 窗口转发：计划编译与摘要方法保留原名字，供自检与回调继续使用。
    stub = SimpleNamespace(
        _auto_summaries=[],
        auto_keys=[],
        _background_plan_name="",
        _auto_error="",
        _auto_run_failed=False,
        _active_auto_label=None,
        _auto_started_at="",
    )
    assert garden_app.GardenWindow._build_auto_plans(
        stub, ["daily", "dna_daily"]
    ) == [("engine", ["daily"]), ("worker", ["dna_daily"])]
    assert garden_app.GardenWindow._aggregate_parallel_summary(
        stub, run, "stopped"
    )["outcome"] == "stopped"
    seq = AutoSequence(stub)
    assert seq.build_auto_plans(["daily"]) == [("engine", ["daily"])]
    assert seq.aggregate_summary("stopped")["outcome"] == "stopped"
    assert callable(ParallelLanes(stub).format_status)
    print("运行编排检查通过")


def check_module_protocol() -> None:
    """模块协议：每日入口、计划轨道、报告口径与通用分段页都由模块声明驱动。"""
    from types import SimpleNamespace

    from garden_pilot import plans, run_reports
    from garden_pilot.modules import REGISTRY
    from garden_pilot.modules.base import BaseGameModule
    from garden_pilot.orchestration.plan import build_plan_groups
    from garden_pilot.task_spec import TaskSpec
    from garden_pilot.tasks import notification_task_label, report_task_label
    from garden_pilot.ap.ui import ApPage
    from garden_pilot.dna.ui import DnaPage
    from garden_pilot.nte.ui import NtePage
    from garden_pilot.sp.ui import SpPage
    from garden_pilot.ui_common import GenericGamePage, HarvestCard, SegmentedGamePage
    from garden_pilot.ui_theme import GAME_SIGNAL, game_signal
    from garden_pilot.ww.ui import WwPage

    # 各游戏页面共用分段页基类（顶部页签 + 堆栈 + 任务板信号转发）。
    assert issubclass(GenericGamePage, SegmentedGamePage)
    assert all(
        issubclass(cls, SegmentedGamePage)
        for cls in (WwPage, NtePage, DnaPage, ApPage, SpPage)
    )

    # 注册表查询：轨道、每日入口、每日报告口径全部来自模块声明。
    assert REGISTRY.plan_lane("dna") == "cloud"
    assert REGISTRY.plan_lane("wuthering") == "client"
    assert REGISTRY.plan_lane("nte") == "client"
    assert REGISTRY.plan_lane("ap") == "client"
    assert REGISTRY.plan_lane("sp") == "client"
    assert REGISTRY.plan_lane("unknown") == "client"
    assert REGISTRY.daily_entries() == (
        ("wuthering", "daily"),
        ("nte", "nte_routine"),
        ("dna", "dna_daily"),
        ("ap", "ap_daily"),
        ("sp", "sp_daily"),
    )
    assert REGISTRY.daily_task_keys() == frozenset(
        {"daily", "nte_routine", "dna_daily", "ap_daily", "sp_daily"}
    )
    assert REGISTRY.daily_game_keys() == ("wuthering", "nte", "dna", "ap", "sp")

    ww_module = REGISTRY.get("wuthering")
    nte_module = REGISTRY.get("nte")
    dna_module = REGISTRY.get("dna")
    assert ww_module.daily_entry() == "daily"
    assert ww_module.daily_label() == "鸣潮每日"
    assert ww_module.keeps_window_size and ww_module.launchable_without_window
    assert not ww_module.collapses_daily_labels()
    from garden_pilot.modules.nte import NTE_DAILY_KEYS

    assert nte_module.daily_entry() == "nte_routine"
    assert nte_module.daily_label() == "异环每日"
    assert nte_module.daily_group_keys() == NTE_DAILY_KEYS
    assert "nte_gift" in nte_module.daily_group_keys()
    assert "nte_fishing" not in nte_module.daily_group_keys()
    assert nte_module.collapses_daily_labels()
    assert nte_module.keeps_window_size and nte_module.launchable_without_window
    assert nte_module.capture_backend_warning("PrintWindow") != ""
    assert nte_module.capture_backend_warning("WGC") == ""
    # 子会话里异环改用 PrintWindow，避免 windows_capture 的 WGC 原生崩溃；其他模块保持 WGC。
    assert nte_module.prefer_wgc_capture(in_child_session=False) is True
    assert nte_module.prefer_wgc_capture(in_child_session=True) is False
    assert ww_module.prefer_wgc_capture(in_child_session=True) is True
    assert dna_module.plan_lane == "cloud" and dna_module.owns_game_session
    assert dna_module.daily_entry() == "dna_daily"
    assert dna_module.daily_label() == "二重螺旋每日"
    assert not dna_module.collapses_daily_labels()
    ap_module = REGISTRY.get("ap")
    sp_module = REGISTRY.get("sp")
    assert ap_module.daily_entry() == "ap_daily"
    assert ap_module.daily_label() == "蓝色星原每日"
    assert "ap_home_production" in ap_module.daily_group_keys()
    assert ap_module.collapses_daily_labels() and ap_module.hoists_daily_label()
    assert sp_module.daily_entry() == "sp_daily"
    assert sp_module.daily_label() == "白银之城每日"
    assert "sp_training" in sp_module.daily_group_keys()
    assert "sp_coffee" in sp_module.daily_group_keys()
    assert {"sp_hotel", "sp_weekly_review", "sp_reputation", "sp_achievement"} <= sp_module.daily_group_keys()
    assert sp_module.collapses_daily_labels() and sp_module.hoists_daily_label()
    assert sp_module.keeps_window_size and sp_module.launchable_without_window
    assert sp_module.profile.screen == (1920, 1080)

    # 未声明可选能力时 BaseGameModule 的默认值。
    class _DemoModule(BaseGameModule):
        key = "demo"
        profile = SimpleNamespace(name="演示游戏")

        def task_specs(self):
            return (
                TaskSpec(
                    key="demo_daily",
                    name="演示每日",
                    description="演示每日流程。",
                    badge="日常",
                    game="demo",
                ),
                TaskSpec(
                    key="demo_week",
                    name="演示周常",
                    description="演示周常流程。",
                    badge="周常",
                    group="周常任务",
                    game="demo",
                ),
            )

        def schedule_modules(self):
            return (("demo_daily", "演示每日", "演示每日：执行演示。"),)

        def build_task(self, key, ctx):
            return None

    demo = _DemoModule()
    assert demo.daily_entry() == "demo_daily"
    assert demo.daily_label() == "演示每日"
    assert demo.daily_task_keys() == frozenset({"demo_daily"})
    assert demo.daily_group_keys() == frozenset({"demo_daily"})
    assert demo.daily_expansion("demo_daily") == []
    assert not demo.collapses_daily_labels()
    assert demo.plan_lane == "client" and not demo.owns_game_session
    assert demo.build_page(None) is None
    assert demo.primary_board(SimpleNamespace()) is None

    # 共享层从注册表取数据：一次性计划、每日报告、信号色、收获印章。
    assert plans.GAME_DAILY_MODULES == {
        "wuthering": "daily",
        "nte": "nte_routine",
        "dna": "dna_daily",
        "ap": "ap_daily",
        "sp": "sp_daily",
    }
    assert plans.GAME_LABELS == {
        "wuthering": "鸣潮",
        "nte": "异环",
        "dna": "二重螺旋",
        "ap": "蓝色星原",
        "sp": "白银之城",
    }
    assert run_reports.daily_task_keys() == frozenset(
        {"daily", "nte_routine", "dna_daily", "ap_daily", "sp_daily"}
    )
    assert run_reports.daily_game_order() == ("wuthering", "nte", "dna", "ap", "sp")
    assert run_reports.default_capture_games() == [
        "wuthering",
        "nte",
        "ap",
        "sp",
    ]
    assert GAME_SIGNAL == {
        "wuthering": "#1D4ED8",
        "nte": "#17B0BE",
        "dna": "#D99A2B",
        "ap": "#4A7BC8",
        "sp": "#DE6658",
    }
    assert game_signal("wuthering") == "#1D4ED8" and game_signal("unknown")
    assert HarvestCard.GAMES == (
        ("wuthering", "鸣潮", "daily", -4.0),
        ("nte", "异环", "nte_routine", 2.5),
        ("dna", "二重螺旋", "dna_daily", -2.0),
        ("ap", "蓝色星原", "ap_daily", 1.5),
        ("sp", "白银之城", "sp_daily", -1.5),
    )
    # 今日收获印章可点击：点哪枚印章就发出对应游戏 key（计划页据此跳到游戏页）。
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtTest import QTest

    Qt = _Qt

    harvest = HarvestCard()
    try:
        for stamp in harvest.stamps.values():
            assert not stamp.testAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents
            )
            assert stamp.cursor().shape() == Qt.CursorShape.PointingHandCursor
        jumped: list[str] = []
        harvest.game_clicked.connect(jumped.append)
        harvest.show()
        QTest.mouseClick(harvest.stamps["nte_routine"], Qt.MouseButton.LeftButton)
        QTest.mouseClick(harvest.stamps["ap_daily"], Qt.MouseButton.LeftButton)
        assert jumped == ["nte", "ap"], jumped
        # 印章顺序跟随计划执行顺序，未列入计划的游戏保持原顺序排在末尾。
        assert harvest.stamp_order() == [
            "daily", "nte_routine", "dna_daily", "ap_daily", "sp_daily",
        ]
        harvest.set_order(["wuthering", "nte", "ap", "sp", "dna"])
        assert harvest.stamp_order() == [
            "daily", "nte_routine", "ap_daily", "sp_daily", "dna_daily",
        ]
        layout = harvest.layout()
        assert [layout.itemAt(i).widget() for i in range(2, layout.count())] == [
            harvest.stamps[key] for key in harvest.stamp_order()
        ]
        harvest.set_order(["dna", "unknown", "dna"])
        assert harvest.stamp_order() == [
            "dna_daily", "daily", "nte_routine", "ap_daily", "sp_daily",
        ]
        assert [layout.itemAt(i).widget() for i in range(2, layout.count())] == [
            harvest.stamps[key] for key in harvest.stamp_order()
        ]
    finally:
        harvest.hide()
        harvest.deleteLater()
    assert notification_task_label(["dna_daily", "dna_mijin"]) == "二重螺旋每日 → 二重螺旋-迷津"
    assert report_task_label(["dna_daily", "dna_mijin"]) == "二重螺旋每日、二重螺旋-迷津"
    assert report_task_label([]) == ""

    # 计划编译使用模块声明的每日展开（异环每日附加任务）。
    original_expansion = nte_module.daily_expansion
    nte_module.daily_expansion = lambda key: ["nte_gift"] if key == "nte_routine" else []
    try:
        assert build_plan_groups(["nte_routine"]) == [
            ("worker", ["nte_routine", "nte_gift"])
        ]
    finally:
        nte_module.daily_expansion = original_expansion

    # 通用分段页：按 TaskSpec.group 自动生成分段并转发信号。
    app = _qt_app()
    page = GenericGamePage(demo)
    try:
        assert page.objectName() == "demoPage"
        assert [button.text() for button in page.tab_buttons] == ["日常任务", "周常任务"]
        assert page.selected_keys() == ["demo_daily"]
        assert page.primary_board is page.panels[0]
        assert page.current_index() == 0
        page.append_log("演示日志")
        assert "演示日志" in page.current_board.log_view.toPlainText()
        page.set_status("空闲")
        assert page.current_board.status_label.text() == "空闲"
        page.set_running(True)
        assert not page.panels[0].start_button.isEnabled()
        assert not page.panels[1].start_button.isEnabled()
        page.set_running(False)
        assert page.panels[0].start_button.isEnabled()
        page.refresh_task_statuses()
        calls = []
        page.run_requested.connect(lambda target: calls.append(target))
        page.show_tab(1)
        assert page.current_board is page.panels[1] and page.current_index() == 1
        assert page.selected_keys() == ["demo_week"]
        page.panels[1].run_requested.emit(page.panels[1])
        assert calls == [page.panels[1]]
    finally:
        page.deleteLater()
        app.processEvents()

    # 侧栏/标签顺序：默认打开「每日任务」，其余分组按首次出现顺序。
    class _GroupedModule(_DemoModule):
        key = "grouped"
        profile = SimpleNamespace(name="演示二")

        def task_specs(self):
            return (
                TaskSpec(
                    key="grouped_week",
                    name="演示周常",
                    description="演示周常流程。",
                    badge="周常",
                    group="周常任务",
                    game="grouped",
                ),
                TaskSpec(
                    key="grouped_daily",
                    name="演示每日",
                    description="演示每日流程。",
                    badge="日常",
                    game="grouped",
                ),
                TaskSpec(
                    key="grouped_event",
                    name="演示活动",
                    description="演示活动流程。",
                    badge="活动",
                    group="活动",
                    game="grouped",
                ),
            )

    grouped_page = GenericGamePage(_GroupedModule())
    try:
        assert [button.text() for button in grouped_page.tab_buttons] == [
            "日常任务",
            "周常任务",
            "活动",
        ]
        assert [board.specs[0].key for board in grouped_page.panels] == [
            "grouped_daily",
            "grouped_week",
            "grouped_event",
        ]
        assert grouped_page.current_index() == 0
        grouped_page.show_tab(2)
        assert grouped_page.current_board is grouped_page.panels[2]
        assert grouped_page.selected_keys() == ["grouped_event"]
    finally:
        grouped_page.deleteLater()
        app.processEvents()

    # 自定义页面由模块 build_page 组装并接好信号；窗口只调用模块接口。
    class _FakeWindow:
        def __init__(self):
            self.calls = []
            self.boards = {}
            self.game_pages = {}

        def __getattr__(self, name):
            def recorder(*args, **kwargs):
                self.calls.append(name)
                return None

            return recorder

    for key, sample_keys in (
        ("wuthering", ["garden"]),
        ("nte", ["nte_gift"]),
        ("dna", ["dna_mijin"]),
        ("ap", ["ap_home_daily"]),
        ("sp", ["sp_coffee"]),
    ):
        module = REGISTRY.get(key)
        host = _FakeWindow()
        page = module.build_page(host)
        assert page is not None
        try:
            board = module.primary_board(page)
            assert board in page.panels
            board.run_requested.emit(board)
            assert "start" in host.calls
            picked = module.board_for_keys(page, sample_keys)
            assert picked in page.panels
            module.show_tab_for_board(page, picked)
            module.show_daily_tab(page)
            assert page.current_index() == 0
        finally:
            page.deleteLater()
            app.processEvents()
    print("模块协议与通用页面检查通过")


def check_module_extensions() -> None:
    """模块扩展能力：TaskSpec.factory 清单合一、设置表单、诊断钩子与入口钩子。"""
    import importlib.util
    import tempfile
    from types import SimpleNamespace

    from garden_pilot import diagnostics as diagnostics_mod
    from garden_pilot.modules import REGISTRY
    from garden_pilot.modules.base import BaseGameModule, SettingField
    from garden_pilot.modules.registry import ModuleRegistry
    from garden_pilot.task_spec import TASK_GROUPS, TaskSpec as _TaskSpec
    from garden_pilot.ui_common import GenericGamePage

    # 1) TaskSpec.factory：任务清单单一事实来源，工厂延迟解析；group 为受控分组。
    for module in REGISTRY.modules:
        assert module.selftest_path, module.key
        assert importlib.util.find_spec(module.selftest_path) is not None
        for spec in module.task_specs():
            assert spec.group in TASK_GROUPS, (spec.key, spec.group)
            if spec.kind == "task":
                assert spec.factory, f"{spec.key} 缺少 factory"
                assert isinstance(module.task_class(spec.key), type), spec.key
    assert REGISTRY.get("wuthering").task_class("garden").__name__ == "GardenRunner"
    assert REGISTRY.get("nte").task_class("nte_routine").__name__ == "NteRoutineTask"
    assert REGISTRY.get("dna").task_class("dna_mijin").__name__ == "DnaMijinTask"
    assert REGISTRY.get("wuthering").task_class("daily") is None  # engine 任务无任务类

    class _BadGroupModule(BaseGameModule):
        key = "bad_group"
        profile = SimpleNamespace(name="坏分组")

        def task_specs(self):
            return (
                _TaskSpec(
                    key="bad_group_task",
                    name="坏",
                    description="x",
                    badge="活动",
                    game="bad_group",
                    group="不存在的分组",
                    factory="garden_pilot.task_spec:TaskSpec",
                ),
            )

        def build_task(self, key, ctx):
            return None

    try:
        ModuleRegistry((_BadGroupModule(),))
    except ValueError:
        pass
    else:
        raise AssertionError("unknown TaskSpec.group must be rejected")

    # 2) settings_schema：默认值、持久化、类型/范围收敛与通用设置表单。
    class _SettingsDemo(BaseGameModule):
        key = "settings_demo"
        profile = SimpleNamespace(name="设置演示")

        def __init__(self, path) -> None:
            self._path = path

        def task_specs(self):
            return (
                _TaskSpec(
                    key="settings_demo_daily",
                    name="演示每日",
                    description="演示",
                    badge="日常",
                    game="settings_demo",
                ),
            )

        def schedule_modules(self):
            return (("settings_demo_daily", "演示每日", "演示每日：执行演示。"),)

        def build_task(self, key, ctx):
            return None

        def settings_path(self):
            return self._path

        def settings_schema(self):
            return (
                SettingField("enabled", "启用", "bool", True, hint="开关"),
                SettingField("rounds", "轮次", "int", 2, minimum=1, maximum=10),
                SettingField("ratio", "倍率", "float", 1.5, minimum=0.0, maximum=5.0),
                SettingField(
                    "mode", "模式", "choice", "a", choices=(("甲", "a"), ("乙", "b"))
                ),
                SettingField("note", "备注", "text", ""),
            )

    app = _qt_app()
    with tempfile.TemporaryDirectory(prefix="gp_settings_demo_") as temp:
        path = Path(temp) / "settings_demo.json"
        demo = _SettingsDemo(path)
        assert demo.load_settings() == {
            "enabled": True,
            "rounds": 2,
            "ratio": 1.5,
            "mode": "a",
            "note": "",
        }
        demo.save_settings(
            {
                "enabled": False,
                "rounds": 99,
                "ratio": -3.0,
                "mode": "b",
                "note": "你好",
                "ignored": 1,
            }
        )
        assert demo.load_settings() == {
            "enabled": False,
            "rounds": 10,
            "ratio": 0.0,
            "mode": "b",
            "note": "你好",
        }
        demo.save_settings({"mode": "不存在"})
        assert demo.load_settings()["mode"] == "a"
        path.write_text("{not json", encoding="utf-8")
        assert demo.load_settings()["enabled"] is True

        page = GenericGamePage(demo)
        try:
            assert page.settings_box is not None
            assert sorted(page.settings_values()) == sorted(
                ["enabled", "rounds", "ratio", "mode", "note"]
            )
            demo.save_settings(demo.default_settings())
            widgets = page._setting_widgets
            widgets["rounds"].setValue(4)
            widgets["enabled"].setChecked(False)
            widgets["mode"].setCurrentIndex(1)
            reloaded = demo.load_settings()
            assert reloaded["rounds"] == 4
            assert reloaded["enabled"] is False
            assert reloaded["mode"] == "b"
        finally:
            page.deleteLater()
            app.processEvents()

    class _NoSchemaDemo(_SettingsDemo):
        key = "no_schema_demo"
        profile = SimpleNamespace(name="无设置演示")

        def settings_schema(self):
            return ()

        def task_specs(self):
            return (
                _TaskSpec(
                    key="no_schema_daily",
                    name="演示每日",
                    description="演示",
                    badge="日常",
                    game="no_schema_demo",
                ),
            )

    empty_page = GenericGamePage(
        _NoSchemaDemo(Path(tempfile.gettempdir()) / "gp_no_schema.json")
    )
    try:
        assert empty_page.settings_box is None
        assert empty_page.settings_values() == {}
    finally:
        empty_page.deleteLater()
        app.processEvents()

    # 3) 诊断钩子：模块自检项合并进运行环境诊断，异常不拖垮诊断。
    module_checks = diagnostics_mod.collect_module_diagnostics()
    labels = [item.label for item in module_checks]
    assert "鸣潮引擎配置" in labels
    assert "异环模板" in labels and "二重螺旋引擎" in labels
    assert all(item.status in ("ok", "warn", "error") for item in module_checks)
    ww_module = REGISTRY.get("wuthering")
    old_diag = ww_module.diagnostics
    ww_module.diagnostics = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        broken = diagnostics_mod.collect_module_diagnostics()
        assert any(
            item.status == "error" and "模块自检失败" in item.detail for item in broken
        )
    finally:
        ww_module.diagnostics = old_diag

    # 4) 残余耦合清理：托盘 / 计划保存 / 退出关闭由模块钩子驱动。
    nte_module = REGISTRY.get("nte")
    dna_module = REGISTRY.get("dna")
    assert ww_module.tray_enabled is True and nte_module.tray_enabled is True
    assert dna_module.tray_enabled is False
    assert nte_module.close_note() == "和启动器"
    assert ww_module.close_note() == "" and dna_module.close_note() == ""

    import garden_pilot.ww as ww_package

    captured = []
    old_save = ww_package.save_settings
    ww_package.save_settings = lambda values: captured.append(values)
    try:
        ww_module.sync_page_settings(
            SimpleNamespace(
                ww_page=SimpleNamespace(
                    daily=SimpleNamespace(settings=lambda: {"farm": "x"})
                )
            )
        )
    finally:
        ww_package.save_settings = old_save
    assert captured == [{"farm": "x"}]

    saved_panels = []

    class _RoutinePanel:
        def _save(self):
            saved_panels.append(True)

    nte_module.sync_page_settings(
        SimpleNamespace(nte_page=SimpleNamespace(panels=[_RoutinePanel()]))
    )
    assert saved_panels == [True]

    events = []

    class _FakePage:
        def show_tab(self, index):
            events.append(("tab", index))

    ww_host = SimpleNamespace(
        show_main_window=lambda: events.append("show"),
        _show_nav=lambda label: events.append(("nav", label)),
        game_pages={"wuthering": _FakePage()},
        start_ww_daily=lambda: events.append("ww_daily"),
    )
    assert ww_module.start_daily(ww_host) is True
    assert events[:3] == ["show", ("nav", "鸣潮"), ("tab", 0)]
    assert events[-1] == "ww_daily"

    started = []

    class _NtePanel:
        def selected_keys(self):
            return ["nte_routine"]

    nte_host = SimpleNamespace(
        show_main_window=lambda: None,
        _show_nav=lambda label: None,
        nte_page=SimpleNamespace(panels=[_NtePanel()], show_tab=lambda index: None),
        start=lambda panel, keys=None: started.append((panel, keys)),
        append_log=lambda message: started.append(("log", message)),
    )
    assert nte_module.start_daily(nte_host) is True
    assert started and started[-1][1] == ["nte_routine"]
    empty_host = SimpleNamespace(
        append_log=lambda message: started.append(("log", message)),
        nte_page=SimpleNamespace(
            panels=[SimpleNamespace(selected_keys=lambda: [])],
            show_tab=lambda index: None,
        ),
        show_main_window=lambda: None,
        _show_nav=lambda label: None,
        start=lambda panel, keys=None: started.append(("unexpected", panel)),
    )
    assert nte_module.start_daily(empty_host) is False
    assert ("log", "托盘：异环每日没有选中模块。") in started

    import garden_pilot.nte.launcher as nte_launcher
    import garden_pilot.session as session_mod

    closed = []
    old_close_session = session_mod.close_game_session
    old_close_nte = nte_launcher.close_nte_session
    session_mod.close_game_session = (
        lambda key, emit, *args, **kwargs: closed.append(("session", key)) or True
    )
    nte_launcher.close_nte_session = (
        lambda emit: closed.append(("nte_launcher",)) or True
    )
    try:
        assert ww_module.close_after_run(lambda message: None) is True
        assert nte_module.close_after_run(lambda message: None) is True
        assert dna_module.close_after_run(lambda message: None) is True
    finally:
        session_mod.close_game_session = old_close_session
        nte_launcher.close_nte_session = old_close_nte
    assert closed == [
        ("session", "wuthering"),
        ("nte_launcher",),
        ("session", "dna"),
    ], closed
    print("模块扩展能力检查通过")


def check_weekly_semantics() -> None:
    """共享周常语义：TaskSpec 周常声明、逻辑周、每周完成标记/补跑与界面徽章。"""
    import tempfile
    from datetime import date, datetime

    from garden_pilot import weekly
    from garden_pilot.modules.base import BaseGameModule
    from garden_pilot.modules.registry import ModuleRegistry
    from garden_pilot.task_spec import TaskSpec as _TaskSpec
    from garden_pilot.tasks import get_spec

    # 周常声明：哪些任务每周、固定星期几。
    assert get_spec("garden").weekly and get_spec("garden").weekly_day == 0
    assert (
        get_spec("nte_volleyball").weekly
        and get_spec("nte_volleyball").weekly_day == 0
    )
    assert (
        get_spec("nte_volleyball_energy").weekly
        and get_spec("nte_volleyball_energy").weekly_day == 1
    )
    assert get_spec("dna_mijin").weekly and get_spec("dna_mijin").weekly_day == 0
    assert get_spec("nte_fishing").weekly and get_spec("nte_fishing").weekly_day is None
    for key in ("daily", "nte_routine", "nte_gift", "dna_daily"):
        assert not get_spec(key).weekly and get_spec(key).weekly_day is None
    assert weekly.is_weekly_task("garden") and not weekly.is_weekly_task("daily")
    assert not weekly.is_weekly_task("unknown_key")
    assert weekly.weekly_weekday("garden") == 0
    assert weekly.weekly_weekday("nte_fishing") is None
    assert weekly.runs_on_weekday("garden", 0) and not weekly.runs_on_weekday("garden", 1)
    assert weekly.runs_on_weekday("nte_volleyball_energy", 1)
    assert not weekly.runs_on_weekday("nte_volleyball_energy", 0)
    assert weekly.runs_on_weekday("nte_fishing", 3)
    assert weekly.runs_on_weekday("nte_gift", 5)
    assert weekly.runs_on_weekday("unknown_key", 2)

    # TaskSpec 校验：weekly_day 必须与 weekly=True 搭配且在 0..6。
    class _BadWeeklyDay(BaseGameModule):
        key = "bad_day"
        profile = None

        def task_specs(self):
            return (
                _TaskSpec(
                    key="bad_day_task",
                    name="坏",
                    description="x",
                    badge="活动",
                    game="bad_day",
                    weekly=True,
                    weekly_day=7,
                ),
            )

        def build_task(self, key, ctx):
            return None

    class _DayWithoutWeekly(BaseGameModule):
        key = "bad_flag"
        profile = None

        def task_specs(self):
            return (
                _TaskSpec(
                    key="bad_flag_task",
                    name="坏",
                    description="x",
                    badge="活动",
                    game="bad_flag",
                    weekly_day=0,
                ),
            )

        def build_task(self, key, ctx):
            return None

    for bad in (_BadWeeklyDay(), _DayWithoutWeekly()):
        try:
            ModuleRegistry((bad,))
        except ValueError:
            pass
        else:
            raise AssertionError("invalid weekly declaration must be rejected")

    # 逻辑周：周一 05:00 重置。
    monday = datetime(2026, 12, 21, 9, 0, 0)
    assert monday.weekday() == 0
    assert weekly.week_start(monday) == date(2026, 12, 21)
    assert weekly.week_start(datetime(2026, 12, 24, 23, 0)) == date(2026, 12, 21)
    assert weekly.week_start(datetime(2026, 12, 27, 23, 59)) == date(2026, 12, 21)
    assert weekly.week_start(datetime(2026, 12, 28, 4, 59)) == date(2026, 12, 21)
    assert weekly.week_start(datetime(2026, 12, 28, 5, 0)) == date(2026, 12, 28)
    assert weekly.week_key(datetime(2026, 12, 27, 12, 0)) == "2026-12-21"

    # 每周完成标记：成功才写、失败可补跑、下周一自动进入新的一周。
    old_log_dir = weekly.LOG_DIR
    with tempfile.TemporaryDirectory(prefix="gp_weekly_check_") as temp:
        weekly.LOG_DIR = Path(temp)
        try:
            assert not weekly.weekly_done("garden", monday)
            assert (
                weekly.mark_finished(["garden", "daily", "nte_volleyball"], "failed", monday)
                == []
            )
            assert not weekly.weekly_done("garden", monday)
            # 共享调度判断：到达执行日且本周未完成才算待办（失败不写标记即可补跑）。
            assert weekly.weekly_due("garden", monday)
            assert not weekly.weekly_due("nte_fishing", monday)
            assert not weekly.weekly_due("nte_fishing", datetime(2026, 12, 24, 12, 0))
            assert weekly.weekly_due("garden", datetime(2026, 12, 25, 9, 0))
            assert weekly.weekly_due("nte_volleyball", datetime(2026, 12, 22, 9, 0))
            assert not weekly.weekly_due("daily", monday)
            assert weekly.due_weekly_tasks(
                ["garden", "daily", "nte_fishing", "dna_mijin"], monday
            ) == ["garden", "dna_mijin"]
            weekly.mark_weekly_done("garden", monday)
            assert not weekly.weekly_due("garden", monday)
            assert weekly.due_weekly_tasks(["garden", "nte_fishing"], monday) == []
            weekly.clear_weekly_done("garden", monday)
            marked = weekly.mark_finished(
                ["garden", "daily", "nte_volleyball", "nte_fishing"], "success", monday
            )
            assert marked == ["garden", "nte_volleyball", "nte_fishing"]
            assert weekly.weekly_done("garden", monday)
            assert not weekly.weekly_done("daily", monday)
            assert weekly.weekly_done_at("garden", monday) == "2026-12-21 09:00:00"
            assert weekly.weekly_status(["garden", "dna_mijin"], monday) == {
                "garden": True,
                "dna_mijin": False,
            }
            # 同一周内都算已完成；下周一重置为未完成（可补跑）。
            assert weekly.weekly_done("garden", datetime(2026, 12, 27, 20, 0))
            next_monday = datetime(2026, 12, 28, 5, 0)
            assert not weekly.weekly_done("garden", next_monday)
            assert weekly.mark_weekly_done("daily", next_monday) is None
            # 过期周标记清理：只删超过保留周数的合法标记。
            stale = Path(temp) / "weekly_2026-11-02_garden.done"
            stale.write_text("old", encoding="utf-8")
            bad_name = Path(temp) / "weekly_not-a-date_x.done"
            bad_name.write_text("x", encoding="utf-8")
            removed = weekly.prune_weekly_markers(datetime(2026, 12, 24, 12, 0), keep_weeks=3)
            assert removed == 1 and not stale.exists() and bad_name.exists()
            assert weekly.marker_path("garden", monday).is_file()
            weekly.clear_weekly_done("garden", monday)
            assert not weekly.weekly_done("garden", monday)

            # 界面徽章：当天没有运行记录时，周常任务显示「本周已完成」。
            assert weekly.mark_finished(["garden"], "success", datetime.now()) == ["garden"]
            app = _qt_app()
            import garden_pilot.ui_common as ui_common

            old_latest = ui_common.latest_task_result
            ui_common.latest_task_result = lambda *_args, **_kwargs: None
            try:
                spec = get_spec("garden")
                card = ui_common.TaskCard(spec)
                try:
                    assert card.result_badge.isVisibleTo(card)
                    assert card.result_badge.text() == "本周已完成"
                finally:
                    card.deleteLater()
                row = ui_common.WeeklyTaskRow("garden", spec.name, spec.description)
                try:
                    assert row.result_badge.text() == "本周已完成"
                    assert row.result_badge.isVisibleTo(row)
                    assert "本周完成于" in row.result_badge.toolTip()
                finally:
                    row.deleteLater()
                app.processEvents()
            finally:
                ui_common.latest_task_result = old_latest
        finally:
            weekly.LOG_DIR = old_log_dir
    print("共享周常语义检查通过")


def check_bundle_manifest() -> None:
    """打包清单由模块声明汇总；spec 不再手写游戏段；包入口按需延迟导入。"""
    from pathlib import Path

    import garden_pilot
    from garden_pilot.build_manifest import PACKAGE_ROOT, module_bundle_entries
    from garden_pilot.features import TemplateSet
    from garden_pilot.ww.runner import GardenRunner

    datas, hidden, collect, pathex = module_bundle_entries()
    by_dest = {dest: source for source, dest in datas}
    for dest in (
        "garden_pilot/ww/engine/assets",
        "garden_pilot/ww/engine/configs",
        "garden_pilot/ww/engine/i18n",
        "garden_pilot/nte/app_home",
        "garden_pilot/nte/combat_assets",
        "garden_pilot/nte/combat_vendor",
        "garden_pilot/dna/assets",
        "garden_pilot/ap/engine",
        "garden_pilot/ap/assets",
        "garden_pilot/ap/i18n/zh_CN",
        "garden_pilot/ap/licenses",
        "garden_pilot/sp/engine",
        "garden_pilot/sp/assets",
        "garden_pilot/sp/i18n/zh_CN",
        "garden_pilot/sp/licenses",
    ):
        assert dest in by_dest, dest
        assert Path(by_dest[dest]).is_dir(), dest
    assert "garden_pilot.dna.engine_main" in hidden
    assert "garden_pilot.dna.tasks" in hidden
    assert collect == ["nte_combat"], collect
    assert pathex == [str(PACKAGE_ROOT / "nte" / "combat_vendor")], pathex

    spec_text = (PACKAGE_ROOT.parent / "GardenPilot.spec").read_text(encoding="utf-8")
    assert "module_bundle_entries" in spec_text
    assert "garden_pilot.dna.tasks" not in spec_text
    assert "combat_vendor" not in spec_text
    assert "collect_all(package)" in spec_text
    assert '("LICENSE", ".")' in spec_text and '("docs/licenses.md", "docs")' in spec_text
    assert (PACKAGE_ROOT.parent / "docs" / "licenses.md").is_file()

    # 包入口延迟导入：公开对象仍可用，未知名字给出 AttributeError。
    assert garden_pilot.TemplateSet is TemplateSet
    assert garden_pilot.GardenRunner is GardenRunner
    try:
        garden_pilot.no_such_object
    except AttributeError:
        pass
    else:
        raise AssertionError("unknown package attribute must raise AttributeError")
    print("打包清单与延迟入口检查通过")


def check_shared_layer_guard() -> None:
    """守门检查：共享数据层文件不得出现具体游戏 key / 任务 key 字面量。"""
    import re

    root = Path(__file__).resolve().parent / "garden_pilot"
    guarded = (
        "plans.py",
        "run_reports.py",
        "run_hud.py",
        "ui_theme.py",
        "ui_common.py",
        "ui_library.py",
        "weekly.py",
        "build_manifest.py",
        "tasks/registry.py",
        "modules/registry.py",
        "orchestration/plan.py",
        "orchestration/coordinator.py",
        "orchestration/runtime.py",
        "orchestration/dispatch.py",
        "window_start.py",
        "orchestration/serial.py",
        "orchestration/schedule.py",
        "window_execution.py",
        "orchestration/summary.py",
        "orchestration/executor.py",
        "orchestration/sequence.py",
        "orchestration/steps.py",
        "orchestration/state.py",
        "orchestration/lanes.py",
    )
    pattern = re.compile(
        r"""["'](wuthering|nte|dna|daily|garden|nte_[a-z_]+|dna_[a-z_]+)["']"""
    )
    problems = []
    for name in guarded:
        text = (root / name).read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip().startswith("#"):
                continue
            for match in pattern.finditer(line):
                problems.append(f"{name}:{number}: {match.group(0)}")
    assert not problems, "共享层出现游戏专属字面量，请改为查询模块声明: " + "; ".join(problems)
    for window_file in (
        root.parent / "garden_app.py",
        root / "window_schedule.py",
        root / "window_reports.py",
        root / "window_hud.py",
        root / "window_execution.py",
        root / "window_start.py",
    ):
        window_src = window_file.read_text(encoding="utf-8")
        for forbidden in (
            "运行鸣潮每日",
            "运行异环每日",
            "close_nte_session",
            "_start_nte_launch",
            "save_daily_settings",
            "routine_page._save",
        ):
            assert forbidden not in window_src, f"{window_file.name} 仍含游戏专属耦合：{forbidden}"
    print("共享层守门检查通过")


def check_step_executors() -> None:
    """统一执行器：模块声明的引擎 / 启动器执行器与任务线程执行器共用同一接口。"""
    from types import SimpleNamespace

    from garden_pilot.modules import REGISTRY
    from garden_pilot.nte.runtime import NteLaunchExecutor
    from garden_pilot.orchestration.steps import (
        LAUNCHER_KIND,
        StepExecutor,
        WorkerStepExecutor,
    )
    from garden_pilot.ww.runtime import WwEngineExecutor

    assert issubclass(WwEngineExecutor, StepExecutor)
    assert issubclass(NteLaunchExecutor, StepExecutor)
    assert issubclass(WorkerStepExecutor, StepExecutor)
    assert WwEngineExecutor.kind == "engine"
    assert NteLaunchExecutor.kind == LAUNCHER_KIND == "launcher"

    # 鸣潮引擎执行器：模式 / 报告标签 / 启动提示 / 停止判断。
    owner = SimpleNamespace(
        boards={},
        logs=[],
        logs_page=None,
        _write_auto_log=lambda message: None,
        _append_schedule_log=lambda message: None,
        _refresh_run_indicators=lambda: None,
    )
    engine = WwEngineExecutor(owner, "daily", {"farm": "x"}, launching=True, admin=False)
    assert engine.task_keys == ["daily"] and engine.report_label == "鸣潮每日"
    assert engine.report_keys == ["daily"] and engine.game_key == "wuthering"
    assert engine.launch_notices[0] == "未找到鸣潮窗口，正在启动游戏…"
    assert any("管理员权限" in line for line in engine.launch_notices)
    assert engine.start_status == "正在启动游戏…"
    assert not engine.stop_requested
    engine.write_notice("每日任务：测试")
    assert engine.log_view is None
    engine.stop()
    assert engine.stop_requested
    engine = WwEngineExecutor(owner, "character", {}, launching=False, admin=True)
    assert engine.report_label == "角色循环" and engine.task_keys == ["character"]
    assert engine.launch_notices == [] and engine.start_status == "启动鸣潮每日流程…"

    # 异环启动器执行器：提示与刷屏过滤。
    launcher = NteLaunchExecutor(owner, ["nte_routine"], admin=True)
    assert launcher.task_keys == ["nte_routine"] and launcher.game_key == "nte"
    assert launcher.launch_notices == ["未找到异环窗口，正在启动游戏…"]
    assert launcher.start_status == "正在启动异环…"
    assert launcher.is_chatter("正在等待异环启动器…")
    assert not launcher.is_chatter("启动器就绪")
    launcher_no_admin = NteLaunchExecutor(owner, ["nte_routine"], admin=False)
    assert any("管理员权限" in line for line in launcher_no_admin.launch_notices)

    # 模块钩子：谁提供引擎 / 启动器由模块声明。
    ww_module = REGISTRY.get("wuthering")
    nte_module = REGISTRY.get("nte")
    dna_module = REGISTRY.get("dna")
    assert dna_module.launch_executor(owner, ["dna_daily"]) is None
    assert dna_module.engine_executor(owner, ["dna_daily"]) is None
    from garden_pilot.ww.runtime import WwLaunchExecutor

    assert isinstance(ww_module.launch_executor(owner, ["garden"]), WwLaunchExecutor)
    import garden_pilot.ww as ww_package

    old_save = ww_package.save_settings
    ww_package.save_settings = lambda settings: None
    try:
        ww_executor = ww_module.engine_executor(
            SimpleNamespace(ww_page=None), ["daily"]
        )
    finally:
        ww_package.save_settings = old_save
    assert isinstance(ww_executor, WwEngineExecutor)
    assert ww_executor.report_label == "鸣潮每日"
    nte_launcher = nte_module.launch_executor(owner, ["nte_routine"])
    assert isinstance(nte_launcher, NteLaunchExecutor)

    # 白银之城启动器执行器：通过官方启动器冷启动游戏。
    from garden_pilot.sp.runtime import SpLaunchExecutor

    assert issubclass(SpLaunchExecutor, StepExecutor)
    assert SpLaunchExecutor.kind == LAUNCHER_KIND
    sp_module = REGISTRY.get("sp")
    sp_launcher = sp_module.launch_executor(owner, ["sp_daily"])
    assert isinstance(sp_launcher, SpLaunchExecutor)
    assert sp_launcher.task_keys == ["sp_daily"] and sp_launcher.game_key == "sp"
    assert sp_launcher.launch_notices[0].startswith("未找到白银之城窗口")
    assert sp_launcher.start_status == "正在启动白银之城…"
    assert sp_launcher.is_chatter("正在等待白银之城窗口出现…")
    assert not sp_launcher.is_chatter("已点击启动器「开始游戏」")

    # 任务线程执行器：真实 QThread + Worker 的信号转发与关闭生命周期。
    # 用不存在的任务 key 让 Worker 立即走“致命失败”分支，不接触任何游戏窗口。
    import garden_pilot.orchestration.executor as executor_mod

    app = _qt_app()
    events = {"log": [], "failed": [], "finished": 0, "closed": []}
    worker_exec = WorkerStepExecutor(None, ["__no_such_task__"], True, False)
    worker_exec.log.connect(events["log"].append)
    worker_exec.failed.connect(events["failed"].append)
    worker_exec.finished.connect(
        lambda: events.__setitem__("finished", events["finished"] + 1)
    )
    worker_exec.closed.connect(lambda ex: events["closed"].append(ex))
    old_print_exc = executor_mod.traceback.print_exc
    executor_mod.traceback.print_exc = lambda *args, **kwargs: None
    try:
        worker_exec.start()
        deadline = time.time() + 5.0
        while not events["closed"] and time.time() < deadline:
            app.processEvents()
            time.sleep(0.01)
    finally:
        executor_mod.traceback.print_exc = old_print_exc
    assert events["closed"] == [worker_exec], events
    assert events["finished"] == 1 and events["failed"], events
    assert worker_exec.thread is None and worker_exec.worker is None
    assert not worker_exec.stop_requested
    worker_exec.stop()
    assert worker_exec.stop_requested
    print("统一执行器检查通过")


def check_lane_executor_flow() -> None:
    """并行轨道状态机：引擎步骤、启动器链、失败与停止都走统一执行器。"""
    from PySide6.QtCore import QObject, Slot

    import garden_pilot.orchestration.lanes as lanes_mod
    from garden_pilot.orchestration.lanes import ParallelLanes
    from garden_pilot.orchestration.steps import StepExecutor

    class _Clock:
        def __init__(self):
            self.pending = []
            self._seq = 0

        def singleShot(self, delay, callback):
            self._seq += 1
            self.pending.append((int(delay), self._seq, callback))

        def flush(self, rounds=200):
            for _ in range(rounds):
                app.processEvents()
                if self.pending:
                    self.pending.sort(key=lambda item: (item[0], item[1]))
                    _delay, _seq, callback = self.pending.pop(0)
                    callback()
            app.processEvents()

    clock = _Clock()
    app = _qt_app()

    class _Board:
        def __init__(self):
            self.game_key = "wuthering"
            self.logs = []
            self.status = ""
            self.running = False
            self.ocr_check = type("C", (), {"isChecked": lambda self: False})()
            self.foreground_check = type("C", (), {"isChecked": lambda self: False})()
            self.stop_button = type("B", (), {"setEnabled": lambda self, _v: None})()

        def set_status(self, message):
            self.status = message

        def set_running(self, running):
            self.running = bool(running)

        def append_log(self, message):
            self.logs.append(message)

        def show_frame(self, frame):
            pass

    class _Callbacks(QObject):
        def __init__(self, window, lane_id):
            super().__init__(window)
            self._window = window
            self._lane_id = lane_id

        @Slot(str)
        def step_log(self, m):
            self._window._on_lane_step_log(self._lane_id, m)

        @Slot(str)
        def step_status(self, m):
            self._window._on_lane_step_status(self._lane_id, m)

        @Slot(object)
        def step_preview(self, f):
            self._window._on_lane_step_preview(self._lane_id, f)

        @Slot(str)
        def step_failed(self, m):
            self._window._on_lane_step_failed(self._lane_id, m)

        @Slot()
        def step_finished(self):
            self._window._on_lane_step_finished(self._lane_id)

        @Slot(object)
        def step_closed(self, ex):
            self._window._on_lane_step_closed(self._lane_id, ex)

    class _FakeExecutor(StepExecutor):
        kind = "worker"
        log_lines: list[str] = []
        success_value = True

        def __init__(self, owner, keys, *args, **kwargs):
            default_game_key = getattr(type(self), "game_key", "")
            super().__init__(keys)
            self.owner = owner
            self.game_key = default_game_key
            self.started = False
            self.stop_calls = 0

        def start(self):
            self.started = True
            self.thread = object()
            self.worker = object()
            self.ok = self.success_value
            clock.singleShot(0, self._emit_logs)
            clock.singleShot(0, self._emit_finished)

        def _emit_logs(self):
            for line in self.log_lines:
                self.log.emit(line)

        def _emit_finished(self):
            self.finished.emit()
            clock.singleShot(0, self._emit_closed)

        def _emit_closed(self):
            self.thread = None
            self.worker = None
            self.closed.emit(self)

        @property
        def stop_requested(self):
            return self._stop_requested

        def stop(self):
            self._stop_requested = True
            self.stop_calls += 1

    class _Worker(_FakeExecutor):
        log_lines = ["开始任务：假任务"]

        def __init__(self, owner, keys, use_ocr, foreground):
            super().__init__(owner, keys)

    class _Engine(_FakeExecutor):
        kind = "engine"
        game_key = "wuthering"
        log_lines = ["引擎开始"]

        def __init__(self, owner, keys):
            super().__init__(owner, ["daily"])
            self.report_label = "鸣潮每日"
            self.report_keys = ["daily"]
            self.ui_states: list[bool] = []
            self.status_texts: list[str] = []

        def set_ui_running(self, running):
            self.ui_states.append(running)

        def set_status_text(self, text):
            self.status_texts.append(text)

    launched = {"ready": False}

    class _Launcher(_FakeExecutor):
        kind = "launcher"
        game_key = "nte"
        log_lines = ["正在等待异环启动器…", "启动器就绪"]

        def __init__(self, owner, keys, *, admin=False):
            super().__init__(owner, keys)
            self.start_status = "正在启动异环…"
            self.launch_notices = ["未找到异环窗口，正在启动游戏…"]

        def start(self):
            launched["ready"] = True
            super().start()

        def is_chatter(self, message):
            return message.startswith("正在等待异环启动器")

    class _HangingWorker(_Worker):
        def start(self):
            self.started = True
            self.thread = object()
            self.worker = object()

        def stop(self):
            self._stop_requested = True
            clock.singleShot(0, self._emit_finished)

    class _FakeWindow(QObject):
        def __init__(self):
            super().__init__()
            self._step = None
            self.events = []
            self.logs = []
            self._parallel_run = None
            self._parallel_statuses = {}
            self._lane_release_pending = set()
            self._schedule_queue = []
            self.auto_keys = []
            self.auto_mode = False
            self.auto_exit = False
            self._auto_sequence_active = False
            self._background_run_active = False
            self._background_plan_name = ""
            self._background_marker = ""
            self._auto_started = False
            self._schedule_skip_logged_at = 0.0
            self._last_schedule_status = ""
            self._auto_error = ""
            self._auto_run_failed = False
            self._auto_summaries = []
            self._auto_started_at = ""
            self.boards = {"wuthering": _Board(), "nte": _Board(), "dna": _Board()}
            self.board = self.boards["wuthering"]
            self.lanes = ParallelLanes(self)
            self.schedule_status = type("L", (), {"setText": lambda self, t: None})()
            self.tray = None
            self._callbacks = {}

        def append_log(self, message, board=None):
            self.logs.append(message)

        def _append_schedule_log(self, message, central=True):
            self.logs.append("[S] " + str(message))

        def _refresh_run_indicators(self):
            pass

        def _sync_run_hud(self, update_passthrough=True):
            pass

        def _try_auto_lock(self, quiet=False):
            return True

        def _release_auto_lock(self):
            self.events.append("release_lock")

        def _mark_plan_done(self, keys, *, stopped=False):
            self.events.append("mark_stopped" if stopped else "mark_done")

        def _notify_run_finished(self, summary, is_auto=False):
            self.events.append(("notify", summary.get("outcome")))

        def refresh_schedules(self):
            pass

        def _pump_schedule_queue(self):
            pass

        def _finish_report_recorder(self, recorder, outcome, error="", on_done=None, blocking=False):
            if on_done:
                on_done(None)

        def _finish_lane_report(self, lane, outcome, error="", on_done=None, blocking=False):
            self.lanes.finish_lane_report(lane, outcome, error, on_done=on_done, blocking=blocking)

        def _lane_board_for_keys(self, keys):
            return self.board

        def _select_plan_board(self, keys, switch_ui=False):
            return self.board

        def _lane_callbacks(self, lane):
            if lane.lane_id not in self._callbacks:
                self._callbacks[lane.lane_id] = _Callbacks(self, lane.lane_id)
            return self._callbacks[lane.lane_id]

        def _on_lane_step_log(self, lane_id, message):
            self.lanes.on_executor_log(lane_id, message)

        def _on_lane_step_status(self, lane_id, message):
            self.lanes.on_executor_status(lane_id, message)

        def _on_lane_step_preview(self, lane_id, frame):
            self.lanes.on_executor_preview(lane_id, frame)

        def _on_lane_step_failed(self, lane_id, message):
            self.lanes.on_executor_failed(lane_id, message)

        def _on_lane_step_finished(self, lane_id):
            self.lanes.on_executor_finished(lane_id)

        def _on_lane_step_closed(self, lane_id, executor):
            self.lanes.on_executor_closed(lane_id, executor)

        def _advance_parallel_lane(self, lane_id):
            self.lanes.advance_lane(lane_id)

        def _resume_parallel_lane_release(self, lane_id, ok):
            self.lanes.resume_lane_release(lane_id, ok)

        def _start_parallel_lane_step(self, lane_id, lane, kind, keys):
            self.lanes.start_lane_step(lane_id, lane, kind, keys)

        def _schedule_parallel_lane_advance(self, lane_id, delay=600):
            self.lanes.schedule_lane_advance(lane_id, delay)

        def _wait_and_advance_parallel_lane(self, lane_id, attempts=0):
            self.lanes.wait_and_advance_lane(lane_id, attempts)

        def _release_lane_game_for_next(self, lane, game, on_result=None):
            return self.lanes.release_lane_game(lane, game, on_result=on_result)

        def _close_lane_target_game(self, lane, target, on_done=None):
            if on_done:
                on_done(True)

        def _finish_parallel_lane(self, lane_id):
            self.lanes.finish_lane(lane_id)

        def _maybe_finish_parallel_run(self):
            self.lanes.maybe_finish_run()

        def _maybe_finalize_aborted_parallel_run(self):
            self.lanes.maybe_finalize_aborted_run()

        def _finalize_parallel_abort(self):
            self.lanes.finalize_abort()

        def _abort_parallel_run(self, mark_done=True):
            self.lanes.abort_run(mark_done=mark_done)

        def _set_lane_status(self, lane, message, board=None):
            self.lanes.set_lane_status(lane, message, board)

        def _format_parallel_status(self):
            return self.lanes.format_status()

        def _shutdown_parallel_run_for_exit(self):
            return self.lanes.shutdown_for_exit()

    def _run(cloud_keys, client_keys):
        launched["ready"] = False
        win = _FakeWindow()
        assert win.lanes.start_background_plan(
            list(cloud_keys) + list(client_keys),
            "并行检查",
            cloud_keys=list(cloud_keys),
            client_keys=list(client_keys),
            marker="并行检查",
        )
        clock.flush()
        assert win._parallel_run is None, "并行计划未收尾"
        outcomes = [e[1] for e in win.events if isinstance(e, tuple) and e[0] == "notify"]
        return win, outcomes

    class _NullRecorder:
        """Fake run-report recorder: keep fake lanes out of logs/reports."""

        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            pass

        def log(self, _message):
            pass

        def frame(self, _frame):
            pass

        def add_issue(self, _kind, _message):
            pass

        def finish(self, _outcome="", _error=""):
            return None

    old = (
        lanes_mod.QTimer,
        lanes_mod.find_game_window,
        lanes_mod.ensure_game_window_size,
        lanes_mod.WorkerStepExecutor,
        lanes_mod.RunReportRecorder,
        lanes_mod.append_runtime_log,
    )
    ww_module = lanes_mod.REGISTRY.get("wuthering")
    nte_module = lanes_mod.REGISTRY.get("nte")
    old_engine = ww_module.engine_executor
    old_launcher = nte_module.launch_executor
    # 假轨道不走真实子会话（用户的配置可能已把游戏设为「子会话」运行）。
    from garden_pilot import child_session as child_session_mod

    old_child_enabled = child_session_mod.enabled_for
    child_session_mod.enabled_for = lambda _game_key: False
    lanes_mod.QTimer = clock
    lanes_mod.find_game_window = (
        lambda game: object()
        if getattr(game, "key", "") != "nte" or launched["ready"]
        else None
    )
    lanes_mod.ensure_game_window_size = lambda _game, _log: None
    lanes_mod.WorkerStepExecutor = _Worker
    lanes_mod.RunReportRecorder = _NullRecorder
    lanes_mod.append_runtime_log = lambda *_args, **_kwargs: None
    ww_module.engine_executor = lambda window, keys: _Engine(window, keys)
    nte_module.launch_executor = lambda window, keys: _Launcher(window, keys, admin=True)
    try:
        # 1) 两条轨道都是普通任务线程
        win1, outcomes1 = _run(["dna_daily"], ["garden"])
        assert outcomes1 == ["success"], outcomes1
        assert "mark_done" in win1.events
        # 2) 客户端轨：引擎步骤 + 普通任务步骤
        win2, outcomes2 = _run(["dna_daily"], ["daily", "garden"])
        assert outcomes2 == ["success"], outcomes2
        assert any("鸣潮每日（客户端轨）：已完成" in line for line in win2.logs)
        assert any("开始运行：鸣潮-周常乐园（客户端轨）" in line for line in win2.logs)
        # 3) 客户端轨：启动器链（启动器 → 任务线程）
        win3, outcomes3 = _run(["dna_daily"], ["nte_fishing"])
        assert outcomes3 == ["success"], outcomes3
        assert any("异环启动完成，开始执行任务。" in line for line in win3.logs), win3.logs
        assert any("开始运行：异环-钓鱼（客户端轨）" in line for line in win3.logs), win3.logs
        # 4) 引擎失败：不写完成标记、结果 failed
        _Engine.success_value = False
        win4, outcomes4 = _run(["dna_daily"], ["daily"])
        _Engine.success_value = True
        assert outcomes4 == ["failed"], outcomes4
        assert "mark_done" not in win4.events
        # 5) 运行中停止：结果 stopped
        lanes_mod.WorkerStepExecutor = _HangingWorker
        win5 = _FakeWindow()
        assert win5.lanes.start_background_plan(
            ["garden"], "停止检查", cloud_keys=[], client_keys=["garden"], marker="停止检查"
        )
        clock.flush(rounds=10)
        assert win5._parallel_run is not None
        win5.lanes.abort_run()
        clock.flush()
        assert win5._parallel_run is None
        assert ("notify", "stopped") in win5.events, win5.events
        assert "mark_stopped" in win5.events and "mark_done" not in win5.events, win5.events
    finally:
        lanes_mod.QTimer = old[0]
        lanes_mod.find_game_window = old[1]
        lanes_mod.ensure_game_window_size = old[2]
        lanes_mod.WorkerStepExecutor = old[3]
        lanes_mod.RunReportRecorder = old[4]
        lanes_mod.append_runtime_log = old[5]
        ww_module.engine_executor = old_engine
        nte_module.launch_executor = old_launcher
        child_session_mod.enabled_for = old_child_enabled
    print("并行轨道执行器流程检查通过")


def check_refactor_baseline() -> None:
    from garden_pilot import selftest_refactor

    selftest_refactor.run()


def check_close_session_launchers() -> None:
    """关闭游戏会话时按名称 + 路径匹配启动器，不误伤其它同名程序。"""
    import psutil

    import garden_pilot.session as session_mod
    from garden_pilot.games import AP, NTE, SP, WW

    for profile in (WW, NTE, AP, SP):
        assert profile.launcher_exe_names and profile.launcher_path_markers, profile.key

    class _Proc:
        def __init__(self, pid, ppid, name, exe):
            self.pid = pid
            self.info = {"pid": pid, "ppid": ppid, "name": name, "exe": exe}

    fake = [
        _Proc(10, 1, "launcher.exe", r"F:\Wuthering Waves\launcher.exe"),
        _Proc(11, 10, "msedgewebview2.exe", r"C:\Program Files\Microsoft\EdgeWebView\msedgewebview2.exe"),
        _Proc(12, 1, "client-win64-shipping.exe", r"F:\Wuthering Waves\Wuthering Waves Game\Client.exe"),
        _Proc(13, 1, "launcher.exe", r"C:\OtherApp\launcher.exe"),
        _Proc(14, 1, "Update.exe", r"G:\SilverPalaceLauncherCN\1.2.8.2416\Update.exe"),
        _Proc(15, 1, "SilverPalaceLauncherCN.exe", r"G:\SilverPalaceLauncherCN\1.2.8.2416\SilverPalaceLauncherCN.exe"),
        _Proc(16, 10, "helper.exe", r"C:\OtherApp\helper.exe"),
    ]
    old_iter = psutil.process_iter
    old_root = session_mod._configured_root
    old_own = session_mod._in_own_session
    psutil.process_iter = lambda attrs=None: iter(fake)
    session_mod._configured_root = lambda profile: None
    session_mod._in_own_session = lambda pid: pid != 16
    try:
        ww = {p.info["pid"] for p in session_mod._session_processes(WW, ())}
        assert ww == {10, 11, 12}, ww
        sp = {p.info["pid"] for p in session_mod._session_processes(SP, ())}
        assert sp == {14, 15}, sp
        # 子会话运行器只结束自己会话里的进程：会话不一致时不应匹配任何主桌面进程。
        session_mod._in_own_session = lambda _pid: False
        assert list(session_mod._session_processes(WW, ())) == []
        assert list(session_mod._named_processes(("launcher.exe",))) == []
    finally:
        session_mod._in_own_session = old_own
        psutil.process_iter = old_iter
        session_mod._configured_root = old_root
    print("关闭会话启动器匹配检查通过")


def check_test_page() -> None:
    """测试页：单项测试声明、导航入口、不消耗分支配置与失败分类。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from garden_pilot import test_center
    from garden_pilot.ap.runtime import task_configs
    from garden_pilot.ap.settings import ApSettings
    from garden_pilot.failure_policy import classify_failure
    from garden_pilot.sp.runtime import coffee_config
    from garden_pilot.sp.settings import SpSettings
    from garden_pilot.ui_test import TestPage
    from garden_app import GardenWindow

    specs = test_center.all_test_specs()
    keys = [spec.key for spec in specs]
    assert keys == ["ap_weekly_wange_unlock", "sp_training_preview"], keys
    assert [group[0] for group in test_center.specs_by_game()] == ["ap", "sp"]
    resource = {spec.key: spec.resource for spec in specs}
    assert "不消耗体力" in resource["ap_weekly_wange_unlock"]
    assert "不消耗精力" in resource["sp_training_preview"]
    assert task_configs(ApSettings(), test_mode=True)["CommissionDailyTask"]["测试模式（不消耗体力）"] is True
    assert task_configs(ApSettings())["WeeklyWangeUnlockTask"] == {
        "使用游戏内自动战斗": False,
        "Exit After Task": False,
    }
    assert task_configs(ApSettings())["CommissionDailyTask"]["测试模式（不消耗体力）"] is False
    assert task_configs(ApSettings())["CommissionDailyTask"]["委托难度"] == 0
    assert task_configs(ApSettings(commission_difficulty=6))["CommissionDailyTask"]["委托难度"] == 6
    assert task_configs(ApSettings(), test_mode=True)["HomeDailyTask"]["家园订单"] is False
    assert task_configs(ApSettings(home_orders=True), test_mode=True)["HomeDailyTask"]["家园订单"] is True
    assert task_configs(ApSettings())["HomeDailyTask"]["制作"] is False
    assert task_configs(ApSettings())["HomeProductionTask"] == {
        "等待回访时关闭游戏": False,
        "关闭游戏等待分钟数": 30,
        "Exit After Task": False,
    }
    assert "HomeOrderTask" not in task_configs(ApSettings())
    assert coffee_config(SpSettings(), test_mode=True)["领取次数"] == 0

    class _Nav:
        nav_entries = [
            ("schedule", "计划任务"),
            ("library", "游戏库"),
            ("test", "测试页"),
            ("reports", "运行报告"),
            ("logs", "日志"),
            ("settings", "设置"),
        ]
        game_modules = {}

    assert GardenWindow._nav_key(_Nav(), "测试页") == "test"

    page = TestPage(test_center.specs_by_game())
    assert set(page.rows) == set(keys)
    assert page.record_clips_checked() is True
    page.set_running("sp_training_preview")
    assert page.stop_button.isEnabled()
    assert not page.rows["sp_training_preview"].run_button.isEnabled()
    page.apply_result(
        "sp_training_preview",
        {"ok": True, "outcome": "success", "evidence": "停在入场前（未消耗精力）"},
    )
    assert "通过" in page.rows["sp_training_preview"].result_label.text()
    page.set_running(None)
    assert page.rows["sp_training_preview"].run_button.isEnabled()
    page.apply_result("sp_training_preview", {"ok": False, "outcome": "failed", "error": "KeyError: 'x'"})
    assert "失败" in page.rows["sp_training_preview"].result_label.text()

    decision = classify_failure("KeyError: 'x'")
    assert decision.category == "code" and decision.needs_agent
    assert classify_failure("已停止", stopped=True).category == "cancelled"
    assert classify_failure("没有找到白银之城窗口").category == "environment"
    print("测试页与失败分类检查通过")


def main() -> int:
    templates = check_templates()
    check_matching(templates)
    check_logic(templates)
    check_daily_tasks()
    run_module_selftests()
    from garden_pilot.child_session import selftest as child_session_selftest

    child_session_selftest.run()
    check_hotkeys()
    check_run_report_helpers()
    check_orchestration()
    check_module_protocol()
    check_close_session_launchers()
    check_module_extensions()
    check_step_executors()
    check_lane_executor_flow()
    check_weekly_semantics()
    from garden_pilot.selftest_flow import check_flow
    check_flow()
    check_bundle_manifest()
    check_shared_layer_guard()
    check_refactor_baseline()
    check_gui_pages()
    check_test_page()
    check_logs_and_backup()
    check_notifications()
    if "--ocr" in sys.argv:
        check_ocr()
    window = find_game_window()
    print("游戏窗口：", window.title if window else "未找到")
    _shutdown_qt()
    print("离线自检通过")
    return 0


def run_module_selftests() -> None:
    """按模块注册表顺序运行各游戏模块自带的离线自检套件（selftest_path）。"""
    import importlib

    from garden_pilot.modules import REGISTRY

    for module in REGISTRY.modules:
        path = str(getattr(module, "selftest_path", "") or "")
        if not path:
            continue
        suite = importlib.import_module(path)
        suite.run()


def _shutdown_qt() -> None:
    selftest_kit.shutdown_qt()


if __name__ == "__main__":
    raise SystemExit(main())
