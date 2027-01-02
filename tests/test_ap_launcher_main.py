"""蓝色星原家园主界面的启动识别。"""

import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from garden_pilot.ap import launcher


class MainPageTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((1080, 1920, 3), np.uint8)
        self.icon = launcher._template(launcher.MAIN_TEMPLATE)
        self.assertIsNotNone(self.icon)

    def put(self, x, y, icon):
        h, w = icon.shape[:2]
        self.frame[y:y+h, x:x+w] = icon

    def test_home_shading_allows_login_without_extra_input(self):
        gray = cv2.cvtColor(self.icon, cv2.COLOR_BGR2GRAY)
        tinted = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        tinted[:, :, 0] = 255 - gray
        self.put(1853, 32, tinted)
        self.assertLess(launcher._template_score(self.frame, launcher.MAIN_TEMPLATE), launcher.MAIN_THRESHOLD)
        self.assertGreaterEqual(launcher._main_score(self.frame), launcher.MAIN_THRESHOLD)
        with patch.object(launcher, "find_game_window", return_value=Mock()), patch.object(
            launcher, "_grab_frame", side_effect=[self.frame]
        ):
            self.assertTrue(launcher.launch_ap(Mock(), threading.Event()))

    def test_missing_frame_and_similar_icon_elsewhere_do_not_start_tasks(self):
        self.assertEqual(launcher._main_score(None), 0)
        self.put(600, 300, self.icon)
        self.assertLess(launcher._main_score(self.frame), launcher.MAIN_THRESHOLD)
        self.put(1842, 32, self.icon)
        self.assertGreaterEqual(launcher._main_score(self.frame), launcher.MAIN_THRESHOLD)


class LoginRetryTests(unittest.TestCase):
    def simulate(self, backup, *, moving=False, stop_after=300, lose_capture=False):
        tick = 0.0
        def advance(delay):
            nonlocal tick
            tick += delay

        stop = Mock()
        stop.wait.side_effect = advance
        stop.is_set.side_effect = lambda: tick >= stop_after
        clock = Mock(monotonic=lambda: tick)
        probes, clicks, snapshots = [], [], []

        def grab(window, *, prefer_wgc):
            if prefer_wgc:
                if lose_capture and clicks:
                    return None
                return f"title{tick}" if moving else "title"
            probes.append(tick)
            return backup

        with patch.multiple(
            launcher, time=clock, find_game_window=Mock(return_value=object()),
            _grab_frame=grab, _main_score=lambda frame: float(frame == "home"),
            _template_center=Mock(return_value=None),
            _template_score=lambda frame, key: float(frame.startswith("title")),
            _click_start_journey=lambda *_: clicks.append(tick),
            _save_wait_snapshot=lambda *_: snapshots.append(tick),
        ):
            outcome = launcher.launch_ap(Mock(), stop)
        return outcome, probes, clicks, snapshots

    def test_frozen_title_does_not_hide_home(self):
        outcome, probes, clicks, snapshots = self.simulate("home")
        self.assertTrue(outcome)
        self.assertEqual(clicks, [0])
        self.assertAlmostEqual(probes[0], 10, delta=.5)
        self.assertFalse(snapshots)

    def test_stale_or_conflicting_frames_do_not_authorize_retry(self):
        for backup, moving in (("title", False), ("other", True), (None, True)):
            outcome, probes, clicks, snapshots = self.simulate(backup, moving=moving)
            self.assertFalse(outcome)
            self.assertEqual(clicks, [0])
            self.assertGreater(len(probes), 1)
            self.assertEqual(len(snapshots), 1)
            self.assertAlmostEqual(snapshots[0], 20, delta=.5)

    def test_both_captures_lost_still_preserves_one_diagnostic(self):
        outcome, _, clicks, snapshots = self.simulate(None, lose_capture=True)
        self.assertFalse(outcome)
        self.assertEqual(clicks, [0])
        self.assertEqual(len(snapshots), 1)
        self.assertAlmostEqual(snapshots[0], 20, delta=.5)

    def test_confirmed_new_titles_are_bounded_and_cancellable(self):
        _, _, clicks, _ = self.simulate("title", moving=True)
        self.assertEqual(len(clicks), 3)
        outcome, probes, clicks, _ = self.simulate("title", moving=True, stop_after=1)
        self.assertFalse(outcome)
        self.assertFalse(probes)
        self.assertEqual(clicks, [0])


class RewardOverlayTests(unittest.TestCase):
    def test_reward_overlay_text_requires_title_and_hint(self):
        self.assertTrue(launcher.is_reward_overlay_text("获得", "点击下方空白处关闭"))
        self.assertTrue(launcher.is_reward_overlay_text("获 得", "点击下方空白处关闭。"))
        self.assertFalse(launcher.is_reward_overlay_text("已获得", "点击空白区域关闭"))
        self.assertFalse(launcher.is_reward_overlay_text("获得", "点击空白区域关闭"))
        self.assertFalse(launcher.is_reward_overlay_text("", "点击下方空白处关闭"))

    def test_find_reward_overlay_checks_title_and_hint_regions(self):
        frame = np.zeros((1080, 1920, 3), np.uint8)
        ocr = Mock()
        ocr.texts.side_effect = lambda image: ["获得"] if image.shape[0] < 90 else ["点击下方空白处关闭"]
        self.assertTrue(launcher.find_reward_overlay(frame, ocr))
        ocr.texts.side_effect = lambda image: ["获得"] if image.shape[0] < 90 else ["点击空白处关闭"]
        self.assertTrue(launcher.find_reward_overlay(frame, ocr))
        ocr.texts.side_effect = lambda image: ["获得"] if image.shape[0] < 90 else ["点击任意位置继续"]
        self.assertFalse(launcher.find_reward_overlay(frame, ocr))

    def test_reward_popup_is_dismissed_before_main_page_check(self):
        tick = [0.0]

        def advance(delay):
            tick[0] += delay

        stop = Mock()
        stop.wait.side_effect = advance
        stop.is_set.return_value = False
        clock = Mock(monotonic=lambda: tick[0])

        class _FakeOcr:
            def __init__(self, *args, **kwargs):
                pass

            def texts(self, image):
                return ["获得"] if image.shape[0] < 90 else ["点击下方空白处关闭"]

        popup = np.full((1080, 1920, 3), 40, np.uint8)
        home = np.full((1080, 1920, 3), 120, np.uint8)
        frames = [popup, popup, popup, home]
        clicks = []
        with patch.multiple(
            launcher, time=clock, find_game_window=Mock(return_value=object()),
            _grab_frame=lambda *args, **kwargs: frames.pop(0) if len(frames) > 1 else frames[0],
            _main_score=lambda frame: float(frame is home),
            _template_center=Mock(return_value=None), _template_score=lambda *_: 0.0,
            _click_norm=lambda window, x, y, log, down_time=0.12: clicks.append((x, y)) or True,
            _save_wait_snapshot=lambda *_: None,
            REWARD_PROBE_INTERVAL=0.0, REWARD_CLICK_THROTTLE=0.0,
        ), patch("garden_pilot.ocr.TextRecognizer", _FakeOcr):
            logs = []
            self.assertTrue(launcher.launch_ap(logs.append, stop))
        self.assertEqual(clicks, [launcher.REWARD_CLICK])
        self.assertTrue(any("「获得」奖励弹窗" in line for line in logs), logs)
