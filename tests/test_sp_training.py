"""白银之城历练回放，使用本地模板、脱敏样本和模拟输入"""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.sp import engine_config
from garden_pilot.sp.assets import ASSETS_DIR
from garden_pilot.sp.runtime import _daily_outcome
from tests.vision_fixtures import load_frame

engine_config.prepare_paths()
from gpcore.feature.FeatureSet import FeatureSet
from sp_engine.daily_flow.modules import combat, training_run as training
from sp_engine.daily_flow.modules import training_reward_search as search
from sp_engine.daily_flow.modules.training_vision import Scene


class TrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.features = FeatureSet(
            debug=False, coco_json=str(ASSETS_DIR / "__no_coco__.json"),
            default_horizontal_variance=.002, default_vertical_variance=.002, default_threshold=.8,
            template_folder=str(ASSETS_DIR / "templates"),
        )
        cls.features.check_size(np.zeros((1080, 1920, 3), np.uint8))

    def setUp(self):
        self.native = Mock(size=(1920, 1080), target=42, hwnd_window=SimpleNamespace(hwnd=42))
        self.lease = Mock(assert_valid=Mock())
        self.journal = Mock(assert_clear=Mock())
        self.info = {}
        self.task = SimpleNamespace(
            executor=SimpleNamespace(feature_set=self.features, method=self.native, check_enabled=Mock()),
            check_exit_policy=Mock(), info_set=self.info.__setitem__, sleep=Mock(), ocr=Mock(return_value=[]),
            config={training.ALLOW: True, training.RATE: training.AUTO, "总超时（秒）": 120,
                    combat.ATTACK: True, **dict.fromkeys(combat.OPTIONAL.values(), True)},
        )

    def board(self, *names):
        raw = np.full((1080, 1920, 3), 60, np.uint8)
        for key in names:
            name = "sp_auto_" + key
            self.assertTrue(self.features.feature_exists(name))
            feature = self.features.feature_dict[name]
            h, w = feature.mat.shape[:2]
            x, y = feature.x, feature.y
            raw[y:y+h, x:x+w] = feature.mat
        return raw

    def session(self, frames):
        self.task.next_frame = Mock(side_effect=frames)
        return training.open_session(self.task, self.native, self.lease, target=training.EXERCISE, settings=Mock())

    def test_single_counter_and_world_guards(self):
        fields = ("combat_objective_light", "combat_single_active")
        frame = self.board(*fields)
        self.assertEqual(combat._training_counter(frame, self.features), "active")
        self.assertFalse(combat.training_visible(frame, combat.frame_hit(frame, self.features), self.features))
        for counter in ("combat_single_done", "combat_single_done_alt"):
            done = self.board(fields[0], counter, "combat_clock", "combat_e_key", "combat_shift_key")
            hit = combat.frame_hit(done, self.features)
            self.assertFalse(combat.training_visible(done, hit, self.features))
            player = combat.Player(training_features=self.features)
            self.assertEqual(player.step(done, self.task, hit, 1.)["page"], "settlement")
        world = self.board("hud_h", "hud_alt")
        self.assertEqual(self.session([world]).sample(True).page, "reward_world")

    def test_defense_preempts_attack_and_releases_on_exit(self):
        base = ("combat_clock", "combat_objective_light", "combat_single_active",
                "combat_e_key", "combat_shift_key")
        attack = self.board(*base)
        parry = self.board(*base, *combat.PARRY_PARTS)
        dodge = self.board(*base, *combat.DODGE_PARTS)
        world = self.board("hud_h", "hud_alt")
        sequence = iter([attack]*2 + [parry]*3 + [attack]*4 + [dodge]*3 + [attack]*4 + [world]*2)
        events, time = [], [1.]
        hold = Mock()
        held = [False]

        def start(*args):
            if not held[0]:
                events.append("attack")
                held[0] = True
                return True
            return False

        def stop():
            if held[0]:
                events.append("release")
                held[0] = False

        def next_frame():
            raw = next(sequence)
            time[0] += 1.1 if raw is world else .06
            return raw.copy()

        self.task.next_frame = next_frame
        hold.start.side_effect, hold.stop.side_effect = start, stop
        with (patch("time.monotonic", side_effect=lambda: time[0]),
              patch.object(combat, "AttackHold", return_value=hold),
              patch.object(combat, "send_action", side_effect=lambda _, action, *a, **k: events.append(action))):
            result = combat.run_combat(self.task, self.native, self.lease, self.journal, training=True)
        self.assertIn("战后大世界", result)
        self.assertIn("首次普攻", self.info)
        self.assertEqual(events, ["attack", "release", "parry", "attack", "release", "dodge", "attack", "release"])

    def test_training_frames(self):
        for i, name in enumerate(("sp_parry", "sp_battle_a", "sp_battle_b"), start=7):
            frame = load_frame(name)
            player = combat.Player(training_features=self.features)
            state = player.step(frame, self.task, combat.frame_hit(frame, self.features), 1.)
            self.assertEqual(state["page"], "combat")
            self.assertEqual(state["parry"], i == 7)
            self.assertEqual(self.session([frame]).sample().page, "battle")
        session = self.session([load_frame("sp_marker"), load_frame("sp_edge")])
        center, edge = session.sample(True), session.sample(True)
        self.assertEqual((center.page, center.reward_marker), ("reward_walk", (783, 563)))
        self.assertEqual(edge.page, "reward_right_edge")
        self.assertIsNone(edge.reward_marker)

    def test_foreground_recovery_validates_binding_and_stop(self):
        from sp_engine import estate_live as live
        target = SimpleNamespace(hwnd=42)
        with (patch.object(live, "_selected", target),
              patch.object(live, "INTERRUPTIONS", SimpleNamespace(hard_stop=None, blocked_point=None)),
              patch.object(live.win32api, "GetAsyncKeyState", return_value=0) as held,
              patch.object(live.Window, "identify", return_value=target) as identify,
              patch.object(live.win32gui, "GetForegroundWindow", side_effect=[13, 42]),
              patch.object(live, "_request_focus") as activate):
            self.assertIsNone(live.recovery_probe()())
            activate.assert_called_once_with(42)
            identify.return_value = SimpleNamespace(hwnd=7)
            with self.assertRaises(RuntimeError):
                live.recovery_probe()()
            held.return_value = 0x8000
            with self.assertRaisesRegex(RuntimeError, "F10"):
                live.recovery_probe()()
            activate.assert_called_once_with(42)

    def test_lateral_marker_jump_recovers_without_blind_movement(self):
        frames = [Scene("enter", (1600, 960), 35, level=4)]*3 + [Scene("battle")]*2
        frames += [Scene("reward_walk", reward_marker=(783, 563), reward_distance=11)]*3
        frames += [Scene("reward_world")]
        frames += [Scene("reward_right_small", reward_marker=(1238, 203))]*4
        frames += [Scene("reward_prompt")]*3 + [Scene("single", (1100, 750), 35)]*3
        frames += [Scene("result", (690, 960))]*3 + [Scene("open_prompt")]*2
        self.native.training_turn.return_value = "turned"
        with patch.object(combat, "run_combat", return_value="战斗结束"):
            training.run_rounds(training.RunPolicy(0, 8, 480), self.task, self.native, self.lease, self.journal,
                                Mock(side_effect=frames), Mock(), target=training.EXERCISE)
        self.assertEqual(self.native.training_turn.call_count, 1)
        self.assertEqual(self.journal.confirm.call_count, 1)

    def run_reward_path(self, observe):
        """模拟一场战后的连续取帧，动作后按新位置复核，不发送实际输入。"""
        before = iter([Scene("enter", (1600, 960), 35, level=4)]*3 + [Scene("battle")]*2)
        after = iter([Scene("single", (1100, 750), 35)]*3 + [Scene("result", (690, 960))]*3
                     + [Scene("open_prompt")]*2)
        now = [0.]

        def sample(reward):
            now[0] += .06
            keys = [call.args[0][0] for call in self.native.activity_keys.call_args_list]
            if "f" in keys:
                return next(after)
            if not reward:
                return next(before)
            return observe(keys, self.native.training_turn.call_count)

        def sleep(seconds):
            now[0] += seconds

        self.task.sleep.side_effect = sleep
        with (patch.object(training, "monotonic", side_effect=lambda: now[0]),
              patch.object(combat, "run_combat", return_value="战斗结束")):
            training.execute(self.task, self.native, self.lease, self.journal, sample, Mock())
        self.journal.confirm.assert_called_once()
        return [call.args[0][0] for call in self.native.activity_keys.call_args_list]

    def test_reward_confirm_key_returns_after_world_marker(self):
        frames = iter([
            Scene("reward_world"),
            Scene("reward_walk", reward_marker=(980, 240), reward_distance=5),
            Scene("reward_walk", reward_marker=(980, 240), reward_distance=5),
            Scene("reward_walk", reward_marker=(980, 240), reward_distance=5),
        ])
        center = Scene("reward_walk", reward_marker=(980, 240), reward_distance=5)

        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=(780, 250), reward_distance=6)
            if "w" in keys:
                return Scene("reward_prompt")
            return next(frames, center)

        self.assertEqual(self.run_reward_path(observe), ["a", "w", "f"])

    def test_reward_confirm_key_rejects_world_after_horizontal_move(self):
        frames = iter([
            Scene("reward_world"),
            Scene("reward_walk", reward_marker=(980, 240), reward_distance=5),
            Scene("reward_walk", reward_marker=(980, 240), reward_distance=5),
        ])

        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=(780, 250), reward_distance=6)
            if "w" in keys:
                return Scene("reward_prompt")
            return next(frames, Scene("reward_world"))

        with self.assertRaisesRegex(RuntimeError, "未重获同一领奖标记"):
            self.run_reward_path(observe)
        self.native.activity_keys.assert_called_once()
        self.journal.begin.assert_not_called()

    def test_reward_confirm_key_rejects_changed_distance_after_horizontal_move(self):
        frames = iter([Scene("reward_world")])

        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=(780, 250), reward_distance=6)
            if "w" in keys:
                return Scene("reward_prompt")
            return next(frames, Scene("reward_walk", reward_marker=(980, 240), reward_distance=11))

        with self.assertRaisesRegex(RuntimeError, "未重获同一领奖标记"):
            self.run_reward_path(observe)
        self.native.activity_keys.assert_called_once()
        self.journal.begin.assert_not_called()

    def test_search_and_aim_recenters_do_not_exhaust_each_other(self):
        # 12:32 报告中先补找 12 次，再按指引转向 7 次，近点第 6 次回中时仍看得到标记。
        self.native.training_turn.side_effect = ["recentered", "turned"] * 25

        def observe(keys, calls):
            turns = calls // 2
            if turns < 12:
                return Scene("reward_world")
            if turns < 19:
                return Scene("reward_left_small", reward_marker=(640 + (turns-12)*20, 300))
            if not keys:
                return Scene("reward_walk", reward_marker=(850, 240), reward_distance=5)
            if keys == ["a"]:
                return Scene("reward_adjacent", reward_marker=(1226 - (turns-19)*25, 184))
            return Scene("reward_prompt")

        self.assertEqual(self.run_reward_path(observe), ["a", "w", "f"])
        self.assertEqual(self.native.training_turn.call_count, 50)

    def test_crossing_at_five_metres_does_not_reverse_strafe(self):
        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=(1050, 280), reward_distance=6)
            if keys == ["d"]:
                return Scene("reward_walk", reward_marker=(855, 230), reward_distance=5)
            return Scene("reward_prompt")

        self.assertEqual(self.run_reward_path(observe), ["d", "w", "f"])
        self.native.training_turn.assert_not_called()

    def test_near_adjacent_reacquires_after_single_prompt_then_turns(self):
        self.native.training_turn.return_value = "turned"
        after_prompt = None

        def observe(keys, calls):
            nonlocal after_prompt
            if not keys:
                return Scene("reward_walk", reward_marker=(850, 240), reward_distance=5)
            if calls:
                return Scene("reward_prompt")
            if keys == ["a"]:
                if after_prompt is None:
                    after_prompt = iter([Scene("reward_prompt"), Scene("reward_world")]
                                        + [Scene("reward_adjacent", reward_marker=(1243, 204))] * 100)
                return next(after_prompt, Scene("reward_adjacent", reward_marker=(1243, 204)))
            return Scene("reward_world")

        self.assertEqual(self.run_reward_path(observe), ["a", "f"])
        self.native.training_turn.assert_called_once()
        self.assertEqual(self.native.training_turn.call_args.args[0], "right_small")
        self.assertEqual(self.native.training_turn.call_args.kwargs["divisor"], 2)

    def assert_near_adjacent_rejected(self, frames, *, anchor=(850, 240), anchor_distance=5):
        self.setUp()
        self.native.training_turn.return_value = "turned"
        remaining = iter(frames)

        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=anchor, reward_distance=anchor_distance)
            self.assertEqual(calls, 0, "反例不应发出转向")
            return next(remaining, Scene("reward_world"))

        with self.assertRaisesRegex(RuntimeError, "未重获同一领奖标记"):
            self.run_reward_path(observe)
        self.native.training_turn.assert_not_called()
        self.native.activity_keys.assert_called_once()
        self.journal.begin.assert_not_called()

    def test_near_adjacent_rejects_lost_jump_reverse_or_short_frames(self):
        adjacent = Scene("reward_adjacent", reward_marker=(1243, 204))
        cases = {
            "无单帧提示": [Scene("reward_world")] + [adjacent] * 100,
            "仅一帧提示": [Scene("reward_prompt")] + [Scene("reward_world")] * 100,
            "丢失标记": [Scene("reward_prompt"), Scene("reward_world"), adjacent, adjacent]
                        + [Scene("reward_world")] * 100,
            "距离跳变": [Scene("reward_prompt"), Scene("reward_world")]
                        + [Scene("reward_adjacent", reward_marker=(1243, 204), reward_distance=9)] * 100,
            "坐标跳变": [Scene("reward_prompt"), Scene("reward_world")]
                        + [Scene("reward_adjacent", reward_marker=(1243, 204)),
                           Scene("reward_adjacent", reward_marker=(1243, 250))] * 50,
        }
        for name, frames in cases.items():
            with self.subTest(name):
                self.assert_near_adjacent_rejected(frames)
        with self.subTest("反方向未跨中心"):
            self.assert_near_adjacent_rejected(
                [Scene("reward_prompt"), Scene("reward_world")]
                + [Scene("reward_adjacent", reward_marker=(700, 204))] * 100,
                anchor=(895, 240))

    def test_search_retries_still_bounded(self):
        budget = search.SearchBudget()
        for _ in range(search.RECOVER_CAP - 1):
            budget.before_turn(Scene("reward_world"))
            budget.after_turn("edge_retry")
        marker = Scene("reward_left_small", reward_marker=(720, 275))
        for outcome in ("edge_retry", "recentered", "turned"):
            budget.before_turn(marker)
            budget.after_turn(outcome, aimed=True)
        self.assertIsNone(budget.exhausted())
        self.assertEqual((budget.aimed, budget.aim_retries), (1, 0))
        budget.before_turn(Scene("reward_world"))
        budget.after_turn("recentered")
        self.assertIn("边缘重试", budget.exhausted())
        self.assertEqual(budget.turns, 0)

    def test_stuck_aim_stops_without_walking_or_claiming(self):
        self.native.training_turn.side_effect = ["edge_retry", "recentered", "edge_retry"]
        with self.assertRaisesRegex(RuntimeError, "未能转动视角"):
            self.run_reward_path(lambda keys, calls: Scene("reward_right_small", reward_marker=(1200, 300)))
        self.assertEqual(self.native.training_turn.call_count, search.AIM_RETRY_CAP)
        self.native.activity_keys.assert_not_called()
        self.journal.begin.assert_not_called()

    def test_one_prompt_then_lost_marker_does_not_claim(self):
        prompts = iter([Scene("reward_prompt")])

        def observe(keys, calls):
            if not keys:
                return Scene("reward_walk", reward_marker=(960, 230), reward_distance=4)
            return next(prompts, Scene("reward_world"))

        with self.assertRaisesRegex(RuntimeError, "未重获同一领奖标记"):
            self.run_reward_path(observe)
        self.native.activity_keys.assert_called_once()
        self.assertEqual(self.native.activity_keys.call_args.args[0], ("w",))
        self.journal.begin.assert_not_called()

    def test_two_rounds_only_one_claim_per_round(self):
        frames = []
        for power, rate in ((95, "double"), (36, "single")):
            frames += [Scene("enter", (1600, 960), power, level=4)]*3 + [Scene("battle")]*2
            frames += [Scene("reward_walk", reward_marker=(783, 563), reward_distance=16)]*3
            frames += [Scene("reward_prompt")]*3 + [Scene(rate, (1100, 750), power)]*3
            frames += [Scene("result", (690, 960), double_badge=rate == "double")]*3
            frames += [Scene("open_prompt")]*2
        receipt = training.TrainingReceipt()
        with patch.object(combat, "run_combat", return_value="战斗结束"):
            training.run_rounds(training.RunPolicy(0, 8, 480), self.task, self.native, self.lease, self.journal,
                                Mock(side_effect=frames), Mock(), target=training.EXERCISE, receipt=receipt)
        self.assertEqual([r.energy_before for r in receipt.rounds], [95, 36])
        self.assertTrue(all(r.verified and r.exited for r in receipt.rounds))
        self.assertEqual(self.journal.confirm.call_count, 2)
        self.assertEqual([call.args[0] for call in self.native.click_client.call_args_list],
                         ["training_enter", "training_confirm", "training_result"]*2)

    def test_retry_result_ocr(self):
        from garden_pilot.ocr import TextRecognizer
        from gpcore.feature.Box import Box

        victory = Scene("result", (708, 988), double_badge=True, retry_point=(1214, 989), retry_label_cost=30)
        reader = TextRecognizer()
        self.task.ocr = lambda frame, **kw: [Box(x, y, w, h, name=text)
                                             for text, x, y, w, h in reader.detections(frame)]
        self.assertEqual(self.session([load_frame("sp_retry")]).sample(True), victory)

    def test_auto_repeat_on_result_with_single_left(self):
        victory = Scene("result", (708, 988), double_badge=True, retry_point=(1214, 989), retry_label_cost=30)
        frames = [Scene("enter", (1600, 960), 95, level=4)]*3 + [Scene("battle")]*2
        frames += [Scene("reward_prompt")]*3 + [Scene("double", (1100, 750), 95)]*3 + [victory]*3
        frames += [Scene("battle")]*4 + [Scene("reward_prompt")]*3 + [Scene("single", (1100, 750), 35)]*3
        frames += [Scene("result", (708, 988), retry_point=(1214, 989), retry_label_cost=30)]*3
        frames += [Scene("world")]*2
        receipt = training.TrainingReceipt()
        with patch.object(combat, "run_combat", return_value="战斗结束"):
            training.run_rounds(training.RunPolicy(0, 8, 480), self.task, self.native, self.lease, self.journal,
                                Mock(side_effect=frames), Mock(), target=training.EXERCISE, receipt=receipt)
        self.assertTrue(receipt.restarted)
        self.assertEqual([r.energy_before for r in receipt.rounds], [95, 35])
        self.assertEqual([call.args[0] for call in self.native.click_client.call_args_list],
                         ["training_enter", "training_confirm", "training_retry", "training_confirm", "training_result"])

    def test_task_failure_keeps_reason(self):
        info = {"执行状态": "not_returned", "任务结果": "未确认返回",
                "结果 · 历练": "失败，未找到奖励", "结果 · 邮件": "已完成"}
        result = _daily_outcome(dict(ok=True, info=info))
        self.assertFalse(result["ok"])
        self.assertIn("未找到奖励", result["error"])
        self.assertIn("未确认返回", result["error"])
        self.assertNotIn("邮件", result["error"])


