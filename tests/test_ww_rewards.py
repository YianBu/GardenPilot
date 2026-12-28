"""周常奖励弹窗与周进度识别回归测试（直接驱动真实类）。"""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), *(str(ROOT / "garden_pilot" / n) for n in ("ww/engine", "runtime"))]
from garden_pilot.ww import garden_logic
from garden_pilot.ww.runner import GardenRunner
from gpcore.feature.Box import Box
import src.task.DailyTask as daily_task_module
from src.task.GardenTask import GardenTask

DailyTask = daily_task_module.DailyTask
P = garden_logic.GARDEN_PROGRESS_REGION
M = garden_logic.GARDEN_MILESTONE_REGION


def _bare(cls, **attrs):
    task = type(f"Test{cls.__name__}", (cls,), {"width": 1920, "height": 1080, "__init__": lambda self: None})()
    task.__dict__.update(attrs)
    return task


def _reward(title):
    return [Box(800, 220, 320, 60, name=title), Box(520, 940, 240, 60, name="立即解锁"), Box(1150, 940, 240, 60, name="确定")]


def _confirm(boxes):
    task = _bare(DailyTask, ocr=mock.Mock(return_value=boxes))
    task._executor = SimpleNamespace(device_manager=SimpleNamespace(supported_ratio=None),
                                     method=SimpleNamespace(width=1920, height=1080))
    return task._battle_pass_reward_confirm()


class RewardPopupTests(unittest.TestCase):
    def test_free_reward_popup_confirmed(self):
        for title in ("获得", "獲得", "获得奖励", "獲得獎勵", "获得物品", "Reward Obtained", "Items Obtained"):
            with self.subTest(title=title):
                boxes = _reward(title)
                self.assertIs(_confirm(boxes), boxes[2])

    def test_popup_rejects_other_pages_and_layouts(self):
        r = _reward("获得奖励")
        bad = [_reward(t) for t in ("奖励", "先约电台", "购买获得奖励")]
        bad += [r + [Box(800, 600, 300, 60, name=x)] for x in ("购买", "兑换", "exchange")]
        bad += [[Box(100, 220, 300, 60, name="获得奖励"), *r[1:]], [r[0], Box(1150, 940, 240, 60, name="立即解锁"), r[2]],
                [*r[:2], Box(520, 940, 240, 60, name="确定")], r + [Box(1200, 940, 180, 60, name="确定")],
                r + [Box(1220, 940, 180, 60, name="立即解锁")]]
        for boxes in bad:
            with self.subTest(boxes=boxes):
                self.assertIsNone(_confirm(boxes))


def _notice(boxes):
    task = _bare(DailyTask, ocr=mock.Mock(return_value=boxes))
    return task._battle_pass_reward_notice()


class RewardNoticeTests(unittest.TestCase):
    """4.0 单个物品奖励弹窗「获得 … 点击空白处继续」。"""

    def test_continue_notice_detected(self):
        for title in ("点击空白处继续", "點擊空白處繼續", "Click anywhere to continue",
                      "Tap the blank area to close", "Click to Continue"):
            with self.subTest(title=title):
                box = Box(880, 940, 165, 30, name=title)
                self.assertIs(_notice([box]), box)

    def test_continue_notice_rejects_other_texts(self):
        bad = [[], [Box(800, 600, 300, 60, name="获得奖励")], [Box(900, 950, 100, 30, name="小时")],
               [Box(880, 940, 165, 30, name="点击空白处继续"), Box(1100, 940, 165, 30, name="点击空白处继续")]]
        for boxes in bad:
            with self.subTest(boxes=boxes):
                self.assertIsNone(_notice(boxes))


class _PopupFlow:
    """模拟 TaskExecutor.wait_condition：逐帧调用条件，点击后画面进入下一状态。"""

    def __init__(self, screens, step=0.4):
        self.screens = list(screens)
        self.index = 0
        self.clock = 0.0
        self.step = step
        self.clicks = []
        self.logs = []
        self.task = _bare(DailyTask)
        self.task._battle_pass_reward_confirm = lambda: self.screen.get("confirm")
        self.task._battle_pass_reward_notice = lambda: self.screen.get("notice")
        self.task.battle_pass_open = lambda: bool(self.screen.get("open"))
        self.task.log_info = self.logs.append
        self.task.click = self.click
        self.task.wait_until = lambda condition, **kwargs: self.run(condition)

    @property
    def screen(self):
        return self.screens[min(self.index, len(self.screens) - 1)]

    def click(self, box, **kwargs):
        self.clicks.append((box, round(self.clock, 2)))
        if self.index < len(self.screens) - 1:
            self.index += 1

    def run(self, condition, limit=200):
        for _ in range(limit):
            result = condition()
            if result:
                return result
            self.clock += self.step
        return None

    def wait(self, **kwargs):
        # 其他游戏切换引擎时可能重载 src，时钟必须打在创建当前任务的模块上。
        with mock.patch.object(daily_task_module, "time", SimpleNamespace(monotonic=lambda: self.clock)):
            return self.task._wait_for_battle_pass_rewards(**kwargs)


