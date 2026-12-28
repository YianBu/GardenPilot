"""比赛内镜头回归。所有截图和输入均为替身。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / name) for name in ("nte/combat_vendor", "runtime")]

from nte_combat.tasks.VolleyballEnergyTask import VolleyballEnergyTask
from nte_combat.tasks.VolleyballTask import VolleyballTask


def camera_task(cls):
    task = object.__new__(cls)
    task._player_view_selected = False
    task._reset_camera_for_match()
    task.auto_chase_enabled = Mock(return_value=True)
    task.find_exit = Mock(return_value=True)
    task.exit_is_set = Mock(return_value=False)
    task.next_frame = Mock()
    task._ocr_items = Mock(return_value=[])
    task.send_key = Mock(return_value=True)
    task.move_mouse_relative = Mock(return_value=True)
    task.sleep, task.log_info, task.log_warning = Mock(), Mock(), Mock()
    return task


class CameraTests(unittest.TestCase):
    modes = (VolleyballTask, VolleyballEnergyTask)

    def test_missing_icon_still_pitches_once_per_match(self):
        for cls in self.modes:
            task = camera_task(cls)
            for _ in range(2):
                task._reset_camera_for_match()
                task._adjust_match_camera()
                task._adjust_match_camera()
            task.send_key.assert_called_once_with("z", after_sleep=0.5)
            self.assertEqual(task.move_mouse_relative.call_count, 2)
            task.move_mouse_relative.assert_called_with(0, 4800)

    def test_far_view_uses_no_switch_key(self):
        for cls in self.modes:
            task = camera_task(cls)
            task._ocr_items.return_value = [SimpleNamespace(name="主控（远）")]
            task._adjust_match_camera()
            task.send_key.assert_not_called()
            task.move_mouse_relative.assert_called_once_with(0, 4800)

    def test_retry_pitch_without_cycling_view(self):
        for cls in self.modes:
            task = camera_task(cls)
            task.move_mouse_relative.side_effect = [False, True]
            task._adjust_match_camera()
            task._adjust_match_camera()
            self.assertEqual(task.move_mouse_relative.call_count, 1)
            task._next_camera_attempt = 0
            task._adjust_match_camera()
            self.assertTrue(task._camera_ready)
            self.assertEqual(task.move_mouse_relative.call_count, 2)
            task.send_key.assert_called_once()

    def test_max_three_attempts_and_no_input_outside_game(self):
        for cls in self.modes:
            task = camera_task(cls)
            task.find_exit.return_value = False
            for _ in range(6):
                task._next_camera_attempt = 0
                task._adjust_match_camera()
            self.assertEqual(task._camera_attempts, 3)
            task.send_key.assert_not_called()
            task.move_mouse_relative.assert_not_called()
            task._reset_camera_for_match()
            task.auto_chase_enabled.return_value = False
            task.find_exit.return_value = True
            task._adjust_match_camera()
            task.send_key.assert_not_called()
            task.move_mouse_relative.assert_not_called()

    def test_lost_court_after_switch_only_retries_pitch(self):
        for cls in self.modes:
            task = camera_task(cls)
            task.find_exit.side_effect = [True, False, True]
            task._adjust_match_camera()
            task.move_mouse_relative.assert_not_called()
            task._next_camera_attempt = 0
            task._adjust_match_camera()
            task.send_key.assert_called_once()
            task.move_mouse_relative.assert_called_once()
