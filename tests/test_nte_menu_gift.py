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

    def test_world_fast_path_requires_clean_hud_and_stable_size(self):
        task = self.task
        task.is_in_team = Mock(return_value=True)
        task.is_login_screen = Mock(return_value=False)
        task.is_startup_screen = Mock(return_value=False)
        task._phone_menu_visible = Mock(return_value=False)
        task.team_match_score = Mock(return_value=.82)
        task.capture.grab.return_value = self.saved
        task.next_frame()
        self.assertTrue(task.confirm_world())
        self.assertEqual([c.args[0] for c in task.sleep.call_args_list], [.25, .25])
        task.sleep.reset_mock()
        task._login_active = True
        self.assertTrue(task.confirm_world())
        task.sleep.assert_called_once_with(1.2)
        task._login_active = False
        task.sleep.reset_mock()
        task.team_match_score.side_effect = [.8, .53]
        self.assertTrue(task.confirm_world())
        self.assertAlmostEqual(sum(c.args[0] for c in task.sleep.call_args_list), 1.2)
        task.team_match_score.side_effect = None
        task._phone_menu_visible.return_value = True
        self.assertFalse(task.confirm_world())
        task._phone_menu_visible.return_value = False
        task.is_startup_screen.side_effect = [False, True]
        self.assertFalse(task.confirm_world())
        task.is_startup_screen.side_effect = None
        task.capture.grab.return_value = self.saved[:400]
        self.assertFalse(task.confirm_world())
        task.input.press.assert_not_called()

    def test_warm_world_needs_three_new_clean_frames_or_full_wait(self):
        task = self.task
        task._wait_for_world = Mock()
        task.is_login_screen = task.is_startup_screen = Mock(return_value=False)
        task.team_match_score = Mock(return_value=.82)
        task._phone_menu_visible = Mock(return_value=False)
        task.find = Mock(return_value=None)
        task.capture.grab.side_effect = lambda: self.saved.copy()
        task.next_frame()
        task.ensure_main()
        task._wait_for_world.assert_called_once()
        task._wait_for_world.reset_mock()
        task.ensure_main()
        task._wait_for_world.assert_not_called()
        self.assertEqual([c.args[0] for c in task.sleep.call_args_list], [.25, .25])
        for case in ("overlay", "resize", "stale", "weak", "gap", "login"):
            task._verified_world_size = (960, 540)
            task._login_active = case == "login"
            task.capture.grab.side_effect = [self.saved.copy(), {
                "stale": self.saved, "resize": self.saved[:400], "gap": None,
            }.get(case, self.saved.copy()), self.saved]
            if case == "stale":
                task.capture.grab.side_effect = [self.saved, self.saved, self.saved]
            task.find.return_value = object() if case == "overlay" else None
            task.team_match_score.return_value = .61 if case == "weak" else .82
            task._wait_for_world.reset_mock()
            task.ensure_main()
            task._wait_for_world.assert_called_once()
        task.input.press.assert_not_called()

    def test_menu_after_blind_escape_limit_gets_one_verified_close(self):
        task = self.task
        for name in ("wait_for_stable_resolution", "press_foreground", "press", "log_info",
                     "log_warning", "refresh_quiet", "frame_ready", "screenshot"):
            setattr(task, name, Mock())
        for name in ("dismiss_obtained_popup", "is_startup_screen", "is_login_screen", "handle_login_prompt"):
            setattr(task, name, Mock(return_value=False))
        task.wait_for_stable_resolution.return_value = task.width, task.height
        task.team_match_score = Mock(return_value=.44)
        task.is_in_team = Mock(side_effect=[False]*6 + [True])
        task._phone_menu_visible = Mock(side_effect=[False]*5 + [True, False, False])
        task.confirm_world = Mock(return_value=True)
        from unittest.mock import patch
        with patch("garden_pilot.nte.base.time.time", side_effect=iter(range(0, 1000, 4))):
            task.ensure_main(time_out=900)
        self.assertEqual(task.press.call_count, 2)
        self.assertEqual(task.press_foreground.call_count, 5)

    def test_resize_and_covered_hud_never_enable_next_task(self):
        task = self.task
        task.wait_for_stable_resolution = Mock(return_value=None)
        with self.assertRaisesRegex(RuntimeError, "尺寸未稳定"):
            task.ensure_main()
        task.capture.grab.return_value = self.saved
        task.is_login_screen = task.is_startup_screen = Mock(return_value=False)
        task.team_match_score = Mock(return_value=.56)
        task._phone_menu_visible = Mock(return_value=True)
        self.assertFalse(task.safe_to_continue())
        task._phone_menu_visible.return_value = False
        task.find = Mock(return_value=object())
        self.assertFalse(task.safe_to_continue())
        task.find.return_value = None
        task.team_match_score.side_effect = [.77, .15, .81]
        self.assertFalse(task.safe_to_continue())
        task.input.press.assert_not_called()

    def test_no_hud_needs_just_one_template_search(self):
        self.task.find = Mock(return_value=None)
        self.assertFalse(self.task.is_in_team())
        self.task.find.assert_called_once()
