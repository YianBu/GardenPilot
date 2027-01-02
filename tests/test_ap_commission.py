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
from garden_pilot.ap.engine.data.page import page_claim_popup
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

    def run_once(self, previous=None, *, potion_only=False):
        if potion_only:
            # 回放不带限时体力药：记录一次尝试并标记已检查，体力不足即结束。
            self.potion_attempts = getattr(self, "potion_attempts", 0) + 1
            self._limited_potion_checked = True
            return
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
        """共享 _fight_commission：不把「击败当前敌人」当胜利；无战斗证据时主动寻找敌人。"""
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
                self.middle_clicks = []
                self.mouse_deltas = []
                self.logs = []
                self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))
                self.middle_click = lambda **kw: self.middle_clicks.append(kw.get("name"))
                self.active_and_send_mouse_delta = (
                    lambda dx, dy: self.mouse_deltas.append((dx, dy))
                )
                self.log_info = lambda message: self.logs.append(str(message))
                self.log_warning = lambda message: self.logs.append(str(message))

            def _new_auto_combat(self):
                return SimpleNamespace(combat_once=lambda **kw: False, combat_end_condition=None)

            def ocr(self, box=None, frame=None, **kwargs):
                return [] if box == commission.CHEST_DIALOG_BUTTONS_BOX else [SimpleNamespace(name=frame)]

        fight = FightReplay(["击败当前敌人", "完成委托", "击败当前敌人"])
        fight._fight_commission()
        # 目标是击败敌人但画面里没有战斗证据：原地转向 + 锁定找敌人，而不是原地站桩或盲目前进。
        self.assertEqual(fight.actions, [])
        self.assertEqual(fight.middle_clicks, ["seek target"])
        self.assertEqual(fight.mouse_deltas, [(commission.SEEK_TURN_COUNTS, 0)])
        self.assertTrue(any("寻找敌人" in line for line in fight.logs))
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
        self._limited_potion_checked = True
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


class _VisionTask(commission.CommissionDailyTask):
    def __init__(self, reader):
        self.reader = reader

    @property
    def width(self):
        return 1920

    @property
    def height(self):
        return 1080

    def box_of_screen(self, x=0, y=0, to_x=1.0, to_y=1.0, **kwargs):
        return (x, y, to_x, to_y)

    def ocr(self, box=None, frame=None, **kwargs):
        left, top, right, bottom = [round(v * d) for v, d in zip(box, (1920, 1080) * 2)]
        return [
            Box(left + x, top + y, w, h, name=name)
            for name, x, y, w, h in self.reader.detections(frame[top:bottom, left:right])
        ]


