"""白银之城：旅馆三档模式、自动按精力领奖、12/12 房号识别、周状态与兜底口径的离线回归。"""

from datetime import datetime
from types import SimpleNamespace
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from garden_pilot import weekly
from garden_pilot.sp import engine_config, hotel_state, runtime
from garden_pilot.sp.settings import SpSettings, daily_actions

engine_config.prepare_paths()
from garden_pilot.sp.engine.daily_flow import failure
from garden_pilot.sp.engine.daily_observation import Balance
from garden_pilot.sp.engine.daily_flow.modules import hotel_bail, hotel_door, hotel_free, hotel_progress, hotel_walk
from garden_pilot.sp.engine.daily_flow.modules import hotel_reward as reward


class FakeJournal:
    def __init__(self):
        self.pending = None
        self.confirmed = []
        self.uncertain = []

    def assert_clear(self):
        if self.pending:
            raise RuntimeError('有待核验记录')

    def begin(self, plan):
        self.pending = 'tok'
        return 'tok'

    def confirm(self, token, evidence=''):
        self.pending = None
        self.confirmed.append((token, evidence))

    def withdraw_unsent(self, token):
        self.pending = None
        return True

    def mark_uncertain(self, token, reason=''):
        self.uncertain.append((token, reason))


def _claim_task():
    return SimpleNamespace(
        config={reward.special.CFG_CLAIM_REWARD: True}, info={},
        info_set=lambda k, v: None, sleep=lambda seconds: None,
    )


