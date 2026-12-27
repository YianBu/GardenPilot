"""白银之城：旅馆三档模式、自动按精力领奖、12/12 房号识别、周状态与兜底口径的离线回归。"""

from datetime import datetime
from types import SimpleNamespace
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from garden_pilot import weekly
from garden_pilot.sp import engine_config, hotel_state, runtime
from garden_pilot.sp.settings import SpSettings, daily_actions

engine_config.prepare_paths()
from sp_engine.daily_flow import failure
from sp_engine.daily_flow.modules import hotel_bail, hotel_door, hotel_free, hotel_progress
from sp_engine.daily_flow.modules import hotel_reward as reward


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


class HotelDoorTests(unittest.TestCase):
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
            return reward.Offer(reward.energy(frame, task), cost, (10, 20), multiple)

        with patch.object(reward, '_text', side_effect=self._texts), \
                patch.object(reward, 'read_offer', side_effect=read_offer):
            with patch.object(reward, 'energy', return_value=120):
                offer = reward.detect_offer('f', None)
            self.assertIsInstance(offer, reward.Offer)
            self.assertEqual(offer.multiple, reward.special.REWARD_MULT_DOUBLE)
            self.assertEqual(offer.cost, 120)
            with patch.object(reward, 'energy', return_value=119):
                offer = reward.detect_offer('f', None)
            self.assertEqual(offer.multiple, reward.special.REWARD_MULT_SINGLE)
            self.assertEqual(offer.cost, 60)
            with patch.object(reward, 'energy', return_value=59):
                offer = reward.detect_offer('f', None)
            self.assertEqual(offer, reward.Short(59))
            with patch.object(reward, 'energy', return_value=None):
                self.assertIsNone(reward.detect_offer('f', None))
        self.assertEqual(calls, [reward.special.REWARD_MULT_DOUBLE, reward.special.REWARD_MULT_SINGLE])

    @patch.object(reward, 'popup', return_value=True)
    def test_detect_offer_rejects_stale_multiple(self, _popup):
        def read_offer(frame, task, multiple):
            return reward.Offer(130, 60, (10, 20), multiple)  # 130 实际应选双倍

        with patch.object(reward, '_text', side_effect=self._texts), \
                patch.object(reward, 'read_offer', side_effect=read_offer), \
                patch.object(reward, 'energy', return_value=119):
            self.assertIsNone(reward.detect_offer('f', None))

    def test_claim_once_short_below_60(self):
        journal = FakeJournal()
        with patch.object(reward, 'detect_offer', return_value=reward.Short(40)):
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

        with patch.object(reward, 'detect_offer', return_value=reward.Offer(240, 120, (1355, 760), '双倍领取')), \
                patch.object(reward, 'energy', return_value=120), \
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
        from sp_engine.daily_flow.modules import training_run

        self.assertEqual(training_run.MIN_ENTRY, runtime.TRAINING_MIN_ENTRY_KEY)
        self.assertEqual(training_run.minimum_entry(SimpleNamespace(config={})), 0)
        self.assertEqual(training_run.minimum_entry(SimpleNamespace(
            config={training_run.MIN_ENTRY: 60})), 60)

    def test_engine_fallback_states_match_runtime(self):
        from sp_engine.daily_flow.modules import hotel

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
