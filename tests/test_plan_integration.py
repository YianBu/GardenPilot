import unittest
from unittest.mock import Mock, patch

from garden_app import GardenWindow
from garden_pilot.child_session.executors import ChildLaunchExecutor
from garden_pilot.plans import Plan
from garden_pilot.run_timing import StepTiming
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.lanes import ParallelLanes
from garden_pilot.orchestration.serial import Phase, SerialRun
from garden_pilot.orchestration.state import AutoLaneState, ParallelAutoRun
from garden_pilot.orchestration.steps import LauncherStepExecutor, WorkerStepExecutor
from garden_pilot.ww.runtime import WwEngineExecutor


class TestPlanIntegration(unittest.TestCase):
    def _make_start_win(self):
        win = Mock()
        win._any_run_active.side_effect = lambda: GardenWindow._any_run_active(win)
        win._step = None
        win._auto_waiting = False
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

    def test_busy_host_blocks_both_background_entries_before_lock(self):
        for name, value in (
            ("_step", Mock(worker=None)), ("_pending_closes", 1),
            ("_auto_release_pending", True), ("_auto_waiting", True),
            ("_test_thread", object()), ("_parallel_run", object()),
            ("_auto_sequence_active", True), ("_background_run_active", True),
        ):
            with self.subTest(name=name):
                win = self._make_start_win()
                self.assertFalse(win._any_run_active())
                setattr(win, name, value)
                self.assertTrue(win._any_run_active())
                self.assertFalse(win.sequence.start_background_plan(["daily"], "A"))
                self.assertFalse(ParallelLanes(win).start_background_plan(["daily"], "A", [], ["daily"]))
                win._try_auto_lock.assert_not_called()
                win._begin_auto_sequence.assert_not_called()

    def test_no_dispatch_until_executor_and_close_are_both_released(self):
        win = self._make_start_win()
        seq = win.sequence
        win._auto_sequence_active = True
        win._schedule_queue = []
        win._step = Mock(worker=None)
        win._active_auto_game = ""
        win._schedule_auto_advance.side_effect = seq.schedule_advance
        win._auto_advance_when_idle.side_effect = seq.advance_when_idle
        win._run_next_auto_plan.side_effect = seq.run_next_inner
        run = seq.run = SerialRun(("daily",), [("engine", ["daily"])], "2026-12-27 06:00:00")
        with patch("garden_pilot.orchestration.sequence.QTimer.singleShot") as later:
            seq.run_next_inner()
            self.assertEqual(run.phase, Phase.DRAINING)
            win._launch_auto_plan.assert_not_called()
            win._pending_closes = 1
            GardenWindow._on_step_closed(win, win._step)
            later.call_args.args[1]()
            self.assertEqual(run.attempt, 0)
            win._launch_auto_plan.assert_not_called()
            win._pending_closes = 0
            resume = later.call_args.args[1]
            resume()
            resume()
            win._launch_auto_plan.assert_called_once()
            self.assertEqual(run.attempt, 1)

    def test_duplicate_dispatch_does_not_drain_running_step(self):
        win = self._make_start_win()
        win._auto_sequence_active = True
        run = win.sequence.run = SerialRun(("daily",), [("engine", ["daily"])], "2026-12-27 06:00:00")
        run.take()
        self.assertTrue(run.launch())
        token = run.token
        win._step = win.ww_engine_worker = Mock()
        win.sequence.run_next_inner()
        win._schedule_auto_advance.assert_not_called()
        win._launch_auto_plan.assert_not_called()
        self.assertTrue(run.accepts(token))

    def test_stop_holds_lock_through_last_close(self):
        win = self._make_start_win()
        self.assertTrue(win.sequence.try_auto_lock())
        win._step = Mock(worker=None)
        win._pending_closes = 1
        win._after_close_callbacks = []
        win.sequence.release_auto_lock()
        GardenWindow._on_step_closed(win, win._step)
        win._auto_lock.release.assert_not_called()
        win._pending_closes = 0
        GardenWindow._flush_after_close(win)
        win.sequence.resources_changed()
        win._auto_lock.release.assert_called_once()

    def test_import_failure_before_dispatch_advances_without_desktop_fallback(self):
        win = self._make_start_win()
        win._run_location = Mock(remote=True)
        win._auto_sequence_active = True
        with patch("garden_pilot.child_session.launch_executor", side_effect=ImportError("resolve_completion")):
            self.assertTrue(GardenWindow._start_launch_step(win, Mock(), ["nte_routine"], "nte"))
        win._report_start_failure.assert_called_once()
        win._auto_plan_step_finished.assert_called_once()
        win._start_executor.assert_not_called()
        self.assertTrue(win._auto_run_failed)
        self.assertIn("重启", win._auto_error)
        self.assertIsNone(win._run_location)

    def _launcher(self, *, scheduled=True):
        win = self._make_start_win()
        win.auto_mode = win._auto_sequence_active = scheduled
        win._step_timing = StepTiming()
        win._auto_started_at = "2026-12-27 06:00:00"
        win._run_location = Mock(remote=True)
        win.nav_buttons = [Mock()]
        for name in ("_on_launch_step_finished", "_on_launcher_timeout", "_on_launcher_closed",
                     "_on_step_closed", "_start_executor"):
            setattr(win, name, getattr(GardenWindow, name).__get__(win))
        step = ChildLaunchExecutor(win, "wuthering", ["garden"])
        win.sender.return_value = step
        step.start = Mock()
        board = Mock()
        timer = self.enterContext(patch("garden_app.QTimer"))
        self.enterContext(patch("garden_app._append_runtime_log"))
        with patch("garden_pilot.child_session.launch_executor", return_value=step):
            self.assertTrue(GardenWindow._start_launch_step(win, board, step.task_keys, step.game_key))
        step.start.assert_called_once()
        win.nav_buttons[0].setEnabled.assert_not_called()
        self.assertIs(step.location, win._run_location)
        step.worker = step._create_worker()
        self.assertIs(step.worker.location, win._run_location)
        return win, step, board, timer.singleShot

    def test_launcher_rechecks_actions_only_after_close_and_dispatches_once(self):
        win, step, board, later = self._launcher()
        with patch("garden_app.orch_plan.current_actions", return_value=["garden"]) as actions:
            step._on_worker_finished(True)
            step._on_worker_finished(False)
            later.assert_called_once()
            self.assertEqual(later.call_args.args[0], 60_000)
            self.assertIs(win._step, step)
            actions.assert_not_called()
            win.start.assert_not_called()
            board.set_running.assert_called_once_with(True)
            step.closed.emit(step)
            self.assertIs(step.timing, win._step_timing)
            self.assertEqual(set(step.timing.milliseconds()), {"launch"})
            actions.assert_called_once_with(["garden"], win._auto_started_at)
            self.assertIsNone(win._step)
            new_step = win._step = Mock()
            step.closed.emit(step)
            step.finished.emit()
            later.call_args.args[1]()
            self.assertIs(win._step, new_step)
            new_step.stop.assert_not_called()
            win.start.assert_called_once_with(board, keys=["garden"], allow_launch=False, internal=True)

    def test_launcher_expired_actions_skip_worker(self):
        win, step, _, _ = self._launcher()
        step._on_worker_finished(True)
        with patch("garden_app.orch_plan.current_actions", return_value=[]):
            step.closed.emit(step)
        win.start.assert_not_called()
        win._auto_plan_step_finished.assert_called_once()

    def test_manual_stop_during_launcher_exit_prevents_handoff(self):
        win, step, board, _ = self._launcher(scheduled=False)
        step._on_worker_finished(True)
        step.stop()
        step.closed.emit(step)
        self.assertFalse(win._any_run_active())
        win.start.assert_not_called()
        board.set_status.assert_called_with("已停止")

    def test_launcher_timeout_retains_lock_until_late_close(self):
        win, step, _, later = self._launcher()
        self.assertTrue(win.sequence.try_auto_lock())
        win._abort_auto_sequence.side_effect = win.sequence.abort_sequence
        win._release_auto_lock.side_effect = win.sequence.release_auto_lock
        win.sequence.aggregate_summary = Mock(return_value={})
        win.auto_keys = ["garden"]
        step._on_worker_finished(True)
        later.call_args.args[1]()
        self.assertTrue(step.stop_requested)
        win._abort_auto_sequence.assert_called_once_with(mark_done=False)
        self.assertFalse(win._auto_sequence_active)
        win._mark_plan_done.assert_not_called()
        win._auto_lock.release.assert_not_called()
        step.closed.emit(step)
        win._auto_lock.release.assert_called_once()
        win.start.assert_not_called()

    def test_launcher_missing_result_and_first_failure_cannot_start_worker(self):
        for finished in (False, True):
            with self.subTest(finished=finished):
                win, step, _, _ = self._launcher()
                if finished:
                    step._on_worker_finished(False)
                    step._on_worker_finished(True)
                step.closed.emit(step)
                step.finished.emit()
                win._report_start_failure.assert_called_once()
                win._auto_plan_step_finished.assert_called_once()
                win.start.assert_not_called()

    def test_executors_retain_worker_until_thread_cleanup_completes(self):
        for step in (LauncherStepExecutor(["garden"]), ChildLaunchExecutor(None, "wuthering", ["garden"]),
                     WorkerStepExecutor(None, ["garden"], False, False), WwEngineExecutor(None, "daily", {})):
            with self.subTest(kind=type(step)), patch("garden_pilot.orchestration.steps.QTimer") as timer:
                thread = step.thread = Mock()
                worker = step.worker = Mock()
                thread.wait.side_effect = [False, True]
                closed = Mock()
                finished = Mock()
                step.finished.connect(finished)
                step.closed.connect(closed)
                step._on_thread_finished()
                thread.wait.assert_called_once_with(0)
                closed.assert_not_called()
                thread.deleteLater.assert_not_called()
                self.assertIs(step.worker, worker)
                timer.singleShot.call_args.args[1]()
                step._on_thread_finished()
                self.assertIsNone(step.worker)
                self.assertIsNone(step.thread)
                thread.deleteLater.assert_called_once()
                closed.assert_called_once_with(step)
                self.assertFalse(step.ok)
                self.assertIn("未收到执行结果", step.launch_error)
                finished.assert_called_once()

    def test_qt_worker_and_engine_deliver_result_before_thread_release(self):
        import threading
        from types import SimpleNamespace
        from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal, Slot
        from PySide6.QtWidgets import QApplication, QMainWindow

        class Window(GardenWindow):
            def __init__(self):
                QMainWindow.__init__(self)
                self.sequence = Mock()
                self._active_step_target = None

            def _refresh_run_indicators(self):
                pass

            def _finish_engine_step(self, executor):
                events.append(("result", executor.ok))

            def on_finished(self, board=None, stopped=False):
                events.append(("result", self._step.ok))

        class Worker(QObject):
            log = Signal(str)
            status = Signal(str)
            failed = Signal(str)
            preview = Signal(object)
            finished = Signal()

            @Slot()
            def run(self):
                self.results.append({"key": "garden", "outcome": "success"})
                self.finished.emit()
                self.finished.emit()

        class Engine(Worker):
            finished = Signal(bool)
            stop_event = threading.Event()

            @Slot()
            def run(self):
                self.finished.emit(True)
                self.finished.emit(False)

        app = QApplication.instance() or QApplication([])
        window = Window()
        self.addCleanup(window.deleteLater)
        for executor, worker, factory, slot in (
            (WorkerStepExecutor(window, ["garden"], False, False), Worker(),
             "garden_pilot.orchestration.steps.Worker", window._on_worker_finished),
            (WwEngineExecutor(window, "daily", {}), Engine(),
             "garden_pilot.ww.runtime.WwEngineWorker", window._on_engine_step_finished),
        ):
            events = []
            loop = QEventLoop()
            watchdog = QTimer()
            watchdog.setSingleShot(True)
            watchdog.timeout.connect(loop.quit)
            executor.location = SimpleNamespace(remote=False)
            executor.timing = StepTiming(clock=iter([3, 5]).__next__)
            executor.timing.enter("execution")
            window._step = executor
            executor.finished.connect(slot)
            executor.closed.connect(window._on_step_closed)
            executor.closed.connect(lambda step: (events.append(("closed", step.thread)), loop.quit()))
            with patch(factory, return_value=worker):
                executor.start()
                watchdog.start(5000)
                loop.exec()
                watchdog.stop()
            if executor.thread is not None:
                executor.shutdown(1000)
            app.processEvents()
            self.assertIsNone(window._step)
            self.assertEqual(events, [("result", True), ("closed", None)])
            self.assertEqual(executor.timing.milliseconds(), {"execution": 2000})

    def test_engine_first_result_wins_and_previous_sender_is_ignored(self):
        old = WwEngineExecutor(None, "daily", {})
        step = WwEngineExecutor(None, "daily", {})
        win = self._make_start_win()
        win._step = step
        win._accept_step_signal.side_effect = lambda **kw: GardenWindow._accept_step_signal(win, **kw)
        win.sender.return_value = old
        GardenWindow._on_engine_step_finished(win)
        GardenWindow._on_worker_failed(win, "old")
        win.on_failed.assert_not_called()
        win._finish_engine_step.assert_not_called()
        win.sender.return_value = step
        step.finished.connect(lambda: GardenWindow._on_engine_step_finished(win))
        step._on_worker_finished(False)
        step._on_worker_finished(True)
        step.finished.emit()
        self.assertFalse(step.ok)
        win._finish_engine_step.assert_called_once_with(step)

    def test_old_report_waiting_for_close_cannot_advance_new_run(self):
        win = self._make_start_win()
        win._auto_sequence_active = True
        keys = ["daily"]
        seq = win.sequence
        seq.begin_run(keys, [("engine", keys)], "old")
        seq.continue_after_worker = Mock()
        GardenWindow._finish_step_report(win, "success", "")
        done = win._finish_report.call_args.kwargs["on_done"]
        done()
        done()
        win._when_closes_done.assert_called_once()
        seq.end_run()
        seq.begin_run(keys, [("engine", keys)], "new")
        win._when_closes_done.call_args.args[0]()
        seq.continue_after_worker.assert_not_called()

    def test_close_start_failure_and_late_result_release_only_own_slot(self):
        win = self._make_start_win()
        win._pending_closes = 1
        done, error = Mock(), Mock()
        with patch("garden_app.BackgroundTask") as task:
            start = task.return_value.start
            start.side_effect = RuntimeError("no thread")
            GardenWindow._close_session_async(win, Mock(), Mock(), done, error)
            start.call_args.kwargs["on_result"](True)
        error.assert_called_once_with("no thread")
        done.assert_called_once_with(False)
        self.assertEqual(win._pending_closes, 1)
        win._flush_after_close.assert_called_once()

    def test_reentrant_close_holds_remaining_callbacks(self):
        win = self._make_start_win()
        resume = Mock()
        win._after_close_callbacks = [lambda: setattr(win, "_pending_closes", 1), resume]
        GardenWindow._flush_after_close(win)
        resume.assert_not_called()
        win._pending_closes = 0
        GardenWindow._flush_after_close(win)
        resume.assert_called_once()

    def test_child_launcher_remote_cancellation_is_preserved(self):
        win, step, board, _ = self._launcher(scheduled=False)
        step.worker.cancelled = True
        step._on_worker_finished(False)
        step.closed.emit(step)
        win.start.assert_not_called()
        win._report_start_failure.assert_not_called()
        board.set_status.assert_called_with("已停止")

    def test_legacy_launcher_waits_for_close_and_honors_abort(self):
        for stop in (False, True):
            with self.subTest(stop=stop), patch("garden_pilot.orchestration.lanes.QTimer"), \
                    patch("garden_pilot.orchestration.lanes.append_runtime_log"):
                win = self._make_start_win()
                lanes = ParallelLanes(win)
                lanes.start_lane_executor = Mock()
                lane = AutoLaneState("client", "客户端", ["garden"], [("worker", ["garden"])])
                win._parallel_run = ParallelAutoRun("A", "", lane.task_keys, [lane])
                step = LauncherStepExecutor(lane.task_keys)
                step.game_key = "wuthering"
                callbacks = win._lane_callbacks.return_value
                callbacks.step_finished = lambda: lanes.on_executor_finished("client")
                callbacks.step_closed = lambda ex: lanes.on_executor_closed("client", ex)
                lanes._attach_lane_executor(lane, step)
                step._on_worker_finished(True)
                lanes.start_lane_executor.assert_not_called()
                if stop:
                    lanes.abort_run(mark_done=False)
                    self.assertTrue(step.stop_requested)
                step.closed.emit(step)
                step.closed.emit(step)
                self.assertIsNone(lane.executor)
                if stop:
                    self.assertTrue(win._parallel_run.aborted)
                    lanes.start_lane_executor.assert_not_called()
                else:
                    lanes.start_lane_executor.assert_called_once_with("client", ["garden"], "worker", False)

    def test_start_background_plan_arms_timer_and_passes_exit_options(self):
        plan = Plan("p", "A", "12:00", ["daily"], timeout_hours=2, exit_after=True)
        win = self._make_start_win()
        with patch("garden_pilot.orchestration.plan_limits.QTimer") as qtimer_cls:
            GardenWindow._start_background_plan(win, ["daily"], "A", marker="p", plan=plan)

        win.sequence.start_background_plan.assert_called_once_with(
            ["daily"], "A", marker="p", retry_daily=False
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
