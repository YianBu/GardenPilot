"""调度与报告内核。可单独在没有创建 QApplication 的进程运行。"""

import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

from garden_pilot.orchestration.markers import PlanMarkers
from garden_pilot.orchestration.plan import compile_plan, select_plan
from garden_pilot.orchestration.schedule import ScheduleQueue
from garden_pilot.orchestration.serial import Advance, Phase, RunLease, SerialRun, bind_location
from garden_pilot.plans import OneOffPlan, Plan
from garden_pilot.report_store import ReportIndex, ReportStore


class DispatchTests(unittest.TestCase):
    def test_headless_preview_and_history(self):
        code = """
import sys
from garden_pilot.orchestration.schedule import ScheduleQueue
from garden_pilot.orchestration.serial import SerialRun
from garden_pilot.orchestration.plan import build_plan_groups
from garden_pilot.report_store import ReportIndex, ReportStore
from garden_pilot.paths import LOG_DIR
build_plan_groups(['dna_daily','daily','nte_routine','sp_daily','ap_daily'])
ReportIndex(LOG_DIR / 'reports').recent()
forbidden = {'PySide6','cv2','garden_pilot.capture','garden_pilot.window','garden_app'}
assert not forbidden.intersection(sys.modules), forbidden.intersection(sys.modules)
"""
        subprocess.run([sys.executable, "-B", "-c", code], check=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[1])

    def test_preview_matches_dispatch_without_mutating_plan(self):
        now = datetime(2026, 12, 26, 6)
        today = now.date().isoformat()
        plan = Plan("p", "A", "06:00", ["dna_daily", "daily", "sp_daily", "nte_routine"],
                    disabled_task_keys=["sp_daily"], wait_previous=True)
        once = OneOffPlan("p", "nte", today, "06:00", wait_previous=True)
        queue = ScheduleQueue()
        queue.seen.add("2026-12-25|recurring|p|06:00")
        queue.scan([plan], [once], now, reset_hour=5, catch_up=10,
                   busy=False, active_marker="", marked=lambda _: False, log=Mock())
        self.assertEqual(len(queue.seen), 2)
        self.assertFalse(hasattr(plan, "_queued_for"))
        request = queue.next_request([once], today, lambda _: False)
        preview = compile_plan(select_plan(plan, today, [once]))
        self.assertEqual(compile_plan(request.selection), preview)
        self.assertEqual(preview.selection.skipped, ("nte_routine",))
        self.assertEqual(preview.selection.disabled, ("sp_daily",))
        self.assertEqual([s.game for s in preview.steps], ["wuthering", "dna"])
        groups = preview.groups()
        groups[0][1].clear()
        self.assertEqual(preview.steps[0].keys, ("daily",))
        self.assertEqual(queue.next_request([once], today, lambda _: False).selection.keys,
                         ("nte_routine",))

    def test_start_day_markers_distinguish_stop_from_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = PlanMarkers(Path(tmp), datetime(2026, 12, 28, 4, 59), 5)
            after = PlanMarkers(Path(tmp), datetime(2026, 12, 28, 5), 5)
            item = Plan("p", "A", "04:59", ["daily"])
            before.mark(item.task_keys, item.id, stopped=True, on_error=self.fail)
            self.assertFalse(before.path(item.id).exists())
            self.assertIn("手动停止", before.skip_reason(item))
            self.assertFalse(after.skip_reason(item))
            after.mark(item.task_keys, item.id, stopped=False, on_error=self.fail)
            self.assertIn("完成", after.skip_reason(item))


class SerialTests(unittest.TestCase):
    def run_state(self):
        return SerialRun(("daily", "dna_daily"),
                         [("engine", ["daily"]), ("worker", ["dna_daily"])], "2026-12-26 06:00:00")

    def test_switch_retry_launch_drain_and_tail(self):
        run = self.run_state()
        self.assertEqual(run.take()[1], ["daily"])
        first = run.token
        self.assertIsNone(run.take())
        self.assertTrue(run.retry())
        self.assertFalse(run.accepts(first))
        self.assertFalse(run.retry())
        self.assertEqual(run.take()[1], ["daily"])
        self.assertEqual(run.attempt, 2)
        self.assertTrue(run.launch())
        self.assertFalse(run.launch())
        executing = run.token
        self.assertTrue(run.drain(10))
        self.assertFalse(run.accepts(executing))
        self.assertFalse(run.drain(20))
        tail = Mock(return_value=[("worker", ["garden"])])
        self.assertEqual(run.advance(11, busy=True, queued=False, pending_group=tail), Advance.WAIT)
        self.assertEqual(run.advance(12, busy=True, queued=False, pending_group=tail), Advance.LOG_WAIT)
        for tick, key in enumerate(["garden", "dna_daily"], 13):
            self.assertEqual(run.advance(tick, busy=False, queued=False, pending_group=tail), Advance.NEXT)
            self.assertEqual(run.take()[1], [key])
            self.assertTrue(run.launch())
            run.drain(tick)
        self.assertEqual(run.advance(16, busy=False, queued=False, pending_group=tail), Advance.COMPLETE)
        tail.assert_called_once()
        self.assertTrue(run.finish())
        self.assertFalse(run.finish())

    def test_timeout_and_cancel_invalidate_delayed_work(self):
        run = self.run_state()
        run.take()
        run.launch()
        run.drain(30)
        token = run.token
        pending = Mock()
        self.assertEqual(run.advance(150, busy=True, queued=False, pending_group=pending), Advance.TIMEOUT)
        run.finish()
        self.assertFalse(run.accepts(token))
        self.assertEqual(run.phase, Phase.FINISHED)
        self.assertFalse(run.launch())
        self.assertIsNone(run.take())
        pending.assert_not_called()

    def test_lock_stays_owned_until_confirmed_idle(self):
        lease, mutex = RunLease(), Mock()
        self.assertTrue(lease.acquire(mutex))
        lease.release(busy=True)
        self.assertFalse(lease.acquire(mutex))
        lease.settle(busy=True)
        mutex.release.assert_not_called()
        lease.settle(busy=False)
        lease.settle(busy=False)
        mutex.release.assert_called_once()
        self.assertTrue(lease.acquire(mutex))
        lease.release(busy=False)
        self.assertEqual(mutex.release.call_count, 2)

    def test_session_pinned_for_same_game_only(self):
        current = Mock(game_key="wuthering")
        resolve = Mock()
        self.assertIs(bind_location(["daily", "garden"], current, True, resolve), current)
        resolve.assert_not_called()
        with self.assertRaises(ValueError):
            bind_location(["daily", "dna_daily"], current, True, resolve)
        bind_location(["dna_daily"], current, True, resolve)
        resolve.assert_called_once_with("dna")


class HistoryTests(unittest.TestCase):
    def test_read_only_index_sees_writer_and_upsert(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "reports"
            view = ReportIndex(root)
            self.assertEqual(view.recent(), [])
            self.assertFalse(root.exists())
            self.assertFalse(hasattr(view, "save"))
            writer = ReportStore(root)
            writer.append({"id": "a", "started_at": "2026-01-01", "outcome": "success"})
            self.assertEqual(view.recent()[0]["id"], "a")
            writer.append({"id": "b", "started_at": "2026-01-02"})
            writer.append({"id": "a", "started_at": "2026-01-01", "outcome": "failed"})
            self.assertEqual([r["id"] for r in view.recent()], ["b", "a"])
            self.assertEqual(view.recent()[1]["outcome"], "failed")
