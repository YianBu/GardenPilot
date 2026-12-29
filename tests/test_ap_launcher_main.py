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
