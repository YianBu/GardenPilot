"""白银之城：历练（全部消耗 / 培养目标）、咖啡自动领取与训练战斗的离线回归。"""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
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
from garden_pilot.sp.engine.daily_flow import consumption_plan as consumption
from garden_pilot.sp.engine.daily_flow import reward_budget
from garden_pilot.sp.engine.daily_flow.contracts import ModuleStatus
from garden_pilot.sp.engine.daily_flow.modules import combat, training_run as training
from garden_pilot.sp.engine.daily_flow.modules import daily_training, training_goal, training_options
from garden_pilot.sp.engine.daily_flow.modules import coffee_reward as coffee
from garden_pilot.sp.engine.daily_flow.modules.training_vision import Scene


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

    def test_structured_handoff_overrides_misleading_summary(self):
        for status, state, stopped, actions, verified, ok, safe in [
            ("completed", "skipped_no_work", False, 0, 0, True, True),
            ("failed", "failed", False, 0, 0, False, True),
            ("failed", "failed", True, 0, 0, False, False),
            ("completed", "completed", False, 1, 0, False, False),
            ("partial", "partial", False, 1, 1, False, False),
            ("not_returned", "not_returned", True, 0, 0, False, False),
        ]:
            info = {"任务结果": "一键日常 · 完成 · 返回主界面 否", "结果 · 邮件": "已完成",
                    "分项执行状态": {"status": status, "states": {"邮件": state}, "stopped": stopped,
                                 "actions": actions, "verified": verified, "home": False, "menu": True}}
            result = _daily_outcome(dict(ok=True, info=info), "邮件")
            self.assertEqual((result["ok"], info["已安全返回"]), (ok, safe), state)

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


