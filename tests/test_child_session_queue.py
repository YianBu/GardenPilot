"""离线模拟子会话竞争、超时与误派发。"""

import threading
import unittest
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
        self.client._info = {"session": 7, "pid": 15, "version": 2}
        self.client.call = Mock(return_value={"ok": True})
        self.client.fire = Mock(return_value=True)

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

    def test_reconnected_runner_cannot_take_over(self):
        location = child_session.RunLocation("nte", True)
        location.bind({"session": 7, "pid": 16})
        result = self.client.run_command("launch", location=location)
        self.assertFalse(result["ok"])
        self.client.call.assert_not_called()
        self.assertEqual(location.identity, (7, 16))
