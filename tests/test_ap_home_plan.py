"""Offline checks for the home planner and ok-ap style home daily, with isolated ledgers and no game input."""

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
from garden_pilot.ap.engine.core.base_mixin.runtime_mixin import RuntimeMixin
from garden_pilot.ap.engine.data.home_orders import BACKPACK_ITEMS, ITEM_RECIPES, ORDER_DEMANDS
from garden_pilot.ap.engine.data.home_seeds import SEED_PRODUCTS, SeedKind, SeedStack
from garden_pilot.ap.engine.data.home_tabs import Order
from garden_pilot.ap.engine.home import inventory_detail, market
from garden_pilot.ap.engine.home import scheduler as legacy_scheduler
from garden_pilot.ap.engine.home import seed_shop
from garden_pilot.ap.engine.home.advanced import planner, scheduler, terminal
from garden_pilot.ap.engine.home.advanced.production import ProductionPanel
from garden_pilot.ap.engine.home.orders.board import BoardScan
from garden_pilot.ap.engine.home.seed_plan import SeedStock
from garden_pilot.ap.engine.home.terminal import TerminalState, TerminalStore
from garden_pilot.ap.engine.tasks.daily.home_config import HOME_DEFAULTS, HomeSettings
from garden_pilot.ap.engine.tasks.home_production import ProductionJob
from garden_pilot.ap.engine.tasks.onetime import home_daily_task
from garden_pilot.ap.engine.tasks.onetime.home_daily_task import HomeDailyTask
from garden_pilot.ap.engine.tasks.onetime.home_inventory_task import HomeProductionTask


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

    def test_inventory_detail_waits_for_new_count_without_repeat_clicks(self):
        import numpy as np
        from garden_pilot.ap.engine.home.advanced import inventory

        before = np.zeros((250, 1510, 3), dtype=np.uint8)
        after = before.copy()
        after[211:244, 1367:1500] = 255
        cell = Mock(items=[self.item], x=333, y=470)
        for changed in (True, False):
            frame = after if changed else before
            self.task.click.reset_mock()
            self.task.loop.return_value = [before, before, frame, frame, frame, frame, frame]
            self.task.active_time.side_effect = [0, .03, .06, .25, .30, .38, .43]
            cell.selected.side_effect = [False, False, True, True, True, True, True]
            with (patch.object(inventory_detail, "reference_frame", side_effect=lambda image: image),
                  patch.object(inventory, "active_tab", return_value=1),
                  patch.object(inventory, "grid", return_value=([cell], 0)),
                  patch.object(inventory_detail, "recognize", side_effect=[["9"], ["9"]])):
                self.assertEqual(inventory.HomeInventory(self.task)._inspect(cell, 1), (self.item, 9))
            self.task.click.assert_called_once()
            self.assertEqual(self.task.active_time.call_count, 5 if changed else 7)
            self.task.active_time.reset_mock()

    def test_inventory_detail_rejects_flashing_counts_and_frame_gaps(self):
        import numpy as np
        from garden_pilot.ap.engine.home import inventory

        frame = np.zeros((250, 1510, 3), dtype=np.uint8)
        cell = Mock(items=[self.item], x=333, y=470)
        self.task.loop.return_value = [frame, None, frame, frame, frame]
        self.task.active_time.return_value = 1
        with (patch.object(inventory_detail, "reference_frame", return_value=frame),
              patch.object(inventory, "active_tab", return_value=1),
              patch.object(inventory, "grid", return_value=([cell], 0)),
              patch.object(inventory_detail, "recognize", side_effect=[["9"], ["9"], ["8"], ["9"]])):
            with self.assertRaises(inventory.HomeReadError):
                inventory.HomeInventory(self.task)._inspect(cell, 1)
        self.task.click.assert_not_called()

    def test_legacy_inventory_invalidated_by_external_change_or_account_switch(self):
        store = TerminalStore(self.root / "legacy.json")
        runner = legacy_scheduler.TerminalRunner(self.task, store)
        with patch.object(legacy_scheduler, "HomeInventory") as inventory:
            inventory.return_value.scan.return_value = {self.item: 5}
            _, verified = runner.fulfil_orders([], kiln=False)
            with store.edit() as row:
                row.stock[self.item] = 3
            runner.fulfil_orders([], kiln=False, verified=verified)
            self.assertEqual(inventory.return_value.scan.call_count, 2)

            def switch():
                self.task.current_account_id = "other"
                return {self.item: 12}

            inventory.return_value.scan.side_effect = switch
            with self.assertRaises(legacy_scheduler.HomeReadError):
                runner.fulfil_orders([], kiln=False)
            self.assertEqual(store.read().stock[self.item], 5)
            self.assertTrue(store.read().stale)

    def test_incomplete_inventory_never_commits_or_marks_scanned(self):
        first, second = list(BACKPACK_ITEMS)[:2]
        before = self.db.apply_scan(0, {first: 4, second: 3}, time.time())
        scanned = set()
        self.task.loop.side_effect = lambda **kwargs: iter([0])
        with patch.object(scheduler, "HomeInventory") as inventory:
            inventory.return_value.scan_tabs.side_effect = [{first: 0}, {first: 0, second: 3}]
            with self.assertRaisesRegex(scheduler.HomeReadError, "Incomplete"):
                scheduler.refresh_inventory(self.task, self.db, [first, second],
                                            scanned=scanned, collected_at=time.time())
            self.assertEqual(self.db.read(), before)
            self.assertFalse(scanned)
            after = scheduler.refresh_inventory(self.task, self.db, [first, second],
                                                scanned=scanned, collected_at=time.time())
        self.assertEqual(after["stock"][first]["last_count"], 0)
        self.assertEqual(scanned, {first, second})
        self.assertEqual(after["revision"], before["revision"] + 1)

    def test_catalog_solver_account_and_revision(self):
        self.assertIsNotNone(planner._catalog())
        data = self.db.apply_scan(0, self.counts, time.time())
        request = planner.select_orders(data, [Order(self.item, 1)], False)
        self.assertEqual(request.ingredients, ((self.item, 1),))
        self.db.replace_virtual_request(1, "home.orders", request)
        data = self.db.read()
        plan = planner.production_plan(data, False, {})
        self.assertTrue(plan.steps)
        self.assertEqual(terminal.HomeTerminal("second").read()["requests"], [])
        with self.assertRaises(terminal.RevisionChanged):
            self.db.replace_virtual_request(1, "home.orders", None)
        self.assertEqual(self.db.read()["requests"], data["requests"])

    def test_home_daily_registers_orders_and_crafts_with_sale_plan(self):
        item = -18202002
        other = next(i for i in ITEM_RECIPES if i not in (item,))
        self.db.apply_scan(0, {other: 50}, time.time())
        configured = HomeSettings.read(
            {
                **HOME_DEFAULTS,
                "家园订单": True,
                "提交普通订单": True,
                "刷新材料不足订单": True,
                "使用元素石炉转换": True,
                "制作": True,
                "出售": True,
                "制作清单": [{"item": item, "reserve": 1}],
                "出售清单": [{"item": 9001401}],
            }
        )
        task = Mock(tr=lambda s: s, info={}, log_info=Mock(), info_set=Mock())
        task.executor.check_enabled = Mock()
        board = Mock()
        board.scan.side_effect = [BoardScan([], 0), BoardScan([Order(self.item, 1)], 0, 0)]
        selected = terminal.VirtualRecipe(((self.item, 1),), "home.submit_orders")
        with (
            patch.object(home_daily_task, "OrderBoard", return_value=board),
            patch.object(home_daily_task, "update_inventory", side_effect=lambda task, term, *a, **kw: term.read()),
            patch.object(home_daily_task, "select_orders", return_value=selected) as choose,
            patch.object(home_daily_task, "craftable_bound", return_value=planner.CraftableBound(3, True)),
        ):
            HomeDailyTask._orders(task, configured, self.db, set(), set(), time.time())
            board.scan.assert_any_call(
                ordinary=True,
                refresh_ordinary=True,
                on_submit=unittest.mock.ANY,
            )
            requests = self.db.read()["requests"]
            self.assertEqual([row["owner"] for row in requests], ["home.orders"])
            self.assertEqual(requests[0]["recipe"]["consumer"], "home.submit_orders")
            choose.assert_called_once()
            HomeDailyTask._crafts(task, configured, self.db, {self.item}, time.time())
        requests = self.db.read()["requests"]
        self.assertEqual(len(requests), 2)
        crafted = requests[-1]
        self.assertEqual(crafted["item"], item)
        self.assertEqual(crafted["quantity"], 2)
        self.assertEqual(crafted["sale"], "increased")
        self.assertEqual(crafted["owner"], f"home.daily/{item}")

    def test_home_daily_prepare_claims_buys_and_adjusts(self):
        configured = HomeSettings.read(
            {
                **HOME_DEFAULTS,
                "自动买种子": True,
                "金麦种子": 50,
                "调整耕作小屋": True,
                "产物比例": {"金麦": 2},
            }
        )
        task = Mock(tr=lambda s: s, info={}, log_info=Mock(), info_set=Mock())
        with (
            patch.object(home_daily_task, "claim_home") as claim,
            patch.object(home_daily_task, "SeedShop") as shop,
            patch.object(home_daily_task, "FarmHut") as hut,
        ):
            self.assertTrue(HomeDailyTask.prepare(task, settings=configured))
        claim.assert_called_once_with(task)
        shop.return_value.buy.assert_called_once_with(configured.limits)
        hut.return_value.adjust_daily.assert_called_once_with(configured.ratios)

    def test_market_daily_claim_and_sale_window(self):
        market_file = self.root / "market.json"
        with (
            patch.object(market, "HOME_MARKET_FILE", market_file),
            patch.object(market, "HOME_SALE_PENDING_FILE", self.root / "pending.json"),
            patch.object(market, "market_day", return_value="2026-12-31"),
        ):
            self.assertTrue(market.claim_daily_sale("", "2026-12-31"))
            self.assertFalse(market.claim_daily_sale("", "2026-12-31"))
            data = json.loads(market_file.read_text(encoding="utf-8"))
            self.assertEqual(data["timed_sales"], [""])
            window = market.SaleWindow("", (9001401,), "increased", 30)
            from datetime import datetime, timedelta, timezone

            local_noon = datetime(2026, 12, 31, 12, 0, tzinfo=timezone(timedelta(hours=8)))
            self.assertFalse(window.claim(local_noon.timestamp()))

    def test_production_job_uses_sale_plan_and_window(self):
        configured = HomeSettings.read(
            {
                **HOME_DEFAULTS,
                "制作": True,
                "出售": True,
                "仅涨价时出售": True,
                "定时收菜出售": True,
                "提前出售分钟数": 30,
                "制作清单": [{"item": -18202002, "reserve": 0}],
                "出售清单": [{"item": 9001401}, {"item": 9001402}],
            }
        )
        task = Mock(tr=lambda s: s, current_account_id="")
        with patch("garden_pilot.ap.engine.tasks.home_production.HomeSales") as sales:
            sales.return_value.account.return_value = ""
            job = ProductionJob.from_settings(task, self.db, configured, close_game_after=None)
        self.assertEqual(job.sale_plan, {9001401: "increased", 9001402: "increased"})
        self.assertIsNotNone(job.sale_window)
        self.assertEqual(job.sale_window.items, (9001401, 9001402))
        self.assertEqual(job.sale_window.minutes_before_reset, 30)
        self.assertIsNone(HomeProductionTask.close_game_after({}))
        self.assertIsNone(HomeProductionTask.close_game_after({"等待回访时关闭游戏": True}))

    def test_home_production_starts_once_without_waiting(self):
        from garden_pilot.ap.engine.tasks.onetime import home_inventory_task

        # 「只做不领」不再调用等待回访的循环。
        self.assertFalse(hasattr(home_inventory_task, "run_production"))

        class FakeProduction(HomeProductionTask):
            def __init__(self, job):
                self.job = job
                self.info = {}
                self.logs = []
                self.completed_runs = 0
                self.requested_terminal = None
                self._logged_in = True

            def tr(self, text):
                return text

            def info_set(self, key, value):
                self.info[key] = value

            def log_info(self, message):
                self.logs.append(message)

            def log_warning(self, message):
                self.logs.append(message)

            def ensure_main(self):
                return None

            def prepare(self, *, terminal=None, scanned=None):
                return self.job

        wake = time.time() + 1800
        job = Mock()
        job.advance.return_value = ("waiting", wake)
        task = FakeProduction(job)
        self.assertTrue(HomeProductionTask.run(task))
        job.advance.assert_called_once_with(task, include_equipment=True)
        self.assertIn("已开工", task.info["制作出售结算"])
        self.assertIn("不等待领取", task.info["制作出售结算"])
        self.assertEqual(task.completed_runs, 1)
        self.assertFalse(task._logged_in)
        # 没有待办时直接完成。
        idle = FakeProduction(None)
        self.assertTrue(HomeProductionTask.run(idle))
        self.assertEqual(idle.info["制作出售结算"], "无终端待办")
        # 阻塞时报错，不标完成。
        blocked_job = Mock()
        blocked_job.advance.return_value = ("blocked", ("materials", "材料不足"))
        blocked = FakeProduction(blocked_job)
        with self.assertRaises(RuntimeError):
            HomeProductionTask.run(blocked)
        self.assertEqual(blocked.completed_runs, 0)
        self.assertNotIn("制作出售结算", blocked.info)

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
        from garden_pilot.ap.engine.interaction.mouse import InputFocusError
        device = self.task.executor.interaction
        self.task.normalize_pos.side_effect = lambda point: point
        self.task.sleep.side_effect = lambda _: setattr(self.task.executor, "interaction", Mock())
        with self.assertRaises(InputFocusError):
            RuntimeMixin.long_press_drag(self.task, (0.2, 0.5), (0.3, 0.5))
        device.mouse_up.assert_called_once_with(key="left")
        self.task.smooth_drag.assert_not_called()

    def test_options_round_trip_and_seed_limits(self):
        path = self.root / "settings.json"
        values = settings.ApSettings(
            home_adjust_farm=True,
            home_auto_buy_seeds=True,
            home_seed_limits={"金麦种子": 35, "红茄种子": 12},
            home_crop_ratios={"金麦": 2},
            home_orders=True,
            order_submit_normal=True,
            order_refresh_insufficient=True,
            home_craft=True,
            home_craft_items={"-18202002": 2},
            home_sell=True,
            home_sale_items=["9001401", "9001402"],
            home_sell_lead_minutes=20,
        )
        settings.save_settings(values, path)
        loaded = settings.load_settings(path, strict=True)
        cfg = runtime.task_configs(loaded)
        home = cfg["HomeDailyTask"]
        self.assertEqual(home["金麦种子"], 35)
        self.assertEqual(home["红茄种子"], 12)
        self.assertEqual(home["云棉种子"], 0)
        self.assertTrue(home["自动买种子"])
        self.assertEqual(home["制作清单"], [{"item": -18202002, "reserve": 2}])
        self.assertEqual(home["出售清单"], [{"item": 9001401}, {"item": 9001402}])
        self.assertEqual(loaded.home_crop_ratios["金麦"], 2)
        self.assertEqual(loaded.home_crop_ratios["派派"], 0)
        parsed = HomeSettings.read(home)
        self.assertEqual(parsed.ratios, {SeedKind.WHEAT: 2})
        self.assertEqual(parsed.crafts, ((-18202002, 2),))
        self.assertEqual(parsed.sale_plan, {9001401: "increased", 9001402: "increased"})
        self.assertEqual(parsed.minutes_before_reset, 20)
        raw = json.loads(path.read_text("utf-8-sig"))
        raw["home_crop_ratios"]["金麦"] = True
        path.write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(SettingsError):
            settings.load_settings(path, strict=True)
        self.assertFalse(settings.load_settings(path).home_adjust_farm)

    def test_seed_shop_limit_checks_bag_and_hut(self):
        wheat = SeedKind.WHEAT.value
        task = Mock(tr=lambda s: s)
        shop = seed_shop.SeedShop(task)
        with (
            patch.object(seed_shop, "FarmHut") as hut,
            patch.object(seed_shop, "HomeInventory") as inventory,
            patch.object(seed_shop, "page_main", object()),
            patch.object(seed_shop.SeedShop, "_purchase") as purchase,
        ):
            task.ui_ensure.return_value = True
            hut.return_value.read_slots.return_value = (SeedStack(wheat, 5),)
            inventory.return_value.scan.return_value = {wheat: 10}
            shop.buy({"金麦种子": 15})
            purchase.assert_not_called()
            shop.buy({"金麦种子": 16})
            purchase.assert_called_once_with(["金麦种子"])
            purchase.reset_mock()
            shop.buy({"金麦种子": 0})
            purchase.assert_not_called()
            self.assertEqual(inventory.return_value.scan.call_args.args[0], [wheat])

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
            self.assertEqual([page.tabs.tabText(i).replace(" ✓", "") for i in range(5)], [
                "1  买种子", "2  调整耕作小屋", "3  家园订单", "4  制作", "5  出售",
            ])
            self.assertEqual(page.tabs.tabText(1).replace("2  调整耕作小屋", "").strip(), "✓")
            self.assertEqual(page.crop_ratios["金麦"].value(), 2)
            self.assertEqual(page.crop_ratios["派派"].value(), 0)
            page.reset_ratios_button.click()
            app.processEvents()
        self.assertEqual(
            {name: field.value() for name, field in page.crop_ratios.items() if field.value()},
            {k: v for k, v in settings.DEFAULT_HOME_CROP_RATIOS.items() if v},
        )
        self.assertEqual(saved[-1].home_crop_ratios, settings.DEFAULT_HOME_CROP_RATIOS)
        self.assertEqual(settings.load_settings(path).home_crop_ratios, settings.DEFAULT_HOME_CROP_RATIOS)
