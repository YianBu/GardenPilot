"""委托结算与每日任务回执的离线回归。"""

from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from garden_pilot.ap import boss_rotation, engine_config
from garden_pilot.ap.runtime import _task_outcome
from tests.vision_fixtures import load_frame

engine_config.prepare_paths()
from gpcore.feature.Box import Box
from garden_pilot.ap.engine.tasks.daily.daily_feature import DailyFeature
from garden_pilot.ap.engine.tasks.daily.daily_task_runner import DailyTaskRunner
from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission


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
        self.find_one = lambda *args, **kwargs: None
        self.find_skip_story_button = lambda frame=None: None
        self.ocr = lambda box=None, frame=None, **kw: []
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


class RotationReplay(commission.CommissionDailyTask):
    """首领挑战轮换回放：每场按当前体力选最高倍率领取，扣完体力进入下一场。"""

    def __init__(self, order, start, state_path, power):
        self.config = {
            commission.BOSS_ROTATION_ORDER_KEY: list(order),
            commission.BOSS_ROTATION_START_KEY: start,
            commission.BOSS_ROTATION_STATE_KEY: str(state_path),
        }
        self.info = {}
        self.commission_types = {
            name: group
            for group, stages in commission.COMMISSION_NAME_KEYS.items()
            for name in stages
        }
        self.fought = []
        self._power = power
        self.ui_ensure = Mock(return_value=True)
        self.log_info = Mock()
        self.log_warning = Mock()

    def _sub_task_cfg(self, key, default=None):
        return (self.config or {}).get(key, default)

    def _get_power(self):
        power = self._power
        if self._pending_claim is not None:
            # 与真实流程一致：连续两次读到同一笔可解释的扣费才计一场。
            self._record_balance(power)
            self._record_balance(power)
        else:
            self._record_balance(power)
        return power

    def run_once(self, previous=None):
        power = self._power
        self.fought.append(self.commission_name)
        self._pending_stage = self.commission_name
        multiplier = commission._reward_multiplier(power, 30)
        self._pending_claim = (power, multiplier, 30)
        self._power = max(0, power - multiplier * 30)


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

    def test_finish_commission_claims_from_ocr_chest_dialog_before_false_return(self):
        """没有自动战斗选项时：开箱弹窗按 OCR 文字先领取，弹窗下方被误判的「返回」不点。"""

        class DialogReplay(CommissionReplay):
            def __init__(self):
                super().__init__()
                self.power = 129
                self._entry_power = 129
                self.loop = lambda seconds, **kw: ("dialog", "dialog", "results", "page")
                self.ocr = lambda box=None, frame=None, **kw: (
                    [SimpleNamespace(name="不领取结算", x=990, y=725, width=200, height=50),
                     SimpleNamespace(name="领取结算", x=1270, y=725, width=200, height=50)]
                    if frame == "dialog" and box == commission.CHEST_DIALOG_BUTTONS_BOX else []
                )
                self._back_on_commission_page = lambda frame: frame == "page"
                self.send_key = lambda *args, **kwargs: True
                self.find_chest_marker = lambda frame: None
                self._chest_action = lambda frame, claim, cost, power: claim

            def find_button(self, box, *, frame, thresholds):
                if box == commission.COMMISSION_RETURN_BOX and frame == "dialog":
                    return "false-return"  # 弹窗下方暗色背景被误判成结算页「返回」
                if box == commission.COMMISSION_RETURN_BOX and frame == "results":
                    return "return"
                return None

        child = DialogReplay()
        child._finish_commission(True, 30)
        names = [getattr(call.args[0], "name", call.args[0]) for call in child.click.call_args_list]
        self.assertEqual(names, ["领取结算", "return"])
        self.assertEqual(child._pending_claim, (129, 3, 30))

    def test_script_fight_without_auto_option_uses_shared_victory_checks(self):
        """共享 _fight_commission（委托每日/以后无托管副本）不把「击败当前敌人」当胜利。"""
        class FightReplay(commission.CommissionDailyTask):
            def __init__(self, frames):
                self.lang = SimpleNamespace(
                    commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
                )
                self.box_of_screen = lambda *box: box
                self.is_loading_screen = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: None
                self.loop = lambda timeout: iter(frames)
                self.active_time = lambda: 0.0
                self.sleep = lambda seconds: None
                self.find_one = lambda *args, **kwargs: None
                self.find_skip_story_button = lambda frame=None: None
                self.find_chest_marker = lambda frame: None
                self.actions = []
                self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))

            def _new_auto_combat(self):
                return SimpleNamespace(combat_once=lambda **kw: False, combat_end_condition=None)

            def ocr(self, box=None, frame=None, **kwargs):
                return [] if box == commission.CHEST_DIALOG_BUTTONS_BOX else [SimpleNamespace(name=frame)]

        fight = FightReplay(["击败当前敌人", "完成委托", "击败当前敌人"])
        fight._fight_commission()
        self.assertEqual(fight.actions, [])
        finish = FightReplay(["击败当前敌人", "打开宝箱，领取任务奖励", "never"])
        finish._fight_commission()
        self.assertEqual(finish.actions, [])
        walk = FightReplay(["前往调查 0/1", "宝箱"])
        walk._fight_commission()
        self.assertEqual(walk.actions, [("w", 0.6)])

    def test_failed_skipped_or_invalid_result(self):
        for status in (None, "{'success':['委托每日']}", {"success": "委托每日"},
                       dict(success=[], failed=["委托每日"], aborted=[], all=[]),
                       dict(success=[], failed=[], aborted=[], all=[], skipped=["委托每日"])):
            result = _task_outcome("ap_daily", dict(ok=True, info={"执行结果": status}))
            self.assertFalse(result["ok"])
            self.assertTrue(result["error"])
        self.assertTrue(_task_outcome("ap_home_daily", dict(ok=True, info={}))["ok"])
        self.assertEqual(_task_outcome("ap_daily", dict(ok=False, error="超时"))["error"], "超时")


