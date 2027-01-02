"""桌面界面离线回归。只操作 Qt 控件，不派发游戏任务。"""

import os
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QScrollArea

from garden_pilot import test_center
from garden_pilot.selftest_kit import isolated_daily_progress, qt_app
from garden_pilot.test_spec import TestSpec as CatalogItem
from garden_pilot.ui_common import TaskLogPanel, WeeklyTaskRow
from garden_pilot.ui_flow import FlowProgress
from garden_pilot.ui_library import GameLibraryPage
from garden_pilot.ui_logs import LogsPage, _write_export
from garden_pilot.ui_reports import ReportsPage
from garden_pilot.ui_rail import RailGardenArt
from garden_pilot.ui_settings.theme_panel import ThemePanel
from garden_pilot.ui_test import TestPage as SingleTestPage


class DesktopViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt_app()

    def display(self, page):
        self.addCleanup(page.deleteLater)
        self.addCleanup(page.close)
        page.resize(918, 590)
        page.show()
        self.app.processEvents()
        return page

    def test_library_shortcuts_do_not_double_navigate_or_change_location(self):
        page = self.display(GameLibraryPage([("sp", "白银之城", "", "", ("历练", "旅馆"))]))
        card = page.cards["sp"]
        events = []
        page.game_selected.connect(lambda game: events.append(game))
        page.section_requested.connect(lambda game, section: events.append((game, section)))
        page.session_mode_changed.connect(lambda game, mode: events.append((game, mode)))
        buttons = card.findChildren(QPushButton, "librarySection")
        self.assertEqual([button.text() for button in buttons], ["日常任务", "周常任务"])
        for button in buttons:
            QTest.mouseClick(button, Qt.LeftButton)
        QTest.keyClick(card, Qt.Key_Return)
        self.assertEqual(events, [("sp", "日常任务"), ("sp", "周常任务"), "sp"])
        self.assertEqual(card.session_mode(), "desktop")
        _, description = card._section_rows[1]
        QTest.mouseClick(card, Qt.LeftButton, pos=description.geometry().center())
        self.assertEqual(events[-1], ("sp", "周常任务"))

    def test_library_location_summary_tracks_selection_and_settings_sync(self):
        page = self.display(GameLibraryPage([("sp", "白银之城", "")]))
        changes = []
        page.session_mode_changed.connect(lambda game, mode: changes.append((game, mode)))
        page.session_settings_requested.connect(lambda: changes.append("settings"))
        self.assertIn("主桌面 1 款", page.location_summary.text())
        combo = page.cards["sp"].session_combo
        combo.setCurrentIndex(combo.findData("child_session"))
        self.assertIn("子会话 1 款", page.location_summary.text())
        page.set_child_session("sp", False)
        self.assertIn("子会话 0 款", page.location_summary.text())
        page.set_session_mode("sp", "child_session")
        self.assertIn("主桌面 0 款", page.location_summary.text())
        button = next(b for b in page.findChildren(QPushButton) if b.text() == "子会话设置")
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(changes, [("sp", "child_session"), "settings"])

    def test_library_pack_button_is_in_the_header_and_dispatches_its_action(self):
        entries = [
            ("wuthering", "鸣潮", ""), ("nte", "异环", ""), ("dna", "二重螺旋", ""),
            ("ap", "蓝色星原", ""), ("sp", "白银之城", ""),
        ]
        page = self.display(GameLibraryPage(entries, pack_states={
            "wuthering": "installed", "nte": "absent", "dna": "invalid", "sp": "installed",
        }))
        actions = []
        page.pack_requested.connect(lambda game, action: actions.append((game, action)))
        page.game_selected.connect(lambda game: actions.append((game, "navigate")))

        for key, label, action in (
            ("wuthering", "卸载", "uninstall"), ("nte", "安装", "install"), ("dna", "安装", "install"),
            ("ap", "卸载", None), ("sp", "卸载", "uninstall"),
        ):
            card = page.cards[key]
            button = card.pack_button
            self.assertFalse(button.isHidden())
            self.assertEqual(button.text(), label)
            self.assertGreater(button.x(), card.state_label.x())
            self.assertLess(button.y(), card.height() // 2)
            self.assertEqual(button.isEnabled(), action is not None)

        QTest.mouseClick(page.cards["nte"].pack_button, Qt.LeftButton)
        installed_button = page.cards["wuthering"].pack_button
        installed_button.setFocus()
        QTest.keyClick(installed_button, Qt.Key_Return)
        installed_button.actions()[0].trigger()
        self.assertEqual(actions, [("nte", "install"), ("wuthering", "uninstall"), ("wuthering", "manage")])

    def test_export_scope_and_explicit_level(self):
        page = self.display(LogsPage())
        page.append("系统", "失败 0 次", level="info")
        self.assertEqual(page.entries[-1]["level"], "info")
        with TemporaryDirectory() as root:
            folder = Path(root)
            report = folder / "reports" / "example"
            report.mkdir(parents=True)
            for path in (folder / "system.log", report / "report.html", report / "run.log", report / "secret.png"):
                path.write_bytes(b"disk")
            path, count, skipped = _write_export(folder, "筛选结果", False)
            self.assertEqual((count, skipped), (1, 0))
            self.assertEqual(path.read_text(encoding="utf-8-sig"), "筛选结果")
            path, count, skipped = _write_export(folder, "筛选结果", True)
            self.assertEqual((count, skipped), (4, 0))
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(set(archive.namelist()), {
                    "system.log", "reports/example/report.html", "reports/example/run.log",
                    "gardenpilot-live-log.txt",
                })

    @patch("garden_pilot.ui_reports.load_history")
    def test_recent_metrics_use_seven_calendar_days_but_keep_history(self, history):
        history.return_value = [
            {"report_path": __file__, "started_at": (date.today() - timedelta(days=age)).isoformat() + "T08:00:00",
             "outcome": "failed" if age == 0 else "success"}
            for age in (0, 6, 7, 12, -1)
        ]
        page = self.display(ReportsPage())
        page.refresh()
        self.assertEqual(page.metrics[0].text(), "50%")
        self.assertEqual(page.metrics[1].text(), "2 次")
        self.assertEqual(page.tree.topLevelItemCount(), 5)

    @patch("garden_pilot.ui_logs.MAX_ENTRIES", 3)
    def test_filtered_log_eviction_keeps_multiline_records_intact(self):
        page = self.display(LogsPage())
        page.source_combo.setCurrentIndex(page.source_combo.findData("测试页"))
        page.append("测试页", "失败：第一条\r\n详细原因")
        page.append("鸣潮", "另一来源")
        page.append("测试页", "警告：second")
        page.append("测试页", "当前记录")
        text = page.view.toPlainText()
        self.assertNotIn("详细原因", text)
        self.assertNotIn("另一来源", text)
        self.assertIn("警告：second", text)
        self.assertIn("显示 2 / 3", page.summary.text())
        self.assertIn("错误 0", page.summary.text())
        page.search_edit.setText("SECOND")
        self.assertEqual(page.view.blockCount(), 1)
        page.level_combo.setCurrentIndex(page.level_combo.findData("error"))
        self.assertTrue(page.view.document().isEmpty())
        self.assertIn("重置筛选", page.view.placeholderText())
        page.reset_button.click()
        self.assertEqual(page.view.blockCount(), 3)
        page.clear_logs()
        self.assertFalse(page.clear_button.isEnabled())

    def test_locate_error_keeps_context_and_selects_visible_traceback(self):
        page = self.display(LogsPage())
        page.source_combo.setCurrentIndex(page.source_combo.findData("任务"))
        page.append("任务", "失败：上一次")
        page.append("任务", "失败：最新\n详细原因")
        page.append("测试页", "失败：已筛除")
        page.append("任务", "继续运行\n第二行")
        page.locate_button.click()
        selected = page.view.textCursor().selection().toPlainText()
        self.assertTrue(selected.endswith("失败：最新\n详细原因"))
        self.assertIn("继续运行", page.view.toPlainText())
        self.assertFalse(page.auto_scroll_check.isChecked())
        page.search_edit.setText("继续运行")
        self.assertFalse(page.locate_button.isEnabled())

    def test_manual_log_scroll_and_follow(self):
        page = self.display(LogsPage())
        for i in range(100):
            page.append("任务", str(i))
        bar = page.view.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        page.auto_scroll_check.setChecked(False)
        bar.setValue(5)
        page.append("任务", "新消息")
        self.assertEqual(bar.value(), 5)
        page.auto_scroll_check.setChecked(True)
        self.assertEqual(bar.value(), bar.maximum())

    def test_single_result_survives_worker_teardown(self):
        specs = test_center.specs_by_game()
        page = self.display(SingleTestPage(specs))
        # 有两个游戏声明测试项（蓝色星原解锁难度 + 白银之城历练），搜索与游戏筛选可见；
        # 只有一个游戏时两者隐藏。
        self.assertTrue(page.search_edit.isVisible())
        self.assertTrue(page.game_combo.isVisible())
        single = [group for group in specs if group[0] == "sp"]
        single_page = SingleTestPage(single)
        self.assertFalse(single_page.search_edit.isVisible())
        self.assertFalse(single_page.game_combo.isVisible())
        row = page.rows["sp_training_preview"]
        self.assertTrue(row.isVisible())
        page.clips_check.setChecked(False)
        self.assertIn("关闭", page.capture_hint.text())
        page.set_running(row.key)
        self.assertIn("尚未收到", page.preview_title.text())
        page._frame_time = 2
        with patch("garden_pilot.ui_test.time.monotonic", return_value=11):
            page._sync_preview_age()
        self.assertIn("过期", page.preview_title.text())
        page.apply_result(row.key, {"ok": False, "error": "<error>超时"})
        page.set_running(None)
        self.assertIn("失败", page.status_label.text())
        self.assertEqual(row.evidence.text(), "<error>超时")
        self.assertTrue(row.run_button.isEnabled())
        self.assertNotIn("等待", page.preview.text())

    def test_multi_catalog_filters_by_game_and_description(self):
        page = self.display(SingleTestPage([
            ("sp", "白银之城", [CatalogItem("a", "sp", "历练", resource="不消耗精力")]),
            ("ap", "蓝色星原", [CatalogItem("b", "ap", "家园", expect="显示订单")]),
        ]))
        self.assertTrue(page.search_edit.isVisible())
        page.game_combo.setCurrentIndex(page.game_combo.findData("sp"))
        self.assertTrue(page.rows["a"].isVisible())
        self.assertFalse(page.rows["b"].isVisible())
        page.search_edit.setText("订单")
        self.assertTrue(page.empty.isVisible())
        page.game_combo.setCurrentIndex(0)
        self.assertTrue(page.rows["b"].isVisible())
        self.assertFalse(page.empty.isVisible())
        page.search_edit.setText("不存在的测试名")
        self.assertTrue(page.empty.isVisible())

    def test_weekly_keyboard_selection_does_not_start(self):
        row = self.display(WeeklyTaskRow("task", "测试任务", "说明"))
        events = []
        row.activated.connect(events.append)
        row.play_requested.connect(lambda key: events.append("run"))
        QTest.keyClick(row, Qt.Key_Space)
        self.assertEqual(events, ["task"])

    def test_weekly_page_lists_independent_tasks(self):
        from garden_pilot.ap.settings import ApSettings
        from garden_pilot.ap.ui.page import ApPage

        with isolated_daily_progress(), \
                patch("garden_pilot.ap.ui.daily.load_settings", lambda *a, **k: ApSettings()), \
                patch("garden_pilot.ap.ui.daily.save_settings", lambda *a, **k: None), \
                patch("garden_pilot.ap.ui.weekly.load_settings", lambda *a, **k: ApSettings()), \
                patch("garden_pilot.ap.ui.weekly.save_settings", lambda *a, **k: None):
            page = self.display(ApPage())
            self.assertEqual(
                [button.text() for button in page.tab_buttons],
                ["日常任务", "周常任务", "家园", "杂项"],
            )
            runs = []
            page.weekly.run_requested.connect(runs.append)
            page.show_tab(page.stack.indexOf(page.weekly))
            self.assertEqual(set(page.weekly.rows), {"ap_weekly_wange", "ap_weekly_crisis"})
            labels = [button.text() for button in page.weekly.findChildren(QPushButton)]
            self.assertNotIn("前往家园", labels)
            page.weekly.rows["ap_weekly_crisis"].play.click()
            self.assertEqual(len(runs), 1)
            self.assertEqual(page.weekly.selected_keys(), ["ap_weekly_crisis"])
            self.assertIs(page.stack.currentWidget(), page.weekly)
            self.assertTrue(page.tab_buttons[page.current_index()].isChecked())
            # 每日任务页只增加同名勾选项，详细配置留在周常任务页。
            options = page.daily.options
            self.assertEqual(options.wange_check.text(), "往厄残影")
            self.assertEqual(options.crisis_check.text(), "危机讨伐")
            self.assertTrue(options.wange_check.isChecked())
            self.assertTrue(options.crisis_check.isChecked())
            self.assertFalse(hasattr(options, "wange_target_combo"))
            self.assertFalse(hasattr(options, "crisis_target_combo"))
            self.assertEqual(
                page.daily.selected_keys(),
                [
                    "ap_weekly_wange",
                    "ap_daily",
                    "ap_home_daily",
                    "ap_claim_daily",
                    "ap_home_production",
                    "ap_weekly_crisis",
                ],
            )
            self.assertEqual(page.daily._run_step_keys[:4], [
                "launch", "login", "monthly", "ap_weekly_wange",
            ])
            self.assertEqual(page.daily._run_step_keys[-1], "ap_weekly_crisis")

    def test_tall_daily_editor_opens_at_top_and_weekly_fits(self):
        from garden_pilot.sp.ui.page import SpPage

        with isolated_daily_progress():
            host = QScrollArea()
            host.setWidgetResizable(True)
            page = SpPage()
            host.setWidget(page)
            self.display(host)
            page.daily.edit_button.click()
            self.app.processEvents()
            self.assertEqual(page.daily._left_scroll.verticalScrollBar().value(), 0)
            self.assertEqual(page.daily._left_scroll.horizontalScrollBar().maximum(), 0)
            page.show_tab(1)
            for task in page.weekly.rows:
                page.weekly.select_task(task)
                self.app.processEvents()
                self.assertEqual(host.horizontalScrollBar().maximum(), 0)
                self.assertEqual(host.verticalScrollBar().maximum(), 0)

    def test_reduced_motion_keeps_final_progress(self):
        progress = self.display(FlowProgress())
        with patch("garden_pilot.ui_flow.motion_enabled", return_value=False):
            progress.set_steps(["task"], {"task": "running"})
            progress.set_steps(["task"], {"task": "done"})
        self.assertEqual(progress.states, ("done",))
        self.assertFalse(progress._changed)

    def test_collapsing_log_keeps_status_and_new_output(self):
        panel = self.display(TaskLogPanel())
        button = next(b for b in panel.findChildren(QPushButton) if b.isCheckable())
        button.click()
        self.assertFalse(panel.view.isVisible())
        self.assertTrue(panel.status.isVisible())
        panel.view.appendPlainText("日志内容")
        button.click()
        self.assertTrue(panel.view.isVisible())
        self.assertEqual(panel.view.toPlainText(), "日志内容")

    @patch("garden_pilot.ui_reports.load_history")
    def test_report_filters_leave_totals_and_do_not_reread_history(self, history):
        history.return_value = [
            {"report_path": __file__, "started_at": date.today().isoformat() + "T09:00:00", "label": "家园",
             "outcome": "failed", "issues": [{"message": "等待超时"}, {"message": "已退出"}]},
            {"report_path": test_center.__file__, "started_at": date.today().isoformat() + "T08:00:00",
             "label": "历练", "outcome": "success"},
        ]
        page = self.display(ReportsPage())
        page.outcome_filter.setCurrentIndex(page.outcome_filter.findData("issues"))
        page.search.setText("超时")
        self.assertEqual(page.summary.text(), "显示 1 / 2 次")
        child = page.tree.topLevelItem(0).child(0)
        page.tree.setCurrentItem(child)
        self.assertTrue(page.open_action.isEnabled())
        page.search.setText("历练")
        self.assertFalse(page.open_action.isEnabled())
        self.assertEqual(page.metrics[0].text(), "50%")
        self.assertEqual(page.ring.fraction, .5)
        self.assertEqual(page.tree.topLevelItemCount(), 0)
        self.assertIn("重置筛选", page.tree.accessibleDescription())
        page.reset_filter.click()
        self.assertEqual(page.tree.accessibleDescription(), "")
        self.assertEqual(page.tree.topLevelItem(0).childCount(), 2)
        history.assert_called_once()

    @patch("garden_pilot.ui_common.motion_enabled", return_value=True)
    @patch("garden_pilot.ui_settings.theme_panel.motion_enabled", return_value=True)
    def test_preview_plays_once_per_completion(self, *_):
        panel = self.display(ThemePanel("paper"))
        panel.preview_button.click()
        stamp = panel.preview_stamp
        animation = stamp._imprint
        self.assertEqual(animation.state(), QAbstractAnimation.State.Running)
        animation.setCurrentTime(120)
        stamp.set_state("done")
        self.assertEqual(animation.currentTime(), 120)
        panel.motion_check.click()
        self.assertFalse(panel.preview_button.isEnabled())

    @patch("garden_app.save_app_settings")
    def test_motion_preference_rolls_back_on_failed_save(self, save):
        from garden_app import GardenWindow
        from garden_pilot.app_settings import AppSettings
        from garden_pilot.ui_theme import motion_enabled

        panel = self.display(ThemePanel("paper"))
        window = SimpleNamespace(settings_page=SimpleNamespace(theme_panel=panel), app_settings=AppSettings(),
                                 rail_art=self.display(RailGardenArt()), is_busy=lambda: False)
        panel.motion_check.clicked.connect(lambda: GardenWindow._change_motion(window))
        panel.ambient_check.clicked.connect(lambda: GardenWindow._change_motion(window))
        with patch.object(self.app, "_gp_motion", True, create=True):
            with patch("garden_pilot.ui_settings.theme_panel.motion_enabled", return_value=True):
                panel.set_current("paper")
                panel.ambient_check.click()
            self.assertFalse(window.app_settings.ambient_motion)
            self.assertTrue(window.app_settings.interface_motion)
            panel.motion_check.click()
            self.assertFalse(panel.ambient_check.isEnabled())
            self.assertFalse(motion_enabled())
            self.assertFalse(save.call_args.args[0].interface_motion)
            save.side_effect = OSError("只读")
            panel.motion_check.click()
            self.assertFalse(panel.motion_check.isChecked())
            self.assertFalse(window.app_settings.interface_motion)
            self.assertIn("只读", panel.status.text())

    def test_ambient_motion_pauses_while_hidden_and_stays_off_when_disabled(self):
        rail = self.display(RailGardenArt())
        rail.set_ambient(True)
        self.assertTrue(rail._timer.isActive())
        rail.hide()
        self.assertFalse(rail._timer.isActive())
        rail.show()
        self.assertTrue(rail._timer.isActive())
        rail.set_ambient(False)
        rail.hide()
        rail.show()
        self.assertFalse(rail._timer.isActive())

    def test_each_theme_has_distinct_animated_frames(self):
        from PySide6.QtGui import QImage, QPainter
        from garden_pilot.themes import THEMES
        from garden_pilot.ui_rail import _EFFECTS

        self.assertEqual(set(THEMES), set(_EFFECTS))
        for theme, draw in _EFFECTS.items():
            with self.subTest(theme=theme):
                frames = []
                for t in (.09, .42):
                    image = QImage(198, 236, QImage.Format_ARGB32_Premultiplied)
                    image.fill(Qt.transparent)
                    with QPainter(image) as painter:
                        draw(painter, t)
                    frames.append(image)
                self.assertNotEqual(*frames)
