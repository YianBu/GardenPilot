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
from garden_pilot.orchestration.coordinator import RunCoordinator
from garden_pilot.orchestration.schedule import ScheduleQueue
from garden_pilot.orchestration.serial import Advance, Phase, RunLease, SerialRun, bind_location
from garden_pilot.plans import OneOffPlan, Plan
from garden_pilot.report_store import ReportIndex, ReportStore


class DispatchTests(unittest.TestCase):
    def test_headless_preview_and_history(self):
        code = """
import sys
from types import SimpleNamespace
from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration.coordinator import RunCoordinator
from garden_pilot.orchestration.dispatch import Route, worker_route
from garden_pilot.orchestration.runtime import flush, start_close, when_idle
from garden_pilot.orchestration.serial import Advance, bind_location
from garden_pilot.orchestration.plan import build_plan_groups
from garden_pilot.report_store import ReportIndex
from garden_pilot.paths import LOG_DIR

keys = ['ww_daily','nte_daily','ap_daily','sp_daily','dna_daily']
# 本子进程只验证五款游戏的调度和关闭顺序，固定每日选择，避免读取本机勾选项。
for module in REGISTRY.modules:
    module.daily_actions = lambda m=module: [m.daily_entry()]
core = RunCoordinator()
state = core.state
core.prepare_background(keys, 'headless', 'p')
core.begin_run(keys, build_plan_groups(keys), '2026-12-27 06:00:00')
def unexpected(*args):
    raise AssertionError(args)
def resolve(game):
    return SimpleNamespace(game_key=game, remote=True)
events, marks = [], []
while core.run.pending:
    kind, actions = core.take_ready(busy=False, wait=unexpected, complete=unexpected)
    state._run_location = location = bind_location(actions, state._run_location, True, resolve)
    module = REGISTRY.get(location.game_key)
    assert core.run.launch()
    if kind == 'worker':
        route = worker_route(module, location, True, find_window=unexpected,
                             ensure_size=unexpected, log=unexpected)
        assert route == (Route.WORKER if module.owns_game_session else Route.LAUNCH)
    events.append(actions[0])
    state._auto_summaries.append({'outcome': 'success', 'tasks': actions})
    assert core.drain(1)
    callbacks = []
    start_close(state, lambda ok, fail: callbacks.append(ok), None, unexpected,
                lambda: flush(state, lambda: None, unexpected))
    when_idle(state, lambda: events.append('closed'))
    assert core.poll(2, busy=False, queued=False, pending_group=unexpected) == Advance.WAIT
    callbacks[0](True)
    callbacks[0](False)
    assert state._pending_closes == 0
    decision = core.poll(3, busy=False, queued=False, pending_group=lambda _: [])
    assert decision == (Advance.NEXT if core.run.pending else Advance.COMPLETE)
assert events == [e for key in keys for e in (key, 'closed')], events
summary, background = core.finalize(mark=marks.append, log=unexpected)
assert background and summary['outcome'] == 'success'
assert marks == [keys] and not state._auto_sequence_active
ReportIndex(LOG_DIR / 'reports').recent()
forbidden = {'PySide6','cv2','garden_pilot.capture','garden_pilot.window','garden_app'}
assert not forbidden.intersection(sys.modules), forbidden.intersection(sys.modules)
"""
        subprocess.run([sys.executable, "-B", "-c", code], check=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[1])

    def test_callback_is_one_shot_and_expires_with_phase_and_run(self):
        core = RunCoordinator()
        keys = ["ww_daily"]
        steps = [("engine", keys)]
        core.begin_run(keys, steps, "first")
        fired = Mock()
        cb = core.guarded(fired)
        cb()
        cb()
        old = core.guarded(fired)
        core.take_ready(busy=False, wait=self.fail, complete=self.fail)
        old()
        self.assertTrue(core.run.launch())
        self.assertIsNone(core.poll(0, busy=False, queued=False, pending_group=self.fail))
        self.assertEqual(core.run.phase, Phase.RUNNING)
        late = core.guarded(fired)
        self.assertTrue(core.end_run())
        self.assertFalse(core.end_run())
        core.begin_run(keys, steps, "second")
        late()
        fired.assert_called_once()

    def test_failed_marker_lookup_keeps_queue_head(self):
        plan = Plan("p", "A", "06:00", ["ww_daily"])
        queue = ScheduleQueue([plan])
        with self.assertRaises(OSError):
            queue.next_request([], "2026-12-27", Mock(side_effect=OSError("busy")))
        self.assertIs(queue.waiting[0], plan)

    def test_preview_matches_dispatch_without_mutating_plan(self):
        now = datetime(2026, 12, 26, 6)
        today = now.date().isoformat()
        plan = Plan("p", "A", "06:00", ["dna_daily", "ww_daily", "sp_daily", "nte_daily"],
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
        self.assertEqual(preview.selection.skipped, ("nte_daily",))
        self.assertEqual(preview.selection.disabled, ("sp_daily",))
        self.assertEqual([s.game for s in preview.steps], ["dna", "wuthering"])
        groups = preview.groups()
        groups[0][1].clear()
        self.assertEqual(preview.steps[0].keys, ("dna_daily",))
        self.assertEqual(queue.next_request([once], today, lambda _: False).selection.keys,
                         ("nte_daily",))

    def test_start_day_markers_distinguish_stop_from_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = PlanMarkers(Path(tmp), datetime(2026, 12, 28, 4, 59), 5)
            after = PlanMarkers(Path(tmp), datetime(2026, 12, 28, 5), 5)
            item = Plan("p", "A", "04:59", ["ww_daily"])
            before.mark(item.task_keys, item.id, stopped=True, on_error=self.fail)
            self.assertFalse(before.path(item.id).exists())
            self.assertIn("手动停止", before.skip_reason(item))
            self.assertFalse(after.skip_reason(item))
            after.mark(item.task_keys, item.id, stopped=False, on_error=self.fail)
            self.assertIn("完成", after.skip_reason(item))


class SerialTests(unittest.TestCase):
    def run_state(self):
        return SerialRun(("ww_daily", "dna_daily"),
                         [("engine", ["ww_daily"]), ("worker", ["dna_daily"])], "2026-12-26 06:00:00")

    def test_switch_retry_launch_drain_and_tail(self):
        run = self.run_state()
        self.assertEqual(run.take()[1], ["ww_daily"])
        first = run.token
        self.assertIsNone(run.take())
        self.assertTrue(run.retry())
        self.assertFalse(run.accepts(first))
        self.assertFalse(run.retry())
        self.assertEqual(run.take()[1], ["ww_daily"])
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
        for tick, key in enumerate(["dna_daily", "garden"], 13):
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
        self.assertIs(bind_location(["ww_daily", "garden"], current, True, resolve), current)
        resolve.assert_not_called()
        with self.assertRaises(ValueError):
            bind_location(["ww_daily", "dna_daily"], current, True, resolve)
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
