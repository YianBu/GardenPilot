import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from garden_pilot.orchestration.plan_limits import PlanLimits


class TestPlanLimits(unittest.TestCase):
    def setUp(self):
        self.qt = self.enterContext(patch("garden_pilot.orchestration.plan_limits.QTimer"))
        self.enterContext(
            patch(
                "garden_pilot.orchestration.plan_limits._deferred_work_pending",
                return_value=False,
            )
        )
        self.win = Mock()
        self.win._auto_sequence_active = True
        self.win._background_run_active = True
        self.win._parallel_run = None
        self.win._schedule_queue = []
        self.win._child_session_logoff_pending = False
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
        self.win._logoff_child_session_after_plan = Mock()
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
        self.assertFalse(limits.logoff_child_session)
        self.assertFalse(limits.timed_out)

        limits.arm()
        self.qt.assert_not_called()
        self.assertIsNone(limits.timer)
        self.assertFalse(limits.complete())

    def _new_limits(self, **fields):
        values = {
            "timeout_hours": 0,
            "exit_after": False,
            "logoff_child_session": False,
        }
        values.update(fields)
        limits = PlanLimits(self.win, SimpleNamespace(**values))
        self.win._plan_limits = limits
        return limits

    def test_complete_logoff_only_keeps_app_and_schedules_logoff(self):
        limits = self._new_limits(logoff_child_session=True, timeout_hours=2)
        limits.arm()
        t = self._timer_mock()

        result = limits.complete()

        self.assertFalse(result)
        self.win._append_schedule_log.assert_called_once_with("计划已完成，准备注销子会话。")
        self.qt.singleShot.assert_called_once_with(500, limits._try_logoff)
        self.win._request_quit.assert_not_called()
        self.assertIsNone(self.win._plan_limits)
        t.stop.assert_called_once_with()

        limits._try_logoff()
        self.win._logoff_child_session_after_plan.assert_called_once_with()

    def test_complete_logoff_and_exit_schedules_both(self):
        limits = self._new_limits(exit_after=True, logoff_child_session=True)

        result = limits.complete()

        self.assertTrue(result)
        scheduled = [call.args[1] for call in self.qt.singleShot.call_args_list]
        self.assertIn(limits._try_logoff, scheduled)
        self.assertIn(limits._try_quit, scheduled)
        self.assertIs(self.win._plan_limits, limits)

    def test_complete_logoff_deferred_while_queue_nonempty_then_runs_after_last(self):
        limits = self._new_limits(logoff_child_session=True)
        self.win._schedule_queue = [object()]

        result = limits.complete()

        self.assertFalse(result)
        self.assertTrue(self.win._child_session_logoff_pending)
        self.win._append_schedule_log.assert_called_once_with(
            "仍有排队计划，全部完成后再注销子会话。"
        )
        self.qt.singleShot.assert_not_called()
        self.assertIsNone(self.win._plan_limits)

        # 队列最后一个计划没有勾选注销，也会补做被延后的注销。
        self.win._schedule_queue = []
        next_limits = self._new_limits()

        self.assertFalse(next_limits.complete())

        self.assertFalse(self.win._child_session_logoff_pending)
        self.win._append_schedule_log.assert_called_with("计划已完成，准备注销子会话。")
        self.qt.singleShot.assert_called_once_with(500, next_limits._try_logoff)

    def test_exit_does_not_skip_deferred_work(self):
        with patch("garden_pilot.orchestration.plan_limits._deferred_work_pending", return_value=True):
            self.assertFalse(self.limits.complete())
            self.qt.singleShot.assert_not_called()
            self.win._request_quit.assert_not_called()

    def test_deferred_work_appearing_during_exit_delay_is_dispatched(self):
        self.assertTrue(self.limits.complete())
        with patch("garden_pilot.orchestration.plan_limits._deferred_work_pending", return_value=True):
            self.limits._try_quit()
        self.win._request_quit.assert_not_called()
        self.win._pump_schedule_queue.assert_called_once()

    def test_try_logoff_defers_when_queue_or_deferred_work_pending(self):
        self.win._schedule_queue = [object()]
        self.limits._try_logoff()
        self.assertTrue(self.win._child_session_logoff_pending)
        self.win._logoff_child_session_after_plan.assert_not_called()

        self.win._schedule_queue = []
        self.win._child_session_logoff_pending = False
        with patch(
            "garden_pilot.orchestration.plan_limits._deferred_work_pending",
            return_value=True,
        ):
            self.limits._try_logoff()
        self.assertTrue(self.win._child_session_logoff_pending)
        self.win._logoff_child_session_after_plan.assert_not_called()

        self.win._any_run_active.return_value = True
        self.win._child_session_logoff_pending = False
        self.limits._try_logoff()
        self.assertFalse(self.win._child_session_logoff_pending)
        self.win._logoff_child_session_after_plan.assert_not_called()

    def test_expire_clears_deferred_logoff_pending(self):
        self.win._child_session_logoff_pending = True

        self.limits.expire()

        self.assertTrue(self.limits.timed_out)
        self.assertFalse(self.win._child_session_logoff_pending)
