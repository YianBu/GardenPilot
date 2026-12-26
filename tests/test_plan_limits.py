import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from garden_pilot.orchestration.plan_limits import PlanLimits


class TestPlanLimits(unittest.TestCase):
    def setUp(self):
        self.qt = self.enterContext(patch("garden_pilot.orchestration.plan_limits.QTimer"))
        self.win = Mock()
        self.win._auto_sequence_active = True
        self.win._background_run_active = True
        self.win._parallel_run = None
        self.win._schedule_queue = []
        self.win._pending_closes = 0
        self.win._serverchan_pending = 0
        self.win._force_quit = False
        self.win._any_run_active.return_value = False
        self.win._step = Mock()
        self.win.report_recorder = Mock()
        self.win._abort_auto_sequence = Mock()
        self.win._abort_parallel_run = Mock()
        self.win._append_schedule_log = Mock()
        self.win._request_quit = Mock()
        self.limits = PlanLimits(self.win, SimpleNamespace(timeout_hours=2, exit_after=True))
        self.win._plan_limits = self.limits

    def _timer_mock(self):
        return self.qt.return_value

    def test_arm_sets_single_shot_precise_timer_7200000_and_starts(self):
        self.limits.arm()

        t = self._timer_mock()
        t.setSingleShot.assert_called_once_with(True)
        t.setTimerType.assert_called_once()
        t.setInterval.assert_called_once_with(7200000)
        t.timeout.connect.assert_called_once_with(self.limits.expire)
        t.start.assert_called_once_with()
        self.assertIs(self.limits.timer, t)

    def test_expire_marks_state_records_and_stops_step(self):
        runner = self.limits
        self.win._background_plan_name = "夜间任务"

        runner.expire()

        self.assertTrue(runner.timed_out)
        self.assertTrue(self.win._auto_run_failed)
        self.assertEqual(self.win._auto_error, "计划“夜间任务”超时（2 小时）")
        self.win._append_schedule_log.assert_called_once_with("计划超时：夜间任务（2 小时）")
        self.win.report_recorder.add_issue.assert_called_once_with(
            "计划超时", "计划夜间任务超过 2 小时限制，已请求停止"
        )
        self.win._step.stop.assert_called_once_with()
        self.win._abort_auto_sequence.assert_not_called()
        self.win._abort_parallel_run.assert_not_called()

    def test_expire_twice_is_idempotent_stops_once(self):
        runner = self.limits

        runner.expire()
        runner.expire()

        self.win._step.stop.assert_called_once_with()
        self.win._append_schedule_log.assert_called_once()
        self.win.report_recorder.add_issue.assert_called_once()

    def test_expire_without_step_aborts_auto_sequence(self):
        self.win._step = None

        self.limits.expire()

        self.win._abort_auto_sequence.assert_called_once_with(mark_done=False)

    def test_expire_records_parallel_lanes_and_aborts_parallel_run(self):
        lane1 = Mock()
        lane1.recorder = Mock()
        lane2 = Mock()
        lane2.recorder = None
        lane3 = Mock()
        lane3.recorder = Mock()
        lane3.recorder.add_issue.side_effect = RuntimeError("boom")
        self.win._parallel_run = Mock()
        self.win._parallel_run.aborted = False
        self.win._parallel_run.lanes = {"a": lane1, "b": lane2, "c": lane3}

        self.limits.expire()

        self.win.report_recorder.add_issue.assert_called_once()
        lane1.recorder.add_issue.assert_called_once()
        lane3.recorder.add_issue.assert_called_once()
        self.win._abort_parallel_run.assert_called_once_with(mark_done=False)
        self.win._step.stop.assert_not_called()
        self.win._abort_auto_sequence.assert_not_called()

    def test_cancel_stops_timer_clears_self_and_future_expire_is_noop(self):
        self.limits.arm()
        t = self._timer_mock()

        self.limits.cancel()

        t.stop.assert_called_once_with()
        t.deleteLater.assert_called_once_with()
        self.assertIsNone(self.limits.timer)
        self.assertIsNone(self.win._plan_limits)

        self.limits.expire()
        self.assertFalse(self.limits.timed_out)
        self.win._step.stop.assert_not_called()

    def test_complete_with_schedule_queue_does_not_exit(self):
        self.limits.arm()
        t = self._timer_mock()
        self.win._schedule_queue = [object()]

        result = self.limits.complete()

        self.assertFalse(result)
        self.win._append_schedule_log.assert_called_once_with("仍有排队计划，本次不退出 GardenPilot。")
        t.stop.assert_called_once_with()
        t.deleteLater.assert_called_once_with()
        self.qt.singleShot.assert_not_called()
        self.win._request_quit.assert_not_called()
        self.assertIsNone(self.win._plan_limits)

    def test_complete_waits_for_pending_notifications_then_quits(self):
        self.win._serverchan_pending = 1
        self.limits.arm()
        t = self._timer_mock()

        result = self.limits.complete()

        self.assertTrue(result)
        self.win._append_schedule_log.assert_called_once_with("计划已完成，准备退出 GardenPilot。")
        self.assertEqual(t.stop.call_count, 1)
        self.qt.singleShot.assert_called_once_with(500, self.limits._try_quit)
        self.win._request_quit.assert_not_called()
        self.qt.singleShot.reset_mock()

        self.limits._try_quit()
        self.win._request_quit.assert_not_called()
        self.qt.singleShot.assert_called_once_with(500, self.limits._try_quit)
        self.assertIs(self.win._plan_limits, self.limits)
        self.qt.singleShot.reset_mock()

        self.win._serverchan_pending = 0
        self.limits._try_quit()
        self.win._request_quit.assert_called_once_with()
        self.assertIsNone(self.win._plan_limits)

    def test_try_quit_is_blocked_by_new_activity_and_not_retried(self):
        self.limits.arm()
        t = self._timer_mock()
        self.limits.complete()
        self.qt.singleShot.reset_mock()
        self.win._any_run_active.return_value = True

        self.limits._try_quit()

        self.win._request_quit.assert_not_called()
        self.qt.singleShot.assert_not_called()
        self.assertEqual(t.stop.call_count, 1)
        self.assertIsNone(self.win._plan_limits)

    def test_plan_none_defaults_and_does_not_arm(self):
        limits = PlanLimits(self.win, None)
        self.win._plan_limits = limits

        self.assertEqual(limits.timeout_hours, 0)
        self.assertFalse(limits.exit_after)
        self.assertFalse(limits.timed_out)

        limits.arm()
        self.qt.assert_not_called()
        self.assertIsNone(limits.timer)
        self.assertFalse(limits.complete())
