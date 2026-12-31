"""Offline checks for result propagation, report retention, and portable configuration."""

import json
import os
import tempfile
import threading
import time
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from garden_pilot import child_session, config_backup as backup, run_reports as reports
from garden_pilot.child_session.executors import ChildPilotWorker
from garden_pilot.notifications import build_payload
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.summary import aggregate_auto_summary, recorder_summary
from garden_pilot.plans import OneOffPlan, Plan, occurrence_key, queue_expired
from garden_pilot.results import resolve_completion, task_result
from garden_pilot.window_reports import ReportsWindowMixin


class TemporaryReports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(
            reports, REPORT_ROOT=self.root, HISTORY_PATH=self.root / "history.json",
            _HISTORY_CACHE={"key": None, "entries": []},
        ))

    def recorder(self):
        recorder = reports.RunReportRecorder("test", ["nte_routine"], ["nte"])
        recorder.start(capture=False)
        return recorder

    def test_append_between_scan_and_prune_commit(self):
        stale = dict(id="old", started_at="2000-01-01", report_path="missing")
        reports.save_history([stale])
        read = reports.load_history
        scanned, appended = threading.Event(), threading.Event()

        def pause_after_read():
            snapshot = read()
            if not scanned.is_set():
                scanned.set()
                self.assertTrue(appended.wait(3))
            return snapshot

        with patch.object(reports, "load_history", side_effect=pause_after_read), ThreadPoolExecutor(1) as pool:
            pruning = pool.submit(reports.prune_reports)
            self.assertTrue(scanned.wait(3))
            try:
                recorder = self.recorder()
                recorder.finish("success")
            finally:
                appended.set()
            pruning.result(timeout=3)
        self.assertEqual([entry["id"] for entry in reports.prune_reports()], [recorder.report_id])
        self.assertTrue(recorder.report_path.exists())
        self.assertEqual(reports.prune_reports(), read())

    def test_indexed_html_only_history_is_not_corruption(self):
        rec = self.recorder()
        rec.finish("success")
        rec.json_path.unlink()
        self.assertEqual(reports.check_history(repair=True),
                         {"missing": 0, "repaired": 0, "damaged": 0, "legacy": 1})
        self.assertEqual(reports.load_history()[0]["id"], rec.report_id)

    def test_broken_index_is_backed_up_and_rebuilt_before_append(self):
        first = self.recorder()
        first.finish("success")
        reports.HISTORY_PATH.write_bytes(b'{"reports":[')
        self.assertEqual(reports.load_history(), [])
        with self.assertRaises(OSError):
            reports.prune_reports()
        second = self.recorder()
        second.finish("failed")
        self.assertEqual({row["id"] for row in reports.load_history()}, {first.report_id, second.report_id})
        self.assertEqual([p.read_bytes() for p in self.root.glob("history-damaged-*.bak")], [b'{"reports":['])

    def test_unreadable_index_never_clobbered_by_append_or_prune(self):
        from garden_pilot.report_store import ReportStore
        store = ReportStore(self.root)
        store.path.write_bytes(b'[{"id":"old"}]')
        with patch.object(Path, "read_text", side_effect=PermissionError("busy")):
            self.assertEqual(store.load(), [])
            with self.assertRaises(PermissionError):
                store.append({"id": "new"})
            with self.assertRaises(PermissionError):
                store.prune()
        self.assertEqual(store.load(), [{"id": "old"}])
        self.assertFalse(list(self.root.glob("*.bak")))

    def test_report_highlights_unconfirmed_action_before_other_failures(self):
        rec = self.recorder()
        rec.results = [task_result("nte_routine", "failed", "登录超时"),
                       task_result("nte_routine", "uncertain", "领取结果不明")]
        rec.add_issue("清理", "退出超时")
        rec.finish("failed")
        entry = reports.load_history()[0]
        self.assertEqual(entry["failure"]["category"], "uncertain")
        self.assertIn("领取结果不明", reports.issue_summary(entry))

    def test_active_folder_not_pruned(self):
        recorder = self.recorder()
        old = time.time() - 10 * 86400
        os.utime(recorder.folder, (old, old))
        reports.prune_reports()
        self.assertTrue(recorder.folder.is_dir())
        recorder.finish("success")

    def test_plan_start_prune_removes_expired_reports(self):
        recorder = self.recorder()
        recorder.finish("success")
        rows = reports.load_history()
        rows[0]["started_at"] = "2000-01-01T00:00:00"
        reports.save_history(rows)
        old = time.time() - 10 * 86400
        os.utime(recorder.folder, (old, old))

        class FakeTask:
            def __init__(self, parent=None):
                pass

            def start(self, work, on_log=None, on_result=None, on_error=None):
                on_result(work(on_log))
                return self

        win = Mock()
        with patch("garden_pilot.window_reports.BackgroundTask", FakeTask):
            ReportsWindowMixin._prune_reports_async(win)
        self.assertFalse(recorder.folder.exists())
        self.assertEqual(reports.load_history(), [])
        win.append_log.assert_called_once_with("已清理过期运行报告：1 条")
        win._schedule_reports_refresh.assert_called_once()

    def test_repair_orphan_preserves_legacy_and_damaged_files(self):
        recorder = self.recorder()
        recorder.finish("success")
        other = self.recorder()
        other.finish("stopped")
        other.json_path.write_text("{", encoding="utf-8")
        legacy = dict(id="legacy", started_at="2026-01-01", report_path=str(other.report_path))
        reports.save_history([legacy])
        self.assertEqual(reports.check_history(), {"missing": 1, "repaired": 0, "damaged": 1, "legacy": 0})
        self.assertEqual(reports.load_history(), [legacy])
        self.assertEqual(reports.check_history(repair=True)["repaired"], 1)
        self.assertEqual(reports.check_history(repair=True)["repaired"], 0)
        self.assertEqual({r["id"] for r in reports.load_history()}, {"legacy", recorder.report_id})
        self.assertTrue(other.json_path.exists())

    def test_unresolved_step_overrides_transport_and_prevents_done(self):
        for state in ("failed", "uncertain", "blocked", "unstarted", "deferred"):
            with self.subTest(state=state):
                recorder = self.recorder()
                recorder.results = [task_result("nte_routine", state, "缺少核验画面")]
                summary = recorder_summary(recorder, "success")
                self.assertEqual(summary["outcome"], "failed")
                recorder.finish("success")
                self.assertEqual(json.loads(recorder.json_path.read_text(encoding="utf8"))["outcome"], "failed")
                entries = {r["id"]: r for r in reports.load_history()}
                self.assertEqual(entries[recorder.report_id]["outcome"], "failed")
                win = Mock(auto_keys=["nte_routine"], _auto_run_failed=False, _background_run_active=True,
                           _auto_summaries=[dict(summary, outcome="success")], _background_plan_name="test",
                           _auto_started_at="", _auto_error="", _active_auto_label="")
                AutoSequence(win).finish_sequence()
                win._mark_plan_done.assert_not_called()
                self.assertEqual(win._notify_run_finished.call_args.args[0]["outcome"], "failed")

    def test_cleanup_problem_does_not_repeat_work(self):
        recorder = self.recorder()
        recorder.results = [task_result("nte_routine", "success", "确认领取")]
        recorder.note_cleanup_error("未确认游戏退出")
        summary = recorder_summary(recorder, "success")
        recorder.finish("success")
        auto = aggregate_auto_summary(summaries=[summary], auto_keys=["nte_routine"])
        self.assertEqual(auto["outcome"], "success")
        self.assertIn("未确认游戏退出", build_payload(auto)[1])
        entry = reports.load_history()[0]
        self.assertEqual(entry["outcome"], "success")
        self.assertEqual(entry["cleanup_error"], "未确认游戏退出")
        self.assertEqual(entry["issues"][0]["kind"], "退出未确认")


    def test_refresh_failure_still_advances_once(self):
        recorder = self.recorder()
        win = Mock(_plan_limits=None)
        win.app_settings.daily_reset_hour = 5
        win._refresh_harvest.side_effect = RuntimeError("closed UI")
        done = Mock()
        with patch("garden_pilot.window_reports.prune_logs"), patch("garden_pilot.window_reports.build_daily_report"):
            ReportsWindowMixin._finish_report_recorder(win, recorder, "success", on_done=done, blocking=True)
        done.assert_called_once()
        self.assertEqual(done.call_args.args[0]["report_path"], str(recorder.report_path))

    def test_stopped_sequence_does_not_send_late_manual_notification(self):
        win = Mock(_auto_sequence_active=True, _auto_summaries=[], _parallel_run=None)
        done = Mock()
        ReportsWindowMixin._finish_report(win, "success", on_done=done)
        callbacks = win._finish_report_recorder.call_args.kwargs
        win._auto_sequence_active = False
        self.assertFalse(callbacks["is_current"]())
        callbacks["on_done"]({"outcome": "success"})
        done.assert_not_called()
        win._notify_run_finished.assert_not_called()

    def test_old_report_cannot_advance_new_sequence(self):
        win = Mock(_auto_sequence_active=True, _auto_summaries=[], _parallel_run=None)
        done = Mock()
        ReportsWindowMixin._finish_report(win, "success", on_done=done)
        win._auto_summaries = []
        win._finish_report_recorder.call_args.kwargs["on_done"]({"outcome": "failed"})
        done.assert_not_called()
        self.assertEqual(win._auto_summaries, [])


