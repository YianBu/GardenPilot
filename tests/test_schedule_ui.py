"""Offline interaction checks for the native schedule and library shell."""

import os
from datetime import datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMainWindow, QPushButton, QWidget

import garden_app as app
from garden_pilot.plans import OneOffPlan, Plan
from garden_pilot.ui_progress import next_plan_hint
from garden_pilot.ui_schedule import ModuleChip, ScheduleCard


class Preview(app.GardenWindow):
    """Only construct the shell, without global shortcuts, timers or a scheduler."""

    def __init__(self):
        QMainWindow.__init__(self)
        self._step = self._parallel_run = None
        self._background_run_active = False
        self._background_marker = ""
        self.app_settings = SimpleNamespace(background_schedule=True, daily_reset_hour=5)
        self._build_ui()

    def _build_game_page(self, key):
        return QWidget()

    def _build_settings_page(self):
        return QWidget()

    def _build_test_page(self):
        return QWidget()

    def _sync_run_hud(self):
        pass

    def _any_run_active(self):
        return self._background_run_active

    def _plan_done_today(self, keys):
        return False

    def _load_plans_or_migrate(self):
        return self.samples

    def showEvent(self, event):
        QMainWindow.showEvent(self, event)


class ScheduleUiTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_actions_route_to_correct_plan_and_key(self):
        plan = Plan("a", "晨间", "07:30", ["daily", "dna_daily"])
        card = ScheduleCard(plan, {"outcome": "failed", "report_path": "demo"})
        self.addCleanup(card.deleteLater)
        received = []
        for signal in (card.run_requested, card.edit_requested, card.report_requested,
                       card.delete_requested, card.toggle_requested,
                       card.module_toggle_requested, card.module_add_requested,
                       card.module_remove_requested):
            signal.connect(lambda *args: received.append(args))
        self.assertEqual(card.run_button.text(), "重新运行")
        card.run_button.click()
        menu = card.findChild(QPushButton, "planMore").menu()
        actions = {a.text(): a for a in menu.actions()}
        for title in ["编辑计划", "每日报告", "停用计划", "删除计划"]:
            actions[title].trigger()
        self.assertEqual(received, [(plan,)] * 5)
        actions["移除任务"].menu().actions()[0].trigger()
        self.assertEqual(received[-1], (plan, "daily"))
        add = actions["添加任务"].menu()
        next(a for a in add.actions() if a.text() == "异环").trigger()
        self.assertEqual(received[-1], (plan, "nte_routine"))
        chip = next(c for c in card.findChildren(ModuleChip) if c.key == "dna_daily")
        QTest.keyClick(chip, Qt.Key_Space)
        self.assertEqual(received[-1], (plan, chip.key))

    @patch.object(app, "load_history", return_value=[])
    @patch.object(app, "latest_plan_result", return_value=None)
    @patch.object(app, "load_one_off_plans", return_value=[])
    @patch.object(app, "LogsPage", QWidget)
    def test_window_states_and_navigation(self, *_):
        keys = [key for _, key in app.REGISTRY.daily_entries()]
        window = Preview()
        self.addCleanup(window.deleteLater)
        window.samples = [
            Plan("1", "晨间日常" * 15, "07:30", keys),
            Plan("2", "晚间日常", "19:30", keys[-2:]),
        ]
        window.resize(1180, 720)
        window.show_page(0)
        window.show()
        self.qt.processEvents()
        self.assertFalse(window.stop_all_button.isVisible())
        self.assertEqual(window.schedule_scroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(window.one_off_hint.isVisible())
        window._background_run_active = True
        window._background_marker = "1"
        window._background_plan_name = "晨间日常"
        window._step = SimpleNamespace(task_keys=keys[:1])
        window._refresh_run_indicators()
        self.assertTrue(window.stop_all_button.isVisible())
        self.assertFalse(window._schedule_cards[0].run_button.isVisible())
        self.assertEqual(window.harvest_card.stamps[keys[0]]._state, "running")
        window.schedule_log.setPlainText("\n".join(f"08:00:0{i} 任务 {i}" for i in range(6)))
        events = window.progress_panel.timeline.events
        self.assertEqual(len(events), 4)
        self.assertEqual(events[0][1], "任务 5")
        window.log_toggle.click()
        self.assertTrue(window.schedule_log.isVisible())
        window.log_toggle.click()
        self.assertFalse(window.schedule_log.isVisible())
        window._background_run_active = False
        window._step = None
        window._refresh_run_indicators()
        self.assertFalse(window.stop_all_button.isVisible())
        window._nav_buttons_by_key["library"].click()
        self.assertTrue(window.library_page.isVisible())
        self.assertFalse(window.new_plan_button.isVisible())
        QTest.keyClick(window.harvest_card.stamps[keys[0]], Qt.Key_Return)
        self.assertTrue(window.back_to_library.isVisible())
        window.back_to_library.click()
        self.assertTrue(window.library_page.isVisible())
        window.hide()

    def test_upcoming_one_off_replaces_covered_plan(self):
        now = datetime(2026, 12, 25, 7)
        plan = Plan("1", "日常", "07:30", ["daily"])
        once = OneOffPlan("2", "wuthering", "2026-12-25", "08:15")
        self.assertIn("08:15", next_plan_hint([plan], [once], now))
        self.assertIn("07:30", next_plan_hint([plan], [], now))
