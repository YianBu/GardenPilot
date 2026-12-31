"""P0 回归。只使用隔离目录和模拟的桌面、执行器与运行锁。"""

import json
import os
import tempfile
import threading
import unittest
from garden_pilot.child_session.protocol import AGENT_VERSION, BUILD_ID
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from garden_app import GardenWindow
from garden_pilot import child_session, run_reports
from garden_pilot.child_session import config
from garden_pilot.child_session.client import RunnerClient
from garden_pilot.child_session.runner import RunnerServer
from garden_pilot.orchestration.lanes import ParallelLanes
from garden_pilot.orchestration.plan import build_plan_groups, plan_target_game, report_keys
from garden_pilot.orchestration.schedule import StartResult
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.serial import Phase
from garden_pilot.orchestration.state import AutoLaneState, ParallelAutoRun
from garden_pilot.plans import Plan, normalize_plan_keys
from garden_pilot.window_reports import ReportsWindowMixin


class SerialTests(unittest.TestCase):
    def setUp(self):
        # 隔离真实 child_session.json：本组用例只验证主桌面串行计划。
        self.enterContext(patch.object(child_session, "dispatch_games", return_value={}))
        win = self.win = Mock(
            _test_thread=None, _background_run_active=False, _auto_sequence_active=False,
            _auto_release_pending=False, _pending_closes=0, _parallel_run=None,
            worker=None, ww_engine_worker=None, nte_launch_worker=None,
            _auto_started=False, _auto_waiting=False, _plan_limits=None,
            _schedule_queue=["next"], _schedule_skip_logged_at=0, _step=None,
            auto_keys=["dna_daily", "daily"], auto_exit=False,
        )
        self.seq = win.sequence = AutoSequence(win)
        win._any_run_active.return_value = False
        win.report_recorder = None
        win._try_auto_lock.side_effect = self.seq.try_auto_lock
        win._release_auto_lock.side_effect = self.seq.release_auto_lock
        win._begin_auto_sequence.side_effect = self.seq.begin_sequence
        win._apply_one_off_skips.side_effect = list
        win._plan_done_recently.return_value = False

    def test_daily_retry_filters_expanded_actions_once_and_keeps_entry(self):
        from garden_pilot.modules import REGISTRY
        from garden_pilot.sp.ui.daily import SpDailyRunPage

        done = ["sp_hotel", "sp_estate", "sp_mail", "sp_roam", "sp_detective"]
        remaining = ["sp_reputation", "sp_achievement", "sp_coffee"]
        board = self.win._lane_board_for_keys.return_value
        board._daily_done.return_value = dict.fromkeys(done, "09:01")
        board.result_keys = SpDailyRunPage.result_keys
        board.remaining_daily_keys.side_effect = lambda keys: SpDailyRunPage.remaining_daily_keys(board, keys)
        module = REGISTRY.get("sp")
        with patch.object(module, "validate_run_settings"), patch.object(
            module, "daily_actions", return_value=done + remaining
        ) as expand:
            self.assertTrue(GardenWindow._start_background_plan(
                self.win, ["sp_daily"], "重试白银之城", retry_daily=True))
            expand.assert_called_once()
        self.assertEqual(self.win._auto_plans, [("worker", remaining)])
        self.assertEqual(self.win.auto_keys, ["sp_daily"])
        self.assertEqual(report_keys(remaining, self.win.auto_keys), ["sp_daily", *remaining])

    def test_retry_never_reexpands_remaining_entry_or_starts_empty_game(self):
        from garden_pilot.modules import REGISTRY

        board = self.win._lane_board_for_keys.return_value
        board.remaining_daily_keys.return_value = []
        module = REGISTRY.get("sp")
        with patch.object(module, "validate_run_settings"), patch.object(
            module, "daily_actions", return_value=["sp_daily", "sp_mail"]
        ):
            self.assertIs(self.seq.dispatch(["sp_daily"], "重试", retry_daily=True), StartResult.EMPTY)
            self.win._auto_lock.release.assert_called_once()
            self.win._begin_auto_sequence.assert_not_called()
            self.assertIsNone(self.win._plan_limits)
            board.remaining_daily_keys.return_value = ["sp_daily"]
            self.assertTrue(self.seq.dispatch(["sp_daily"], "重试", retry_daily=True))
            self.assertEqual(self.win._auto_plans, [("worker", ["sp_daily"])])

    def test_engine_retry_and_extra_only_report(self):
        self.win.ww_page.daily.all_work_done_note.return_value = ""
        self.assertTrue(self.seq.dispatch(["daily"], "重试", retry_daily=True))
        self.assertEqual(self.win._auto_plans, [("engine", ["daily"])])
        self.assertEqual(report_keys(["nte_gift"], ["nte_routine"]), ["nte_routine", "nte_gift"])
        self.assertEqual(report_keys(["nte_gift"]), ["nte_gift"])

    def test_order_from_plan_and_both_launch_paths(self):
        keys = ["dna_daily", "sp_daily", "daily", "nte_routine", "ap_daily"]
        expected = ["dna", "sp", "wuthering", "nte", "ap"]
        plan = Plan("p", "test", "06:00", keys, disabled_task_keys=["dna_daily"])
        self.assertEqual(plan.active_task_keys, keys[1:])
        self.assertEqual(normalize_plan_keys(keys[1:]), keys[1:])
        self.assertEqual([plan_target_game(*g) for g in build_plan_groups(keys)], expected)
        self.assertTrue(self.seq.start_background_plan(keys, "test"))
        self.assertEqual([plan_target_game(*g) for g in self.win._auto_plans], expected)
        self.win._start_parallel_background_plan.assert_not_called()
        self.setUp()
        self.win.auto_keys = keys
        self.seq.start_auto()
        self.assertEqual([plan_target_game(*g) for g in self.win._auto_plans], expected)

    def test_plan_start_prunes_expired_reports(self):
        self.assertTrue(self.seq.start_background_plan(["daily"], "test"))
        self.win._prune_reports_async.assert_called_once()
        self.setUp()
        self.win._prune_reports_async.side_effect = RuntimeError("清理失败")
        self.assertTrue(self.seq.start_background_plan(["daily"], "test"))
        self.setUp()
        self.win._plan_done_recently.return_value = True
        self.win.auto_keys = ["daily"]
        self.seq.start_auto()
        self.win._begin_auto_sequence.assert_not_called()
        self.win._prune_reports_async.assert_not_called()
        self.setUp()
        self.win._auto_lock.try_acquire.return_value = False
        self.assertFalse(self.seq.start_background_plan(["daily"], "test"))
        self.win._prune_reports_async.assert_not_called()

    def test_tail_once_after_all_games(self):
        self.win._schedule_queue.clear()
        self.seq.start_background_plan(["nte_routine", "dna_daily"], "p")
        self.win._auto_plans.pop(0)
        with patch("garden_pilot.orchestration.sequence.pending_group",
                   return_value=[("worker", ["nte_routine"])]) as pending:
            self.seq.advance_when_idle()
            pending.assert_not_called()
            self.assertEqual(self.win._auto_plans.pop(0)[1], ["dna_daily"])
            self.seq.advance_when_idle()
            self.assertEqual(self.win._auto_plans, [("worker", ["nte_routine"])])
            self.win._auto_plans.clear()
            self.seq.advance_when_idle()
            pending.assert_called_once()
            self.win._finish_auto_sequence.assert_called_once()

    def test_lock_retry_rechecks_original_keys_and_clears_wait_on_read_error(self):
        win = self.win
        win.auto_wait_previous = True
        win._auto_wait_logged = 0
        win._auto_lock.try_acquire.return_value = False
        win._apply_one_off_skips.side_effect = [["daily"], None]
        win.start_auto.side_effect = self.seq.start_auto
        with patch("garden_pilot.orchestration.sequence.QTimer.singleShot") as timer:
            self.seq.start_auto()
            self.assertTrue(win._auto_waiting)
            timer.call_args.args[1]()
        self.assertEqual(win.auto_keys, ["dna_daily", "daily"])
        win._apply_one_off_skips.assert_called_with(win.auto_keys)
        self.assertFalse(win._auto_waiting)
        win._begin_auto_sequence.assert_not_called()

    def test_lock_error_skips_launch(self):
        self.win._auto_lock.try_acquire.side_effect = OSError("mutex")
        self.assertFalse(self.seq.start_background_plan(["daily"], "test"))
        self.win._begin_auto_sequence.assert_not_called()
        self.win._auto_lock.release.assert_called_once()

    def test_startup_errors_release_once_and_allow_retry(self):
        for phase in ("compile", "timer", "dispatch", "indicators"):
            with self.subTest(phase=phase), patch("garden_pilot.orchestration.plan_limits.QTimer") as timer:
                self.setUp()
                win = self.win
                target = {"timer": timer.return_value.start, "dispatch": win._run_next_auto_plan,
                          "indicators": win._refresh_run_indicators}.get(phase)
                if target is None:
                    target = Mock(wraps=self.seq.build_auto_plans)
                    self.seq.build_auto_plans = target
                target.side_effect = RuntimeError(phase)
                plan = Plan("test", "p", "06:00", ["daily"], timeout_hours=1)
                self.assertFalse(GardenWindow._start_background_plan(win, ["daily"], "test", plan=plan))
                self.assertFalse(win._auto_sequence_active or win._background_run_active or win.auto_mode)
                self.assertIsNone(win._plan_limits)
                self.assertFalse(win._auto_started)
                self.assertEqual(win._schedule_queue, ["next"])
                win._auto_lock.release.assert_called_once()
                win._mark_plan_done.assert_not_called()
                target.side_effect = None
                self.assertTrue(self.seq.start_background_plan(["daily"], "retry"))
                self.assertTrue(win._auto_sequence_active)

    def test_executor_start_failure_drops_step(self):
        win = self.win
        win.nav_buttons = []
        win._active_step_target = None
        win._run_location = None
        win._auto_sequence_active = True
        win.report_recorder = Mock()
        executor = Mock(thread=None)
        executor.start.side_effect = OSError("executor")
        win._step = executor
        self.assertFalse(GardenWindow._start_executor(win, executor))
        self.assertIsNone(win._step)
        win._auto_lock.release.assert_called_once()
        win._finish_report.assert_called_once()
        self.assertFalse(win._auto_sequence_active)

    def test_old_timer_does_not_launch_in_next_plan(self):
        cb = Mock()
        with patch("garden_pilot.orchestration.sequence.QTimer.singleShot") as delay:
            self.seq._later(300, cb)
            self.seq.start_background_plan(["daily"], "next")
            delay.call_args.args[1]()
        cb.assert_not_called()


