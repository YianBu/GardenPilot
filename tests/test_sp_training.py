"""白银之城：历练（全部消耗 / 培养目标）、咖啡自动领取与训练战斗的离线回归。"""

from types import SimpleNamespace
import inspect
import json
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.sp import engine_config
from garden_pilot.sp.assets import ASSETS_DIR
from garden_pilot.sp.runtime import _daily_outcome

engine_config.prepare_paths()
from gpcore.feature.FeatureSet import FeatureSet
from sp_engine.daily_flow import consumption_plan as consumption
from sp_engine.daily_flow import reward_budget
from sp_engine.daily_flow.contracts import ModuleStatus
from sp_engine.daily_flow.modules import combat, training_run as training
from sp_engine.daily_flow.modules import daily_training, training_goal, training_options
from sp_engine.daily_flow.modules import coffee_reward as coffee
from sp_engine.daily_flow.modules.training_vision import Scene


def _plan_config(plan, auto=True, allow=True, **extra):
    config = {
        training_options.AUTO: auto,
        training.ALLOW: allow,
        training.RATE: training.SINGLE,
        training.RUNS: 8,
        training.BUDGET: 480,
        training.RESERVE: 0,
        training.TARGET: "日常筹备",
        "日常筹备": "实战锻炼",
        consumption.TRAIN_MODE_KEY: consumption.MODE_ALL,
        consumption.TRAIN_ALL_PLAN_KEY: consumption.training_all_to_config(plan),
        consumption.TRAIN_COUNT_PLAN_KEY: "[]",
        "总超时（秒）": 120,
        combat.ATTACK: True,
        **dict.fromkeys(combat.OPTIONAL.values(), True),
    }
    config.update(extra)
    return config


class TrainingPlanTests(unittest.TestCase):
    def test_auto_charges_and_grouped_schedule(self):
        self.assertEqual(consumption.training_auto_charges(120), (60, 60))
        self.assertEqual(consumption.training_auto_charges(102), (60, 30))
        self.assertEqual(consumption.training_auto_charges(90), (60, 30))
        self.assertEqual(consumption.training_auto_charges(59), (30,))
        self.assertEqual(consumption.training_auto_charges(29), ())
        # 全部消耗：单副本时按自动倍率（≥60 双倍，余 30～59 单倍）。
        self.assertEqual(consumption.split_training_runs(("实战锻炼",), 170), (("实战锻炼", 5),))
        self.assertEqual(consumption.grouped_training_runs(("实战锻炼",), 170), ("实战锻炼",) * 3)
        self.assertEqual(json.loads(consumption.training_all_to_config(("实战锻炼",))),
                         [{"target": "实战锻炼"}])

    def test_entry_energy_tolerance(self):
        ok = training._entry_energy_ok
        self.assertTrue(ok(198, 198, 60))
        self.assertTrue(ok(200, 198, 60))
        self.assertTrue(ok(198, 200, 60))
        self.assertTrue(ok(60, None, 60))
        self.assertFalse(ok(None, 198, 60))
        self.assertFalse(ok(59, 59, 60))
        self.assertFalse(ok(98, 198, 60))
        self.assertFalse(ok(203, 198, 60))
        self.assertFalse(ok(50, None, 60))

    def test_preview_mode_stops_before_entering_battle(self):
        self.assertEqual(training.PREVIEW_ONLY, "测试模式（不消耗精力）")
        self.assertTrue(issubclass(training.TrainingPreview, RuntimeError))
        source = inspect.getsource(training.execute)
        self.assertIn("PREVIEW_ONLY", source)
        self.assertIn("停在入场前（未消耗精力）", source)

    def test_daily_outcome_reads_new_report_keys(self):
        ok = {"任务结果": "一键日常 · 完成 · 动作 2 / 已核验 2 · 返回主界面 是"}
        result = _daily_outcome(dict(ok=True, info=ok))
        self.assertTrue(result["ok"])
        self.assertTrue(result["info"]["已安全返回"])
        self.assertFalse(result["info"]["待核验"])
        bad = {
            "任务结果": "一键日常 · 结果待核验 · 动作 1 / 已核验 0 · 返回主界面 否",
            "结论": "一键日常 · 历练｜已提交待核验：没有核验结果｜建议：先核对",
            "结果 · 历练": "待核验（结果不明）：没有核验结果",
            "结果 · 邮件": "已完成：邮件领取",
        }
        result = _daily_outcome(dict(ok=True, info=bad))
        self.assertFalse(result["ok"])
        self.assertTrue(result["info"]["待核验"])
        self.assertFalse(result["info"]["已安全返回"])
        self.assertIn("没有核验结果", result["error"])
        self.assertNotIn("邮件领取", result["error"])
        failed = {"任务结果": "一键日常 · 有模块失败 · 动作 1 / 已核验 0 · 返回主界面 是",
                  "结论": "一键日常｜等待超时：未确认页面"}
        result = _daily_outcome(dict(ok=True, info=failed))
        self.assertFalse(result["ok"])
        self.assertIn("等待超时", result["error"])


