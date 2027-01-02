"""Offline interaction checks for the native schedule and library shell."""

import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPushButton, QWidget

import garden_app as app
from garden_pilot import plans, window_schedule
from garden_pilot.plans import OneOffPlan, Plan, normalize_plan_keys
from garden_pilot.tasks import SCHEDULE_MODULES
from garden_pilot.ui_progress import next_plan_hint
from garden_pilot.ui_schedule import ModuleChip, ModuleLink, ScheduleCard


class Preview(app.GardenWindow):
    """Only construct the shell, without global shortcuts, timers or a scheduler."""

    def __init__(self):
        QMainWindow.__init__(self)
        self._step = None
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

    @patch.object(window_schedule, "load_history", return_value=[])
    @patch.object(window_schedule, "latest_plan_result", return_value=None)
    @patch.object(window_schedule, "load_one_off_plans", return_value=[])
    @patch.object(app, "LogsPage", QWidget)
    def test_narrow_plan_toggle_focus_and_undo(self, *_):
        window = Preview()
        self.addCleanup(window.deleteLater)
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(plans, "PLANS_PATH", root / "plans.json"))
        plans.save_plans([Plan("p", "早间", "07:30", ["ww_daily", "dna_daily"])])
        window._load_plans_or_migrate = plans.load_plans
        window._sync_schedule_bootstrap = window.append_log = lambda *a, **kw: None
        window.resize(960, 540)
        window.show_page(0)
        window.show()
        self.qt.processEvents()
        self.assertTrue(window.expand_progress.isVisible())
        window.expand_progress.click()
        self.assertTrue(window.progress_column.isVisible())
        window.back_to_plan.click()
        self.assertTrue(window.plan_column.isVisible())

        def current_chip():
            return window._schedule_cards[0].module_chips["ww_daily"]

        QTest.keyClick(current_chip(), Qt.Key_Space)
        self.qt.processEvents()
        self.assertEqual(plans.load_plans()[0].disabled_task_keys, ["ww_daily"])
        self.assertIs(window.focusWidget(), current_chip())
        window.undo_chip.click()
        self.qt.processEvents()
        self.assertEqual(plans.load_plans()[0].disabled_task_keys, [])
        self.assertIs(window.focusWidget(), current_chip())

    def test_missed_takeover_boundary_and_completion(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(window_schedule, "LOG_DIR", root))
        item = OneOffPlan("one", "sp", "2026-12-29", "23:45")
        window.one_off_plans = [item]
        window._rebuild_one_off_list([item])
        label = window._one_off_rows[0].state_label
        window._sync_once_status(datetime(2026, 12, 29, 23, 55))
        self.assertEqual(label.text(), "")
        window._sync_once_status(datetime(2026, 12, 29, 23, 55, 1))
        self.assertIn("今日仍接管", label.text())
        window._sync_once_status(datetime(2026, 12, 30))
        self.assertEqual(label.text(), "已过期")
        window_schedule.PlanMarkers(root, item.scheduled_at(), 5).mark(
            [item.module_key], item.id, stopped=False, on_error=self.fail,
        )
        window._sync_once_status(datetime(2026, 12, 30))
        self.assertEqual(label.text(), "已执行")

    def test_run_button_switches_in_place_and_restores_retry(self):
        for large in (True, False):
            plan = Plan("p", "每日任务", "07:30", ["sp_daily"])
            card = ScheduleCard(plan, {"outcome": "failed"}, large=large)
            self.addCleanup(card.deleteLater)
            events = []
            card.run_requested.connect(lambda p: events.append(p.id))
            card.stop_all_requested.connect(lambda: events.append("stop"))
            button = card.run_button
            card.show()
            self.qt.processEvents()
            initial_size = button.size()
            button.click()
            card.set_running(True)
            card.set_run_hint("本次运行 1 款")
            self.qt.processEvents()
            self.assertIs(button, card.run_button)
            self.assertEqual(button.size(), initial_size)
            self.assertTrue(button.isEnabled() and button.isVisible())
            self.assertEqual(button.text(), "全部停止")
            self.assertIn("停止", button.toolTip())
            button.click()
            card.set_running(False)
            self.assertEqual(button.text(), "重新运行")
            self.assertIn("本次运行 1 款", button.toolTip())
            button.click()
            self.assertEqual(events, ["p", "stop", "p"])
            card.hide()

    def test_actions_route_to_correct_plan_and_key(self):
        plan = Plan("a", "晨间", "07:30", ["ww_daily", "dna_daily"])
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
        self.assertEqual(received[-1], (plan, "ww_daily"))
        add = actions["添加任务"].menu()
        next(a for a in add.actions() if a.text() == "异环").trigger()
        self.assertEqual(received[-1], (plan, "nte_daily"))
        chip = next(c for c in card.findChildren(ModuleChip) if c.key == "dna_daily")
        QTest.keyClick(chip, Qt.Key_Space)
        self.assertEqual(received[-1], (plan, chip.key))

    def test_harvest_stamps_follow_plan_execution_order(self):
        from garden_pilot.ui_common import HarvestCard

        card = HarvestCard()
        self.addCleanup(card.deleteLater)
        default = ["ww_daily", "nte_daily", "dna_daily", "ap_daily", "sp_daily"]
        self.assertEqual(card.stamp_order(), default)
        card.set_order(["wuthering", "nte", "ap", "sp", "dna"])
        self.assertEqual(
            card.stamp_order(),
            ["ww_daily", "nte_daily", "ap_daily", "sp_daily", "dna_daily"],
        )
        layout = card.layout()
        self.assertEqual(
            [layout.itemAt(i).widget() for i in range(2, layout.count())],
            [card.stamps[key] for key in card.stamp_order()],
        )
        # 未列入计划的游戏保持默认顺序排在末尾，重复与未知游戏忽略。
        card.set_order(["sp", "unknown", "sp"])
        self.assertEqual(
            card.stamp_order(),
            ["sp_daily", "ww_daily", "nte_daily", "dna_daily", "ap_daily"],
        )
        layout.activate()
        lefts = [card.stamps[key].x() for key in card.stamp_order()]
        self.assertEqual(lefts, sorted(lefts))

    def test_window_reorders_harvest_by_plans(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        window.samples = [
            Plan("1", "晨间日常", "07:30", ["ww_daily", "nte_daily", "ap_daily"]),
            Plan("2", "晚间日常", "19:30", ["sp_daily", "dna_daily"]),
        ]
        with patch.object(window_schedule, "load_history", return_value=[]), \
                patch.object(window_schedule, "load_one_off_plans", return_value=[]):
            window.refresh_schedules()
        self.assertEqual(
            window.harvest_card.stamp_order(),
            ["ww_daily", "nte_daily", "ap_daily", "sp_daily", "dna_daily"],
        )
        # 计划卡片按时间排序后依次展开任务，未列入计划的游戏排在末尾。
        window.samples = [
            Plan("3", "晚一点", "21:00", ["dna_daily"]),
            Plan("1", "早一点", "06:00", ["sp_daily", "ap_daily"]),
        ]
        with patch.object(window_schedule, "load_history", return_value=[]), \
                patch.object(window_schedule, "load_one_off_plans", return_value=[]):
            window.refresh_schedules()
        self.assertEqual(
            window.harvest_card.stamp_order(),
            ["sp_daily", "ap_daily", "dna_daily", "ww_daily", "nte_daily"],
        )

    def test_large_card_switch_manual_run_and_states(self):
        first_key = SCHEDULE_MODULES[0][0]
        plan = Plan("a", "晨间", "06:00", [first_key], enabled=False)
        card = ScheduleCard(plan, large=True)
        self.addCleanup(card.deleteLater)
        self.assertTrue(card.large)
        self.assertFalse(card.auto_switch.isChecked())
        self.assertIn("关闭后不再按时启动，仍可手动运行。", card.auto_switch.toolTip())
        self.assertEqual(card.time_button.text(), "06:00")
        self.assertTrue(card.run_button.isEnabled())
        received = []
        card.toggle_requested.connect(lambda target: received.append(("toggle", target)))
        card.run_requested.connect(lambda target: received.append(("run", target)))
        card.auto_switch.click()
        card.run_button.click()
        self.assertEqual(received, [("toggle", plan), ("run", plan)])

        chip = card.module_chips[first_key]
        card.set_module_states({first_key: ("running", "06:00 运行中")}, {first_key})
        self.assertEqual(chip.property("taskState"), "running")
        self.assertEqual(chip.detail_label.text(), "执行中")
        self.assertIs(card.module_chips[first_key], chip)
        card.set_module_states({first_key: ("done", "06:00 完成")})
        self.assertEqual(chip.property("taskState"), "done")
        self.assertEqual(chip.detail_label.text(), "06:00 完成")
        self.assertEqual(chip.state_label._gp_symbol[:2], ("harvest", 14))
        self.assertFalse(chip.state_label.isHidden())
        card.set_module_states({first_key: ("failed", "06:00 运行失败")})
        self.assertEqual(chip.property("taskState"), "failed")
        self.assertEqual(chip.detail_label.text(), "06:00 失败")
        self.assertEqual(chip.state_label._gp_symbol[:2], ("failed", 13))
        self.assertIn("点击名称查看任务", chip.toolTip())
        self.assertEqual(chip.state_label.toolTip(), "")
        self.assertEqual(card.toolTip(), "")

    @patch.object(window_schedule, "load_history", return_value=[])
    @patch.object(window_schedule, "latest_plan_result", return_value=None)
    @patch.object(window_schedule, "load_one_off_plans", return_value=[])
    @patch.object(app, "LogsPage", QWidget)
    def test_single_plan_large_card_layout(self, *_):
        keys = normalize_plan_keys([key for key, _label, _ in SCHEDULE_MODULES])
        self.assertEqual(len(keys), 5)
        self.assertEqual(keys, [key for key, _label, _ in SCHEDULE_MODULES])
        window = Preview()
        self.addCleanup(window.deleteLater)
        plan = Plan(
            "only",
            "很长的每日计划名称" * 6,
            "06:00",
            keys,
        )
        edited = []
        window.edit_schedule = lambda target=None: edited.append(target)
        window.samples = [plan]
        window.resize(1180, 720)
        window.show_page(0)
        window.show()
        self.qt.processEvents()

        self.assertEqual(len(window._schedule_cards), 1)
        card = window._schedule_cards[0]
        self.assertTrue(card.large)
        self.assertEqual(window.schedule_cards_layout.count(), 1)
        self.assertFalse(window.plan_count.isVisible())
        self.assertFalse(window.refresh_button.isVisible())
        self.assertFalse(window.new_plan_button.isVisible())
        self.assertTrue(window.plan_edit_button.isVisible())
        self.assertTrue(window.plan_more_button.isVisible())
        menu = window.plan_more_button.menu()
        titles = [action.text() for action in menu.actions()]
        for title in (
            "编辑计划", "添加任务", "移除任务", "停用计划", "删除计划",
            "新建计划", "刷新计划",
        ):
            self.assertIn(title, titles)
        window.plan_edit_button.click()
        self.assertEqual(edited, [plan])
        card.time_button.click()
        self.assertEqual(edited[-1], plan)
        self.assertEqual(window.one_off_panel.height(), 56)
        self.assertTrue(window.one_off_hint.isVisible())
        self.assertEqual(window.one_off_hint.text(), "暂无安排")

        chips = [card.module_chips[key] for key in keys]
        self.assertEqual(len({chip.height() for chip in chips}), 1)
        self.assertTrue(all(c.detail_label.isVisible() for c in chips))
        self.assertTrue(all(c.detail_label.width() >= c.detail_label.sizeHint().width() for c in chips))
        self.assertTrue(all(c.task_switch.isVisible() for c in chips))
        self.assertTrue(all(c.name_label.width() >= c.name_label.sizeHint().width() for c in chips))
        rows = {chip.mapTo(card, QPoint(0, 0)).y() for chip in chips}
        self.assertEqual(len(rows), 1)
        widths = [chip.width() for chip in chips]
        self.assertLessEqual(max(widths) - min(widths), 1)
        positions = [chip.mapTo(card, QPoint(0, 0)).x() for chip in chips]
        self.assertEqual(sorted(positions), positions)
        self.assertEqual(len(card.findChildren(ModuleLink)), 4)
        self.assertEqual(window.schedule_scroll.horizontalScrollBar().maximum(), 0)
        self.assertEqual(window.schedule_scroll.verticalScrollBar().maximum(), 0)

        full_height = chips[0].height()
        today = datetime.now().date().isoformat()
        window.one_off_plans = [
            OneOffPlan("early", "wuthering", today, "07:30"),
            OneOffPlan("late", "nte", today, "08:30"),
        ]
        window._rebuild_one_off_list(window.one_off_plans)
        window._refresh_harvest()
        self.qt.processEvents()
        self.assertEqual(card.module_chips["ww_daily"].detail_label.text(), "一次性计划")
        self.assertLess(chips[0].height(), full_height)
        for chip in chips:
            self.assertLess(chip.name_label.geometry().bottom(), chip.detail_label.y())
            self.assertLess(chip.detail_label.geometry().bottom(), chip.task_switch.y())
        self.assertEqual(window.schedule_scroll.verticalScrollBar().maximum(), 0)

    def test_plan_rules_and_disabled_task_caption(self):
        plan = Plan("p", "晨间", "07:00", ["ww_daily", "nte_daily"],
                    disabled_task_keys=["ww_daily"], timeout_hours=2, wait_previous=True,
                    logoff_child_session=True, exit_after=True)
        card = ScheduleCard(plan, large=True)
        self.addCleanup(card.deleteLater)
        card.set_module_states({"ww_daily": ("done", "06:00 完成")})
        self.assertEqual(card.module_chips["ww_daily"].detail_label.text(), "已停用")
        labels = {label.text() for label in card.findChildren(QLabel)}
        self.assertTrue({"2 小时", "排队等待", "注销子会话并退出", "已启用 1 / 2"} <= labels)

    def test_reorder_cloud_game_persists_first_and_middle(self):
        window = Preview()
        self.addCleanup(window.deleteLater)
        plan = Plan("p", "晨间", "07:00", ["ww_daily", "nte_daily", "dna_daily"])
        with TemporaryDirectory() as tmp, \
                patch.object(plans, "PLANS_PATH", Path(tmp) / "plans.json"), \
                patch.object(window, "refresh_schedules"), \
                patch.object(window, "_sync_schedule_bootstrap"), \
                patch.object(window, "append_log"):
            window._reorder_schedule_modules(plan, "dna_daily", "ww_daily", True)
            saved, = plans.load_plans(strict=True)
            self.assertEqual(saved.active_task_keys, ["dna_daily", "ww_daily", "nte_daily"])
            window._reorder_schedule_modules(saved, "nte_daily", "dna_daily", True)
            saved, = plans.load_plans(strict=True)
            self.assertEqual(saved.active_task_keys, ["nte_daily", "dna_daily", "ww_daily"])
            window._reorder_schedule_modules(saved, "nte_daily", "dna_daily", False)
            saved, = plans.load_plans(strict=True)
            self.assertEqual(saved.active_task_keys, ["dna_daily", "nte_daily", "ww_daily"])

    @patch.object(window_schedule, "load_history", return_value=[])
    @patch.object(window_schedule, "latest_plan_result", return_value=None)
    @patch.object(window_schedule, "load_one_off_plans", return_value=[])
    @patch.object(app, "LogsPage", QWidget)
    def test_single_plan_restores_multi_plan_controls(self, *_):
        keys = [key for _, key in app.REGISTRY.daily_entries()]
        window = Preview()
        self.addCleanup(window.deleteLater)
        window.samples = [Plan("1", "晨间", "06:00", keys)]
        window.resize(1180, 720)
        window.show_page(0)
        window.show()
        self.qt.processEvents()
        self.assertTrue(window._schedule_cards[0].large)
        self.assertIsNotNone(window.plan_more_button.menu())

        window.samples = [
            Plan("1", "晨间", "06:00", keys),
            Plan("2", "晚间", "19:30", keys[-2:]),
        ]
        window.refresh_schedules()
        self.qt.processEvents()
        self.assertEqual(len(window._schedule_cards), 2)
        self.assertFalse(any(card.large for card in window._schedule_cards))
        self.assertTrue(window.plan_count.isVisible())
        self.assertTrue(window.refresh_button.isVisible())
        self.assertTrue(window.new_plan_button.isVisible())
        self.assertFalse(window.plan_edit_button.isVisible())
        self.assertFalse(window.plan_more_button.isVisible())
        self.assertIsNone(window.plan_more_button.menu())

        window._nav_buttons_by_key["library"].click()
        window.refresh_schedules()
        self.assertFalse(window.new_plan_button.isVisible())
        window.show_page(0)
        self.qt.processEvents()
        self.assertTrue(window.new_plan_button.isVisible())

    @patch.object(window_schedule, "load_history", return_value=[])
    @patch.object(window_schedule, "latest_plan_result", return_value=None)
    @patch.object(window_schedule, "load_one_off_plans", return_value=[])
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
        with patch.object(window_schedule, "ScheduleDialog") as recurring, \
                patch.object(window_schedule, "OneOffDialog") as once:
            recurring.return_value.exec.return_value = once.return_value.exec.return_value = 0
            window.new_plan_button.click()
            window.new_one_off_button.click()
            recurring.assert_called_once_with(window)
            once.assert_called_once_with(window, existing=[])
        window._schedule_queue = [window.samples[0]]
        window._refresh_run_indicators()
        self.assertTrue(window.stop_all_button.isVisible())
        self.assertIn("等待执行", window.progress_panel.title.text())
        window._schedule_queue.clear()
        window._refresh_run_indicators()
        self.assertFalse(window.stop_all_button.isVisible())
        self.assertEqual(window.schedule_scroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(window.one_off_hint.isVisible())
        window._background_run_active = True
        window._background_marker = "1"
        window._background_plan_name = "晨间日常"
        window._step = SimpleNamespace(task_keys=keys[:1])
        window._refresh_run_indicators()
        self.assertFalse(window.stop_all_button.isVisible())
        self.assertEqual(window._schedule_cards[0].run_button.text(), "全部停止")
        self.assertEqual(window._schedule_cards[1].run_button.text(), "立即运行")
        step = window._step
        window._nav_buttons_by_key["library"].click()
        self.assertTrue(window.library_page.isVisible())
        window._nav_buttons_by_key["schedule"].click()
        self.qt.processEvents()  # 切回计划页会重建卡片，等 Qt 完成布局和显示。
        self.assertIs(window._step, step)
        self.assertFalse(window.stop_all_button.isVisible())
        self.assertTrue(window._schedule_cards[0].run_button.isVisible())
        self.assertEqual(window._schedule_cards[0].run_button.text(), "全部停止")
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
        self.assertEqual(window._schedule_cards[0].run_button.text(), "立即运行")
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
        plan = Plan("1", "日常", "07:30", ["ww_daily"])
        once = OneOffPlan("2", "wuthering", "2026-12-25", "08:15")
        self.assertIn("08:15", next_plan_hint([plan], [once], now))
        self.assertIn("07:30", next_plan_hint([plan], [], now))

    def test_task_switch_is_passive_and_click_routes_once(self):
        chip = ModuleChip(0, "ww_daily", "每日委托", enabled=False, large=True)
        self.addCleanup(chip.deleteLater)
        chip.resize(123, 44)
        chip.layout().activate()
        switch = chip.task_switch
        self.assertIsNotNone(switch)
        self.assertEqual((switch.width(), switch.height()), (40, 21))
        self.assertFalse(switch.checked)
        self.assertTrue(switch.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(switch.focusPolicy(), Qt.NoFocus)
        self.assertFalse(chip.name_label.font().strikeOut())
        self.assertEqual(chip._left_stack.currentWidget(), chip._grip)
        geometry = switch.geometry()
        self.assertLessEqual(geometry.right(), chip.width() - 4)
        self.assertGreater(chip.name_label.width(), 0)

        received = []
        chip.toggle_requested.connect(received.append)
        details = []
        chip.details_requested.connect(details.append)
        QTest.mouseClick(chip, Qt.LeftButton, pos=chip.name_label.geometry().center())
        QTest.keyClick(chip, Qt.Key_Return)
        self.assertEqual(details, ["ww_daily", "ww_daily"])
        self.assertEqual(received, [])
        QTest.mouseClick(chip, Qt.LeftButton, pos=geometry.center())
        self.assertEqual(received, ["ww_daily"])
        QTest.keyClick(chip, Qt.Key_Space)
        self.assertEqual(received, ["ww_daily", "ww_daily"])

        chip.set_task_state("done", "06:00 完成")
        self.assertEqual(chip._left_stack.currentWidget(), chip.state_label)
        self.assertFalse(chip.task_switch.isHidden())
        self.assertEqual(chip.task_switch.geometry(), geometry)
        self.assertFalse(chip.task_switch.checked)
        chip.set_task_state("pending", "")
        self.assertEqual(chip._left_stack.currentWidget(), chip._grip)

    def test_auto_switch_and_task_switches_are_independent(self):
        plan = Plan("a", "晨间", "06:00", ["ww_daily", "dna_daily"])
        card = ScheduleCard(plan, large=True)
        self.addCleanup(card.deleteLater)
        self.assertEqual((card.auto_switch.width(), card.auto_switch.height()), (50, 26))
        self.assertTrue(card.auto_switch.isChecked())
        self.assertIn("关闭后不再按时启动，仍可手动运行。", card.auto_switch.toolTip())

        events = []
        card.toggle_requested.connect(lambda target: events.append(("auto", target)))
        card.module_toggle_requested.connect(
            lambda target, key: events.append(("task", target, key))
        )
        chip = card.module_chips["ww_daily"]
        other = card.module_chips["dna_daily"]
        self.assertTrue(chip.task_switch.checked)
        self.assertTrue(other.task_switch.checked)
        chip.resize(123, chip.height())
        chip.layout().activate()
        QTest.mouseClick(
            chip, Qt.LeftButton, pos=chip.task_switch.geometry().center()
        )
        self.assertEqual(events, [("task", plan, "ww_daily")])
        self.assertTrue(card.auto_switch.isChecked())
        self.assertTrue(other.task_switch.checked)

        QTest.mouseClick(
            card.auto_switch, Qt.LeftButton, pos=card.auto_switch.rect().center()
        )
        self.assertEqual(events[-1], ("auto", plan))
        self.assertEqual(len(events), 2)
        self.assertFalse(card.auto_switch.isChecked())
        self.assertTrue(chip.task_switch.checked)

        card.set_module_states({"ww_daily": ("done", "06:00 完成")})
        self.assertTrue(chip.task_switch.checked)
        card.set_module_states({"ww_daily": ("failed", "06:00 失败")})
        self.assertTrue(chip.task_switch.checked)
        self.assertFalse(card.auto_switch.isChecked())
