"""Offline checks that do not require the game to be running."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

GARDEN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(GARDEN_DIR))

from garden_pilot.features import TemplateSet
from garden_pilot.paths import TEMPLATE_DIR
from garden_pilot.runner import GardenRunner
from garden_pilot.vision import Matcher
from garden_pilot.window import find_game_window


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
    runner.click_box(best)
    assert runner.input.clicks, "click was not forwarded"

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
        _parse_time,
        _start_boundary,
        background_arguments,
        task_arguments,
    )
    from garden_pilot.tasks import TASK_SPECS, get_spec

    keys = [spec.key for spec in TASK_SPECS]
    assert keys == [
        "garden",
        "nte_routine",
        "nte_fishing",
        "nte_volleyball",
        "nte_daily",
        "nte_coffee",
        "nte_store",
        "nte_cinema",
        "nte_gift",
        "nte_anomaly_domain",
        "nte_pilgrimage",
        "nte_hunter",
    ], keys
    spec = get_spec("garden")
    assert spec.name == "自动周常乐园"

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

    from garden_pilot.scheduler import TaskScheduler

    captured = {}

    class FakeFolder:
        def RegisterTask(self, name, xml, flags, user, password, logon):
            captured["name"] = name
            captured["xml"] = xml

    scheduler = TaskScheduler()
    scheduler._ensure_folder = lambda: FakeFolder()
    scheduler.create("测试计划", "07:05", "每周", [0, 4], ["garden"])
    xml = captured["xml"]
    assert captured["name"] == "测试计划"
    assert "<RunLevel>HighestAvailable</RunLevel>" in xml
    assert "ScheduleByWeek" in xml and "<Monday" in xml and "<Friday" in xml
    assert "--tasks garden" in xml
    scheduler.create("每日测试", "07:05", "每天", [], ["garden"])
    assert "ScheduleByDay" in captured["xml"]
    scheduler.create("退出测试", "07:05", "每天", [], ["daily"],
                     timeout_hours=2, exit_after=True)
    assert "PT2H" in captured["xml"]
    assert "--tasks daily -e" in captured["xml"]
    assert task_arguments(["daily"], exit_after=True).endswith("--tasks daily -e")
    scheduler.create("等待测试", "07:05", "每天", [], ["nte_routine"],
                     wait_previous=True)
    assert "--wait-prev" in captured["xml"]
    scheduler.create("串联测试", "07:00", "每天", [], ["daily", "nte_routine"])
    assert "--tasks daily,nte_routine" in captured["xml"]
    assert "--background" in background_arguments()
    scheduler.create_logon_task()
    assert captured["name"] == AUTOSTART_TASK_NAME
    assert "LogonTrigger" in captured["xml"]
    assert "--background" in captured["xml"]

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

    from garden_pilot.daily_bridge import ENGINE_DIR, GAME_START_TIMEOUT
    from garden_pilot.tasks import (
        SCHEDULE_MODULES_DAILY,
        SCHEDULE_MODULES_WEEKLY,
        SCHEDULE_PLANS,
        SCHEDULE_MODULES,
        SCHEDULE_TASKS,
        schedule_plan_name,
    )

    assert (ENGINE_DIR / "assets" / "echo_model" / "echo.onnx").is_file()
    assert len(list((ENGINE_DIR / "assets" / "templates").glob("*.png"))) >= 250
    assert not (ENGINE_DIR / "src" / "task" / "NightmareNestTask.py").exists()
    schedule_keys = [spec.key for spec in SCHEDULE_TASKS]
    assert "daily" in schedule_keys
    assert "character" not in schedule_keys
    assert [spec.key for spec in SCHEDULE_PLANS] == ["daily", "nte_routine"]
    assert [key for key, _label, _description in SCHEDULE_MODULES_DAILY] == [
        "daily",
        "nte_routine",
    ]
    assert [key for key, _label, _description in SCHEDULE_MODULES_WEEKLY] == [
        "garden",
        "nte_volleyball",
        "nte_fishing",
    ]
    assert schedule_plan_name(["daily"]) == "鸣潮每日"
    assert schedule_plan_name(["nte_routine"]) == "异环每日"
    assert schedule_plan_name(["daily", "nte_routine"]) == "鸣潮每日 → 异环每日"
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
    from garden_pilot.nte.vision import detect_bar_state, is_valid_bar_state
    from garden_pilot.paths import TEMPLATE_DIR
    from garden_pilot.tasks import group_by_game

    assert [game.name for game in GAMES] == ["鸣潮", "异环"]
    nte_profile = get_game("nte")
    assert nte_profile.exe_names[0] == "htgame.exe"
    assert nte_profile.matches("other.exe", "nte-client", "Qt6QWindowIcon") <= 50
    assert group_by_game(["garden", "nte_fishing"]) == [
        ("wuthering", ["garden"]),
        ("nte", ["nte_fishing"]),
    ]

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
    ):
        assert name in nte_templates, name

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
        "fishing_tile",
        "fishing_booth",
        "fishing_booth_panel",
        "fishing_spot",
        "fishing_panel_market",
        "fishing_track",
    ):
        assert name in combat_templates, name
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
        "domain",
        "pilgrimage",
        "hunter",
        "coffee",
        "claim",
        "cinema",
        "gift",
        "store",
    ]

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
    assert migrated.routine_steps == ["domain"], migrated.routine_steps
    assert migrated.extra_tasks == ["nte_daily"], migrated.extra_tasks
    legacy_path.write_text(
        '{"routine_steps": ["domain", "claim", "coffee"], "extra_tasks": []}',
        encoding="utf-8",
    )
    migrated = load_settings(legacy_path)
    assert migrated.routine_steps == ["domain"], migrated.routine_steps
    assert migrated.extra_tasks == ["nte_daily", "nte_coffee"], migrated.extra_tasks
    legacy_path.unlink(missing_ok=True)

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

    auto_input = FakeKeyInput()
    auto_input.use_foreground = True
    auto_login = NteTask(
        SequenceCapture([login_frame.copy(), team_frame.copy()]),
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
        str(GARDEN_DIR / "garden_pilot" / "engine"),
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


def main() -> int:
    templates = check_templates()
    check_matching(templates)
    check_logic(templates)
    check_daily_tasks()
    check_nte()
    check_nte_claim_pills()
    check_hotkeys()
    if "--ocr" in sys.argv:
        check_ocr()
    window = find_game_window()
    print("游戏窗口：", window.title if window else "未找到")
    print("离线自检通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
