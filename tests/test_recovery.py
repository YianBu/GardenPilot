"""离线核对归档、预览恢复、错误交接与启动耗时。"""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from garden_pilot import child_session, run_reports
from garden_pilot.runtime.engine.scope import engine_scope
from garden_pilot.evidence import EvidenceRecorder, WindowFrameSource
from garden_pilot.failure_policy import classify_failure
from garden_pilot.run_timing import StepTiming, summarize
from garden_pilot.sp import engine_config
from garden_pilot.sp.ui.pending import PendingDialog
from garden_pilot.window_reports import ReportsWindowMixin
from garden_pilot.ww.bridge import _watch_task_progress


class LaunchEvidenceTests(unittest.TestCase):
    def test_failed_child_launch_keeps_last_remote_frame_or_stage(self):
        from garden_pilot.child_session.runner import RunnerServer
        from garden_pilot.child_session.executors import ChildLaunchExecutor

        frame = np.full((20, 32, 3), 100, dtype=np.uint8)
        for game, has_frame in (("ap", True), ("ap", False), ("nte", True), ("nte", False), ("wuthering", True)):
            def launch(log, stop, **options):
                options["on_update"]()
                log("已确认更新")
                log("等待进入主界面")
                if has_frame:
                    options["on_frame"](frame)
                log("启动超时")
                return False

            def run_step(action, req, *, on_log, on_frame, **kwargs):
                runner = SimpleNamespace(
                    _event_sender=lambda *_: (on_log, None),
                    _send_to=lambda conn, msg: on_log("子会话更新延期：" + msg["event"]),
                    _send_preview=lambda conn, job, image: on_frame(image),
                )
                return RunnerServer._run_launch(runner, dict(req, job_id=1), threading.Event(), None)

            launcher = ChildLaunchExecutor(None, game, [game + "_daily"])
            launcher.location = child_session.RunLocation(game, True)
            qt = QApplication.instance() or QApplication([])
            entry = ("garden_pilot.ww.launcher_start.launch_ww_via_launcher" if game == "wuthering"
                     else f"garden_pilot.{game}.launcher.launch_{game}")
            with patch.object(child_session, "get_manager", return_value=SimpleNamespace(run_step=run_step)), \
                    patch(entry, launch):
                launcher.start()
                deadline = time.monotonic() + 5
                while launcher.thread is not None and time.monotonic() < deadline:
                    qt.processEvents()
                    time.sleep(0.005)
                if launcher.thread is not None:
                    launcher.shutdown()
                    self.fail("启动线程未退出")
            self.assertIsNone(launcher.worker)
            self.assertFalse(launcher.ok)
            self.assertIn("超时", launcher.launch_error)
            host = SimpleNamespace(_unstarted_report=Mock(), _auto_sequence_active=False, _finish_report=Mock())
            ReportsWindowMixin._report_start_failure(host, [game + "_daily"], launcher.launch_error, launcher=launcher)
            logs = [c.args[0] for c in host.report_recorder.log.call_args_list]
            self.assertIn("launch_update", logs[0])
            self.assertIn("已确认更新", logs[1])
            self.assertIn("等待进入主界面", logs[-1])
            if has_frame:
                self.assertGreater(launcher.last_frame_at, 0)
                host.report_recorder.frame.assert_called_once_with(frame, captured_at=launcher.last_frame_at)
            else:
                host.report_recorder.frame.assert_not_called()
                self.assertIn("等待进入主界面", host.report_recorder.log.call_args.args[0])


class PendingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        with engine_scope(lambda: False) as acquired:
            assert acquired
            engine_config.prepare_paths()
            from garden_pilot.sp.engine.daily_flow import journal
            cls.api = journal

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.book = self.api.ActionJournal(root / "daily-pending.json", root / "legacy.txt")
        self.book.begin_estate("可获得奖励")
        self.parent = QWidget()
        self.parent._any_run_active = Mock(return_value=False)
        self.dialog = PendingDialog(self.parent, self.api, self.book)
        self.addCleanup(self.parent.deleteLater)
        self.enterContext(patch.object(QMessageBox, "warning"))
        self.confirm = self.enterContext(patch.object(QMessageBox, "question", return_value=QMessageBox.Yes))

    def test_only_archive_after_explicit_selection_and_confirmation(self):
        original = self.book.path.read_bytes()
        self.assertFalse(self.dialog.archive.isEnabled())
        self.dialog.items.setCurrentRow(0)
        self.assertTrue(self.dialog.archive.isEnabled())
        self.assertIn("地产收益", self.dialog.detail.text())
        self.confirm.return_value = QMessageBox.No
        self.dialog.archive_selected()
        self.assertEqual(self.book.path.read_bytes(), original)
        self.confirm.return_value = QMessageBox.Yes
        self.parent._any_run_active.return_value = True
        self.dialog.archive_selected()
        self.assertEqual(self.book.path.read_bytes(), original)
        self.parent._any_run_active.return_value = False
        self.dialog.archive_selected()
        self.assertFalse(self.book.path.exists())
        self.assertEqual(self.dialog.records, [])
        self.assertTrue((self.book.path.parent / "pending-archive").is_dir())

    def test_stale_snapshot_and_broken_records_remain_protected(self):
        self.dialog.items.setCurrentRow(0)
        self.book.path.write_bytes(b"{")
        self.dialog.archive_selected()
        self.assertEqual(self.book.path.read_bytes(), b"{")
        self.dialog.items.setCurrentRow(0)
        self.assertFalse(self.dialog.archive.isEnabled())


