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
