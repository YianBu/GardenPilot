"""白银之城：领奖走位丢标容错与诊断、门牌两行读数、运行失败不再弹窗（离线回归）。"""

from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.sp import engine_config

engine_config.prepare_paths()

from garden_pilot.sp.engine.daily_flow.modules import training_run  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules import training_targets  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules import training_reward_walk as reward_walk  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.training_reward_vision import observe_reward_marker  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.training_reward_search import SearchBudget  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.training_reward_walk import RewardWalkLost  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.training_vision import Scene  # noqa: E402


def _walk(distance=13, marker=(960, 220), page="reward_walk"):
    return Scene(page, reward_marker=marker, reward_distance=distance)


class _World:
    """按虚拟时钟出画面的假世界：sample 推进 0.34 秒，sleep / 按键按真实时长推进。"""

    def __init__(self, script):
        self.t = 0.
        self.script = script
        self.notes = []
        self.calls = []
        self.holding = False
        self.captures_while_held = 0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0., seconds)

    def guard(self):
        pass

    def sample(self, reward=True):
        self.captures_while_held += self.holding
        self.t += 0.34
        return self.script(self.t)

    def activity_keys(self, keys, seconds, guard=None, release_when=None, **kwargs):
        self.calls.append((tuple(keys), round(seconds, 3)))
        end = self.t + seconds
        if release_when is None:
            self.t = end
            return
        self.holding = True
        try:
            while self.t < end:
                if release_when():
                    return
                self.t += min(.05, max(0., end - self.t))
        finally:
            self.holding = False

    def view_turn(self, units, check=None, *, down=0):
        self.calls.append(("pitch", down) if down else ("turn", units))
        self.t += .05

    def task(self):
        return SimpleNamespace(info_set=lambda key, value: self.notes.append((key, value)), sleep=self.sleep)

    def notes_for(self, key):
        return [value for name, value in self.notes if name == key]

    def run(self, measure_turn=None):
        return reward_walk.walk_reward(
            self.task(), self, self.sample, self.guard, measure_turn, SearchBudget(), self.now, None)


