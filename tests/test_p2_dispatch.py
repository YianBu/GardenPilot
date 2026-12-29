"""派发契约。不读取玩家配置，不连接游戏或 Windows 运行器。"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMainWindow

from garden_app import GardenWindow
from garden_pilot.child_session import RunLocation, bound_location, use_location
from garden_pilot.child_session.executors import ChildLaunchExecutor
from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration.coordinator import RunCoordinator
from garden_pilot.orchestration.dispatch import Route, WorkerRequest, make_engine, worker_route
from garden_pilot.orchestration.lanes import ParallelLanes
from garden_pilot.orchestration.plan import build_plan_groups
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.state import AutoLaneState, ParallelAutoRun
from garden_pilot.orchestration.steps import WorkerStepExecutor


class DispatchContract(unittest.TestCase):
    def route(self, module, location, allow=True, present=True):
        find = Mock(return_value=object() if present else None)
        resize = Mock()
        route = worker_route(module, location, allow, find_window=find, ensure_size=resize, log=self.fail)
        if module.owns_game_session or location.remote:
            find.assert_not_called()
            resize.assert_not_called()
        elif present and module.keeps_window_size:
            resize.assert_called_once()
        return route

    def test_all_modules_select_a_single_route(self):
        for module in REGISTRY.modules:
            with self.subTest(module=module.key):
                local = RunLocation(module.key, False)
                if module.owns_game_session:
                    self.assertEqual(self.route(module, local, present=False), Route.WORKER)
                    continue
                self.assertEqual(self.route(module, local, present=False), Route.LAUNCH)
                self.assertEqual(self.route(module, local, allow=False, present=False), Route.MISSING)
                expected = Route.LAUNCH if module.launch_checks_existing_window else Route.WORKER
                self.assertEqual(self.route(module, local), expected)
                self.assertEqual(self.route(module, local, allow=False), Route.WORKER)
                if module.supports_child_session:
                    remote = RunLocation(module.key, True)
                    self.assertEqual(self.route(module, remote), Route.LAUNCH)
                    self.assertEqual(self.route(module, remote, allow=False), Route.WORKER)

    def test_same_five_game_events_in_single_queue_and_compatibility_lane(self):
        keys = ["dna_daily", "daily", "nte_routine", "ap_daily", "sp_daily"]
        groups = build_plan_groups(keys, nte_extras=[])

        def simulate(legacy):
            events, timers = [], []
            win = Mock(_step=None, _pending_closes=0, _auto_release_pending=False,
                       _lane_release_pending=set(), _schedule_queue=[], boards={},
                       _plan_limits=None, _background_run_active=True)

            def release(*args, **kwargs):
                events.append(("check", args[-1]))
                return True

            def execute(kind, actions):
                events.append((kind, actions[0]))
                if legacy:
                    lane.active_kind = ""
                    lane.executor = object()
                    controller.schedule_lane_advance("client")
                else:
                    win._step = object()
                    controller.step_finished()

                def closed():
                    events.append(("closed", actions[0]))
                    if legacy:
                        lane.executor = None
                    else:
                        win._step = None

                # 先执行一次仍被占用的轮询，再交还执行位置。
                timers.append(closed)

            timer = Mock()
            timer.singleShot.side_effect = lambda delay, cb: timers.append(cb)
            with (patch("garden_pilot.orchestration.lanes.QTimer", timer),
                  patch("garden_pilot.orchestration.sequence.QTimer", timer),
                  patch("garden_pilot.orchestration.lanes.pending_group", return_value=[]),
                  patch("garden_pilot.orchestration.sequence.pending_group", return_value=[]),
                  patch("garden_pilot.orchestration.sequence.current_actions", side_effect=lambda ks, _: ks)):
                if legacy:
                    lane = AutoLaneState("client", "compat", keys, groups)
                    win._parallel_run = ParallelAutoRun("test", "p", keys, [lane])
                    controller = ParallelLanes(win)
                    win._advance_parallel_lane = controller.advance_lane
                    win._start_parallel_lane_step = controller.start_lane_step
                    win._wait_and_advance_parallel_lane = controller.wait_and_advance_lane
                    win._finish_parallel_lane = controller.finish_lane
                    win._release_lane_game_for_next = release
                    controller.start_lane_executor = lambda lid, ks, kind, allow: execute(kind, ks)
                    controller.advance_lane("client")
                else:
                    controller = AutoSequence(win)
                    controller.begin_run(keys, groups, "2026-12-27 06:00:00")
                    win._run_next_auto_plan = controller.run_next_inner
                    win._release_auto_game_for_next = release
                    win._launch_auto_plan = controller.launch_plan
                    win._schedule_auto_advance = controller.schedule_advance
                    win._auto_advance_when_idle = controller.advance_when_idle
                    win._finish_auto_sequence = controller.end_run
                    win.start = lambda board, keys, internal: execute("worker", keys)
                    win._auto_start_engine = lambda ks: execute("engine", ks)
                    controller.run_next_inner()
                for _ in range(50):
                    if not timers:
                        break
                    timers.pop(0)()
                self.assertFalse(timers)
                self.assertTrue(lane.done if legacy else not controller.run.accepts(controller.run.token))
            return events

        events = simulate(False)
        self.assertEqual(events, simulate(True))
        self.assertEqual([key for event, key in events if event == "check"],
                         ["dna", "wuthering", "nte", "ap", "sp"])
        self.assertEqual([event for event, key in events],
                         ["check", "worker", "closed", "check", "engine", "closed"]
                         + ["check", "worker", "closed"] * 3)

    def test_engine_factory_uses_bound_location_and_restores_outer_context(self):
        module = REGISTRY.get("wuthering")
        host = RunLocation(module.key, False)
        remote = RunLocation(module.key, True)
        owner = SimpleNamespace(ww_page=None, _run_location=host)
        with (use_location(host), patch("garden_pilot.ww.save_settings"),
              patch("garden_pilot.child_session.enabled_for") as configured,
              patch("garden_pilot.window.find_game_window") as find):
            executor = make_engine(owner, module, ["daily"], remote)
            self.assertIs(executor.location, remote)
            self.assertIs(bound_location(), host)
            find.assert_not_called()
            configured.assert_not_called()
            with patch.object(module, "engine_executor", side_effect=ValueError("engine")):
                with self.assertRaises(ValueError):
                    make_engine(owner, module, ["daily"], remote)
            self.assertIs(bound_location(), host)

    def test_handoff_only_removes_actions_and_preserves_runner_identity(self):
        location = RunLocation("nte", True)
        keys = ("nte_routine", "nte_fishing")
        request = WorkerRequest(keys, location, True, False, False, False, False, ())
        request.validate(keys[1:], location)
        for invalid in ([], keys[::-1], keys + keys, ["garden"]):
            with self.assertRaises(ValueError):
                request.validate(invalid, location)
        with self.assertRaises(ValueError):
            request.validate(keys, RunLocation("nte", True))
        with self.assertRaises(ValueError):
            self.route(REGISTRY.get("sp"), location)

    def test_busy_resources_reject_new_run_and_reentrant_dispatch(self):
        core = RunCoordinator()
        core.state._pending_closes = 1
        with self.assertRaises(RuntimeError):
            core.begin_run(["daily"], [("engine", ["daily"])], "first")
        self.assertIsNone(core.run)
        core.state._pending_closes = 0
        core.begin_run(["daily"], [("engine", ["daily"])], "second")
        wait = Mock()
        core.state._step = object()
        self.assertIsNone(core.take_ready(busy=False, wait=wait, complete=self.fail))
        wait.assert_called_once()
        self.assertEqual(core.run.attempt, 0)

    def test_terminal_decision_is_idempotent_and_preserves_resource_ownership(self):
        core = RunCoordinator()
        state = core.state
        core.prepare_background(["daily"], "scheduled", "p")
        core.begin_run(["daily"], [("engine", ["daily"])], "2026-12-27 06:00:00")
        state._auto_summaries = [{"outcome": "success", "task_results": [{"outcome": "uncertain"}]}]
        state._pending_closes = 1
        mark = Mock()
        summary, background = core.finalize(mark=mark, log=Mock())
        self.assertTrue(background)
        self.assertFalse(state._auto_sequence_active)
        self.assertEqual(state._pending_closes, 1)
        self.assertEqual(summary["outcome"], "failed")
        self.assertIsNone(core.finalize(mark=mark, log=self.fail))
        mark.assert_not_called()

    def test_abort_and_marker_failure_release_execution_rights(self):
        for aborted in (True, False):
            core = RunCoordinator()
            core.begin_run(["daily"], [("engine", ["daily"])], "2026-12-27 06:00:00")
            mark, log = Mock(side_effect=OSError("read-only")), Mock()
            core.finalize(mark=mark, log=log, aborted=aborted, mark_stopped=True)
            self.assertFalse(core.state._auto_sequence_active)
            self.assertTrue(core.state._auto_run_failed)
            self.assertEqual(mark.call_args.kwargs, {"stopped": True} if aborted else {})
            log.assert_called_once()


class StartupWindow(GardenWindow):
    def __init__(self):
        QMainWindow.__init__(self)
        self.sequence = AutoSequence(self, self.runtime)
        self._parallel_run = self._test_thread = self._active_step_target = None
        self._schedule_queue = []
        self._auto_lock = Mock(owned=False)
        self._refresh_run_indicators = Mock()
        self._begin_report = Mock()
        self.report_recorder = Mock()
        self._report_start_failure = Mock()
        self.set_status = Mock()
        self.append_log = Mock()
        self._append_schedule_log = Mock()


class HandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = StartupWindow()
        self.addCleanup(self.win.deleteLater)
        self.board = Mock(daily_entry_key=None, game_key="nte")
        self.board.ocr_check.isChecked.return_value = False
        self.board.foreground_check.isChecked.return_value = True
        self.board.exit_after_check.isChecked.return_value = True
        self.remote = RunLocation("nte", True)
        self.resolve = self.enterContext(patch("garden_pilot.child_session.resolve_location", return_value=self.remote))
        self.launch = self.enterContext(patch.object(ChildLaunchExecutor, "start"))
        self.worker = self.enterContext(patch.object(WorkerStepExecutor, "start"))
        self.enterContext(patch("garden_pilot.window_start._append_runtime_log"))
        self.find = self.enterContext(patch("garden_pilot.window_start.find_game_window"))

    def test_actual_signal_handoff_freezes_options_and_route(self):
        win, board = self.win, self.board
        win.start(board, ["nte_fishing"])
        launcher = win._step
        self.launch.assert_called_once()
        self.worker.assert_not_called()
        board.ocr_check.isChecked.return_value = True
        board.foreground_check.isChecked.return_value = False
        board.exit_after_check.isChecked.return_value = False
        self.resolve.return_value = RunLocation("nte", False)
        launcher.ok = True
        launcher.closed.emit(launcher)
        launcher.closed.emit(launcher)
        self.worker.assert_called_once()
        self.resolve.assert_called_once()
        self.find.assert_not_called()
        self.assertIs(win._step.location, self.remote)
        self.assertIs(win.runtime._step, win._step)
        self.assertFalse(win._step.use_ocr)
        self.assertTrue(win._step.foreground)
        self.assertTrue(win._run_exit_game)
        board.ocr_check.isChecked.assert_called_once()

    def test_missing_child_launcher_never_runs_a_local_worker(self):
        with patch("garden_pilot.child_session.launch_executor", return_value=None):
            self.win.start(self.board, ["nte_fishing"])
        self.assertIsNone(self.win._step)
        self.win._report_start_failure.assert_called_once()
        self.worker.assert_not_called()
        self.find.assert_not_called()

    def test_wrong_game_launcher_is_rejected_before_start(self):
        wrong = ChildLaunchExecutor(self.win, "sp", ["nte_fishing"])
        with patch("garden_pilot.child_session.launch_executor", return_value=wrong):
            self.win.start(self.board, ["nte_fishing"])
        self.launch.assert_not_called()
        self.worker.assert_not_called()
        self.win._report_start_failure.assert_called_once()
        self.assertIsNone(self.win._step)

    def test_background_cleanup_survives_notification_failure(self):
        win = self.win
        seq = win.sequence
        seq.prepare_background(["daily"], "scheduled", "p")
        seq.begin_run(["daily"], [("engine", ["daily"])], "2026-12-27 06:00:00")
        win._auto_summaries = [{"outcome": "success"}]
        win._mark_plan_done = Mock()
        win._notify_run_finished = Mock(side_effect=RuntimeError("notification"))
        with patch("garden_pilot.orchestration.sequence.QTimer") as timer:
            seq.finish_sequence()
            seq.finish_sequence()
        win._mark_plan_done.assert_called_once_with(["daily"])
        win._notify_run_finished.assert_called_once()
        self.assertFalse(win._any_run_active())
        self.assertEqual(win._auto_summaries, [])
        timer.singleShot.assert_called_once()