NOTICE = Box(880, 940, 165, 30, name="点击空白处继续")
NOTICE2 = Box(884, 940, 165, 30, name="点击空白处继续")
CONFIRM = Box(1274, 976, 120, 40, name="确定")


class BattlePassRewardFlowTests(unittest.TestCase):
    def test_mixed_popups_are_dismissed_in_order(self):
        flow = _PopupFlow([
            {"notice": NOTICE},
            {"confirm": CONFIRM, "notice": NOTICE},  # 确认框优先
            {"notice": NOTICE2},
            {"open": True},
        ])
        self.assertTrue(flow.wait())
        self.assertEqual([box for box, _ in flow.clicks], [NOTICE, CONFIRM, NOTICE2])
        self.assertEqual(len(flow.logs), 3)

    def test_consecutive_notices_wait_for_interval(self):
        flow = _PopupFlow([{"notice": NOTICE}, {"notice": NOTICE2}, {"open": True}])
        self.assertTrue(flow.wait())
        self.assertEqual(flow.clicks, [(NOTICE, 0.0), (NOTICE2, 1.2)])

    def test_confirm_only_popup_and_ready_page(self):
        flow = _PopupFlow([{"confirm": CONFIRM}, {"open": True}])
        self.assertTrue(flow.wait())
        self.assertEqual([box for box, _ in flow.clicks], [CONFIRM])
        ready = _PopupFlow([{"open": True}])
        self.assertTrue(ready.wait())
        self.assertEqual(ready.clicks, [])

    def test_persistent_popup_stops_after_max_clicks(self):
        flow = _PopupFlow([{"notice": NOTICE}], step=0.5)
        self.assertIsNone(flow.wait(max_clicks=3, time_out=10))
        self.assertEqual([t for _, t in flow.clicks], [0.0, 1.5, 3.0])


class GardenLogicTests(unittest.TestCase):
    def test_split_progress_and_strict_fraction(self):
        split = ["6000", "游历值", "470%122"]
        self.assertEqual(garden_logic.garden_weekly_progress(split, ["6000"]), 6000)
        self.assertTrue(garden_logic.garden_progress_needs_milestone(split))
        bad = [(["6000", "游历值"], None), (split, ["600"]), (["6000"], ["6000"]),
               (["6000", "0", "游历值"], ["6000"]), (["470/122", "游历值"], ["6000"]),
               (["60.5", "游历值"], ["6000"]), (["6000/6000", "0/6000"], None)]
        self.assertEqual([garden_logic.garden_weekly_progress(x, m) for x, m in bad], [None] * len(bad))
        self.assertEqual(garden_logic.garden_weekly_progress(["3000/6000"]), 3000)
        self.assertFalse(garden_logic.garden_progress_needs_milestone(["6000/6000"]))
        self.assertTrue(garden_logic.is_weekly_garden_completed(["6000/6000"]))
        self.assertEqual([garden_logic.is_garden_settlement_done(x) for x in (["0/6000"], ["6000/6000"], [])], [False, True, True])

    def test_cap_needs_label_and_split_fraction_needs_one_row(self):
        for names in (["本週遊歷值", "已達到上限"], ["本周游历值已达上限"], ["Weekly Points", "Limit Reached"]):
            self.assertEqual(garden_logic.garden_weekly_progress(names), 6000)
        for names in (["已达上限"], ["票券", "6000/6000"], ["-6000/6000"], ["6000/6000次"],
                      ["1.6000/6000"], ["本周游历值", "0/6000", "6000/6000"]):
            self.assertIsNone(garden_logic.garden_weekly_progress(names))
        row = [Box(i * 70, 10, 64, 22, name=s) for i, s in enumerate(("120", "／", "6000"))]
        self.assertEqual(garden_logic.garden_weekly_progress(row), 120)
        row[-1].y += 40
        self.assertIsNone(garden_logic.garden_weekly_progress(row))

    def test_cultivation_names_and_clipped_reward(self):
        from src.task.CultivationTask import CultivationTask, material_name
        self.assertEqual(material_name(" 決 心 "), material_name("决心"))
        slots = [Box(round((.209 + .0878 * i + .032) * 1920) - 40, 595, 40, 28, name=f"x{i+1}")
                 for i in range(7)]
        task = _bare(CultivationTask, ocr=lambda *args: slots)
        self.assertEqual(task.read_reward_slot()[1], 5)
        del slots[2]
        self.assertIsNone(task.read_reward_slot())

    def test_low_confidence_noise_cannot_break_split_progress(self):
        zero = Box(0, 0, 10, 10, confidence=1.0, name="0")
        label = Box(0, 0, 10, 10, confidence=1.0, name="游历值")
        noise = Box(0, 0, 10, 10, confidence=0.69, name="420222")
        total = Box(0, 0, 10, 10, confidence=0.98, name="6000")
        self.assertTrue(garden_logic.garden_progress_needs_milestone([zero, label, noise]))
        self.assertEqual(garden_logic.garden_weekly_progress([zero, label, noise], [total]), 0)
        # 高置信度的第二个数字仍然视为矛盾读数。
        solid = Box(0, 0, 10, 10, confidence=0.95, name="420222")
        self.assertIsNone(garden_logic.garden_weekly_progress([zero, label, solid], [total]))