class RewardWalkToleranceTests(unittest.TestCase):
    def test_single_frame_distance_flicker_and_page_flip_do_not_stop_walk(self):
        pages = []

        def script(t):
            if t < 1.8:
                view = _walk(13)
            elif t < 2.4:  # 强光下单帧把 13 米读成 5 米
                view = _walk(5)
            elif t < 3.4:
                view = _walk(13)
            elif t < 4.2:  # 同一画内标记在 reward_walk / reward_adjacent 之间切换
                view = _walk(13, page="reward_adjacent")
            elif t < 5.6:
                view = _walk(13)
            else:
                view = Scene("reward_prompt")
            pages.append(view.page)
            return view

        world = _World(script)
        result = world.run()
        self.assertEqual(result.page, "reward_prompt")
        diagnosis = "\n".join(world.notes_for("历练领奖诊断"))
        self.assertIn("里程读数 13→5 米跳变", diagnosis)
        self.assertIn("reward_adjacent", pages)
        self.assertNotIn("未重获同一领奖标记", diagnosis)
        self.assertNotIn("越过宝箱", diagnosis)
        self.assertTrue(any(keys == ("w",) for keys, _ in world.calls))

    def test_missing_marker_sidesteps_and_recovers_instead_of_stopping_at_five_seconds(self):
        def script(t):
            if t < 1.0:
                return _walk(13)
            if t < 6.5:  # 标记和里程都读不出来（强光/特效），超过旧的 5 秒上限
                return Scene("reward_world")
            if t < 9.0:
                return _walk(13)
            return Scene("reward_prompt")

        world = _World(script)
        result = world.run()
        self.assertEqual(result.page, "reward_prompt")
        diagnosis = world.notes_for("历练领奖诊断")
        self.assertTrue(any("小幅横移找回" in text for text in diagnosis), diagnosis)
        self.assertFalse(any("未重获同一领奖标记" in text for text in diagnosis), diagnosis)
        sidesteps = [call for call in world.calls if call[0] in (("a",), ("d",)) and call[1] == 0.12]
        self.assertTrue(sidesteps)

    def test_permanent_loss_keeps_diagnosis_and_stops_after_recovery_budget(self):
        def script(t):
            return _walk(13) if t < 0.8 else Scene("reward_world")

        world = _World(script)
        with self.assertRaisesRegex(reward_walk.RewardWalkLost, "近点横移或前进未确认领奖：未重获同一领奖标记") as caught:
            world.run()
        self.assertIsInstance(caught.exception, RuntimeError)
        diagnosis = world.notes_for("历练领奖诊断")
        self.assertEqual(sum("小幅横移找回" in text for text in diagnosis), reward_walk.RECOVER_CAP)
        self.assertTrue(any("未重获同一领奖标记，停止" in text for text in diagnosis), diagnosis)
        sidesteps = [keys for keys, seconds in world.calls if keys in (("a",), ("d",)) and seconds == 0.12]
        self.assertEqual(len(sidesteps), sum(abs(step) for step in reward_walk.RECOVER_STEPS))
        self.assertGreaterEqual(world.t, reward_walk.LOST_STOP)

    def test_diagnosis_is_throttled_while_waiting(self):
        world = _World(lambda t: Scene("reward_world"))
        with self.assertRaises(reward_walk.RewardWalkLost):
            world.run()
        diagnosis = world.notes_for("历练领奖诊断")
        self.assertLessEqual(len(diagnosis), 40)
        self.assertGreater(len(diagnosis), 2)

    def test_missing_distance_breaks_the_next_frame_confirmation(self):
        readings = iter(map(_walk, (13, 13, 5, None, 5, 13, 13)))
        world = _World(lambda t: next(readings, Scene('reward_prompt')))
        original = reward_walk.RewardWalker.decide

        def observe(walker, sight, walking=False):
            self.assertNotEqual(sight.metres, 5)
            return original(walker, sight, walking)

        with patch.object(reward_walk.RewardWalker, 'decide', observe):
            self.assertEqual(world.run().page, 'reward_prompt')

    def test_unknown_scene_does_not_authorize_recovery_steps(self):
        world = _World(lambda t: Scene())
        with self.assertRaises(RewardWalkLost):
            world.run()
        self.assertEqual(world.calls, [])

    def test_nearly_centered_chest_starts_walking_without_a_calibration_turn(self):
        world = _World(lambda t: _walk(10, (852, 304)) if t < 2.0 else Scene('reward_prompt'))
        measure = Mock()
        self.assertEqual(world.run(measure).page, 'reward_prompt')
        self.assertTrue(world.calls)
        self.assertTrue(all(keys == ('w',) for keys, _ in world.calls), world.calls)
        measure.assert_not_called()

    def test_initial_edge_turn_can_find_chest_without_a_separate_calibration(self):
        def script(t):
            if not world.calls:
                return Scene('reward_left_edge', reward_edge=(316, 374))
            return _walk(10, (852, 304)) if t < 2.6 else Scene('reward_prompt')

        world = _World(script)
        measure = Mock()
        turn_rate = reward_walk.turn_rate
        with patch.object(turn_rate, 'TURN', turn_rate.TurnRate()):
            self.assertEqual(world.run(measure).page, 'reward_prompt')
        turns = [units for keys, units in world.calls if keys == 'turn']
        self.assertEqual(len(turns), 1, world.calls)
        self.assertLess(turns[0], 0)
        self.assertGreaterEqual(abs(turns[0]), 1500)
        self.assertLessEqual(abs(turns[0]), reward_walk.AIM_PROBE)
        measure.assert_not_called()

    def test_verified_turns_follow_a_far_marker_that_first_moves_outward(self):
        # 11:03 的前三个画内位置逐渐远离中心，但摄像机确实在向同侧转。
        positions = ((562, 234), (380, 320), (359, 335), (854, 268))
        picture = np.zeros((1080, 1920, 3), dtype=np.uint8)

        def script(t):
            if any(keys == ('w',) for keys, _ in world.calls):
                return Scene('reward_prompt')
            turns = sum(keys == 'turn' for keys, _ in world.calls)
            return replace(_walk(None, positions[min(turns, 3)]), picture=picture)

        world = _World(script)
        turn_rate = reward_walk.turn_rate
        measure = Mock()

        def actual(*frames):
            units = next(units for key, units in reversed(world.calls) if key == 'turn')
            return units*turn_rate.START

        with (patch.object(turn_rate, 'TURN', turn_rate.TurnRate()),
              patch.object(turn_rate, 'turned', side_effect=actual)):
            self.assertEqual(world.run(measure).page, 'reward_prompt')
        self.assertEqual(sum(keys == 'turn' for keys, _ in world.calls), 3)
        measure.assert_not_called()

    def test_near_steps_release_before_ocr_and_reframe_an_upper_marker(self):
        def script(t):
            steps = sum(keys == ('w',) for keys, _ in world.calls)
            if not steps:
                return _walk(8, (944, 276))
            if not any(keys == 'pitch' for keys, _ in world.calls):
                return _walk(None, (948, 178))
            return _walk(3, (944, 252)) if steps == 1 else Scene('reward_prompt')

        world = _World(script)
        self.assertEqual(world.run().page, 'reward_prompt')
        self.assertEqual([keys for keys, _ in world.calls], [('w',), 'pitch', ('w',)])
        self.assertTrue(all(seconds <= reward_walk.NEAR_STEP for keys, seconds in world.calls if keys == ('w',)))
        self.assertLess(world.calls[1][1], 0)
        self.assertEqual(world.captures_while_held, 0)

    def test_pinned_upper_marker_never_authorizes_forward_steps(self):
        world = _World(lambda t: _walk(None, (948, 178)))
        with self.assertRaisesRegex(RewardWalkLost, '宝箱标记仍贴近上缘'):
            world.run()
        self.assertEqual([keys for keys, _ in world.calls], ['pitch']*reward_walk.PITCH_TRIES)


