"""异环 P1（巡礼规划/执行拆分、敌人锁定提前结束）离线回归。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / name) for name in ("nte/combat_vendor", "runtime", "nte")]

from nte_combat.combat.CombatCheck import CombatCheck
from nte_combat.tasks.AnomalyPilgrimage import AnomalyPilgrimage


class PilgrimagePlanTests(unittest.TestCase):
    def test_budget_and_rotation(self):
        task = object.__new__(AnomalyPilgrimage)
        task.info_set = Mock()
        task.read_remaining_attempts = Mock(return_value=5)
        task.get_stamina = Mock(return_value=150)
        self.assertEqual(task._read_reward_budget(), (5, 2))
        task.info_set.assert_any_call("本周剩余次数", 5)
        task.info_set.assert_any_call("消耗体力", 0)

        remaining, queue = task.plan_target_queue(["A", "B", "C", "D"], None)
        self.assertEqual((remaining, queue), (5, ["A", "B"]))
        task.read_remaining_attempts.return_value = 2
        # offset=0 时从 (WEEKLY_REWARD_LIMIT - remaining) 开始轮转。
        remaining, queue = task.plan_target_queue(["A", "B", "C", "D"], 0)
        self.assertEqual((remaining, queue), (2, ["B", "C"]))

    def test_run_pilgrimage_uses_validated_targets_once(self):
        task = object.__new__(AnomalyPilgrimage)
        task._validated_targets = Mock(return_value=["A", "B"])
        task._read_reward_budget = Mock(return_value=(4, 2))
        task._run_queue = Mock(return_value=True)
        self.assertTrue(task.run_pilgrimage(["A", "B"]))
        task._validated_targets.assert_called_once_with(["A", "B"])
        plan = task._run_queue.call_args.args[0]
        self.assertEqual(plan(), (4, ["A", "B"]))
        task._read_reward_budget.assert_called_once()


class TargetEnemyHookTests(unittest.TestCase):
    def test_default_hook_and_dynamic_early_finish(self):
        self.assertIsNone(CombatCheck.on_target_enemy(object.__new__(CombatCheck)))

        class Timer:
            timeout = None

            def expired(self):
                return False

        timer = Timer()

        def clock_timer(*, timeout):
            timer.timeout = timeout
            return timer

        probe = object.__new__(CombatCheck)
        # CombatCheck.frame 是只读属性，用类属性遮住即可（test double 不取帧）。
        probe.__class__ = type("Probe", (CombatCheck,), {"frame": None})
        probe.target_enemy_time_out = 5
        probe.clock = SimpleNamespace(timer=clock_timer)
        probe.has_health_bar = lambda: False
        probe.is_boss = lambda: False
        probe.next_frame = Mock()
        probe.is_in_team = Mock(return_value=True)
        probe.middle_click = Mock()
        probe.on_target_enemy = Mock(return_value=True)
        self.assertIsNone(probe.target_enemy(wait=True, turn=True))
        probe.next_frame.assert_called_once()
        probe.on_target_enemy.assert_called_once()
        probe.is_in_team.assert_not_called()
        probe.middle_click.assert_not_called()
        self.assertEqual(timer.timeout, 7.5)

        probe.on_target_enemy = Mock(return_value=False)
        probe.combat_detect = Mock(return_value=True)
        probe.wait_until = lambda read, time_out=0.2: read()
        self.assertTrue(probe.target_enemy(wait=True, turn=False))
        probe.is_in_team.assert_called_once()


if __name__ == "__main__":
    unittest.main()
