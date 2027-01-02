"""Keep saved plans, once-per-day markers and reports usable during the rename."""

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from garden_app import _launch_options
from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration.markers import PlanMarkers
from garden_pilot.plans import OneOffPlan, load_plans, save_plans
from garden_pilot.report_store import ReportIndex


class TaskKeyMigrationTests(unittest.TestCase):
    def test_daily_entries_and_command_line(self):
        self.assertEqual(
            [key for _, key in REGISTRY.daily_entries()],
            ["ww_daily", "nte_daily", "dna_daily", "ap_daily", "sp_daily"],
        )
        self.assertEqual(REGISTRY.get_spec("nte_claim_daily").name, "每日领取")
        self.assertEqual(OneOffPlan("p", "nte", "2027-01-01", "06:00").module_key, "nte_daily")
        for request in ("ww_daily,nte_daily", "daily,nte_routine"):
            with patch("sys.argv", ["garden_app.py", "--auto", "--tasks", request]):
                self.assertEqual(_launch_options()[1], ["ww_daily", "nte_daily"])

    def test_old_plan_keeps_claim_distinct_and_saves_canonical_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schedule_plans.json"
            old = {"version": 1, "plans": [{
                "id": "morning", "time_text": "06:00",
                "task_keys": ["daily", "nte_routine", "nte_daily"],
                "disabled_task_keys": ["nte_daily"],
            }]}
            path.write_text(json.dumps(old), encoding="utf-8")
            with patch("garden_pilot.plans.PLANS_PATH", path):
                plans = load_plans(strict=True)
                self.assertEqual(plans[0].task_keys, ["ww_daily", "nte_daily", "nte_claim_daily"])
                self.assertEqual(plans[0].disabled_task_keys, ["nte_claim_daily"])
                self.assertEqual(plans[0].active_task_keys, ["ww_daily", "nte_daily"])
                save_plans(plans)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 2)
                self.assertEqual(load_plans(strict=True), plans)

    def test_old_markers_keep_their_meaning(self):
        with tempfile.TemporaryDirectory() as folder:
            markers = PlanMarkers(Path(folder), datetime(2027, 1, 1, 8), 5)
            claim = markers.root / "plan_20270101_nte_daily.done"
            claim.write_text("2027-01-01 07:00:00", encoding="utf-8")
            self.assertEqual(markers.path(["nte_claim_daily"]), claim)
            self.assertFalse(markers.path(["nte_daily"]).is_file())
            self.assertEqual(markers.path(["ww_daily", "nte_daily"]).name,
                             "plan_20270101_daily_nte_routine.done")

    def test_old_report_and_current_report_read_with_current_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            index = ReportIndex(Path(folder))
            old = {"task_keys": ["daily", "nte_routine", "nte_daily"],
                   "task_results": [{"key": "nte_daily:step:1"}]}
            current = {"task_key_schema": 2, "task_keys": ["nte_daily"],
                       "task_results": [{"key": "nte_daily:step:1"}]}
            index.path.write_text(json.dumps({"reports": [old, current]}), encoding="utf-8")
            migrated, recorded = index.load()
            self.assertEqual(migrated["task_keys"], ["ww_daily", "nte_daily", "nte_claim_daily"])
            self.assertEqual(migrated["task_results"], [{"key": "nte_claim_daily:step:1"}])
            self.assertEqual(recorded, current)
