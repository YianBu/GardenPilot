"""Offline checks for the home planner, with isolated ledgers and no game input."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from garden_pilot.ap import engine_config, runtime, settings
from garden_pilot.settings_io import SettingsError

engine_config.prepare_paths()
from ap_engine.core.base_mixin.runtime_mixin import RuntimeMixin
from ap_engine.data.home_orders import BACKPACK_ITEMS, ITEM_RECIPES, ORDER_DEMANDS
from ap_engine.data.home_seeds import SEED_PRODUCTS, SeedKind, SeedStack
from ap_engine.data.home_tabs import Order
from ap_engine.home import seed_shop
from ap_engine.home.advanced import orders, planner, scheduler, terminal
from ap_engine.home.advanced.production import ProductionPanel
from ap_engine.home.orders.board import BoardScan, OrderBoard
from ap_engine.home.seed_plan import SeedStock
from ap_engine.home.terminal import TerminalState
from ap_engine.tasks.daily.home_config import HomeSettings
from ap_engine.tasks.onetime.home_order_task import HomeOrderTask, TEST_MODE_KEY
from ap_engine.tasks.queue_members import ReviewRequired


class HomePlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "plan.json"
        self.enterContext(patch.object(terminal, "HOME_TERMINAL_FILE", self.path))
        self.task = Mock(current_account_id="", tr=lambda s: s)
        self.db = terminal.HomeTerminal("")
        self.item = next(i for (tier, count), items in ORDER_DEMANDS.items()
                         for i in items if tier > 1 and i in ITEM_RECIPES)
        self.counts = {i: 1000 if i != self.item else 0 for i in BACKPACK_ITEMS}

    def test_catalog_solver_account_and_revision(self):
        self.assertIsNotNone(planner._catalog())
        data = self.db.apply_scan(0, self.counts, time.time())
        request = planner.select_orders(data, [Order(self.item, 1)], False)
        self.assertEqual(request.ingredients, ((self.item, 1),))
        self.db.replace_virtual_request(1, orders.OWNER, request)
        data = self.db.read()
        orders.validate_plan(data)
        plan = planner.production_plan(data, False, {})
        self.assertTrue(plan.steps)
        self.assertEqual(terminal.HomeTerminal("second").read()["requests"], [])
        with self.assertRaises(terminal.RevisionChanged):
            self.db.replace_virtual_request(1, orders.OWNER, None)
        self.assertEqual(self.db.read()["requests"], data["requests"])

    def test_old_rules_and_conflicting_plans(self):
        old = TerminalState()
        self.assertTrue(orders.use_account_plan(self.task, old))
        old.rules[self.item] = NS(enabled=True)
        self.assertFalse(orders.use_account_plan(self.task, old))
        self.assertFalse(self.path.exists())
        recipe = terminal.VirtualRecipe(((self.item, 1),), "home.submit_orders")
        self.db.replace_virtual_request(0, orders.OWNER, recipe)
        with self.assertRaises(ReviewRequired):
            orders.use_account_plan(self.task, old)
        with self.assertRaises(ReviewRequired):
            orders.validate_plan({"sales": [1], "requests": [], "batches": []})

    def test_preview_never_dispatches_or_creates_plan(self):
        self.task.config = {TEST_MODE_KEY: True}
        module = "ap_engine.tasks.onetime.home_order_task"
        with (patch(module + ".terminal_store") as legacy, patch.object(OrderBoard, "preview", return_value=(0, [])),
              patch.object(orders, "run_orders") as run):
            legacy.read.return_value = TerminalState()
            HomeOrderTask.run(self.task)
            run.assert_not_called()
            self.assertFalse(self.path.exists())
            self.task.click.assert_not_called()

    def test_order_toggle_and_reserved_inventory(self):
        with (patch.object(orders, "claim_home"), patch.object(orders, "OrderBoard") as ui,
              patch.object(scheduler, "HomeInventory") as inventory,
              patch.object(scheduler, "run_once", return_value=("done", None)) as production):
            self.task.loop.side_effect = lambda **kw: iter([0])
            inventory.return_value.scan_tabs.return_value = self.counts
            ui.return_value.scan.return_value = BoardScan([Order(self.item, 1)], 0, 1)
            ui.return_value.refresh_infeasible.return_value = 0
            self.assertTrue(orders.run_orders(self.task, {"自动开始制作并提交": False}))
            production.assert_not_called()
            self.assertEqual(len(self.db.read()["requests"]), 1)
            self.assertEqual(ui.return_value.refresh_infeasible.call_args.args[0][self.item], 0)
            self.assertTrue(orders.run_orders(self.task, {"自动开始制作并提交": True}))
            self.assertEqual(len(self.db.read()["requests"]), 1)
            production.assert_called_once()
            self.assertTrue(production.call_args.kwargs["single_batch"])
            self.assertFalse(production.call_args.kwargs["include_equipment"])

    def test_one_confirmed_batch_returns_before_second_start(self):
        step = NS(building="kitchen", number=1, recipe=None)
        location = step.building, step.number
        session = Mock(single_batch=True)
        session.observations = {location: scheduler.BuildingObservation(
            building=step.building, number=step.number, page=1, card=None, free_slots=2
        )}
        session.memory.locations = {}
        start = Mock(return_value=("progress", (3, 1, None)))
        self.assertIs(scheduler.ProductionSession._submit(session, step, 1, start), scheduler.State.DONE)
        start.assert_called_once()

    def test_no_delivery_until_previous_collection_verified(self):
        db = Mock()
        db.read.return_value = {"requests": [], "batches": [{"item": self.item}]}
        with (patch.object(orders, "claim_home"), patch.object(orders, "task_terminal", return_value=db),
              patch.object(scheduler, "refresh_inventory", return_value=db.read.return_value),
              patch.object(orders, "OrderBoard") as ui):
            self.assertTrue(orders.run_orders(self.task, {}))
            ui.return_value.scan.assert_not_called()
            db.replace_virtual_request.assert_not_called()

    def test_production_click_is_not_repeated_on_stale_frames(self):
        for slots, quantity in [([2, 2, 2, 2], 0), ([2, 2, 1, 1], 1)]:
            panel = Mock()
            panel.task.loop.return_value = [object()] * 3
            panel._quantity_preview.return_value = object(), 1
            panel.count_idle_slots.side_effect = slots
            mark = Mock()
            result = ProductionPanel.start_batch(panel, NS(seconds=2, name="test"), 1,
                                                 expected_free=2, inputs=(), before_start=mark)
            self.assertEqual(result.quantity, quantity)
            mark.assert_called_once_with(1)
            panel.task.click.assert_called_once()

    def test_drag_rejects_changed_device(self):
        from ap_engine.interaction.mouse import InputFocusError
        device = self.task.executor.interaction
        self.task.normalize_pos.side_effect = lambda point: point
        self.task.sleep.side_effect = lambda _: setattr(self.task.executor, "interaction", Mock())
        with self.assertRaises(InputFocusError):
            RuntimeMixin.long_press_drag(self.task, (0.2, 0.5), (0.3, 0.5))
        device.mouse_up.assert_called_once_with(key="left")
        self.task.smooth_drag.assert_not_called()

    def test_unclear_quantities_never_authorize_delivery(self):
        card = Mock()
        self.assertIsNone(OrderBoard._match_label(None, card, "0160", ready=True))
        self.assertIsNone(OrderBoard._match_label(None, card, "2/60", ready=True))
        card.match_order.assert_not_called()
        OrderBoard._match_label(None, card, "0160", ready=False)
        card.match_order.assert_called_once_with(None, (60, 160))

    def test_options_round_trip_and_old_add_precedence(self):
        path = self.root / "settings.json"
        values = settings.ApSettings(home_auto_add_seeds=True, home_adjust_farm=True,
                                     home_auto_buy_seeds=True, home_seeds=["金麦种子"],
                                     home_seed_threshold=35, home_crop_ratios={"金麦": 2})
        settings.save_settings(values, path)
        loaded = settings.load_settings(path, strict=True)
        cfg = runtime.task_configs(loaded)
        self.assertEqual(cfg["SeedShopTask"]["种子库存门槛"], 35)
        self.assertFalse(cfg["HomeDailyTask"]["自动添加种子"])
        self.assertEqual(HomeSettings.read(cfg["HomeDailyTask"]).ratios, {SeedKind.WHEAT: 2})
        raw = json.loads(path.read_text("utf-8-sig"))
        raw["home_crop_ratios"]["金麦"] = True
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(SettingsError):
            settings.load_settings(path, strict=True)
        self.assertFalse(settings.load_settings(path).home_adjust_farm)

    def test_threshold_checks_bag_and_hut(self):
        wheat = SeedKind.WHEAT.value
        with (patch.object(seed_shop, "FarmHut") as hut, patch.object(seed_shop, "HomeInventory") as inventory):
            hut.return_value.read_slots.return_value = (SeedStack(wheat, 5),)
            inventory.return_value.scan_tabs.return_value = {wheat: 10}
            self.assertEqual(seed_shop.below_threshold(self.task, ["金麦种子"], 15), [])
            self.assertEqual(seed_shop.below_threshold(self.task, ["金麦种子"], 16), ["金麦种子"])
            inventory.return_value.scan_tabs.return_value = {}
            with self.assertRaises(seed_shop.HomeReadError):
                seed_shop.below_threshold(self.task, ["金麦种子"], 16)

    def test_crop_ratio_and_zero_weight(self):
        wheat, corn = SeedKind.WHEAT, SeedKind.CORN
        stock = SeedStock((None,) * 12, (SeedStack(wheat.value, 7), SeedStack(corn.value, 4)),
                          {**dict.fromkeys(SEED_PRODUCTS.values(), 0), 400101: 20, 400301: 15})
        self.assertEqual(stock.daily_targets({wheat: 1, corn: 1})[0], corn.value)
        self.assertEqual(stock.daily_targets({wheat: 2, corn: 1})[0], wheat.value)
        self.assertEqual(stock.daily_targets({wheat: 1, corn: 0}), (wheat.value,))

    def test_drag_releases_button_on_interrupt(self):
        self.task.normalize_pos.side_effect = lambda point: point
        self.task.sleep.side_effect = InterruptedError
        with self.assertRaises(InterruptedError):
            RuntimeMixin.long_press_drag(self.task, (0.2, 0.5), (0.3, 0.5))
        self.task.executor.interaction.mouse_up.assert_called_once_with(key="left")
        self.task.smooth_drag.assert_not_called()

    def test_ui_reset_button_restores_default_ratios(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from garden_pilot.ap.ui import home as home_ui

        app = QApplication.instance() or QApplication([])
        path = self.root / "ap.json"
        settings.save_settings(
            settings.ApSettings(home_adjust_farm=True, home_crop_ratios={"金麦": 2}), path
        )
        saved = []
        with (
            patch.object(home_ui, "load_settings", lambda: settings.load_settings(path)),
            patch.object(home_ui, "save_settings", lambda s: (saved.append(s), settings.save_settings(s, path))),
        ):
            page = home_ui.ApHomePage()
            self.addCleanup(page.deleteLater)
            self.assertTrue(page.ratio_box.isVisibleTo(page))
            self.assertEqual(page.crop_ratios["金麦"].value(), 2)
            self.assertEqual(page.crop_ratios["派派"].value(), 0)
            page.reset_ratios_button.click()
            app.processEvents()
        self.assertEqual(
            {name: field.value() for name, field in page.crop_ratios.items() if field.value()},
            settings.DEFAULT_HOME_CROP_RATIOS,
        )
        self.assertEqual(saved[-1].home_crop_ratios, settings.DEFAULT_HOME_CROP_RATIOS)
        self.assertEqual(settings.load_settings(path).home_crop_ratios, settings.DEFAULT_HOME_CROP_RATIOS)
