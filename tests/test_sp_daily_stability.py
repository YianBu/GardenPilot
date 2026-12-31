"""日常地产增长与成就按钮抖动的离线回归。"""
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.sp import engine_config

engine_config.prepare_paths()
from garden_pilot.sp.engine.estate import ESTATE, View
from garden_pilot.sp.engine.estate_run import EstateRun, INCOME, ESC, income_progress
from garden_pilot.sp.engine.daily_flow.modules import menu_rewards as menu
from garden_pilot.sp.engine.daily import Word


class EstateGrowthTests(unittest.TestCase):
    base = View(ESTATE, (3838, 204), (220, 0), (395290, 394492), True, stage=2, milestone_ready=False)

    def test_daily_income_once_then_wait_for_cooldown(self):
        flow = EstateRun(0, stop_uncertain=True, income_status_only=True)
        flow._send('地产', ESTATE, 0)
        flow.tick(flow.observe(View(), ['未确认 · 标题证据缺失']), 8)
        self.assertIsNone(flow.tick(self.base, 11))
        self.assertEqual(flow.tick(replace(self.base, amount=(3849, 204)), 14), INCOME)
        self.assertFalse(flow.diagnosis())
        flow.dispatched(INCOME, 15)
        self.assertIsNone(flow.tick(replace(self.base, amount=(3855, 204)), 16))
        paid = replace(self.base, amount=(0, 0), available=False, cooldown=600)
        self.assertIsNone(flow.tick(paid, 17))
        self.assertEqual(flow.tick(replace(paid, cooldown=599), 18), ESC)
        self.assertIsNone(flow.pending)

    def test_income_verification_starts_after_slow_preclick_read(self):
        flow = EstateRun(0, stop_uncertain=True, income_status_only=True)
        flow._send('地产', ESTATE, 0)
        self.assertIsNone(flow.tick(self.base, 1))
        self.assertEqual(flow.tick(replace(self.base, amount=(3851, 204)), 4.82), INCOME)
        # 发送前复读耗时 2.73 秒，第二帧冷却距点击仅 7.52 秒。
        flow.dispatched(INCOME, 7.55)
        self.assertIsNone(flow.tick(flow.observe(View(), ['未确认 · 暗场或收益动画']), 8.65))
        paid = replace(self.base, amount=(0, 0), balance=(399174, 394696), available=False, cooldown=299)
        self.assertIsNone(flow.tick(paid, 12.46))
        self.assertEqual(flow.tick(replace(paid, amount=(3, 0), cooldown=295), 15.07), ESC)
        self.assertIsNone(flow.pending)
        self.assertTrue(flow.returning)

    def test_income_verification_still_expires_without_confirmation(self):
        flow = EstateRun(0, stop_uncertain=True, income_status_only=True)
        flow._send('地产', ESTATE, 0)
        flow.tick(self.base, 1)
        self.assertEqual(flow.tick(self.base, 2), INCOME)
        flow.dispatched(INCOME, 5, real_now=105)
        self.assertIsNone(flow.tick(View(), 14, real_now=114))
        self.assertFalse(flow.finished)
        self.assertIsNone(flow.tick(View(), 15, real_now=115))
        self.assertTrue(flow.finished)
        self.assertEqual(flow.pending, INCOME)

    def test_unsafe_changes_do_not_enable_action(self):
        for change in [dict(amount=(3837, 204)), dict(amount=(4000, 204)), dict(amount=(3839, 205)),
                       dict(stage=3), dict(rate=(221, 0)), dict(balance=(1, 2)), dict(milestone_ready=True),
                       dict(red=True), dict(available=False), dict(amount=(None, 204))]:
            self.assertFalse(income_progress(self.base, replace(self.base, **change), 3), change)
        for elapsed in (-1, 0, 11):
            self.assertFalse(income_progress(self.base, replace(self.base, amount=(3839, 204)), elapsed))

    def run_precheck(self, reads):
        from garden_pilot.sp.engine.daily_flow import estate_runner, reconnect
        from garden_pilot.sp.engine.daily_flow.actions import ActionGateway
        flow = EstateRun(0, stop_uncertain=True, income_status_only=True)
        flow._send('地产', ESTATE, 0)
        task, driver = Mock(), Mock(pending=None)
        driver.send.side_effect = lambda *_: setattr(flow, "finished", True)
        gateway = ActionGateway(task, Mock(spec=["assert_clear"]))
        button = Mock()
        button.name = INCOME
        button.center.return_value = (360, 109)
        frames = iter([self.base, self.base, *reads])
        clock = [0.]
        def read():
            clock[0] += 1
            return next(frames), [button], []
        with patch.object(reconnect, "wall_time", side_effect=lambda: clock[0]):
            result = estate_runner.run_estate_cycle(task, flow, driver, read, gateway=gateway,
                                                    lease=Mock(spec=["assert_valid"]), live=True, scope="测试")
        return result, driver

    def test_recheck_income_with_original_baseline_before_one_dispatch(self):
        jump = replace(self.base, amount=(3853, 204))
        result, driver = self.run_precheck([jump, jump, jump, jump])
        self.assertFalse(result.error)
        driver.send.assert_called_once()
        self.assertEqual(result.mutating_actions, 1)
        partial = replace(self.base, balance=(None, 394492))
        _, driver = self.run_precheck([partial, self.base])
        driver.send.assert_called_once()

    def test_recheck_never_clicks_on_conflicts_or_persistent_gaps(self):
        for frames in ([replace(self.base, stage=3)], [replace(self.base, balance=(1, 2))],
                       [replace(self.base, amount=(3837, 204))], [replace(self.base, available=False)],
                       [View()], [replace(self.base, amount=(None, 204))] * 4):
            result, driver = self.run_precheck(frames)
            driver.send.assert_not_called()
            self.assertIn("未点击", result.error)


class MenuTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.frame[970:1008, 1660:1840] = 240
        self.total = Word('达成总数', .09, .9)

    def read(self, words, local=()):
        with patch.object(menu, '_achievement_words', return_value=words), patch.object(menu, '_words', return_value=local):
            return menu.read_achievement(self.frame, Mock(), Mock(return_value=True))

    def test_achievement_center_requires_matching_text(self):
        views = []
        for x in (1753, 1754, 1755):
            button = Word('全部领取', x/1920, 988/1080)
            views.append(self.read([self.total, button], [button]))
        self.assertEqual(views[0].target('achievement_claim').point, (1754, 988))
        self.assertEqual(len(set(views)), 1)
        for words in ([self.total], [self.total, button], [self.total, button, Word('购买', .5, .6)],
                      [self.total, Word('全部领取', .5, .5)], []):
            self.assertEqual(self.read(words).page, menu.Snapshot().page)

    def test_reputation_wider_crop_and_conflicting_levels(self):
        with patch.object(menu, '_words', side_effect=[[], [Word('43', .5, .5)]]):
            self.assertEqual(menu._selected_level(self.frame, Mock())[0], 43)
        with patch.object(menu, '_words', return_value=[Word('43', .5, .5), Word('44', .5, .4)]):
            self.assertIsNone(menu._selected_level(self.frame, Mock())[0])
