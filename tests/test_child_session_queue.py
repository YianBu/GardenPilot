"""离线模拟子会话竞争、超时与误派发。"""

import threading
import unittest
from garden_pilot.child_session.protocol import AGENT_VERSION, BUILD_ID
from unittest.mock import Mock, patch

from garden_pilot import child_session
from garden_pilot.child_session.client import RunnerClient
from garden_pilot.child_session.executors import ChildLaunchWorker, ChildPilotWorker
from garden_pilot.child_session.manager import ChildSessionManager
from garden_pilot.child_session.runner import RunnerServer


class CommandQueueTests(unittest.TestCase):
    def setUp(self):
        self.client = RunnerClient()
        self.client._sock = object()
        self.client._closed = False
        self.client._info = {"session": 7, "pid": 15, "version": AGENT_VERSION, "build": BUILD_ID}
        self.client.call = Mock(return_value={"ok": True})
        self.client.fire = Mock(return_value=True)

    def test_old_build_cannot_launch_or_run_but_can_close(self):
        self.client._info["build"] = "old"
        self.client.call.return_value = {"ok": True, "finished": True}
        for cmd in ("launch", "run_test", "run_worker", "run_engine"):
            result = self.client.run_command(cmd)
            self.assertFalse(result["ok"])
            self.assertIn("重新连接", result["error"])
        self.client.call.assert_not_called()
        self.assertTrue(self.client.run_command("close_session")["ok"])

    def test_remote_exceptions_always_finish_once(self):
        for worker in (ChildPilotWorker(["nte_routine"], True, False), ChildLaunchWorker("sp")):
            manager = Mock()
            manager.run_step.side_effect = ImportError("resolve_completion")
            finished = Mock()
            worker.finished.connect(finished)
            with patch.object(child_session, "get_manager", return_value=manager):
                worker.run()
            finished.assert_called_once()
            if isinstance(worker, ChildPilotWorker):
                self.assertIn("resolve_completion", worker.failures[0])
            else:
                self.assertIn("resolve_completion", worker.error)
                finished.assert_called_with(False)

    def test_host_launcher_exit_confirmed_before_remote_dispatch(self):
        import os

        def process(pid, name, path=""):
            proc = Mock(pid=pid, info={"name": name})
            proc.exe.return_value = path
            return proc

        launcher = process(201, "SilverPalaceLauncherCN.exe")
        monitor = process(202, "SilverPalaceMonitorCN.exe")
        other = process(203, "launcher.exe", r"C:\Games\Other\launcher.exe")
        game = process(204, "SilverPalaceClient-Win64-Shipping.exe")
        child = process(205, "SilverPalaceLauncherCN.exe")
        generic = process(206, "launcher.exe", r"C:\Games\Silver Palace\launcher.exe")
        untouched = [other, game, child]
        host = [launcher, monitor, generic]
        events = []
        for proc in host:
            proc.terminate.side_effect = lambda: events.append("close")
        def dispatch(cmd, **kwargs):
            events.append(cmd)
            return {"ok": True, "finished": True}
        self.client.call.side_effect = dispatch
        with (patch("psutil.process_iter", side_effect=[host + untouched, untouched]),
              patch("psutil.wait_procs", side_effect=lambda *a, **k: events.append("wait")),
              patch.object(child_session, "in_runner", return_value=False),
              patch("garden_pilot.child_session.win_api.process_session_id",
                    side_effect=lambda pid: 7 if pid == 205 and pid != os.getpid() else 1)):
            result = self.client.run_command("launch", {"game_key": "sp"},
                                             location=child_session.RunLocation("sp", True))
        self.assertTrue(result["ok"], result)
        self.assertEqual(events, ["close", "close", "close", "wait", "launch"])
        for proc in untouched:
            proc.terminate.assert_not_called()

    def test_host_launcher_still_running_or_cancelled_prevents_dispatch(self):
        proc = Mock(pid=201, info={"name": "SilverPalaceLauncherCN.exe"})
        with (patch("psutil.process_iter", return_value=[proc]),
              patch("psutil.wait_procs"),
              patch.object(child_session, "in_runner", return_value=False),
              patch("garden_pilot.child_session.win_api.process_session_id", return_value=1)):
            result = self.client.run_command("launch", {"game_key": "sp"},
                                             location=child_session.RunLocation("sp", True))
            self.assertIn("仍在运行", result["error"])
            self.assertEqual(proc.terminate.call_count, 2)
            proc.terminate.reset_mock()
            result = self.client.run_command("launch", {"game_key": "sp"}, stop_requested=lambda: True,
                                             location=child_session.RunLocation("sp", True))
            self.assertTrue(result["stopped"])
            proc.terminate.assert_not_called()
        self.client.call.assert_not_called()

    def test_preview_separates_task_failures_from_connection_errors(self):
        manager = ChildSessionManager()
        manager.ensure_ready = Mock(return_value=(True, ""))
        manager._emit_status = Mock()
        manager._last_error = "之前的连接错误"
        error = "白银之城历练失败；城市地产失败；未确认可继续的界面"
        failed = dict(event="finished", ok=False, error=error, failures=[error])
        def execute(cmd, params, **kwargs):
            kwargs["on_active"](cmd)
            kwargs["on_active"]("")
            return failed
        manager._client.run_command = execute
        self.assertEqual(manager.run_step("run_worker")["error"], error)
        self.assertEqual(manager._last_error, "")
        manager._client.run_command = Mock(return_value=dict(ok=False, error="子会话连接已断开"))
        manager.run_step("run_worker")
        self.assertEqual(manager._last_error, "子会话连接已断开")

    def test_cancel_before_and_during_ready(self):
        manager = Mock()
        flag = threading.Event()
        flag.set()
        result = ChildSessionManager.run_step(manager, "launch", stop_requested=flag.is_set)
        self.assertTrue(result["stopped"])
        manager.ensure_ready.assert_not_called()
        flag.clear()
        manager.ensure_ready.side_effect = lambda **_: (flag.set() or True, "")
        result = ChildSessionManager.run_step(manager, "launch", stop_requested=flag.is_set)
        self.assertTrue(result["stopped"])
        manager._client.run_command.assert_not_called()

    def test_cancel_waiter_does_not_stop_owner_or_send(self):
        flag, waiting = threading.Event(), threading.Event()
        def cancel():
            waiting.set()
            return flag.is_set()

        results = []
        with self.client._command_lock:
            t = threading.Thread(target=lambda: results.append(
                self.client.run_command("launch", stop_requested=cancel)))
            t.start()
            self.assertTrue(waiting.wait(1))
            flag.set()
            t.join(1)
            self.assertFalse(t.is_alive())
            self.assertTrue(results[0]["stopped"])
            result = self.client.run_command("launch", queue_timeout=0.01)
            self.assertIn("排队超时", result["error"])
        self.client.call.assert_not_called()
        self.client.fire.assert_not_called()

    def test_workers_never_send_unscoped_stop(self):
        with patch.object(child_session, "get_manager") as manager:
            ChildPilotWorker(["daily"], False, False).stop()
            ChildLaunchWorker("wuthering").stop()
            manager.assert_not_called()

    def test_runner_ignores_late_stop(self):
        server = Mock(_lock=threading.Lock())
        event = threading.Event()
        server._active = {"job_id": "second", "stop_event": event}
        self.assertFalse(RunnerServer._request_stop(server, "first"))
        self.assertFalse(event.is_set())
        self.assertTrue(RunnerServer._request_stop(server, "second"))
        self.assertTrue(event.is_set())

    def test_only_current_job_can_update_hud_task(self):
        def dispatch(cmd, job_id, **kwargs):
            for job, key in [("old", "nte_routine"), (job_id, "dna_daily"), (job_id, "nte_gift")]:
                self.client._handler({"event": "task", "job_id": job, "key": key}, b"")
            return {"ok": True, "finished": True}
        self.client.call.side_effect = dispatch
        worker = ChildPilotWorker(["nte_routine", "nte_gift"], True, False)
        updates = Mock(side_effect=worker._task_started)
        self.client.run_command("run_worker", {"keys": worker.task_keys}, on_task=updates)
        updates.assert_called_once_with("nte_gift")
        self.assertEqual(worker.current_key, "nte_gift")

    def test_late_result_cannot_end_current_command(self):
        flag = threading.Event()
        def dispatch(cmd, **kwargs):
            self.client._handler({"event": "finished", "job_id": "old", "ok": True}, b"")
            flag.set()
            return {"ok": True}

        self.client.call.side_effect = dispatch
        result = self.client.run_command("launch", stop_requested=flag.is_set, stop_timeout=0)
        self.assertTrue(result["stopped"])
        self.assertFalse(result["ok"])
        job = self.client.call.call_args.kwargs["job_id"]
        self.client.fire.assert_called_once_with("stop", job_id=job)

    def test_only_current_update_extends_default_launch_timeout(self):
        def dispatch(cmd, job_id, **kwargs):
            for identity in ("old", job_id, job_id):
                self.client._handler({"event": "launch_update", "job_id": identity}, b"")
            # 让默认的 0 秒时限先到期，再返回更新完成。
            timer = threading.Timer(.25, self.client._handler,
                                    args=({"event": "finished", "ok": True, "job_id": job_id}, b""))
            timer.start()
            self.addCleanup(timer.join)
            return {"ok": True}

        self.client.call.side_effect = dispatch
        notices = []
        with patch.dict("garden_pilot.child_session.client.COMMAND_TIMEOUTS", launch=0):
            self.assertTrue(self.client.run_command("launch", on_log=notices.append)["ok"])
        self.assertEqual(len(notices), 1)
        self.assertIn("更新延期", notices[0])
        self.client.fire.assert_not_called()
        result = self.client.run_command("launch", execution_timeout=0, on_log=notices.append)
        self.assertEqual(len(notices), 1)
        self.assertIn("通信超时", result["error"])
        self.client.fire.assert_called_once()

    def test_timeout_blocks_until_runner_idle(self):
        result = self.client.run_command("launch", execution_timeout=0, stop_timeout=0)
        self.assertIn("超时", result["error"])
        self.assertFalse(result["stopped"])
        self.client.call.reset_mock()
        self.client.call.return_value = {"busy": True, "ok": True}
        self.assertFalse(self.client.run_command("run_worker")["ok"])
        self.client.call.assert_called_once_with("status", timeout=2)
        self.client.call.side_effect = [{"ok": True, "busy": False}, {"ok": True, "finished": True}]
        self.assertTrue(self.client.run_command("run_worker")["ok"])

    def test_logoff_after_plan_uses_manager(self):
        manager = Mock()
        manager.logoff_for_plan.return_value = (True, "已关闭并注销子会话。")
        with patch.object(child_session, "_manager", manager):
            self.assertEqual(
                child_session.logoff_after_plan(), (True, "已关闭并注销子会话。")
            )
            manager.logoff_for_plan.assert_called_once_with()
        with patch.object(child_session, "_manager", None):
            ok, message = child_session.logoff_after_plan()
            self.assertFalse(ok)
            self.assertIn("无需注销", message)

    def test_logoff_for_plan_disconnects_and_logs_off(self):
        manager = ChildSessionManager()
        manager._connected = True
        manager._runner_info = {"pid": 1}
        manager._last_error = ""
        manager._disconnect_gui = Mock()
        with patch.object(ChildSessionManager, "_is_gui_thread", return_value=True), \
                patch(
                    "garden_pilot.child_session.manager.win_api.child_session_id",
                    return_value=None,
                ):
            ok, message = ChildSessionManager.logoff_for_plan(manager)
        self.assertTrue(ok)
        self.assertEqual(message, "已关闭并注销子会话。")
        manager._disconnect_gui.assert_called_once_with(logoff=True)

    def test_logoff_for_plan_skips_when_not_connected(self):
        manager = ChildSessionManager()
        manager._connected = False
        manager._runner_info = {}
        manager._last_error = ""
        manager._disconnect_gui = Mock()
        with patch.object(ChildSessionManager, "_is_gui_thread", return_value=True), \
                patch(
                    "garden_pilot.child_session.manager.win_api.child_session_id",
                    return_value=None,
                ):
            ok, message = ChildSessionManager.logoff_for_plan(manager)
        self.assertFalse(ok)
        self.assertIn("无需注销", message)
        manager._disconnect_gui.assert_not_called()

    def test_logoff_for_plan_reports_windows_refusal(self):
        manager = ChildSessionManager()
        manager._connected = True
        manager._runner_info = {"pid": 1}
        manager._last_error = ""
        manager._disconnect_gui = Mock(
            side_effect=lambda logoff=True: setattr(
                manager, "_last_error", "Windows 拒绝注销子会话。"
            )
        )
        with patch.object(ChildSessionManager, "_is_gui_thread", return_value=True), \
                patch(
                    "garden_pilot.child_session.manager.win_api.child_session_id",
                    return_value=None,
                ):
            ok, message = ChildSessionManager.logoff_for_plan(manager)
        self.assertFalse(ok)
        self.assertEqual(message, "注销子会话失败：Windows 拒绝注销子会话。")

    def test_preview_toggle_only_shows_or_hides_window(self):
        manager = ChildSessionManager.__new__(ChildSessionManager)
        preview = Mock()
        preview.isVisible.return_value = False
        manager._preview = preview
        manager._update_preview_status = Mock()
        manager._emit_status = Mock()
        with patch.object(ChildSessionManager, "_is_gui_thread", return_value=True):
            self.assertFalse(ChildSessionManager.preview_visible(manager))
            ChildSessionManager.toggle_preview(manager)
            preview.show_preview.assert_called_once_with()
            preview.isVisible.return_value = True
            self.assertTrue(ChildSessionManager.preview_visible(manager))
            ChildSessionManager.toggle_preview(manager)
            preview.hide_preview.assert_called_once_with()
            preview.view.disconnect_session.assert_not_called()
        self.assertEqual(manager._emit_status.call_count, 2)
        self.assertEqual(manager._update_preview_status.call_count, 2)

    def test_reconnected_runner_cannot_take_over(self):
        location = child_session.RunLocation("nte", True)
        location.bind({"session": 7, "pid": 16})
        result = self.client.run_command("launch", location=location)
        self.assertFalse(result["ok"])
        self.client.call.assert_not_called()
        self.assertEqual(location.identity, (7, 16))
