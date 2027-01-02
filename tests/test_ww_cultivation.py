"""鸣潮（WW）· 培养目标领奖与连续挑战的离线回归测试。"""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import Mock, patch

from tests.vision_fixtures import load_frame

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / name) for name in ("ww/engine", "runtime")]

from gpcore.feature.Box import Box
from gpcore import TaskDisabledException, WaitFailedException
from src.char.Hiyuki import Hiyuki
from src.combat.CombatCheck import CombatCheck
from src.task.BaseCombatTask import CharRevivedException, NotInCombatException
from src.task.CultivationTask import ChallengeInterrupted, CultivationError, CultivationTask, MaterialGoal
from src.task.TacetTask import TacetTask


class Replay(CultivationTask):
    """只运行识别、库存核对和循环决策，所有游戏操作均由替身接管。"""

    width, height = 1920, 1080

    def __init__(self):
        self.goals = [
            MaterialGoal("挣开牢笼的鳞蜕", 7, 28, self.MATERIALS[0]),
            MaterialGoal("敬明日", 9, 26, self.WEEKLY_MATERIAL, 0),
        ]
        self._material_claims = 0
        self._in_combat = False
        self.challenge_phase = Mock(return_value="reward")
        self.reset_combat_state = Mock()
        self.log_warning = Mock()
        self.tr = lambda text: text
        for name in ("sleep", "next_frame", "click", "info_set", "info_incr", "log_info", "screenshot",
                     "close_item_detail", "enter_challenge", "restart_challenge", "leave_challenge",
                     "open_cultivation", "fight", "collect_optional_echo"):
            setattr(self, name, Mock())
        self.claim_reward = Mock(side_effect=[236, 176, 116])
        self.read_remaining_stamina = Mock(side_effect=[176, 116, 56])
        self.read_item_detail = lambda kinds: (self.goals[0].name, self.goals[0].owned + 5)
        self.ocr = Mock(return_value=reward_boxes())


def reward_boxes():
    # 实际结算图中的文字右沿。第八格只有部分图标，无可见数量。
    texts = ("x450", "x180", "x10000", "x3", "x5", "x3", "x10")
    rights = (469, 637, 805, 974, 1139, 1310, 1479)
    return [Box(right - len(text) * 17, 600, len(text) * 17, 25, name=text)
            for text, right in zip(texts, rights)]


class LoginAndEntryTests(unittest.TestCase):
    def test_cultivation_material_entry_requires_confirmed_team(self):
        for destination in ("team", "detail", "map", None):
            with self.subTest(destination=destination):
                task = Replay()
                task.teleport_timeout = 30
                task.read_target_row = Mock(return_value=SimpleNamespace(y=0.6, weekly_left=1))
                task.ocr.return_value = [Box(1660, 620, 120, 35, name="直接挑战")]
                task.wait_until = Mock(return_value=(destination, Mock()))
                task.wait_feature = Mock(return_value=True)
                task.click_team_challenge = Mock()
                task.wait_in_team_and_world = Mock()
                if destination in ("team", "detail"):
                    material = task.WEEKLY_MATERIAL if destination == "detail" else task.MATERIALS[0]
                    CultivationTask.enter_challenge(task, material)
                    task.click_team_challenge.assert_called_once()
                    task.wait_in_team_and_world.assert_called_once()
                else:
                    with self.assertRaises(CultivationError):
                        CultivationTask.enter_challenge(task, task.MATERIALS[0])
                    task.click_team_challenge.assert_not_called()

    def test_retry_only_remote_config_failure_and_bound_attempts(self):
        task = Replay()
        retry = Box(1226, 653, 60, 32, name="重试")
        failure = Box(634, 480, 645, 40, name="获取远程配置失败，请检查网络连接")
        self.assertFalse(task._retry_remote_config([retry]))
        for _ in range(2):
            self.assertTrue(task._retry_remote_config([failure, retry]))
        from gpcore import CannotFindException
        with self.assertRaises(CannotFindException):
            task._retry_remote_config([failure, retry])
        self.assertEqual(task.click.call_count, 2)
        self.assertTrue(all(call.args[0] is retry for call in task.click.call_args_list))

    def test_ignored_click_only_retries_named_row(self):
        task = Replay()
        other = Box(1674, 266, 110, 38, name="直接挑战")
        name = Box(882, 879, 230, 36, name="无法地带无音区")
        first = Box(1676, 885, 110, 36, name="直接挑战")
        second = Box(1676, 881, 110, 36, name="直接挑战")
        task.ocr.side_effect = [[other, name, first], [other, name, second]]
        task.wait_until = Mock(side_effect=[None, ("team", None)])
        task.is_cultivation_page = Mock(return_value=True)
        task.enter_echo_row("tacet", name.name)
        task.open_cultivation.assert_not_called()
        self.assertEqual([call.args[0] for call in task.click.call_args_list], [first, second])

    def test_changed_target_and_map_never_get_second_click(self):
        for result in (None, ("map", None)):
            task = Replay()
            task.find_echo_row = Mock(side_effect=[
                SimpleNamespace(name=key, button=Mock()) for key in ("甲无音区", "乙无音区")
            ])
            task.wait_until = Mock(return_value=result)
            task.is_cultivation_page = Mock(return_value=True)
            with self.assertRaises(CultivationError):
                task.enter_echo_row("tacet", "甲无音区")
            task.click.assert_called_once()