class GoalAndCoffeeTests(unittest.TestCase):
    """按培养目标选副本（无稳定剂）与咖啡领奖重读，离线桩与替身。"""

    @classmethod
    def setUpClass(cls):
        from sp_engine.daily_flow.modules import daily_training, training_goal, coffee_reward
        from sp_engine.daily_flow.contracts import ModuleStatus

        cls.daily_training = daily_training
        cls.training_goal = training_goal
        cls.coffee_reward = coffee_reward
        cls.ModuleStatus = ModuleStatus

    def make_training(self, goal=True, target="实战锻炼", category="日常筹备"):
        from garden_pilot.sp import engine_config

        engine_config.prepare_paths()
        journal = SimpleNamespace(assert_clear=Mock(), has_pending=Mock(return_value=False),
                                  begin=Mock(return_value="tok"), confirm=Mock(),
                                  mark_uncertain=Mock())
        gateway = SimpleNamespace(journal=journal, expired=lambda: False)
        native = Mock(hwnd_window=SimpleNamespace(visible_monitors=[]), size=(1920, 1080))
        task = SimpleNamespace(
            config={training.ALLOW: True, training.RATE: training.AUTO, "总超时（秒）": 120,
                    combat.ATTACK: True, **dict.fromkeys(combat.OPTIONAL.values(), True),
                    training.TARGET: category, category: target,
                    self.training_goal.GOAL: goal, self.training_goal.ONLY: False},
            executor=SimpleNamespace(interaction=SimpleNamespace(foreground_input=lambda: native)),
            check_exit_policy=Mock(), info_set=Mock(), _daily_simple_confirmed=True,
            sleep=Mock(), next_frame=Mock(), ocr=Mock(return_value=[]), check_enabled=Mock(),
        )
        lease = Mock(assert_valid=Mock())
        return self.daily_training.DailyTraining(target), task, native, lease, gateway

    def mark_round(self, dt):
        r = dt.receipt
        r.entered = r.submitted = r.verified = r.exited = True
        r.planned_runs = 1

    def test_goal_chooses_and_runs_with_chosen_guard(self):
        dt, task, native, lease, gateway = self.make_training()
        seen = {}

        def fake_run(task_, native_, lease_, journal_, **kw):
            seen.update(kw)
            seen["chosen"] = kw["chosen"]()
            self.mark_round(dt)
            return "战斗结束"

        active = {"target": dt.target, "goal": False}
        with patch.object(self.training_goal, "choose", return_value="纯化实验") as choose, \
                patch.object(training, "run_training", side_effect=fake_run):
            message = dt._run_by_goal(task, native, lease, gateway.journal, active)
        self.assertEqual(message, "战斗结束")
        choose.assert_called_once()
        self.assertEqual(seen["target"], "纯化实验")
        self.assertEqual(seen["chosen"], "纯化实验")
        self.assertTrue(seen["direct_only"] and seen["receipt"] is dt.receipt)
        self.assertEqual(active, {"target": "纯化实验", "goal": True})
        self.assertEqual(dt.title, "历练 · 纯化实验")

    def test_goal_falls_back_to_selected_target_when_no_goal(self):
        dt, task, native, lease, gateway = self.make_training()
        calls = []

        def fake_run(task_, native_, lease_, journal_, **kw):
            calls.append((kw.get("target"), kw.get("chosen")))
            self.mark_round(dt)
            return "战斗结束"

        with patch.object(self.training_goal, "choose",
                          side_effect=self.training_goal.NoGoal("没有可打的副本")), \
                patch.object(training, "run_training", side_effect=fake_run), \
                patch.object(self.daily_training, "_back_in_world", return_value=True):
            result = dt.run(task, lease, gateway, keep_menu=False)
        self.assertEqual(result.status, self.ModuleStatus.COMPLETED)
        self.assertEqual(calls, [("实战锻炼", None)])
        task.info_set.assert_any_call("培养目标", "没有可打的副本，改打所选分类与副本")
        self.assertEqual(dt.title, "历练 · 实战锻炼")

    def test_goal_skips_unavailable_target_and_tries_next(self):
        dt, task, native, lease, gateway = self.make_training()
        calls = []

        def fake_run(task_, native_, lease_, journal_, **kw):
            calls.append(kw["target"])
            if len(calls) == 1:
                raise training.TargetUnavailable("没有副本直达按钮")
            self.mark_round(dt)
            return "战斗结束"

        picks = []

        def fake_choose(*args):
            picks.append(list(args[-1]))
            return ("资金筹集", "纯化实验")[len(picks) - 1]

        active = {"target": dt.target, "goal": False}
        with patch.object(self.training_goal, "choose", side_effect=fake_choose), \
                patch.object(self.training_goal, "leave", return_value=True) as leave, \
                patch.object(training, "run_training", side_effect=fake_run):
            message = dt._run_by_goal(task, native, lease, gateway.journal, active)
        self.assertEqual(message, "战斗结束")
        self.assertEqual(calls, ["资金筹集", "纯化实验"])
        self.assertEqual(picks, [[], ["资金筹集"]])
        leave.assert_called_once()
        self.assertEqual(active["target"], "纯化实验")

    def test_goal_requires_authorization_and_config_still_open(self):
        dt, task, native, lease, gateway = self.make_training()
        with patch.object(self.training_goal, "choose", side_effect=self.training_goal.NoGoal("无")), \
                patch.object(self.training_goal, "leave") as leave:
            active = {"target": dt.target, "goal": False}
            self.assertIsNone(dt._run_by_goal(task, native, lease, gateway.journal, active))
            leave.assert_not_called()
        task.config[self.training_goal.GOAL] = False
        with self.assertRaisesRegex(RuntimeError, "按培养目标选副本"):
            dt._goal_settings(task)

    def test_coffee_claim_rereads_missing_item_then_confirms(self):
        cr = self.coffee_reward
        scope = SimpleNamespace(assert_clear=Mock(), begin=Mock(return_value="t"),
                                confirm=Mock(), mark_uncertain=Mock())
        journal = SimpleNamespace(coffee_reward=lambda: scope)
        sequence = [None, None] + \
            [cr.Reward("ready", 80, cr.COST, (1300, 990), 0)] * 3 + \
            [cr.Reward("paid", 60, 0, None, cr.AMOUNT)] * 2
        reads = iter(sequence)
        why_log = []

        def read(why=None):
            if why is not None:
                why_log.append(why)
            value = next(reads)
            if value is None and why is not None:
                why.append("结算页标题或按钮")
            return value

        task = SimpleNamespace(config={"领取次数": "自动（剩余行程≥单笔消耗）"},
                               sleep=Mock(), info_set=Mock())
        native = Mock()
        lease = SimpleNamespace(assert_valid=Mock())
        with patch.object(cr, "verified", side_effect=lambda before, after: after.state == "paid"):
            cost = cr.claim_once(task, native, lease, journal, read, Mock(), cr.COST)
        self.assertEqual(cost, cr.COST)
        # 2 次未读到结算页 + 3 次连续确认（首读与两次 .12 秒后复核）。
        self.assertEqual(len(why_log), 5)
        self.assertEqual(why_log[0], ["结算页标题或按钮"])
        native.click_client.assert_called_once()
        scope.confirm.assert_called_once()
        self.assertTrue(any(call.args[0] == "领奖前复核" for call in task.info_set.call_args_list))

    def test_coffee_insufficient_energy_stops_without_rereads(self):
        cr = self.coffee_reward
        scope = SimpleNamespace(assert_clear=Mock(), begin=Mock(return_value="t"),
                                confirm=Mock())
        journal = SimpleNamespace(coffee_reward=lambda: scope)
        calls = []

        def read(why=None):
            calls.append(why)
            return cr.Reward("insufficient", 15, 0, None, 0)

        task = SimpleNamespace(config={"领取次数": "自动（剩余行程≥单笔消耗）"},
                               sleep=Mock(), info_set=Mock())
        native = Mock()
        with patch.object(cr, "verified") as verified:
            cost = cr.claim_once(task, native, SimpleNamespace(assert_valid=Mock()),
                                 journal, read, Mock(), cr.COST)
        self.assertEqual(cost, 0)
        self.assertEqual(len(calls), 1)
        native.click_client.assert_not_called()
        scope.begin.assert_not_called()
        verified.assert_not_called()

    def test_coffee_read_reward_marks_insufficient_and_reasons(self):
        cr = self.coffee_reward
        from sp_engine.daily_flow.modules import coffee_reward as mod

        # 直接验证 read_reward 的 why 追加与 insufficient 语义（桩掉布局与文字识别）。
        claim = (1298, 990)
        layout = ("two", claim, None, None)
        reward_ready = cr.Reward

        def fake_read(frame, task, x1, y1, x2, y2):
            # 各段文字按调用区域识别；金额/按钮等全部命中，仅顶部行程按传入值返回。
            box = (x1, y1, x2, y2)
            if box == (1735, 29, 1843, 91):
                return [f"{energy}/300"]
            return {
                (1190, 900, 1384, 953): ("消耗:", "20"),
                (1228, 958, 1346, 1012): ("领取奖励",),
                (895, 574, 1026, 657): ("1/1", "耗费空闲行程"),
                (895, 705, 1034, 768): (str(cr.AMOUNT),),
                (820, 150, 1130, 316): ("营业完成", "经营评分"),
            }.get(box, ())

        class Frame:
            shape = (1080, 1920, 3)

            def __getitem__(self, key):
                # 价格小块：构造非红色（B 通道不高）的数组。
                class Block:
                    shape = (27, 30, 3)

                    def __getitem__(self, idx):
                        import numpy as np

                        return np.zeros((27, 30, 3), dtype=np.uint8)

                return Block()

        with patch.object(mod, "_layout", return_value=layout), \
                patch.object(mod, "_read", side_effect=fake_read):
            energy = 15
            why = []
            self.assertEqual(mod.read_reward(Frame(), Mock(), Mock(), why=why).state, "insufficient")
            self.assertIn("空闲行程不足 20", why)
            energy = 80
            why = []
            ready = mod.read_reward(Frame(), Mock(), Mock(), why=why)
            self.assertEqual((ready.state, ready.energy, ready.cost), ("ready", 80, 20))
            self.assertEqual(why, [])
            # 未读到奖励数量时写入原因。
            energy = 80

            def missing_amount(frame, task, x1, y1, x2, y2):
                if (x1, y1, x2, y2) == (895, 705, 1034, 768):
                    return ()
                return fake_read(frame, task, x1, y1, x2, y2)

            with patch.object(mod, "_read", side_effect=missing_amount):
                why = []
                self.assertIsNone(mod.read_reward(Frame(), Mock(), Mock(), why=why))
                self.assertIn("奖励数量", why)
