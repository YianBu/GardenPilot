"""异环（NTE）· 手机菜单与赠礼提示遮挡的离线回归。"""

import unittest
from unittest.mock import Mock

import numpy as np

from garden_pilot.nte.tasks.gift import NteGiftTask


class MenuGiftTests(unittest.TestCase):
    def setUp(self):
        self.task = NteGiftTask(Mock(), Mock(), settings=Mock())
        self.task.sleep = Mock()
        self.task.scroll_at = Mock()
        self.task.screenshot = Mock()
        self.task._has_unlimit_badge = Mock(return_value=False)
        self.saved = np.random.default_rng(123).integers(0, 255, (540, 960, 3), np.uint8)
        self.task._profile_frame = Mock(return_value=self.saved)
        self.banner = self.saved.copy()
        self.banner[250:291] = 24

    def test_banner_clears_before_original_slot_is_matched(self):
        self.task.capture.grab.side_effect = [self.banner, self.banner, self.saved]
        box = self.task._find_gift_box({"selected_slots": [0]})
        self.assertEqual(box, self.task._gift_boxes(self.saved)[0])
        self.task.scroll_at.assert_not_called()

    def test_persistent_banner_never_results_in_gift_or_scroll(self):
        self.task.capture.grab.return_value = self.banner
        self.assertIsNone(self.task._find_gift_box({"selected_slots": [0]}))
        self.task.scroll_at.assert_not_called()
        self.task.input.click_norm.assert_not_called()

    def test_phone_icon_alone_is_insufficient(self):
        self.task.recognizer = Mock()
        self.task.find = Mock(return_value=object())
        self.task.has_text = Mock(side_effect=[False, True])
        self.assertFalse(self.task._phone_menu_visible())
        self.assertTrue(self.task._phone_menu_visible())

    def test_menu_after_blind_escape_limit_gets_one_verified_close(self):
        task = self.task
        for name in ("wait_for_stable_resolution", "press_foreground", "press", "log_info",
                     "log_warning", "refresh_quiet", "frame_ready", "screenshot"):
            setattr(task, name, Mock())
        for name in ("dismiss_obtained_popup", "is_startup_screen", "is_login_screen", "handle_login_prompt"):
            setattr(task, name, Mock(return_value=False))
        task.team_match_score = Mock(return_value=.44)
        task.is_in_team = Mock(side_effect=[False]*6 + [True])
        task._phone_menu_visible = Mock(side_effect=[False]*5 + [True, False, False])
        task.confirm_world = Mock(return_value=True)
        from unittest.mock import patch
        with patch("garden_pilot.nte.base.time.time", side_effect=iter(range(0, 1000, 4))):
            task.ensure_main(time_out=900)
        self.assertEqual(task.press.call_count, 2)
        self.assertEqual(task.press_foreground.call_count, 5)