class RunnerFailureTests(unittest.TestCase):
    def test_thread_failure_releases_runner_for_next_request(self):
        server = RunnerServer.__new__(RunnerServer)
        server._lock = threading.RLock()
        server._active = server._active_conn = None
        server._busy = False
        server.exit_event = threading.Event()
        server.session, server.elevated, server.token = 3, False, "test"
        server.log = Mock()
        server._send_to = Mock(return_value=True)
        requests = [{"cmd": "hello", "token": "test"}]
        requests += [{"cmd": "launch", "job_id": key, "id": key, "expected_pid": os.getpid(),
                      "expected_session": 3} for key in ("a", "b")]
        with patch("garden_pilot.child_session.runner.protocol.read_message",
                   side_effect=[*((message, b"") for message in requests), ConnectionError()]), \
                patch("garden_pilot.child_session.runner.threading.Thread", side_effect=RuntimeError("start")):
            server._serve_conn(Mock())
        events = [c.args[1] for c in server._send_to.call_args_list if c.args[1].get("event") == "finished"]
        self.assertEqual([r["job_id"] for r in events], ["a", "b"])
        self.assertTrue(all(not r["ok"] for r in events))
        self.assertFalse(server._busy)
        self.assertIsNone(server._active)

    def test_cancel_during_ack_targets_only_sent_command(self):
        client = RunnerClient()
        client._sock, client._closed = Mock(), False
        client._info = {"session": 7, "pid": 15, "version": AGENT_VERSION, "build": BUILD_ID}
        flag = threading.Event()
        with patch("garden_pilot.child_session.client.protocol.send_message",
                   side_effect=lambda *_: flag.set()) as send:
            reply = client.run_command("run_worker", stop_requested=flag.is_set, ack_timeout=1)
        messages = [c.args[1] for c in send.call_args_list]
        self.assertTrue(reply["stopped"])
        self.assertEqual([m["cmd"] for m in messages], ["run_worker", "stop"])
        self.assertEqual(messages[0]["job_id"], messages[1]["job_id"])
        self.assertFalse(client._pending)


