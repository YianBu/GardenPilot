"""战斗、菜单和结算等待的离线时钟回放。"""
import sys
import unittest
import numpy as np
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / n) for n in ("ww/engine", "runtime")]
from gpcore.task.TaskExecutor import TaskExecutor
from gpcore.device.capture_methods import update as capture_update
from gpcore.feature.Box import Box
from src.task.BaseWWTask import BaseWWTask
from src.combat.CombatCheck import CombatCheck
from src.combat import CombatCheck as combat_module
from src.task.TacetTask import TacetTask
from src.task.CultivationTask import CultivationError, CultivationTask
from garden_pilot.dna.engine import daily, defence, hedge


class VisualTransitions(unittest.TestCase):
    def test_slow_first_frame_reopens_sdr_without_changing_exposure(self):
        config = {"capture_method": ["WGC", "WGC_HDR", "BitBlt_RenderFull"]}
        old, fresh, hwnd = object(), object(), object()
        with patch.object(capture_update, "get_win_graphics_capture", side_effect=[None, fresh]) as probe:
            result = capture_update.update_capture_method(config, old, hwnd, selected_method="WGC")
            self.assertIs(result, fresh)
            self.assertEqual([c.args[0] for c in probe.call_args_list], [old, None])
            self.assertFalse(any(c.kwargs.get("hdr") for c in probe.call_args_list))

    def test_explicit_hdr_still_uses_hdr(self):
        config = {"capture_method": ["WGC", "WGC_HDR"]}
        hwnd = object()
        with patch.object(capture_update, "get_win_graphics_capture") as probe:
            result = capture_update.update_capture_method(config, None, hwnd, selected_method="WGC_HDR")
            self.assertIs(result, probe.return_value)
            probe.assert_called_once_with(None, hwnd, None, hdr=True)

    def test_slow_sdr_retry_still_falls_back_to_bitblt(self):
        config = {"capture_method": ["WGC", "WGC_HDR", "BitBlt_RenderFull"]}
        with patch.object(capture_update, "get_win_graphics_capture", return_value=None) as probe, \
                patch.object(capture_update, "get_capture") as fallback, \
                patch.object(capture_update.bitblt, "render_full", False):
            result = capture_update.update_capture_method(config, None, object())
            self.assertIs(result, fallback.return_value)
            self.assertEqual(probe.call_count, 2)
            self.assertIs(fallback.call_args.args[1], capture_update.BitBltCaptureMethod)

    def setUp(self):
        self.elapsed = 0
        self.clock = NS(time=lambda: 100 + self.elapsed, monotonic=lambda: self.elapsed)
        self.task = Mock(width=1920, height=1080, game_lang="zh_CN", sleep=self.advance)
        executor = NS(reset_scene=Mock(), next_frame=Mock(), exit_event=NS(is_set=lambda: False),
                      wait_until_check_delay=.2, _wait_for_activity=lambda delay: self.advance(max(.001, delay)))
        self.task.wait_until = TaskExecutor.wait_condition.__get__(executor)
        self.executor = executor
        self.enterContext(patch("gpcore.task.TaskExecutor.time", self.clock))

    def advance(self, delay):
        self.elapsed += delay

    def test_capture_gap_breaks_streak_and_never_triggers_input(self):
        self.executor.next_frame.side_effect = [1, None, 2, 3, 4]
        condition, post = Mock(return_value=True), Mock()
        self.assertTrue(self.task.wait_until(condition, time_out=1, settle_time=.3, post_action=post))
        self.assertAlmostEqual(self.elapsed, .8)
        self.assertEqual(condition.call_count, 4)
        post.assert_not_called()
        self.assertAlmostEqual(self.executor.next_frame.call_args.kwargs["time_out"], .2)

    def test_timeout_and_stop_during_capture_never_act_on_late_frame(self):
        for stopped in (False, True):
            self.elapsed = 0
            def capture(time_out):
                self.assertAlmostEqual(time_out, .4)
                if stopped:
                    self.executor.exit_event.is_set = lambda: True
                else:
                    self.advance(.45)
                return object()
            self.executor.next_frame.side_effect = capture
            condition, post = Mock(), Mock()
            self.assertIsNone(self.task.wait_until(condition, time_out=.4, post_action=post))
            condition.assert_not_called()
            post.assert_not_called()

    def test_cultivation_cost_never_guesses_a_button(self):
        task = self.task
        task.in_team.return_value = (False,)
        task.COST = 60
        task.tr = str
        for cost, sign, expected in [
            ([60]*20, False, "right"), ([None]*20, True, "left"),
            ([None]*6 + [60]*14, False, "right"), ([60]+[None]*19, True, None),
            ([None]*20, False, None), ([60, 120], False, None)
        ]:
            with self.subTest(cost=cost[:2], sign=sign):
                self.elapsed = 0
                task.read_claim_cost.side_effect = cost
                task.find_one.return_value = sign
                task.click_dialog_left_button.reset_mock()
                task.click_dialog_right_button.reset_mock()
                if expected:
                    CultivationTask.confirm_single_claim(task)
                else:
                    with self.assertRaises(CultivationError):
                        CultivationTask.confirm_single_claim(task)
                self.assertEqual(task.click_dialog_left_button.call_count, int(expected == "left"))
                self.assertEqual(task.click_dialog_right_button.call_count, int(expected == "right"))
                if cost[0] == 60 and expected:
                    self.assertAlmostEqual(self.elapsed, .6)

    def test_conflicting_cost_in_one_frame_is_rejected(self):
        self.task.CLAIM_COST_PATTERN = CultivationTask.CLAIM_COST_PATTERN
        self.task.ocr.return_value = [NS(name=f"领取奖励需消耗{v}点结晶波片") for v in (60, 120)]
        with self.assertRaises(CultivationError):
            CultivationTask.read_claim_cost(self.task)

    def test_ww_retarget_stops_only_for_stable_tacet_reward(self):
        task = self.task
        self.enterContext(patch.object(combat_module, "time", self.clock))
        task._in_combat = True
        task.is_browser.return_value = False
        task.target_visible.return_value = False
        task.middle_click.return_value = False  # already on cooldown
        task.in_realm.return_value = True
        task.check_health_bar.return_value = False
        task.find_one.return_value = False
        task.retarget_end_marker = TacetTask.retarget_end_marker.__get__(task)
        icon = Box(920, 480, 30, 27)
        task.find_treasure_icon.return_value = icon

        def fresh():
            self.advance(.25)
            return object()

        task.next_frame.side_effect = fresh
        self.assertFalse(CombatCheck.target_enemy(task, time_out=4))
        self.assertAlmostEqual(self.elapsed, .5)
        task.middle_click.assert_called_once()
        task.send_key.assert_not_called()
        for attr, wrong in (("in_realm", False), ("check_health_bar", True), ("find_one", True),
                            ("is_browser", True), ("_in_combat", False)):
            self.elapsed = 0
            if attr == "_in_combat":
                task._in_combat = wrong
            else:
                getattr(task, attr).return_value = wrong
            self.assertFalse(CombatCheck.target_enemy(task, time_out=4))
            self.assertAlmostEqual(self.elapsed, 4)
            if attr != "_in_combat":
                getattr(task, attr).return_value = not wrong

    def test_ww_retarget_never_uses_stale_or_interrupted_marker_pair(self):
        task = self.task
        self.enterContext(patch.object(combat_module, "time", self.clock))
        task._in_combat = True
        task.is_browser.return_value = False
        task.middle_click.return_value = False
        a, b = Box(900, 490, 30, 27), Box(1100, 490, 30, 27)
        stale = object()
        for frames, markers in [([stale, stale], [a, a]), ([object(), None, object()], [a, a]),
                                ([object(), object()], [a, b]), ([object(), object()], [a, None])]:
            seq = iter(frames + [object()])
            def capture():
                self.advance(.25)
                return next(seq)
            task.next_frame.side_effect = capture
            task.target_visible.side_effect = [False] * (1 + sum(x is not None for x in frames)) + [True]
            task.retarget_end_marker.side_effect = markers
            self.assertTrue(CombatCheck.target_enemy(task, time_out=4))

    def test_ww_reward_prompt_must_settle_on_selected_row(self):
        task = self.task
        f = Box(1222, 548, 20, 20)
        task.find_f_with_text.return_value = f
        task.calculate_color_percentage.return_value = .75
        claim = Box(1333, 543, 94, 30, name="领取奖励")
        below = Box(1333, 600, 94, 30, name="领取奖励")
        other = Box(1333, 543, 94, 30, name="领取任务")
        task.ocr.side_effect = [[other, below], [other, below], [claim], [other], [claim], [claim]]
        self.assertIs(BaseWWTask.find_f_with_claim_text(task), f)
        self.assertEqual(task.ocr.call_count, 6)
        task.scroll_relative.assert_called_once()
        task.send_key.assert_not_called()
        for rows in ([other], [other, claim], [below], []):
            task.ocr.side_effect = None
            task.ocr.return_value = rows
            self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        task.ocr.reset_mock()
        task.calculate_color_percentage.return_value = .49
        self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        task.ocr.assert_not_called()

    def test_ww_reward_dim_capture_needs_clear_key_and_complete_selected_label(self):
        task = self.task
        key = Box(1222, 548, 20, 20, confidence=.95)
        task.find_f_with_text.return_value = key
        task.calculate_color_percentage.return_value = 0
        frame = np.full((1080, 1920, 3), 35, np.uint8)
        frame[:12] = 137
        frame[548:568, 1222:1242] = 131
        frame[550:566, 1228:1231] = 49
        task.frame = frame
        row = Box(1333, 543, 94, 30, name="领取奖励")
        task.ocr.return_value = [row]
        self.assertIs(BaseWWTask.find_f_with_claim_text(task), key)
        self.assertEqual(task.ocr.call_count, 2)
        for text in ("领取", "领取任务", "开启宝箱"):
            task.ocr.return_value = [Box(1333, 543, 94, 30, name=text)]
            self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        task.ocr.return_value = [Box(1333, 600, 94, 30, name="领取奖励")]
        self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        task.scroll_relative.assert_not_called()
        task.ocr.return_value = [row]
        frame[:12] = 255
        self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        frame[:12] = 137
        key.confidence = .81
        self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        key.confidence = .95
        frame[548:568, 1222:1242] = 131
        self.assertIsNone(BaseWWTask.find_f_with_claim_text(task))
        task.send_key.assert_not_called()

    def test_ww_reward_stop_before_ocr_and_release_on_interruption(self):
        task = self.task
        self.enterContext(patch("src.task.BaseWWTask.time", self.clock))
        task.width_of_screen.side_effect = lambda v: v * 1920
        task.height_of_screen.side_effect = lambda v: v * 1080
        task.find_treasure_icon.return_value = Box(950, 250, 20, 20)
        task.find_one.return_value = True
        task.do_walk_to_box = BaseWWTask.do_walk_to_box.__get__(task)
        task.walk_to_box = BaseWWTask.walk_to_box.__get__(task)
        task.find_f_with_claim_text = BaseWWTask.find_f_with_claim_text.__get__(task)
        task.wait_until = Mock(wraps=task.wait_until)
        self.executor.wait_until_settle_time = 0
        f = Box(1222, 548, 20, 20)
        task.find_f_with_text.side_effect = [None, None, f, f, f, f]
        task.calculate_color_percentage.return_value = .8

        def read_row(**kwargs):
            task.send_key_up.assert_called_once_with("w")
            task.mouse_up.assert_called_once_with(key="right")
            return [Box(1333, 543, 94, 30, name="领取奖励")]

        task.ocr.side_effect = read_row
        self.assertTrue(BaseWWTask.walk_to_treasure(task))
        self.assertEqual(task.ocr.call_count, 2)
        task.walk_until_f.assert_not_called()
        task.send_key.assert_not_called()
        task.reset_mock()
        task.next_frame.side_effect = [1, RuntimeError("stopped")]
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            task.do_walk_to_box(task.find_treasure_icon, end_condition=lambda: False)
        task.send_key_up.assert_called_once_with("w")
        task.mouse_up.assert_called_once_with(key="right")

    def test_ww_rechallenge_waits_for_one_stationary_button(self):
        task = self.task
        task.wait_rechallenge_button = BaseWWTask.wait_rechallenge_button.__get__(task)
        button = NS(name="重新挑战", center=lambda: (1228, 910))
        moving = NS(name=button.name, center=lambda: (1228, 870))
        for lead in ([], [[]]*12 + [[button], [], [button, button], [moving]]):
            self.elapsed = 0
            task.click.reset_mock()
            task.ocr.side_effect = lead + [[button]]*4
            TacetTask.rechallenge_tacet(task)
            task.click.assert_called_once_with(button, after_sleep=.2)
            self.assertGreaterEqual(self.elapsed, len(lead)*.2 + .4 - .001)
            if not lead:
                self.assertLess(self.elapsed, 2)
        task.click.reset_mock()
        task.ocr.side_effect = [[moving], [button]]*20
        with self.assertRaisesRegex(RuntimeError, "未确认"):
            TacetTask.rechallenge_tacet(task)
        task.click.assert_not_called()
        task.click_relative.assert_not_called()

    def test_ww_tacet_panel_flash_does_not_spend(self):
        from gpcore.task.exceptions import WaitFailedException
        task = self.task
        task.stamina_once = 60
        task.get_stamina.return_value = (120, 0, 120)
        task.has_claim_stamina.side_effect = [True, False]*20
        with self.assertRaises(WaitFailedException):
            TacetTask.farm_tacet(task, open_entry=Mock(), enter_tacet=Mock())
        task.use_stamina.assert_not_called()
        task.esc_cancel.assert_not_called()
        task.has_claim_stamina.side_effect = [False]*13 + [True]*3
        task.use_stamina.return_value = False, 60
        self.assertEqual(TacetTask.farm_tacet(task, open_entry=Mock(), enter_tacet=Mock()), 60)
        task.use_stamina.assert_called_once()

    def test_dna_menu_rejects_stale_and_inconsistent_frames(self):
        with patch.object(daily, "time", self.clock):
            for frames, expected in [([1, 2], .75), ([1]*6, 1.5), ([1, 2, 3], 1.5)]:
                self.elapsed = 0
                task = NS(sleep=self.advance, next_frame=Mock(side_effect=frames))
                ready = Mock(side_effect=["menu", "menu"] if expected < 1 else ["menu", "mode", None])
                daily.DnaDailyEntryTask._wait_transition(task, 1.5, ready)
                self.assertAlmostEqual(self.elapsed, expected)

    def test_dna_switch_uses_independent_frames_and_propagates_stop(self):
        cls = daily.DnaDailyEntryTask
        label = NS(y=540, height=20)
        task = NS(width=1600, height=900, sleep=Mock(), next_frame=Mock(), find_auto_rounds=Mock())
        frame = np.full((900, 1600, 3), 70, np.uint8)
        self.assertIsNone(cls._auto_rounds_switch_on(task, label, frame))
        frame[538:562, 1470:1500] = 235
        self.assertFalse(cls._auto_rounds_switch_on(task, label, frame))
        task.find_auto_rounds.return_value = False, label
        task.next_frame.return_value = frame
        self.assertEqual(cls._stable_auto_rounds(task), (None, None))
        task.next_frame.side_effect = [frame, None, frame.copy(), frame.copy()]
        self.assertEqual(cls._stable_auto_rounds(task), (False, label))
        from gpcore import TaskDisabledException
        task.next_frame.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            cls._stable_auto_rounds(task)

    def test_dna_switch_advances_only_after_two_off_frames_and_guards_reclicks(self):
        from garden_pilot.dna.engine import auto_rounds

        self.enterContext(patch.object(auto_rounds, "time", self.clock))
        task = self.task
        task.width, task.height = 1600, 900
        task.next_frame.side_effect = object
        task._stable_auto_rounds = auto_rounds.AutoRoundsMixin._stable_auto_rounds.__get__(task)
        label = NS(x=950, y=540, width=100, height=20)
        clicks = []
        task.click_box_random.side_effect = lambda *args, **kwargs: clicks.append(self.elapsed)
        for states, count in [([False, False], 1), ([True]*4 + [False, False], 1),
                              ([True]*8 + [False, False], 2), ([False, None]*6, 1)]:
            self.elapsed = 0
            clicks.clear()
            task.find_auto_rounds.side_effect = [(s, label) for s in [True, True] + states]
            self.assertEqual(auto_rounds.AutoRoundsMixin.ensure_auto_rounds_off(task), states[-1] is False)
            self.assertEqual(len(clicks), count)
            if count == 2:
                self.assertGreaterEqual(clicks[1] - clicks[0], 1.49)
            if len(states) == 2:
                self.assertAlmostEqual(self.elapsed - clicks[0], .5)

    def test_dna_confirm_mode_requires_a_fresh_unique_target_and_disabled_switch(self):
        task = self.task
        task.forced_mode = daily.MODE_HEDGE
        button = NS(name="确认选择")
        for off, state, mode, count, allowed in [
            (False, False, daily.MODE_HEDGE, 1, False), (True, None, daily.MODE_HEDGE, 1, False),
            (True, True, daily.MODE_HEDGE, 1, False), (True, False, daily.MODE_DEFENCE, 1, False),
            (True, False, daily.MODE_HEDGE, 2, False), (True, False, daily.MODE_HEDGE, 1, True)
        ]:
            task.ensure_auto_rounds_off.return_value = off
            task.find_auto_rounds.return_value = state, None
            task._mode_of_title.return_value = mode
            task.ocr.return_value = [button]*count
            if allowed:
                daily.DnaDailyEntryTask._confirm_mode(task, daily.MODE_HEDGE)
                task.click_box_random.assert_called_once_with(button, after_sleep=.6)
            else:
                with self.assertRaises(RuntimeError):
                    daily.DnaDailyEntryTask._confirm_mode(task, daily.MODE_HEDGE)
                task.click_box_random.assert_not_called()
            task.click_ui_coord.assert_not_called()

    def test_dna_hedge_waits_through_menu_and_false_start(self):
        task = self.task
        task.external_movement = hedge._default_movement
        task.in_team.return_value = True
        task.find_esc_menu.return_value = False
        task.ocr.side_effect = [True, False, True, True, True]
        hedge.AutoHedge.handle_mission_start(task)
        self.assertAlmostEqual(self.elapsed, .8)
        self.elapsed = 0
        task.find_esc_menu.return_value = True
        hedge.AutoHedge.handle_mission_start(task)
        self.assertGreaterEqual(self.elapsed, 2)
        self.assertEqual(task.ocr.call_count, 5)

    def test_dna_defence_rechecks_map_before_moving(self):
        task = self.task
        task.in_team.return_value = True
        task.find_esc_menu.return_value = False
        task.config = {"地图选择": ["斜走"]}
        task.detect_current_map.side_effect = ["斜走", None] + ["斜走"]*5
        task.detect_current_map_stable.return_value = "斜走"
        defence.Auto65ArtifactTask_Fast.walk_to_aim(task, delay=2)
        self.assertGreaterEqual(self.elapsed, .8)
        self.assertLess(self.elapsed, 2)
        task.detect_current_map_stable.assert_called_once()
        task.run_dungeon_action.assert_called_once_with("斜走")
        task.detect_current_map.side_effect = None
        task.detect_current_map.return_value = "斜走"
        task.detect_current_map_stable.return_value = None
        with self.assertRaises(defence.MapDetectionError):
            defence.Auto65ArtifactTask_Fast.walk_to_aim(task, delay=2)
        task.run_dungeon_action.assert_called_once()