class LimitedPotionVisionTests(unittest.TestCase):
    """限时体力药弹窗识别区域用脱敏后的真实截图验证。"""

    @classmethod
    def setUpClass(cls):
        from garden_pilot.ocr import TextRecognizer

        cls.reader = TextRecognizer()

    @classmethod
    def _task(cls):
        return _VisionTask(cls.reader)

    def test_dialog_regions_and_power(self):
        dialog = load_frame("ap_potion_dialog")
        after = load_frame("ap_potion_dialog_after")
        detail = load_frame("ap_potion_detail")
        task = self._task()
        cls = commission.CommissionDailyTask
        self.assertTrue(cls._potion_dialog_open(task, dialog))
        self.assertTrue(cls._potion_dialog_open(task, after))
        self.assertFalse(cls._potion_dialog_open(task, detail))
        self.assertFalse(cls._potion_detail_open(task, dialog))
        self.assertFalse(cls._potion_detail_open(task, after))
        self.assertTrue(cls._potion_slot_name(task, dialog))
        self.assertFalse(cls._potion_slot_name(task, after))
        self.assertEqual(cls._read_power(task, dialog, commission.POTION_DIALOG_POWER_BOX), 16)
        self.assertEqual(cls._read_power(task, after, commission.POTION_DIALOG_POWER_BOX), 137)
        centers = cls._potion_slot_centers(task, dialog)
        self.assertEqual(len(centers), 5)
        for expected, got in zip((792, 955, 1119), centers[:3]):
            self.assertAlmostEqual(got, expected / 1920, delta=0.01)
        centers_after = cls._potion_slot_centers(task, after)
        self.assertEqual(len(centers_after), 5)
        for expected, got in zip((872, 1034), centers_after[:2]):
            self.assertAlmostEqual(got, expected / 1920, delta=0.01)
        cancel = cls._ocr_button_box(task, dialog, commission.POTION_DIALOG_BUTTONS_BOX, "取消")
        use = cls._ocr_button_box(task, dialog, commission.POTION_DIALOG_BUTTONS_BOX, "使用")
        self.assertIsNotNone(cancel)
        self.assertIsNotNone(use)
        self.assertAlmostEqual((cancel.x + cancel.width / 2) / 1920, 0.5724, delta=0.01)
        self.assertAlmostEqual((use.x + use.width / 2) / 1920, 0.7273, delta=0.01)

    def test_detail_regions_and_quantity_numbers(self):
        detail = load_frame("ap_potion_detail")
        detail_max = load_frame("ap_potion_detail_max")
        task = self._task()
        cls = commission.CommissionDailyTask
        self.assertTrue(cls._potion_detail_open(task, detail))
        self.assertTrue(cls._potion_detail_open(task, detail_max))
        self.assertRegex(cls._potion_detail_title(task, detail), commission.LIMITED_POTION_NAME)
        self.assertEqual(cls._potion_owned_count(task, detail), 2)
        self.assertEqual(cls._potion_input_count(task, detail), 1)
        self.assertEqual(cls._potion_input_count(task, detail_max), 2)
        self.assertIsNotNone(cls._ocr_button_box(task, detail, commission.POTION_DETAIL_MAX_BOX, "MAX"))
        self.assertIsNotNone(cls._ocr_button_box(task, detail, commission.POTION_DETAIL_USE_BOX, "使用"))

    def test_reward_popup_matches_monthly_card_claim_template(self):
        import cv2
        import numpy as np
        from garden_pilot.ap.assets import ASSETS_DIR

        template_path = ASSETS_DIR / "templates" / "claim_popup_1920x1080_936_402.png"
        template = cv2.imdecode(np.fromfile(str(template_path), dtype=np.uint8), cv2.IMREAD_COLOR)
        reward = load_frame("ap_potion_reward")
        detail = load_frame("ap_potion_detail")
        hit = cv2.matchTemplate(reward, template, cv2.TM_CCOEFF_NORMED).max()
        self.assertGreaterEqual(hit, 0.97)
        self.assertLess(cv2.matchTemplate(detail, template, cv2.TM_CCOEFF_NORMED).max(), 0.97)


