"""鸣潮（WW）· 退本、信标传送与暗画面识别的离线回归。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

from tests.test_ww_cultivation import Replay, ROOT
from tests.vision_fixtures import load_frame
from gpcore import Box, TaskDisabledException
from gpcore.feature.FeatureSet import FeatureSet, read_feature_crops
from src.task.process_feature import process_feature


class LoginGuardTests(unittest.TestCase):
    def test_login_reconnect_and_open_world(self):
        from src.task.DailyTask import DailyTask, WWOneTimeTask
        for state in ("stuck", "reconnected", "open_world"):
            with self.subTest(state=state), patch.object(WWOneTimeTask, "run"):
                task = Mock(config={})
                task.leave_realm_after_login.side_effect = lambda: DailyTask.leave_realm_after_login(task)
                task.wait_until.side_effect = lambda check, **kwargs: check() or check()
                task.in_world.side_effect = {
                    "stuck": [False] * 3, "reconnected": [False, True], "open_world": [True],
                }[state]
                task.in_realm.return_value = True
                if state == "stuck":
                    with self.assertRaisesRegex(RuntimeError, "未确认退出副本"):
                        DailyTask.run(task)
                    task._run_step.assert_not_called()
                    task.run_additional_tasks.assert_not_called()
                    self.assertFalse(task.step_results[0]["safe"])
                else:
                    DailyTask.run(task)
                    self.assertEqual([c.args[0] for c in task._run_step.call_args_list],
                                     ["farm", "reward", "mail", "pass"])
                    self.assertEqual(task.esc_world_confirm.call_count, int(state == "reconnected"))


class Recovery(Replay):
    realm_entry_at_heal_point = False

    def __init__(self, screen):
        super().__init__()
        self.screen = screen
        self.wait_until = lambda check, **kw: check()
        self.close_revive_popup = Mock()
        self.send_key = Mock(side_effect=self.press)
        self.wait_click_feature = Mock(side_effect=self.exit_realm)
        self.find_one = Mock(side_effect=lambda *a, **kw: self.screen == 'popup')
        self.in_world = lambda: self.screen == 'world'
        self.in_team_and_world = lambda: self.screen in ('world', 'realm')
        self.box_of_screen = Mock()
        self.find_first_match_in_box = lambda *a: self.screen == 'map'
        self.near = Box(846, 515, 16, 28)
        self.far = Box(722, 119, 16, 28)
        self.find_feature = Mock(return_value=[self.far, self.near])
        self.wait_feature = Mock(return_value=Box(1309, 969, 82, 76))
        self.click_box = Mock(side_effect=lambda *a, **kw: setattr(self, 'screen', 'world'))
        self.ensure_main = Mock(side_effect=lambda **kw: setattr(self, 'screen', 'world'))
        self.openF2Book = Mock()

    def press(self, key, **kw):
        if key == 'm':
            self.screen = 'map'

    def exit_realm(self, *args, **kwargs):
        self.screen = 'world'
        return True


class RevivalTests(unittest.TestCase):
    def test_cultivation_rechecks_balance_after_death_before_reentry(self):
        for balance in (124, 64):
            task = Recovery('realm')
            task.reset_to_false = Mock(return_value=False)
            task.read_goals = Mock(return_value=task.goals)
            task.read_current_stamina = Mock(return_value=balance)
            task.challenge_phase.side_effect = [None, 'reward', 'reward']
            task.claim_reward.side_effect = [124]

            def fight():
                if task.fight.call_count == 1:
                    task.raise_not_in_combat('阵亡')

            task.fight.side_effect = fight
            if balance == 124:
                self.assertEqual(task.fight_and_claim(task.MATERIALS[0], 124), 124)
                task.enter_challenge.assert_called_once_with(task.MATERIALS[0])
                task.claim_reward.assert_called_once()
            else:
                with self.assertRaisesRegex(RuntimeError, '波片'):
                    task.fight_and_claim(task.MATERIALS[0], 124)
                task.enter_challenge.assert_not_called()
                task.claim_reward.assert_not_called()
            task.info_set.assert_any_call('Revive', 'Success')
            task.click_box.assert_called_once()

    def test_exit_before_map_and_reuse_open_map(self):
        for screen, keys in [('realm', ['esc', 'm']), ('world', ['m']), ('map', [])]:
            with self.subTest(screen=screen):
                task = Recovery(screen)
                self.assertTrue(task.revive_action())
                self.assertEqual([c.args[0] for c in task.send_key.call_args_list], keys)
                task.click.assert_called_once_with(task.near, after_sleep=1)
                task.click_box.assert_called_once_with(task.wait_feature.return_value, relative_x=1.5)
                task.openF2Book.assert_not_called()

    def test_only_confirmed_world_can_skip_second_teleport(self):
        task = Recovery('realm')
        task.realm_entry_at_heal_point = True
        task.wait_click_feature.side_effect = None  # 点击后仍在副本中
        with self.assertRaisesRegex(RuntimeError, '未确认返回大世界'):
            task.revive_action()
        task.send_key.assert_called_once_with('esc', after_sleep=1)
        task.openF2Book.assert_not_called()
        task.screen = 'world'
        self.assertTrue(task.revive_action())
        task.click.assert_not_called()

    def test_unclosed_popup_blocks_escape_and_map(self):
        task = Recovery('popup')
        with self.assertRaisesRegex(RuntimeError, '弹窗未关闭'):
            task.revive_action()
        task.send_key.assert_not_called()
        task.click.assert_not_called()

    def test_skip_unavailable_point_then_use_next(self):
        task = Recovery('map')
        task.wait_feature.side_effect = [None, task.wait_feature.return_value]
        self.assertTrue(task.revive_action())
        self.assertEqual(task.click.call_args_list, [
            call(task.near, after_sleep=1), call(0.06, 0.5, after_sleep=1), call(task.far, after_sleep=1)])
        task.click_box.assert_called_once()

    def test_no_fast_travel_button_falls_back_to_guide(self):
        task = Recovery('map')
        task.wait_feature.side_effect = [None, None, task.wait_feature.return_value]
        task.openF2Book.side_effect = lambda *a, **kw: setattr(task, 'screen', 'guide') or Mock()
        task.click_box.side_effect = lambda *a, **kw: setattr(
            task, 'screen', 'world' if task.screen == 'map' else 'guide')
        task.click.side_effect = lambda *a, **kw: setattr(task, 'screen', 'map') if a == (0.89, 0.92) else None
        task.get_revive_search_boss_name = Mock(return_value='无冠者')
        task.input_text = Mock()
        self.assertTrue(task.revive_action())
        task.openF2Book.assert_called_once()
        task.input_text.assert_called_once_with('无冠者')
        self.assertEqual(task.screen, 'world')

    def test_unconfirmed_arrival_and_manual_stop_never_repeat_travel(self):
        for error in (None, TaskDisabledException()):
            task = Recovery('map')
            task.click_box.side_effect = error
            with self.assertRaises(TaskDisabledException if error else RuntimeError):
                task.revive_action()
            task.click_box.assert_called_once()
            task.openF2Book.assert_not_called()


class ScreenTests(unittest.TestCase):
    def test_dim_world_and_realm_require_team_and_distinct_icons(self):
        folder = str(ROOT / 'garden_pilot/ww/engine/assets/templates')
        icons = ['world_earth_icon', 'illusive_realm_exit', 'map_way_point']
        crops, *_ = read_feature_crops(folder, 1920, 1080, target_category_name=icons)
        features = FeatureSet(False, None, .002, .002, .8, feature_processor=process_feature,
                              template_folder=folder)

        class Vision(Replay):
            executor = SimpleNamespace(feature_set=features, method=Replay)

            def out_of_ratio(self):
                return False

        task = Vision()
        task.in_team = Mock(return_value=(True, 0, 3))
        for name, icon in crops.items():
            with self.subTest(icon=name):
                frame = task.executor.frame = np.zeros((1080, 1920, 3), np.uint8)
                frame[icon.y:icon.y + icon.height, icon.x:icon.x + icon.width] = np.rint(icon.mat * (137 / 255))
                task.in_team.return_value = (True, 0, 3)
                self.assertEqual(task.in_world(), name == 'world_earth_icon')
                self.assertEqual(task.in_realm(), name == 'illusive_realm_exit')
                task.in_team.return_value = (False, -1, 1)
                self.assertFalse(task.in_world())
                self.assertFalse(task.in_realm())
                if name == 'map_way_point':
                    self.assertEqual(task._heal_screen(), 'map')
        task.executor.frame = load_frame('ww_result')
        self.assertIsNone(task._heal_screen())
