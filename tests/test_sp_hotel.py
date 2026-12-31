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
            self.assertTrue(guide["自动领取宝箱奖励"] and guide["领取旅馆免费奖励"])
            self.assertFalse(guide["四层速刷"])
            self.assertTrue(guide["完成后返回大世界"])
            self.assertEqual(guide["每周报酬目标"], 3000)
            self.assertFalse(guide["本周已达标"])
            self.assertNotIn("领奖倍率", guide)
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


if __name__ == '__main__':
    unittest.main()
