import inspect
import tempfile
from pathlib import Path
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import garden_app
from garden_pilot.plans import Plan, OneOffPlan


class FakeWindow:
    def __init__(self):
        self._schedule_queue = []
        self._schedule_seen = set()
        self._background_marker = ""
        self._background_run_active = False
        self._auto_sequence_active = False
        self._parallel_run = None
        self._step = None
        self._test_thread = None
        self.worker = None
        self.ww_engine_worker = None
        self.nte_launch_worker = None
        self.app_settings = SimpleNamespace(background_schedule=True, catch_up_minutes=10)
        self._wake_signature = None
        self._wake_sync_failed_at = 0
        self._schedule_skip_logged_at = 0.0
        self._sync_schedule_bootstrap = Mock()
        self.append_log = Mock()
        self._append_schedule_log = Mock()
        self._plan_done_today = Mock(return_value=False)
        self._mark_plan_done = Mock()
        self._start_background_plan = Mock(return_value=True)
        self._try_auto_lock = Mock(return_value=False)

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        attr = inspect.getattr_static(garden_app.GardenWindow, name)
        return attr.__get__(self, type(self))


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        log_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(garden_app, "LOG_DIR", log_dir))
        self.win = FakeWindow()
        self.plans = []
        self.one_offs = []
        self.win._load_plans_or_migrate = Mock(return_value=self.plans)

        self.enterContext(patch.object(garden_app, "load_plans", return_value=self.plans))
        self.enterContext(patch.object(garden_app, "load_one_off_plans", return_value=self.one_offs))

        self.clock = Mock()
        self.clock.now.return_value = datetime(2026, 12, 25, 12, 0)
        self.enterContext(patch.object(garden_app, "datetime", self.clock))

        self.pending = []
        self.enterContext(patch.object(garden_app.orch_plan, "pending_group", return_value=self.pending))

    def test_scan_and_immediate_dispatch_share_snapshot(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"]))
        self.win._check_schedule_times()
        self.win._load_plans_or_migrate.assert_called_once()
        self.clock.now.assert_called_once()
        garden_app.load_plans.assert_not_called()
        garden_app.load_one_off_plans.assert_called_once_with(strict=True)
        self.win._start_background_plan.assert_called_once()

    def test_waiting_past_midnight_respects_both_days_takeovers(self):
        self.clock.now.return_value = datetime(2026, 12, 25, 23, 58)
        self.plans.append(Plan("p", "晚间", "23:58", ["daily", "nte_routine", "ap_daily"], wait_previous=True))
        self.one_offs.extend([OneOffPlan("first", "nte", "2026-12-25", "18:00"),
                              OneOffPlan("next", "ap", "2026-12-26", "06:00")])
        self.win._step = object()
        self.win._check_schedule_times()
        self.clock.now.return_value = datetime(2026, 12, 26, 0, 3)
        self.win._step = None
        self.win._pump_schedule_queue()
        self.win._start_background_plan.assert_called_once()
        self.assertEqual(self.win._start_background_plan.call_args.args[0], ["daily"])
        self.assertEqual(self.plans[0].active_task_keys, ["daily", "nte_routine", "ap_daily"])

    def test_partial_read_neither_consumes_due_time_nor_loses_waiting_plan(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        garden_app.load_one_off_plans.side_effect = ValueError("broken")
        self.win._check_schedule_times()
        self.assertFalse(self.win._schedule_seen)
        self.win._start_background_plan.assert_not_called()
        garden_app.load_one_off_plans.side_effect = None
        self.win._step = object()
        self.win._check_schedule_times()
        self.win._step = None
        garden_app.load_one_off_plans.side_effect = OSError("busy")
        self.win._pump_schedule_queue()
        self.assertEqual(len(self.win._schedule_queue), 1)
        self.win._start_background_plan.assert_not_called()
        garden_app.load_one_off_plans.side_effect = None
        self.win._pump_schedule_queue()
        self.win._start_background_plan.assert_called_once()

    def test_stop_all_cancels_lock_retry_even_when_no_worker(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        self.win._start_background_plan.return_value = False
        self.win._check_schedule_times()
        self.win.sequence = Mock()
        self.win.sequence.cancel_lock_wait.return_value = False
        self.win._cancel_pending = Mock()
        self.win._refresh_run_indicators = Mock()
        self.win._child_session_logoff_pending = True
        self.win.stop_all()
        self.win._check_schedule_times()
        self.assertFalse(self.win._schedule_queue)
        self.assertFalse(self.win._child_session_logoff_pending)
        self.win._start_background_plan.assert_called_once()

    def test_start_hotkey_ignored_during_modal_or_install(self):
        win = self.win
        win.pages = Mock()
        win._installing_update = True
        win._hotkey_toggle()
        win._installing_update = False
        with patch.object(garden_app.QApplication, "activeModalWidget", return_value=object()):
            win._hotkey_toggle()
        win.pages.currentIndex.assert_not_called()

    def test_stop_hotkeys_cancel_wait_and_queue(self):
        from garden_pilot.orchestration.sequence import AutoSequence
        from garden_pilot.orchestration import sequence
        for action in (garden_app.ACTION_STOP, garden_app.ACTION_TOGGLE):
            win = self.win
            win._auto_waiting = False
            win._auto_wait_logged = 0
            win.auto_wait_previous = True
            win._auto_lock = Mock()
            win._cancel_pending = Mock()
            win._refresh_run_indicators = Mock()
            win.start_auto = Mock()
            win.sequence = AutoSequence(win)
            with patch.object(win.sequence.lease, "acquire", return_value=False), \
                    patch.object(sequence.QTimer, "singleShot") as timer:
                win.sequence.try_auto_lock()
                win._perform_hotkey(action)
                timer.call_args.args[1]()
            self.assertFalse(win._auto_waiting)
            win.start_auto.assert_not_called()
            win._schedule_queue.append(Plan("p", "A", "12:00", ["daily"]))
            win._perform_hotkey(action)
            self.assertFalse(win._schedule_queue)

    def test_reentrant_dispatch_cannot_take_second_item(self):
        for name in ("A", "B"):
            self.plans.append(Plan(name, name, "12:00", ["daily"], wait_previous=True))
        self.win._start_background_plan.side_effect = lambda *a, **kw: self.win._pump_schedule_queue() or True
        self.win._check_schedule_times()
        self.win._start_background_plan.assert_called_once()
        self.assertEqual([p.id for p in self.win._schedule_queue], ["B"])

    def test_broken_files_block_edits_and_do_not_hide_takeover(self):
        from garden_pilot import plans
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.json"
        for attr, load, delete in (
            ("PLANS_PATH", plans.load_plans, plans.delete_plan),
            ("ONE_OFF_PLANS_PATH", plans.load_one_off_plans, plans.delete_one_off_plan),
        ):
            with patch.object(plans, attr, path):
                for raw in ("[", "{}", "[null]", "[{}]"):
                    path.write_text(raw, encoding="utf-8")
                    self.assertEqual(load(), [])
                    with self.assertRaises(ValueError):
                        load(strict=True)
                    with self.assertRaises(ValueError):
                        delete("x")
                    self.assertEqual(path.read_text(encoding="utf-8"), raw)

    def test_background_lock_conflict_does_not_schedule_cli_retry(self):
        from garden_pilot.orchestration import sequence
        win = self.win
        win._auto_lock = Mock()
        win._auto_lock.try_acquire.return_value = False
        win.auto_wait_previous = win.auto_exit = True
        with patch.object(sequence, "QTimer") as timer:
            self.assertFalse(sequence.AutoSequence(win).try_auto_lock(quiet=True))
            timer.singleShot.assert_not_called()

    def test_deleted_plan(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.plans.clear()
        self.win._step = None

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()

    def test_deleted_one_off_plan(self):
        self.one_offs.append(
            OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=True)
        )
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.one_offs.clear()
        self.win._step = None

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()

    def test_disabled_plan(self):
        self.plans.append(
            Plan("p", "A", "12:00", ["sp_daily"], wait_previous=True)
        )
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.plans[0] = Plan(
            "p", "A", "12:00", ["sp_daily"], wait_previous=True, enabled=False
        )
        self.win._step = None
        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()
        self.assertEqual(len(self.win._schedule_queue), 0)

    def test_plan_time_changed_after_queue(self):
        self.plans.append(Plan("p", "A", "12:00", ["sp_daily"], wait_previous=True))
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.plans[0] = Plan("p", "A", "13:00", ["sp_daily"], wait_previous=True)
        self.win._step = None

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()

        self.clock.now.return_value = datetime(2026, 12, 25, 13, 0)
        self.win._check_schedule_times()
        self.assertEqual(len(self.win._schedule_queue), 0)

        self.win._start_background_plan.assert_called_once()
        self.assertEqual(
            self.win._start_background_plan.call_args.args[0], ["sp_daily"]
        )

    def test_one_off_plan_date_changed_to_future(self):
        self.one_offs.append(
            OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=True)
        )
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.one_offs[0] = OneOffPlan(
            "oneoff-a", "nte", "2026-12-26", "12:00", wait_previous=True
        )
        self.win._step = None

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()

    def test_plan_replaced_with_daily_before_pump(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.win._step = None
        self.clock.now.return_value = datetime(2026, 12, 25, 13, 0)
        self.plans[0] = Plan("p", "A", "12:00", ["sp_daily"], wait_previous=True)

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_called_once()
        self.assertEqual(
            self.win._start_background_plan.call_args.args[0], ["sp_daily"]
        )

    def test_one_off_plan_replaced_with_game_sp_daily(self):
        self.one_offs.append(
            OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=True)
        )
        self.win._step = object()

        self.win._check_schedule_times()

        self.assertEqual(len(self.win._schedule_queue), 1)

        self.win._step = None
        self.one_offs[0] = OneOffPlan(
            "oneoff-a", "sp", "2026-12-25", "12:00", wait_previous=True
        )

        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_called_once()
        self.assertEqual(
            self.win._start_background_plan.call_args.args[0], ["sp_daily"]
        )

    def test_pump_two_waits_only_one_per_call(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        self.one_offs.append(OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=True))
        self.win._test_thread = object()

        self.win._check_schedule_times()
        self.assertEqual(len(self.win._schedule_queue), 2)

        self.win._test_thread = None
        self.win._pump_schedule_queue()
        self.assertEqual(self.win._start_background_plan.call_count, 1)

        self.win._pump_schedule_queue()
        self.assertEqual(self.win._start_background_plan.call_count, 2)

    def test_pump_blocked_by_test_thread_then_started(self):
        self.pending.append(("worker", ["daily"]))
        self.win._test_thread = object()

        self.win._pump_schedule_queue()
        self.win._start_background_plan.assert_not_called()

        self.win._test_thread = None
        self.win._pump_schedule_queue()
        self.assertEqual(self.win._start_background_plan.call_count, 1)

    def test_sequence_and_lanes_blocked_by_test_thread(self):
        from garden_pilot.orchestration.sequence import AutoSequence
        from garden_pilot.orchestration.lanes import ParallelLanes

        self.win._test_thread = object()

        self.assertFalse(AutoSequence(self.win).start_background_plan(["daily"], "A"))
        self.assertFalse(
            ParallelLanes(self.win).start_background_plan(
                ["daily", "dna_daily"], "A", cloud_keys=["dna_daily"], client_keys=["daily"]
            )
        )
        self.win._try_auto_lock.assert_not_called()

    def test_busy_no_wait_never_starts(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=False))
        self.one_offs.append(OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=False))
        self.win._step = object()

        self.win._check_schedule_times()
        self.win._step = None
        self.win._check_schedule_times()
        self.win._pump_schedule_queue()

        self.win._start_background_plan.assert_not_called()
        self.assertEqual(self.win._schedule_queue, [])

    def test_same_time_no_wait_only_one_starts(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=False))
        self.one_offs.append(OneOffPlan("oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=False))

        self.win._check_schedule_times()
        self.win._pump_schedule_queue()

        self.assertEqual(self.win._start_background_plan.call_count, 1)
        self.assertEqual(self.win._schedule_queue, [])

    def test_lock_reject_no_wait_not_retried(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=False))
        self.win._start_background_plan.return_value = False

        self.win._check_schedule_times()
        self.win._pump_schedule_queue()
        self.assertEqual(self.win._start_background_plan.call_count, 1)

        self.win._start_background_plan.return_value = True
        self.win._check_schedule_times()
        self.win._pump_schedule_queue()

        self.assertEqual(self.win._start_background_plan.call_count, 1)

    def test_lock_reject_wait_retried(self):
        self.plans.append(Plan("p", "A", "12:00", ["daily"], wait_previous=True))
        self.win._start_background_plan.return_value = False

        self.win._check_schedule_times()
        self.assertEqual(self.win._start_background_plan.call_count, 1)

        self.win._start_background_plan.return_value = True
        self.win._check_schedule_times()

        self.assertEqual(self.win._start_background_plan.call_count, 2)

    def test_lock_rejection_keeps_only_waiting_one_off(self):
        self.plans.append(
            Plan("p", "A", "12:00", ["daily"], wait_previous=False)
        )
        self.one_offs.append(
            OneOffPlan(
                "oneoff-a", "nte", "2026-12-25", "12:00", wait_previous=True
            )
        )
        self.win._start_background_plan.return_value = False

        self.win._check_schedule_times()

        self.assertEqual([item.id for item in self.win._schedule_queue], ["oneoff-a"])

        self.win._start_background_plan.return_value = True
        self.win._pump_schedule_queue()

        self.assertEqual(self.win._start_background_plan.call_count, 2)
        self.assertEqual(
            self.win._start_background_plan.call_args.kwargs["marker"], "oneoff-a"
        )
        self.assertEqual(self.win._schedule_queue, [])

    def test_manual_stop_suppresses_retry_without_success(self):
        del self.win._plan_done_today, self.win._mark_plan_done
        self.win._background_marker = "a"
        self.win._mark_plan_done(["daily"], stopped=True)
        for key in ("a", ["daily"]):
            self.assertFalse(self.win._plan_done_today(key))
            self.assertTrue(self.win._plan_marker_path(key).with_suffix(".stopped").is_file())
        self.assertTrue(self.win._skip_marked_plan(Plan("a", "A", "12:00", ["daily"])))
        self.assertIn("已手动停止", self.win._append_schedule_log.call_args.args[0])

    def test_same_cards_preserve_legacy_dedup_and_log_reason(self):
        del self.win._plan_done_today, self.win._mark_plan_done
        self.win._background_marker = "a"
        self.win._mark_plan_done(["daily"])
        self.assertTrue(self.win._plan_done_today("a"))
        self.assertFalse(self.win._plan_done_today("b"))
        self.plans.append(Plan("b", "B", "12:00", ["daily"]))
        self.win._check_schedule_times()
        self.win._start_background_plan.assert_not_called()
        self.assertIn("相同任务组合", self.win._append_schedule_log.call_args.args[0])

    def test_edit_and_revalidation_keep_original_week_boundary(self):
        self.win.app_settings.daily_reset_hour = 7
        self.clock.now.return_value = datetime(2026, 12, 28, 4, 59)
        self.plans.append(Plan("p", "A", "04:59", ["daily"], wait_previous=True))
        self.win._step = object()
        self.win._check_schedule_times()
        self.plans[0] = Plan("p", "B", "04:59", ["daily"], wait_previous=True)
        self.win._check_schedule_times()
        self.assertEqual(self.win._schedule_queue[0]._queued_for, self.clock.now())
        self.clock.now.return_value = datetime(2026, 12, 28, 5, 0)
        self.win._step = None
        self.win._pump_schedule_queue()
        self.assertEqual(self.win._schedule_queue, [])
        self.win._start_background_plan.assert_not_called()
        self.assertIn("跨过有效期", str(self.win._append_schedule_log.call_args_list))

    def test_no_restore_when_plan_started_during_confirmation(self):
        self.win._any_run_active = Mock(side_effect=[False, True])
        with (patch.object(garden_app, "QFileDialog") as dialog,
              patch.object(garden_app, "QMessageBox") as box,
              patch.object(garden_app, "restore_config_backup") as restore):
            dialog.getOpenFileName.return_value = ("test.zip", "")
            box.question.return_value = box.Yes
            self.win.restore_config()
            restore.assert_not_called()
            box.information.assert_called_once()
