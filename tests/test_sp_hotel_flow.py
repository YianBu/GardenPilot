"""旅馆走门到下一房的离线回归，不连接游戏。"""

import unittest
from unittest.mock import Mock, patch

import numpy as np

from tests.test_sp_hotel import FakeJournal
from garden_pilot.sp.engine.daily_flow.modules import hotel, hotel_walk
from garden_pilot.sp.engine.daily_flow.modules.hotel_wait import DoorWait, MAX_PASSES, PauseWait


class HotelTransitionTests(unittest.TestCase):
    def setUp(self):
        self.run_state = run = hotel.HotelProgress()
        run.room = (3, 12)
        run.sent.add("旅馆战斗")
        run.door_walked = True
        self.wait = DoorWait(run)
        self.wait.passes = 1

    def test_next_number_during_walk_only_needs_one_more_read(self):
        self.wait.walked(hotel_walk.PASSED)
        self.assertFalse(self.wait.begin_reentry(True, "过门"))
        self.assertTrue(self.wait.observe((4, 12), None))
        self.assertFalse(self.run_state.sent)
        self.assertEqual(self.wait.passes, 0)

    def test_loading_then_combat_needs_consecutive_frames(self):
        self.wait.walked(hotel_walk.GONE)
        for battle in (None, "on", None, "soon", "on"):
            self.assertFalse(self.wait.observe(None, battle))
            self.assertEqual(self.run_state.room, (3, 12))
        self.assertTrue(self.wait.observe(None, "on"))
        self.assertFalse(self.wait.observe(None, "on"))
        self.assertFalse(self.wait.observe((4, 12), None))
        self.assertEqual(self.run_state.room, (4, 12))
        self.assertFalse(self.run_state.conflict)

    def test_old_room_can_recover_but_unknown_frame_cannot(self):
        self.wait.walked(hotel_walk.GONE)
        self.assertIsNone(self.wait.timeout_reason(None))
        self.assertIsNone(self.wait.timeout_reason((4, 12)))
        self.wait.observe((3, 12), None)
        self.assertTrue(self.wait.begin_reentry(True, self.wait.timeout_reason((3, 12))))
        self.wait.cancel_unstarted_reentry()
        self.assertIsNone(self.wait.phase)
        self.assertEqual(self.wait.reenters, 0)

    def test_no_room_skip_or_combat_after_final_door(self):
        self.wait.walked(hotel_walk.GONE)
        for _ in range(2):
            self.assertFalse(self.wait.observe((5, 12), None))
        self.assertTrue(self.run_state.conflict)
        self.run_state.room = (12, 12)
        for _ in range(2):
            self.assertFalse(self.wait.observe(None, "on"))
        self.assertEqual(self.run_state.room, (12, 12))

    def test_pause_input_or_visible_menu_blocks_combat_takeover(self):
        pause = PauseWait(0, Mock(return_value=None))
        self.assertFalse(pause.engaged)
        pause.pressed(1)
        self.assertTrue(pause.engaged)
        pause = PauseWait(0, Mock(return_value=("保留进度", (220, 880))))
        with patch.object(hotel.hotel_special, "stop_reason", return_value=None):
            pause.read(None, Mock(), (3, 12))
        self.assertTrue(pause.engaged)


class CombatStarted(Exception):
    pass


class HotelLoopTests(unittest.TestCase):
    def test_door_direct_to_combat(self):
        self.exercise_transition()

    def test_confirmed_supply_room_then_next_battle_without_renewal(self):
        self.exercise_transition(supply=True)

    def test_late_battle_before_first_escape_cancels_reentry(self):
        self.exercise_transition(late=True)

    def exercise_transition(self, frame=None, features=None, number=3, *, supply=False, late=False):
        task = Mock(config={"总超时（秒）": 1800}, info={})
        task.ocr.return_value = []
        task.info_set.side_effect = task.info.__setitem__
        native = Mock(is_child_session=True)
        native.target = native.hwnd_window.hwnd
        task.executor.method.hwnd_window = native.hwnd_window
        blank = np.zeros((1080, 1920, 3), np.uint8)
        def walk_result(native, see, *args):
            if late:
                return hotel_walk.Intent(hotel_walk.STOP, "走门停止")
            if supply and walk.call_count == 1:
                see(Mock(kind="补给门"))
                return hotel_walk.Intent(hotel_walk.PASSED, "已离开这间房")
            return hotel_walk.Intent(hotel_walk.GONE, "读不到房号")

        def fighting():
            if late:
                return "旅馆重进" in task.info
            return walk.call_count == (2 if supply else 1)

        walk = self.enterContext(patch.object(hotel, "walk_through", side_effect=walk_result))
        approach = self.enterContext(patch.object(hotel, "walk_to",
            return_value=hotel_walk.Intent(hotel_walk.STOP, "未见目标")))
        for owner, key, value in (
            (hotel, "check_key_runtime", None), (hotel.hotel_team, "Team", Mock()),
            (hotel.hotel_cards, "picking", None), (hotel.hotel_cards, "cards_action", None),
            (hotel.hotel_special, "summary_exit", None), (hotel.hotel_special, "stop_reason", None),
            (hotel.hotel_roster, "roster_action", None), (hotel.hotel_difficulty, "target", "IV"),
            (hotel.hotel_door, "room_prompt", True),
        ):
            self.enterContext(patch.object(owner, key, return_value=value))
        self.enterContext(patch.object(hotel, "FrameGate")).return_value.resumed = False
        self.enterContext(patch.object(hotel, "DoorEyes")).return_value.shop = False
        self.enterContext(patch.object(hotel.hotel_door, "room_evidence",
            side_effect=lambda *_: (None, None) if fighting() else ((number + int(supply and walk.called), 12), "IV")))
        if frame is None:
            frame = blank
            self.enterContext(patch.object(hotel.fight_icon, "visible", return_value=False))
            self.enterContext(patch.object(hotel.battle_mode, "classify", return_value=("in_combat", None)))
            player = self.enterContext(patch.object(hotel.hotel_fight, "RoomPlayer"))
            player.return_value.step.side_effect = lambda *_: {"page": "combat" if fighting() else "other"}
        else:
            task.executor.feature_set = features
        frames = (frame.copy() if fighting() else blank for _ in range(24))
        self.enterContext(patch.object(hotel, "read_frame", side_effect=frames))
        self.enterContext(patch.object(hotel.combat, "run_combat", side_effect=CombatStarted))
        with self.assertRaises(CombatStarted):
            hotel.run_hotel(task, native, Mock(spec=["assert_valid"]), FakeJournal())
        self.assertEqual(task.info["旅馆房间"], f"{number+int(supply)+int(not late)}/12")
        self.assertEqual(walk.call_count, MAX_PASSES if late else 1 + int(supply))
        if late:
            self.assertIn("取消", task.info["旅馆重进"])
        if supply:
            self.assertEqual([c.args[3] for c in approach.call_args_list], ["恢复生命值", "补给商店"])
        native.activity_keys.assert_not_called()
        native.send_reward_esc.assert_not_called()
        native.click_client.assert_not_called()