class PendingRecordOutcomeTests(unittest.TestCase):
    def test_new_run_uses_fresh_receipts_after_interruption(self):
        from garden_pilot.sp.engine.daily_flow import journal
        from garden_pilot.sp.engine.daily_flow.contracts import ActionPlan

        plan = ActionPlan("weekly_review", "weekly_reward", "告别与焚毁",
                          "weekly_claim_confirm", "精力减少60", mutating=True)
        with self.assertRaisesRegex(RuntimeError, "模拟中断"), journal.task_receipts():
            root = journal.ActionJournal()
            weekly = root.for_module("weekly_review")
            self.assertNotEqual(weekly.path.parent, engine_config.CONFIGS_DIR)
            token = weekly.begin(plan)
            weekly.mark_uncertain(token, "未确认回到大世界")
            self.assertTrue(journal.ActionJournal().for_module("training").has_pending())
            journal.estate_lock_path().write_text("旧地产记录", encoding="utf8")
            raise RuntimeError("模拟中断")
        self.assertFalse(root.path.parent.exists())
        with journal.task_receipts():
            fresh = journal.ActionJournal()
            self.assertNotEqual(root.path, fresh.path)
            self.assertFalse(journal.estate_lock_path().exists())
            self.assertFalse(fresh.for_module("weekly_review").has_pending())
            self.assertFalse(fresh.for_module("training").has_pending())
            self.assertEqual(journal.list_pending_records(fresh), [])

    def test_estate_navigation_does_not_count_as_unverified_claims(self):
        from garden_pilot.sp.engine.daily_flow.modules.estate import EstateCycleResult, EstateModule
        from garden_pilot.sp.engine.daily_flow.report import DailyReport
        from garden_pilot.sp.engine.tasks.DailyUnifiedTask import DailyUnifiedTask

        for claims in (0, 1):
            cycle = EstateCycleResult("地产", True, None, actions=6 + claims,
                                      mutating_actions=claims, verified_actions=claims)
            row = EstateModule()._result(cycle, SimpleNamespace(home=True))
            self.assertEqual((row.actions, row.verified_actions), (claims, claims))
            report = DailyReport.create()
            report.modules = [row]
            report.action_count, report.verified_count = row.actions, row.verified_actions
            report.returned_home = True
            report.finish("completed")
            info = {"任务结果": report.summary()}
            task = SimpleNamespace(info=info, info_set=info.__setitem__, log_warning=Mock())
            DailyUnifiedTask.show_results(task, report)
            result = _daily_outcome(dict(ok=True, info=info), "城市地产")
            self.assertTrue(result["ok"], result)
            self.assertTrue(info["已安全返回"])
            self.assertFalse(info["待核验"])

    LOCKED_HEADLINE = ("一键日常 · 待核验｜提交结果不明：已锁定城市地产｜建议：先在游戏内核对，"
                       "再到白银之城每日页的「待核验记录」处理这一笔，核对前不要重复领取")
    CONTINUED_HEADLINE = ("一键日常 · 待核验｜提交结果不明：已锁定城市地产，其他项目已继续执行｜"
                          "建议：先在游戏内核对，再到白银之城每日页的「待核验记录」处理这一笔，核对前不要重复领取")
    ESTATE_LOCKED = {
        "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 未确认",
        "结论": LOCKED_HEADLINE,
        "结果统计": "本轮项目 已完成 0 · 已跳过 1 · 未开始 0 · 待核验 0 · 未完成 0 · 分项待核记录 1 笔",
        "结果 · 城市地产": "已跳过：城市地产记录待核验（daily-pending-estate.json）。只锁定城市地产。",
    }

    def test_locked_module_is_skipped_safely_and_kept_pending(self):
        result = _daily_outcome(dict(ok=True, info=dict(self.ESTATE_LOCKED)), "城市地产")
        self.assertFalse(result["ok"])
        self.assertTrue(result["info"]["只锁定本项"])
        self.assertTrue(result["info"]["待核验"])
        self.assertFalse(result["info"]["已安全返回"])
        self.assertIn("已锁定城市地产", result["error"])

    def test_only_zero_action_lock_skip_may_continue(self):
        moved = {**self.ESTATE_LOCKED, "任务结果": "一键日常 · 结果待核验 · 动作 4 / 已核验 0 · 返回主界面 否"}
        result = _daily_outcome(dict(ok=True, info=moved), "城市地产")
        self.assertFalse(result["ok"])
        self.assertNotIn("只锁定本项", result["info"])

    def test_target_row_ignores_info_rows_and_other_modules(self):
        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 未确认",
            "结论": self.LOCKED_HEADLINE,
            "结果 · 城中漫游/足迹": "已跳过：城中漫游/足迹记录待核验（daily-pending-roam.json）。只锁定城中漫游/足迹。",
            "结果 · 希尔伯特旅馆": "失败：与本项无关的附加结果",
            "结果 · 足迹补满": "210 → 310，已补满",
        }
        result = _daily_outcome(dict(ok=True, info=info), "城中漫游/足迹")
        self.assertFalse(result["ok"])
        self.assertTrue(result["info"]["只锁定本项"])

    def test_other_pending_record_does_not_fail_verified_module(self):
        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 是",
            "结论": self.CONTINUED_HEADLINE,
            "结果统计": "本轮项目 已完成 0 · 已跳过 1 · 未开始 0 · 待核验 0 · 未完成 0 · 分项待核记录 1 笔",
            "结果 · 城中漫游/足迹": "已跳过（无可领）：从历练切回城中漫游，初始 210，足迹 210，已达 100 档，"
                                  "礼盒已领 5/5，已领完五档，已回到主菜单，继续下一项",
            "结果 · 足迹补满": "210 → 310，已补满",
        }
        result = _daily_outcome(dict(ok=True, info=info), "城中漫游/足迹")
        self.assertTrue(result["ok"])
        self.assertEqual(result["error"], "")
        self.assertFalse(result["info"]["待核验"])
        self.assertTrue(result["info"]["已安全返回"])
        self.assertTrue(result["info"]["另有待核验记录"])
        self.assertEqual(result["info"]["任务结果"], "一键日常 · 完成 · 动作 0 / 已核验 0 · 返回主界面 是")

    def test_other_pending_record_does_not_hide_real_failure(self):
        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 1 / 已核验 0 · 返回主界面 否",
            "结论": self.CONTINUED_HEADLINE,
            "结果 · 重案回顾（每周）": "失败：点击「进入历练」后未确认「搭档」编队页，已停止（未继续点击）。",
        }
        result = _daily_outcome(dict(ok=True, info=info), "重案回顾（每周）")
        self.assertFalse(result["ok"])
        self.assertNotIn("只锁定本项", result["info"])
        self.assertFalse(result["info"]["已安全返回"])
        self.assertIn("未确认「搭档」编队页", result["error"])

    def test_old_lock_is_separate_from_failed_recognition(self):
        from garden_pilot.sp import tasks
        from garden_pilot.sp.runtime import _weekly_review_outcome
        from garden_pilot.sp.settings import SpSettings

        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 否",
            "结论": self.LOCKED_HEADLINE,
            "结果 · 重案回顾（每周）": "失败：点击「进入历练」后未确认「搭档」编队页，已停止（未继续点击）。",
            "结果 · 城市地产": self.ESTATE_LOCKED["结果 · 城市地产"],
        }
        result = _weekly_review_outcome(dict(ok=True, info=info))
        self.assertFalse(info["本次已提交"])
        self.assertEqual(info["历史锁定项目"], ["城市地产"])
        self.assertNotIn("城市地产", result["error"])
        self.assertFalse(info["待核验"])
        with patch.object(tasks, "load_settings", return_value=SpSettings()), \
                patch.object(tasks, "run_sp_task", return_value=result):
            task = tasks.SpWeeklyReviewTask(None, None)
            with self.assertRaisesRegex(RuntimeError, "未确认「搭档」编队页"):
                task.run()
            self.assertEqual(task.failure_state, "failed")
            self.assertEqual([row["outcome"] for row in task.step_results], ["failed"])
            self.assertFalse(task.safe_to_continue())

    def test_structured_record_overrides_summary_and_preserves_uncertain_submissions(self):
        from garden_pilot.sp.engine.daily_flow.contracts import ModuleResult
        from garden_pilot.sp.engine.daily_flow.report import DailyReport
        from garden_pilot.sp.engine.tasks.DailyUnifiedTask import DailyUnifiedTask

        for submitted in (0, 1):
            report = DailyReport.create()
            report.modules = [ModuleResult("mail", ModuleStatus.FAILED, "邮件", actions=submitted,
                                           note="未找到邮件页面")]
            report.locks = {"old.json": "城市地产记录"}
            report.pending = True
            report.action_count = submitted
            report.finish("uncertain")
            info = {"任务结果": report.summary()}
            task = SimpleNamespace(info=info, info_set=info.__setitem__, log_warning=Mock())
            DailyUnifiedTask.show_results(task, report)
            info["结论"] = "旧摘要"
            result = _daily_outcome(dict(ok=True, info=info), "邮件")
            self.assertFalse(result["ok"])
            self.assertEqual(info["历史锁定项目"], ["城市地产"])
            self.assertEqual(info["待核验"], bool(submitted))
            self.assertEqual(info["本次已提交"], bool(submitted))
            self.assertFalse(info["已安全返回"])

    def test_ordinary_skip_cannot_grant_safe_continuation(self):
        info = {**self.ESTATE_LOCKED, "结果 · 城市地产": "已跳过：原因未明"}
        result = _daily_outcome(dict(ok=True, info=info), "城市地产")
        self.assertFalse(result["ok"])
        self.assertNotIn("只锁定本项", info)

    def test_weekly_review_skips_low_energy_even_with_other_pending_record(self):
        from garden_pilot.sp.runtime import _weekly_review_outcome
        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 是",
            "结论": self.CONTINUED_HEADLINE,
            "结果 · 重案回顾（每周）": "已跳过（无可领）：当前精力 45 不足单次消耗 60，停止重案回顾。",
            "重案回顾本周完成": "否",
            "重案回顾进度": "重案回顾（每周）· 告别与焚毁：本次未领取，本周尚未打完",
        }
        result = _weekly_review_outcome(dict(ok=True, info=info))
        self.assertTrue(result["ok"])
        self.assertEqual(result["info"]["重案回顾本周完成"], "否")
        self.assertTrue(result["info"]["待核验"] is False)
        self.assertTrue(result["info"]["任务结果"].startswith("重案回顾（每周）· 告别与焚毁"))

    def test_global_block_still_stops_following_tasks(self):
        info = {
            "任务结果": "一键日常 · 结果待核验 · 动作 0 / 已核验 0 · 返回主界面 未确认",
            "结论": "一键日常 · 开始前｜未提交：存在未核验的操作记录，请人工核对｜建议：先在游戏内核对",
            "上轮操作待核验": "存在未核验的操作记录，请人工核对：记录文件 daily-pending.json",
            "结果 · 城市地产": "未开始",
        }
        result = _daily_outcome(dict(ok=True, info=info), "城市地产")
        self.assertFalse(result["ok"])
        self.assertNotIn("只锁定本项", result["info"])
        self.assertTrue(result["info"]["待核验"])

    def test_locked_engine_task_reports_safe_to_continue(self):
        from garden_pilot.sp import tasks as sp_tasks
        from garden_pilot.sp.settings import SpSettings

        result = _daily_outcome(dict(ok=True, info=dict(self.ESTATE_LOCKED)), "城市地产")
        with patch.object(sp_tasks, "load_settings", return_value=SpSettings()), \
                patch.object(sp_tasks, "run_sp_task", return_value=result):
            runner = sp_tasks.SpEstateTask(None, None)
            with self.assertRaisesRegex(RuntimeError, "城市地产未完成"):
                runner.run()
            self.assertEqual(runner.failure_state, "uncertain")
            self.assertTrue(runner.safe_to_continue())
            self.assertEqual(runner.step_results[0]["outcome"], "uncertain")