class OutcomeTests(unittest.TestCase):
    def test_missing_legacy_and_nested(self):
        self.assertEqual(resolve_completion("success", []).outcome, "success")
        self.assertEqual(resolve_completion("success", [], required=["daily"]).outcome, "failed")
        nested = [{"outcome": "success", "steps": [{"outcome": "blocked"}]}]
        self.assertEqual(resolve_completion("success", nested).outcome, "failed")
        self.assertEqual(resolve_completion("stopped", nested).outcome, "stopped")
        for state in ("already", "empty", "success"):
            self.assertEqual(resolve_completion("success", [{"outcome": state}]).outcome, "success")

    def test_missing_failed_event_does_not_hide_end_result(self):
        for payload in (
            {"ok": True, "results": [task_result("nte_routine", "uncertain")]},
            {"ok": True, "results": []},
            {"ok": False, "results": [task_result("nte_routine", "success")]},
            {"ok": True, "failures": ["unconfirmed"], "results": [task_result("nte_routine", "success")]},
        ):
            manager = Mock()
            manager.run_step.return_value = payload
            with patch.object(child_session, "get_manager", return_value=manager):
                worker = ChildPilotWorker(["nte_routine"], False, False)
                failed, finished = Mock(), Mock()
                worker.failed.connect(failed)
                worker.finished.connect(finished)
                worker.run()
                failed.assert_called_once()
                finished.assert_called_once()

    def test_engine_transport_must_confirm_daily_work(self):
        manager = Mock()
        with patch.object(child_session, "get_manager", return_value=manager):
            for mode, rows, expected in (("daily", [], False), ("character", [], True),
                                         ("daily", [{"outcome": "uncertain"}], False),
                                         ("daily", [{"outcome": "already"}], True)):
                manager.run_step.return_value = {"ok": True, "results": rows}
                result = child_session.run_engine_remote(mode, {}, Mock(), [], lambda: False)
                self.assertEqual(result, expected)

    def test_schedule_boundaries(self):
        early = Plan("a", "A", "04:59", ["daily"])
        later = Plan("b", "B", "05:00", ["daily"])
        today = "2026-12-28"
        self.assertNotEqual(occurrence_key(early, today), occurrence_key(later, today))
        early._queued_for = datetime(2026, 12, 28, 4, 59)
        self.assertFalse(queue_expired(early, early._queued_for, 5))
        self.assertTrue(queue_expired(early, datetime(2026, 12, 28, 5), 5))
        self.assertTrue(queue_expired(early, datetime(2026, 12, 28, 5), 7))
        self.assertNotIn("_queued_for", early.to_dict())
        once = OneOffPlan("a", "nte", "2026-12-27", "23:58")
        self.assertTrue(queue_expired(once, datetime(2026, 12, 28, 0), 5))


class PortableBackupTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "config"
        self.config.mkdir()
        self.enterContext(patch.multiple(backup, CONFIG_DIR=self.config, LOG_DIR=root / "logs"))
        self.source = root / "input.zip"

    def archive(self, items):
        with zipfile.ZipFile(self.source, "w") as z:
            for name, data in items.items():
                z.writestr(name, data)

    def test_portable_settings_and_legacy_secrets(self):
        channel = self.config / "notifications.json"
        channel.write_text('{"enabled":true,"api_url":"private-local","timeout_seconds":7}')
        (self.config / "child_session.json").write_text('{"games":{"nte":true},"password":"private-child"}')
        (self.config / "child_session_cred.dat").write_bytes(b"private-credential")
        (self.config / "ap.tmp").write_bytes(b"private-temp")
        (self.config / "unknown.json").write_bytes(b"private-unknown")
        with zipfile.ZipFile(backup.export_config()) as z:
            self.assertEqual(set(z.namelist()), {"CONFIG-BACKUP.txt", "config/notifications.json",
                                                "config/child_session.json"})
            for name in z.namelist():
                self.assertNotIn(b"private", z.read(name))
        self.archive({"config/notifications.json": '{"api_url":"private-foreign","enabled":true}',
                      "config/child_session_cred.dat": "foreign"})
        backup.restore_config(self.source)
        self.assertEqual(json.loads(channel.read_text())["api_url"], "private-local")
        self.assertEqual((self.config / "child_session_cred.dat").read_bytes(), b"private-credential")
        channel.unlink()
        backup.restore_config(self.source)
        self.assertFalse(json.loads(channel.read_text())["enabled"])

    def test_embedded_credentials_removed_in_both_directions(self):
        profile = self.config / "dna" / "home" / "profile.json"
        profile.parent.mkdir(parents=True)
        data = '{"keep":true,"profiles":[{"accessToken":"private","api_key":"private"}]}'
        profile.write_text(data)
        entry = "config/dna/home/profile.json"
        with zipfile.ZipFile(backup.export_config()) as z:
            self.assertEqual(json.loads(z.read(entry)), {"keep": True, "profiles": [{}]})
        profile.unlink()
        self.archive({entry: data})
        backup.restore_config(self.source)
        self.assertNotIn("private", profile.read_text())

    def test_validate_all_before_installing(self):
        path = self.config / "ap.json"
        path.write_bytes(b"{}")
        for name, content in (("config/sp.json", "{"), ("config/../app_settings.json", "{}"),
                              ("config/c:/bad", "{}"), ("config/AP.JSON", "{}"),
                              ("CONFIG-BACKUP.txt", "version: 999"),
                              ("config/schedule_plans.json", '{"version":2,"plans":[]}'),
                              ("config/child_session.json", '{"games":{"nte":"no"}}'),
                              ("config/child_session.json", '{"games":{},"elevate":"false"}'),
                              ("config/nte.json", '{"timeout":NaN}'),
                              ("config/schedule_plans.json", '{"plans":[{"time_text":"06:00","task_keys":[]}]}')):
            self.archive({"config/ap.json": '{"changed":true}', name: content})
            with self.assertRaises(OSError):
                backup.restore_config(self.source)
            self.assertEqual(path.read_bytes(), b"{}")
        self.archive({"config/ap.json": '{"long":true}'})
        with patch.object(backup, "_MAX_FILE", 5), self.assertRaises(OSError):
            backup.restore_config(self.source)

    def test_partial_install_rolls_back_new_and_existing(self):
        previous = self.config / "ap.json"
        previous.write_bytes(b'{"old":true}')
        self.archive({"config/nte.json": '{"routine_steps":[]}', "config/ap.json": '{"daily_tasks":[]}',
                      "config/sp.json": '{"daily_tasks":[]}'})
        replace = os.replace

        def fail_last(source, target):
            if Path(target).name == "sp.json":
                raise PermissionError("busy")
            return replace(source, target)

        with patch.object(backup.os, "replace", side_effect=fail_last), self.assertRaises(OSError):
            backup.restore_config(self.source)
        self.assertEqual(previous.read_bytes(), b'{"old":true}')
        self.assertFalse((self.config / "nte.json").exists())
        self.assertFalse((self.config / "sp.json").exists())
