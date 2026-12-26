"""Regression tests for rookie court recognition in VolleyballEnergyTask."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / name) for name in ("nte/combat_vendor", "runtime")]

from nte_combat.tasks.VolleyballEnergyTask import VolleyballEnergyTask
from nte_combat.Labels import Labels

PROMPT = "F开始比赛S排球之星"
PROMPT_BOX = (0.578, 0.472, 0.755, 0.633)
WEEKLY_BOX = (0.010, 0.030, 0.260, 0.180)


def build_task():
    task = object.__new__(VolleyballEnergyTask)
    task._court_ocr_miss_at = 0.0
    task.state, task.weekly_visual, task.box = "map", False, object()
    task.clicks, task.keys, task.actions = [], [], []
    task.sleep, task.log_info, task.log_warning = Mock(), Mock(), Mock()
    task.exit_is_set = Mock(return_value=False)
    task.next_frame = Mock(return_value=object())
    task.find_exit = Mock(return_value=None)
    task.is_in_team = Mock(return_value=False)
    task._weekly_court_visual = Mock(side_effect=lambda: task.weekly_visual)
    task._click_rookie = Mock(return_value=True)
    task._navigate_from_world = Mock(return_value=True)
    task._click_stage01 = Mock(return_value=True)

    def warmup():
        task.actions.append("warmup")
        task.state = "players"
        return True

    def find_one(name, **kwargs):
        if name == Labels.volleyball_teleport and task.state == "map":
            return task.box
        if name == Labels.volleyball_start_prompt and task.weekly_visual:
            return task.box
        if name == Labels.volleyball_energy_difficulty and task.state == "difficulty":
            return task.box
        if name == Labels.volleyball_energy_players and task.state.endswith("players"):
            return task.box
        return None

    def ocr_text(region):
        if region == PROMPT_BOX and task.state == "court" and not task.weekly_visual:
            return PROMPT
        if region == WEEKLY_BOX and task.state == "weekly_players":
            return "小组赛"
        return ""

    def click(target, **kwargs):
        task.clicks.append((target, kwargs))
        if task.state == "map" and target is task.box:
            task.state = "court"

    def send_key(key, **kwargs):
        task.keys.append(key)
        if key == "f" and task.state == "court":
            task.state = "difficulty"

    task._click_warmup = Mock(side_effect=warmup)
    task.find_one = Mock(side_effect=find_one)
    task._ocr_text = Mock(side_effect=ocr_text)
    task.operate_click = Mock(side_effect=click)
    task.send_key = Mock(side_effect=send_key)
    task.wait_until = Mock(side_effect=lambda predicate, time_out=0, **kw: predicate())
    return task


class CourtRecognitionTests(unittest.TestCase):
    def test_ocr_prompt_after_teleport_presses_f_and_enters_difficulty(self):
        task = build_task()
        self.assertTrue(task._ensure_court())
        self.assertEqual(task.state, "court")
        self.assertEqual(len(task.clicks), 1)
        self.assertIs(task.clicks[0][0], task.box)
        task._ocr_text.assert_any_call(PROMPT_BOX)
        self.assertTrue(task._advance_to_players())
        self.assertEqual(task.keys, ["f"])
        self.assertEqual(task.actions, ["warmup"])
        self.assertEqual(task.state, "players")

    def test_court_ocr_requires_both_lines_in_narrow_box(self):
        for text in ("F开始比赛", "S排球之星", "", "F开始比赛S其他"):
            with self.subTest(text=text):
                task = build_task()
                task.state = "court"
                task._ocr_text = Mock(return_value=text)
                self.assertFalse(task._at_rookie_court())
                self.assertEqual(task._ocr_text.call_args[0], (PROMPT_BOX,))

    def test_weekly_court_is_not_treated_as_rookie(self):
        task = build_task()
        task.state, task.weekly_visual = "court", True
        task._navigate_from_world = Mock(
            side_effect=lambda: setattr(task, "state", "players") or True
        )
        self.assertEqual(task._scene(), "weekly")
        self.assertFalse(task._at_rookie_court())
        self.assertTrue(task._advance_to_players())
        self.assertEqual(task.keys, [])
        self.assertEqual(task.clicks, [])

    def test_weekly_players_roster_is_not_rookie(self):
        task = build_task()
        task.state = "weekly_players"
        self.assertEqual(task._scene(), "weekly_players")
        self.assertIsNone(task._rookie_progress_scene())
        self.assertFalse(task._ensure_court())
        self.assertEqual(task.clicks, [])
        self.assertTrue(all(key == "esc" for key in task.keys))

        task = build_task()
        task.state = "weekly_players"
        task._scene = Mock(return_value="weekly_players")
        self.assertFalse(task._advance_to_players())
        self.assertTrue(task._in_players() and task._in_weekly_players())

    def test_click_teleport_requires_confirmed_map(self):
        task = build_task()
        task.find_one = Mock(return_value=None)
        task._ocr_text = Mock(return_value=PROMPT)
        self.assertFalse(task._click_teleport())
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.keys, [])
        task._ocr_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
