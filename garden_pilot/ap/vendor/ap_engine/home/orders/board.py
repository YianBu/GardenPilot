"""Read each board row once. Submitted cards leave holes until the board is reopened."""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

import cv2

from ap_engine.data.home_orders import ITEM_RECIPES, ORDER_DEMANDS, ORDINARY_PAIRS, SPECIAL_ORDER_NAMES
from ap_engine.data.page import page_home, page_home_order
from ap_engine.home.planner import Order, plan_items
from ap_engine.home.reading import HomeReadError, clean, ratio_candidates, recognize, zero_owned_totals
from ap_engine.image.home_items import reference_frame
from ap_engine.image.home_order_board import OrderMatchError, board_row
from ap_engine.interaction.cloud_game import cloud_scroll_budget


@dataclass(slots=True)
class BoardScan:
    orders: list[Order]
    submitted: int
    remaining: int = 0
    skipped: int = 0


class OrderBoard:
    def __init__(self, task):
        self.task = task
        self.ordinary = True
        self.skipped = 0
        self.submission_started = False

    def _count(self, frame):
        (text,) = recognize(self.task, [frame[95:124, 1256:1330]])
        if not re.fullmatch(r"\d+/\d+", text):
            # Long translations can shift the counter relative to the centered title.
            words = self.task.ocr(0.55, 0.08, 0.76, 0.126, frame=frame, threshold=0.55)
            text = clean("".join(b.name for b in sorted(words, key=lambda b: b.center()[0])))
        if (match := re.search(r"(\d+)/(\d+)", text)) and 0 <= int(match[1]) <= int(match[2]) <= 15:
            return int(match[1])
        return None

    def _read_count(self):
        for frame in self.task.loop(6, raise_if_time_out=False):
            if (
                frame is not None
                and self.task._ui_page_appear_in_frame(page_home_order, frame)
                and (count := self._count(reference_frame(frame))) is not None
            ):
                return count
        raise HomeReadError("Could not read order count")

    def _submit(self, card, remaining, pending):
        """同一行可能共享材料。每次交单都在新帧核对数量、原卡和预留。"""
        # 预留交付由整批的账本回执核对。普通订单按卡片核对。
        ctx = vars(self.task).get("queue_context") if pending is None else None
        from garden_pilot.action_log import DailyActions

        records = DailyActions("ap_orders", getattr(self.task, "current_account_id", None))
        key = str(remaining)
        submitted = False
        order = None
        for current in self.task.loop(8, raise_if_time_out=False):
            if current is None:
                continue
            if not self.task._ui_page_appear_in_frame(page_home_order, current):
                continue
            frame = reference_frame(current)
            count = self._count(frame)
            if submitted and count == remaining - 1:
                records.finish([key], count)
                if ctx:
                    ctx.pending_review = ""
                return True, order, []
            if count is None:
                continue
            if count != remaining:
                raise HomeReadError("Order count changed unexpectedly")
            if submitted:
                continue
            visible = board_row(frame)
            target = next(
                (c for c in visible if c.x == card.x and abs(c.y - card.y) <= 3 and c.tier == card.tier), None
            )
            if target is not None and pending is None:
                target = self._read_button(frame, target)
            if target is None or not target.ready:
                updated = list(self._orders(frame, [target])) if target and pending is None else []
                return False, None, updated
            if pending is not None:
                (label,) = recognize(self.task, [target.quantity(frame)])
                fresh = self._match_label(frame, target, label, ready=True)
                if fresh is None:
                    return False, None, []
                if fresh not in pending:
                    return False, None, []
                order = fresh
            # 剩余订单数未变时，即便原位滑入另一张卡片，也不能重发。
            records.begin({key: {"remaining": remaining, "tier": str(target.tier), "order": str(order)}})
            self.submission_started = True
            submitted = True
            if ctx:
                ctx.pending_review = self.task.tr("订单未全部确认交付，请核对看板和终端预留。")
            self.task.click(*target.button)
            self.task.sleep(0.8)
        raise HomeReadError(f"Could not confirm order count (expected {remaining - 1})")

    def _row(self, row, size, previous_y=None):
        previous = None
        timeout = 5 + cloud_scroll_budget(self.task, 15, 3)
        next_scroll = 0.0
        for frame in self.task.loop(timeout, raise_if_time_out=False):
            if frame is None or not self.task._ui_page_appear_in_frame(page_home_order, frame):
                previous = None
                continue
            image = reference_frame(frame)
            cards = board_row(image)
            if previous_y is not None and (
                not cards or abs(cards[0].y - previous_y) <= 3
            ):
                # Same row still on top (not all cards submitted) or the previous
                # row became empty holes after submitting its last card: scroll
                # down so the next row moves into the detection band.
                if self.task.active_time() >= next_scroll:
                    self.task.scroll_relative(0.665, 0.5, -15, after_sleep=0.45)
                    next_scroll = self.task.active_time() + 0.8
                previous = None
                continue
            # A partial scroll can still show four badges. Check the row's final position
            # and wait for the animation to stop before reading its quantity strips.
            if (
                len(cards) == size
                and len({c.x for c in cards}) == size
                and all(268 <= c.y <= 346 or (row and 565 <= c.y <= 622) for c in cards)
                and (previous_y is None or abs(cards[0].y - previous_y) > 3)
            ):
                sample = image[180:900:8, 635:1840:8]
                if previous is not None and cv2.absdiff(sample, previous).mean() < 1.2:
                    return image, cards
                previous = sample.copy()
            self.task.sleep(0.04)
        raise HomeReadError(f"Could not verify order row {row + 1} ({size} cards)")

    def _orders(self, frame, cards):
        targets = []
        for card in cards:
            if card.ready or (card.tier == 1 and not self.ordinary):
                continue
            if self._special_name(frame, card):
                continue
            if card.tier > 1:
                targets.append(card)
            else:
                order = self._identify_card(frame, card)
                if order and order.item in ITEM_RECIPES:
                    yield order
        labels = recognize(self.task, [card.quantity(frame) for card in targets])
        if len(labels) != len(targets):
            labels = [recognize(self.task, [card.quantity(frame)])[0] for card in targets]
        for card, text in zip(targets, labels, strict=True):
            order = self._match_label(frame, card, text, ready=False)
            if order is not None:
                yield order
                continue
            self.skipped += 1
            self.task.log_info(f"未读清 {card.tier} 级订单 {card.x}, {card.y}，保留并继续检查其他订单")

    @staticmethod
    def _match_label(frame, card, text, *, ready=None):
        # Keep all plausible totals for a single icon comparison. A delivery
        # requires an explicit quantity separator and sufficient owned stock.
        if ready and "/" not in clean(text):
            return None
        totals = set(zero_owned_totals(text)) if not ready else set()
        for current, total in ratio_candidates(text):
            if current.isdecimal() and (ready is None or (int(current) >= total) == ready):
                totals.add(total)
        if totals:
            try:
                return card.match_order(frame, tuple(sorted(totals)))
            except OrderMatchError:
                pass
        return None

    def _identify_card(self, frame, card):
        (text,) = recognize(self.task, [card.quantity(frame)])
        return self._match_label(frame, card, text)

    def _scroll_to_top(self):
        for _ in range(4):
            self.task.scroll_relative(0.665, 0.5, 15, after_sleep=0.2)

    def _special_name(self, frame, card):
        x, y = card.x, card.y
        (name,) = recognize(self.task, [frame[y+14:y+61, x-136:x+136]])
        name = clean(name)
        return name if name in SPECIAL_ORDER_NAMES else ""

    def _button_text(self, frame, card):
        x, y = card.x, card.y
        (text,) = recognize(self.task, [frame[y+241:y+286, x-75:x+75]])
        return clean(text)

    def _read_button(self, frame, card):
        # 普通订单允许用文字补判。点击前 _submit 会在新帧上重读同一位置。
        if self.ordinary and card.tier == 1 and not card.ready:
            if self._button_text(frame, card) == "提交订单":
                return replace(card, ready=True)
        return card

    def _ordinary_shortage(self, frame, card):
        """普通单双材料或图标无法识别时，只刷新文字确认缺料且没有可用配方的卡。"""
        if self._button_text(frame, card) != "材料不足":
            return False
        if self._ordinary_pair(frame, card):
            return True
        (text,) = recognize(self.task, [card.quantity(frame)])
        for current, total in ratio_candidates(text):
            if current.isdecimal() and int(current) < total:
                items = ORDER_DEMANDS.get((card.tier, total))
                return bool(items and items.isdisjoint(ITEM_RECIPES))
        return False

    def _ordinary_pair(self, frame, card):
        x, y = card.x, card.y
        labels = recognize(self.task, [frame[y+158:y+197, x+i-49:x+i+49] for i in (-52, 52)])
        totals = []
        shortage = False
        for label in labels:
            pair = next(((int(n), q) for n, q in ratio_candidates(label) if n.isdecimal()), None)
            if not pair:
                return False
            totals.append(pair[1])
            shortage |= pair[0] < pair[1]
        return shortage and tuple(totals) in ORDINARY_PAIRS

    def _refresh_left(self, image):
        number, label = recognize(self.task, [image[1000:1039, 1830:1867], image[999:1040, 1720:1867]])
        for value in (label, number):
            match = re.fullmatch(r"(?:总刷新次数:?)?([0-9])", clean(value))
            if match:
                return int(match[1])
        return None

    def preview(self):
        """只读扫描订单板：逐行读取卡片与按钮文字，不提交、不刷新、不写账本。"""
        self.submission_started = False
        if not self.task.ui_ensure(page_home_order):
            raise HomeReadError("Could not open the order board")
        self._scroll_to_top()
        initial = self._read_count()
        rows = []
        previous_y = None
        for offset in range(0, initial, 4):
            image, cards = self._row(offset // 4, min(4, initial - offset), previous_y)
            previous_y = cards[0].y
            for card in cards:
                rows.append(
                    {
                        "tier": int(getattr(card, "tier", 0) or 0),
                        "ready": bool(getattr(card, "ready", False)),
                        "button": self._button_text(image, card),
                    }
                )
        return initial, rows

    def refresh_infeasible(
        self, stock, *, kiln=False, buildings=None, skip=(), max_count=6
    ):
        """Reroll cards that can never be fulfilled from current stock/crafting."""
        skip = set(skip)
        if max_count <= 0:
            return 0
        # 交单后的空位只有离开再打开才会重新排列。
        if not self.task.ui_ensure(page_home) or not self.task.ui_ensure(page_home_order):
            raise HomeReadError("Could not reopen the order board")
        self._scroll_to_top()
        initial = self._read_count()
        previous_y = None
        for offset in range(0, initial, 4):
            size = min(4, initial - offset)
            image, cards = self._row(offset // 4, size, previous_y)
            previous_y = cards[0].y
            for card in cards:
                if card.ready:
                    continue
                if card.tier == 1 and not self.ordinary:
                    continue
                name = self._special_name(image, card)
                if name:
                    if self._button_text(image, card) != "材料不足":
                        continue
                    reason = f"特殊订单「{name}」材料不足"
                else:
                    order = self._identify_card(image, card)
                    if order is None:
                        if card.tier != 1 or not self._ordinary_shortage(image, card):
                            continue
                        reason = "普通订单缺少采集材料"
                    elif order in skip or not plan_items(
                        [order], stock, extra=False, kiln=kiln, buildings=buildings
                    ).missing:
                        continue
                    else:
                        reason = f"无法制作 {order}"
                before = self._refresh_left(image)
                if not before:
                    self.task.log_info("刷新次数已用完或未读清，保留剩余订单")
                    return 0
                self.task.log_info(
                    f"{reason}，刷新后重新检查提交按钮，剩余刷新次数 {before}"
                )
                self.task.click(*card.refresh_button, name="home_order_refresh")
                self.task.sleep(1.0)
                for fresh in self.task.loop(4, raise_if_time_out=False):
                    if fresh is not None and self.task._ui_page_appear_in_frame(page_home_order, fresh):
                        if self._refresh_left(reference_frame(fresh)) == before - 1:
                            break
                else:
                    raise HomeReadError("未核实订单刷新次数减少，停止重复点击")
                # 换单可能导致排序变化，重新打开并核对，不能继续使用旧坐标。
                self._scroll_to_top()
                return 1
        return 0

    def scan(
        self,
        *,
        ordinary=False,
        planned: list[Order] | None = None,
        on_delivery: Callable[[Order], None] | None = None,
        on_submit: Callable[[int], None] | None = None,
    ) -> BoardScan:
        """On a return visit, only submit freshly identified cards still in the plan."""
        self.submission_started = False
        self.ordinary = ordinary
        pending = list(planned) if planned is not None else None
        if pending == []:
            return BoardScan([], 0)
        if not self.task.ui_ensure(page_home_order):
            raise HomeReadError("Could not open the order board")
        self.skipped = 0
        self._scroll_to_top()
        initial = remaining = self._read_count()
        orders = []
        previous_y = None
        for offset in range(0, initial, 4):
            image, cards = self._row(offset // 4, min(4, initial - offset), previous_y)
            previous_y = cards[0].y
            if pending is None:
                cards = [self._read_button(image, c) for c in cards]
                orders.extend(self._orders(image, cards))
            for card in cards:
                if not card.ready or (card.tier == 1 and not ordinary):
                    continue
                delivered, order, updated = self._submit(card, remaining, pending)
                orders.extend(updated)
                if not delivered:
                    continue
                remaining -= 1
                if pending is not None and order is not None:
                    pending.remove(order)
                    if on_delivery is not None:
                        on_delivery(order)
                if on_submit is not None:
                    on_submit(initial - remaining)
                if pending == []:
                    return BoardScan([], initial - remaining)

        return BoardScan(orders, initial - remaining, remaining, self.skipped)


def consume_home_orders(task, inputs, confirm):
    """Each observed one-card decrement commits precisely one original ingredient row."""
    cards = {slot: Order(item, count) for slot, (item, count) in inputs.items()}

    def delivered(card):
        slot = next(key for key, value in cards.items() if value == card)
        confirm([slot])
        del cards[slot]
        task.info_set(task.tr("已提交订单"), len(inputs) - len(cards))

    OrderBoard(task).scan(
        ordinary=(task.config or {}).get("提交普通订单") is True,
        planned=list(cards.values()), on_delivery=delivered,
    )
