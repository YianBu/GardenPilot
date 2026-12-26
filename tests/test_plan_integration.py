import unittest
from unittest.mock import Mock, patch

from garden_app import GardenWindow
from garden_pilot.plans import Plan
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.lanes import ParallelLanes


class TestPlanIntegration(unittest.TestCase):
    def _make_start_win(self):
        win = Mock()
        win._any_run_active.return_value = False
        win._plan_limits = None
        win._auto_sequence_active = win._background_run_active = False
        win._parallel_run = win._test_thread = win.worker = None
        win.ww_engine_worker = win.nte_launch_worker = None
        win._pending_closes = 0
        win._auto_release_pending = False
        win.sequence = AutoSequence(win)
        win.sequence.start_background_plan = Mock(wraps=win.sequence.start_background_plan)
        win._begin_auto_sequence.side_effect = win.sequence.begin_sequence
        return win

    def test_start_background_plan_arms_timer_and_passes_exit_options(self):
        plan = Plan("p", "A", "12:00", ["daily"], timeout_hours=2, exit_after=True)
        win = self._make_start_win()
        with patch("garden_pilot.orchestration.plan_limits.QTimer") as qtimer_cls:
            GardenWindow._start_background_plan(win, ["daily"], "A", marker="p", plan=plan)

        win.sequence.start_background_plan.assert_called_once_with(
            ["daily"], "A", marker="p"
        )
        qtimer_cls.assert_called_once()
        timer = qtimer_cls.return_value
        timer.setSingleShot.assert_called_once_with(True)
        timer.setInterval.assert_called_once_with(2 * 60 * 60 * 1000)
        timer.timeout.connect.assert_called_once()
        timer.start.assert_called_once()
        self.assertIsNotNone(win._plan_limits)
        self.assertTrue(win._plan_limits.exit_after)
        self.assertFalse(win._plan_limits.logoff_child_session)

    def test_start_background_plan_keeps_logoff_option(self):
        plan = Plan("p", "A", "12:00", ["daily"], logoff_child_session=True)
        win = self._make_start_win()
        with patch("garden_pilot.orchestration.plan_limits.QTimer"):
            GardenWindow._start_background_plan(win, ["daily"], "A", marker="p", plan=plan)

        self.assertTrue(win._plan_limits.logoff_child_session)
        self.assertFalse(win._plan_limits.exit_after)

    def test_logoff_flush_waits_for_queue_and_runs_when_idle(self):
        win = Mock()
        win._child_session_logoff_pending = True
        win._schedule_queue = []
        win._any_run_active.return_value = False
        win._logoff_child_session_after_plan = Mock()
        with patch("garden_app.orch_plan.pending_group", return_value=[]):
            GardenWindow._flush_child_session_logoff(win)
        self.assertFalse(win._child_session_logoff_pending)
        win._logoff_child_session_after_plan.assert_called_once_with()

        win._child_session_logoff_pending = True
        win._schedule_queue = [object()]
        with patch("garden_app.orch_plan.pending_group", return_value=[]):
            GardenWindow._flush_child_session_logoff(win)
        self.assertTrue(win._child_session_logoff_pending)
        win._logoff_child_session_after_plan.assert_called_once()

    def test_logoff_child_session_after_plan_logs_message(self):
        win = Mock()
        win._append_schedule_log = Mock()
        with patch(
            "garden_pilot.child_session.logoff_after_plan",
            return_value=(True, "已关闭并注销子会话。"),
        ):
            GardenWindow._logoff_child_session_after_plan(win)
        win._append_schedule_log.assert_called_once_with("已关闭并注销子会话。")

    def test_start_background_plan_no_arm_when_sequence_refuses(self):
        plan = Plan("p", "A", "12:00", ["daily"], timeout_hours=2, exit_after=True)
        win = self._make_start_win()
        win.sequence.start_background_plan.return_value = False
        with patch("garden_pilot.orchestration.plan_limits.QTimer") as qtimer_cls:
            GardenWindow._start_background_plan(win, ["daily"], "A", marker="p", plan=plan)

        qtimer_cls.assert_not_called()
        self.assertIsNone(win._plan_limits)

    def test_sequence_abort_on_timeout_preserves_queue(self):
        win = Mock()
        win._auto_sequence_active = True
        win._plan_limits = Mock(timed_out=True, cancel=Mock())
        win._schedule_queue = [1]
        win._auto_run_failed = True
        win.auto_keys = ["daily"]
        win._mark_plan_done = Mock()

        seq = AutoSequence(win)
        seq.aggregate_summary = Mock(return_value={})

        with patch("garden_pilot.orchestration.sequence.QTimer"):
            seq.abort_sequence()

        win._mark_plan_done.assert_not_called()
        win._plan_limits.cancel.assert_called()
        self.assertEqual(win._schedule_queue, [1])

    def test_parallel_lanes_finalize_abort_on_timeout(self):
        win = Mock()
        win._plan_limits = Mock(timed_out=True, cancel=Mock())
        win._parallel_run = Mock(finalized=False)
        win._schedule_queue = [1]

        with patch("garden_pilot.orchestration.lanes.QTimer"):
            with patch(
                "garden_pilot.orchestration.lanes.aggregate_parallel_summary",
                return_value={},
            ):
                ParallelLanes(win).finalize_abort()

        win._plan_limits.cancel.assert_called()
        self.assertEqual(win._schedule_queue, [1])
        self.assertIsNone(win._parallel_run)


if __name__ == "__main__":
    unittest.main()