def _garden(data, next_frames):
    cls = type("TestGardenTask", (GardenTask,), {"width": 1920, "height": 1080, "frame": None, "__init__": lambda self: None})
    task = cls()
    task.__dict__.update(frame=next(iter(data)), last_points=None, next_frame=mock.Mock(side_effect=next_frames),
                         ocr=mock.Mock(side_effect=lambda *region, frame=None: data[frame][0 if region == P else 1]))
    task.sleep = task.log_info = mock.Mock()
    task.tr = lambda text: text
    return task


class GardenTaskWeeklyTests(unittest.TestCase):
    def test_watchdog_matches_host_limits(self):
        self.assertIsNone(GardenTask.garden_watchdog_error(10, 10))
        idle = GardenTask.garden_watchdog_error(10, garden_logic.DEFAULT_INACTIVITY_TIMEOUT + 1)
        self.assertIn("没有进度", idle)
        runtime = GardenTask.garden_watchdog_error(garden_logic.DEFAULT_MAX_RUNTIME_SECONDS + 1, 0)
        self.assertIn("上限", runtime)

    def test_two_frames_same_frame_and_none_breaks_evidence(self):
        f1, f2 = object(), object()
        data = {f1: (["6000", "游历值", "470%122"], ["6000"]), f2: (["6000", "游历值"], ["6000"])}
        task = _garden(data, [f2])
        self.assertTrue(task.is_weekly_garden_completed())
        self.assertEqual(task.last_points, 6000)
        self.assertEqual(task.ocr.call_args_list, [mock.call(*P, frame=f1), mock.call(*M, frame=f1),
                                                   mock.call(*P, frame=f2), mock.call(*M, frame=f2)])
        f1, f3 = object(), object()
        task = _garden({f1: (["6000", "游历值"], ["6000"]), f3: (["6000", "游历值"], ["6000"])}, [None, f3])
        with self.assertRaises(RuntimeError):
            task.is_weekly_garden_completed()
        self.assertIsNone(task.last_points)
        self.assertEqual([c.kwargs["frame"] for c in task.ocr.call_args_list], [f1, f1, f3, f3])
        f1, f2 = object(), object()
        task = _garden({f1: (["6000/6000"], None), f2: (["6000/6000"], None)}, [f2])
        self.assertTrue(task.is_weekly_garden_completed())
        self.assertEqual([c.args for c in task.ocr.call_args_list], [P, P])
        f1, f2 = object(), object()
        task = _garden({f1: (["0", "游历值"], ["6000"]), f2: (["0", "游历值"], ["6000"])}, [f2])
        self.assertEqual((task.is_weekly_garden_completed(), task.last_points), (False, 0))


def _runner(data, refreshed):
    frames = iter(refreshed)

    def refresh():
        runner.frame = next(frames, None)
        return runner.frame is not None

    runner = _bare(GardenRunner, ocr=object(), frame=None, last_points=None, failure_state=None,
                   sleep=mock.Mock(), log=mock.Mock(), refresh=refresh,
                   ocr_texts=mock.Mock(side_effect=lambda region, frame=None: data[frame][0 if region == P else 1]))
    return runner


class GardenRunnerWeeklyTests(unittest.TestCase):
    def test_runner_same_frame_and_refresh_failure_resets_evidence(self):
        supplied, f2 = object(), object()
        data = {supplied: (["6000", "游历值"], ["6000"]), f2: (["6000", "游历值"], ["6000"])}
        runner = _runner(data, [f2])
        self.assertTrue(runner.is_weekly_completed(frame=supplied))
        self.assertEqual([c.kwargs["frame"] for c in runner.ocr_texts.call_args_list], [supplied, supplied, f2, f2])
        supplied = object()
        runner = _runner({supplied: (["6000", "游历值"], ["6000"])}, [None, None])
        with self.assertRaises(RuntimeError):
            runner.is_weekly_completed(frame=supplied)
        self.assertEqual(runner.failure_state, "uncertain")
        self.assertIsNone(runner.last_points)
        self.assertEqual([c.kwargs["frame"] for c in runner.ocr_texts.call_args_list], [supplied, supplied])


if __name__ == "__main__":
    unittest.main()