class GoalTrainingTests(unittest.TestCase):
    def test_only_confirmed_no_work_can_be_skipped_before_entry(self):
        cases = [
            (training.TrainingSkip("未读到当前精力"), ModuleStatus.FAILED),
            (training.TrainingSkip("未读到培养目标列表"), ModuleStatus.FAILED),
            (training.NotFromList("未从列表出发"), ModuleStatus.FAILED),
            (training.LimitReached("精力不足"), ModuleStatus.SKIPPED_NO_WORK),
        ]
        for problem, status in cases:
            with self.subTest(problem=problem):
                module, task, native, lease, gateway = self.make()
                with patch.object(training_goal, "choose", return_value="纯化实验"), \
                        patch.object(training, "run_training", side_effect=problem), \
                        patch.object(daily_training.training_return, "back", return_value="world") as back:
                    result = module.run(task, lease, gateway, keep_menu=True)
                self.assertEqual(result.status, status)
                self.assertEqual(result.actions, 0)
                self.assertEqual(back.call_args.kwargs["keep_menu"], status == ModuleStatus.SKIPPED_NO_WORK)

    def test_high_wolf_gate_needs_hud_and_matching_name_and_group(self):
        from garden_pilot.sp.engine.daily_flow.modules import training_targets
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task = Mock()
        hit = lambda name, *args: name == "hud_h"
        def read(task, frame, box):
            if box[1] > 160:
                return []
            return [SimpleNamespace(text=name, x=.425, y=y/1080)
                    for name, y in zip(labels, (166, 194))]
        def gate(target="狼王的狩猎", match=hit):
            return training_targets.recognize(frame, task, match, target).page
        with patch.object(training_targets, "_read", side_effect=read):
            labels = ("狼王的狩猎", "行装整顿")
            self.assertEqual(gate(), "gate_walk")
            labels = ("狼工的猎", "行装")
            self.assertEqual(gate(), "unknown")
            frame[290:370, 740:890] = (248, 215, 175)
            frame[370:500, 740:770] = frame[370:500, 860:890] = (248, 215, 175)
            self.assertEqual(gate(), "gate_walk")
            self.assertEqual(gate("乱党的骚动"), "unknown")
            self.assertEqual(gate(match=lambda *args: False), "unknown")
            labels = ("狼工的猎", "手法积累")
            self.assertEqual(gate(), "unknown")

    def test_wolf_gate_at_top_needs_matching_label_or_confirmed_approach(self):
        from garden_pilot.sp.engine.daily_flow.modules import training_targets
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        blue = (245, 210, 170)
        frame[190:230, 670:832] = frame[565:590, 680:832] = blue
        frame[220:580, 810:832] = frame[120:580, 748:760] = blue
        task = Mock()
        lower = [SimpleNamespace(text="4"), SimpleNamespace(text="tt")]
        def read(task, frame, box):
            if box[1] != 0:
                return lower
            return [SimpleNamespace(text=text, x=x/1920, y=y/1080)
                    for text, x, y in zip(labels, (753, 762), (14, 44))]
        def gate(follow=False, target="狼王的狩猎", hud=True):
            hit = lambda name, *args: hud and name == "hud_h"
            return training_targets.recognize(frame, task, hit, target, follow_gate=follow).page
        with patch.object(training_targets, "_read", side_effect=read):
            labels = ("狼王的狩猎", "装整顿")
            self.assertEqual(gate(), "gate_walk")
            self.assertEqual(gate(True, hud=False), "unknown")
            self.assertEqual(gate(True, "乱党的骚动"), "unknown")
            labels = ("乱党的骚动", "行装整顿")
            self.assertEqual(gate(True), "unknown")
            labels = ()
            self.assertEqual(gate(), "unknown")
            self.assertEqual(gate(True), "gate_walk")
            lower.append(SimpleNamespace(text="乱党的骚动"))
            self.assertEqual(gate(True), "unknown")
            lower.clear()
            frame[565:590] = 0
            self.assertEqual(gate(True), "unknown")

    def test_wolf_gate_follow_only_between_first_step_and_interaction(self):
        _, task, native, lease, gateway = self.make(("狼王的狩猎",))
        task._garden_preview_only = True
        frames = ([Scene("list", (100, 200), 66)] * 3 + [Scene("travel", (1600, 990))] * 3
                  + [Scene("gate_walk")] * 7 + [Scene("open_prompt")] * 3
                  + [Scene("enter", (1620, 984), 66, 5)] * 2)
        sample = Mock(side_effect=frames)
        with self.assertRaises(training.TrainingPreview):
            training.execute(task, native, lease, gateway.journal, sample, Mock(),
                             target="狼王的狩猎", direct_only=True, auto_rate=True)
        self.assertEqual([c.args[0] for c in native.activity_keys.call_args_list], [("w",)]*3 + [("f",)])
        self.assertEqual([c.kwargs.get("follow_gate", False) for c in sample.call_args_list],
                         [False]*9 + [True]*6 + [False]*3)
        gateway.journal.begin.assert_not_called()

    def test_wolf_gate_follow_has_step_limit_and_expires_on_reconnection(self):
        for reconnect, count in [(False, 4), (True, 1)]:
            with self.subTest(reconnect=reconnect):
                _, task, native, lease, gateway = self.make(("狼王的狩猎",))
                def sample(reward, *, follow_gate=False):
                    if not native.activity_keys.called or follow_gate:
                        return Scene("gate_walk")
                    return Scene("world")
                def recoveries():
                    return int(reconnect and native.activity_keys.called)
                with patch.object(training, "recoveries", side_effect=recoveries), \
                        patch.object(training, "monotonic", side_effect=iter(range(100))), \
                        self.assertRaisesRegex(RuntimeError, "未确认目标指引"):
                    training.execute(task, native, lease, gateway.journal, sample, Mock(), target="狼王的狩猎")
                self.assertEqual([c.args[0] for c in native.activity_keys.call_args_list], [("w",)]*count)
                gateway.journal.begin.assert_not_called()

    def test_gate_uses_world_and_matching_dungeon_when_h_is_missing(self):
        from garden_pilot.sp.engine.daily_flow.modules import training_nav, training_targets

        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task = Mock()
        hit = lambda name, *args: name == "hud_j"
        words = [SimpleNamespace(text=text) for text in ("英雄的道路", "手法积累")]
        with patch.object(training_targets, "_read", return_value=words), \
                patch.object(training_nav, "read_pc") as read_pc:
            read_pc.return_value.page = training_nav.HOME
            gate = training_targets.recognize(frame, task, hit, "英雄的道路")
            self.assertEqual(gate.page, "gate_walk")
            self.assertEqual(training_targets.recognize(frame, task, hit, "燃烧实验").page, "unknown")
            read_pc.return_value.page = training_nav.MENU
            self.assertEqual(training_targets.recognize(frame, task, hit, "英雄的道路").page, "unknown")

        _, task, native, lease, gateway = self.make(("英雄的道路",))
        task._garden_preview_only = True
        # 传送后已确认入口，发出移动前又有一帧丢标，须重新认到入口才可按 W。
        frames = ([Scene("list", (100, 200), 66)] * 3 + [Scene("travel", (1600, 990))] * 3
                  + [gate, gate, Scene()] + [gate] * 3 + [Scene("open_prompt")] * 3
                  + [Scene("enter", (1620, 984), 66, 5)] * 2)
        with self.assertRaises(training.TrainingPreview):
            training.execute(task, native, lease, gateway.journal, Mock(side_effect=frames), Mock(),
                             target="英雄的道路", direct_only=True, auto_rate=True)
        self.assertEqual([call.args[0] for call in native.click_client.call_args_list],
                         ["training_list", "training_travel"])
        self.assertEqual([call.args[0] for call in native.activity_keys.call_args_list], [("w",), ("f",)])
        gateway.journal.begin.assert_not_called()

    def test_fallback_navigation_timeout_is_failure_despite_safe_return(self):
        module, task, native, lease, gateway = self.make(("英雄的道路",))
        reason = "接近历练入口时未确认目标或交互提示"
        def lose_gate(task, native, lease, journal, *, target, receipt, **kw):
            frames = iter([Scene("list", (100, 200), 66)] * 3 + [Scene("travel", (1600, 990))] * 3
                          + [Scene("gate_walk")] * 2)
            with patch.object(training, "monotonic", side_effect=iter(range(100))):
                training.execute(task, native, lease, journal, lambda reward: next(frames, Scene()), Mock(),
                                 target=target, receipt=receipt, direct_only=True, auto_rate=True)

        with patch.object(training_goal, "choose", side_effect=training_goal.NoGoal("无目标")), \
                patch.object(training, "run_training", side_effect=lose_gate), \
                patch.object(daily_training.training_return, "back", return_value="world"):
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.FAILED)
        self.assertTrue(result.returned_home)
        self.assertEqual(result.actions, 0)
        native.activity_keys.assert_not_called()
        self.assertIn(reason, result.note)
        info = {"任务结果": "一键日常 · 有模块失败 · 动作 0 / 已核验 0 · 返回主界面 是",
                "结果 · 历练 · 英雄的道路": "失败：" + result.note}
        outcome = _daily_outcome(dict(ok=True, info=info), "历练")
        self.assertFalse(outcome["ok"])
        self.assertTrue(outcome["info"]["已安全返回"])
        self.assertIn(reason, outcome["error"])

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
        from garden_pilot.sp.engine.tasks.DailyUnifiedTask import DailyUnifiedTask

        settings = SpSettings(training_by_goal=True, training_target="不刷", weekly_review_enabled=False)
        config = daily_unified_config(settings, "daily")
        task = SimpleNamespace(config=config, info_set=Mock())
        with patch("garden_pilot.sp.engine.tasks.DailyUnifiedTask.load_local_profiles", return_value={}):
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


