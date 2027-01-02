"""模拟启动器停在继续下载，禁止连接真实窗口。"""

import threading
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.nte import launcher


class UpdateLaunchTests(unittest.TestCase):
    def test_resume_requires_stable_text_in_button_area(self):
        seen = (17, 1280, 720, "继续下载", 1060, 635)
        self.assertTrue(launcher._stable_resume(seen, seen))
        for stale in (None, (18, *seen[1:]), (*seen[:4], 990, 635),
                      (*seen[:3], "暂停下载", 1060, 635)):
            self.assertFalse(launcher._stable_resume(stale, seen))
        outside = (*seen[:4], 1200, 635)
        self.assertFalse(launcher._stable_resume(outside, outside))

    def test_paused_update_resumes_once_without_clicking_pause(self):
        window = Mock(hwnd=17, title="launcher")
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        clock = self.enterContext(patch.object(launcher, "time"))
        now = [100.]
        clock.monotonic.side_effect = lambda: now[0]
        clock.sleep.side_effect = lambda delay: now.__setitem__(0, now[0] + 5.)
        for key, value in (
            ("_frame", frame), ("_launcher_window", window), ("_restore", None),
            ("find_nte_launcher", "NTELauncher.exe"), ("_launcher_candidates", []),
            ("_template_point", None), ("TextRecognizer", Mock()),
        ):
            self.enterContext(patch.object(launcher, key, return_value=value))
        self.enterContext(patch.object(launcher.win32gui, "ShowWindow"))
        self.enterContext(patch.object(launcher, "find_game_window",
            side_effect=lambda *_: window if now[0] >= 150 else None))
        read = self.enterContext(patch.object(launcher, "_ocr_button_point"))
        read.side_effect = lambda *_: ("update", (1060, 635), "暂停下载" if now[0] == 105 else "继续下载")
        self.enterContext(patch.object(launcher, "_button_ready_ratio",
            side_effect=lambda *_: 1. if now[0] == 105 else 0.))
        click = self.enterContext(patch.object(launcher, "_click_point"))
        update = Mock()
        self.assertTrue(launcher.launch_nte(Mock(), threading.Event(), timeout=30, on_update=update))
        update.assert_called_once()
        click.assert_called_once()
        self.assertEqual(click.call_args.args[-1], "继续下载")

    def test_popup_never_cancelled_before_or_during_update(self):
        for updating in (False, True):
            with self.subTest(updating=updating):
                now = [1000.]
                clock, click, update, log, preview = (Mock() for _ in range(5))
                clock.monotonic.side_effect = lambda: now[0]
                clock.sleep.side_effect = lambda delay: now.__setitem__(0, now[0] + 5.)
                frame, window = object(), Mock(hwnd=17)
                with patch.multiple(
                    launcher, time=clock, find_game_window=lambda *_: None,
                    find_nte_launcher=lambda: "NTELauncher.exe", _launcher_window=lambda: window,
                    _launcher_candidates=lambda _: [], _restore=Mock(), _frame=lambda _: frame,
                    _template_point=lambda *_: None if updating and not click.called else ((40, 30), 1),
                    TextRecognizer=Mock(), _ocr_confirm_point=lambda *_: None,
                    _template_update_point=lambda _: ((5, 2), "更新"), _template_start_point=lambda _: None,
                    _button_ready_ratio=lambda _: 1., _click_point=click,
                ):
                    self.assertFalse(launcher.launch_nte(
                        log, threading.Event(), timeout=240, on_update=update, on_frame=preview))
                self.assertEqual(update.call_count, int(updating))
                self.assertEqual(click.call_count, int(updating))
                self.assertGreaterEqual(now[0], 2800 if updating else 1240)
                self.assertIn("更新超时" if updating else "启动异环超时", log.call_args.args[0])
                preview.assert_called_with(frame)

    def test_unknown_confirmation_is_not_an_update(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        reader = Mock()
        for text in ("确定", "取消更新", "不立即更新", "立即更新"):
            reader.detections.return_value = [(text, 600, 300, 80, 30)]
            self.assertEqual(bool(launcher._ocr_confirm_point(frame, reader)), text == "立即更新")

    def test_button_ready_accepts_bright_neutral_button_of_new_launcher(self):
        frame = np.full((1080, 1920, 3), 60, np.uint8)
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = launcher.BUTTON_READY_BOX
        box = (slice(int(y1 * h), int(y2 * h)), slice(int(x1 * w), int(x2 * w)))
        self.assertEqual(launcher._button_ready_ratio(frame), 0.0)
        for value in (220, 239):
            frame[box] = (value, value, value)
            self.assertEqual(launcher._button_ready_ratio(frame), 1.0, value)
        # 深色/彩色按钮仍不当作就绪，避免更新过程中误点。
        frame[box] = (30, 40, 45)
        self.assertEqual(launcher._button_ready_ratio(frame), 0.0)