class PotionReplay(commission.CommissionDailyTask):
    """限时体力药流程脚本回放：状态字符串作帧，OCR 按区域返回脚本文字。"""

    def __init__(self, mode="full"):
        self.mode = mode
        self.state = "page"
        self.selected = 1
        self.power_after = 137
        self.info = {}
        self.logs = []
        self.clicks = []
        self.popup_closed = 0
        self._time = 100.0

    @property
    def width(self):
        return 1920

    @property
    def height(self):
        return 1080

    @staticmethod
    def _box(name, x=100, y=100, w=20, h=20):
        return Box(x, y, w, h, name=name)

    @staticmethod
    def _box_is(box, bounds):
        return all(abs(float(a) - float(b)) < 0.002 for a, b in zip(box, bounds))

    def box_of_screen(self, x=0, y=0, to_x=1.0, to_y=1.0, **kwargs):
        return (round(x, 3), round(y, 3), round(to_x, 3), round(to_y, 3))

    def active_time(self):
        return self._time

    def sleep(self, timeout):
        self._time += float(timeout)

    def is_loading_screen(self, frame):
        return False

    def _record_phase(self, name):
        pass

    def log_info(self, message):
        self.logs.append(str(message))

    def log_warning(self, message):
        self.logs.append(str(message))

    def loop(self, time_out=10.0, yield_frame=True, raise_if_time_out=True, **kwargs):
        start = self._time
        while self._time - start < time_out:
            self._time += 0.4
            yield self.state if yield_frame else None
        if raise_if_time_out is False or raise_if_time_out is None:
            return
        if isinstance(raise_if_time_out, Exception):
            raise raise_if_time_out
        if isinstance(raise_if_time_out, type) and issubclass(raise_if_time_out, Exception):
            raise raise_if_time_out("Loop time out.")
        raise TimeoutError("Loop time out.")

    def _ui_page_appear_in_frame(self, page, frame):
        if self.mode == "hint_only":
            return False
        return page is page_claim_popup and frame == "reward"

    def ocr(self, box=None, frame=None, **kwargs):
        state = frame
        if state == "reward" and self._box_is(box, commission.POTION_REWARD_HINT_BOX):
            return [self._box("点击下方空白处关闭", 870, 796, 178, 26)]
        if state in ("dialog", "dialog_after"):
            if self._box_is(box, commission.POTION_DIALOG_HEADER_BOX):
                return [self._box("恢复原初之流", 404, 286, 142, 28)]
            if self._box_is(box, commission.POTION_DIALOG_COUNTS_BOX):
                if state == "dialog":
                    return [
                        self._box("2", 782, 535),
                        self._box("2", 945, 533),
                        self._box("7495", 1089, 530, 51, 26),
                    ]
                return [self._box("2", 865, 534), self._box("7495", 1008, 530, 51, 26)]
            if self._box_is(box, commission.POTION_DIALOG_DESC_BOX):
                limited = (
                    state == "dialog"
                    and self.mode != "wrong_desc"
                    and self.selected == (2 if self.mode == "slot2" else 1)
                )
                text = (
                    "使用【凝萃原初水滴】恢复60点原初之流"
                    if limited
                    else "使用【原初水滴】恢复60点原初之流"
                )
                return [self._box(text, 741, 606, 422, 27)]
            if self._box_is(box, commission.POTION_DIALOG_BUTTONS_BOX):
                return [self._box("取消", 1075, 734, 48, 28), self._box("使用", 1372, 732, 49, 31)]
            if self._box_is(box, commission.POTION_DIALOG_POWER_BOX):
                power = "16/300" if state == "dialog" else f"{self.power_after}/300"
                return [self._box(power, 1784, 27, 85, 33)]
            return []
        if state in ("detail", "detail_max"):
            if self._box_is(box, commission.POTION_DETAIL_TITLE_BOX):
                title = "原初水滴" if self.mode == "wrong_title" else "凝萃原初水滴"
                return [self._box(title, 821, 367, 156, 31)]
            if self._box_is(box, commission.POTION_DETAIL_OWNED_BOX):
                return [self._box("拥有数量", 388, 340, 63, 20), self._box("2", 390, 358, 16, 22)]
            if self._box_is(box, commission.POTION_DETAIL_INPUT_BOX):
                value = "2" if state == "detail_max" and self.mode != "mismatch" else "1"
                return [self._box(value, 1002, 672, 19, 27)]
            if self._box_is(box, commission.POTION_DETAIL_MAX_BOX):
                return [self._box("MAX", 1169, 677, 31, 15)]
            if self._box_is(box, commission.POTION_DETAIL_USE_BOX):
                return [self._box("使用", 1342, 671, 47, 26)]
        return []

    def click(self, x=-1, y=-1, *args, **kwargs):
        self._time += 0.05
        if isinstance(x, tuple) and len(x) == 4:
            if self.state == "reward":
                self.state = "dialog_after"
                self.popup_closed += 1
                self.clicks.append("safe_box")
            return True
        if isinstance(x, Box):
            name = str(x.name)
            if name == "使用":
                if self.state == "dialog":
                    self.clicks.append("main_use")
                    self.state = "detail"
                elif self.state == "detail_max":
                    self.clicks.append("detail_use")
                    self.state = "reward"
                else:
                    self.clicks.append(f"use_{self.state}")
            elif name == "MAX":
                self.clicks.append("max")
                if self.mode != "mismatch":
                    self.state = "detail_max"
            elif name == "取消":
                self.clicks.append("cancel")
                self.state = "page"
            return True
        x, y = float(x), float(y)
        if abs(x - commission.STAMINA_PLUS_POINT[0]) < 0.005 and abs(y - commission.STAMINA_PLUS_POINT[1]) < 0.005:
            self.clicks.append("plus")
            self.state = "dialog_after" if self.mode == "no_limited" else "dialog"
            self.selected = 1
            return True
        if self.state == "dialog" and abs(y - commission.POTION_ITEM_CLICK_Y) < 0.02:
            self.clicks.append("slot")
            self.selected = 1 if x < 865 / 1920 else (2 if x < 1035 / 1920 else 3)
            return True
        if abs(x - commission.POTION_DETAIL_CLOSE_POINT[0]) < 0.005:
            if self.state in ("detail", "detail_max"):
                self.clicks.append("detail_close")
                self.state = "dialog"
            return True
        if abs(x - commission.POTION_MAIN_CANCEL_POINT[0]) < 0.005 and self.state in ("dialog", "dialog_after"):
            self.clicks.append("cancel_fallback")
            self.state = "page"
            return True
        if abs(x - commission.POTION_MAIN_USE_POINT[0]) < 0.005 and self.state == "dialog":
            self.clicks.append("main_use_fallback")
            self.state = "detail"
            return True
        if abs(x - commission.POTION_DETAIL_MAX_POINT[0]) < 0.005 and self.state == "detail":
            self.clicks.append("max_fallback")
            if self.mode != "mismatch":
                self.state = "detail_max"
            return True
        if abs(x - commission.POTION_DETAIL_USE_POINT[0]) < 0.005 and self.state == "detail_max":
            self.clicks.append("detail_use_fallback")
            self.state = "reward"
            return True
        self.clicks.append("other")
        return True