class GoalTrainingTests(unittest.TestCase):
    def make(self, targets=("实战锻炼",)):
        config = _plan_config(targets, **{training_goal.GOAL: True, training_goal.ONLY: False})
        journal = SimpleNamespace(assert_clear=Mock(), has_pending=Mock(return_value=False),
                                  begin=Mock(return_value="tok"), confirm=Mock(), mark_uncertain=Mock())
        gateway = SimpleNamespace(journal=journal, expired=lambda: False)
        native = Mock(hwnd_window=SimpleNamespace(visible_monitors=[]), size=(1920, 1080))
        task = SimpleNamespace(
            config=config,
            executor=SimpleNamespace(interaction=SimpleNamespace(foreground_input=lambda: native)),
            check_exit_policy=Mock(), info_set=Mock(), _daily_simple_confirmed=True,
            sleep=Mock(), next_frame=Mock(), ocr=Mock(return_value=[]), check_enabled=Mock(),
        )
        lease = Mock(assert_valid=Mock())
        if not targets:
            config["日常筹备"] = training_options.CHOOSE
        module = daily_training.DailyTrainingAll(targets)
        module.use_goal(config)
        return module, task, native, lease, gateway

    @staticmethod
    def complete(task, native, lease, journal, *, target, receipt, **kwargs):
        receipt.entered = receipt.submitted = receipt.verified = receipt.exited = True
        task._daily_all_battles = ((target, 1, False),)
        return "完成"

    def test_host_goal_only_config_builds_an_empty_fallback_plan(self):
        from garden_pilot.sp.runtime import daily_unified_config
        from garden_pilot.sp.settings import SpSettings
        from sp_engine.tasks.DailyUnifiedTask import DailyUnifiedTask

        settings = SpSettings(training_by_goal=True, training_target="不刷", weekly_review_enabled=False)
        config = daily_unified_config(settings, "daily")
        task = SimpleNamespace(config=config, info_set=Mock())
        with patch("sp_engine.tasks.DailyUnifiedTask.load_local_profiles", return_value={}):
            modules = DailyUnifiedTask.build_modules(task)
        self.assertEqual(task._build_skips, [])
        selected = [m for m in modules if isinstance(m, daily_training.DailyTrainingAll)]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0].targets, ())
        self.assertIsInstance(selected[0].goal, training_goal.Selection)
        self.assertTrue(training.authorized(task))

    def test_goal_chooses_target_without_mutating_fallback(self):
        module, task, native, lease, gateway = self.make()
        original = dict(task.config)
        with patch.object(training_goal, "choose", return_value="纯化实验") as choose, \
                patch.object(training, "run_training", side_effect=self.complete) as run, \
                patch.object(daily_training, "_back_in_world", return_value=True):
            result = module.run(task, lease, gateway)
        choose.assert_called_once()
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(run.call_args.kwargs["target"], "纯化实验")
        self.assertEqual(run.call_args.kwargs["all_plan_targets"], ("纯化实验",))
        self.assertTrue(run.call_args.kwargs["auto_rate"])
        self.assertEqual(task.config, original)
        self.assertEqual(module.targets, ("实战锻炼",))

    def test_no_goal_falls_back_to_selected_target(self):
        module, task, native, lease, gateway = self.make()
        with patch.object(training_goal, "choose", side_effect=training_goal.NoGoal("无目标")), \
                patch.object(training, "run_training", side_effect=self.complete) as run, \
                patch.object(daily_training, "_back_in_world", return_value=True):
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(run.call_args.kwargs["target"], "实战锻炼")

    def test_no_goal_fallback_prepares_simple_mode_only_once(self):
        # 回归（2026-12-28 补跑历练失败）：选培养目标时已确认简化模式，列表没有可打副本回退手选副本后，
        # 不能再调用一次 prepare_daily/ensure_simple——此时人已停在历练页，二次识别会 6 秒超时报错。
        module, task, native, lease, gateway = self.make()
        task._daily_simple_confirmed = False
        order = []

        def prepare_daily(lease_, journal_):
            order.append("prepare_daily")
            task._daily_simple_confirmed = True

        def choose(*args, **kwargs):
            order.append("choose")
            raise training_goal.NoGoal("无目标")

        task.prepare_daily = prepare_daily
        seen = {}

        def complete(task_, native_, lease_, journal_, *, target, receipt, **kwargs):
            order.append("run_training")
            seen["simple"] = task_._daily_simple_confirmed
            return self.complete(task_, native_, lease_, journal_, target=target, receipt=receipt)

        with patch.object(daily_training.battle_mode, "available", return_value=True), \
                patch.object(training_goal, "choose", side_effect=choose), \
                patch.object(training, "run_training", side_effect=complete) as run, \
                patch.object(daily_training, "_back_in_world", return_value=True):
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(order, ["prepare_daily", "choose", "run_training"])
        self.assertTrue(seen["simple"])
        self.assertEqual(run.call_args.kwargs["target"], "实战锻炼")

    def test_unavailable_target_is_skipped_only_after_return(self):
        for returned in (True, False):
            module, task, native, lease, gateway = self.make()
            def play(*args, **kwargs):
                if kwargs["target"] == "资金筹集":
                    raise training.TargetUnavailable("没有副本直达按钮")
                return self.complete(*args, **kwargs)

            with patch.object(training_goal, "choose", side_effect=["资金筹集", "纯化实验"]), \
                    patch.object(training_goal, "leave", return_value=returned) as leave, \
                    patch.object(training, "run_training", side_effect=play) as run, \
                    patch.object(daily_training, "_back_in_world", return_value=True):
                result = module.run(task, lease, gateway)
            leave.assert_called_once()
            self.assertEqual(run.call_count, 2 if returned else 1)
            self.assertEqual(result.status, ModuleStatus.COMPLETED if returned else ModuleStatus.NOT_RETURNED)
            self.assertEqual(module.goal.skipped, ["资金筹集"] if returned else [])

    def test_goal_only_without_fallback_ends_after_no_goal(self):
        module, task, native, lease, gateway = self.make(())
        with patch.object(training_goal, "choose", side_effect=training_goal.NoGoal("无目标")), \
                patch.object(daily_training.training_return, "back", return_value="world") as back, \
                patch.object(training, "run_training") as run:
            result = module.run(task, lease, gateway)
        run.assert_not_called()
        back.assert_called_once()
        self.assertEqual(result.status, ModuleStatus.SKIPPED_NO_WORK)
        self.assertTrue(result.returned_home)
        self.assertIn("不回退", result.note)

    def test_goal_only_preview_uses_actual_target(self):
        module, task, native, lease, gateway = self.make(())
        with patch.object(training_goal, "choose", return_value="纯化实验"), \
                patch.object(training, "run_training", side_effect=training.TrainingPreview("测试")), \
                patch.object(daily_training.training_return, "back", return_value="world") as back:
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(back.call_args.args[-1], "纯化实验")


