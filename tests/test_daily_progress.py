"""Offline checks for daily flow progress kept until the next reset."""

import os
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from garden_pilot import daily_progress
from garden_pilot.selftest_kit import isolated_daily_progress


class DailyProgressStoreTests(TestCase):
    def setUp(self):
        ctx = isolated_daily_progress()
        self.path = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def test_done_steps_stay_until_next_reset(self):
        moment = datetime(2026, 12, 27, 20, 10)
        daily_progress.mark_done(
            "nte", ["domain", "coffee"], reset_hour_value=5, now=moment
        )
        self.assertEqual(
            daily_progress.done_steps("nte", reset_hour_value=5, now=moment),
            {"domain": "20:10", "coffee": "20:10"},
        )
        # 次日 04:59 仍属于同一个逻辑日。
        self.assertEqual(
            set(daily_progress.done_steps(
                "nte", reset_hour_value=5, now=datetime(2026, 12, 28, 4, 59)
            )),
            {"domain", "coffee"},
        )
        # 到 05:00 刷新点后自动过期。
        self.assertEqual(
            daily_progress.done_steps(
                "nte", reset_hour_value=5, now=datetime(2026, 12, 28, 5, 0)
            ),
            {},
        )
        daily_progress.mark_done(
            "nte", ["claim"], reset_hour_value=5, now=datetime(2026, 12, 28, 6, 0)
        )
        self.assertEqual(
            daily_progress.done_steps(
                "nte", reset_hour_value=5, now=datetime(2026, 12, 28, 7, 0)
            ),
            {"claim": "06:00"},
        )
        self.assertEqual(
            daily_progress.done_steps(
                "ap", reset_hour_value=5, now=datetime(2026, 12, 28, 7, 0)
            ),
            {},
        )

    def test_retired_home_order_progress_maps_to_production(self):
        now = datetime(2026, 12, 27, 10, 0)
        path = daily_progress.store_path()
        path.write_text(
            '{"ap": {"day": "2026-12-27", "steps": {"ap_home_daily": "09:00", "ap_home_order": "09:05"}}}',
            encoding="utf-8",
        )
        self.assertEqual(
            daily_progress.done_steps("ap", reset_hour_value=5, now=now),
            {"ap_home_daily": "09:00", "ap_home_production": "09:05"},
        )
        # 新任务再次标记沿用旧记录的完成时刻，读取结果里不再出现旧 key。
        daily_progress.mark_done("ap", ["ap_home_production"], reset_hour_value=5, now=now)
        current = daily_progress.done_steps("ap", reset_hour_value=5, now=now)
        self.assertEqual(current, {"ap_home_daily": "09:00", "ap_home_production": "09:05"})
        self.assertNotIn("ap_home_order", current)

    def test_marks_survive_reload_and_can_be_unmarked(self):
        now = datetime(2026, 12, 27, 10, 0)
        daily_progress.mark_done("ww", ["farm", "mail"], reset_hour_value=5, now=now)
        self.assertTrue(daily_progress.store_path().is_file())
        self.assertEqual(
            set(daily_progress.done_steps("ww", reset_hour_value=5, now=now)),
            {"farm", "mail"},
        )
        daily_progress.unmark_done(
            "ww", ["farm"], reset_hour_value=5, now=datetime(2026, 12, 27, 10, 5)
        )
        self.assertEqual(
            daily_progress.done_steps("ww", reset_hour_value=5, now=now),
            {"mail": "10:00"},
        )
        daily_progress.clear("ww")
        self.assertEqual(
            daily_progress.done_steps("ww", reset_hour_value=5, now=now), {}
        )


class DailyProgressFlowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        ctx = isolated_daily_progress()
        self.path = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        self.reset_hour = daily_progress.reset_hour()

    def _done(self, game):
        return daily_progress.done_steps(
            game, reset_hour_value=self.reset_hour, now=datetime.now()
        )

    def test_ww_flow_restores_done_steps_and_skips_them_on_rerun(self):
        from garden_pilot.ww.daily_page import WwDailyPage

        now = datetime.now()
        daily_progress.mark_done(
            "wuthering", ["launch", "login", "farm"],
            reset_hour_value=self.reset_hour, now=now,
        )
        page = WwDailyPage()
        self.addCleanup(page.deleteLater)
        page._reset_flow_to_config()
        self.assertEqual(page._step_states.get("launch"), "done")
        self.assertEqual(page._step_states.get("login"), "done")
        self.assertEqual(page._step_states.get("farm"), "done")
        self.assertEqual(page._step_states.get("monthly", "pending"), "pending")
        self.assertEqual(page._step_widgets["farm"]._state, "done")
        self.assertEqual(page.skip_steps_for_engine(), ["farm"])
        self.assertIn("已完成 3 /", page.step_caption.text())

        # 重跑：已完成的步骤保持完成，从第一个未完成步骤继续；没出现的小月卡记为无需完成。
        page.set_running(True)
        page.set_running(False)
        self.assertEqual(page._step_states.get("launch"), "done")
        self.assertEqual(page._step_states.get("login"), "done")
        self.assertEqual(page._step_states.get("farm"), "done")
        self.assertEqual(page._step_states.get("monthly"), "skipped")
        self.assertEqual(page._step_states.get("reward"), "running")
        self.assertNotIn("monthly", self._done("wuthering"))

        # 日志推进到后续步骤；已完成的步骤再次经过也不会回到运行中。
        page.set_running(True)
        page.log_view.appendPlainText("10:00:05 步骤：等待进入大世界")
        self.assertEqual(page._step_states.get("launch"), "done")
        page.log_view.appendPlainText("10:00:10 步骤：领取邮件")
        self.assertEqual(page._step_states.get("mail"), "running")
        self.assertEqual(page._step_states.get("farm"), "done")
        self.assertEqual(page._step_states.get("monthly"), "skipped")
        self.assertNotIn("monthly", self._done("wuthering"))
        page.log_view.appendPlainText("10:01:00 每日任务已完成")
        self.assertEqual(page._step_states.get("mail"), "done")
        self.assertIn("mail", self._done("wuthering"))
        page.set_running(False)

        # 本次逐项结果失败时撤销今日完成标记，下次重跑仍会执行。
        page.apply_results([{"key": "farm", "outcome": "uncertain"}])
        self.assertEqual(page._step_states.get("farm"), "failed")
        self.assertNotIn("farm", self._done("wuthering"))

    def test_skipped_rows_preserve_confirmed_progress_only(self):
        from garden_pilot.sp.ui.daily import SpDailyRunPage

        done = ["sp_mail", "sp_roam", "sp_detective"]
        keys = ["sp_hotel", *done, "sp_reputation"]
        daily_progress.mark_done("sp", done)
        before = self._done("sp")
        with patch.object(SpDailyRunPage, "selected_keys", return_value=keys):
            page = SpDailyRunPage()
            self.addCleanup(page.deleteLater)
            page.set_running(True)
            page.set_running(False)
            page.set_status("运行失败")
            page.apply_results([
                {"key": key, "outcome": state} for key, state in zip(
                    keys, ["failed", "blocked", "unstarted", "deferred", "blocked"]
                )
            ])
        self.assertEqual(self._done("sp"), before)
        self.assertEqual([page._step_states[k] for k in keys], ["failed", "done", "done", "done", "pending"])

    def test_ww_all_work_done_note(self):
        from garden_pilot.ww.daily_page import WwDailyPage

        page = WwDailyPage()
        self.addCleanup(page.deleteLater)
        work = page.work_step_keys()
        self.assertTrue(work)
        daily_progress.mark_done(
            "wuthering", work, reset_hour_value=self.reset_hour, now=datetime.now()
        )
        self.assertTrue(page.all_work_done_note())
        self.assertEqual(page.skip_steps_for_engine(), work)

    def test_nte_routine_preserves_subtask_wait_samples(self):
        from unittest.mock import Mock
        from garden_pilot.nte.tasks import routine

        task = Mock()
        task._split_enabled.return_value = (["gift"], ["gift"], [])
        step = Mock(key="nte_gift", requires_foreground=False)
        samples = [{"phase": "等待大世界", "ms": 1234}]
        step.return_value.step_results = []
        step.return_value.timings = samples
        step.return_value.run_step.return_value = True
        with patch.object(routine, "ROUTINE_STEPS", (("gift", "羁遇赠礼", step),)):
            self.assertTrue(routine.NteRoutineTask.run_step(task))
        self.assertEqual(task.step_results[0]["timings"], samples)
        self.assertIsNot(task.step_results[0]["timings"], samples)

    def test_nte_routine_skips_done_steps(self):
        from garden_pilot.nte.settings import NteSettings
        from garden_pilot.nte.tasks.routine import NteRoutineTask

        daily_progress.mark_done(
            "nte", ["coffee"], reset_hour_value=self.reset_hour, now=datetime.now()
        )
        task = object.__new__(NteRoutineTask)
        task.settings = NteSettings(routine_steps=["domain", "coffee", "claim"])
        enabled, pending, skipped = task._split_enabled()
        self.assertEqual(enabled, ["domain", "coffee", "claim"])
        self.assertEqual(pending, ["domain", "claim"])
        self.assertEqual(skipped, ["coffee"])

        # 全部已完成时直接结束，不进入登录/主流程。
        daily_progress.mark_done(
            "nte", ["domain", "claim"],
            reset_hour_value=self.reset_hour, now=datetime.now(),
        )
        logs = []
        task.log_info = logs.append
        task.step_results = []
        task.run()
        self.assertEqual(task.step_results, [])
        self.assertTrue(any("今日日常步骤均已完成" in line for line in logs))

    def test_nte_page_filters_done_extras_and_routine(self):
        from garden_pilot.nte.settings import NteSettings
        from garden_pilot.nte.ui import daily as nte_daily_ui

        with patch.object(
            nte_daily_ui, "load_nte_settings",
            lambda: NteSettings(
                routine_steps=["domain", "coffee", "claim"],
                extra_tasks=["nte_gift", "nte_cinema"],
            ),
        ), patch.object(nte_daily_ui, "save_nte_settings", lambda settings: None):
            page = nte_daily_ui.NteDailyPage()
        self.addCleanup(page.deleteLater)
        daily_progress.mark_done(
            "nte", ["coffee", "gift"],
            reset_hour_value=self.reset_hour, now=datetime.now(),
        )
        page._reset_flow_to_config()
        self.assertEqual(page._step_states.get("coffee"), "done")
        self.assertEqual(page._step_states.get("gift"), "done")
        keys = ["nte_daily", "nte_gift", "nte_cinema"]
        self.assertEqual(page.remaining_daily_keys(keys), ["nte_daily", "nte_cinema"])
        daily_progress.mark_done(
            "nte", ["domain", "claim"],
            reset_hour_value=self.reset_hour, now=datetime.now(),
        )
        self.assertEqual(page.remaining_daily_keys(keys), ["nte_cinema"])

    def test_nte_flow_progress_counts_done_steps(self):
        from garden_pilot.nte.settings import NteSettings
        from garden_pilot.nte.ui import daily as nte_daily_ui

        with patch.object(
            nte_daily_ui, "load_nte_settings",
            lambda: NteSettings(
                routine_steps=["domain", "coffee", "claim"], extra_tasks=[],
            ),
        ), patch.object(nte_daily_ui, "save_nte_settings", lambda settings: None):
            page = nte_daily_ui.NteDailyPage()
        self.addCleanup(page.deleteLater)
        page._reset_flow_to_config()
        self.assertEqual(page.daily_flow_progress(), (0, 5, ""))

        # 使用当前逻辑日，避免固定日期导致次日恢复测试失效。
        today = datetime.fromisoformat(daily_progress.logical_day(self.reset_hour))
        now = today.replace(hour=7, minute=11)
        daily_progress.mark_done(
            "nte", ["domain", "coffee"],
            reset_hour_value=self.reset_hour, now=now,
        )
        self.assertEqual(page.daily_flow_progress(), (2, 5, "07:11"))
        daily_progress.mark_done(
            "nte", ["claim"],
            reset_hour_value=self.reset_hour, now=today.replace(hour=9, minute=46),
        )
        self.assertEqual(page.daily_flow_progress(), (3, 5, "09:46"))

    def test_sp_actual_order_and_receipts_match_on_manual_schedule_and_retry(self):
        from garden_pilot.sp.settings import SpSettings
        from garden_pilot.sp.ui import SpPage
        from garden_pilot.orchestration.plan import current_actions

        settings = SpSettings(training_by_goal=True, hotel_mode="off", roam_topup=True,
                              extra_tasks=["sp_mail", "sp_roam"], claim_reputation=True,
                              claim_achievement=False)
        with patch("garden_pilot.sp.ui.daily.load_settings", return_value=settings), \
                patch("garden_pilot.sp.ui.hotel.load_settings", return_value=settings), \
                patch("garden_pilot.sp.ui.hotel.save_settings"), \
                patch("garden_pilot.sp.ui.coffee.load_settings", return_value=settings), \
                patch("garden_pilot.weekly.weekly_due", return_value=True), \
                patch("garden_pilot.weekly.weekly_done", return_value=True), \
                patch("garden_pilot.sp.hotel_state.load_hotel_week_state", return_value={"reached_on": None}):
            page = SpPage()
            self.addCleanup(page.deleteLater)
            board = page.daily
            self.assertIn("本周重案回顾已完成", board.flow_hint.text())
            self.assertEqual(board._run_step_keys,
                             ["launch", "login", "monthly", "sp_training", "sp_mail",
                              "sp_reputation", "sp_coffee", "sp_roam"])
            page.weekly.hotel_settings.mode.setCurrentText("周常")
            self.assertIn("旅馆替代", board.flow_hint.text())
            self.assertEqual(board._run_step_keys[3], "sp_hotel")
            order = [board._flow_layout.indexOf(board._step_widgets[k]) for k in board._run_step_keys]
            self.assertEqual(order, sorted(order))
            page.weekly.hotel_settings.mode.setCurrentText("关闭")
            board.set_running(True)
            self.assertEqual(board._current_step, "launch")
            board.set_status("启动引擎")
            self.assertEqual(board._current_step, "login")
            board.set_status("已完成 0 项")
            board.set_status("当前模块：历练 · 按培养目标")
            self.assertEqual(board._current_step, "sp_training")
            board.set_status("已完成")
            self.assertFalse(self._done("sp").get("sp_training"))
            board.set_running(False)
            board.set_status("运行失败")
            board.apply_results([
                {"key": "sp_daily", "outcome": "success"},
                {"key": "sp_mail", "outcome": "empty", "evidence": "邮件已领完"},
                {"key": "sp_reputation", "outcome": "failed", "evidence": "未读到声望等级"},
                {"key": "sp_coffee", "outcome": "blocked", "evidence": "未确认返回"},
            ])
            self.assertEqual(set(self._done("sp")), {"launch", "login", "sp_training", "sp_mail"})
            self.assertIn("未读到声望等级", board._step_widgets["sp_reputation"].detail.text())
            self.assertIn("未执行", board._step_widgets["sp_coffee"].detail.text())
            keys = board.selected_keys()
            pending = ["sp_reputation", "sp_coffee", "sp_roam"]
            self.assertEqual(board.remaining_daily_keys(keys), pending)
            self.assertEqual(current_actions(keys, datetime.now().isoformat()), pending)

    def test_ap_sp_dna_filter_done_keys(self):
        from garden_pilot.ap.ui.daily import ApDailyRunPage
        from garden_pilot.dna.ui.run import DnaDailyRunPage
        from garden_pilot.sp.ui.daily import SpDailyRunPage

        ap = SimpleNamespace(
            _daily_done=lambda: {"ap_commission_daily": "06:00"},
            result_keys=ApDailyRunPage.result_keys,
        )
        self.assertEqual(
            ApDailyRunPage.remaining_daily_keys(ap, ["ap_daily", "ap_home_daily"]),
            ["ap_home_daily"],
        )
        sp = SimpleNamespace(
            _daily_done=lambda: {"sp_training": "06:00"},
            result_keys=SpDailyRunPage.result_keys,
        )
        self.assertEqual(
            SpDailyRunPage.remaining_daily_keys(
                sp, ["sp_daily", "sp_estate", "sp_mail"]
            ),
            ["sp_estate", "sp_mail"],
        )
        dna = SimpleNamespace(
            _daily_done=lambda: {"battle": "", "claim": "", "bard": "", "guild": ""},
            _plan_steps=lambda: ["launch", "login", "battle", "claim", "bard", "guild"],
            _WORK_STEPS=DnaDailyRunPage._WORK_STEPS,
        )
        self.assertEqual(DnaDailyRunPage.remaining_daily_keys(dna, ["dna_daily"]), [])
        dna._daily_done = lambda: {"battle": ""}
        self.assertEqual(
            DnaDailyRunPage.remaining_daily_keys(dna, ["dna_daily"]), ["dna_daily"]
        )

    def test_manual_start_skips_when_all_steps_done(self):
        from garden_pilot.window_start import StartWindowMixin

        logs = []

        class StubWindow(StartWindowMixin):

            _step = None
            _auto_sequence_active = False
            _background_run_active = False

            def _any_run_active(self):
                return False

            def append_log(self, message, board=None):
                logs.append(message)

        class Target:
            status = ""

            def selected_keys(self):
                return ["sp_daily", "sp_estate"]

            def remaining_daily_keys(self, keys):
                return []

            def set_status(self, text):
                self.status = text

        target = Target()
        with patch("garden_pilot.window_start.QMessageBox.information") as info:
            StubWindow().start(target)
        self.assertEqual(target.status, "已完成")
        self.assertTrue(any("今日执行流程已全部完成" in line for line in logs))
        self.assertTrue(info.called)