class LimitedPotionFlowTests(unittest.TestCase):
    def test_full_flow_uses_limited_potion_and_closes_reward_like_monthly_card(self):
        task = PotionReplay("full")
        self.assertTrue(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertEqual(task.popup_closed, 1)
        self.assertEqual(
            task.clicks,
            ["plus", "slot", "main_use", "max", "detail_use", "safe_box", "cancel"],
        )
        self.assertEqual(task.info["限时体力药"], "凝萃原初水滴 ×2：原初之流 16 → 137")
        self.assertTrue(any("已使用" in line for line in task.logs))

    def test_reward_popup_ocr_hint_fallback_closes_at_safe_box(self):
        task = PotionReplay("hint_only")
        self.assertTrue(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertEqual(task.popup_closed, 1)
        self.assertIn("safe_box", task.clicks)
        self.assertEqual(task.clicks[-1], "cancel")

    def test_slot_scan_confirms_desc_before_using(self):
        task = PotionReplay("slot2")
        self.assertTrue(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertEqual(task.clicks.count("slot"), 2)
        self.assertLess(task.clicks.index("slot"), task.clicks.index("main_use"))
        self.assertLess(max(i for i, c in enumerate(task.clicks) if c == "slot"), task.clicks.index("main_use"))

    def test_no_limited_potion_cancels_without_using_anything(self):
        task = PotionReplay("no_limited")
        self.assertFalse(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertEqual(task.clicks[-1], "cancel")
        self.assertNotIn("main_use", task.clicks)
        self.assertNotIn("max", task.clicks)
        self.assertNotIn("detail_use", task.clicks)
        self.assertNotIn("safe_box", task.clicks)
        self.assertNotIn("限时体力药", task.info)
        self.assertTrue(any("没有凝萃原初水滴" in line for line in task.logs))

    def test_wrong_desc_name_never_selects_or_uses(self):
        task = PotionReplay("wrong_desc")
        self.assertFalse(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertNotIn("main_use", task.clicks)
        self.assertEqual(task.clicks[-1], "cancel")

    def test_max_count_mismatch_aborts_without_clicking_detail_use(self):
        task = PotionReplay("mismatch")
        self.assertFalse(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertNotIn("detail_use", task.clicks)
        self.assertNotIn("use_detail", task.clicks)
        self.assertNotIn("safe_box", task.clicks)
        self.assertGreaterEqual(task.clicks.count("max"), 2)
        self.assertIn("detail_close", task.clicks)
        self.assertEqual(task.clicks[-1], "cancel")
        self.assertTrue(any("不一致" in line for line in task.logs))

    def test_non_limited_detail_title_aborts_without_using(self):
        task = PotionReplay("wrong_title")
        self.assertFalse(task._use_limited_potion())
        self.assertEqual(task.state, "page")
        self.assertNotIn("max", task.clicks)
        self.assertNotIn("detail_use", task.clicks)
        self.assertIn("detail_close", task.clicks)
        self.assertEqual(task.clicks[-1], "cancel")


class PotionEnterReplay(EnterDailyReplay):
    def __init__(self, desired, selections, frames, power=None):
        super().__init__(desired, selections, frames)
        self._limited_potion_checked = False
        self.potion_calls = 0
        self._power_value = power

    def _use_limited_potion(self):
        self.potion_calls += 1
        self._limited_potion_checked = True
        return True

    def _read_power(self, frame, bounds):
        return self._power_value


class LimitedPotionEntryTests(unittest.TestCase):
    def test_enter_daily_uses_potion_once_before_solo_challenge(self):
        task = PotionEnterReplay(0, [], ["detail", "detail", "team"])
        self.assertIs(task._enter_daily("page", ["千锤百炼"], "daily_material"), False)
        self.assertEqual(task.potion_calls, 1)
        self.assertEqual(task.clicks, ["solo"])

    def test_low_power_entry_returns_insufficient_without_solo(self):
        task = PotionEnterReplay(0, [], ["detail", "detail"], power=16)
        result = task._enter_daily("page", ["千锤百炼"], "daily_material", require_power=True)
        self.assertEqual(result, commission.POWER_INSUFFICIENT)
        self.assertEqual(task.potion_calls, 1)
        self.assertEqual(task.clicks, [])

    def test_low_power_entry_clicks_solo_after_potion_raises_power(self):
        task = PotionEnterReplay(0, [], ["detail", "detail", "team"], power=137)
        self.assertIs(
            task._enter_daily("page", ["千锤百炼"], "daily_material", require_power=True),
            False,
        )
        self.assertEqual(task.clicks, ["solo"])

    def test_rotation_low_power_tries_potion_once_without_advancing(self):
        with tempfile.TemporaryDirectory() as folder:
            task = RotationReplay(
                ["无惧之战砧", "凋零的挽歌"], "", Path(folder) / "rotation.json", 16
            )
            task.run()
            self.assertEqual(task.fought, [])
            self.assertEqual(task.potion_attempts, 1)


class RunGatingReplay(commission.CommissionDailyTask):
    commission_name = "银光闪闪"
    commission_type = "daily_material"

    def __init__(self, powers):
        self.config = {}
        self.info = {}
        self._powers = iter(powers)
        self.calls = []
        self.pages = []

    def _get_power(self):
        return next(self._powers)

    def _run_preview(self):
        pass

    def run_once(self, previous=None, *, potion_only=False):
        self.calls.append("potion" if potion_only else "run")
        self._limited_potion_checked = True

    def ui_ensure(self, page):
        self.pages.append(page)
        return True


class LimitedPotionRunLoopTests(unittest.TestCase):
    def test_low_power_start_attempts_potion_once_then_continues(self):
        task = RunGatingReplay([16, 137, 107, 17])
        task.run()
        self.assertEqual(task.calls, ["potion", "run", "run"])

    def test_low_power_without_potion_stops_after_single_attempt(self):
        task = RunGatingReplay([16, 16])
        task.run()
        self.assertEqual(task.calls, ["potion"])

    def test_normal_power_does_not_enter_potion_only_path(self):
        task = RunGatingReplay([60, 30, 0])
        task.run()
        self.assertEqual(task.calls, ["run", "run"])
