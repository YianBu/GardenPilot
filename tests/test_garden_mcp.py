"""用临时报告验证 MCP 工具，不读取玩家画面。"""

import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from PIL import Image

if not importlib.util.find_spec("mcp"):
    raise unittest.SkipTest("可选诊断服务需要 requirements-mcp.txt")

from mcp import Client
from garden_pilot import run_reports
from tools import garden_mcp as gp


class Reports(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        reports = self.root / "reports"
        self.run = "20261226-163117-d49434"
        self.folder = reports / (self.run + "-run")
        self.folder.mkdir(parents=True)
        history = reports / "history.json"
        history.write_text(json.dumps({"reports": [
            {"id": self.run, "game_keys": ["wuthering"], "started_at": "2026-12-26",
             "outcome": "failed", "report_path": str(self.root / "unrelated.html"),
             "failure": {"source": "任务", "message": "错误 https://example.org/hidden"},
             "task_results": [{"key": "ww_daily", "name": "每日", "outcome": "failed"}]},
            {"id": "20261225-163117-d49434", "game_keys": ["sp"], "started_at": "2026-12-25",
             "outcome": "success"},
        ]}), encoding="utf-8")
        self.enterContext(patch.object(gp, "LOG_DIR", self.root))
        self.enterContext(patch.multiple(run_reports, HISTORY_PATH=history, REPORT_ROOT=reports,
                                         _HISTORY_CACHE={"key": None, "entries": []}))

    def test_recent_and_details(self):
        result = gp.recent_runs(game="wuthering", outcome="failed")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["runs"][0]["id"], self.run)
        self.assertNotIn("hidden", str(result))
        details = gp.inspect_run(self.run)
        self.assertEqual(details["tasks"][0]["key"], "ww_daily")
        self.assertNotIn("unrelated", str(details))
        self.assertEqual(details["frames"], [])
        self.assertIn("warning", gp.inspect_run("20261225-163117-d49434"))

    def test_repaired_history_visible_to_mcp(self):
        recorder = run_reports.RunReportRecorder("test", ["nte_daily"], ["nte"])
        recorder.start(capture=False)
        recorder.results = [{"key": "nte_daily", "outcome": "success"}]
        recorder.note_cleanup_error("未确认退出")
        recorder.finish("success")
        run_reports.save_history([])
        self.assertEqual(run_reports.check_history(repair=True)["repaired"], 1)
        recent = gp.recent_runs(game="nte")["runs"][0]
        self.assertEqual(recent["id"], recorder.report_id)
        self.assertEqual(recent["cleanup_error"], "未确认退出")
        details = gp.inspect_run(recorder.report_id)
        self.assertEqual(details["frame_status"], "not_captured")
        self.assertEqual(details["tasks"][0]["key"], "nte_daily")

    def test_log_filters_and_redaction(self):
        (self.folder / "run.log").write_text(
            "one\n问题 password=hidden\n问题 https://example.org/hidden\n"
            "问题 Authorization: Bearer hidden\n问题 {\"access_token\":\"hidden\"}\n",
            encoding="utf-8",
        )
        result = gp.read_log(run_id=self.run, contains="问题")
        self.assertEqual(len(result["lines"]), 4)
        self.assertNotIn("hidden", str(result))
        self.assertEqual(len(gp.read_log(run_id=self.run, lines=1)["lines"]), 1)

    def test_bare_sendkeys_and_structured_recovery(self):
        for secret in ("scx-123-" + "A" * 24, "sctp123tExample_123", "SCT123TExample123"):
            self.assertNotIn(secret, gp._text("通知失败 " + secret))
        self.assertEqual(gp._summary({"failure": {"recovery": "请核对余额"}})["failure"]["next_step"],
                         "请核对余额")

    def test_timeline_checks_report_identity_and_trims_old_events(self):
        source = self.folder / "report.json"
        payload = {"id": "wrong", "timeline": [{"text": f"{i} token=hidden"} for i in range(35)]}
        source.write_text(json.dumps(payload), encoding="utf-8")
        self.assertEqual(gp.inspect_run(self.run)["timeline"], [])
        payload["id"] = self.run
        source.write_text(json.dumps(payload), encoding="utf-8")
        events = gp.inspect_run(self.run)["timeline"]
        self.assertEqual(len(events), 30)
        self.assertTrue(events[0]["text"].startswith("5 "))
        self.assertNotIn("hidden", str(events))

    def test_no_arbitrary_files(self):
        for value in ("../reports", "*", self.run + "/../", "20261226-163117-ffffff"):
            with self.assertRaises(ValueError):
                gp.read_log(run_id=value)
        self.assertFalse(gp._inside(self.folder / ".." / "history.json", self.folder))
        with self.assertRaises(ValueError):
            gp.report_frame(self.run, 0)

    def test_evidence_order_and_frame_bounds(self):
        event = self.folder / "evidence" / "e01"
        event.mkdir(parents=True)
        for phase in ("after", "before", "event", "other"):
            Image.new("RGB", (120, 90)).save(event / f"frame_{phase}.jpg")
        frames = gp.inspect_run(self.run)["frames"]
        self.assertEqual([f["name"].split("_")[-1] for f in frames],
                         ["before.jpg", "event.jpg", "after.jpg"])
        self.assertEqual(gp._image(self.run, 1).size, (120, 90))
        with self.assertRaises(ValueError):
            gp.report_frame(self.run, 4)
        with self.assertRaises(ValueError):
            gp.match_frame(self.run, 1, "nte")

    def test_plan_preview_never_creates_defaults(self):
        from garden_pilot.ap import settings as ap
        from garden_pilot.nte import settings as nte
        from garden_pilot.sp import settings as sp

        for module in (ap, nte, sp):
            self.enterContext(patch.object(module, "SETTINGS_PATH", self.root / module.__name__))
        plan = gp.plans.Plan("main", "每日", "06:00",
                             ["ww_daily", "dna_daily", "nte_daily", "ap_daily", "sp_daily"])
        once = gp.plans.OneOffPlan("once", "wuthering", date.today().isoformat(), "08:00")
        with (patch.object(gp.plans, "load_plans", return_value=[plan]),
              patch.object(gp.plans, "load_one_off_plans", return_value=[once]),
              patch.object(gp, "games_enabled", return_value={"dna": True})):
            main, other = gp.preview_plans()["plans"]
        self.assertIn("|recurring|main|06:00", main["occurrence"])
        self.assertIn("|once|once|08:00", other["occurrence"])
        self.assertIn("接管", main["skip_reason"])
        self.assertEqual(main["skipped"], ["ww_daily"])
        self.assertEqual([step["game"] for step in main["steps"]], ["dna", "nte", "ap", "sp"])
        self.assertFalse({"cloud", "client"} & main.keys())
        self.assertEqual(main["steps"][0]["location"], "子会话")
        self.assertEqual(other["steps"][0]["game"], "wuthering")
        self.assertTrue(all(not p.is_file() for p in self.root.iterdir()))


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_tools_and_validated_arguments(self):
        async with Client(gp.server) as client:
            tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {
                "recent_runs", "inspect_run", "read_log", "report_frame",
                "ocr_frame", "match_frame", "preview_plans",
            })
            self.assertTrue(all(t.annotations.read_only_hint for t in tools))
            invalid = await client.call_tool("read_log", {"source": "../config"})
            self.assertTrue(invalid.is_error)
            with patch.object(gp, "_history", return_value=[]):
                response = await client.call_tool("recent_runs", {})
            self.assertEqual(response.structured_content, {"total": 0, "runs": []})
