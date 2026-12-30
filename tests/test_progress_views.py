"""Offline regressions for the schedule, daily timeline and report list."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tests.test_schedule_ui import Preview, app, window_schedule

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from garden_pilot.plans import OneOffPlan, Plan
from garden_pilot.ui_progress import ProgressPanel, next_plan
from garden_pilot.ui_reports import ReportsPage
from garden_pilot.ui_theme import apply_theme, current_theme


class ProgressViews(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.addCleanup(apply_theme, current_theme().key)
        self.keys = [key for _, key in app.REGISTRY.daily_entries()]

    def entry(self, index, outcome):
        now = datetime.now()
        return {
            "task_keys": [self.keys[index]], "outcome": outcome, "label": "每日任务",
            "started_at": now.isoformat(), "ended_at": (now + timedelta(seconds=65)).isoformat(),
            "report_path": __file__,
            "issues": [{"message": "等待游戏窗口超时"}] if outcome == "failed" else [],
        }

    def test_countdown_skips_duplicate_combination_until_next_day(self):
        import tempfile
        from pathlib import Path
        from garden_pilot.orchestration.markers import PlanMarkers
        now = datetime(2026, 12, 29, 18, 31)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        PlanMarkers(root, now, 5).mark(self.keys, "early", stopped=False, on_error=self.fail)
        plans = [Plan("early", "早", "18:30", self.keys), Plan("late", "晚", "20:30", self.keys)]
        reasons = []
        result = next_plan(plans, [], now, skipped=reasons,
                           skip_reason=lambda p, t: PlanMarkers(root, t, 5).skip_reason(p))
        self.assertEqual(result, (datetime(2026, 12, 30, 18, 30), "早"))
        self.assertIn("相同任务组合", reasons[0])

    def test_sp_retry_reads_current_game_state(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        window.samples = [Plan("p", "每日任务", "06:00", self.keys)]
        entry = self.entry(self.keys.index("sp_daily"), "failed")
        entry["task_results"] = [{"outcome": "uncertain"}]
        with (patch.object(window_schedule, "load_one_off_plans", return_value=[]),
              patch.object(window_schedule, "load_history", return_value=[entry]),
              patch.object(window_schedule, "latest_plan_result", return_value=None),
              patch.object(window, "_apply_one_off_skips", return_value=["sp_daily"]),
              patch.object(window, "_start_background_plan", return_value=True) as start):
            window.show_page(0)
            panel = window.progress_panel
            self.assertEqual(panel.retry_key, "sp_daily")
            self.assertEqual(panel.retry.text(), "重试白银之城")
            panel.retry.click()
            start.assert_called_once_with(["sp_daily"], "重试白银之城", retry_daily=True)

    def test_daily_running_uses_recorded_keys_without_inventing_weekly_entry(self):
        from garden_pilot.orchestration.plan import report_keys
        for actions, original, expected in [
            (["sp_estate"], ["sp_daily"], {"sp_daily"}),
            (["sp_mail"], ["sp_daily"], {"sp_daily"}),
            (["sp_coffee"], ["sp_coffee"], set()),
        ]:
            step = SimpleNamespace(task_keys=actions, report_keys=report_keys(actions, original))
            host = SimpleNamespace(_step=step, _parallel_run=None)
            self.assertEqual(app.GardenWindow._running_daily_keys(host), expected)

    def test_countdown_and_switching_log(self):
        panel = ProgressPanel()
        self.addCleanup(panel.deleteLater)
        now = datetime(2026, 12, 25, 23, 59, 10)
        plan = Plan("p", "每日任务", "06:00", self.keys)
        panel.set_idle(next_plan([plan], [], now), now, True)
        self.assertEqual(panel.next_run.value.text(), "06:00:50")
        self.assertIn("明天", panel.next_run.when.text())
        panel.show_log(True)
        panel.set_summary("running", "运行中", "正在准备任务")
        self.assertIs(panel.stack.currentWidget(), panel.log)
        panel.show_log(False)
        self.assertIs(panel.stack.currentWidget(), panel.timeline)
        panel.log.setPlainText("昨天的失败\n06:00:00 后台计划触发：每日任务\n06:00:01 步骤：登录")
        self.assertEqual(len(panel.timeline.events), 2)
        panel.set_summary("done", "已完成", "每日任务")
        self.assertIs(panel.stack.currentWidget(), panel.overview)
        panel.set_idle(None, now, False)
        self.assertIn("关闭", panel.title.text())
        self.assertNotIn("06:00", panel.next_run.when.text())

    @patch.object(window_schedule, "load_one_off_plans", return_value=[])
    @patch.object(window_schedule, "latest_plan_result", return_value=None)
    @patch.object(window_schedule, "load_history", return_value=[])
    def test_retry_rechecks_history_and_only_starts_one_game(self, history, *_):
        window = Preview()
        self.addCleanup(window.deleteLater)
        window.samples = [Plan("p", "每日任务", "06:00", self.keys)]
        history.return_value = [self.entry(0, "success"), self.entry(1, "failed")]
        window.show_page(0)
        panel = window.progress_panel
        self.assertEqual(panel.retry_key, self.keys[1])
        self.assertIn("超时", panel.note.text())
        self.assertIn("2 分 10 秒", panel.duration.text())
        with patch.object(window, "_start_background_plan", return_value=True) as start, \
                patch.object(window, "_apply_one_off_skips", side_effect=lambda keys: keys):
            panel.retry.click()
            self.assertEqual(start.call_args.args[0], [self.keys[1]])
            self.assertTrue(start.call_args.kwargs["retry_daily"])
            history.return_value.append(self.entry(1, "success"))
            panel.retry.click()
            self.assertEqual(start.call_count, 1)
            self.assertTrue(panel.retry.isHidden())
            history.return_value = [self.entry(1, "failed")]
            window.samples[0].disabled_task_keys = [self.keys[1]]
            window._refresh_harvest()
            self.assertFalse(panel.retry_key)
            window._progress_day = "yesterday"
            history.return_value = []
            window._refresh_run_indicators()
            self.assertIn("0 /", panel.count.text())
            self.assertNotIn("超时", panel.note.text())

    @patch("garden_pilot.ui_reports.load_history")
    def test_report_metrics_and_width(self, history):
        history.return_value = [self.entry(0, "success"), self.entry(1, "failed")]
        for theme in ("sakura", "orbit"):
            apply_theme(theme)
            page = ReportsPage()
            self.addCleanup(page.deleteLater)
            page.setAttribute(Qt.WA_DontShowOnScreen)
            page.resize(918, 580)
            page.show()
            self.qt.processEvents()
            self.assertLessEqual(page.width(), 918)
            self.assertEqual(page.tree.horizontalScrollBar().maximum(), 0)
            self.assertEqual([v.text() for v in page.metrics], ["50%", "2 次", "2 分 10 秒"])
            day = page.tree.topLevelItem(0)
            self.assertTrue(day.isFirstColumnSpanned())
            rows = {day.child(i).text(2): day.child(i) for i in range(day.childCount())}
            self.assertIn("超时", rows["失败"].text(5))
            self.assertFalse(rows["成功"].icon(2).isNull())
            page.hide()

    def test_harvest_stamp_follows_daily_flow_completion(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        now = datetime.now()
        failed = {
            "task_keys": ["nte_routine", "nte_volleyball"], "outcome": "failed",
            "label": "异环每日", "started_at": now.isoformat(),
            "ended_at": (now + timedelta(seconds=65)).isoformat(),
            "report_path": __file__, "issues": [],
        }
        daily = SimpleNamespace(daily_flow_progress=lambda: (2, 3, "06:58"))
        window.game_pages = {"nte": SimpleNamespace(daily=daily)}
        with patch.object(window_schedule, "load_history", return_value=[failed]):
            window._refresh_harvest()
        stamp = window.harvest_card.stamps["nte_routine"]
        self.assertEqual(stamp._state, "failed")

        # 当日执行流程全部步骤完成后，即使整轮运行历史为失败也盖「已领」章。
        daily.daily_flow_progress = lambda: (3, 3, "09:46")
        with patch.object(window_schedule, "load_history", return_value=[failed]):
            window._refresh_harvest()
        self.assertEqual(stamp._state, "done")
        self.assertIn("09:46 完成", stamp.toolTip())
        self.assertEqual(window.progress_panel.week.counts[-1][1], 1)

    def test_manual_plan_click_skips_stamped_games_and_preserves_order(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        keys = ["sp_daily", "dna_daily", "daily", "nte_routine", "ap_daily"]
        plan = Plan("p", "清晨", "06:00", keys, timeout_hours=2)
        window.samples = [plan]
        records = []
        with (patch.object(window_schedule, "load_history", return_value=records),
              patch.object(window_schedule, "latest_plan_result", return_value={"outcome": "failed"}),
              patch.object(window_schedule, "load_one_off_plans", return_value=[]),
              patch.object(app, "load_one_off_plans", return_value=[]),
              patch.object(window, "_start_background_plan", return_value=True) as start,
              patch.object(window, "_append_schedule_log") as log,
              patch.object(window, "append_log"),
              patch.object(window_schedule.QTimer, "singleShot")):
            window.refresh_schedules()
            button = window._schedule_cards[0].run_button
            self.assertEqual(button.text(), "重新运行")
            # 页面打开后补齐的印章，点击时也必须生效。
            records.extend(self.entry(self.keys.index(key), outcome) for key, outcome in (
                ("sp_daily", "success"), ("dna_daily", "failed"), ("daily", "stopped"),
                ("nte_routine", "failed"),
            ))
            window.game_pages = {"nte": SimpleNamespace(daily_flow_progress=lambda: (3, 3, "07:02"))}
            button.click()
            start.assert_called_once_with(["dna_daily", "daily", "ap_daily"], plan.name,
                                          marker=plan.id, plan=plan)
            self.assertEqual(plan.active_task_keys, keys)
            self.assertIn("白银之城", log.call_args.args[0])
            self.assertIn("异环", log.call_args.args[0])

    def test_manual_plan_all_stamped_then_reset_with_disabled_and_one_off(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        plan = Plan("p", "晨间", "06:00", ["daily", "dna_daily", "nte_routine"],
                    disabled_task_keys=["dna_daily"], enabled=False)
        once = OneOffPlan("o", "nte", datetime.now().date().isoformat(), "12:30")
        record = self.entry(self.keys.index("daily"), "success")
        with (patch.object(window_schedule, "load_history", return_value=[record]),
              patch.object(app, "load_one_off_plans", return_value=[once]),
              patch.object(window, "_start_background_plan", return_value=True) as start,
              patch.object(window, "_append_schedule_log"),
              patch.object(window, "append_log"),
              patch.object(window, "_refresh_run_indicators"),
              patch.object(window_schedule.QTimer, "singleShot"),
              patch.object(window_schedule.QMessageBox, "information") as info):
            window.run_schedule(plan)
            start.assert_not_called()
            self.assertIn("均已盖章", info.call_args.args[-1])
            record["started_at"] = (datetime.now() - timedelta(days=1)).isoformat()
            window.run_schedule(plan)
            start.assert_called_once_with(["daily"], plan.name, marker=plan.id, plan=plan)

    def test_week_counts_distinct_games_across_reset_and_month_boundary(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        history = [
            {"started_at": stamp, "task_keys": [key], "outcome": result}
            for stamp, key, result in (
                ("2026-12-26T04:59", "daily", "success"),
                ("2026-12-26T05:00", "daily", "success"),
                ("2026-12-31T08:00", "daily", "success"),
                ("2027-01-01T04:59", "daily", "success"),
                ("2027-01-01T04:59", "nte_routine", "success"),
                ("2027-01-01T05:00", "nte_routine", "failed"),
                ("2027-01-01T05:01", "nte_volleyball", "success"),
                ("2027-01-01T05:02", "daily", "success"),
            )
        ]
        day = window_schedule.logical_day
        now = datetime(2027, 1, 1, 6)
        with patch.object(window_schedule, "load_history", return_value=history), \
                patch.object(window_schedule, "logical_day",
                             side_effect=lambda hour, stamp=None: day(hour, stamp or now)):
            window._refresh_harvest()
        counts = window.progress_panel.week.counts
        self.assertEqual(counts[0], ("2026-12-26", 1))
        self.assertEqual(counts[-1], ("2027-01-01", 1))
        self.assertEqual([n for _, n in counts], [1, 0, 0, 0, 0, 2, 1])

    def test_all_five_daily_timelines(self):
        from garden_pilot.ap.ui.daily import ApDailyRunPage
        from garden_pilot.dna.ui.run import DnaDailyRunPage
        from garden_pilot.nte.ui.daily import NteDailyPage
        from garden_pilot.sp.ui.daily import SpDailyRunPage
        from garden_pilot.ww.daily_page import WwDailyPage
        from garden_pilot.selftest_kit import isolated_daily_progress

        with isolated_daily_progress():
            for cls in (WwDailyPage, NteDailyPage, DnaDailyRunPage, ApDailyRunPage, SpDailyRunPage):
                with self.subTest(page=cls.__name__):
                    page = cls()
                    self.addCleanup(page.deleteLater)
                    keys = page._run_step_keys
                    self.assertEqual(len(page.flow_progress.states), len(keys))
                    self.assertTrue(page._step_widgets[keys[-1]]._last)
                    page._flow_started = True
                    page._step_states = {keys[0]: "done", keys[1]: "running"}
                    page._render_flow()
                    self.assertIn(page._step_widgets[keys[1]].title.text(), page.step_caption.text())
                    self.assertEqual(page.flow_progress.states[:2], ("done", "running"))
                    page._step_states[keys[1]] = "failed"
                    page._render_flow()
                    self.assertIn("未完成", page.step_caption.text())
