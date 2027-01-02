"""离线复现运行位置、配置、防重、额度与取证的边界情况。"""

import inspect
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree

import numpy as np

import garden_app
from garden_pilot import child_session, config_backup, plans, run_reports, scheduler, test_center
from garden_pilot.ap import settings as ap
from garden_pilot.child_session import RunLocation, protocol
from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration.coordinator import RunCoordinator
from garden_pilot.orchestration.markers import PlanMarkers
from garden_pilot.orchestration.plan import build_plan_groups
from garden_pilot.orchestration.schedule import ScheduleQueue, ScheduleSnapshot, StartResult
from garden_pilot.plans import Plan, OneOffPlan
from garden_pilot.settings_io import SettingsError


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = datetime(2026, 12, 27, 9)
        self.once = OneOffPlan("once", "nte", "2026-12-27", "08:55")
        self.plan = Plan("regular", "日常", "9:00", ["ww_daily", "nte_daily"])

    def test_every_remote_test_uses_bound_runner(self):
        manager = Mock()
        manager.run_step.return_value = {"ok": False, "error": "offline"}
        with patch.object(child_session, "get_manager", return_value=manager), patch.object(
            test_center, "run_test_spec"
        ) as local:
            for spec in test_center.all_test_specs():
                location = RunLocation(spec.game, True)
                worker = test_center.TestRunWorker(spec, location)
                results = []
                worker.finished.connect(results.append)
                worker.run()
                self.assertFalse(results[0]["ok"])
                self.assertIs(manager.run_step.call_args.kwargs["location"], location)
                self.assertEqual(manager.run_step.call_args.args, (
                    "run_test", {"test_key": spec.key, "game_key": spec.game},
                ))
            local.assert_not_called()

    def test_bad_location_precedes_report_and_worker(self):
        win = Mock(_step=None, _test_finalizing=False)
        win._any_run_active.return_value = False
        with patch.object(child_session, "resolve_location", side_effect=ValueError("broken")), patch.object(
            garden_app, "RunReportRecorder"
        ) as recorder, patch.object(test_center, "TestRunWorker") as worker:
            for spec in test_center.all_test_specs():
                garden_app.GardenWindow.start_test(win, spec.key)
            recorder.assert_not_called()
            worker.assert_not_called()

    def test_loopback_test_result_and_build_handshake(self):
        from contextlib import nullcontext
        from garden_pilot.child_session.runner import RunnerServer
        from tools.child_session_probe import OfflineRunner, channel

        class TestServer(OfflineRunner):
            _run_test = RunnerServer._run_test

            def _sampling(self, *args):
                return nullcontext()

        server = TestServer(Mock())
        server.session = 7
        spec = test_center.get_test_spec("sp_training_preview")
        loc = RunLocation(spec.game, True)
        with channel(server) as client, patch.object(
            test_center, "run_test_spec", return_value={"ok": True, "evidence": "确认"}
        ) as run:
            result = client.run_command("run_test", {"game_key": spec.game, "test_key": spec.key},
                                        location=loc, execution_timeout=2)
            self.assertEqual(result["test_result"]["evidence"], "确认")
            self.assertEqual(loc.runner_build, protocol.BUILD_ID)
            result = client.run_command("run_test", {"game_key": "ap", "test_key": spec.key},
                                        location=loc, execution_timeout=2)
            self.assertFalse(result["ok"])
            run.assert_called_once()

    def test_runner_callbacks(self):
        from garden_pilot.child_session.manager import ChildSessionManager
        from garden_pilot.child_session.client import RunnerClient

        for method in (ChildSessionManager.run_step, RunnerClient.run_command):
            for name in ("on_task", "on_frame", "location", "stop_requested"):
                self.assertIn(name, inspect.signature(method).parameters)

    def test_preview_requires_typed_readback(self):
        from garden_pilot.ap import engine_config as ac
        from garden_pilot.sp import engine_config as sc
        from garden_pilot.runtime.engine.headless import require_task_config

        class Reject(dict):
            def __setitem__(self, k, v):
                raise PermissionError()

        for engine, name, field, value in (
            (ac, "CommissionDailyTask", "测试模式（不消耗体力）", True),
            (ac, "HomeDailyTask", "家园订单", True),
            (sc, "DailyUnifiedTask", "测试模式（不消耗精力）", True),
            (sc, "CoffeeTask", "领取次数", 0),
        ):
            task = type(name, (), {})()
            app = SimpleNamespace(task_executor=SimpleNamespace(onetime_tasks=[task]))
            expected = {field: value}
            task.config = Reject()
            with self.assertRaises(ValueError):
                engine.apply_task_config(app, {name: expected})
            for raw in ({}, {field: int(value) if value else False}, {field: 10}):
                task.config = raw
                with self.assertRaises(ValueError):
                    require_task_config(task, name, expected)
            task.config = expected
            with self.assertRaises(ValueError):
                require_task_config(task, "DifferentClass", expected)

    def test_coffee_rejects_changed_authorization_before_input(self):
        from garden_pilot.sp import engine_config
        from garden_pilot.sp.runtime import coffee_config
        from garden_pilot.sp.settings import SpSettings

        engine_config.prepare_paths()
        from garden_pilot.sp.engine.daily_flow import activities

        for count in (10, None, False):
            config = coffee_config(SpSettings(), test_mode=True)
            config["领取次数"] = count
            native = Mock()
            task = SimpleNamespace(config=config, _garden_preview_only=True)
            with self.assertRaisesRegex(RuntimeError, "零领取"):
                activities._play(task, native, Mock(), Mock(), "coffee", Mock(), [])
            self.assertEqual(native.mock_calls, [])

    def test_engine_config_preserves_original_on_failure(self):
        from garden_pilot.ap import engine_config
        engine_config.prepare_paths()
        from gpcore.util.config import Config

        target = self.root / "test.json"
        target.write_bytes(b"{")
        with self.assertRaises(SettingsError):
            Config("test", {"key": False}, str(self.root))
        self.assertEqual(target.read_bytes(), b"{")
        target.write_text('{"key":false}')
        settings = Config("test", {"key": False}, str(self.root))
        with patch.object(Path, "replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
            settings["key"] = True
        self.assertEqual(json.loads(target.read_text()), {"key": False})

    def test_negative_receipts_are_not_success(self):
        from garden_pilot.ap.runtime import _task_outcome
        for receipt in ("普通结算", "测试模式：单人挑战按钮未识别", ""):
            result = _task_outcome("ap_commission_daily", {
                "ok": True, "info": {"委托每日结算": receipt},
            }, test_mode=True)
            self.assertFalse(result["ok"])

    def test_invalid_game_settings_never_enable_defaults_or_overwrite(self):
        from garden_pilot.dna import settings as dna
        from garden_pilot.nte import settings as nte
        from garden_pilot.sp import settings as sp
        from garden_pilot.ww import settings as ww
        for module in (ap, dna, sp, nte, ww):
            with self.subTest(module=module), patch.object(module, "SETTINGS_PATH", self.root / "settings.json"):
                saved = module.SETTINGS_PATH
                saved.write_bytes(b"{")
                with self.assertRaises(SettingsError):
                    module.load_settings(strict=True)
                with self.assertRaises(SettingsError):
                    module.save_settings(module.load_settings())
                self.assertEqual(saved.read_bytes(), b"{")
                with patch.object(Path, "read_text", side_effect=PermissionError()), self.assertRaises(SettingsError):
                    module.load_settings(strict=True)

    def test_runtime_files_separate_from_engine_templates(self):
        from garden_pilot.ww import settings
        templates = self.root / "templates"
        templates.mkdir()
        source = templates / "DailyTask.json"
        source.write_text('{"template":true}')
        target = self.root / "config"
        with patch.multiple(settings, DEFAULT_CONFIG_DIR=templates, CONFIG_DIR=target):
            settings.seed_engine_configs()
            self.assertEqual(settings._read_json(source.name), {"template": True})
            settings._write_json(source.name, {"changed": True})
            settings.seed_engine_configs()
            self.assertEqual(settings._read_json(source.name), {"changed": True})
            self.assertEqual(source.read_text(), '{"template":true}')

    def test_interrupted_replace_preserves_original(self):
        path = self.root / "ap.json"
        ap.save_settings(ap.ApSettings(daily_tasks=[], extra_tasks=[]), path)
        before = path.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError()), self.assertRaises(OSError):
            ap.save_settings(ap.ApSettings(), path)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_empty_and_corrupt_game_never_marked(self):
        with patch.object(ap, "SETTINGS_PATH", self.root / "ap.json"):
            ap.save_settings(
                ap.ApSettings(
                    daily_tasks=[], extra_tasks=[],
                    weekly_wange_in_daily=False, weekly_crisis_in_daily=False,
                )
            )
            issues = []
            groups = build_plan_groups(["ap_daily"], issues=issues)
            self.assertEqual(groups, [])
            self.assertIn("无可执行项", issues[0])
            coordinator = RunCoordinator()
            mark = Mock()
            coordinator.begin_run(["ap_daily"], groups, "2026-12-27 09:00:00", exit_after=False)
            coordinator.finalize(mark=mark, log=Mock())
            mark.assert_not_called()
            ap.SETTINGS_PATH.write_bytes(b"{")
            with self.assertRaises(SettingsError):
                build_plan_groups(["ap_daily"])
            issues.clear()
            with patch("garden_pilot.ww.settings.SETTINGS_PATH", self.root / "ww.json"):
                self.assertEqual(build_plan_groups(["ap_daily", "ww_daily"], issues=issues), [("engine", ["ww_daily"])])
            self.assertIn("ap.json", issues[0])

    def test_backup_and_schedule_reject_same_bad_input(self):
        for name, key, row in (("schedule_plans.json", "plans", self.plan.to_dict()),
                               ("one_off_plans.json", "one_off_plans", self.once.to_dict())):
            invalid = [{key: [row, row]}, {key: [row], "version": True}, {key: [row], "version": 3},
                       {key: [{k: v for k, v in row.items() if k != "id"}]}]
            invalid.extend({key: [dict(row, **{k: "false"})]} for k in (
                "enabled", "logoff_child_session", "wait_previous", "exit_after",
            ))
            for data in invalid:
                with self.assertRaises(OSError):
                    config_backup._read_settings(name, json.dumps(data).encode())
                path = self.root / name
                path.write_text(json.dumps(data), encoding="utf-8")
                for _ in range(2):
                    with self.assertRaises(ValueError):
                        plans._load_rows(path, key, strict=True)

    def test_markers_use_filtered_selection_for_stop_and_done(self):
        for stop in (True, False):
            folder = self.root / str(stop)
            markers = PlanMarkers(folder, self.now, 5)
            markers.mark(["ww_daily"], "other", stopped=stop, on_error=self.fail)
            self.assertFalse(markers.skip_reason(self.plan))
            self.assertTrue(PlanMarkers(folder, self.now, 5, (self.once,)).skip_reason(self.plan))
            self.plan.disabled_task_keys = ["nte_daily"]
            self.assertIn("停止" if stop else "完成", markers.skip_reason(self.plan))
            self.plan.disabled_task_keys = []
            self.assertFalse(markers.skip_reason(self.once))

    def test_idle_catchup_keeps_later_distinct_time(self):
        queue = ScheduleQueue()
        snapshot = ScheduleSnapshot(self.now, (self.plan,), (self.once,), 5)
        queue.scan(snapshot.plans, snapshot.one_offs, self.now, reset_hour=5, catch_up=10,
                   busy=False, active_marker="", marked=lambda item: False, log=Mock())
        start = Mock(return_value=True)
        for _ in range(2):
            queue.dispatch(snapshot, marked=lambda item: False, selected=Mock(), mark_done=Mock(), start=start, log=Mock())
        self.assertEqual([c.kwargs["marker"] for c in start.call_args_list], ["once", "regular"])

    def test_catchup_and_permanent_failure(self):
        queue = ScheduleQueue()
        snapshot = ScheduleSnapshot(self.now, (self.plan,), (self.once,), 5)
        log = Mock()
        queue.scan(snapshot.plans, snapshot.one_offs, self.now, reset_hour=5, catch_up=10,
                   busy=False, active_marker="", marked=lambda item: False, log=log)
        self.assertEqual([p.id for p in queue.waiting], ["once", "regular"])
        queue.waiting[0].wait_previous = True
        start = Mock(side_effect=[StartResult.FAILED, True])
        queue.dispatch(snapshot, marked=lambda item: False, selected=Mock(), mark_done=Mock(), start=start, log=log)
        self.assertEqual([c.kwargs["marker"] for c in start.call_args_list], ["once", "regular"])
        self.assertFalse(queue.waiting)

    def test_dated_trigger_and_braces_survive_registration(self):
        folder = Mock()
        entries = garden_app.GardenWindow._wake_entries([self.plan], [self.once], "2026-12-27")
        task = scheduler.TaskScheduler()
        with patch.object(task, "_ensure_folder", return_value=folder), patch.object(
            scheduler, "launch_parts", return_value=("{gp}/python.exe", "{gp}/app.py", "{gp}"),
        ):
            task.sync_wake_task(entries)
            task.create_logon_task()
        wake, login = [c.args[1] for c in folder.RegisterTask.call_args_list]
        for xml in (wake, login):
            self.assertIn("{gp}", xml)
            self.assertIn("<RunLevel>HighestAvailable</RunLevel>", xml)
        tree = ElementTree.fromstring(wake)
        self.assertEqual(len(tree.findall(".//{*}CalendarTrigger")), 1)
        self.assertEqual(tree.findtext(".//{*}TimeTrigger/{*}StartBoundary"), "2026-12-27T08:55:00")

    def test_gift_cap_requires_target_and_remaining_roster(self):
        from garden_pilot.nte.tasks import gift

        task = Mock(_sent=9, frame=np.zeros((8, 8, 3), np.uint8))
        task.texts.return_value = []
        task._read_remaining.return_value = 3
        task._find_gift_box.return_value = (0, 0, 2, 2)
        task._wait_count_decrease.return_value = 2
        with patch("garden_pilot.action_log.DailyActions") as actions:
            actions.return_value.pending.return_value = None
            for count in (1, 3):
                task._sent = 9
                self.assertEqual(gift.NteGiftTask._give(
                    task, "id", {"display_name": "A", "target_count": count},
                ), count == 1)
                self.assertEqual(task._sent, 10)
            self.assertEqual(actions.return_value.begin.call_count, 2)
        task._open_gift_panel.return_value = True
        task._scan_roster.side_effect = lambda *_: setattr(task, "_sent", 10)
        with patch.object(gift.gifts, "load_profiles", return_value={
            "b": {"display_name": "B", "selected_slots": [1], "enabled": True},
        }):
            self.assertFalse(gift.NteGiftTask.run_step(task))
            self.assertIn("上限", task.log_warning.call_args.args[0])

    def test_failed_child_keeps_checkpoint_after_last_sample(self):
        with patch.multiple(run_reports, REPORT_ROOT=self.root, HISTORY_PATH=self.root / "history.json"):
            rec = run_reports.RunReportRecorder("每日", ["sp_daily"], ["sp"])
            rec.location = RunLocation("sp", True)
            rec.start()
            rec._evaluate_frame(np.full((100, 100, 3), 50, dtype=np.uint8), self.now.timestamp() - 20)
            rec.frame(np.full((100, 100, 3), 142, dtype=np.uint8))
            rec.finish("failed", "领取状态未确认")
            self.assertEqual(rec.frame_count, 2)

    def test_last_preview_time_survives_index_rebuild(self):
        from garden_pilot.report_store import _from_document

        with patch.multiple(run_reports, REPORT_ROOT=self.root, HISTORY_PATH=self.root / "history.json"), patch.object(
            run_reports, "find_game_window", side_effect=AssertionError("host capture")
        ) as capture:
            rec = run_reports.RunReportRecorder("每日", ["ww_daily"], ["wuthering"])
            rec.location = RunLocation("wuthering", True)
            rec.location.bind({"session": 2, "pid": 100, "version": protocol.AGENT_VERSION, "build": protocol.BUILD_ID})
            rec.start()
            rec.frame(np.full((100, 100, 3), 125, dtype=np.uint8))
            rec._latest_frame_at = self.now.timestamp()
            rec.finish("success")
            capture.assert_not_called()
            row = _from_document(rec.folder)
            self.assertEqual(row["run_location"]["runner_build"], protocol.BUILD_ID)
            self.assertEqual(row["final_at"], "09:00:00")
            self.assertFalse(row["final_fresh"])
            self.assertEqual(row["final_source"], "child_preview")
            self.assertEqual(run_reports.load_history()[0]["final_at"], row["final_at"])
            doc = run_reports.build_daily_report().read_text(encoding="utf-8")
            self.assertIn("最后可用画面 · 09:00:00", doc)
            self.assertNotIn("最后领取完成", doc)

    def test_index_diagnostics_separate_missing_and_broken_files(self):
        from garden_pilot.report_store import ReportStore
        for idx in range(3):
            folder = self.root / f"20261227-12000{idx}-abc123-run"
            folder.mkdir()
            if idx:
                (folder / "report.json").write_text("{")
            if idx == 2:
                (folder / "report.html").touch()
        report = ReportStore(self.root).check(details=True)
        self.assertEqual(report["damaged"], 3)
        self.assertEqual(len(set(r["reason"] for r in report["details"])), 3)
        self.assertFalse((self.root / "history.json").exists())

    def test_screenshot_retention_only_manages_new_files(self):
        from garden_pilot.tasks import base
        task = Mock(frame=np.zeros((16, 16, 3), dtype=np.uint8))
        old = self.root / "nte_wait_world_20261226_180101.png"
        old.touch()
        manual = self.root / "manual_20261226_180101.png"
        manual.touch()
        with patch.object(base, "LOG_DIR", self.root), patch.object(run_reports, "LOG_DIR", self.root):
            base.PilotTask.screenshot(task, "nte_wait_world")
            self.assertEqual(len(list((self.root / "screenshots").glob("*.png"))), 1)
            self.assertEqual(list(REGISTRY.get("nte").legacy_screenshot_files(self.root)), [old])
            run_reports.prune_logs(screenshot_days=0)
            self.assertTrue(manual.is_file() and old.is_file())

    def test_phase_summary_works_without_outer_timing_file(self):
        from garden_pilot.run_timing import TaskTiming, summarize
        clock = iter([1, 2, 5, 6])
        t = TaskTiming(lambda: next(clock))
        for name in ("战斗", "核验", "战斗", None):
            t.enter(name)
        self.assertEqual(list(run_reports._phase_labels({"timings": t.samples})),
                         ["战斗 2.0 秒（2 次）", "核验 3.0 秒"])
        folder = self.root / "sample"
        folder.mkdir()
        doc = dict(kind="run", task_keys=["daily"], outcome="success", run_location={"desktop": "child"},
                   results=[dict(key="daily", seconds=5, timings=t.samples)])
        (folder / "report.json").write_text(json.dumps(doc))
        phases = {row["phase"]: row for row in summarize(self.root)}
        self.assertEqual(phases["ww_daily:战斗"]["samples"], 2)
        self.assertEqual(phases["ww_daily:核验"]["median_ms"], 3000)
        self.assertEqual(phases["task:ww_daily"]["median_ms"], 5000)
