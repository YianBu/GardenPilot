"""委托结算与每日任务回执的离线回归。"""

from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from garden_pilot.ap import engine_config
from garden_pilot.ap.runtime import _task_outcome
from tests.vision_fixtures import load_frame

engine_config.prepare_paths()
from gpcore.feature.Box import Box
from ap_engine.tasks.daily.daily_feature import DailyFeature
from ap_engine.tasks.daily.daily_task_runner import DailyTaskRunner
from ap_engine.tasks.onetime import commission_daily_task as commission


class CommissionReplay(commission.CommissionDailyTask):
    commission_name = "祖灵战歌"
    commission_type = "event"

    def __init__(self):
        self.info = {}
        self.balances = iter((218, 129, 39, 9))
        self.click = Mock()
        self.use_account = lambda scope: nullcontext()
        self.is_loading_screen = self._game_auto_combat_enabled = lambda frame: None
        self._event_challenge = lambda frame, names: frame == "board"
        self._chest_action = lambda frame, claim, cost, power: claim
        self._read_power = lambda *args: self.power
        self.box_of_screen = lambda *box: box
        self.active_time = lambda: 1
        self.sleep = self.info_set = Mock()
        self.once_sleep_time = 0

    def loop(self, seconds, **kwargs):
        if seconds == 7200:
            return range(4)
        return ("claim", "claim", "return", "board")

    def find_button(self, box, *, frame, thresholds):
        if frame == "return" and thresholds == commission.COMMISSION_RETURN_BUTTON:
            return "return"
        if frame == "claim" and thresholds == commission.CHEST_CLAIM_BUTTON:
            return "claim"

    def run_once(self, previous=None):
        self.power = next(self.balances)
        self._record_balance(self.power)
        self._record_balance(self.power)
        if self.power < 30:
            return None
        self._finish_commission(True, 30, event_names=[self.commission_name])
        return commission.EventStage("章节", self.power, 30)