class TacetEntryReuseTests(unittest.TestCase):
    def make_task(self):
        task = Mock(width=1920, height=1080, game_lang="zh_CN", sleep=Mock(), config={})
        task.stamina_once = 60
        task.info_incr = Mock()
        task.log_info = Mock()
        task.tr = lambda text: text
        return task

    def test_entry_page_open_skips_first_open_entry_only(self):
        for entry_page_open, expected_first in ((True, False), (False, True)):
            with self.subTest(entry_page_open=entry_page_open):
                task = self.make_task()
                events = []
                open_entry = Mock(side_effect=lambda: events.append("open"))
                task.get_stamina.side_effect = lambda: (
                    events.append("stamina") or ((120, 0, 120) if events.count("stamina") == 1 else (0, 0, 0))
                )
                task.clear_tacet_and_reach_reward.side_effect = CharRevivedException()
                task.not_enough_stamina = Mock()
                self.assertEqual(TacetTask.farm_tacet(
                    task, config={}, open_entry=open_entry, enter_tacet=Mock(),
                    entry_page_open=entry_page_open), 0)
                if expected_first:
                    self.assertEqual(events[:2], ["open", "stamina"])
                else:
                    self.assertEqual(events[:2], ["stamina", "open"])
                # 阵亡恢复后的重进仍会重新调用 open_entry 核对波片。
                self.assertEqual(events, ["open", "stamina", "open", "stamina"]
                                 if expected_first else ["stamina", "open", "stamina"])
                self.assertEqual(open_entry.call_count, 2 if expected_first else 1)
                task.not_enough_stamina.assert_called_once()

    def test_entry_page_open_reopens_when_stamina_unreadable(self):
        task = self.make_task()
        events = []
        open_entry = Mock(side_effect=lambda: events.append("open"))
        task.get_stamina.side_effect = [(-1, -1, -1), (120, 0, 120)]
        task.use_stamina = Mock(return_value=(False, 60))
        spent = TacetTask.farm_tacet(
            task, config={}, open_entry=open_entry, enter_tacet=Mock(), entry_page_open=True)
        self.assertEqual(spent, 60)
        self.assertEqual(events, ["open"])
        self.assertEqual(task.get_stamina.call_count, 2)

    def test_cultivation_passes_open_row_page_to_tacet(self):
        task = Replay()
        task.find_echo_row = Mock(return_value=SimpleNamespace(name="无法地带无音区", button=Mock()))
        task.ensure_main = Mock()
        tacet = Mock(config={"Which Tacet Suppression to Farm": 1})
        tacet.farm_tacet.return_value = 120
        task.get_task_by_class = Mock(return_value=tacet)
        self.assertEqual(CultivationTask.farm_tacet_row(task, daily=True), 120)
        task.find_echo_row.assert_called_once_with("tacet")
        task.open_cultivation.assert_not_called()
        self.assertTrue(tacet.farm_tacet.call_args.kwargs["entry_page_open"])
        self.assertEqual(tacet.farm_tacet.call_args.kwargs["open_entry"], task.open_cultivation)
        task.info_incr.assert_called_with("used stamina", 120)


class HiyukiTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock(use_liberation=True, in_liberation=False, skip_combat_check=False)
        self.task.get_liberation_key.return_value = "r"
        self.char = Hiyuki(self.task, 0)
        self.char.liberation_available = Mock(return_value=True)

    def test_long_animation_waits_for_party(self):
        self.task.in_team.side_effect = [(True,), (True,), (False,), (False,)]

        def restore(condition, time_out, settle_time):
            self.assertTrue(self.task.in_liberation)
            self.assertGreater(time_out, 3)
            self.assertGreater(settle_time, 0)
            return True

        self.task.wait_until.side_effect = restore
        self.assertTrue(self.char.hold_liberation())
        self.task.send_key_up.assert_called_once_with("r")
        self.assertFalse(self.task.in_liberation)
        self.assertGreater(self.char.last_liberation, 0)

    def test_stop_always_releases_key(self):
        self.task.in_team.return_value = (True,)
        self.task.sleep.side_effect = TaskDisabledException()
        with self.assertRaises(TaskDisabledException):
            self.char.hold_liberation()
        self.task.send_key_up.assert_called_once_with("r")
        self.assertFalse(self.task.in_liberation)

    def test_unconfirmed_animation_does_not_count_as_success(self):
        self.task.in_team.return_value = (True,)
        self.task.get_cd.return_value = 6
        self.task.wait_until.return_value = None
        self.char.liberation_available.side_effect = [True, False]
        self.assertFalse(self.char.hold_liberation())
        self.assertEqual(self.char.last_liberation, -1)
        self.task.add_freeze_duration.assert_not_called()