class WeeklyRecordTests(unittest.TestCase):
    before = datetime(2026, 12, 28, 4, 59)
    after = datetime(2026, 12, 28, 5, 1)

    def setUp(self):
        from garden_pilot import weekly
        from garden_pilot.sp import tasks
        from garden_pilot.sp.settings import SpSettings

        self.weekly = weekly
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(weekly, "LOG_DIR", self.folder))
        self.enterContext(patch.object(tasks, "load_settings", return_value=SpSettings()))
        clock = self.enterContext(patch.object(tasks, "datetime"))
        clock.now.side_effect = [self.before, self.after]
        self.engine = self.enterContext(patch.object(tasks, "run_sp_task"))
        self.engine.return_value = dict(ok=True, info={"重案回顾本周完成": "是", "重案回顾进度": "已核验三场"})
        self.task = tasks.SpWeeklyReviewTask(None, None)

    def test_only_starting_week_is_written_and_ledger_expires(self):
        from garden_pilot.sp.engine.daily_flow.modules.weekly_review import WeeklyLedger, WeeklyView

        self.task.run()
        self.assertEqual(self.engine.call_args.kwargs["weekly_started"], self.before)
        self.assertTrue(self.weekly.weekly_done(self.task.key, self.before))
        self.assertFalse(self.weekly.weekly_done(self.task.key, self.after))
        self.assertIn("复核新周次数", self.task.evidence)
        ledger = WeeklyLedger(self.folder / "ledger.json")
        name = "永恒与瞬息"
        ledger.record_exhausted(name, "stage", WeeklyView(name, 0, 3), now=self.before)
        self.assertTrue(ledger.exhausted(name, "stage", now=self.before))
        self.assertFalse(ledger.exhausted(name, "stage", now=self.after))

    def test_marker_error_reports_game_completion_without_retry(self):
        with patch.object(self.weekly, "mark_weekly_done", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "游戏内已完成.*写入失败"):
                self.task.run()
        self.engine.assert_called_once()
        self.assertEqual(self.task.failure_state, "uncertain")

    def test_existing_marker_is_not_rewritten(self):
        self.engine.return_value["info"]["未执行"] = True
        with patch.object(self.weekly, "mark_weekly_done") as write:
            self.task.run()
        write.assert_not_called()


