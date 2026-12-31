"""Exercise the actual client, protocol and server over private local connections."""

import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from garden_pilot.child_session.manager import ChildSessionManager
from tools.child_session_probe import OfflineRunner, channel, probe, run_job


class ChildSessionProtocolTests(unittest.TestCase):
    def test_parallel_model_and_serial_control(self):
        measurements = probe()
        self.assertFalse(measurements["real_focus_verified"])
        self.assertEqual(measurements["serial"]["overlap_ms"], 0)
        self.assertEqual(measurements["serial"]["input_order"], ["client", "cloud"])
        self.assertGreater(measurements["two_endpoints"]["overlap_ms"], 0)
        self.assertEqual(measurements["two_endpoints"]["focus_overlap_ms"], 0)
        self.assertEqual(measurements["cancel_cloud"]["input_order"], ["client"])
        self.assertEqual(measurements["cancel_client"]["input_order"], ["cloud"])

    def test_same_runner_rejects_other_connection_stop_quit_and_work(self):
        entered, release = threading.Event(), threading.Event()
        calls = []

        def hold(name, stop):
            calls.append(name)
            entered.set()
            release.wait(3)

        runner = OfflineRunner(hold)
        with channel(runner) as owner, channel(runner) as other, ThreadPoolExecutor(1) as pool:
            job = pool.submit(run_job, owner, "client")
            try:
                self.assertTrue(entered.wait(2))
                with runner._lock:
                    current = runner._active
                self.assertTrue(other.call("status")["busy"])
                self.assertIn("其他步骤", run_job(other, "cloud")["error"])
                self.assertTrue(other.release_pending)
                self.assertFalse(owner.call("stop")["ok"])
                self.assertFalse(owner.call("stop", job_id="stale")["ok"])
                self.assertFalse(other.call("stop", job_id=current["job_id"])["ok"])
                self.assertFalse(other.call("quit")["ok"])
                self.assertFalse(other.stop_active())
                self.assertFalse(runner.exit_event.is_set())
                self.assertFalse(current["stop_event"].is_set())
                self.assertEqual(calls, ["client"])
            finally:
                release.set()
            self.assertTrue(job.result(timeout=3)["ok"])
            self.assertFalse(other.call("status")["busy"])
            self.assertFalse(other.ping()["busy"])
            self.assertFalse(other.release_pending)
            self.assertTrue(run_job(other, "cloud")["ok"])
            self.assertEqual(calls, ["client", "cloud"])

    def test_duplicate_stop_does_not_repeat_worker_cleanup_or_cancel_next_job(self):
        entered, release = threading.Event(), threading.Event()

        def hold(name, stop):
            entered.set()
            release.wait(3)

        runner = OfflineRunner(hold)
        with channel(runner) as owner, ThreadPoolExecutor(1) as pool:
            job = pool.submit(run_job, owner, "client")
            try:
                self.assertTrue(entered.wait(2))
                worker = Mock()
                with runner._lock:
                    runner._active["worker"] = worker
                    job_id = runner._active["job_id"]
                for _ in range(2):
                    self.assertTrue(owner.call("stop", job_id=job_id)["ok"])
                worker.stop.assert_called_once_with()
            finally:
                release.set()
            result = job.result(timeout=3)
            self.assertTrue(result["stopped"])
            self.assertFalse(result["ok"])
            self.assertFalse(owner.stop_active())
            self.assertTrue(run_job(owner, "cloud")["ok"])

    def test_owner_disconnect_blocks_reuse_until_worker_returns(self):
        entered, stopped, release, ended = (threading.Event() for _ in range(4))

        def hold(name, stop):
            if name == "client":
                entered.set()
                if stop.wait(3):
                    stopped.set()
                release.wait(3)

        class NotifyingRunner(OfflineRunner):
            def _end_job(self, stop_event):
                super()._end_job(stop_event)
                ended.set()

        runner = NotifyingRunner(hold)
        with channel(runner) as client, ThreadPoolExecutor(1) as pool:
            job = pool.submit(run_job, client, "client")
            try:
                self.assertTrue(entered.wait(2))
                client.close()
                self.assertFalse(job.result(timeout=3)["ok"])
                self.assertTrue(stopped.wait(2))
                self.assertIn("未确认结束", run_job(client, "cloud")["error"])
            finally:
                release.set()
            self.assertTrue(ended.wait(2))
            self.assertTrue(run_job(client, "cloud")["ok"])

    def test_unconfirmed_stop_blocks_dispatch_and_plan_logoff(self):
        stopped, release, ended = (threading.Event() for _ in range(3))

        def hold(name, stop):
            if stop.wait(2):
                stopped.set()
            release.wait(3)

        class NotifyingRunner(OfflineRunner):
            def _end_job(self, stop_event):
                super()._end_job(stop_event)
                ended.set()

        manager = ChildSessionManager()
        manager._connected = True
        manager._disconnect_gui = Mock()
        with channel(NotifyingRunner(hold)) as client, \
                patch("garden_pilot.child_session.manager.win_api.child_session_id", return_value=7):
            manager._client = client
            try:
                result = client.run_command("run_worker", {"keys": ["client"]},
                                            execution_timeout=0, stop_timeout=0)
                self.assertIn("未确认", result["error"])
                self.assertTrue(stopped.wait(2))
                self.assertTrue(client.ping()["busy"])
                self.assertTrue(client.release_pending)
                self.assertIn("未确认", run_job(client, "cloud")["error"])
                self.assertFalse(manager.logoff_for_plan()[0])
                manager._disconnect_gui.assert_not_called()
            finally:
                release.set()
            self.assertTrue(ended.wait(2))
            self.assertFalse(client.ping()["busy"])
            self.assertFalse(client.release_pending)
            self.assertTrue(manager.logoff_for_plan()[0])
            manager._disconnect_gui.assert_called_once_with(logoff=True)

    def test_lost_acknowledgement_stops_only_the_dispatched_job(self):
        started, stopped, ended = (threading.Event() for _ in range(3))

        def hold(name, stop):
            if name == "client":
                started.set()
                if stop.wait(3):
                    stopped.set()

        class MissingAck(OfflineRunner):
            def _send_to(self, conn, message, payload=None):
                if self._active and "id" in message and not started.is_set():
                    return True  # acknowledge locally but drop the reply
                return super()._send_to(conn, message, payload)

            def _end_job(self, stop_event):
                super()._end_job(stop_event)
                ended.set()

        runner = MissingAck(hold)
        with channel(runner) as client, ThreadPoolExecutor(1) as pool:
            future = pool.submit(run_job, client, "client")
            self.assertTrue(started.wait(2))
            self.assertTrue(client.stop_active())
            result = future.result(timeout=2)
            self.assertTrue(result["stopped"])
            self.assertFalse(result["ok"])
            self.assertTrue(stopped.wait(2))
            self.assertTrue(ended.wait(2))
            self.assertTrue(run_job(client, "cloud")["ok"])

    def test_first_terminal_event_wins_even_if_a_late_result_claims_success(self):
        from garden_pilot.child_session.client import RunnerClient
        from garden_pilot.child_session.protocol import AGENT_VERSION, BUILD_ID

        client = RunnerClient()
        client._sock = object()
        client._closed = False
        client._info = {"session": 7, "pid": 15, "version": AGENT_VERSION, "build": BUILD_ID}

        def replies(cmd, job_id, **kwargs):
            first = {"event": "finished", "job_id": job_id, "ok": False, "error": "first"}
            client._handler(first, b"")
            client._handler(dict(first, ok=True, error=""), b"")
            client._handler({"event": "log", "job_id": job_id, "message": "late"}, b"")
            return {"ok": True}

        log = Mock()
        with patch.object(client, "call", side_effect=replies):
            result = run_job(client, "client", on_log=log)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "first")
        log.assert_not_called()

    def test_manager_cancels_current_and_queued_even_after_ready_flag_resets(self):
        entered, queued = threading.Event(), threading.Event()
        calls = []

        def hold(name, stop):
            calls.append(name)
            if name == "client":
                entered.set()
                stop.wait(3)

        manager = ChildSessionManager()
        manager.ensure_ready = Mock(return_value=(True, ""))
        manager._emit_status = Mock()
        with channel(OfflineRunner(hold)) as client, ThreadPoolExecutor(2) as pool:
            manager._client = client
            first = pool.submit(manager.run_step, "run_worker", {"keys": ["client"]})
            self.assertTrue(entered.wait(2))
            second = pool.submit(manager.run_step, "run_worker", {"keys": ["cloud"]},
                                 stop_requested=lambda: queued.set() or False)
            self.assertTrue(queued.wait(2))
            manager.cancel_pending()
            manager._cancel_gui_calls = False
            self.assertTrue(first.result(timeout=3)["stopped"])
            self.assertTrue(second.result(timeout=3)["stopped"])
            self.assertEqual(calls, ["client"])
            self.assertFalse(manager._busy)
            self.assertTrue(manager.run_step("run_worker", {"keys": ["fresh"]})["ok"])
            self.assertEqual(calls, ["client", "fresh"])