class HotelEntryEnergyTests(unittest.TestCase):
    def test_entry_reads_unique_energy_including_zero(self):
        import numpy as np

        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        for words, expected in ((["0/240"], 0), (["59 / 240+"], 59), (["60/240"], 60),
                                (["99/120"], 99), (["99/121"], None), (["45/240", "145/240"], None), ([], None)):
            boxes = [SimpleNamespace(name=t, x=400, y=60, width=120, height=48) for t in words]
            task = SimpleNamespace(ocr=lambda **kw: boxes)
            self.assertEqual(reward.entry_energy(frame, task), None if expected is None else
                             Balance(expected, 120 if words == ["99/120"] else 240))

    def _entry_fixture(self, label, readings):
        import numpy as np
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        task, native = Mock(config={"总超时（秒）": 1800}, info={}), Mock()
        self.lease = Mock(spec=["assert_valid"])
        self.journal = FakeJournal()
        task.ocr.return_value = []
        task.info_set.side_effect = task.info.__setitem__
        native.target = native.hwnd_window.hwnd
        task.executor.method.hwnd_window = native.hwnd_window
        task.next_frame.side_effect = (np.zeros((1080, 1920, 3), dtype=np.uint8) for _ in range(6))
        for owner, key, value in (
            (hotel, "check_key_runtime", None), (hotel, "CharacterRecognizer", None),
            (hotel.fight_icon, "visible", False), (hotel.hotel_cards, "picking", None),
            (hotel.hotel_cards, "cards_action", None), (hotel.hotel_special, "summary_exit", None),
            (hotel.hotel_special, "stop_reason", None), (hotel.hotel_roster, "roster_action", None),
            (hotel.hotel_door, "room_evidence", (None, None)),
            (hotel.hotel_entry, "entry_action", (label, (1518, 988))),
        ):
            self.enterContext(patch.object(owner, key, return_value=value))
        self.enterContext(patch.object(hotel.hotel_fight, "RoomPlayer")).return_value.step.return_value = {"page": "other"}
        self.enterContext(patch.object(hotel, "FrameGate")).return_value.accept.side_effect = lambda f, *a, **kw: f
        self.enterContext(patch.object(reward, "entry_energy", side_effect=[Balance(n, 240) if n is not None else None for n in readings]))
        return task, native

    def test_short_before_renewal_returns_home_without_entering_or_training(self):
        from garden_pilot.sp.engine.daily_flow import stop_outcome
        from garden_pilot.sp.engine.tasks.HotelTask import HotelTask
        from garden_pilot.sp import tasks

        task, native = self._entry_fixture("续订客房", [0, 0])
        task._return_home.side_effect = lambda *a, **kw: HotelTask._return_home(task, *a, **kw)
        with patch.object(hotel_bail, "go_home") as home:
            message = HotelTask.run_flow(task, native, self.lease, self.journal)
        home.assert_called_once()
        native.click_client.assert_not_called()
        native.activity_keys.assert_not_called()
        self.assertIn("已跳过旅馆", message)
        outcome = stop_outcome.hotel_result("旅馆", message, task.info, stop_outcome.Run())
        self.assertEqual(outcome.kind, failure.Kind.FINISHED)
        task.info["结果"] = outcome.headline()
        logs = []
        with patch.object(hotel_state, "record_result") as record:
            result = runtime._hotel_outcome({"ok": True, "info": task.info}, SpSettings(hotel_mode="weekly"), logs.append)
        record.assert_not_called()
        self.assertTrue(result["ok"] and task.info["已安全返回"])
        self.assertNotIn("旅馆需补跑历练", task.info)
        self.assertTrue(any("精力 0" in line for line in logs))
        runner = Mock(key="sp_hotel")
        runner.stopped.return_value = False
        with patch.object(tasks, "load_settings"), patch.object(tasks, "run_sp_task", return_value=result):
            tasks.SpHotelTask.run(runner)
        self.assertEqual(runner.result_state, "empty")
        runner._run_follow_up_training.assert_not_called()

    def test_short_before_registration_never_clicks(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        task, native = self._entry_fixture("登记入住难度IV", [59, 59])
        receipt = hotel_progress.HotelRound()
        hotel.run_hotel(task, native, self.lease, self.journal, receipt)
        self.assertEqual(receipt.entry_short, 59)
        self.assertFalse(receipt.complete)
        native.click_client.assert_not_called()

    def test_recovery_to_60_allows_registration(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        task, native = self._entry_fixture("登记入住难度IV", [59, 60])
        native.click_client.side_effect = StopIteration("确认派发")
        with self.assertRaisesRegex(StopIteration, "确认派发"):
            hotel.run_hotel(task, native, self.lease, self.journal)
        self.assertIn("60/240", task.info["旅馆入场精力"])
        self.assertNotIn("旅馆跳过", task.info)

    def test_unreadable_balance_does_not_mean_zero(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        task, native = self._entry_fixture("登记入住难度IV", [None] * 4)
        native.click_client.side_effect = StopIteration("确认派发")
        with self.assertRaisesRegex(StopIteration, "确认派发"):
            hotel.run_hotel(task, native, self.lease, self.journal)
        self.assertIn("未读到稳定", task.info["旅馆入场精力"])

    def test_reconnect_invalidates_first_low_reading(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        task, native = self._entry_fixture("登记入住难度IV", [59, 59, 60])
        native.click_client.side_effect = StopIteration("确认派发")
        with patch.object(hotel, "recoveries", side_effect=lambda: int(task.next_frame.call_count >= 2)), \
                self.assertRaisesRegex(StopIteration, "确认派发"):
            hotel.run_hotel(task, native, self.lease, self.journal)
        self.assertIn("60/240", task.info["旅馆入场精力"])

    def test_return_home_failure_cannot_be_treated_as_a_safe_skip(self):
        from garden_pilot.sp.engine.tasks.HotelTask import HotelTask

        task = Mock(info={})
        task.info_set.side_effect = task.info.__setitem__
        with patch.object(hotel_bail, "go_home", side_effect=hotel_bail.BailFailed("未确认大世界")):
            message = HotelTask._return_home(task, Mock(), Mock(), Mock(), "低精力", skipped=True)
        self.assertIn("旅馆兜底失败", task.info)
        self.assertNotEqual(failure.known_cause(message).kind, failure.Kind.FINISHED)


class HotelDoorTests(unittest.TestCase):
    def test_chest_direction_hint_is_short_lived_and_never_authorizes_interaction(self):
        marker = hotel_walk.Door("住宿激励", 960, 300, 18)
        for now, here, tracked in ((10.5, True, True), (12, True, False), (10.5, False, False)):
            walker = hotel_walk.ChestSearch(allow_missing=False, hint=(10, marker))
            choice = walker.decide(hotel_walk.Look(now, 1, full=True, here=here))
            self.assertEqual(walker.goal is not None, tracked)
            self.assertNotEqual(choice.action, hotel_walk.ARRIVED)

    def test_late_chest_marker_leaves_time_to_approach(self):
        marker = hotel_walk.Door("住宿激励", 960, 300, 18)
        for allow_missing in (True, False):
            walker = hotel_walk.ChestSearch(allow_missing=allow_missing)
            walker.decide(hotel_walk.Look(0, 1, full=True))
            walker.decide(hotel_walk.Look(55, 2, doors=(marker,), full=True))
            self.assertTrue(walker.found)
            self.assertEqual(walker.seconds, 75)
            result = walker.decide(hotel_walk.Look(65, 3, prompt=True))
            self.assertEqual(result.action, hotel_walk.ARRIVED)

    def test_chest_search_is_bounded_and_other_walkers_keep_their_limits(self):
        marker = hotel_walk.Door("住宿激励", 960, 300, 18)
        walker = hotel_walk.ChestSearch(allow_missing=False)
        for index, t in enumerate((0, 55, 71, 79)):
            walker.decide(hotel_walk.Look(t, index, doors=(marker,), full=True))
        self.assertEqual(walker.seconds, 80)
        self.assertEqual(walker.decide(hotel_walk.Look(81, 4, prompt=True)).action, hotel_walk.STOP)
        for walker in (hotel_walk.ChestSearch(), hotel_walk.DoorWalker(), hotel_walk.ThingWalker("退房离店", 60)):
            walker.decide(hotel_walk.Look(0, 1))
            self.assertEqual(walker.decide(hotel_walk.Look(61, 2)).action, hotel_walk.STOP)

    def test_final_room_bare_counter_with_boss_title(self):
        # 实录 OCR：首领房「进度」被大字「首领战斗」盖住读成「进关领战斗」，只剩 12/12。
        self.assertEqual(
            hotel_door.parse_progress(("进关领战斗", "12/12", "1060", "辉煌岁月层级难度IV")),
            (12, 12),
        )
        self.assertEqual(hotel_door.parse_progress(("进度", "5/12", "辉煌岁月层级难度IV")), (5, 12))
        self.assertEqual(hotel_door.parse_progress(("进度3/8", "辉煌岁月层级难度III")), (3, 8))

    def test_bare_counter_requires_hotel_shape(self):
        self.assertIsNone(hotel_door.parse_progress(("10/10", "辉煌岁月层级难度IV")))  # 战斗计数不是房号
        self.assertIsNone(hotel_door.parse_progress(("12/12", "1060")))  # 没有层级 HUD
        self.assertIsNone(hotel_door.parse_progress(("进度", "13/12", "辉煌岁月层级难度IV")))

    def test_tight_counter_text(self):
        self.assertEqual(hotel_door._counter_text("进领占12/12"), (12, 12))
        self.assertEqual(hotel_door._counter_text("12/12"), (12, 12))
        self.assertEqual(hotel_door._counter_text("进度5/12"), (5, 12))
        self.assertEqual(hotel_door._counter_text("进度3/8"), (3, 8))
        self.assertIsNone(hotel_door._counter_text("10/10"))
        self.assertIsNone(hotel_door._counter_text("进度13/12"))


class AutoRewardTests(unittest.TestCase):
    def test_choose_multiple_thresholds(self):
        self.assertEqual(reward.choose_multiple(240), reward.special.REWARD_MULT_DOUBLE)
        self.assertEqual(reward.choose_multiple(120), reward.special.REWARD_MULT_DOUBLE)
        self.assertEqual(reward.choose_multiple(119), reward.special.REWARD_MULT_SINGLE)
        self.assertEqual(reward.choose_multiple(60), reward.special.REWARD_MULT_SINGLE)
        self.assertIsNone(reward.choose_multiple(59))
        self.assertIsNone(reward.choose_multiple(None))
        self.assertEqual(reward.MIN_COST, 60)

    def _texts(self, frame, task, box):
        if box == reward.BODY:
            return '消耗精力获得住宿激励'
        if box == reward.GIVE_UP:
            return '放弃'
        return ''

    @patch.object(reward, 'popup', return_value=True)
    def test_detect_offer_auto_selects_by_energy(self, _popup):
        calls = []

        def read_offer(frame, task, multiple):
            calls.append(multiple)
            cost = reward.BUTTONS[multiple][0]
            return reward.Offer(*reward.energy(frame, task), cost, (10, 20), multiple)

        with patch.object(reward, '_text', side_effect=self._texts), \
                patch.object(reward, 'read_offer', side_effect=read_offer):
            with patch.object(reward, 'energy', return_value=Balance(120, 240)):
                offer = reward.detect_offer('f', None)
            self.assertIsInstance(offer, reward.Offer)
            self.assertEqual(offer.multiple, reward.special.REWARD_MULT_DOUBLE)
            self.assertEqual(offer.cost, 120)
            with patch.object(reward, 'energy', return_value=Balance(119, 240)):
                offer = reward.detect_offer('f', None)
            self.assertEqual(offer.multiple, reward.special.REWARD_MULT_SINGLE)
            self.assertEqual(offer.cost, 60)
            with patch.object(reward, 'energy', return_value=Balance(59, 240)):
                offer = reward.detect_offer('f', None)
            self.assertEqual(offer, reward.Short(59, 240))
            with patch.object(reward, 'energy', return_value=None):
                self.assertIsNone(reward.detect_offer('f', None))
        self.assertEqual(calls, [reward.special.REWARD_MULT_DOUBLE, reward.special.REWARD_MULT_SINGLE])

    @patch.object(reward, 'popup', return_value=True)
    def test_detect_offer_rejects_stale_multiple(self, _popup):
        def read_offer(frame, task, multiple):
            return reward.Offer(130, 240, 60, (10, 20), multiple)  # 130 实际应选双倍

        with patch.object(reward, '_text', side_effect=self._texts), \
                patch.object(reward, 'read_offer', side_effect=read_offer), \
                patch.object(reward, 'energy', return_value=Balance(119, 240)):
            self.assertIsNone(reward.detect_offer('f', None))

    def test_claim_once_short_below_60(self):
        journal = FakeJournal()
        with patch.object(reward, 'detect_offer', return_value=reward.Short(40, 240)):
            spent, problem = reward.claim_once(_claim_task(), SimpleNamespace(), journal, lambda: object(), lambda: None)
        self.assertIsNone(spent)
        self.assertEqual(problem, '精力 40 不够单倍的 60，未领取住宿激励')
        self.assertEqual(journal.confirmed, [])

    def test_claim_once_auto_double(self):
        journal = FakeJournal()
        clicks = []
        native = SimpleNamespace(click_client=lambda name, point, before: (before(), clicks.append((name, point))))

        def text(frame, task, box):
            return '已获得' if box == reward.RECEIVED else ''

        with patch.object(reward, 'detect_offer', return_value=reward.Offer(240, 240, 120, (1355, 760), '双倍领取')), \
                patch.object(reward, 'energy', return_value=Balance(120, 240)), \
                patch.object(reward, '_text', side_effect=text):
            spent, problem = reward.claim_once(_claim_task(), native, journal, lambda: object(), lambda: None)
        self.assertEqual((spent, problem), (120, ''))
        self.assertEqual(clicks, [('hotel_双倍领取', (1355, 760))])
        self.assertEqual(len(journal.confirmed), 1)
        self.assertIsNone(journal.pending)

    def test_claim_once_requires_authorization(self):
        task = SimpleNamespace(config={}, info={}, info_set=lambda k, v: None)
        with self.assertRaises(RuntimeError):
            reward.claim_once(task, SimpleNamespace(), FakeJournal(), lambda: object(), lambda: None)


class HotelProgressAndFreeTests(unittest.TestCase):
    def test_points_level_requires_a_whole_label(self):
        for text in ("Lv.1", "lv 2", "LV. 18", "L v . 19", "●Lv.9"):
            self.assertTrue(hotel_free._points_level(text))
        for text in ("", "Lv.", "12", "Lv.2/3", "购买Lv.1", "●9", "●Lv.9/10", "●●Lv.9"):
            self.assertFalse(hotel_free._points_level(text))

    def test_unreadable_points_level_saves_evidence_without_clicking(self):
        task = _claim_task()
        task.info_set = task.info.__setitem__
        task.screenshot = Mock()
        native, journal, frame = Mock(), Mock(), object()
        journal.for_module.return_value.has_pending.return_value = False
        dots = {hotel_free.WEEKLY: False, hotel_free.POINTS: True}
        with patch.object(hotel_free, "lobby", return_value=dots), \
                patch.object(hotel_free, "_difficulty", return_value=None), \
                patch.object(hotel_free, "can_close", return_value=False), \
                patch.object(hotel_free, "_text", return_value="L?") as ocr:
            note = hotel_free.collect(task, native, journal, lambda: frame, lambda: None)
        self.assertGreater(ocr.call_count, 1)
        self.assertIn("积分兑换入口没认准", note)
        self.assertIn("L?", task.info["旅馆积分入口识别"])
        task.screenshot.assert_called_once_with(name="旅馆积分入口未识别", frame=frame)
        native.click_client.assert_not_called()
        journal.for_module.return_value.begin.assert_not_called()

    def test_round_completion_with_short_final_room(self):
        receipt = hotel_progress.HotelRound(
            won={(5, 12), (12, 12)},
            claimed={(5, 12): 120},
            short_rooms={(12, 12)},
            short='精力 40 不够单倍的 60，未领取住宿激励',
            left=True,
        )
        self.assertTrue(receipt.complete)
        # 5/12 中途放弃（住宿中止退出）不算完成一整轮。
        aborted = hotel_progress.HotelRound(
            won={(5, 12)}, short_rooms={(5, 12)}, left=True, aborted=True,
            short='精力 40 不够单倍的 60，未领取住宿激励',
        )
        self.assertFalse(aborted.complete)
        self.assertFalse(hotel_progress.HotelRound(won={(5, 12)}, left=True).complete)
        self.assertTrue(hotel_progress.HotelRound().resumed is False)

    def test_parse_weekly_progress(self):
        self.assertEqual(hotel_free.parse_weekly_progress('每周报酬2700/3000'), 2700)
        self.assertEqual(hotel_free.parse_weekly_progress('功绩进度 3000 /3000'), 3000)
        self.assertEqual(hotel_free.parse_weekly_progress('27003000'), 2700)  # OCR 漏斜杠
        self.assertEqual(hotel_free.parse_weekly_progress('0/3000'), 0)
        self.assertIsNone(hotel_free.parse_weekly_progress('每周报酬'))
        self.assertIsNone(hotel_free.parse_weekly_progress('3500/3000'))
        self.assertEqual(hotel_free.WEEKLY_DONE_STATES, hotel_state.WEEKLY_DONE_STATES)
        self.assertEqual(hotel_free.WEEKLY_MAX, hotel_state.WEEKLY_MAX_PROGRESS)


class OutcomeClassificationTests(unittest.TestCase):
    def test_failed_free_reward_warns_without_replaying_completed_hotel(self):
        logs = []
        info = {"结果": "旅馆｜已结束：旅馆已完成，积分兑换入口没认准，未领取｜建议：无需操作",
                "旅馆每周报酬": "已领取", "旅馆积分兑换": "入口没认准，未领取"}
        result = runtime._hotel_outcome({"ok": True, "info": info}, SpSettings(hotel_mode="off"), logs.append)
        self.assertTrue(result["ok"] and info["已安全返回"])
        self.assertNotIn("旅馆需补跑历练", info)
        self.assertNotIn("无需操作", info["任务结果"])
        self.assertEqual(len(logs), 1)
        self.assertIn("警告：", logs[0])
        self.assertIn("积分兑换", logs[0])

    def test_new_hotel_messages_are_recognized(self):
        short = '旅馆中止：住宿激励精力不足，已放弃本局并退出（精力 40 不够单倍的 60，未领取住宿激励）'
        cause = failure.known_cause(short)
        self.assertIsNotNone(cause)
        self.assertIs(cause.kind, failure.Kind.FINISHED)

        done = failure.known_cause('旅馆已完成，无。住宿激励已领取 2 次。已退回大世界。')
        self.assertIs(done.kind, failure.Kind.FINISHED)

        saved = failure.known_cause('旅馆未能继续：未确认旅馆下一步，已停止输入。请检查当前界面。；已保留进度并退回大世界')
        self.assertIs(saved.kind, failure.Kind.STOPPED)
        self.assertIn('已保留进度并退回大世界', saved.reason)
        home = failure.known_cause('旅馆未能继续：选牌页没有进展，已停止输入。；已退回大世界')
        self.assertIs(home.kind, failure.Kind.STOPPED)
        self.assertIn('已退回大世界', home.reason)
        failed = failure.known_cause(
            '旅馆未能继续：未确认旅馆下一步，已停止输入。；保留进度和退回大世界都失败（点击「保留进度」后未回到旅馆页面）')
        self.assertIs(failed.kind, failure.Kind.STOPPED)
        self.assertIn('保留进度和退回大世界都失败', failed.reason)
        stuck = failure.known_cause('旅馆已完成，但未能退回大世界：退回大世界失败：没有认出能退回大世界的画面')
        self.assertIs(stuck.kind, failure.Kind.TIMEOUT)
        self.assertFalse(stuck.kind.value in ('已结束', '已核验'))


class StateAndConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_dir = hotel_state.LOG_DIR
        self._old_done = weekly.weekly_done
        hotel_state.LOG_DIR = Path(self._tmp.name)

    def tearDown(self):
        hotel_state.LOG_DIR = self._old_dir
        weekly.weekly_done = self._old_done
        self._tmp.cleanup()

    def test_weekly_reward_keeps_today_flow_until_reset(self):
        from garden_pilot.sp.ui.daily import SpDailyRunPage
        from garden_pilot.modules.sp import SpModule
        settings = SpSettings(hotel_mode="weekly", extra_tasks=["sp_mail"],
                              claim_reputation=False, claim_achievement=False,
                              training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"})
        morning = datetime(2026, 12, 29, 8)
        with patch.object(weekly, "weekly_due", return_value=False), \
                patch.object(weekly, "weekly_done", return_value=False):
            before = daily_actions(settings, morning)
            self.assertEqual(before, ["sp_hotel", "sp_mail"])
            hotel_state.record_result(progress=3000, weekly_status="已领取", settings=settings, moment=morning)
            for now in (morning, datetime(2026, 12, 30, 4, 59)):
                self.assertEqual(daily_actions(settings, now), before)
            page = SimpleNamespace(_daily_done=lambda: {"sp_hotel": "08:00"}, result_keys=SpDailyRunPage.result_keys)
            self.assertEqual(SpDailyRunPage.remaining_daily_keys(page, before), ["sp_mail"])
            with patch("garden_pilot.sp.settings.load_settings", return_value=settings), \
                    patch.object(weekly, "logical_date", return_value=morning.date()), \
                    patch("garden_pilot.daily_progress.done_steps", return_value=page._daily_done()):
                self.assertEqual(SpModule().daily_actions(), ["sp_mail"])
            self.assertEqual(daily_actions(settings, datetime(2026, 12, 30, 5)),
                             ["sp_weekly_review", "sp_daily", "sp_mail"])

    def test_daily_actions_uses_real_state(self):
        weekly.weekly_done = lambda key, moment=None: False
        base = SpSettings(
            hotel_mode="daily", extra_tasks=[], claim_reputation=False, claim_achievement=False,
            training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"},
        )
        monday = datetime(2026, 12, 28, 10, 0)
        old_due = weekly.weekly_due
        weekly.weekly_due = lambda key, moment=None: False
        try:
            self.assertEqual(daily_actions(base, monday), ["sp_hotel"])
            # 达标日：日常模式仍每天跑旅馆；次日重案回顾未完成 → 重案回顾日不排旅馆。
            self.assertTrue(hotel_state.record_result(
                progress=3000, weekly_status="已领取", settings=base, moment=monday))
            self.assertEqual(daily_actions(base, monday), ["sp_hotel"])
            tuesday = datetime(2026, 12, 29, 10, 0)
            actions = daily_actions(base, tuesday)
            self.assertNotIn("sp_hotel", actions)
            self.assertEqual(actions[0], "sp_weekly_review")
            # 重案回顾完成后恢复旅馆接管。
            weekly.weekly_done = lambda key, moment=None: key == "sp_weekly_review"
            self.assertEqual(daily_actions(base, tuesday)[0], "sp_hotel")
            # 周常模式达标后恢复正常每日（重案回顾 + 历练）。
            weekly.weekly_done = lambda key, moment=None: False
            weekly_settings = SpSettings(
                hotel_mode="weekly", extra_tasks=[], claim_reputation=False, claim_achievement=False,
                training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"},
            )
            self.assertEqual(daily_actions(weekly_settings, tuesday), ["sp_weekly_review", "sp_daily"])
        finally:
            weekly.weekly_due = old_due

    def test_hotel_config_modes(self):
        off = runtime.hotel_config(SpSettings(
            hotel_mode="off", hotel_run_count=3, hotel_claim_reward=True,
            hotel_four_floor=True, hotel_free=False,
        ))
        self.assertEqual(off["接管策略"], "关闭")
        self.assertEqual(off["刷取次数"], 3)
        self.assertTrue(off["自动领取宝箱奖励"] and off["四层速刷"])
        self.assertFalse(off["领取旅馆免费奖励"])
        self.assertFalse(off["完成后返回大世界"])
        self.assertNotIn("领奖倍率", off)
        for mode, policy in (("weekly", "周常"), ("daily", "周常+日常")):
            guide = runtime.hotel_config(SpSettings(
                hotel_mode=mode, hotel_run_count=5, hotel_claim_reward=False,
                hotel_four_floor=True, hotel_free=False,
            ))
            self.assertEqual(guide["接管策略"], policy)
            self.assertEqual(guide["刷取次数"], 1)
            # 两项领奖设置解除锁定：接管模式下按勾选值原样传递。
            self.assertFalse(guide["自动领取宝箱奖励"] or guide["领取旅馆免费奖励"])
            self.assertFalse(guide["四层速刷"])
            self.assertTrue(guide["完成后返回大世界"])
            self.assertEqual(guide["每周报酬目标"], 3000)
            self.assertFalse(guide["本周已达标"])
            self.assertNotIn("领奖倍率", guide)
            chosen = runtime.hotel_config(SpSettings(
                hotel_mode=mode, hotel_claim_reward=True, hotel_free=True))
            self.assertTrue(chosen["自动领取宝箱奖励"] and chosen["领取旅馆免费奖励"])
        hotel_state.record_result(
            progress=3000, weekly_status="已领取", settings=SpSettings(hotel_mode="weekly"))
        daily = runtime.hotel_config(SpSettings(hotel_mode="daily"))
        self.assertTrue(daily["本周已达标"])
        self.assertEqual(daily["接管策略"], "周常+日常")

    def test_training_min_entry_energy(self):
        settings = SpSettings(training_target="日常筹备", training_dungeons={"日常筹备": "实战锻炼"})
        self.assertNotIn(runtime.TRAINING_MIN_ENTRY_KEY, runtime.daily_unified_config(settings, "daily"))
        reached = runtime.daily_unified_config(settings, "daily", min_entry_energy=60)
        self.assertEqual(reached[runtime.TRAINING_MIN_ENTRY_KEY], 60)
        from garden_pilot.sp.engine.daily_flow.modules import training_run

        self.assertEqual(training_run.MIN_ENTRY, runtime.TRAINING_MIN_ENTRY_KEY)
        self.assertEqual(training_run.minimum_entry(SimpleNamespace(config={})), 0)
        self.assertEqual(training_run.minimum_entry(SimpleNamespace(
            config={training_run.MIN_ENTRY: 60})), 60)

    def test_engine_fallback_states_match_runtime(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel

        self.assertEqual(
            (hotel.FALLBACK_SAVED, hotel.FALLBACK_HOME),
            runtime.HOTEL_FALLBACK_STATES,
        )
        self.assertEqual((hotel.POLICY_OFF, hotel.POLICY_WEEKLY, hotel.POLICY_DAILY),
                         ("关闭", "周常", "周常+日常"))
        self.assertTrue(callable(hotel_bail.save_and_home))
        self.assertTrue(callable(hotel_bail.quit_run))


class HotelRewardPickTests(unittest.TestCase):
    """旅馆登记前的通关奖励自选：位置规律、配置解析、弹窗状态机与登记流程插入点。"""

    def setUp(self):
        import numpy as np
        from garden_pilot.sp.engine.daily_flow.modules import hotel_reward_pick as rp

        self.np = np
        self.rp = rp

    def _task(self, config, *, state="", level=None):
        task = SimpleNamespace(
            config=config, info={}, ocr=lambda **_kwargs: (),
            info_set=lambda key, value: task.info.__setitem__(key, value),
        )
        if state:
            task._hotel_reward_state = state
        if level:
            task._hotel_reward_level = level
        return task

    def test_reward_tables_match_settings(self):
        from garden_pilot.sp.settings import (
            HOTEL_REWARD_CHARACTERS, HOTEL_REWARD_CHOICES, HOTEL_REWARD_COUNT, hotel_reward_label,
        )

        self.assertEqual(HOTEL_REWARD_COUNT, self.rp.PICK_COUNT)
        self.assertEqual(
            {level: tuple(names) for level, names in HOTEL_REWARD_CHOICES.items()},
            self.rp.LEVEL_REWARDS,
        )
        self.assertEqual(tuple(HOTEL_REWARD_CHOICES), tuple(self.rp.LEVEL_REWARDS))
        self.assertEqual(tuple(HOTEL_REWARD_CHARACTERS), tuple(HOTEL_REWARD_CHOICES))
        for level, names in self.rp.LEVEL_REWARDS.items():
            self.assertEqual(len(names), 7)
            self.assertEqual(len(set(names)), 7)
            self.assertEqual(len(HOTEL_REWARD_CHARACTERS[level]), 7)
        self.assertEqual(hotel_reward_label("辉煌岁月", "灰姑娘"), "灰姑娘/厄什栗")
        self.assertEqual(hotel_reward_label("窃语与秘辛", "变虫记"), "变虫记/馨西亚二世")
        self.assertEqual(hotel_reward_label("摩登时代", "杀死汝爱"), "杀死汝爱/边沁")

    def test_slot_index_and_selectable_by_level_and_tier(self):
        rp = self.rp
        expected = {
            "辉煌岁月": {"I": 0, "II": 1, "III": 2, "IV": 3, "V": 4, "VI": 5},
            "窃语与秘辛": {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6},
            "摩登时代": {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6},
        }
        for level, ranks in expected.items():
            for tier, rank in ranks.items():
                self.assertEqual(rp.effective_rank(level, tier), rank, (level, tier))
                self.assertEqual(rp.selectable(level, tier), rank >= 3, (level, tier))
                want = 7 - rank if rank >= 3 else None
                self.assertEqual(rp.slot_index(level, tier), want, (level, tier))
        self.assertEqual(rp.slot_index("辉煌岁月", "IV"), 4)
        self.assertEqual(rp.slot_index("辉煌岁月", "V"), 3)
        self.assertEqual(rp.slot_index("窃语与秘辛", "III"), 4)
        self.assertIsNone(rp.slot_index("不存在", "IV"))
        self.assertIsNone(rp.slot_index("辉煌岁月", "VII"))

    def test_parse_and_validate_picks(self):
        rp = self.rp
        raw = ('{"辉煌岁月": ["荒岛生存记", "莫戈街惨案"], "窃语与秘辛": ["变虫记", "少年的烦恼"], '
               '"摩登时代": ["杀死汝爱", "杀死汝爱"]}')
        self.assertEqual(rp.parse_picks(raw), {
            "辉煌岁月": ("荒岛生存记", "莫戈街惨案"),
            "窃语与秘辛": ("变虫记", "少年的烦恼"),
        })
        self.assertEqual(rp.parse_picks('{"辉煌岁月": ["不存在", "灰姑娘"]}'), {})
        self.assertEqual(rp.parse_picks('{"辉煌岁月": ["灰姑娘"]}'), {})
        self.assertEqual(rp.parse_picks("坏 json"), {})
        self.assertEqual(rp.parse_picks("辉煌岁月=灰姑娘,红舞鞋"), {"辉煌岁月": ("灰姑娘", "红舞鞋")})
        self.assertEqual(rp.parse_picks("灰姑娘,红舞鞋"), {})
        self.assertEqual(rp.parse_picks(None), {})
        task = self._task({"旅馆层级": "摩登时代", rp.CFG_PICKS: "雷霆之击,圣骑士之歌"})
        self.assertEqual(rp.picks_for(task, "摩登时代"), ("雷霆之击", "圣骑士之歌"))
        self.assertIsNone(rp.picks_for(task, "辉煌岁月"))
        self.assertTrue(rp.has_config(task))
        self.assertFalse(rp.has_config(self._task({})))

    def _refresh_frame(self, slot=None):
        np = self.np
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        if slot is not None:
            cx, _cy = self.rp.SLOT_CENTERS[slot - 1]
            y0, y1 = self.rp.SLOT_ROWS
            crop = frame[y0:y1, cx - 34:cx + 34]
            crop[:] = 28
            yy, xx = np.mgrid[0:crop.shape[0], 0:crop.shape[1]]
            dist = np.hypot(yy - crop.shape[0] / 2, xx - crop.shape[1] / 2)
            crop[(dist >= 10) & (dist <= 16)] = 92
        return frame

    def test_refresh_slot_detection_and_open_point(self):
        rp = self.rp
        for slot in (1, 2, 3, 4):
            self.assertEqual(rp.refresh_slot(self._refresh_frame(slot)), slot)
        self.assertIsNone(rp.refresh_slot(self._refresh_frame(None)))
        # 彩色图标（宝箱/卡面）不会被当成更换入口。
        colored = self._refresh_frame(4)
        cx, _ = rp.SLOT_CENTERS[3]
        colored[480:524:4, cx - 30:cx + 30:4] = (40, 170, 220)
        self.assertIsNone(rp.refresh_slot(colored))
        frame = self._refresh_frame(4)
        self.assertEqual(rp.open_point(frame, "辉煌岁月", "IV"), rp.SLOT_CENTERS[3])
        self.assertEqual(rp.open_point(self._refresh_frame(3), "辉煌岁月", "V"), rp.SLOT_CENTERS[2])
        self.assertEqual(rp.open_point(self._refresh_frame(2), "辉煌岁月", "IV"), rp.SLOT_CENTERS[1])
        self.assertEqual(rp.open_point(self._refresh_frame(None), "窃语与秘辛", "III"), rp.SLOT_CENTERS[3])
        self.assertIsNone(rp.open_point(frame, "辉煌岁月", "III"))
        self.assertIsNone(rp.open_point(frame, "窃语与秘辛", "II"))

    def _picker_frame(self, marked=()):
        np = self.np
        rp = self.rp
        frame = np.full((1080, 1920, 3), 17, dtype=np.uint8)
        spans = ((552, 655), (670, 773), (787, 891), (905, 1008),
                 (1022, 1126), (1140, 1243), (1258, 1361))
        for left, right in spans:
            frame[425:495, left:right + 1] = 45
        centers = rp.tile_centers(len(spans))
        for index in marked:
            cx, cy = centers[index]
            bx, by = cx - rp.BADGE_OFFSET[0], cy - rp.BADGE_OFFSET[1]
            frame[by - 10:by + 11, bx - 10:bx + 11] = 230
        return frame

    def test_tile_detection_marks_and_modal_actions(self):
        rp = self.rp
        frame = self._picker_frame((3, 4))
        spans = rp.tile_spans(frame)
        self.assertEqual(len(spans), 7)
        self.assertEqual(spans[0], (552, 655))
        centers = rp.tile_centers(7)
        self.assertEqual(centers[3], (956, 460))
        self.assertEqual(rp.marked_tiles(frame, centers),
                         (False, False, False, True, True, False, False))
        picks = ["荒岛生存记", "莫戈街惨案"]  # 下标 1、0
        config = {"旅馆层级": "辉煌岁月", rp.CFG_PICKS: '{"辉煌岁月": ["荒岛生存记", "莫戈街惨案"]}'}
        task = self._task(config, level="辉煌岁月")

        def texts(count, confirm):
            def read(_frame, _task, box):
                if box == rp.TITLE_BOX:
                    return "请选择通关奖励"
                if box == rp.COUNT_BOX:
                    return f"选择数量{count}/2"
                if box == rp.CONFIRM_BOX:
                    return confirm
                return ""
            return read

        # 旧选择不是目标两项 → 先清空。
        with patch.object(rp, "_text", side_effect=texts(2, "确认")):
            self.assertEqual(rp.entry_action(frame, task), (rp.CLEAR_LABEL, rp.TRASH_POINT))
        # 空选 → 点第一个目标奖励（只点一下，不长按）。
        empty = self._picker_frame()
        with patch.object(rp, "_text", side_effect=texts(0, "请先选择奖励")):
            self.assertEqual(rp.entry_action(empty, task),
                             (rp.PICK_PREFIX + picks[0], centers[1]))
        # 已选第一个目标 → 补选第二个。
        one = self._picker_frame((1,))
        with patch.object(rp, "_text", side_effect=texts(1, "请先选择奖励")):
            self.assertEqual(rp.entry_action(one, task),
                             (rp.PICK_PREFIX + picks[1], centers[0]))
        # 两项都选中且按钮变为「确认」→ 确认。
        both = self._picker_frame((0, 1))
        with patch.object(rp, "_text", side_effect=texts(2, "确认")):
            self.assertEqual(rp.entry_action(both, task), (rp.CONFIRM_LABEL, rp.CONFIRM_POINT))
        # 按钮还没变成「确认」或读数与勾选不一致 → 等下一帧。
        with patch.object(rp, "_text", side_effect=texts(2, "请先选择奖励")):
            self.assertIsNone(rp.entry_action(both, task))
        with patch.object(rp, "_text", side_effect=texts(1, "确认")):
            self.assertIsNone(rp.entry_action(both, task))
        # 不是该弹窗 / 未配置：没有动作。
        with patch.object(rp, "_text", return_value="其他页面"):
            self.assertIsNone(rp.entry_action(both, task))
        with patch.object(rp, "_text", side_effect=texts(2, "确认")):
            self.assertIsNone(rp.entry_action(both, self._task({})))

    def _registration_frame(self):
        np = self.np
        frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
        for x in (1510, 1700):
            frame[970:1006, x:x + 65] = 230
        return frame

    def test_registration_runs_reward_step_between_difficulty_and_checkin(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel_entry

        frame = self._registration_frame()
        picks = '{"辉煌岁月": ["荒岛生存记", "莫戈街惨案"], "窃语与秘辛": ["变虫记", "少年的烦恼"]}'

        def run(level, tier, config, task):
            with patch.object(hotel_entry.difficulty, "read_slots", return_value=(tier, tier)), \
                    patch.object(hotel_entry, "page_level", return_value=level), \
                    patch.object(hotel_entry, "_tier_title", return_value="难度" + tier), \
                    patch.object(hotel_entry, "_text", return_value="登记入住"), \
                    patch.object(hotel_entry.difficulty, "levels", return_value=(30, 100)):
                return hotel_entry._registration(frame, task)

        task = self._task({"旅馆难度": "难度 IV", self.rp.CFG_PICKS: picks})
        self.assertEqual(run("辉煌岁月", "IV", task.config, task),
                         (self.rp.OPEN_LABEL, self.rp.SLOT_CENTERS[3]))
        self.assertEqual(task._hotel_reward_level, "辉煌岁月")
        # 确认后回到登记页：记为已完成并继续登记入住，不再重复打开自选。
        task._hotel_reward_state = "confirming"
        self.assertEqual(run("辉煌岁月", "IV", task.config, task), ("登记入住难度IV", (1518, 988)))
        self.assertEqual(task.info["旅馆奖励选择"], "已选择：荒岛生存记、莫戈街惨案")
        self.assertEqual(task._hotel_reward_state, "done")
        self.assertEqual(run("辉煌岁月", "IV", task.config, task), ("登记入住难度IV", (1518, 988)))
        # 窃语与秘辛 III 相当于辉煌 IV：第 4 格；IV 相当于 V：第 3 格。
        for tier, slot in (("III", 4), ("IV", 3)):
            t = self._task({"旅馆难度": "难度 " + tier, self.rp.CFG_PICKS: picks})
            self.assertEqual(run("窃语与秘辛", tier, t.config, t),
                             (self.rp.OPEN_LABEL, self.rp.SLOT_CENTERS[slot - 1]))
        # 辉煌 III 没有自选入口：跳过并按原流程登记入住。
        low = self._task({"旅馆难度": "难度 III", self.rp.CFG_PICKS: picks})
        self.assertEqual(run("辉煌岁月", "III", low.config, low), ("登记入住难度III", (1518, 988)))
        self.assertIn("没有通关奖励自选入口", low.info["旅馆奖励选择"])
        self.assertEqual(low._hotel_reward_state, "skipped")
        # 未配置奖励：流程与原来一致。
        plain = self._task({"旅馆难度": "难度 IV"})
        self.assertEqual(run("辉煌岁月", "IV", plain.config, plain), ("登记入住难度IV", (1518, 988)))

    def test_entry_action_handles_picker_before_registration_header(self):
        from garden_pilot.sp.engine.daily_flow.modules import hotel_entry

        frame = self.np.zeros((1080, 1920, 3), dtype=self.np.uint8)
        task = self._task({"旅馆层级": "辉煌岁月", self.rp.CFG_PICKS: '{"辉煌岁月": ["灰姑娘", "红舞鞋"]}'})
        with patch.object(hotel_entry.hotel_reward_pick, "entry_action",
                          return_value=("确认选择奖励", (1131, 761))):
            self.assertEqual(hotel_entry.entry_action(frame, task, None),
                             ("确认选择奖励", (1131, 761)))

    def test_hotel_config_passes_reward_picks_json(self):
        import json

        cfg = runtime.hotel_config(SpSettings(
            hotel_rewards={"辉煌岁月": "荒岛生存记,莫戈街惨案", "窃语与秘辛": "变虫记,少年的烦恼"},
        ))
        self.assertEqual(json.loads(cfg["选择通关奖励"]), {
            "辉煌岁月": ["荒岛生存记", "莫戈街惨案"],
            "窃语与秘辛": ["变虫记", "少年的烦恼"],
        })
        self.assertEqual(runtime.hotel_config(SpSettings())["选择通关奖励"], "")


class HotelRewardSettingsUiTests(unittest.TestCase):
    def test_reward_combos_follow_level_and_save_picks(self):
        from garden_pilot.selftest_kit import qt_app
        from garden_pilot.sp.settings import HOTEL_REWARD_CHOICES, SpSettings, hotel_reward_label
        from garden_pilot.sp.ui.hotel import SpHotelSettings

        qt_app()
        saved = []
        initial = SpSettings(hotel_rewards={"辉煌岁月": "灰姑娘,红舞鞋"})
        self.enterContext(patch(
            "garden_pilot.sp.ui.hotel.load_settings",
            side_effect=lambda: saved[-1] if saved else initial,
        ))
        self.enterContext(patch("garden_pilot.sp.ui.hotel.save_settings", side_effect=saved.append))
        widget = SpHotelSettings()
        self.addCleanup(widget.deleteLater)
        # 两项领奖设置不随模式锁定：周常/周常+日常下仍可勾选，按勾选值保存。
        self.assertTrue(widget.free.isEnabled() and widget.claim_reward.isEnabled())
        self.assertTrue(widget.free.isChecked())
        self.assertFalse(widget.claim_reward.isChecked())
        widget.claim_reward.setChecked(True)
        widget.free.setChecked(False)
        self.assertTrue(saved[-1].hotel_claim_reward)
        self.assertFalse(saved[-1].hotel_free)
        widget.mode.setCurrentText("周常")
        self.assertTrue(widget.free.isEnabled() and widget.claim_reward.isEnabled())
        self.assertTrue(widget.claim_reward.isChecked())
        self.assertFalse(widget.free.isChecked())
        self.assertFalse(widget.run_count.isEnabled())
        self.assertFalse(widget.four_floor.isEnabled())
        widget.free.setChecked(True)
        self.assertTrue(saved[-1].hotel_free)
        widget.mode.setCurrentText("关闭")
        self.assertTrue(widget.free.isEnabled() and widget.claim_reward.isEnabled())
        items = lambda combo: [combo.itemText(i) for i in range(combo.count())]
        labels = lambda level: [hotel_reward_label(level, name) for name in HOTEL_REWARD_CHOICES[level]]
        self.assertEqual(items(widget.reward_1), ["未选择", *labels("辉煌岁月")])
        self.assertEqual(widget.reward_1.itemText(widget.reward_1.currentIndex()), "灰姑娘/厄什栗")
        self.assertEqual(widget.reward_1.currentData(), "灰姑娘")
        self.assertEqual(widget.reward_2.currentData(), "红舞鞋")
        # 两个奖励不能选成同一个：后选的会把另一个清回「未选择」。
        widget.reward_2.setCurrentIndex(widget.reward_1.currentIndex())
        self.assertEqual(widget.reward_1.currentIndex(), 0)
        self.assertEqual(saved[-1].hotel_rewards, {})
        # 选满两个后按层级保存；切换层级时下拉选项和已存选择跟着切换。
        widget.reward_1.setCurrentIndex(2)  # 荒岛生存记
        widget.reward_2.setCurrentIndex(1)  # 莫戈街惨案
        self.assertEqual(saved[-1].hotel_rewards, {"辉煌岁月": "荒岛生存记,莫戈街惨案"})
        widget.level.setCurrentText("窃语与秘辛")
        self.assertEqual(items(widget.reward_1), ["未选择", *labels("窃语与秘辛")])
        self.assertEqual(widget.reward_1.currentIndex(), 0)
        widget.reward_1.setCurrentIndex(1)  # 再见，骑士时代
        widget.reward_2.setCurrentIndex(2)  # 亡者归途
        self.assertEqual(saved[-1].hotel_rewards["窃语与秘辛"], "再见，骑士时代,亡者归途")
        self.assertEqual(saved[-1].hotel_rewards["辉煌岁月"], "荒岛生存记,莫戈街惨案")
        widget.level.setCurrentText("摩登时代")
        self.assertEqual(items(widget.reward_1), ["未选择", *labels("摩登时代")])
        widget.level.setCurrentText("窃语与秘辛")
        self.assertEqual(widget.reward_1.currentData(), "再见，骑士时代")
        self.assertEqual(widget.reward_2.currentData(), "亡者归途")


if __name__ == '__main__':
    unittest.main()