class WeeklyReviewFlowTests(unittest.TestCase):
    """GardenPilot 兼容区：重案回顾（每周最多 3 次、一次只打一种本、每场前精力检查）。"""

    def make(self, **config_overrides):
        from sp_engine.daily_flow.modules import garden_weekly_review

        config = {
            "重案回顾精力消耗": "次数消耗",
            "永恒与瞬息次数": 3,
            "告别与焚毁次数": 0,
            "重案回顾阶段": "最高已解锁",
            "重案回顾自动一键装配": False,
            "总超时（秒）": 600,
            training_goal.GOAL: False,
            training_goal.ONLY: False,
        }
        config.update(config_overrides)
        info = {}
        task = SimpleNamespace(
            weekly_only=True,
            config=config,
            info_set=info.__setitem__,
            sleep=Mock(),
            next_frame=Mock(),
            executor=SimpleNamespace(interaction=SimpleNamespace(
                foreground_input=lambda: SimpleNamespace(size=(1920, 1080)))),
        )
        gateway = SimpleNamespace(journal=SimpleNamespace(assert_clear=Mock()), expired=lambda: False)
        lease = SimpleNamespace(assert_valid=Mock())
        module = garden_weekly_review.GardenWeeklyReviewModule((("永恒与瞬息", 3),))
        return garden_weekly_review, module, task, lease, gateway, info

    def test_energy_below_cost_stops_without_marking_done(self):
        from sp_engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make()
        with patch.object(gw, "_read_world_energy", return_value=45), \
                patch.object(weekly_review_runner, "WeeklyReviewModule") as single:
            result = module.run(task, lease, gateway)
        single.assert_not_called()
        self.assertEqual(result.status, ModuleStatus.SKIPPED_NO_WORK)
        self.assertTrue(result.returned_home)
        self.assertEqual(info[gw.DONE_KEY], "否")
        self.assertIn("本次未领取", info[gw.PROGRESS_KEY])
        self.assertIn("精力 45 不足单次消耗 60", result.note)

    def test_partial_run_after_energy_drop_is_not_weekly_done(self):
        from sp_engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make()
        calls = []

        class _FakeSingle:
            def __init__(self, ledger=None, *, dungeon=None, claim_allowed=None):
                self.dungeon = dungeon
                self.claim_authorizer = None

            def run(self, task_, lease_, gateway_, *, keep_menu=False):
                calls.append(self.dungeon)
                return SimpleNamespace(status=ModuleStatus.COMPLETED, note="已领取周本奖励并确认返回大世界",
                                       actions=1, verified_actions=1, returned_home=True)

        energy = iter([240, 45])
        with patch.object(gw, "_read_world_energy", side_effect=lambda *a, **k: next(energy)), \
                patch.object(weekly_review_runner, "WeeklyReviewModule", _FakeSingle):
            result = module.run(task, lease, gateway)
        self.assertEqual(calls, ["永恒与瞬息"])
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(info[gw.DONE_KEY], "否")
        self.assertIn("本次核验领取 1 场，本周尚未打完", info[gw.PROGRESS_KEY])
        self.assertEqual(result.verified_actions, 1)

    def test_read_zero_or_three_settlements_marks_week_done(self):
        from sp_engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make()

        class _Zero:
            def __init__(self, ledger=None, *, dungeon=None, claim_allowed=None):
                self.claim_authorizer = None

            def run(self, task_, lease_, gateway_, *, keep_menu=False):
                return SimpleNamespace(status=ModuleStatus.SKIPPED_COOLDOWN,
                                       note="天「永恒与瞬息」本周可收取次数为 0/3，已记录本周已用尽并回到大世界。",
                                       actions=0, verified_actions=0, returned_home=True)

        with patch.object(gw, "_read_world_energy", return_value=240), \
                patch.object(weekly_review_runner, "WeeklyReviewModule", _Zero):
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(info[gw.DONE_KEY], "是")
        self.assertIn("本周可收取次数已为 0/3", info[gw.PROGRESS_KEY])

        gw, module, task, lease, gateway, info = self.make()
        seen = []

        class _Full:
            def __init__(self, ledger=None, *, dungeon=None, claim_allowed=None):
                self.dungeon = dungeon
                self.claim_authorizer = None

            def run(self, task_, lease_, gateway_, *, keep_menu=False):
                seen.append(self.dungeon)
                return SimpleNamespace(status=ModuleStatus.COMPLETED, note="已领取周本奖励并确认返回大世界",
                                       actions=1, verified_actions=1, returned_home=True)

        with patch.object(gw, "_read_world_energy", return_value=240), \
                patch.object(weekly_review_runner, "WeeklyReviewModule", _Full):
            result = module.run(task, lease, gateway)
        self.assertEqual(seen, ["永恒与瞬息"] * 3)
        self.assertEqual(info[gw.DONE_KEY], "是")
        self.assertIn("本周次数已打完（本次核验领取 3 场）", info[gw.PROGRESS_KEY])
        self.assertEqual(result.verified_actions, 3)

    def test_goal_first_picks_goal_dungeon_and_runs_one_dungeon_only(self):
        from sp_engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make(**{training_goal.GOAL: True})
        calls = []

        class _Fake:
            def __init__(self, ledger=None, *, dungeon=None, claim_allowed=None):
                self.dungeon = dungeon
                self.claim_authorizer = None

            def run(self, task_, lease_, gateway_, *, keep_menu=False):
                calls.append(self.dungeon)
                return SimpleNamespace(status=ModuleStatus.COMPLETED, note="已领取周本奖励并确认返回大世界",
                                       actions=1, verified_actions=1, returned_home=True)

        with patch.object(training_goal, "prefer_weekly", return_value="告别与焚毁") as prefer, \
                patch.object(gw, "_read_world_energy", return_value=240), \
                patch.object(weekly_review_runner, "WeeklyReviewModule", _Fake):
            result = module.run(task, lease, gateway)
        prefer.assert_called_once()
        self.assertEqual(calls, ["告别与焚毁"] * 3)
        self.assertEqual(task.config["告别与焚毁次数"], 3)
        self.assertEqual(task.config["永恒与瞬息次数"], 0)
        self.assertEqual(info[gw.DUNGEON_KEY], "告别与焚毁")
        self.assertEqual(info[gw.DONE_KEY], "是")
        self.assertEqual(result.status, ModuleStatus.COMPLETED)

    def test_goal_first_falls_back_to_configured_dungeon(self):
        from sp_engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make(**{training_goal.GOAL: True})
        calls = []

        class _Fake:
            def __init__(self, ledger=None, *, dungeon=None, claim_allowed=None):
                self.dungeon = dungeon
                self.claim_authorizer = None

            def run(self, task_, lease_, gateway_, *, keep_menu=False):
                calls.append(self.dungeon)
                return SimpleNamespace(status=ModuleStatus.COMPLETED, note="已领取周本奖励并确认返回大世界",
                                       actions=1, verified_actions=1, returned_home=True)

        with patch.object(training_goal, "prefer_weekly", return_value=None), \
                patch.object(gw, "_read_world_energy", return_value=240), \
                patch.object(weekly_review_runner, "WeeklyReviewModule", _Fake):
            result = module.run(task, lease, gateway)
        self.assertEqual(calls, ["永恒与瞬息"] * 3)
        self.assertEqual(info[gw.DUNGEON_KEY], "永恒与瞬息")
        self.assertEqual(task.config["永恒与瞬息次数"], 3)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)

    def test_goal_rows_constant_and_weekly_task_uses_garden_module(self):
        from sp_engine.daily_flow.modules import garden_weekly_review
        from sp_engine.tasks import WeeklyReviewTask as task_module

        self.assertEqual(training_goal.WEEKLY_DUNGEONS, ("永恒与瞬息", "告别与焚毁"))
        self.assertEqual(training_goal.Goal().weekly, ())
        source = inspect.getsource(task_module.WeeklyReviewTask.build_modules)
        self.assertIn("GardenWeeklyReviewModule", source)
        self.assertTrue(hasattr(garden_weekly_review, "DONE_KEY"))
        self.assertIn("按培养目标选副本", inspect.getsource(task_module.WeeklyReviewTask.__init__))


