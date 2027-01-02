"""Offline checks for the plan editors, themed rail and running HUD."""

import os
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QDate, QTime
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from garden_pilot.plans import OneOffPlan, Plan
from garden_pilot.run_hud import HudRow, RunHud
from garden_pilot.themes import DEFAULT_THEME, STAMP_COLORS, THEMES
from garden_pilot.ui_art import set_symbol
from garden_pilot.ui_schedule import OneOffDialog, ScheduleDialog
from garden_pilot.ui_theme import apply_theme


class EditorTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_select_order_and_edit(self):
        dialog = ScheduleDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.select_all.click()
        self.assertEqual(len(dialog.values()["tasks"]), len(dialog.game_buttons))
        dialog.select_all.click()
        self.assertFalse(dialog.save_button.isEnabled())
        for key in ("ww_daily", "dna_daily", "nte_daily"):
            dialog.game_buttons[key].click()
        self.assertEqual(dialog.values()["tasks"], ["ww_daily", "dna_daily", "nte_daily"])
        dialog.move_buttons[0].click()
        self.assertEqual(dialog.values()["tasks"], ["ww_daily", "nte_daily", "dna_daily"])
        dialog.move_buttons[0].click()
        self.assertEqual(dialog.values()["tasks"], ["nte_daily", "ww_daily", "dna_daily"])
        dialog.remove_button.click()
        self.assertFalse(dialog.game_buttons["nte_daily"].isChecked())
        self.assertEqual(dialog.values()["tasks"], ["ww_daily", "dna_daily"])
        self.assertFalse(dialog.values()["logoff_child_session"])
        plan = Plan(
            "test",
            "清晨",
            "07:30",
            ["ww_daily", "dna_daily"],
            timeout_hours=2,
            wait_previous=True,
            logoff_child_session=True,
        )
        edit = ScheduleDialog(plan=plan)
        self.addCleanup(edit.deleteLater)
        self.assertEqual(edit.values()["tasks"], plan.task_keys)
        edit.move_buttons[0].click()
        self.assertEqual(edit.values()["tasks"], ["dna_daily", "ww_daily"])
        edit.move_buttons[1].click()
        self.assertEqual(edit.values()["tasks"], plan.task_keys)
        self.assertEqual(edit.values()["timeout_hours"], 2)
        self.assertEqual(edit.values()["time"], "07:30")
        self.assertTrue(edit.values()["wait_previous"])
        self.assertFalse(edit.values()["exit_after"])
        self.assertTrue(edit.values()["logoff_child_session"])

    def test_reschedule_cannot_move_into_past(self):
        old = OneOffPlan("id", "sp", QDate.currentDate().addDays(1).toString("yyyy-MM-dd"), "13:00")
        dialog = OneOffDialog(one_off=old, existing=[old])
        self.addCleanup(dialog.deleteLater)
        dialog.date_buttons[0].click()
        dialog.time_edit.setTime(QTime(0, 0))
        self.assertFalse(dialog.save_button.isEnabled())
        with patch.object(QMessageBox, "warning") as warn:
            dialog.accept()
            warn.assert_called_once()
        self.assertFalse(dialog.result())
        dialog.date_buttons[1].click()
        self.assertTrue(dialog.save_button.isEnabled())

    def test_one_off_dates_wait_and_conflict(self):
        tomorrow = QDate.currentDate().addDays(1).toString("yyyy-MM-dd")
        existing = OneOffPlan("id", "wuthering", tomorrow, "19:20", wait_previous=True)
        dialog = OneOffDialog(existing=[existing])
        self.addCleanup(dialog.deleteLater)
        dialog.date_buttons[1].click()
        dialog.time_edit.setTime(QTime(19, 20))
        dialog.game_buttons["wuthering"].click()
        with patch.object(QMessageBox, "warning") as warning:
            dialog.save_button.click()
            warning.assert_called_once()
            self.assertFalse(dialog.result())
        dialog.game_buttons["nte"].click()
        dialog.wait_check.click()
        dialog.save_button.click()
        self.assertEqual(dialog.values(), dict(game="nte", date=tomorrow, time="19:20", wait_previous=True))
        edit = OneOffDialog(one_off=existing, existing=[existing])
        self.addCleanup(edit.deleteLater)
        edit.save_button.click()
        self.assertEqual(edit.values()["game"], "wuthering")
        self.assertTrue(edit.values()["wait_previous"])

    def test_live_theme_marks_and_hud(self):
        self.addCleanup(apply_theme, DEFAULT_THEME)
        badge = QLabel()
        set_symbol(badge, "brand", 34)
        hud = RunHud()
        self.addCleanup(hud.deleteLater)
        self.addCleanup(hud.hide)
        hud.present(running=True, caption="running", title="示例", rows=[HudRow("任务", state="done")])
        self.assertTrue(hud.session_row.isHidden())
        toggles = []
        hud.session_toggled.connect(toggles.append)
        hud.present(
            running=True,
            caption="running",
            title="示例",
            rows=[HudRow("任务", state="running", action="stop")],
            session={
                "status": "子会话 #12 · 运行中",
                "tone": "running",
                "checked": False,
                "enabled": True,
                "tooltip": "打开子会话监控窗口。",
            },
        )
        self.assertTrue(hud.session_row.isVisibleTo(hud))
        self.assertEqual(hud.session_status.text(), "子会话 #12 · 运行中")
        self.assertFalse(hud.session_switch.isChecked())
        self.assertTrue(hud.session_switch.isEnabled())
        hud.session_switch.click()
        self.assertEqual(toggles, [True])
        hud.present(
            running=True,
            caption="running",
            title="示例",
            rows=[HudRow("任务", state="running", action="stop")],
            passthrough=True,
            session={"status": "子会话 #12 · 运行中", "tone": "running", "checked": True, "enabled": True},
        )
        self.assertTrue(hud.session_switch.isChecked())
        self.assertFalse(hud.session_switch.isEnabled())
        hud.present(running=False, caption="done", title="示例", rows=[HudRow("本次运行", "已完成", "done", "run")])
        self.assertTrue(hud.session_row.isHidden())
        hud.present(running=True, caption="running", title="示例", rows=[HudRow("任务", state="done")])
        images = []
        for key, theme in THEMES.items():
            apply_theme(key)
            hud._apply_palette()
            self.assertEqual(hud._palette["done"], theme.accent)
            self.assertEqual(hud.dot._color.name().upper(), STAMP_COLORS[key]["running"][2])
            image = badge.pixmap().toImage()
            self.assertFalse(image.isNull())
            self.assertNotIn(image, images)
            images.append(image)