class LegacyLaneProgressTests(unittest.TestCase):
    """兼容轨道只推进模拟时钟，不创建窗口或执行器。"""

    def setUp(self):
        self.timers = []
        timer = self.enterContext(patch("garden_pilot.orchestration.lanes.QTimer"))
        timer.singleShot.side_effect = lambda delay, callback: self.timers.append((delay, callback))
        self.clock = self.enterContext(patch("garden_pilot.orchestration.lanes.time"))
        self.clock.monotonic.return_value = 10
        self.tail = self.enterContext(patch("garden_pilot.orchestration.lanes.pending_group", return_value=[]))
        self.win = Mock(_lane_release_pending=set(), _schedule_queue=[], boards={})
        self.lanes = ParallelLanes(self.win)
        self.lanes.start_lane_executor = Mock()
        self.win._advance_parallel_lane = self.lanes.advance_lane
        self.win._start_parallel_lane_step = self.lanes.start_lane_step
        self.win._wait_and_advance_parallel_lane = self.lanes.wait_and_advance_lane
        self.win._finish_parallel_lane = self.lanes.finish_lane

    def next_timer(self, expected_delay):
        delay, callback = self.timers.pop(0)
        self.assertEqual(delay, expected_delay)
        return callback

    def new_lane(self):
        lane = AutoLaneState("client", "客户端", ["daily"], [("engine", ["daily"])])
        self.win._parallel_run = ParallelAutoRun("测试", "", lane.task_keys, [lane])
        self.lanes.advance_lane("client")
        return lane

    def test_retry_drain_and_tail_ignore_previous_phase(self):
        self.win._release_lane_game_for_next.side_effect = [False, True, True]
        self.tail.return_value = [("worker", ["garden"])]
        lane = self.new_lane()
        self.assertEqual(lane.progress.phase, Phase.SWITCHING)
        self.lanes.resume_lane_release("client", False)
        self.assertEqual(lane.groups, [("engine", ["daily"])])
        self.next_timer(3000)()
        self.assertEqual(lane.progress.attempt, 2)
        launch = self.next_timer(300)
        launch()
        self.lanes.start_lane_executor.assert_called_once_with("client", ["daily"], "engine", True)
        lane.active_kind = ""
        lane.executor = object()
        self.lanes.schedule_lane_advance("client")
        self.next_timer(600)()
        self.assertEqual(lane.progress.phase, Phase.DRAINING)
        self.tail.assert_not_called()
        lane.executor = None
        self.next_timer(200)()
        self.assertEqual(lane.current_keys, ["garden"])
        launch()
        self.assertEqual(self.lanes.start_lane_executor.call_count, 1)
        self.next_timer(0)()
        self.lanes.start_lane_executor.assert_called_with("client", ["garden"], "worker", True)
        lane.active_kind = ""
        self.lanes.schedule_lane_advance("client")
        self.next_timer(600)()
        self.tail.assert_called_once_with(["daily"])
        self.assertTrue(lane.done)
        self.win._maybe_finish_parallel_run.assert_called_once()

    def test_old_start_and_wait_cannot_act_on_reused_lane_id(self):
        self.new_lane()
        launch = self.next_timer(300)
        old = self.new_lane()
        launch()
        self.lanes.start_lane_executor.assert_not_called()
        self.next_timer(300)()
        old.active_kind = ""
        self.lanes.schedule_lane_advance("client")
        wait = self.next_timer(600)
        new = self.new_lane()
        self.next_timer(300)()
        new.active_kind = ""
        new.executor = object()
        self.lanes.schedule_lane_advance("client")
        self.clock.monotonic.return_value = 69.9
        self.next_timer(600)()
        self.clock.monotonic.return_value = 70
        wait()
        self.assertFalse(new.failed)
        self.win._abort_parallel_run.assert_not_called()
        self.next_timer(200)()
        self.assertTrue(new.failed)
        self.win._abort_parallel_run.assert_called_once_with(mark_done=False)


class LocationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "settings.json"
        self.enterContext(patch.object(config, "settings_path", return_value=self.path))
        self.enterContext(patch.object(child_session, "in_runner", return_value=False))

    def test_invalid_position_cannot_fall_back_to_local(self):
        win = Mock(_auto_sequence_active=True, _run_location=None)
        for raw in ("{", "[]", "{}", '{"games":{"nte":"false"}}'):
            self.path.write_text(raw, encoding="utf-8")
            self.assertFalse(GardenWindow._pin_location(win, ["nte_routine"], False))
            self.assertIsNone(win._run_location)
            self.assertEqual(win._active_auto_game, "")
        self.assertEqual(win._report_start_failure.call_count, 4)

    def test_position_is_bound_through_launch_worker_and_close(self):
        win = Mock(_run_location=None)
        self.path.write_text('{"games":{"nte":true}}')
        self.assertTrue(GardenWindow._pin_location(win, ["nte_routine"], True))
        location = win._run_location
        location.bind({"session": 9, "pid": 11})
        self.path.write_text('{"games":{"nte":false}}')
        self.assertTrue(GardenWindow._pin_location(win, ["nte_routine"], True))
        self.assertIs(win._run_location, location)
        with patch.object(child_session, "_manager") as mgr, child_session.use_location(location):
            mgr.run_step.return_value = {"ok": True}
            self.assertTrue(child_session.route_close("nte", Mock()))
            self.assertIs(mgr.run_step.call_args.kwargs["location"], location)
            self.assertFalse(child_session.route_close("sp", Mock()))
            mgr.run_step.assert_called_once()
        self.assertTrue(GardenWindow._pin_location(win, ["nte_routine"], False))
        self.assertFalse(win._run_location.remote)

    def test_child_frames_reach_report_without_desktop_capture(self):
        self.enterContext(patch.object(run_reports, "REPORT_ROOT", self.root))
        self.enterContext(patch.object(run_reports, "HISTORY_PATH", self.root / "history.json"))
        self.enterContext(patch.object(run_reports, "prune_reports"))
        find = self.enterContext(patch.object(run_reports, "find_game_window"))
        for has_frame in (False, True):
            win = Mock(_run_location=child_session.RunLocation("sp", True), report_recorder=None)
            ReportsWindowMixin._begin_report(win, "test", ["sp_daily"], ["sp"])
            win._attach_report_evidence.assert_not_called()
            recorder = win.report_recorder
            self.addCleanup(recorder.finish, "stopped")
            recorder._grab_capture = Mock(side_effect=AssertionError("host capture"))
            self.assertIsNone(recorder._sample_frame())
            if has_frame:
                self.send_frame(recorder)
            recorder.finish("success")
            recorder._grab_capture.assert_not_called()
            doc = json.loads(recorder.json_path.read_text(encoding="utf8"))
            self.assertEqual(doc["run_location"]["desktop"], "child")
            self.assertEqual(bool(doc["run_location"]["missing_frames"]), not has_frame)
            self.assertEqual(bool(recorder.frame_count), has_frame)
        find.assert_not_called()

    def send_frame(self, recorder):
        client = RunnerClient()
        client._sock, client._closed = object(), False
        client._info = {"session": 7, "pid": 15, "version": AGENT_VERSION, "build": BUILD_ID}
        server = RunnerServer.__new__(RunnerServer)
        server.log = Mock()
        server._send_to = lambda conn, msg, payload: client._handler(msg, payload)
        frame = np.full((90, 160, 3), 128, np.uint8)
        capture = Mock(last_black_frame=False)
        capture.grab.return_value = frame

        def send(cmd, job_id, **kwargs):
            server._checkpoint(capture, lambda image: server._send_preview(None, job_id, image))
            client._handler({"event": "finished", "job_id": job_id, "ok": True}, b"")
            return {"ok": True}

        client.call = send
        result = client.run_command("run_worker", on_frame=recorder.frame,
                                    location=recorder.location, execution_timeout=1)
        self.assertTrue(result["ok"])
        self.assertEqual(recorder.location.identity, (7, 15))