class RewardReceiptVisionTests(unittest.TestCase):
    def test_two_aligned_soft_badges_confirm_a_double_result(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        strong = {'training_done': (960, 244), 'training_exit': (706, 994), 'training_got': (958, 289)}
        badges = {575: (626, 438), 723: (774, 438)}

        def hit(name, x, y, right, bottom, score=.90):
            if name == 'training_double' and y == 410 and score <= .77:
                return badges.get(x)
            return strong.get(name)

        def read():
            return training_run.recognize(frame, Mock(), hit, True, '狼王的狩猎')

        self.assertTrue(read().double_badge)
        for second in (None, (774, 450), (793, 438)):
            with self.subTest(second=second), patch.dict(badges, {723: second}):
                result = read()
                self.assertEqual(result.page, 'result')
                self.assertFalse(result.double_badge)

    def test_retry_price_needs_independent_digits_when_icon_reads_as_dot(self):
        frame = np.full((1080, 1920, 3), 255, dtype=np.uint8)
        for digits, expected in ((('30',), ((1214, 989), 30)), (('80',), (None, None))):
            with patch.object(training_run, 'read_region_words', side_effect=[('再来一次',), ('消耗:.30',), digits]):
                self.assertEqual(training_run._retry_cta(frame, Mock()), expected)


class WeakRewardHUDTests(unittest.TestCase):
    def test_confirmed_edge_takes_priority_over_an_upper_center_icon(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        def hit(name, x, y, right, bottom, score):
            if name in ('hud_h', 'hud_alt'):
                return x+1, y+1
            if x == 155 and name in ('training_reward_side', 'training_mark'):
                return 310, 382
            if x == 780 and name in ('training_mark', 'training_mark_close'):
                return 948, 178
            return None

        view = observe_reward_marker(frame, hit)
        self.assertEqual(view.page, 'reward_left_edge')
        self.assertEqual(view.reward_edge, (310, 382))
        self.assertIsNone(view.reward_marker)

    def test_center_marker_with_two_weak_hud_anchors_can_use_close_approach(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        matches = {
            ('hud_h', .70): (330, 54), ('hud_alt', .75): (1844, 106),
            ('training_mark', .79): (862, 220), ('training_mark_close', .75): (860, 220),
        }

        def edge_hit(name, *box_and_score):
            return matches.get((name, box_and_score[-1]))

        view = observe_reward_marker(frame, Mock(return_value=None), edge_hit)
        self.assertEqual(view.page, 'reward_walk')
        self.assertEqual(view.reward_marker, (862, 220))
        self.assertTrue(view.reward_recovered)
        for missing in (('hud_alt', .75), ('training_mark_close', .75)):
            with self.subTest(missing=missing), patch.dict(matches, {missing: None}):
                self.assertIsNone(observe_reward_marker(frame, Mock(return_value=None), edge_hit).reward_marker)


class RewardWalkFallbackTests(unittest.TestCase):
    def test_lost_walk_falls_back_to_fresh_reward_guidance(self):
        notes = []
        task = SimpleNamespace(info_set=lambda key, value: notes.append((key, value)))
        checks = []
        sample = Mock(return_value=Scene("reward_walk", reward_marker=(960, 220), reward_distance=13))
        view = training_run.reward_walk_fallback(
            task, RewardWalkLost("近点横移或前进未确认领奖：未重获同一领奖标记"), sample,
            lambda: checks.append(True))
        self.assertEqual(view.page, "reward_walk")
        self.assertEqual(view.reward_marker, (960, 220))
        sample.assert_called_once_with(True)
        self.assertEqual(checks, [True])
        message = dict(notes)["历练领奖回退"]
        self.assertIn("未重获同一领奖标记", message)
        self.assertIn("改用近点对齐流程", message)

    def test_fallback_skips_when_fresh_view_is_not_reward_guidance(self):
        notes = []
        task = SimpleNamespace(info_set=lambda key, value: notes.append((key, value)))
        sample = Mock(return_value=Scene("world"))
        self.assertIsNone(training_run.reward_walk_fallback(task, RewardWalkLost("x"), sample, lambda: None))
        self.assertIn("历练领奖回退", dict(notes))

    def test_fallback_accepts_post_battle_world_for_bounded_search(self):
        scene = Scene('reward_world')
        fresh = training_run.reward_walk_fallback(
            Mock(), RewardWalkLost('丢标'), Mock(return_value=scene), Mock())
        self.assertIs(fresh, scene)


class GateLabelTests(unittest.TestCase):
    def test_focused_crop_requires_both_target_prefixes_and_alignment(self):
        title = SimpleNamespace(text='狼王的料', x=795/1920, y=92/1080)
        group = SimpleNamespace(text='行装整额', x=795/1920, y=122/1080)

        def read(task, frame, box):
            return [title, group] if box == (685, 53, 916, 150) else []

        with (patch.object(training_targets, '_close_wolf_gate', return_value=857),
              patch.object(training_targets, '_read', side_effect=read)):
            task = Mock()
            self.assertTrue(training_targets._gate_label(None, task, '狼王的狩猎'))
            with patch.object(title, 'text', '乱党的骚动'):
                self.assertFalse(training_targets._gate_label(None, task, '狼王的狩猎'))
            with patch.object(group, 'y', 148/1080):
                self.assertFalse(training_targets._gate_label(None, task, '狼王的狩猎'))

    def test_empty_second_crop_does_not_override_visible_wrong_label(self):
        wrong = SimpleNamespace(text='其他副本')

        def read(task, frame, box):
            return [wrong] if box == (641, 0, 1056, 110) else []

        with (patch.object(training_targets, '_close_wolf_gate', return_value=857),
              patch.object(training_targets, '_read', side_effect=read)):
            self.assertFalse(training_targets._gate_label(None, Mock(), '狼王的狩猎', follow_gate=True))

    def test_clipped_top_gate_label_rereads_taller_region(self):
        from garden_pilot.sp.engine.daily_flow.modules import training_targets as targets
        from types import SimpleNamespace as NS

        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        blue = (245, 210, 170)
        frame[190:230, 670:832] = frame[565:590, 680:832] = blue
        frame[220:580, 810:832] = frame[120:580, 748:760] = blue
        right = targets._close_wolf_gate(frame)
        self.assertIsNotNone(right)
        title = NS(text="狼王的狩猎", x=(right-64)/1920, y=93/1080)
        group = NS(text="行装整顿", x=(right-66)/1920, y=121/1080)
        seen = []

        def read(task, image, box):
            seen.append(box)
            if box[1] != 0:
                return []
            # 模拟 01-02 08:47 实机：只读 (641, 0, 1056, 110) 时第二行被截掉，只剩标题一行。
            return [title] if box[3] <= 110 else [title, group]

        task = Mock()
        hit = lambda name, *args: name == "hud_h"
        with patch.object(targets, "_read", side_effect=read):
            view = targets.recognize(frame, task, hit, "狼王的狩猎")
        self.assertEqual(view.page, "gate_walk")
        self.assertIn((641, 0, 1056, 110), seen)
        self.assertIn((641, 0, 1056, 150), seen)


class NoFailurePopupTests(unittest.TestCase):
    def test_run_failure_is_logged_without_popup(self):
        import garden_pilot.window_execution as execution
        from garden_pilot.window_execution import ExecutionWindowMixin

        logs, schedule, status = [], [], []
        window = SimpleNamespace(
            auto_mode=False, _auto_sequence_active=False,
            set_status=lambda text, board=None: status.append(text),
            append_log=lambda message, board=None: logs.append(message),
            _append_schedule_log=lambda message, central=True: schedule.append(message),
        )
        with patch("PySide6.QtWidgets.QMessageBox", side_effect=AssertionError("运行失败不应弹窗")):
            ExecutionWindowMixin.on_failed(window, "白银之城每日失败：很长很长的错误串")
        self.assertEqual(status, ["运行失败"])
        self.assertEqual(logs, ["失败：白银之城每日失败：很长很长的错误串"])
        self.assertEqual(schedule, ["失败：白银之城每日失败：很长很长的错误串"])
        self.assertFalse(hasattr(execution, "QMessageBox"))


if __name__ == "__main__":
    unittest.main()
