"""白银之城断线等待、计时和恢复时的输入保护。"""

from contextvars import Context
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.sp import engine_config

engine_config.prepare_paths()
from garden_pilot.sp.engine.daily_flow import frame_gate, reconnect
from garden_pilot.sp.engine.daily_flow.modules import training_run


class ReconnectTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock()
        self.native = Mock(size=(1920, 1080))
        self.time = 100.0
        self.task.sleep.side_effect = self.advance
        self.clock = lambda: self.time

    def advance(self, seconds):
        self.time += seconds

    def test_reconnect_needs_dark_screen_and_exact_text(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frame[620:662, 845:1060] = 200
        with patch.object(reconnect, "read_region_words", return_value=["网络重新", "连接中…"]) as read:
            self.assertTrue(reconnect.is_reconnecting(frame, self.task))
            read.return_value = ["重新连接"]
            self.assertFalse(reconnect.is_reconnecting(frame, self.task))
            read.reset_mock()
            self.assertFalse(reconnect.is_reconnecting(np.full_like(frame, 200), self.task))
            read.assert_not_called()

    def test_release_before_wait_and_discard_stale_frame(self):
        events = []
        def exercise():
            gate = Mock()
            gate.accept.side_effect = lambda frame, *args, **kw: frame
            self.task.next_frame.side_effect = ["offline", "offline", "resumed", "fresh"]
            self.task.info_set.side_effect = lambda key, value: events.append(value)
            now = reconnect.task_clock(self.clock)
            with reconnect.release_on_reconnect():
                try:
                    frame_gate.read_frame(gate, self.task, self.native, Mock())
                    self.fail("断线期间不能继续按键")
                finally:
                    events.append("松键")
            self.assertEqual(events, ["松键", reconnect.WAITING, reconnect.RESUMED])
            self.assertEqual(now(), 100)
            self.assertEqual(reconnect.recoveries(), 1)
            self.assertTrue(gate.resumed)
            self.assertEqual(frame_gate.read_frame(gate, self.task, self.native, Mock()), "fresh")
            self.assertFalse(gate.resumed)
            self.assertGreater(self.time, 100)

        with patch.object(reconnect, "wall_time", self.clock), \
                patch.object(reconnect, "is_reconnecting", side_effect=lambda frame, task: frame == "offline"):
            Context().run(exercise)

    def test_timeout_and_stop_abort_without_more_input(self):
        guard = Mock()
        with patch.object(reconnect, "INTERRUPTIONS") as log:
            with self.assertRaises(reconnect.NetworkTimeout):
                Context().run(reconnect.wait, self.task, lambda: None, guard, clock=self.clock)
            self.assertEqual(log.hard_stop, "网络一直在重新连接，已停下")
        self.assertEqual(self.time, 160)
        probe = Mock()
        with self.assertRaisesRegex(RuntimeError, "停止"):
            Context().run(reconnect.wait, self.task, probe, Mock(side_effect=RuntimeError("停止")))
        probe.assert_not_called()

    def test_one_row_double_reward_and_conflicting_badges(self):
        for ys, expected in (([494], True), ([410], True), ([], False), ([410, 494], None)):
            def hit(name, x, y, *args, **kwargs):
                return name in ("training_done", "training_exit", "training_got") or (
                    name == "training_double" and y in ys
                )
            with patch.object(training_run.training_targets, "indirect", return_value=False):
                scene = training_run.recognize(None, SimpleNamespace(), hit)
            if expected is None:
                self.assertNotEqual(scene.page, "result")
            else:
                self.assertEqual(scene.page, "result")
                self.assertIs(scene.double_badge, expected)