class BossRotationTests(unittest.TestCase):
    ORDER = ["无惧之战砧", "凋零的挽歌", "温和的雷鸣"]

    def test_unverified_round_does_not_advance_saved_position(self):
        for failure in ("未提交", "扣费不符", "未能读数"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as folder:
                state = Path(folder) / "rotation.json"
                original = boss_rotation.record_clear(self.ORDER, self.ORDER[0], path=state)
                task = RotationReplay(self.ORDER, original["next"], state, 90)
                if failure == "未提交":
                    # 即使无领奖回执也返回了列表页。
                    task.run_once = lambda: setattr(task, "_power", 0)
                elif failure == "扣费不符":
                    play = task.run_once
                    def wrong_debit():
                        play()
                        task._power = 8
                    task.run_once = wrong_debit
                else:
                    task._get_power = Mock(side_effect=[90, TimeoutError("读取超时")])
                with self.assertRaises((RuntimeError, TimeoutError)):
                    task.run()
                self.assertEqual(boss_rotation.load_state(state), original)
                self.assertNotIn("首领挑战进度", task.info)

    def test_failed_progress_write_stops_before_second_boss(self):
        with tempfile.TemporaryDirectory() as folder:
            task = RotationReplay(self.ORDER, "", Path(folder) / "rotation.json", 180)
            with patch.object(boss_rotation, "record_clear", side_effect=OSError("写入失败")):
                with self.assertRaisesRegex(RuntimeError, "进度保存失败"):
                    task.run()
            self.assertEqual(task.fought, self.ORDER[:1])
            self.assertEqual(task._multipliers, [3])

    def test_rotates_stages_in_order_and_resumes_next_day(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "ap_boss_rotation.json"
            # 300 体力：3 倍×3 场后剩 30，再打 1 倍一场；起点是顺序第二个。
            task = RotationReplay(self.ORDER, "凋零的挽歌", state, 300)
            task.run()
            self.assertEqual(task.fought, ["凋零的挽歌", "温和的雷鸣", "无惧之战砧", "凋零的挽歌"])
            saved = boss_rotation.load_state(state)
            self.assertEqual(saved["next"], "温和的雷鸣")
            self.assertEqual(saved["days"][saved["day"]], task.fought)
            summary = task.info["委托每日结算"]
            self.assertIn("首领挑战轮换", summary)
            self.assertIn("凋零的挽歌 2 场（3倍、1倍）", summary)
            self.assertIn("温和的雷鸣 1 场（3倍）", summary)
            self.assertIn("剩余体力 0", summary)
            self.assertIn("下次 温和的雷鸣", summary)
            self.assertIn("下次从 温和的雷鸣 开始", task.info["首领挑战进度"])
            # 第二天从保存的下一个首领开始。
            start = boss_rotation.resolve_start(self.ORDER, saved)
            self.assertEqual(start, "温和的雷鸣")
            second = RotationReplay(self.ORDER, start, state, 120)
            second.run()
            self.assertEqual(second.fought, ["温和的雷鸣", "无惧之战砧"])
            self.assertEqual(boss_rotation.load_state(state)["next"], "凋零的挽歌")

    def test_single_stage_order_repeats_like_single_target(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "ap_boss_rotation.json"
            task = RotationReplay(["无惧之战砧"], "", state, 150)
            task.run()
            self.assertEqual(task.fought, ["无惧之战砧", "无惧之战砧"])
            self.assertEqual(boss_rotation.load_state(state)["next"], "无惧之战砧")

    def test_rotation_ignores_invalid_order_entries(self):
        task = RotationReplay(
            ["银光闪闪", "凋零的挽歌", "凋零的挽歌", "不存在", "无惧之战砧"], "", "", 0
        )
        self.assertEqual(task._rotation_order(), ["凋零的挽歌", "无惧之战砧"])
        self.assertEqual(task._rotation_start_index(["凋零的挽歌", "无惧之战砧"]), 0)

    def test_state_file_resolve_and_day_history(self):
        order = ["无惧之战砧", "凋零的挽歌"]
        self.assertEqual(boss_rotation.resolve_start(order, {"next": "不存在"}), "无惧之战砧")
        self.assertEqual(boss_rotation.resolve_start(order, {"next": "凋零的挽歌"}), "凋零的挽歌")
        self.assertEqual(boss_rotation.resolve_start([], {"next": "凋零的挽歌"}), "")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            now = datetime(2026, 12, 31, 12, 0)
            state = boss_rotation.record_clear(order, "无惧之战砧", path=path, now=now)
            self.assertEqual(state["next"], "凋零的挽歌")
            self.assertEqual(boss_rotation.today_fought(order, state, now=now), ["无惧之战砧"])
            self.assertEqual(
                boss_rotation.today_fought(order, state, now=datetime(2027, 1, 1, 12, 0)), []
            )
            with self.assertRaises(ValueError):
                boss_rotation.record_clear(order, "银光闪闪", path=path, now=now)
            path.write_text("not json", encoding="utf-8")
            self.assertEqual(boss_rotation.load_state(path), {"next": "", "day": "", "days": {}})


class EnterDailyReplay(commission.CommissionDailyTask):
    """进入每日委托回放：按帧模拟详情页（标题 + 难度条 + 单人挑战）与编队页。"""

    def __init__(self, desired, selections, frames):
        self.config = {commission.DIFFICULTY_KEY: desired}
        self.once_sleep_time = 0
        self.clicks = []
        self.logs = []
        self._selections = list(selections)
        self._frames = iter(frames)
        self._time = 0.0
        self.box_of_screen = lambda *box: box
        self.find_button = lambda *args, **kwargs: None
        self.find_one = lambda *args, **kwargs: None
        self.find_skip_story_button = lambda frame=None: None
        self.sleep = lambda *_: None
        self.log_info = lambda message: self.logs.append(message)

    @property
    def scroll_box(self):
        return (0, 0, 1, 1)

    def ui_ensure(self, page):
        return True

    def loop(self, seconds):
        return self._frames

    def _game_auto_combat_enabled(self, frame):
        return None if frame != "team" else False

    def find_button(self, box, *, frame, thresholds):
        return None

    def ocr(self, match=None, box=None, frame=None, **kwargs):
        return [frame] if frame != "team" else []

    def _single_challenge_button(self, frame):
        return "solo" if frame != "team" else None

    def selected_difficulty(self, frame, group):
        return self._selections.pop(0)

    def active_time(self):
        self._time += 0.5
        return self._time

    def click(self, target, *args, **kwargs):
        self.clicks.append((target, *args) if args else target)
        return True


class CommissionDifficultyTests(unittest.TestCase):
    def _bar_frame(self, name):
        import cv2
        import numpy as np

        path = Path(__file__).resolve().parent / "fixtures" / "vision" / name
        bar = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        frame = np.zeros((1080, 1920, 3), np.uint8)
        frame[355 : 355 + bar.shape[0], 1380 : 1380 + bar.shape[1]] = bar
        return frame

    def test_selected_difficulty_detected_from_screenshot_bars(self):
        import numpy as np

        six = self._bar_frame("ap_commission_difficulty_bar_6.png")
        five = self._bar_frame("ap_commission_difficulty_bar_5.png")
        detect = commission.CommissionDailyTask.selected_difficulty
        for group in ("daily_material", "daily_boss"):
            self.assertEqual(detect(six, group), 6)
        self.assertEqual(detect(five, "daily_equipment"), 5)
        self.assertIsNone(detect(five, "daily_boss"))
        self.assertIsNone(detect(six, "daily_equipment"))
        self.assertIsNone(detect(np.zeros((1080, 1920, 3), np.uint8), "daily_boss"))
        self.assertIsNone(detect(None, "daily_boss"))
        self.assertIsNone(detect(six, "event"))

    def test_difficulty_target_clamps_equipment_to_five(self):
        target = commission.CommissionDailyTask._difficulty_target
        self.assertEqual(
            commission.COMMISSION_DIFFICULTY_TIERS,
            {"daily_material": 6, "daily_boss": 6, "daily_equipment": 5},
        )
        six = SimpleNamespace(config={commission.DIFFICULTY_KEY: 6})
        self.assertEqual(target(six, "daily_material"), 6)
        self.assertEqual(target(six, "daily_boss"), 6)
        self.assertEqual(target(six, "daily_equipment"), 5)
        self.assertEqual(target(six, "event"), 0)
        self.assertEqual(target(SimpleNamespace(config={}), "daily_boss"), 0)
        self.assertEqual(
            target(SimpleNamespace(config={commission.DIFFICULTY_KEY: 2}), "daily_boss"), 2
        )
        self.assertEqual(
            target(SimpleNamespace(config={commission.DIFFICULTY_KEY: True}), "daily_boss"), 0
        )
        self.assertEqual(commission.CommissionDailyTask._difficulty_label(5), "V")
        self.assertEqual(commission.CommissionDailyTask._difficulty_label(6), "VI")

    def test_enter_daily_switches_difficulty_before_solo_challenge(self):
        task = EnterDailyReplay(2, [1, 2], ["detail", "detail", "team"])
        self.assertIs(task._enter_daily("page", ["千锤百炼"], "daily_material"), False)
        self.assertEqual(
            task.clicks,
            [(commission.COMMISSION_DIFFICULTY_CENTERS[6][1], commission.COMMISSION_DIFFICULTY_Y), "solo"],
        )
        self.assertTrue(any("委托难度切换" in line and "选择 II" in line for line in task.logs))
        # 不指定难度时不点难度条，直接单人挑战。
        plain = EnterDailyReplay(0, [], ["detail", "team"])
        self.assertIs(plain._enter_daily("page", ["千锤百炼"], "daily_material"), False)
        self.assertEqual(plain.clicks, ["solo"])
        # 武备获取配置 VI 时按 V 点击。
        equipment = EnterDailyReplay(6, [1, 5], ["detail", "detail", "team"])
        self.assertIs(equipment._enter_daily("page", ["苍雷之卫"], "daily_equipment"), False)
        self.assertEqual(
            equipment.clicks,
            [(commission.COMMISSION_DIFFICULTY_CENTERS[5][4], commission.COMMISSION_DIFFICULTY_Y), "solo"],
        )

    def test_unswitchable_difficulty_stops_with_error(self):
        task = EnterDailyReplay(2, [1] * 20, ["detail"] * 20)
        with self.assertRaisesRegex(RuntimeError, "未能切换到难度 II"):
            task._enter_daily("page", ["千锤百炼"], "daily_material")
        self.assertEqual(len(task.clicks), commission.MAX_DIFFICULTY_CLICKS)