class CommissionTests(unittest.TestCase):
    def test_three_rounds_and_typed_result(self):
        child = CommissionReplay()
        host = SimpleNamespace(info={}, executor=SimpleNamespace(onetime_tasks=[child]),
                               config={"委托每日": True}, log_info=Mock(), ensure_main=Mock())
        host.info_set = lambda k, v: host.info.update({k: str(v)})
        feature = DailyFeature(host, type(child), "委托每日")
        runner = DailyTaskRunner(host, [feature.plan_item(), ("家园每日", Mock())])
        runner.run()
        self.assertEqual([call.args[0] for call in child.click.call_args_list], ["claim", "return"]*3)
        runner.task_status["success"].clear()
        self.assertEqual(host.info["执行结果"]["success"], ["委托每日"])
        result = _task_outcome("ap_daily", {"ok": True, "info": host.info})
        self.assertTrue(result["ok"])
        self.assertIn("3 场（3倍、3倍、1倍）", result["evidence"])
        self.assertIn("剩余体力 9", result["evidence"])

    def test_balance_needs_two_consistent_affordable_reads(self):
        for after in (217, 9, 127, 0):
            child = CommissionReplay()
            child._pending_claim = (218, 3, 30)
            with self.assertRaisesRegex(RuntimeError, "待核验"):
                child._record_balance(after)
            self.assertIsNotNone(child._pending_claim)
        child = CommissionReplay()
        child._multipliers = []
        child._pending_claim = (218, 3, 30)
        for after in (218, 129, 128, 218, 128):
            child._record_balance(after)
            self.assertIsNotNone(child._pending_claim)
        child._record_balance(128)
        self.assertEqual(child._multipliers, [3])
        for text in ("9999/9", "218/30", "399/300"):
            child.ocr = Mock(return_value=[SimpleNamespace(name=text)])
            self.assertIsNone(commission.CommissionDailyTask._read_power(child, None, ()))

    def test_return_does_not_release_pending_review(self):
        child = CommissionReplay()
        child.queue_context = SimpleNamespace(pending_review="")
        child.power = child._entry_power = 218
        child._multipliers = []
        child.tr = str
        child._finish_commission(True, 30, event_names=[child.commission_name])
        self.assertIn("待核验", child.queue_context.pending_review)
        child._record_balance(129)
        self.assertTrue(child.queue_context.pending_review)
        child._record_balance(129)
        self.assertFalse(child.queue_context.pending_review)

    def test_highest_affordable_multiplier_and_fresh_price(self):
        for power, expected in ((29, 0), (30, 1), (39, 1), (59, 1), (60, 2), (89, 2), (90, 3), (218, 3)):
            self.assertEqual(commission._reward_multiplier(power, 30), expected)
        self.assertEqual(commission._reward_multiplier(80, 40), 2)
        self.assertEqual(commission._reward_multiplier(60, 20), 3)

        def choose(power, selected, price, menu=()):
            boxes = [Box(990, 400, 30, 20, name=str(price)),
                     Box(1150, 400, 160, 20, name=f"消耗{selected}倍领取")]
            boxes.extend(Box(1150, 402 + n*44, 160, 20, name=f"消耗{n}倍领取") for n in menu)
            task = SimpleNamespace(width=1920, height=1080, log_info=Mock(),
                                   box_of_screen=Mock(), ocr=Mock(return_value=boxes))
            return commission.CommissionDailyTask._chest_action(task, "claim", "confirm", 30, power=power)

        self.assertIn("展开倍率菜单", choose(129, 1, 30).name)
        self.assertEqual(choose(129, 1, 30, [1, 2, 3]).name, "选择 3 倍")
        self.assertIsNone(choose(129, 1, 30, [1, 2]))
        self.assertIsNone(choose(129, 3, 30))
        self.assertEqual(choose(129, 3, 90), "confirm")
        self.assertEqual(choose(60, 1, 30, [1, 2, 3]).name, "选择 2 倍")
        self.assertEqual(choose(60, 2, 60), "confirm")
        self.assertEqual(choose(39, 1, 30), "confirm")

    def test_opening_default_selector_in_report(self):
        from garden_pilot.ocr import TextRecognizer

        frame = load_frame("ap_commission")
        reader = TextRecognizer()

        def recognize(box, frame):
            left, top, right, bottom = [round(v*d) for v, d in zip(box, (1920, 1080)*2)]
            return [Box(left+x, top+y, w, h, name=name)
                    for name, x, y, w, h in reader.detections(frame[top:bottom, left:right])]

        task = SimpleNamespace(width=1920, height=1080, box_of_screen=lambda *box: box, ocr=recognize)
        power = commission.CommissionDailyTask._read_power(task, frame, commission.EVENT_CHEST_POWER_BOX)
        self.assertEqual(power, 129)
        action = commission.CommissionDailyTask._chest_action(task, frame, "confirm", 30, power=power)
        self.assertEqual(action.name, "展开倍率菜单，目标 3 倍")

    def test_misread_power_cannot_downgrade_to_single(self):
        child = CommissionReplay()
        child._entry_power = 139
        child._read_power = Mock(side_effect=[39, 139])
        child._finish_commission(True, 30, event_names=[child.commission_name])
        self.assertEqual(child._pending_claim, (139, 3, 30))
        self.assertEqual([call.args[0] for call in child.click.call_args_list], ["claim", "return"])

    def test_failed_skipped_or_invalid_result(self):
        for status in (None, "{'success':['委托每日']}", {"success": "委托每日"},
                       dict(success=[], failed=["委托每日"], aborted=[], all=[]),
                       dict(success=[], failed=[], aborted=[], all=[], skipped=["委托每日"])):
            result = _task_outcome("ap_daily", dict(ok=True, info={"执行结果": status}))
            self.assertFalse(result["ok"])
            self.assertTrue(result["error"])
        self.assertTrue(_task_outcome("ap_home_daily", dict(ok=True, info={}))["ok"])
        self.assertEqual(_task_outcome("ap_daily", dict(ok=False, error="超时"))["error"], "超时")
