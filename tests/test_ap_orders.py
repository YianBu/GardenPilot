"""蓝原看板回放，不发送真实输入。"""

from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from garden_pilot.ap import engine_config

engine_config.prepare_paths()
from ap_engine.home.orders import board
from ap_engine.home.planner import Order
from ap_engine.home.reading import HomeReadError
from ap_engine.image.home_order_board import Card
from ap_engine.tasks.onetime import home_order_task as orders


class OrderFlow(unittest.TestCase):
    def setUp(self):
        self.task = Mock(config={"提交普通订单": True, "自动开始制作并提交": True}, tr=lambda s: s)
        self.state = NS(stock={}, running=False, pending=[], rules={}, delivery_orders=[], updated=False)
        self.store = Mock()
        self.store.read.return_value = self.state
        self.frame = np.zeros((1080, 1920, 3), np.uint8)

    def test_report_shortage_and_submit_text(self):
        path = Path(__file__).resolve().parents[1] / "logs/reports/20261225-071835-ad8a86-run/frames/frame_021_072342.jpg"
        if not path.is_file():
            self.skipTest("本机未保留订单报告帧")
        from garden_pilot.ocr import TextRecognizer
        ocr = TextRecognizer()
        self.task.executor.ocr_lib.return_value = ocr._ocr
        ui = board.OrderBoard(self.task)
        frame = cv2.imread(str(path))
        self.assertEqual(ui._refresh_left(frame), 6)
        self.assertTrue(ui._ordinary_shortage(frame, Card(1095, 100, 1, False)))
        self.assertTrue(ui._read_button(frame, Card(1095, 594, 1, False)).ready)

    def test_ordinary_only_refresh_then_submit_new_card(self):
        self._refresh_then_submit("")

    def test_named_fireworks_without_material_ocr(self):
        self._refresh_then_submit("烟 花工坊 大采购")
        self.assertTrue(any("烟花工坊大采购" in c.args[0] for c in self.task.log_info.call_args_list))

    def _refresh_then_submit(self, title):
        card = Card(1095, 310, 1, False)
        ui = board.OrderBoard(self.task)
        ui._row = Mock(return_value=(self.frame, [card]))
        self.task.loop.side_effect = lambda *a, **kw: iter([self.frame]*3)
        self.task._ui_page_appear_in_frame.return_value = True

        def recognize(task, crops):
            if not crops:
                return []
            h, w = crops[0].shape[:2]
            clicks = task.click.call_count
            if h == 47:
                return [title if not clicks else "其他订单"]
            if h == 45:
                return ["提交订单" if clicks else "材料不足"]
            if h == 39 and w == 37:
                return [str(6-clicks), ""]
            if h == 39:
                self.assertFalse(title)
                return ["0/25", "0/83"]
            if h == 29:
                return ["0/15" if clicks == 2 else "1/15"]
            return [""]

        with (patch.object(orders, "OrderBoard", return_value=ui),
              patch.object(orders, "TerminalRunner") as runner,
              patch.object(orders, "claim_home"),
              patch.object(board, "recognize", side_effect=recognize),
              patch.object(board, "board_row", return_value=[card]),
              patch("garden_pilot.action_log.DailyActions") as records):
            self.assertTrue(orders._process_orders(self.task, self.store, self.state))
            self.assertEqual([c.args for c in self.task.click.call_args_list], [card.refresh_button, card.button])
            records.return_value.finish.assert_called_once_with(["1"], 0)
            runner.return_value.advance.assert_not_called()
            self.task.info_set.assert_any_call("已提交订单", 1)

    def test_special_title_does_not_override_ready_or_partial_match(self):
        ui = board.OrderBoard(self.task)
        card = Card(1095, 310, 1, False)
        with patch.object(board, "recognize", return_value=["烟花工坊"]):
            self.assertEqual(ui._special_name(self.frame, card), "")
        ui._read_count = Mock(return_value=1)
        ui._row = Mock(return_value=(self.frame, [card]))
        ui._special_name = Mock(return_value="烟花工坊大采购")
        ui._button_text = Mock(return_value="提交订单")
        self.assertEqual(ui.refresh_infeasible({}), 0)
        self.task.click.assert_not_called()

    def test_craft_one_wave_no_wait_or_return_visit(self):
        with (patch.object(orders, "OrderBoard") as ui, patch.object(orders, "TerminalRunner") as runner,
              patch.object(orders, "claim_home") as claim):
            ui.return_value.scan.return_value = board.BoardScan([Order(1200019, 60)], 2, 1)
            ui.return_value.refresh_infeasible.return_value = 0
            runner.return_value.fulfil_orders.return_value = 1
            runner.return_value.advance.return_value = NS(blocked=False)
            self.assertTrue(orders._process_orders(self.task, self.store, self.state))
            claim.assert_called_once()
            self.assertTrue(runner.return_value.advance.call_args.kwargs["should_yield"]())
            runner.return_value.run.assert_not_called()
            ui.return_value.scan.assert_called_once()

    def test_exhausted_or_unconfirmed_refresh_never_repeats(self):
        ui = board.OrderBoard(self.task)
        ui._read_count = Mock(return_value=1)
        ui._row = Mock(return_value=(self.frame, [Card(1095, 310, 1, False)]))
        ui._special_name = Mock(return_value="")
        ui._identify_card = Mock(return_value=None)
        ui._ordinary_shortage = Mock(return_value=True)
        ui._refresh_left = Mock(return_value=0)
        self.assertEqual(ui.refresh_infeasible({}), 0)
        self.task.click.assert_not_called()
        ui._refresh_left.return_value = 2
        self.task.loop.return_value = [self.frame]*3
        with self.assertRaises(HomeReadError):
            ui.refresh_infeasible({})
        self.task.click.assert_called_once()