class WeeklyReviewFlowTests(unittest.TestCase):
    """GardenPilot 兼容区：重案回顾（每周最多 3 次、一次只打一种本、每场前精力检查）。"""

    def make(self, **config_overrides):
        from garden_pilot.sp.engine.daily_flow.modules import garden_weekly_review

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
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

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

    def test_uncertain_review_does_not_report_rewards_as_unclaimed(self):
        gw, module, task, lease, gateway, info = self.make()
        with patch.object(module, "_world_energy", return_value=240), \
                patch.object(gw.weekly_review_runner, "WeeklyReviewModule") as single:
            single.return_value.run.return_value = module._result(
                ModuleStatus.UNCERTAIN, "未确认回到大世界", home=False, actions=1)
            result = module.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.UNCERTAIN)
        self.assertEqual(info[gw.DONE_KEY], "否")
        self.assertIn("待核验", info[gw.PROGRESS_KEY])
        self.assertNotIn("未领取", info[gw.PROGRESS_KEY])
        single.return_value.run.assert_called_once()

    def test_exhausted_weekly_waits_for_each_parent_and_two_world_frames(self):
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner as runner

        task, native, guard = Mock(), Mock(), Mock()
        detail, menu, world = runner.DETAIL, runner.MENU_PAGE, runner.WORLD
        with patch.object(runner, "CLAIM_RETURN_WORLD_FRAMES", 6):
            for frames, done, presses in [
                ([world, runner.UNKNOWN] * 3, False, 0),
                ([detail] * 8, False, 1),
                ([detail, detail, world, runner.UNKNOWN, menu, menu, menu, world, world], True, 2),
                ([menu, menu, detail, detail, world, world], True, 1),
            ]:
                native.reset_mock()
                stream = iter(frames)
                self.assertEqual(runner._leave_unstarted_weekly(
                    task, native, guard, lambda: next(stream, runner.UNKNOWN)), done)
                self.assertEqual(native.send_reward_esc.call_count, presses)
                native.click_client.assert_not_called()
            native.reset_mock()
            with patch.object(runner, "recoveries", side_effect=[0, 1, 1, 1, 1, 1]):
                reader = Mock(side_effect=[detail, detail, runner.UNKNOWN, world, world])
                self.assertTrue(runner._leave_unstarted_weekly(task, native, guard, reader))
            native.send_reward_esc.assert_not_called()

    def test_weekly_return_requires_matching_detail_charge_and_world(self):
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner as runner
        from garden_pilot.sp.engine.daily_flow.modules.reward_types import Snapshot, OVERLAY
        from garden_pilot.sp.engine.daily_observation import Balance

        task, native, guard = Mock(), Mock(), Mock()
        entry = runner.WeeklyView("告别与焚毁", 3, 3)
        after = runner.WeeklyView(entry.title, 2, 3)
        panel = runner.ClaimPanel(240, 240, 60)

        def detail(view=after, energy=180, cap=240, button="进入历练", page=runner.REWARD_UNKNOWN):
            return SimpleNamespace(page=page, view=view, button=button,
                                   balance=Balance(energy, cap) if energy is not None else None)

        home = detail(view=None, energy=None, page=runner.HOME)
        transition = detail(view=None, button="")
        valid = detail()
        direct = detail(view=None, page=runner.HOME, energy=182)
        menu = detail(view=None, page=runner.MENU)
        cards = detail(view=None, button="重案回顾" + "".join(runner.DUNGEONS))
        todo = detail(view=None, button="重案回顾", page=runner.TODO_TRAINING)
        cases = [
            ("转场后退出", [transition, transition, valid, valid, valid, home, home], 180, 1),
            ("直接返回", [direct, direct], 182, 0),
            ("详情短暂闪现后自动返回", [valid, valid, direct, direct], 182, 0),
            ("逐层退出", [valid]*3 + [cards]*2 + [todo]*2 + [menu]*2 + [home]*2, 180, 4),
            ("菜单闪现后慢加载", [valid]*3 + [menu, transition, home, transition, home, home], 180, 1),
            ("同层不补按", [valid]*3 + [menu]*9, None, 2),
            ("过场中按钮再次消失", [valid, valid, transition]*2, None, 0),
            ("未退出不补按", [valid] * 10, None, 1),
            ("非连续详情", [valid, transition] * 3, None, 0),
            ("旧次数", [detail(entry)] * 2, None, 0),
            ("其他副本", [detail(runner.WeeklyView("永恒与瞬息", 2, 3))] * 2, None, 0),
            ("缺按钮", [detail(button="")] * 2, None, 0),
            ("弹窗遮挡", [detail(page=OVERLAY)] * 2, None, 0),
            ("精力未扣", [detail(energy=240)] * 2, None, 0),
            ("精力上限变化", [detail(cap=360)] * 2, None, 0),
            ("精力未读到", [home, home], None, 0),
        ]
        for label, frames, expected, escapes in cases:
            with self.subTest(label=label), \
                    patch.object(runner, "CLAIM_RETURN_WORLD_FRAMES", 6), \
                    patch.object(runner, "read_pc", side_effect=lambda f, *_: Snapshot(f.page)), \
                    patch.object(runner, "read_weekly_view", side_effect=lambda _, f: f.view), \
                    patch.object(runner, "_joined", side_effect=lambda _, f, region: f.button), \
                    patch.object(runner, "_balance_span", side_effect=lambda _, f: f.balance), \
                    patch.object(runner, "_claim_world_energy", return_value=None):
                native.reset_mock()
                guard.reset_mock()
                stream = iter(frames)
                amount, note = runner._return_after_claim(
                    task, native, lambda: next(stream, transition), guard, entry, panel)
                self.assertEqual(amount, expected, note)
                self.assertEqual(native.send_reward_esc.call_count, escapes)
                if escapes:
                    native.send_reward_esc.assert_called_with(guard, weekly_exit=True)
                self.assertEqual(guard.call_count, escapes)
                native.click_client.assert_not_called()

    def test_weekly_prompt_requires_no_reward_warning_and_cancel_on_left(self):
        from garden_pilot.sp.engine.daily import Word
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner as runner

        def state(message, left="取消", right="确认"):
            words = [Word("提示", .50, .39), Word(message, .50, .49),
                     Word(left, .41, .60), Word(right, .59, .60)]
            with patch.object(runner, "_read", return_value=words):
                return runner._entry_state(None, None)

        warning = "当前精力不足，结束后无法获得奖励，是否开启历练"
        self.assertEqual(state(warning), runner.LOW_ENERGY)
        self.assertEqual(state(warning, "确认", "取消"), runner.UNKNOWN)
        self.assertEqual(state(warning, ""), runner.UNKNOWN)
        self.assertEqual(state("是否开启历练"), runner.UNKNOWN)
        self.assertEqual(state("当前精力不足，是否补充精力"), runner.UNKNOWN)

    def test_weekly_no_reward_prompt_never_starts_combat(self):
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner as runner

        for final, returned, expected in (
            (runner.LOW_ENERGY, True, ModuleStatus.SKIPPED_NO_WORK),
            (runner.LOW_ENERGY, False, ModuleStatus.NOT_RETURNED),
            (runner.UNKNOWN, False, ModuleStatus.FAILED),
        ):
            gw, module, task, lease, gateway, info = self.make()
            module.ledger = Mock()
            module.ledger.problem.return_value = None
            module.ledger.exhausted.return_value = False
            task._daily_simple_confirmed = True
            native = Mock(size=(1920, 1080), target=1, hwnd_window=SimpleNamespace(hwnd=1, visible_monitors=[]))
            task.executor.method = native
            task.executor.check_enabled = Mock()
            task.executor.interaction.foreground_input = lambda: native
            view = runner.WeeklyView("永恒与瞬息", 3, 3)
            states = [runner.WORLD] * 2 + [runner.CARDS] * 2 + [runner.DETAIL] * 2
            states += [runner.WORLD if returned else runner.UNKNOWN] * runner.CLAIM_RETURN_WORLD_FRAMES
            with patch.object(module, "_world_energy", return_value=None), \
                    patch.object(runner, "read_frame", return_value=SimpleNamespace(shape=(1080, 1920))), \
                    patch.object(runner, "_classify", side_effect=[(s, None) for s in states]), \
                    patch.object(runner, "read_weekly_view", return_value=view), \
                    patch.object(runner, "_joined", return_value="进入历练"), \
                    patch.object(runner, "_entry_state", side_effect=[runner.LOW_ENERGY] * 2 + [final]), \
                    patch.object(runner.combat, "run_combat") as combat:
                result = module.run(task, lease, gateway)
            self.assertEqual(result.status, expected, result.note)
            self.assertEqual(result.returned_home, returned)
            self.assertEqual(info[gw.DONE_KEY], "否")
            self.assertEqual(result.actions, 0)
            combat.assert_not_called()
            clicks = [c.args[:2] for c in native.click_client.call_args_list]
            self.assertEqual(clicks[3:], [("weekly_cancel_low_energy", (787, 645))]
                             if final == runner.LOW_ENERGY else [])

    def test_reset_stops_next_battle_and_requires_fresh_count(self):
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

        gw, module, task, lease, gateway, info = self.make()
        task._garden_review_week = "old"
        with patch.object(gw, "week_key", side_effect=["old", "new"]), \
                patch.object(gw, "_read_world_energy", return_value=240), \
                patch.object(weekly_review_runner, "WeeklyReviewModule") as single:
            single.return_value.run.return_value = SimpleNamespace(
                status=ModuleStatus.COMPLETED, note="领取已核验", actions=1,
                verified_actions=1, returned_home=True)
            result = module.run(task, lease, gateway)
        single.return_value.run.assert_called_once()
        self.assertIn("跨周", result.note)
        self.assertEqual(info[gw.DONE_KEY], "否")

    def test_partial_run_after_energy_drop_is_not_weekly_done(self):
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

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
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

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
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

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
        from garden_pilot.sp.engine.daily_flow.modules import weekly_review_runner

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

    def test_weekly_reads_second_goal_page_without_ordinary_training_permissions(self):
        from garden_pilot.sp.runtime import weekly_review_config
        from garden_pilot.sp.settings import SpSettings
        from garden_pilot.sp.engine.daily_flow.modules import training_nav

        config = weekly_review_config(SpSettings(training_by_goal=True, training_goal_only=True))
        _, _, task, lease, gateway, info = self.make(**config)
        task.executor.feature_set = Mock()
        native = Mock()
        native.goal_scroll.return_value = 2
        self.assertFalse(training.authorized(task))
        samples = [Scene("world")] * 3 + [Scene("menu", (310, 250))] * 3 + [Scene("list")] * 2
        session = Mock()
        session.sample.side_effect = samples
        first = training_goal.Goal("goal", only=True, rows=(("英雄的道路", 450),))
        second = training_goal.Goal("goal", only=True, weekly=("告别与焚毁",))
        with patch.object(training_goal, "open_session", return_value=session), \
                patch.object(training_goal, "read_frame"), \
                patch.object(training_goal, "read_goal", side_effect=[first, first, second, second]), \
                patch.object(training_goal, "leave", return_value=True) as leave:
            picked = training_goal.prefer_weekly(task, native, lease, gateway.journal, training_nav.prepare)
        self.assertEqual(picked, "告别与焚毁")
        self.assertEqual(native.send_reward_point.call_args.args[0], "roam_entry")
        native.goal_scroll.assert_called_once()
        native.click_client.assert_not_called()
        leave.assert_called_once()
        self.assertFalse(training.authorized(task))

    def test_goal_rows_constant_and_weekly_task_uses_garden_module(self):
        from garden_pilot.sp.engine.daily_flow.modules import garden_weekly_review
        from garden_pilot.sp.engine.tasks import WeeklyReviewTask as task_module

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
        from garden_pilot.sp.engine.daily_flow import activities
        from garden_pilot.sp.engine.tasks import ActivityTask

        source = inspect.getsource(activities._play)
        self.assertIn("auto_count", source)
        self.assertIn("next_price", source)
        self.assertIn("已核验剩余行程", source)
        task_source = inspect.getsource(ActivityTask._ActivityTask.run)
        self.assertIn("自动（剩余行程≥单笔消耗）", task_source)

    def test_auto_coffee_imports_coffee_idle_for_settlement_exit(self):
        # 回归（2026-12-28 实机 CoffeeTask UnboundLocalError）：自动领取不是速清模式（idle_clear=False），
        # 结算页余额不足要调 coffee_idle.finish 退出并核验；该名字必须在 auto_count 分支就绑定。
        from garden_pilot.sp.engine.daily_flow import activities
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

    def test_hotel_room_hud_shift_and_blur_still_require_combat(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel_fight, fight_icon
        import cv2

        frame = self.board("combat_clock")
        for key in ("combat_e_key", "combat_lock_hint"):
            self.board(key)
            feature = self.features.feature_dict["sp_auto_" + key]
            x, y = feature.x + 66, feature.y + 6
            h, w = feature.mat.shape[:2]
            frame[y:y+h, x:x+w] = feature.mat
        frame = cv2.GaussianBlur(frame, (5, 5), 1.25)
        def read(image):
            return hotel_fight.RoomPlayer().step(image, self.task, combat.frame_hit(image, self.features))["page"]
        with patch.object(fight_icon, "visible", return_value=True), \
                patch.object(fight_icon, "cleared", return_value=False), \
                patch.object(fight_icon, "simple_mode", return_value=True):
            self.assertEqual(read(frame), "combat")
            for x, y, r, b in [(870, 140, 999, 214), (1740, 870, 1855, 928), (1780, 528, 1920, 580)]:
                missing = frame.copy()
                missing[y:b, x:r] = 60
                self.assertNotEqual(read(missing), "combat")
        self.assertNotEqual(read(frame), "combat")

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

    def test_slow_frame_extends_attack_hold_renewal(self):
        # 01-02 实机帧距 0.34 秒：旧逻辑在下一帧到来前就松开左键，普攻被切成断续（43 帧/66 秒）。
        from itertools import chain, repeat

        self.assertEqual(combat.attack_hold_seconds(0), combat.KEYS["attack"][1])
        self.assertEqual(combat.attack_hold_seconds(combat.KEYS["attack"][1]), combat.KEYS["attack"][1])
        self.assertGreater(combat.attack_hold_seconds(.34), .34)
        self.assertLessEqual(combat.attack_hold_seconds(.34), combat.HOLD_MAX)
        self.assertEqual(combat.attack_hold_seconds(10.), combat.HOLD_MAX)

        base = ("combat_clock", "combat_objective_light", "combat_single_active",
                "combat_e_key", "combat_shift_key")
        attack = self.board(*base)
        world = self.board("hud_h", "hud_alt")
        sequence = iter(chain([attack] * 5, repeat(world)))
        time = [1.]
        seen = []

        class Hold:
            button = None
            seconds = None

            def start(self, native, guard):
                seen.append(round(self.seconds, 3))
                return False

            def stop(self):
                pass

            def check(self):
                pass

        self.task.next_frame = lambda: (time.__setitem__(0, time[0] + 0.34) or next(sequence).copy())
        with (patch("time.monotonic", side_effect=lambda: time[0]),
              patch.object(combat, "AttackHold", return_value=Hold()),
              patch.object(combat, "send_action", side_effect=lambda *a, **k: None)):
            result = combat.run_combat(self.task, self.native, self.lease, self.journal,
                                       wait_reason=lambda hit: None, resume_wait=12)
        self.assertIn("战后大世界已确认", result)
        # 首帧只确认画面不派发动作；之后每帧按 0.34 秒帧距续期到 0.544 秒（> 帧距，不再被切碎）。
        self.assertEqual(seen, [round(.34 * combat.HOLD_SLOW_FACTOR, 3)] * 4)
        self.assertIn("普攻续期已按慢帧放宽", self.info["取帧过慢"])
        self.assertIn("取帧等待 340 ms", self.info["战斗取帧诊断"])
        self.assertIn("取帧返回至识别完成 0 ms", self.info["战斗取帧诊断"])


if __name__ == "__main__":
    unittest.main()