class RecoveryTests(unittest.TestCase):
    def test_volleyball_reports_watchdog_and_return(self):
        from garden_pilot.nte.tasks.volleyball import NteVolleyballTask

        task = Mock(settings=SimpleNamespace(), name="排球")
        task.stopped.return_value = False
        task._return_to_world.return_value = False

        def timeout(*args, on_error):
            on_error("10 分钟没有进度")
            return False

        with patch("garden_pilot.nte.combat_runner.run_volleyball_task", timeout):
            with self.assertRaisesRegex(RuntimeError, "10 分钟没有进度.*未确认返回大世界"):
                NteVolleyballTask.run(task)

    def test_dna_failure_keeps_exit_details(self):
        from garden_pilot.dna.tasks import DnaMijinTask

        task = DnaMijinTask(None, None, on_log=Mock())

        def fail(*args, on_log, **kwargs):
            on_log("未收到回执，退出码 1，最后阶段：检查迷津进度")
            return False

        with patch("garden_pilot.dna.tasks.run_dna_task", fail):
            with self.assertRaisesRegex(RuntimeError, "退出码 1.*检查迷津进度"):
                task.run()

    def test_protective_stops_keep_reason(self):
        for message in ("积分待核验，已停止", "声望领取失败，已停止本轮", "城市地产未确认返回，已停止"):
            self.assertNotEqual(classify_failure(message).category, "cancelled")
        self.assertEqual(classify_failure("已停止", outcome="uncertain").category, "uncertain")
        self.assertEqual(classify_failure("待核验", stopped=True).category, "cancelled")

    def test_remote_disconnect_reaches_worker(self):
        manager = Mock()
        manager.run_step.return_value = {"ok": False, "error": "子会话运行器连接已关闭"}
        errors = []
        with patch.object(child_session, "get_manager", return_value=manager):
            self.assertFalse(child_session.run_engine_remote("ww_daily", {}, Mock(), [], lambda: False,
                                                            on_error=errors.append))
        self.assertEqual(errors, ["子会话运行器连接已关闭"])

    def test_slow_encoder_keeps_keyframes_and_closes_source_once(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        entered = threading.Event()
        release = threading.Event()

        def encode(*args, **kwargs):
            entered.set()
            release.wait(5)
            raise OSError("编码器不可用")

        source = Mock(return_value=np.full((32, 32, 3), 90, np.uint8))
        recorder = EvidenceRecorder(root, frame_source=source, clip_writer=encode, fps=20,
                                    after=0.1, size=(32, 32))
        recorder.start()
        try:
            recorder.note("错误", "测试慢编码")
            self.assertTrue(entered.wait(3))
            event = recorder.stop(timeout=0.01)["events"][0]
            self.assertTrue((root / event["frames"]["event"]).is_file())
            self.assertEqual(event["clip"], "")
            self.assertEqual(len(json.loads((root / "evidence.json").read_text("utf-8"))["events"]), 1)
            source.close.assert_not_called()
        finally:
            release.set()
            recorder.stop()
            recorder._thread.join(3)
        source.close.assert_called_once()

    def test_capture_switches_after_a_good_frame(self):
        image = np.ones((8, 8, 3), dtype=np.uint8)
        first, second = Mock(last_black_frame=False), Mock(last_black_frame=False)
        first.grab.side_effect = [image, None, None, None]
        second.grab.return_value = image
        source = WindowFrameSource("wuthering")
        self.addCleanup(source.close)
        with patch("garden_pilot.window.find_game_window", return_value=SimpleNamespace(hwnd=2)), \
                patch("garden_pilot.capture.create_capture",
                      side_effect=[(first, "WGC"), (second, "PrintWindow")]) as create:
            self.assertIs(source(), image)
            for _ in range(3):
                self.assertIsNone(source())
                self.assertIsNone(source.latest_frame())
            first.close.assert_called_once()
            self.assertIs(source(), image)
            self.assertFalse(create.call_args.kwargs["prefer_wgc"])

    def test_only_valid_engine_frames_are_forwarded(self):
        for level in [0, 100]:
            image = np.full((8, 8, 3), level, dtype=np.uint8)
            executor, preview, stop = Mock(), Mock(), Mock()
            executor.recent_preview.return_value = image
            stop.wait.side_effect = [False, True]
            _watch_task_progress(SimpleNamespace(info={}), Mock(), stop, executor, preview)
            self.assertEqual(preview.call_count, int(level > 0))

    def test_unstarted_report_counts_launch_wait(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(run_reports, REPORT_ROOT=root, HISTORY_PATH=root / "history.json",
                                         _HISTORY_CACHE={"key": None, "entries": []}))
        timing = StepTiming()
        timing.enter("launch", since=time.monotonic() - 240)
        timing.enter()
        rec = ReportsWindowMixin._unstarted_report(Mock(), ["sp_daily"], "启动超时", timing=timing)
        rec.finish("failed", "启动超时")
        doc = json.loads(rec.json_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(doc["duration_seconds"], 240)
        self.assertGreaterEqual(doc["launch_seconds"], 240)
        self.assertEqual(doc["execution_seconds"], 0)
        self.assertIsNone(doc["execution_started_at"])
        self.assertTrue(doc["launch_started_at"])
        self.assertEqual(summarize(root)[0]["executed"], [])