class CoffeeAutoTests(unittest.TestCase):
    def test_auto_sentinel_allows_claim_until_energy_short(self):
        sentinel = "自动（剩余行程≥单笔消耗）"
        self.assertEqual(sentinel, reward_budget.AUTO_CLAIMS)
        self.assertEqual(reward_budget.AUTO_IDLE_MAX_CLAIMS, 75)
        self.assertTrue(reward_budget.claim_allowed({"领取次数": sentinel}, 20, 20, max_count=75))
        self.assertTrue(reward_budget.claim_allowed({"领取次数": sentinel}, 300, 20, max_count=75))
        self.assertFalse(reward_budget.claim_allowed({"领取次数": sentinel}, 0, 20, max_count=75))
        self.assertFalse(reward_budget.claim_allowed({"领取次数": sentinel}, 25, 20, max_count=75))

    def test_stage_prices_and_claim_verification(self):
        self.assertEqual(coffee.COSTS, (4, 6, 15, 20))
        self.assertEqual(coffee.COST, 20)
        for cost in coffee.COSTS:
            ready = coffee.Reward("ready", 80, 360, cost, (1236, 990), 0, True)
            paid = coffee.Reward("paid", 80 - cost, 360, 0, None, cost * 1000)
            self.assertTrue(coffee._claimable(ready), cost)
            self.assertTrue(coffee.verified(ready, paid), cost)
            self.assertFalse(coffee.verified(ready, coffee.Reward("paid", 79, 360, 0, None, cost * 1000)))
        self.assertFalse(coffee._claimable(coffee.Reward("ready", 80, 360, 2, (1236, 990), 0, True)))

    def test_claim_once_returns_checked_cost(self):
        scope = SimpleNamespace(assert_clear=Mock(), begin=Mock(return_value="t"),
                                confirm=Mock(), mark_uncertain=Mock())
        journal = SimpleNamespace(coffee_reward=lambda: scope)
        ready = coffee.Reward("ready", 40, 360, 15, (1236, 990), 0, True)
        paid = coffee.Reward("paid", 25, 360, 0, None, 15000)
        reads = iter([ready, ready, ready, paid, paid])
        task = SimpleNamespace(config={"领取次数": reward_budget.AUTO_CLAIMS, "部分领取次数": 1},
                               sleep=Mock(), info_set=Mock())
        task.max_claims = 75
        native = Mock()
        lease = SimpleNamespace(assert_valid=Mock())
        with patch.object(coffee, "claim_once", wraps=coffee.claim_once):
            pass
        cost = coffee.claim_once(task, native, lease, journal, lambda why=None: next(reads), Mock(),
                                 budget=75 * 20)
        self.assertEqual(cost, 15)
        self.assertEqual(task._coffee_last_energy, coffee.Balance(25, 360))
        native.click_client.assert_called_once()
        scope.confirm.assert_called_once()

    def test_activities_supports_auto_coffee(self):
        from sp_engine.daily_flow import activities
        from sp_engine.tasks import ActivityTask

        source = inspect.getsource(activities._play)
        self.assertIn("auto_count", source)
        self.assertIn("next_price", source)
        self.assertIn("已核验剩余行程", source)
        task_source = inspect.getsource(ActivityTask._ActivityTask.run)
        self.assertIn("自动（剩余行程≥单笔消耗）", task_source)

    def test_auto_coffee_imports_coffee_idle_for_settlement_exit(self):
        # 回归（2026-12-28 实机 CoffeeTask UnboundLocalError）：自动领取不是速清模式（idle_clear=False），
        # 结算页余额不足要调 coffee_idle.finish 退出并核验；该名字必须在 auto_count 分支就绑定。
        from sp_engine.daily_flow import activities
        source = inspect.getsource(activities._play)
        start = source.index("if auto_count:")
        head = source[start:source.index("task.max_claims", start)]
        self.assertIn("import coffee_idle", head)


class TrainingCombatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.features = FeatureSet(
            debug=False, coco_json=str(ASSETS_DIR / "__no_coco__.json"),
            default_horizontal_variance=.002, default_vertical_variance=.002, default_threshold=.8,
            template_folder=str(ASSETS_DIR / "templates"),
        )
        cls.features.check_size(np.zeros((1080, 1920, 3), np.uint8))

    def board(self, *names):
        raw = np.full((1080, 1920, 3), 60, np.uint8)
        for key in names:
            name = "sp_auto_" + key
            self.assertTrue(self.features.feature_exists(name), name)
            feature = self.features.feature_dict[name]
            h, w = feature.mat.shape[:2]
            x, y = feature.x, feature.y
            raw[y:y+h, x:x+w] = feature.mat
        return raw

    def setUp(self):
        self.native = Mock(size=(1920, 1080), target=42, hwnd_window=SimpleNamespace(hwnd=42))
        self.lease = Mock(assert_valid=Mock())
        self.journal = Mock(assert_clear=Mock())
        self.info = {}
        self.task = SimpleNamespace(
            executor=SimpleNamespace(feature_set=self.features, method=self.native, check_enabled=Mock()),
            check_exit_policy=Mock(), info_set=self.info.__setitem__, sleep=Mock(), ocr=Mock(return_value=[]),
            config=_plan_config(("实战锻炼",)),
        )

    def test_single_counter_and_training_player(self):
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

    def test_training_battle_returns_after_world_frames(self):
        base = ("combat_clock", "combat_objective_light", "combat_single_active",
                "combat_e_key", "combat_shift_key")
        attack = self.board(*base)
        world = self.board("hud_h", "hud_alt")
        from itertools import chain, repeat

        sequence = iter(chain([attack] * 3, [world] * 3, repeat(world)))
        time = [1.]
        hold = Mock()
        hold.start.return_value = False
        self.task.next_frame = lambda: (time.__setitem__(0, time[0] + 0.4) or next(sequence).copy())
        with (patch("time.monotonic", side_effect=lambda: time[0]),
              patch.object(combat, "AttackHold", return_value=hold),
              patch.object(combat, "send_action", side_effect=lambda *a, **k: None)):
            result = combat.run_combat(self.task, self.native, self.lease, self.journal,
                                       wait_reason=lambda hit: None, resume_wait=12)
        self.assertIn("战后大世界已确认", result)


if __name__ == "__main__":
    unittest.main()
