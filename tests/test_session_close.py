"""离线验证会话隔离、辅助进程退出与跨游戏切换。"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil

from garden_app import GardenWindow
from garden_pilot import child_session, session
from garden_pilot.child_session import win_api
from garden_pilot.games import WW
from garden_pilot.modules.dna import DnaModule
from garden_pilot.nte.launcher import close_nte_session
from garden_pilot.orchestration.lanes import ParallelLanes
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.state import AutoLaneState, GameReleaseWait, ParallelAutoRun, ReleaseDecision


def process(pid, parent=1, name="helper.exe", exe=""):
    return Mock(pid=pid, info={"pid": pid, "ppid": parent, "name": name, "exe": exe})


class SessionCloseTests(unittest.TestCase):
    def setUp(self):
        self.log = Mock()
        self.enterContext(patch.object(child_session, "in_runner", return_value=False))
        self.enabled = self.enterContext(patch.object(child_session, "enabled_for", return_value=False))
        self.manager = self.enterContext(patch.object(child_session, "_manager"))
        self.window = self.enterContext(patch.object(session, "find_game_window", return_value=None))
        self.post = self.enterContext(patch.object(session.win32gui, "PostMessage"))
        self.enterContext(patch.object(session, "_configured_root", return_value=None))
        self.processes = self.enterContext(patch.object(psutil, "process_iter", return_value=[]))
        self.wait = self.enterContext(patch.object(psutil, "wait_procs", return_value=([], [])))

    def test_remote_failure_never_falls_back_to_desktop(self):
        self.enabled.return_value = True
        for connected in (False, True):
            self.manager.runner_connected.return_value = connected
            self.manager.run_step.side_effect = OSError("断开")
            self.assertFalse(session.close_game_session("wuthering", self.log))
            self.assertFalse(close_nte_session(self.log))
            self.assertFalse(DnaModule().close_after_run(self.log))
        with patch.object(child_session, "_manager", None):
            self.assertFalse(session.close_game_session("sp", self.log))
        self.window.assert_not_called()
        self.processes.assert_not_called()

    def test_cloud_exit_preserves_after_run_command(self):
        self.enabled.return_value = True
        self.manager.run_step.return_value = {"ok": True}
        self.assertTrue(DnaModule().close_after_run(self.log))
        self.manager.run_step.assert_called_once_with(
            "close_session", {"game_key": "dna", "after_run": True}, on_log=self.log
        )
        self.window.assert_not_called()

    def test_runner_closes_locally_even_when_game_is_routed(self):
        self.enabled.return_value = True
        with patch.object(child_session, "in_runner", return_value=True):
            self.assertTrue(close_nte_session(self.log, grace_seconds=0))
        self.manager.run_step.assert_not_called()
        self.window.assert_called_once()

    def test_children_checked_individually_in_any_order(self):
        gone = process(106, 102)
        gone.is_running.return_value = False
        self.processes.return_value = [
            process(103, 102),
            process(102, 101),
            process(101, name="launcher.exe", exe=r"F:\Wuthering Waves\launcher.exe"),
            process(104, 101),  # 另一会话
            process(105, 104),  # 不可沿另一会话的父节点继续扩展
            gone,  # 已自行退出
            process(107, name="launcher.exe", exe=r"C:\Other\launcher.exe"),
            process(108, name="client-win64-shipping.exe"),
        ]
        ids = {os.getpid(): 7, 101: 7, 102: 7, 103: 7, 104: 3, 105: 7, 108: 3}
        with patch.object(win_api, "process_session_id", side_effect=ids.get):
            matched = {proc.pid for proc in session._session_processes(WW, ())}
        self.assertEqual(matched, {101, 102, 103})

    def test_unverified_live_process_blocks_switch_without_terminating(self):
        game = process(101, name="HTGame.exe")
        self.processes.return_value = [game]
        with patch.object(win_api, "process_session_id", return_value=None):
            self.assertFalse(close_nte_session(self.log, grace_seconds=0))
        game.terminate.assert_not_called()
        game.kill.assert_not_called()

    def test_stale_or_unverified_window_is_not_closed(self):
        self.window.return_value = SimpleNamespace(hwnd=88, pid=41)
        for actual_pid in (41, 42):
            with patch.object(session.win32process, "GetWindowThreadProcessId", return_value=(1, actual_pid)), \
                    patch.object(win_api, "process_session_id", side_effect=OSError):
                session.close_game_session("wuthering", self.log, grace_seconds=0)
        self.post.assert_not_called()

    def test_disappearing_launcher_is_not_a_failure(self):
        launcher = process(101, name="NTEGlobalGame.exe")
        launcher.terminate.side_effect = psutil.NoSuchProcess(101)
        self.processes.side_effect = [[launcher], []]
        with patch.object(session, "_in_own_session", return_value=True):
            self.assertTrue(close_nte_session(self.log, grace_seconds=0))
        launcher.terminate.assert_called_once()
        launcher.kill.assert_not_called()
        self.assertNotIn("失败", str(self.log.call_args_list))
        self.assertEqual(self.processes.call_count, 2)

    def test_orphaned_child_is_checked_even_after_launcher_disappears(self):
        launcher = process(101, name="NTELauncher.exe")
        helper = process(102, parent=101)
        self.processes.side_effect = [[helper, launcher], [helper], [helper]]
        self.wait.side_effect = [([launcher], [helper]), ([], [helper])]
        with patch.object(session, "_in_own_session", return_value=True):
            self.assertFalse(close_nte_session(self.log, grace_seconds=0))
        helper.kill.assert_called_once()
        launcher.kill.assert_not_called()
        self.assertIn("仍有异环进程未退出", self.log.call_args.args[0])

    def test_scan_error_is_not_reported_as_clean_exit(self):
        self.processes.side_effect = OSError("枚举失败")
        self.assertFalse(close_nte_session(self.log, grace_seconds=0))
        self.assertIn("枚举失败", self.log.call_args.args[0])


class ReleaseWaitTests(unittest.TestCase):
    def test_in_flight_close_can_confirm_exit_after_deadline_only_once(self):
        decisions = []
        with patch("garden_pilot.orchestration.state.time") as clock:
            clock.monotonic.return_value = 10
            wait = GameReleaseWait("测试")
            done = wait.begin(decisions.append)
            self.assertIsNone(wait.begin(decisions.append))
            clock.monotonic.return_value = 131
            done(True)
            done(False)
            self.assertIsNone(wait.begin(decisions.append))
        self.assertEqual(decisions, [ReleaseDecision.RELEASED])


class GameSwitchTests(unittest.TestCase):
    def setUp(self):
        self.win = Mock(
            _active_auto_game="wuthering", _auto_sequence_active=True,
            _auto_release_pending=False, _lane_release_pending=set(),
            _pending_closes=0, _auto_plans=[],
        )
        self.win._close_session_async = lambda *a, **kw: GardenWindow._close_session_async(
            self.win, *a, **kw
        )
        self.start = self.enterContext(patch("garden_app.BackgroundTask")).return_value.start
        self.clock = self.enterContext(patch("garden_pilot.orchestration.state.time"))
        self.clock.monotonic.return_value = 10
        self.seq = AutoSequence(self.win)

    def test_error_requeues_once_and_success_clears_wait(self):
        callback = lambda result: self.seq.on_release(result, "worker", ["x"], "下个任务")
        with patch("garden_pilot.orchestration.sequence.QTimer") as timer:
            self.seq.release_game_for_next("sp", callback)
            self.start.call_args.kwargs["on_error"]("连接中断")
            self.assertEqual(self.win._auto_plans, [("worker", ["x"])])
            timer.singleShot.assert_called_once()
            self.assertEqual(self.win._pending_closes, 0)
            self.seq.release_game_for_next("sp", callback)
            self.start.call_args.kwargs["on_result"](True)
            self.win._launch_auto_plan.assert_called_once()
            self.assertEqual(self.win._active_auto_game, "")
            timer.singleShot.call_args.args[1]()
            self.win._run_next_auto_plan.assert_not_called()

    def test_single_lane_retry_does_not_reset_timeout(self):
        resume = Mock()
        for now in (10, 129):
            self.clock.monotonic.return_value = now
            self.seq.release_game_for_next("sp", resume)
            self.start.call_args.kwargs["on_result"](False)
        self.clock.monotonic.return_value = 130
        self.assertFalse(self.seq.release_game_for_next("sp", resume))
        self.assertEqual(self.start.call_count, 2)
        self.assertFalse(self.win._auto_release_pending)
        self.assertEqual(resume.call_count, 2)
        self.win._finish_auto_sequence.assert_called_once()
        self.assertIs(self.win._auto_run_failed, True)
        self.assertIn("鸣潮", self.win._auto_error)
        self.win._launch_auto_plan.assert_not_called()

    def test_both_paths_ignore_previous_attempt_during_retry(self):
        client = AutoLaneState("client", "客户端", [], [])
        client.active_game = "wuthering"
        self.win._parallel_run = ParallelAutoRun("测试", "", [], [client])
        lanes = ParallelLanes(self.win)
        self.win._close_session_async = Mock()
        for name, release, pending in (
            ("serial", self.seq.release_game_for_next, lambda: self.win._auto_release_pending),
            ("legacy", lambda game, cb: lanes.release_lane_game(client, game, cb),
             lambda: "client" in self.win._lane_release_pending),
        ):
            with self.subTest(path=name):
                results = []
                self.assertFalse(release("sp", results.append))
                first = self.win._close_session_async.call_args.args[2]
                first(False)
                self.assertFalse(pending())
                self.assertFalse(release("sp", results.append))
                second = self.win._close_session_async.call_args.args[2]
                first(True)
                self.assertTrue(pending())
                self.assertEqual(results, [False])
                second(True)
                second(False)
                self.assertFalse(pending())
                self.assertEqual(results, [False, True])

    def test_old_lane_close_cannot_clear_new_run_wait(self):
        lanes = ParallelLanes(self.win)
        resume = Mock()
        self.win._plan_limits = None
        for name in ("old", "new"):
            lane = AutoLaneState("client", "客户端", [], [])
            lane.active_game = "wuthering"
            self.win._parallel_run = ParallelAutoRun(name, "", [], [lane])
            lanes.release_lane_game(lane, "sp", resume)
            if name == "old":
                self.win._parallel_run.aborted = True
                lanes.finalize_abort()
                self.assertFalse(self.win._lane_release_pending)
        old, new = self.start.call_args_list
        old.kwargs["on_result"](True)
        self.assertEqual(self.win._lane_release_pending, {"client"})
        resume.assert_not_called()
        new.kwargs["on_result"](True)
        self.assertFalse(self.win._lane_release_pending)
        resume.assert_called_once_with(True)

    def test_parallel_timeout_only_finishes_affected_lane(self):
        client = AutoLaneState("client", "客户端", [], [])
        cloud = AutoLaneState("cloud", "云游戏", [], [])
        client.active_game = "wuthering"
        self.win._parallel_run = ParallelAutoRun("测试", "", [], [client, cloud])
        lanes = ParallelLanes(self.win)
        self.win._finish_parallel_lane = lanes.finish_lane
        resume = Mock()
        lanes.release_lane_game(client, "sp", resume)
        self.clock.monotonic.return_value = 130
        self.start.call_args.kwargs["on_result"](False)
        self.assertTrue(client.done and client.failed)
        self.assertIn("鸣潮", client.error)
        self.assertFalse(cloud.done or cloud.failed)
        self.assertFalse(self.win._lane_release_pending)
        resume.assert_not_called()
