"""精力与空闲行程分母、自动领取和跨帧复核。"""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from garden_pilot.sp import engine_config

engine_config.prepare_paths()
from garden_pilot.sp.engine.daily_observation import Balance, parse_balance, Word
from garden_pilot.sp.engine.daily_flow import failure, reward_budget
from garden_pilot.sp.engine.daily_flow.modules import coffee_idle, coffee_reward as coffee, energy_refill
from garden_pilot.sp.engine.daily_flow.modules import training_vision, garden_weekly_review


class VariableBalanceTests(unittest.TestCase):
    def test_only_complete_ratios(self):
        for text in ('0/240', '327/360', '370/300', '14/300'):
            self.assertEqual(str(parse_balance(text)), text)
        for text in ('', '0/', '30', '30/0', '30/24', '30/3400', '40/301', '0/030', '40/300 20/240'):
            self.assertIsNone(parse_balance(text))

    def test_unstable_cap_cannot_verify_payment_or_exit(self):
        before = coffee.Reward('ready', 35, 360, 20, (1236, 990), 0, True)
        after = coffee.Reward('paid', 15, 360, 0, None, 20000)
        self.assertTrue(coffee.verified(before, after))
        self.assertFalse(coffee.verified(before, replace(after, cap=300)))
        self.assertFalse(coffee_idle._same_balance(Balance(15, 300), Balance(15, 360), True))
        self.assertTrue(coffee_idle._same_balance(Balance(15, 360), Balance(15, 360), False))
        self.assertEqual(reward_budget.AUTO_IDLE_MAX_CLAIMS, 75)

    def test_coffee_reading_and_exit_report(self):
        with patch.object(coffee, '_read', return_value=('15/360',)):
            self.assertEqual(coffee.balance(None, None), Balance(15, 360))
        with patch.object(coffee, '_read', return_value=('15/360', '15/240')):
            self.assertIsNone(coffee.balance(None, None))
        for cap in (300, 360):
            msg = f'已核验领取 0 次，消耗 0 点空闲行程；剩余 14/{cap} 不足本关单笔消耗 20，已停止，已点击「退出」'
            self.assertEqual(failure.coffee_result(msg).kind, failure.Kind.FINISHED)

    def test_no_refill_above_displayed_limit(self):
        self.assertEqual(energy_refill.bottles(Balance(200, 240), 60, 4, 0, 2), 0)
        self.assertEqual(energy_refill.bottles(Balance(200, 300), 60, 4, 0, 2), 1)
        self.assertEqual(energy_refill.bottles(Balance(200, 300), 60, 4, 0, 0), 0)

    def test_training_and_weekly_use_wide_reader(self):
        frame = Mock(shape=(1080, 1920, 3))
        with patch.object(training_vision, '_read', return_value=[Word('59/260+', .86, .06)]), \
                patch.object(garden_weekly_review, 'read_frame', return_value=frame):
            self.assertEqual(training_vision._entry_balance(None, frame), Balance(59, 260))
            self.assertEqual(garden_weekly_review._read_world_energy(None, None, None, None), 59)
        with patch.object(training_vision, '_read', return_value=[]):
            self.assertEqual(training_vision._entry_balance(None, frame), (None, None))
