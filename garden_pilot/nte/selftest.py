"""异环（NTE）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..features import TemplateSet
from ..selftest_kit import qt_app as _qt_app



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
    from garden_pilot.nte.runtime import NteLaunchExecutor, NteLaunchWorker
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
            "日常任务",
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
        assert keys[0] == "nte_daily"
        assert saved[-1].routine_steps == ["domain", "coffee", "claim"]
        assert saved[-1].extra_tasks == [
            "nte_gift",
            "nte_cinema",
            "nte_store",
            "nte_city_delivery",
            "nte_volleyball",
            "nte_volleyball_energy",
        ]
        assert saved[-1].anomaly_domain_type == "exp"
        assert saved[-1].pilgrimage_target
        assert saved[-1].hunter_target == "Water Moon Pick"
        assert hasattr(page.daily, "domain_type")
        assert hasattr(page.daily, "pil_target")
        assert hasattr(page.daily, "hunter_target")
        assert "nte_fish_frenzy" in set(page.weekly.rows)
        assert hasattr(page.weekly, "volleyball_auto_chase")
        assert hasattr(page.weekly, "volleyball_mode")
        assert not hasattr(page.weekly, "volleyball_repeat")
        assert page.weekly.volleyball_auto_chase.isChecked()
        assert page.weekly.volleyball_mode.currentData() == "wc"
        from PySide6.QtWidgets import QScrollArea

        assert isinstance(page.weekly.task_scroll, QScrollArea)
        assert isinstance(
            page.weekly.stack.widget(page.weekly.TASK_PAGE["nte_fishing"]),
            QScrollArea,
        )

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

    from garden_pilot.orchestration import steps

    def on_launcher_finished():
        dones.append(executor.ok)

    def on_launcher_thread_done(_executor):
        thread_done.append(True)
        loop.quit()

    nte_runtime.launch_nte = fake_launch
    real_log_dir = steps.LOG_DIR
    with tempfile.TemporaryDirectory(prefix="gp_nte_selftest_") as temp_log_dir:
        steps.LOG_DIR = Path(temp_log_dir)
        try:
            loop = QEventLoop()
            executor = NteLaunchExecutor(None, ["nte_daily"])
            executor.log.connect(calls.append)
            executor.finished.connect(on_launcher_finished)
            executor.closed.connect(on_launcher_thread_done)
            executor.start()
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            timer.start(3000)
            loop.exec()
            timer.stop()
            assert calls == ["hello launcher"], calls
            assert dones == [True], dones
            assert thread_done == [True], thread_done
            assert executor.worker is None and executor.thread is None
        finally:
            steps.LOG_DIR = real_log_dir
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
    from garden_pilot.nte.tasks.daily_claim import _white_rectangles
    from garden_pilot.nte.tasks.fishing import BAR_BOX, NteFishingTask
    from garden_pilot.nte.tasks.anomaly import pilgrimage_runs_today
    from garden_pilot.nte.vision import detect_bar_state, is_valid_bar_state
    from garden_pilot.paths import TEMPLATE_DIR
    from garden_pilot.tasks import group_by_game, group_task_keys

    assert [game.name for game in GAMES] == [
        "鸣潮",
        "异环",
        "二重螺旋",
        "蓝色星原",
        "白银之城",
    ]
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
            "task_keys": ["dna_daily", "ww_daily", "nte_daily"],
            "parallel_cloud": True,
        }
    )
    assert dual_plan.task_keys == ["dna_daily", "ww_daily", "nte_daily"]
    assert "parallel_cloud" not in dual_plan.to_dict()
    assert normalize_plan_keys(["dna_mijin", "garden", "dna_daily"]) == [
        "dna_mijin",
        "dna_daily",
        "garden",
    ]
    from datetime import datetime as _dt

    from garden_pilot.plans import OneOffPlan, one_off_games_on, strip_one_off_games

    off = OneOffPlan(
        id="oneoff-test", game="nte", date_text="2026-12-21", time_text="12:30"
    )
    assert off.module_key == "nte_daily" and off.task_key == "nte_daily"
    assert off.applies_on("2026-12-21") and not off.applies_on("2026-12-22")
    assert off.weekday_text == "周一"
    assert off.due(_dt(2026, 12, 21, 12, 35), 10)
    assert not off.due(_dt(2026, 12, 21, 12, 45), 10)
    assert not off.due(_dt(2026, 12, 21, 12, 0), 10)
    assert not off.due(_dt(2026, 12, 22, 12, 30), 10)
    assert one_off_games_on("2026-12-21", [off]) == {"nte"}
    assert one_off_games_on("2026-12-22", [off]) == set()
    assert strip_one_off_games(["ww_daily", "nte_daily", "dna_daily"], {"nte"}) == (
        ["ww_daily", "dna_daily"],
        ["nte_daily"],
    )
    assert strip_one_off_games(["ww_daily", "dna_daily"], set()) == (
        ["ww_daily", "dna_daily"],
        [],
    )
    restored = OneOffPlan.from_dict(off.to_dict())
    assert restored.module_key == "nte_daily" and restored.name.startswith("异环一次性")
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
    second_report = RunReportRecorder("鸣潮每日", ["ww_daily"], ["wuthering"])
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
        "volleyball_land_mark",
        "volleyball_mouse_icon",
        "fish_frenzy_bucket",
        "fish_frenzy_e",
        "fish_frenzy_q",
        "fish_frenzy_w",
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

    # 羁遇赠礼：聊天角标不能把未选中头像误判为选中；找不到已启用档案必须判失败。
    from garden_pilot.nte.tasks.gift import NteGiftTask

    cx, cy, radius = 1827, 500, 50
    yy, xx = np.ogrid[:1080, :1920]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    angle = np.arctan2(yy - cy, xx - cx)
    badge = (
        (dist >= radius * 0.86)
        & (dist <= radius * 1.12)
        & (angle > 0.4)
        & (angle < 1.4)
    )
    badge_frame = np.zeros((1080, 1920, 3), np.uint8)
    badge_frame[badge] = (160, 60, 240)  # BGR pink chat badge
    assert not NteGiftTask._avatar_selected(badge_frame, cx, cy, radius)
    ring = (
        (dist >= radius * 0.88)
        & (dist <= radius * 1.10)
        & ~((angle > 0.2) & (angle < 1.8))
    )
    selected_frame = badge_frame.copy()
    selected_frame[ring] = (160, 60, 240)
    assert NteGiftTask._avatar_selected(selected_frame, cx, cy, radius)

    gift_task = object.__new__(NteGiftTask)
    gift_task._sent = 0
    gift_task._visited = []
    gift_task._failed_profiles = []
    gift_logs: list[str] = []
    gift_task.require_ocr = lambda: None
    gift_task.log_info = lambda message: gift_logs.append(message)
    gift_task.log_warning = lambda message: gift_logs.append(message)
    gift_task.status = lambda message: None
    gift_task.sleep = lambda seconds: None
    gift_task.check_stop = lambda: None
    gift_task.ensure_main = lambda: None
    gift_task._open_gift_panel = lambda: True
    gift_task.click_ratio = lambda *args, **kwargs: None
    gift_task._scroll_sidebar = lambda reset=False: None
    gift_task._try_current_profile = lambda remaining: None
    gift_task._wait_sidebar_stable = lambda: np.zeros((16, 16, 3), np.uint8)
    gift_task._detect_avatars = lambda frame: [
        {
            "x": 100.0,
            "y": 100.0,
            "radius": 20.0,
            "fingerprints": [np.ones(4, np.float32)],
            "selected": False,
        }
    ]
    gift_task._visit_avatar = lambda avatar, remaining, crop=None: None
    gift_task._scroll_roster = lambda notches: False
    original_load_profiles = nte_gifts.load_profiles
    nte_gifts.load_profiles = lambda: {
        "gift_test": {
            "display_name": "妮夏",
            "enabled": True,
            "selected_slots": [0],
        }
    }
    try:
        assert gift_task.run_step() is False, "missing gift profile must fail"
    finally:
        nte_gifts.load_profiles = original_load_profiles
    assert any("羁遇赠礼未完成" in line for line in gift_logs), gift_logs

    # 羁遇赠礼：头像视觉匹配能把目标角色与其它角色区分开（含轻微偏移/缩放/聊天角标）。
    import cv2

    from garden_pilot.nte.tasks.gift import AVATAR_MATCH_SCORE

    def _portrait_pattern(seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed)
        coarse = rng.integers(16, 240, size=(8, 8, 3), dtype=np.uint8)
        return cv2.resize(coarse, (80, 80), interpolation=cv2.INTER_CUBIC)

    def _portrait_frame(pattern, center, radius, badge=False) -> np.ndarray:
        canvas = np.zeros((1080, 1920, 3), np.uint8)
        half = int(round(radius * 0.80))
        pattern_img = cv2.resize(
            pattern, (2 * half, 2 * half), interpolation=cv2.INTER_LINEAR
        )
        cx, cy = int(round(center[0])), int(round(center[1]))
        canvas[cy - half : cy + half, cx - half : cx + half] = pattern_img
        if badge:
            yy, xx = np.ogrid[:1080, :1920]
            dx, dy = xx - center[0], yy - center[1]
            dist = np.sqrt(dx * dx + dy * dy)
            angle = np.arctan2(dy, dx)
            blob = (
                (dist >= radius * 0.55)
                & (dist <= radius * 0.98)
                & (angle > 0.5)
                & (angle < 1.4)
            )
            canvas[blob] = (160, 60, 240)
        return canvas

    pattern_a = _portrait_pattern(11)
    pattern_b = _portrait_pattern(29)
    frame_a = _portrait_frame(pattern_a, (1834, 500), 50)
    frame_a_moved = _portrait_frame(pattern_a, (1836.5, 497.5), 51.5, badge=True)
    frame_b = _portrait_frame(pattern_b, (1834, 500), 50)
    crop_a = NteGiftTask._avatar_crop(frame_a, 1834, 500, 50)
    crop_a_moved = NteGiftTask._avatar_crop(frame_a_moved, 1836.5, 497.5, 51.5)
    crop_b = NteGiftTask._avatar_crop(frame_b, 1834, 500, 50)
    assert crop_a is not None and crop_a.shape[:2] == (112, 112)
    reference_a = NteGiftTask._avatar_reference(crop_a)
    moved_sig = NteGiftTask._avatar_sample(NteGiftTask._avatar_lab(crop_a_moved))
    other_sig = NteGiftTask._avatar_sample(NteGiftTask._avatar_lab(crop_b))
    same_score = NteGiftTask._avatar_score(*moved_sig, reference_a)
    other_score = NteGiftTask._avatar_score(*other_sig, reference_a)
    assert same_score >= AVATAR_MATCH_SCORE, same_score
    assert other_score < AVATAR_MATCH_SCORE, other_score
    assert NteGiftTask._avatar_crop(np.zeros((16, 16, 3), np.uint8), 10, 10, 2) is None

    # 头像参考图独立保存：UID 清洗不改写头像文件，重新抓取/删除档案时一并清理。
    with tempfile.TemporaryDirectory() as tmpdir:
        original_frames_dir = nte_gifts.FRAMES_DIR
        original_sanitized = nte_gifts._frames_sanitized
        original_profiles_path = nte_gifts.PROFILES_PATH
        try:
            nte_gifts.FRAMES_DIR = Path(tmpdir)
            nte_gifts.PROFILES_PATH = Path(tmpdir) / "gift_profiles.json"
            nte_gifts._frames_sanitized = False
            profile_id = nte_gifts.add_profile(
                "测试角色", 2, frame=frame_a, selected_slots=[0]
            )
            nte_gifts.save_avatar_frame(profile_id, crop_a)
            nte_gifts.sanitize_frames()
            loaded_avatar = nte_gifts.load_avatar_frame({"frame_id": profile_id})
            assert loaded_avatar is not None and np.array_equal(loaded_avatar, crop_a)
            assert nte_gifts.load_frame(profile_id) is not None
            nte_gifts.recapture_profile(profile_id, frame_a)
            assert nte_gifts.load_avatar_frame(profile_id) is None, "recapture must drop avatar"
            nte_gifts.save_avatar_frame(profile_id, crop_a)
            nte_gifts.delete_profile(profile_id)
            assert nte_gifts.load_avatar_frame(profile_id) is None
            assert nte_gifts.load_frame(profile_id) is None
        finally:
            nte_gifts.FRAMES_DIR = original_frames_dir
            nte_gifts.PROFILES_PATH = original_profiles_path
            nte_gifts._frames_sanitized = original_sanitized

    settings = NteSettings(
        fishing_casts=1,
        fishing_control_mode="tap",
        fishing_tap_multiplier=1.15,
        exit_after_task=True,
    )
    path = GARDEN_DIR / "logs" / "nte_settings_test.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.fishing_casts == 1
    assert loaded.fishing_control_mode == "tap"
    assert loaded.fishing_tap_multiplier == 1.15
    assert loaded.exit_after_task is True
    path.unlink(missing_ok=True)

    legacy_path = GARDEN_DIR / "logs" / "nte_legacy_test.json"
    legacy_path.write_text(
        '{"routine_steps": ["domain"], "extra_tasks": ["nte_claim_daily"]}',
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
        '{"routine_steps": ["domain"], "extra_tasks": ["nte_coffee", "nte_claim_daily", "nte_gift"]}',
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

    city_path = GARDEN_DIR / "logs" / "nte_city_test.json"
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
        hunter_target_label,
        hunter_target_options,
        nte_extra_runs_on,
        normalize_hunter_target,
        normalize_pilgrimage_target,
        pilgrimage_target_label,
        pilgrimage_target_options,
    )

    assert nte_extra_runs_on("nte_volleyball", 0)
    assert nte_extra_runs_on("nte_volleyball", 1)
    from unittest.mock import patch
    with patch("garden_pilot.nte.energy.cap_day", return_value=None):
        assert not nte_extra_runs_on("nte_volleyball_energy", 6)
    assert not nte_extra_runs_on("nte_volleyball_energy", 0)
    assert nte_extra_runs_on("nte_gift", 2)
    assert active_nte_extras(
        ["nte_gift", "nte_volleyball", "nte_volleyball_energy"], weekday=0
    ) == ["nte_gift", "nte_volleyball"]
    # 本周完成标记写入后，后续几天的每日任务不再派发已完成的周常。
    from datetime import datetime as _datetime

    with patch("garden_pilot.weekly.weekly_done", return_value=True):
        assert not nte_extra_runs_on("nte_volleyball")
        assert active_nte_extras(
            ["nte_gift", "nte_volleyball", "nte_volleyball_energy"],
            now=_datetime(2026, 12, 26, 12, 0),
        ) == ["nte_gift"]
    with patch("garden_pilot.nte.energy.cap_day", return_value=None):
        for weekday in (3, 6):
            assert active_nte_extras(
                ["nte_gift", "nte_volleyball", "nte_volleyball_energy"], weekday=weekday
            ) == ["nte_gift", "nte_volleyball"]

    options = pilgrimage_target_options()
    assert len(options) == 5, options
    assert "Good Boy Stamp" in [key for _label, key in options], options
    assert "Smoldering Branch" in [key for _label, key in options], options
    assert normalize_pilgrimage_target("墨菲克斯") == "Good Boy Stamp"
    assert normalize_pilgrimage_target("Eternal Memory") == "Eternal Memory"
    assert pilgrimage_target_label("Hollowflower Seeds") == "贵腐巢母"
    hunter_options = hunter_target_options()
    assert len(hunter_options) == 7, hunter_options
    assert normalize_hunter_target("音霸魔王") == "Water Moon Pick"
    assert normalize_hunter_target("黑之书") == "A Page from Delusion's Shore"
    assert hunter_target_label("Water Moon Pick") == "音霸魔王"
    pilgrim_path = GARDEN_DIR / "logs" / "nte_pilgrim_test.json"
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
    from unittest.mock import Mock
    from .assets import COMBAT_ASSETS
    from nte_combat.Labels import Labels
    from nte_combat.tasks.daily.CinemaDateTask import _normalize_target

    assert _normalize_target(" Ａ　角 色 ") == "A角色"
    for label in (Labels.box_f1_activity_100, Labels.box_f1_activity_claim, Labels.f1_activity_claimed):
        assert len(list((COMBAT_ASSETS / "templates").glob(f"{label.value}_*.png"))) == 1
    for confirmed in (False, True):
        task = Probe(track)
        task.open_f1_activity = task.sleep = task.send_key = Mock()
        task.log_info = task.log_warning = Mock()
        task.set_daily_failure_reason = Mock()
        task._claim_pills = task.activity_reward_boxes = Mock(return_value=[])
        task.find_one = Mock(side_effect=lambda feature, *, box: confirmed and feature == Labels.f1_activity_claimed)
        assert task.claim_activity_rewards() is confirmed
        task.find_one.assert_called_with(Labels.f1_activity_claimed, box=Labels.box_f1_activity_100)
        task.set_daily_failure_reason.assert_called_with(None if confirmed else "100 活跃度奖励未确认领取")
    print("活跃度领取按钮与 100 活跃度核验通过")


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


def check_nte_victory_banner() -> None:
    """粉色「挑战成功」横幅在敌方血条消失后提前结束战斗判定。"""
    import time
    from types import SimpleNamespace

    import numpy as np

    from garden_pilot.nte.combat_runner import _prepare_path

    _prepare_path()
    from nte_combat.combat.CombatCheck import CombatCheck

    def frame_with_pink(rgb=(159, 57, 111), y0=0.19, y1=0.248, x0=0.34, x1=0.65):
        frame = np.empty((1080, 1920, 3), np.uint8)
        frame[:] = (110, 90, 60)
        frame[int(1080 * y0):int(1080 * y1), int(1920 * x0):int(1920 * x1)] = rgb[::-1]
        return frame

    def probe(frame, text):
        item = object.__new__(type("Probe", (CombatCheck,), {"frame": frame}))
        item._victory_banner_ocr_at = float("-inf")
        item.clock = SimpleNamespace(now=time.monotonic)
        item.box_of_screen = lambda *args, **kwargs: SimpleNamespace()
        item.ocr = lambda **kwargs: [] if text is None else [SimpleNamespace(name=text)]
        return item

    banner = frame_with_pink()
    assert CombatCheck._victory_banner_pink_ratio(banner) > CombatCheck._VICTORY_BANNER_PINK_RATIO
    assert CombatCheck._victory_banner_pink_ratio(frame_with_pink((250, 98, 116))) > CombatCheck._VICTORY_BANNER_PINK_RATIO
    assert CombatCheck._victory_banner_pink_ratio(frame_with_pink((220, 60, 60))) == 0.0
    assert probe(banner, "挑战成功").victory_banner_visible() is True
    assert probe(banner, "当前状态不可切换角色").victory_banner_visible() is False
    plain = probe(frame_with_pink((220, 60, 60)), "挑战成功")
    plain.ocr = lambda **kwargs: (_ for _ in ()).throw(AssertionError("无粉色光带时不应调用 OCR"))
    assert plain.victory_banner_visible() is False
    print("异环挑战成功横幅战斗结束检查通过")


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
    from nte_combat.char.core.CharFactory import get_char_by_id

    probe_char = get_char_by_id(object(), 0, "", impl_id="builtin:adler")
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

            manager.set_auto_match_team(True)
            assert manager.get_team_selection() == {"auto_match": True, "fixed_slots": []}
            assert not manager.get_fixed_team()["enabled"]
            auto_logs: list[str] = []
            character_center.sync_character_center(None, auto_logs.append)
            assert any("自动匹配" in entry for entry in auto_logs), auto_logs
            assert manager.apply_team_preset(preset["id"], fixed=True) is not None
            assert manager.get_team_selection()["auto_match"] is False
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
    assert parse_stamina_text("750/700") is None
    assert parse_stamina_text("128/360") == (128, 360)
    assert parse_stamina_text("没有数字") is None

    from types import SimpleNamespace
    from nte_combat.tasks.VolleyballEnergyTask import _BatchFinished

    for reading in (None, (0, 700), (85, 700)):
        info = {}
        fake = SimpleNamespace(
            _read_stamina_map=lambda: reading, _observe_balance=lambda value: None,
            _done=False, _completed=False, probe_only=True, info_set=info.__setitem__,
            log_info=lambda msg: None,
        )
        VolleyballEnergyTask._prepare_batch(fake, initial=True)
        assert fake._done and fake._completed == (reading == (0, 700))
        if reading is None:
            assert not hasattr(fake, "_target") and "待核验" in info["EnergyReason"]
    assert fake._target == 3
    transitions = []
    fake._action_until = 0
    fake._has_insufficient_energy = lambda: False
    fake.can_start = lambda: True
    fake._result_state = lambda: "LOSE"
    fake._leave_result = lambda: transitions.append("leave")
    fake._restart_result = lambda: transitions.append("restart")
    for outcome in ("LOSE", "WIN"):
        fake._result_state = lambda: outcome
        transitions.clear()
        fake._wins = fake._losses = 0
        for _ in range(2):
            assert VolleyballEnergyTask.handle_match_end(fake)
        try:
            VolleyballEnergyTask.handle_match_end(fake)
            raise AssertionError("三胜或连续三负应离场读图")
        except _BatchFinished as end:
            assert not end.completed
        assert transitions == ["restart", "restart", "leave"]
    fake.sleep = fake.log_warning = lambda *_: None
    fake._batch = 1
    fake._no_progress = 0
    fake._read_end_stamina = lambda: (85, 700)
    relaunches = []
    fake._signal_relaunch = relaunches.append
    VolleyballEnergyTask._finish_batch(fake, _BatchFinished())
    assert not relaunches and fake._no_progress == 1
    VolleyballEnergyTask._finish_batch(fake, _BatchFinished())
    assert len(relaunches) == 1

    from pathlib import Path
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from garden_pilot import weekly
    from garden_pilot.action_log import DailyActions
    from nte_combat.tasks.city_delivery.flow import CityDeliveryMixin

    # 意外停止后，只有同一单变为占用才消除待核验。达到当日上限后不再派。
    row = SimpleNamespace(taken=False, name="测试订单")
    delivery = SimpleNamespace(
        _cd_log=lambda msg: None, start_rounds=lambda: None, finish_rounds=lambda: None,
        enter_city_delivery=lambda: True, settle_deliveries=lambda: True,
        leave_delivery_panel=lambda: None, read_orders=lambda: [row],
        _cd_fail=lambda tag, msg: False,
    )
    with TemporaryDirectory() as folder, patch.object(weekly, "LOG_DIR", Path(folder)):
        DailyActions("nte_dispatch").begin({row.name: 4})
        assert not CityDeliveryMixin.run_city_delivery(delivery, 1)
        row.taken = True
        assert CityDeliveryMixin.run_city_delivery(delivery, 1)
        assert not DailyActions("nte_dispatch").pending(row.name)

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

    # 清活力开局先按 M 读图（0/700 直接完成），赛前导航改用 F5 进都市大亨。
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

    # 排球之星保留本地赛前导航与周赛选人，并接入上游自动追球（清活力同样继承）。
    assert "自动追球" in VolleyballTask.CONF_AUTO_CHASE
    assert hasattr(VolleyballTask, "track_landing")
    assert hasattr(VolleyballTask, "prepare_overhead_view")
    assert hasattr(VolleyballTask, "_select_weekly_players")
    assert hasattr(VolleyballTask, "_goto_city_tycoon")
    assert issubclass(VolleyballEnergyTask, VolleyballTask)

    from garden_pilot.window import ensure_game_window_size

    assert callable(ensure_game_window_size)
    print("排球清活力规则通过")


def check_nte_hunter_selection() -> None:
    """Hunter targets now come from world-boss template assets with legacy name migration."""
    for path in (
        str(GARDEN_DIR),
        str(GARDEN_DIR / "garden_pilot" / "nte" / "combat_vendor"),
        str(GARDEN_DIR / "garden_pilot" / "runtime"),
    ):
        if path not in sys.path:
            sys.path.insert(0, path)

    from nte_combat.tasks.AnomalyHunter import AnomalyHunter
    from nte_combat.utils.game_templates import WORLDBOSS_ITEM

    names = WORLDBOSS_ITEM.list_names()
    assert len(names) >= 7, names
    assert "Water Moon Pick" in names
    assert AnomalyHunter.migrate_target("音霸魔王") == "Water Moon Pick"
    assert AnomalyHunter.migrate_target("围巢鸟") == "Nest Guard Fragment"
    assert AnomalyHunter.migrate_target("未知目标") == "未知目标"
    from garden_pilot.nte.settings import hunter_target_options, normalize_hunter_target

    assert len(hunter_target_options()) == len(names)
    assert normalize_hunter_target("音霸魔王") == "Water Moon Pick"
    assert normalize_hunter_target("斑蝶") == "Colorful Ticket Stub"
    print("异象追猎目标规则通过")


def run() -> None:
    # 自检里的假任务日志不要写进真实的 logs/nte_tasks.log。
    from ..tasks import base as tasks_base

    real_log_dir = tasks_base.LOG_DIR
    from ..selftest_kit import isolated_daily_progress

    with tempfile.TemporaryDirectory(prefix="gp_nte_logs_") as temp_log_dir, \
            isolated_daily_progress():
        tasks_base.LOG_DIR = Path(temp_log_dir)
        try:
            check_nte_ui()
            check_nte()
            check_nte_character_center()
            check_nte_claim_pills()
            check_nte_boss_phase_detection()
            check_nte_victory_banner()
            check_volleyball_energy_rules()
            check_nte_hunter_selection()
            check_nte_coffee_claim_only()
            check_nte_interaction_click_order()
        finally:
            tasks_base.LOG_DIR = real_log_dir


def check_nte_interaction_click_order() -> None:
    """后台点击顺序：移到落点 → WM_MOUSEMOVE → 按下 → 抬起（同坐标）→ 抬起后才动光标，避免拖拽。"""
    import threading

    import win32con

    for path in (
        str(GARDEN_DIR),
        str(GARDEN_DIR / "garden_pilot" / "nte" / "combat_vendor"),
        str(GARDEN_DIR / "garden_pilot" / "runtime"),
    ):
        if path not in sys.path:
            sys.path.insert(0, path)

    from nte_combat.interaction.NTEInteraction import NTEInteraction

    events = []

    class _Capture:
        width = 1920
        height = 1080

        def get_abs_cords(self, x, y):
            return 100 + x, 200 + y

    class _CursorSync:
        def set_cursor_pos(self, position):
            events.append(("cursor", tuple(position)))

        def mark_internal_move(self):
            events.append(("mark",))

    interaction = NTEInteraction.__new__(NTEInteraction)
    interaction._input_lock = threading.RLock()
    interaction._operating = False
    interaction.capture = _Capture()
    interaction._cursor_sync = _CursorSync()
    interaction.cursor_position = None
    interaction.try_activate = lambda force=False: None
    # 点击坐标改由 update_mouse_pos(activate=False) 换算（与目标窗口同步），这里给一个真实桌面句柄。
    import win32gui

    class _Window:
        def __init__(self):
            self.hwnd = self.top_hwnd = win32gui.GetDesktopWindow()
            self.hwnds = []

        @staticmethod
        def get_top_window_cords(x, y):
            return x, y

    interaction.hwnd_window = _Window()
    interaction._dynamic_target_hwnd = 0
    interaction.mouse_pos = (0, 0)
    interaction.post = lambda message, wParam=0, lParam=0, hwnd=None: (
        events.append(("post", message, lParam)),
        True,
    )[1]

    interaction.click(30, 40)
    # 默认走「先移动、再点击」的防拖拽时序。
    assert NTEInteraction.use_cursor_placement is True
    assert events[0] == ("cursor", (130, 240)), events
    posts = [event for event in events if event[0] == "post"]
    assert [event[1] for event in posts] == [
        win32con.WM_MOUSEMOVE,
        win32con.WM_LBUTTONDOWN,
        win32con.WM_LBUTTONUP,
    ], posts
    assert len({event[2] for event in posts}) == 1, posts
    down_index = events.index(posts[1])
    up_index = events.index(posts[2])
    assert not any(event[0] == "cursor" for event in events[down_index:up_index + 1]), events
    assert events.index(posts[0]) < events.index(("mark",)) < down_index, events
    # 纯窗口消息分支仍保留在开关后面作对照。
    events.clear()
    interaction.use_cursor_placement = False
    interaction.click(30, 40)
    assert [event[0] for event in events] == ["post"] * 3, events
    assert [event[1] for event in events] == [
        win32con.WM_MOUSEMOVE,
        win32con.WM_LBUTTONDOWN,
        win32con.WM_LBUTTONUP,
    ], events
    assert len({event[2] for event in events}) == 1, events
    interaction.use_cursor_placement = True
    print("异环后台点击防拖拽时序通过")


def check_nte_coffee_claim_only() -> None:
    """一咖舍固定为只领取收益：自动化模式必须可通过下拉校验。"""
    from garden_pilot.nte.combat_runner import COFFEE_CLAIM_ONLY_UPDATES

    assert COFFEE_CLAIM_ONLY_UPDATES["模式"] == "自动化"
    assert COFFEE_CLAIM_ONLY_UPDATES["领取收益"] is True
    assert COFFEE_CLAIM_ONLY_UPDATES["补货货物"] is False
    assert COFFEE_CLAIM_ONLY_UPDATES["购买货物送货上门"] is False
    assert COFFEE_CLAIM_ONLY_UPDATES["优化商品"] is False
    source = (
        Path(__file__).resolve().parent
        / "combat_vendor"
        / "nte_combat"
        / "tasks"
        / "daily"
        / "CoffeeTask.py"
    ).read_text(encoding="utf-8")
    assert '"options": [self.MODE_AUTO, self.MODE_CLAIM_AND_RESTOCK]' in source
    print("一咖舍只领取收益配置通过")
