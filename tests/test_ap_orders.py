"""蓝原订单看板（ok-ap v0.12.5 版）离线回放，不发送真实输入。"""

from types import SimpleNamespace
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.ap import engine_config
from tests.vision_fixtures import load_frame

engine_config.prepare_paths()
from garden_pilot.ap.engine.core.base_mixin.framework_override_mixin import FrameworkOverrideMixin
from garden_pilot.ap.engine.home.orders import board
from garden_pilot.ap.engine.home.planner import Order
from garden_pilot.ap.engine.home.reading import HomeReadError, ratio, zero_owned_totals
from garden_pilot.ap.engine.image.home_order_board import Card, OrderMatchError


def _frame() -> np.ndarray:
    return np.zeros((1080, 1920, 3), np.uint8)


class OrderBoardTests(unittest.TestCase):
    def setUp(self):
        self.task = Mock(tr=lambda s: s)
        self.frame = _frame()
        self.task.loop.side_effect = lambda *a, **kw: iter([self.frame] * 6)
        self.task.active_time.return_value = 0.0
        self.task._ui_page_appear_in_frame.return_value = True

    def test_report_shortage_and_submit_text(self):
        from garden_pilot.ocr import TextRecognizer

        ocr = TextRecognizer()
        self.task.executor.ocr_lib.return_value = ocr._ocr
        ui = board.OrderBoard(self.task)
        frame = load_frame("ap_orders")
        cards = [Card(1095, y, 1, False) for y in (100, 594, 594, 100)]
        self.assertEqual(ui._buttons(frame, cards), ["材料不足", "提交订单", "提交订单", "材料不足"])

    def test_read_strip_requires_single_label(self):
        ui = board.OrderBoard(self.task)
        with patch.object(board, "recognize", return_value=["3/6"]):
            self.assertEqual(ui._read_strip(self.frame[:10, :10]), "3/6")
        with patch.object(board, "recognize", return_value=[]):
            self.assertEqual(ui._read_strip(self.frame[:10, :10]), "")
        with patch.object(board, "recognize", return_value=["a", "b"]):
            self.assertEqual(ui._read_strip(self.frame[:10, :10]), "")

    def test_count_and_refresh_count(self):
        ui = board.OrderBoard(self.task)
        with patch.object(ui, "_read_strip", return_value="3/6"):
            self.assertEqual(ui._count(self.frame), 3)
        with patch.object(ui, "_read_strip", return_value="0/15"):
            self.assertEqual(ui._count(self.frame), 0)
        with patch.object(ui, "_read_strip", return_value="20/6"):
            self.assertIsNone(ui._count(self.frame))
        with patch.object(ui, "_read_strip", return_value="16/16"):
            self.assertIsNone(ui._count(self.frame))
        # 识别不到主数字时回退标题 OCR 并拼接文字。
        boxes = [
            NS(name="3", center=lambda: (1, 0)),
            NS(name="/", center=lambda: (2, 0)),
            NS(name="6", center=lambda: (3, 0)),
        ]
        with patch.object(ui, "_read_strip", return_value=""), patch.object(
            self.task, "ocr", return_value=boxes, create=True
        ):
            self.assertEqual(ui._count(self.frame), 3)
        with patch.object(ui, "_read_strip", return_value="6"):
            self.assertEqual(ui._refresh_count(self.frame), 6)
        with patch.object(ui, "_read_strip", side_effect=["", "总刷新次数:5"]):
            self.assertEqual(ui._refresh_count(self.frame), 5)
        with patch.object(ui, "_read_strip", return_value="总刷新次数"):
            self.assertIsNone(ui._refresh_count(self.frame))

    def test_read_order_validates_ready_and_totals(self):
        card = Mock(tier=2, ready=False)
        card.match_order.return_value = Order(1200019, 15)
        self.assertEqual(board.OrderBoard._read_order(self.frame, card, "0/15"), Order(1200019, 15))
        card.match_order.assert_called_once_with(self.frame, (15,))
        card.match_order.reset_mock()
        # 数量显示可提交但图标判定未就绪，或反过来，都视为读不清。
        with self.assertRaises(OrderMatchError):
            board.OrderBoard._read_order(self.frame, card, "15/15")
        card.match_order.reset_mock()
        card.ready = True
        board.OrderBoard._read_order(self.frame, card, "15/15")
        card.match_order.assert_called_once_with(self.frame, (15,))
        with self.assertRaises(OrderMatchError):
            board.OrderBoard._read_order(self.frame, card, "10/15")
        with self.assertRaises(OrderMatchError):
            board.OrderBoard._read_order(self.frame, card, "abc")
        self.assertIn(15, zero_owned_totals("015"))
        self.assertEqual(ratio("0/15"), ("0", 15))

    def test_orders_reads_tier_two_plus_and_skips_unreadable(self):
        ui = board.OrderBoard(self.task)
        ok_card = SimpleNamespace(tier=2, quantity=lambda frame: frame[:29, :120])
        bad_card = SimpleNamespace(tier=3, quantity=lambda frame: frame[:29, 120:240])
        card1 = Card(793, 310, 2, False)
        card2 = Card(1095, 310, 3, False)
        item = Order(1200019, 15)
        with patch.object(board, "recognize", return_value=["0/15", "bad"]) as recognize, patch.object(
            board.OrderBoard, "_read_order", side_effect=[item, OrderMatchError("unreadable")]
        ):
            cards = [Card(500, 310, 1, False), card1, card2]
            self.assertEqual(list(ui._orders(self.frame, cards)), [item])
        self.assertEqual(len(recognize.call_args.args[1]), 2)

    def test_misaligned_batch_falls_back_to_single_strips(self):
        ui = board.OrderBoard(self.task)
        card = Card(1095, 310, 3, False)
        item = Order(1200019, 15)
        with patch.object(ui, "_read_strip", return_value="0/15") as strip, patch.object(
            board, "recognize", return_value=[]
        ), patch.object(board.OrderBoard, "_read_order", return_value=item):
            self.assertEqual(list(ui._orders(self.frame, [card])), [item])
        strip.assert_called_once()

    def test_submit_confirms_decrement_without_reclick(self):
        ready = Card(793, 323, 1, True)
        task = Mock(tr=lambda s: s)
        task.loop.side_effect = lambda *a, **kw: iter([self.frame] * 3)
        task.active_time.return_value = 10.0
        task._ui_page_appear_in_frame.return_value = True
        ui = board.OrderBoard(task)
        with patch.object(board, "board_row", return_value=[ready]):
            ui._count = Mock(side_effect=[3, 3, 3])
            with self.assertRaises(HomeReadError):
                ui._submit(ready, 3, None)
            self.assertEqual(task.click.call_count, 1)
            task.click.assert_called_with(*ready.button)
            ui._count = Mock(side_effect=[3, 2])
            self.assertEqual(ui._submit(ready, 3, None), (True, None))
            self.assertEqual(task.click.call_count, 2)

    def test_submit_returns_false_when_card_not_ready(self):
        card = Card(793, 323, 1, False)
        ui = board.OrderBoard(self.task)
        ui._count = Mock(return_value=3)
        with patch.object(board, "board_row", return_value=[card]):
            self.assertEqual(ui._submit(card, 3, None), (False, None))
        self.task.click.assert_not_called()

    def test_refresh_until_ready_clicks_once_and_waits_for_ready(self):
        clock = [0.0]

        class Loop:
            def __init__(self, seq):
                self.seq = list(seq)

            def __iter__(self):
                return self

            def __next__(self):
                if not self.seq:
                    raise StopIteration
                value = self.seq.pop(0)
                clock[0] += 0.25
                return value

        frames = [self.frame] * 6
        task = Mock(tr=lambda s: s)
        task.loop.side_effect = lambda *a, **kw: Loop(frames)
        task.active_time.side_effect = lambda: clock[0]
        task._ui_page_appear_in_frame.return_value = True
        state = {"left": 3, "ready": False}

        class FakeCard:
            x, y, tier = 793, 323, 1
            refresh_button = (889 / 1920, 221 / 1080)

            def materials(self, frame):
                return np.zeros((88, 198, 3), np.uint8)

            def can_refresh(self, frame):
                return True

        class Target(FakeCard):
            @property
            def ready(self):
                return state["ready"]

        card = FakeCard()
        task.card = card
        ui = board.OrderBoard(task)
        lefts = iter([3, 3, 3, 2, 2, 2])

        def count(frame):
            return 3

        def refresh_count(frame):
            value = next(lefts)
            state["left"] = value
            if value == 2:
                state["ready"] = True
            return value

        with (
            patch.object(board, "reference_frame", side_effect=lambda f: f),
            patch.object(board, "board_row", return_value=[Target()]),
        ):
            ui._count = Mock(side_effect=count)
            ui._refresh_count = Mock(side_effect=refresh_count)
            self.assertTrue(ui._refresh_until_ready(card, 3))
        task.click.assert_called_once_with(*card.refresh_button)

    def test_scan_ordinary_refreshes_before_submit(self):
        ready = Card(793, 323, 1, True)
        ui = board.OrderBoard(self.task)
        ui._read_count = Mock(return_value=1)
        ui._row = Mock(return_value=(self.frame, [ready]))
        ui._refresh_until_ready = Mock(return_value=False)
        ui._submit = Mock(return_value=(False, None))
        result = ui.scan(ordinary=True, refresh_ordinary=True)
        ui._refresh_until_ready.assert_called_once_with(ready, 1)
        ui._submit.assert_not_called()
        self.assertEqual(result.submitted, 0)
        ui._refresh_until_ready = Mock(return_value=True)
        ui._submit = Mock(return_value=(True, None))
        seen = []
        result = ui.scan(ordinary=True, refresh_ordinary=True, on_submit=seen.append)
        self.assertEqual(result.submitted, 1)
        self.assertEqual(seen, [1])

    def test_scan_planned_only_delivers_matching_orders(self):
        order = Order(1200019, 15)
        card = Card(793, 323, 2, True)
        ui = board.OrderBoard(self.task)
        ui._read_count = Mock(return_value=1)
        ui._row = Mock(return_value=(self.frame, [card]))
        ui._submit = Mock(return_value=(True, order))
        seen = []
        result = ui.scan(planned=[order], on_delivery=seen.append)
        self.assertEqual(seen, [order])
        self.assertEqual(result.submitted, 1)
        # 已交完的计划再次扫描直接返回。
        ui._row.reset_mock()
        self.assertEqual(ui.scan(planned=[]).submitted, 0)
        ui._row.assert_not_called()

    def test_consume_home_orders_confirms_by_decrement(self):
        order = Order(1200019, 15)
        confirmed = []

        def fake_scan(self, *, planned=None, on_delivery=None, **kwargs):
            self.submission_started = False
            on_delivery(planned[0])
            return board.BoardScan([], 1)

        task = Mock(tr=lambda s: s)
        task.config = {}
        with patch.object(board.OrderBoard, "scan", fake_scan):
            board.consume_home_orders(task, {7: (order.item, order.quantity)}, confirmed.append)
        self.assertEqual(confirmed, [[7]])
        task.info_set.assert_called_with("已提交订单", 1)

    def test_preview_never_submits(self):
        ui = board.OrderBoard(self.task)
        ui._scroll_to_top = Mock()
        ui._read_count = Mock(return_value=2)
        ui._row = Mock(return_value=(self.frame, [Card(793, 323, 1, False), Card(1095, 323, 2, True)]))
        ui._buttons = Mock(return_value=["材料不足", "提交订单"])
        ui._submit = Mock(side_effect=AssertionError("只读扫描不能提交"))
        total, rows = ui.preview()
        self.assertEqual(total, 2)
        self.assertEqual([row["button"] for row in rows], ["材料不足", "提交订单"])
        self.assertEqual([row["ready"] for row in rows], [False, True])
        ui._submit.assert_not_called()
        self.assertFalse(ui.submission_started)
