"""子会话运行器：后台线程发出的任务日志/状态必须能到达宿主。"""

import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal

from garden_pilot.child_session.runner import RunnerServer


class _BackgroundLogWorker(QObject):
    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, keys, use_ocr, foreground):
        super().__init__()
        self.keys = keys
        self.stop_requested = False
        self.current_key = ""
        self.results = [{"key": "sp_daily", "outcome": "success"}]
        self.failures = []

    def run(self):
        def background():
            self.log.emit("后台线程日志")
            self.status.emit("后台状态")

        thread = threading.Thread(target=background)
        thread.start()
        thread.join()
        self.finished.emit()


class RunnerLogForwardingTests(unittest.TestCase):
    def test_background_thread_log_and_status_reach_host_without_event_loop(self):
        server = RunnerServer.__new__(RunnerServer)
        server._lock = threading.RLock()
        server._active = None
        stop_event = threading.Event()
        server._active = {"job_id": "job-1", "stop_event": stop_event, "conn": None, "worker": None}
        runner_logs = []
        server.log = runner_logs.append
        sent = []
        server._send_to = lambda conn, message, payload=None: sent.append(message) or True

        fake_spec = SimpleNamespace(game="sp")
        fake_module = SimpleNamespace(validate_run_settings=lambda: None,
                                      prepare_run=lambda keys, auto=False: None)
        fake_registry = SimpleNamespace(get=lambda game: fake_module)
        req = {"job_id": "job-1", "keys": ["sp_daily"], "use_ocr": False,
               "foreground": False, "scheduled": False, "following_client": False}
        with patch("garden_pilot.modules.REGISTRY", fake_registry), \
                patch("garden_pilot.tasks.get_spec", return_value=fake_spec), \
                patch("garden_pilot.orchestration.executor.Worker", _BackgroundLogWorker):
            result = server._run_worker(req, stop_event, conn=None)

        self.assertTrue(result["ok"])
        messages = [str(item.get("message")) for item in sent if item.get("event") == "log"]
        statuses = [str(item.get("message")) for item in sent if item.get("event") == "status"]
        self.assertIn("后台线程日志", messages)
        self.assertIn("后台状态", statuses)
        self.assertIn("后台线程日志", runner_logs)


if __name__ == "__main__":
    unittest.main()