class CultivationTests(unittest.TestCase):
    def test_long_row_and_three_claims(self):
        task = Replay()
        task.farm(236)
        self.assertEqual(task.click.call_count, 3)
        self.assertAlmostEqual(task.click.call_args.args[0] * task.width, 1076, delta=3)
        self.assertEqual(task.restart_challenge.call_count, 2)
        self.assertEqual(task.claim_reward.call_count, 3)
        self.assertEqual(task._material_claims, 3)
        self.assertEqual(task.goals[0].owned, 22)
        self.assertEqual(task.goals[1].owned, 9)
        task.enter_challenge.assert_called_once_with(task.MATERIALS[0])

    def test_lost_lock_on_second_run_keeps_first_claim(self):
        task = Replay()
        task.challenge_phase.side_effect = ["reward", "reward", "combat", "combat",
                                            "reward", "reward", "reward", "reward"]
        task.farm(236)
        self.assertEqual(task.fight.call_count, 4)
        self.assertEqual(task.collect_optional_echo.call_count, 3)
        self.assertEqual(task.enter_challenge.call_count, 1)
        self.assertEqual(task.restart_challenge.call_count, 2)
        self.assertEqual(task.claim_reward.call_count, 3)
        self.assertEqual(task._material_claims, 3)

    def test_missing_chest_rechecks_prompt_and_never_submits_twice(self):
        for prompt in ([True], [False, True]):
            task = Mock(COST=60)
            task.has_claim_stamina.side_effect = [False, False, True] if len(prompt) == 2 else [False, True]
            task.find_f_with_claim_text.side_effect = prompt
            task.walk_to_treasure.side_effect = WaitFailedException()
            task.read_current_stamina.return_value = 124
            self.assertEqual(CultivationTask.claim_reward(task), 124)
            self.assertEqual(task.walk_to_treasure.call_count, len(prompt)-1)
            task.pick_f.assert_called_once_with(handle_claim=False)
            task.confirm_single_claim.assert_called_once()

    def test_reward_retry_recenters_only_when_no_target_visible(self):
        for visible in (False, True):
            task = Replay()
            task.claim_reward.side_effect = [ChallengeInterrupted("未找到奖励箱"), 124]
            task.find_f_with_claim_text = Mock(return_value=False)
            task.find_treasure_icon = Mock(return_value=visible)
            task.center_camera = Mock()
            self.assertEqual(task.fight_and_claim(task.MATERIALS[0], 124), 124)
            self.assertEqual(task.center_camera.call_count, int(not visible))
            task.enter_challenge.assert_not_called()

    def test_tacet_timing_only_belongs_to_current_daily_farm(self):
        from src.task.DailyTask import DailyTask
        from src.task.TacetTask import TacetTask, tacet_phase

        task = Mock(step_results=[], _skip_steps=())
        previous = tacet_phase.get()
        DailyTask._run_step(task, "farm", "体力副本", lambda: TacetTask.clear_tacet_and_reach_reward(task))
        self.assertIs(tacet_phase.get(), previous)
        self.assertEqual([s["phase"] for s in task.step_results[0]["timings"]],
                         ["体力任务准备", "副本战斗", "接近并核对奖励"])

    def test_failed_farm_requires_world_before_daily_book(self):
        from src.task.DailyTask import DailyTask

        task = Mock(step_results=[], _skip_steps=())
        task.leave_realm_after_login.return_value = False
        task.in_team_and_world.return_value = True
        with self.assertRaisesRegex(RuntimeError, "未确认返回大世界"):
            DailyTask._run_step(task, "farm", "体力副本", Mock(side_effect=RuntimeError("没有奖励箱")))
        self.assertFalse(task.step_results[0]["safe"])

    def test_reengagement_and_missing_chest_before_claim(self):
        task = Replay()
        task.challenge_phase.side_effect = [None, "combat", "combat", None, None, "combat", "reward", "reward"]
        task.claim_reward.side_effect = [ChallengeInterrupted("没有宝箱"), 124]
        self.assertEqual(task.fight_and_claim(task.MATERIALS[0], 124), 124)
        self.assertEqual(task.fight.call_count, 3)
        task.restart_challenge.assert_not_called()
        task.enter_challenge.assert_not_called()

    def test_lost_lock_with_live_boss_does_not_wait_thirty_seconds(self):
        task = Replay()
        task._combat_deadline = 1
        task._in_combat = True
        task.challenge_phase.return_value = "combat"
        task.check_health_bar = Mock(return_value=True)
        with patch.object(CombatCheck, "target_enemy", return_value=False) as lock:
            self.assertTrue(task.target_enemy(time_out=30, check_health=True))
            self.assertEqual(lock.call_args.kwargs["time_out"], 1.5)
            task.challenge_phase.return_value = "reward"
            self.assertFalse(task.target_enemy(time_out=30, check_health=True))

    def test_echo_search_cannot_press_f_when_enemy_reappears(self):
        task = Replay()
        task.pick_echo = Mock(return_value=False)
        task.absorb_echo_text = Mock()
        task.send_key_up = Mock()
        task.yolo_find_echo = Mock()
        task._in_combat = True
        task.walk_until_f = Mock(return_value=True)
        CultivationTask.collect_optional_echo(task)
        task.pick_echo.assert_called_once()
        task.yolo_find_echo.assert_not_called()
        self.assertEqual(task.send_key_up.call_count, 4)

    def test_explicit_defeat_restarts_and_stops_at_limit(self):
        task = Replay()
        task.challenge_phase.return_value = "failed"
        with self.assertRaises(CultivationError):
            task.farm(124)
        self.assertEqual(task.restart_challenge.call_count, task.MAX_REENTRIES)
        task.claim_reward.assert_not_called()
        self.assertEqual(task._material_claims, 0)

    def test_failed_round_reenters_same_goal_only_with_unchanged_balance(self):
        for balance in (124, 64):
            task = Replay()
            task.make_sure_in_world = Mock()
            task.fight.side_effect = [NotInCombatException("战斗中断"), None]
            task.challenge_phase.side_effect = [None, "reward", "reward"]
            task.read_goals = lambda: [replace(g) for g in task.goals]
            task.read_current_stamina = lambda: balance
            task.claim_reward.side_effect = [124]
            if balance == 124:
                self.assertEqual(task.fight_and_claim(task.MATERIALS[0], 124), 124)
                task.enter_challenge.assert_called_once_with(task.MATERIALS[0])
            else:
                with self.assertRaises(CultivationError):
                    task.fight_and_claim(task.MATERIALS[0], 124)
                task.enter_challenge.assert_not_called()
                task.claim_reward.assert_not_called()

    def test_no_retry_after_uncertain_submission_or_manual_stop(self):
        for error in (WaitFailedException(), CultivationError("提交后超时"), TaskDisabledException()):
            task = Replay()
            task.claim_reward.side_effect = error
            with self.assertRaises(type(error)):
                task.farm(124)
            task.claim_reward.assert_called_once()
            task.restart_challenge.assert_not_called()

    def test_boss_still_alive_in_report(self):
        from garden_pilot.ocr import TextRecognizer
        reader = TextRecognizer()
        task = Replay()
        task.in_team = lambda: (True, 0, 3)
        for sample, phase in [("ww_reward", "reward"), ("ww_combat_a", "combat"), ("ww_combat_b", "combat")]:
            frame = load_frame(sample)
            task.ocr = lambda x, y, r, b: [
                Box(0, 0, 10, 10, name=text) for text in reader.texts(
                    frame[round(y*1080):round(b*1080), round(x*1920):round(r*1920)])]
            self.assertEqual(CultivationTask.challenge_phase(task), phase)

    def test_centered_row(self):
        task = Replay()
        boxes = reward_boxes()[:5]
        for i, box in enumerate(boxes):
            box.x = 960 + (i - 2) * 169 + 66 - box.width
        task.ocr.return_value = boxes
        x, count = task.read_reward_slot()
        self.assertEqual(count, 5)
        self.assertAlmostEqual(x * task.width, 1298, delta=2)

    def test_missing_middle_slot_rechecks_before_reentry(self):
        task = Replay()
        del task.ocr.return_value[2]
        task.read_goals = Mock(side_effect=lambda: [
            replace(task.goals[0], owned=task.goals[0].owned + 5), replace(task.goals[1])])
        task.farm(236)
        task.click.assert_not_called()
        task.restart_challenge.assert_not_called()
        self.assertEqual(task.enter_challenge.call_count, 3)
        self.assertEqual(task.claim_reward.call_count, 3)
        self.assertEqual(task.read_goals.call_count, 3)
        self.assertEqual(task.goals[0].owned, 22)

    def test_unconfirmed_or_contradictory_claim_stops(self):
        for remaining, gain in ((236, 5), (116, 5), (176, 0), (176, -1)):
            with self.subTest(remaining=remaining, gain=gain):
                task = Replay()
                task.ocr.return_value = []
                task.read_remaining_stamina = lambda: remaining
                task.read_goals = lambda: [replace(task.goals[0], owned=7 + gain), replace(task.goals[1])]
                with self.assertRaises(CultivationError):
                    task.farm(236)
                task.claim_reward.assert_called_once()
                task.restart_challenge.assert_not_called()
                self.assertEqual(task._material_claims, 0)

    def test_wrong_item_or_quantity_stops(self):
        for detail in (("敬明日", 12), ("挣开牢笼的鳞蜕", 10)):
            task = Replay()
            task.read_item_detail = lambda kinds: detail
            with self.assertRaises(CultivationError):
                task.farm(236)
            task.claim_reward.assert_called_once()
            task.restart_challenge.assert_not_called()

    def test_result_screen_ocr(self):
        from garden_pilot.ocr import TextRecognizer

        reader = TextRecognizer()
        frame = load_frame("ww_result")
        task = Replay()

        def recognize(x1, y1, x2, y2):
            left, top, right, bottom = [round(v * d) for v, d in zip(
                (x1, y1, x2, y2), (task.width, task.height) * 2)]
            return [Box(left + x, top + y, w, h, name=name)
                    for name, x, y, w, h in reader.detections(frame[top:bottom, left:right])]

        task.ocr = recognize
        self.assertTrue(task.result_buttons())
        self.assertEqual(CultivationTask.read_remaining_stamina(task), 176)
        x, count = task.read_stable(task.read_reward_slot, "第五格")
        self.assertEqual(count, 5)
        self.assertAlmostEqual(x * task.width, 1076, delta=3)


if __name__ == "__main__":
    unittest.main()
