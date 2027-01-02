"""执行范围、回执、记录持久化的离线回归。"""
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import garden_app
from garden_pilot import app_settings, config_backup, daily_progress, plans
from garden_pilot.child_session import config as child_config
from garden_pilot.nte import settings as nte
from garden_pilot.orchestration.coordinator import RunCoordinator
from garden_pilot.orchestration.markers import PlanMarkers
from garden_pilot.settings_io import SettingsError
from garden_pilot.ui_flow import DailyFlowMixin


class RunSafety(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "settings.json"

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def test_child_edits_are_incremental_and_refuse_corrupt_files(self):
        self.enterContext(patch.object(child_config, "settings_path", return_value=self.path))
        self.addCleanup(child_config.reset_cache)
        child_config.save_settings({"games": {"sp": True}})
        child_config.save_settings({"games": {"ap": True}})
        child_config.save_settings({"view_only": False})
        self.assertTrue(child_config.dispatch_games()["sp"])
        self.path.write_text("{")
        win = Mock()
        garden_app.GardenWindow._on_library_session_mode_changed(win, "ap", "main")
        win.library_page.set_child_session.assert_called_once_with("ap", True)
        with self.assertRaises(SettingsError):
            child_config.save_settings({"view_only": True})
        with self.assertRaises(SettingsError):
            child_config.dispatch_games()
        self.assertEqual(self.path.read_text(), "{")

    def test_background_stays_paused_until_repaired(self):
        self.assertTrue(app_settings.load_settings(self.path).background_schedule)
        for bad in ('{', '{"background_schedule":"false"}', '{"catch_up_minutes":-1}',
                    '{"daily_reset_hour":24}', '{"wake_for_plans":0}'):
            self.path.write_text(bad)
            app = app_settings.load_settings(self.path)
            self.assertFalse(app.background_schedule or app.wake_for_plans)
            with self.assertRaises(OSError):
                app_settings.save_settings(app, self.path)
            self.assertEqual(self.path.read_text(), bad)

    def test_explicit_tasks_do_not_expand(self):
        def options(*args):
            with patch.object(sys, "argv", ["garden_app", "--auto", *args]):
                return garden_app._launch_options()[1]
        a = plans.Plan("a", "A", "08:00", ["ww_daily", "sp_daily"])
        b = plans.Plan("b", "B", "08:00", ["ww_daily", "ap_daily"], ["ww_daily"])
        with patch.object(garden_app, "load_plans", return_value=[a, b]) as load:
            self.assertEqual(options("--tasks", "ww_daily"), ["ww_daily"])
            self.assertEqual(options("--tasks", "sp_daily"), ["sp_daily"])
            load.assert_not_called()
            self.assertEqual(options("--plan-id", "b"), ["ap_daily"])
            load.assert_called_once_with(strict=True)
            for args in [("--tasks",), ("--tasks", ""), ("--tasks", "unknown"), ("--tasks=daily",),
                         ("--tasks", "ww_daily", "--plan-id", "a"), ("--plan-id", "stale")]:
                with self.assertRaises(ValueError):
                    options(*args)

    def test_partial_selection_never_enables_default_extras(self):
        for data in ({"fishing_casts": 5}, {"routine_steps": ["hunter"], "hunter_target": "missing"},
                     {"routine_steps": ["pilgrimage"]}, {"routine_steps": ["domain"]}):
            self.write(data)
            with self.assertRaises(SettingsError):
                nte.load_settings(self.path, strict=True)
        self.write({"routine_steps": ["hunter", "gift"], "hunter_target": "音霸魔王"})
        self.assertEqual(nte.load_settings(self.path, strict=True).extra_tasks, ["nte_gift"])
        self.write({"routine_steps": [], "extra_tasks": []})
        self.assertEqual(nte.load_settings(self.path, strict=True).extra_tasks, [])

    def test_backup_rejects_bad_game_before_install(self):
        self.enterContext(patch.multiple(config_backup, CONFIG_DIR=self.root, LOG_DIR=self.root / "logs"))
        source = self.root / "backup.zip"
        with zipfile.ZipFile(source, "w") as archive:
            archive.writestr("config/app_settings.json", '{"background_schedule":false}')
            archive.writestr("config/ap.json", '{"daily_tasks":[],"home_auto_buy_seeds":"false"}')
        with self.assertRaisesRegex(OSError, "ap.json"):
            config_backup.restore_config(source)
        self.assertFalse((self.root / "app_settings.json").exists())

    def test_failed_marker_is_visible_and_retried(self):
        moment = datetime.now()
        markers = PlanMarkers(self.root, moment, 5)
        coordinator = RunCoordinator()
        plan = plans.Plan("a", "A", "08:00", ["ww_daily"])
        coordinator.begin_run(["ww_daily"], [("engine", ["ww_daily"])], moment.isoformat())
        coordinator.state._auto_summaries = [dict(label="ww_daily", outcome="success")]
        def mark(keys):
            return markers.mark(keys, plan.id, stopped=False, on_error=Mock())
        with patch.object(Path, "write_text", side_effect=PermissionError):
            summary, _ = coordinator.finalize(mark=mark, log=Mock())
            self.assertEqual(summary["outcome"], "failed")
            self.assertIn("防重", summary["error"])
            self.assertTrue(markers.skip_reason(plan))
            self.assertTrue(markers.recent(["ww_daily"], 300))
        markers.retry_pending()
        self.assertTrue(markers.path("a").is_file())
        self.assertTrue(markers.path(["ww_daily"]).is_file())

    def test_partial_marker_failure_is_repaired(self):
        from garden_pilot.orchestration import markers as module

        markers = PlanMarkers(self.root, datetime.now(), 5)
        original = module._write_marker
        for token in ("plan-id", ["ww_daily"]):
            def partial(path, when):
                if path == markers.path(token):
                    raise PermissionError
                original(path, when)
            with patch.object(module, "_write_marker", partial):
                self.assertFalse(markers.mark(["ww_daily"], "plan-id", stopped=False, on_error=Mock()))
                self.assertTrue(markers.recent(token, 60))
            markers.retry_pending()
            self.assertTrue(markers.path(token).is_file())

    def test_failed_progress_write_keeps_session_progress(self):
        self.enterContext(patch.object(daily_progress, "STORE_PATH", self.path))
        with patch.object(daily_progress, "atomic_json", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                daily_progress.mark_done("sp", ["sp_mail"])
            self.assertIn("sp_mail", daily_progress.done_steps("sp"))
        daily_progress.done_steps("sp")
        self.assertIn("sp_mail", self.path.read_text())

    def test_late_rows_do_not_change_today(self):
        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 28, 7, 2)
        self.enterContext(patch.multiple(daily_progress, STORE_PATH=self.path, datetime=Clock))
        self.enterContext(patch.object(daily_progress, "reset_hour", return_value=7))
        page = DailyFlowMixin()
        page.progress_game = "sp"
        page._run_step_keys = ["sp_mail", "sp_estate"]
        page._step_states = {}
        page._flow_started = True
        page._render_flow = Mock()
        daily_progress.mark_done("sp", ["sp_estate"])
        row = dict(key="sp_mail", outcome="success", started_at="2026-12-28T06:57:00")
        page._flow_day = "2026-12-27"
        page._persist_done("sp_mail")
        page._forget_done("sp_estate")
        page.apply_results([row, dict(row, key="sp_estate", outcome="failed")])
        self.assertEqual(set(page._daily_done()), {"sp_estate"})
        page.apply_results([dict(row, finished_at="2026-12-28T07:01:00")])
        self.assertEqual(set(page._daily_done()), {"sp_estate", "sp_mail"})
        self.assertEqual(page._daily_done()["sp_mail"], "07:01")

    def test_confirmed_reselection_only_repairs_semantic_errors(self):
        self.write({"routine_steps": ["domain"], "anomaly_domain_type": "skill",
                    "anomaly_domain_ability_id": 6})
        with self.assertRaises(nte.SelectionError):
            nte.save_settings(nte.NteSettings(), self.path)
        nte.save_settings(nte.NteSettings(), self.path, confirm_selection=True)
        nte.load_settings(self.path, strict=True)
        self.path.write_text("{")
        with self.assertRaises(SettingsError):
            nte.save_settings(nte.NteSettings(), self.path, confirm_selection=True)
        self.assertEqual(self.path.read_text(), "{")
