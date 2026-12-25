"""流程: 进都市闲趣 → 结算昨日派遣 → 按星级从高到低派 3 单。列表可滚动, 行位置现算; 进界面先滚到顶。"""

from __future__ import annotations

import re
import unicodedata
import time

from nte_combat.Labels import Labels
from .core import (
    OrderRow,
    crop_area,
    is_bright,
    is_order_name,
    merge_line_rects,
    pick_row,
    read_rows,
    rect_from_box,
    same_order,
)
from .positions import POS
from .version import BUILD, VERSION

TXT_PASTIME = "都市闲趣"
TXT_DELIVERY = "同城派送"
TXT_ORDER_TITLE = "今日派送"
TXT_MANAGE = "派遣管理"
TXT_SETTLE_ALL = "全部结算"
# 结算时每单弹一次「订单完成」详情, 底部是「确认」按钮, ESC 关不掉。
TXT_ORDER_DONE = "订单完成"
TXT_CONFIRM = "确认"
TXT_TAB_DRIVER = "派遣司机"
TXT_DISPATCH = "派遣"
TXT_IN_TRANSIT = "派遣中"
TXT_DRIVER_LIST = "司机列表"
TXT_ESTIMATE = "本单预估"
# 正则不是全等匹配: 「亲自派送」四个字顶部页签一直挂着, 只有带「需」的提示条才是拦路牌。
TXT_NEED_SELF = re.compile(r"需亲自派送")
TXT_SPECIAL_TAG = re.compile(r"特殊订单")

CLICK_RETRY = 3
# 游戏每天最多派 3 单; 不设星级下限, 每次挑当前星级最高的可派单。
DAILY_LIMIT = 3
# 手里没有这个星级以上的单, 就先用刷新重roll一把(刷新键亮着才有次数)。
REFRESH_MIN_STAR = 4
# 刷新键误判的保险, 一次运行最多点 3 下。
REFRESH_MAX = 3

# dispatch_one 的三种结局: 派成功 / 这单自动化派不了换下一单 / 停手不派了。
DISPATCH_OK = "ok"
DISPATCH_SKIP = "skip"
DISPATCH_STOP = "stop"
DISPATCH_NEED_SELF = "need_self"
DISPATCH_TIMEOUT = "timeout"


def has_weekly_cap(words):
    text = "".join(str(word.name) for word in words)
    return "本周都市活力消耗已达上限" in "".join(unicodedata.normalize("NFKC", text).split())


class CityDeliveryMixin:
    def _cd_check_cap(self):
        from garden_pilot.nte import energy

        try:
            words = self.ocr(box=self.box_of_screen(0.695, 0.54, 0.97, 0.65))
            if words and has_weekly_cap(words):
                day = energy.note_cap()
                self._cd_log(f"{day} 已达本周都市活力消耗上限，今天继续派遣，本周次日起改用排球")
        except (ValueError, OSError) as error:
            self._cd_log(f"记录活力上限失败，继续派遣，后续订单再核对。{error}")

    # ---------------------------------------------------------------- 主流程

    def run_city_delivery(self, daily_limit: int = DAILY_LIMIT) -> bool:
        from garden_pilot.action_log import DailyActions

        self._cd_records = DailyActions("nte_dispatch")
        self._cd_delivered = 0
        self._cd_failed = False
        self._cd_skip: set[str] = set()
        self._cd_scrolled = False
        self._cd_refresh_used = 0
        self._cd_log(f"v{VERSION} ({BUILD})")
        self._cd_log(f"每日派遣上限 {daily_limit} 单")
        self.start_rounds()
        try:
            if not self.enter_city_delivery():
                return False
            self.settle_deliveries()
            if self._cd_failed:
                return False
            # 单次派遣中断后，只认订单列表中同名订单变为占用的回执。
            records = self._cd_records
            for name in list(records.entries):
                if records.pending(name):
                    if not any(row.taken and row.name == name for row in self.read_orders()):
                        return self._cd_fail("cd_pending", f"{name} 上次派遣待核验，未重复派单")
                    records.finish([name], "占用")
            confirmed = sum(row["after"] in ("占用", "派遣中") for row in records.entries.values())
            self._cd_skip.update(records.entries)
            if confirmed >= daily_limit:
                self._cd_log(f"今日已确认派遣 {confirmed} 单")
                return True
            for seq in range(confirmed + 1, daily_limit + 1):
                while True:
                    outcome = self.dispatch_one(seq)
                    if outcome == DISPATCH_OK:
                        break
                    if outcome != DISPATCH_SKIP:
                        self._cd_log(f"派出 {self._cd_delivered} 单")
                        return not self._cd_failed and self._cd_delivered > 0
            self._cd_log(f"派出 {self._cd_delivered} 单")
            return not self._cd_failed and self._cd_delivered > 0
        finally:
            self.leave_delivery_panel()
            self.finish_rounds()

    # ------------------------------------------------------------ 进入界面

    def enter_city_delivery(self) -> bool:
        self.info_set("当前阶段", "打开地图")
        self.ensure_main()
        self.open_map()
        self.sleep(0.8)

        self.info_set("当前阶段", "进入都市闲趣")
        if not self._cd_open_pastime_panel():
            return self._cd_fail("cd_no_pastime_entry", "地图上找不到「都市闲趣」入口")

        if not self._cd_click_delivery_card():
            self.screenshot("cd_no_delivery_card")
            return self._cd_fail("cd_no_delivery_card", "都市闲趣里没找到或打不开「同城派送」")
        self._cd_log("进入同城派送")
        self.scroll_to_top()
        return True

    def _cd_click_delivery_card(self) -> bool:
        """点「同城派送」卡片并确认出现「今日派送」列表；点击被吞/只选中时重试。

        2560x1440 那一局里点卡片右下角的文字只把卡片标成选中态，面板没打开，
        原流程只点一次就干等 15 秒报错。这里改成：先点 OCR 到的文字，没反应就点
        第一张卡片的图区中心，最多 5 次。
        """
        for attempt in range(1, 6):
            if self.ocr(match=TXT_ORDER_TITLE):
                return True
            boxes = self.ocr(match=TXT_DELIVERY)
            if boxes and attempt % 2 == 1:
                self.operate_click(boxes[0], after_sleep=2.0)
            else:
                x0, y0, x1, y1 = POS.panel_card1
                self.operate_click((x0 + x1) / 2, (y0 + y1) / 2, after_sleep=2.0)
            if self.wait_ocr(match=TXT_ORDER_TITLE, time_out=6):
                return True
            self._cd_log(f"点「同城派送」第 {attempt}/5 次未打开今日派送列表")
            self.sleep(0.8)
        return bool(self.ocr(match=TXT_ORDER_TITLE))

    def _cd_pastime_panel_open(self) -> bool:
        """都市闲趣活动列表是否已打开: 标题模板或第一张卡片「同城派送」。"""
        if self.find_one(Labels.volleyball_city_fun_title, threshold=0.7) is not None:
            return True
        return bool(self.ocr(match=TXT_DELIVERY))

    def _cd_click_pastime_entry(self) -> bool:
        icon = self.find_one(
            Labels.map_city_tycoon_activities,
            box=self.box_of_screen(*POS.map_pastime_area),
            threshold=0.7,
        )
        if icon:
            self.operate_click(icon, after_sleep=1.8)
            return True
        # 模板认不到就退回文字定位, 点文字上方的圆形图标。
        texts = self.ocr(box=self.box_of_screen(*POS.map_pastime_area), match=TXT_PASTIME)
        if not texts:
            return False
        center_x, center_y = texts[0].center()
        self.operate_click(center_x, center_y - int(self.height * 0.05), after_sleep=1.8)
        return True

    def _cd_open_pastime_panel(self) -> bool:
        """点地图上的「都市闲趣」入口并确认活动列表出现。

        地图刚打开时第一次点击可能被吞(2026-12-20 就是这样失败的),
        所以点击后必须验证界面, 失败后重新识别入口再点, 最多 5 次。
        """
        for attempt in range(1, 6):
            if self._cd_pastime_panel_open():
                return True
            if not self._cd_click_pastime_entry():
                self._cd_debug("地图上找不到「都市闲趣」入口")
            elif self.wait_until(self._cd_pastime_panel_open, time_out=6.0):
                return True
            self._cd_log(f"点「都市闲趣」入口第 {attempt}/5 次未进入活动列表")
            self.sleep(0.8)
        return self._cd_pastime_panel_open()

    def scroll_to_top(self):
        """列表能滚, 先复位到顶部, 免得顶部几行被切掉读不到。"""
        self.scroll_relative(*POS.list_scroll_point, 6)
        self.sleep(0.7)

    def scroll_down(self):
        self.scroll_relative(*POS.list_scroll_point, -4)
        self.sleep(0.7)

    # ------------------------------------------------------------ 结算昨日

    def settle_deliveries(self) -> bool:
        self.info_set("当前阶段", "结算昨日派遣")
        if not self.wait_click_ocr(
            box=self.box_of_screen(*POS.manage_area), match=TXT_MANAGE, time_out=8, after_sleep=1.8
        ):
            return False
        if not self.wait_ocr(match=TXT_SETTLE_ALL, time_out=10):
            self.close_manage_panel()
            if not self.wait_ocr(match=TXT_ORDER_TITLE, time_out=8):
                return self._cd_fail("cd_manage_stuck", "关掉派遣管理后没回到订单列表")
            return False

        self.wait_click_ocr(
            box=self.box_of_screen(*POS.settle_area), match=TXT_SETTLE_ALL, time_out=8, after_sleep=2.5
        )
        # 结算奖励界面: 每单弹一次「订单完成」详情, 必须点「确认」关掉。
        self._cd_close_order_done()
        if not self._cd_back_to_list():
            return self._cd_fail("cd_settle_stuck", "结算后退不回选单界面")
        self._cd_log("结算")
        self.scroll_to_top()
        return True

    def _cd_close_order_done(self, max_rounds: int = 6):
        """把结算后弹出的「订单完成」详情逐单点「确认」关掉。"""
        for _ in range(max_rounds):
            if not self.ocr(match=TXT_ORDER_DONE):
                return True
            if not self.wait_click_ocr(match=TXT_CONFIRM, time_out=5, after_sleep=1.2):
                return False
        return not self.ocr(match=TXT_ORDER_DONE)

    def close_manage_panel(self):
        self.operate_click(*POS.close_point, after_sleep=1.2)
        if self.ocr(match=TXT_SETTLE_ALL):
            self.send_key("esc", after_sleep=1.2)

    # ------------------------------------------------------------ 派遣一单

    def dispatch_one(self, seq: int) -> str:
        """派一单。ok=派出去了; skip=这单要亲自开, 换下一单; stop=停手。"""
        self.info_set("当前阶段", f"派遣第 {seq} 单")
        row = self._cd_pick()
        if row is None or row.stars < REFRESH_MIN_STAR:
            row = self._cd_refresh_pick(row)
        if row is None:
            return DISPATCH_STOP
        self._cd_log(f"第 {seq} 单 {row.name} {row.stars}星")

        row = self._cd_select_row(row)
        if not row:
            return self._cd_stop("cd_row_unselectable", "连续点了几行都换不了详情")
        if self._cd_is_special_order():
            return self._cd_skip_row(row, "特殊订单")

        if not self.wait_click_ocr(
            box=self.box_of_screen(*POS.tab_driver_area), match=TXT_TAB_DRIVER, time_out=8, after_sleep=1.2
        ):
            self._cd_debug("「派遣司机」页签没点开, 直接试加号")
        # 圆形加号没有文字, 只能点坐标。
        self.operate_click(*POS.plus_slot, after_sleep=1.8)
        if not self.wait_ocr(match=[TXT_DRIVER_LIST, TXT_ESTIMATE], time_out=10):
            self.screenshot("cd_no_driver_slot")
            return self._cd_stop("cd_no_driver_slot", "点加号后没出现司机列表")

        self._cd_check_cap()
        button = self.wait_ocr(
            box=self.box_of_screen(*POS.main_button_area), match=TXT_DISPATCH, time_out=10
        )
        if not button:
            return self._cd_stop("cd_no_dispatch", "未识别派遣按钮，取消派单")
        self._cd_records.begin({row.name: row.stars})
        self.click_box(button, after_sleep=0.6)
        outcome = self._cd_wait_dispatch_result(time_out=20)
        if outcome == DISPATCH_NEED_SELF:
            # 兜底: 预检没认出标签时, 点「派遣」让游戏自己拦。
            self._cd_records.finish([row.name], "需亲自派送")
            self._cd_skip_row(row, "需亲自派送")
            if not self._cd_back_to_list(wait=1):
                return self._cd_stop("cd_stuck_in_driver", "关不掉司机面板")
            return DISPATCH_SKIP
        if outcome != DISPATCH_OK:
            return self._cd_stop("cd_dispatch_unconfirmed", "点「派遣」后没出现「派遣中」")

        self._cd_records.finish([row.name], "派遣中")
        self._cd_skip.add(row.name)
        self._cd_delivered += 1
        self.add_success()
        self._cd_log("派遣成功")
        # Give the order list/driver panel a moment to settle before the next
        # pick; immediately reading the transitional frame can hide all rows
        # and stop the queue after three deliveries.
        self.sleep(0.8)
        return DISPATCH_OK

    def _cd_wait_dispatch_result(self, time_out: float = 20) -> str:
        """边等「派遣中」边盯「需亲自派送」提示; 提示先来就说明这单自动化派不了。"""
        main_box = self.box_of_screen(*POS.main_button_area)
        toast_box = self.box_of_screen(*POS.special_toast_area)
        deadline = time.monotonic() + time_out
        while time.monotonic() < deadline:
            if self.ocr(box=toast_box, match=TXT_NEED_SELF):
                return DISPATCH_NEED_SELF
            if self.ocr(box=main_box, match=TXT_IN_TRANSIT):
                return DISPATCH_OK
            self.sleep(0.35)
        return DISPATCH_TIMEOUT

    def _cd_is_special_order(self) -> bool:
        return bool(self.ocr(box=self.box_of_screen(*POS.detail_tag_area), match=TXT_SPECIAL_TAG))

    def _cd_skip_row(self, row: OrderRow, reason: str) -> str:
        self._cd_skip.add(row.name)
        self._cd_log(f"跳过 {row.name}（{reason}）")
        return DISPATCH_SKIP

    def _cd_back_to_list(self, wait: float = 8) -> bool:
        """回到订单列表。按画面实际层级选动作: 在列表上再按 ESC 会退出派送界面。"""
        if self.wait_ocr(match=TXT_ORDER_TITLE, time_out=wait):
            return True
        if self.ocr(match=TXT_ORDER_DONE):
            self._cd_close_order_done()
            return self.wait_ocr(match=TXT_ORDER_TITLE, time_out=wait)
        if self.ocr(match=TXT_SETTLE_ALL):
            self.close_manage_panel()
            return self.wait_ocr(match=TXT_ORDER_TITLE, time_out=wait)
        if self.wait_ocr(match=[TXT_DRIVER_LIST, TXT_ESTIMATE], time_out=2):
            for _ in range(CLICK_RETRY):
                self.send_key("esc", after_sleep=1.0)
                if self.ocr(match=TXT_ORDER_TITLE):
                    return True
            self._cd_debug("司机面板关不掉, 重走入城")
            return self.enter_city_delivery()
        self._cd_debug("已不在派送界面, 重走入城")
        return self.enter_city_delivery()

    def _cd_select_row(self, row: OrderRow) -> OrderRow | None:
        """点行并核对详情标题; 点不动(已派遣/已完成)就换下一行。"""
        for _ in range(CLICK_RETRY):
            self.operate_click(row.cx, row.cy, after_sleep=1.6)
            title = self.read_detail_title()
            if title and same_order(title, row.name):
                return row
            self._cd_skip.add(row.name)
            self._cd_log(f"跳过 {row.name}（点不动）")
            row = self._cd_pick()
            if row is None:
                return None
        return None

    def _cd_pick(self) -> OrderRow | None:
        rows = self.read_orders()
        if not rows:
            return None
        row = pick_row(rows, exclude_names=self._cd_skip)
        if row is not None:
            return row
        # 有读不到星的行就往下滚一次再试。
        if not self._cd_scrolled and any(r.stars == 0 for r in rows):
            self._cd_scrolled = True
            self.scroll_down()
            rows = self.read_orders()
            row = pick_row(rows, exclude_names=self._cd_skip)
        return row

    def _cd_can_refresh(self) -> bool:
        """刷新键亮着才算有次数。只看亮/暗, 不去读「x/x」数字。"""
        if self._cd_refresh_used >= REFRESH_MAX:
            return False
        return is_bright(crop_area(self.frame, POS.refresh_lit_area))

    def _cd_refresh_pick(self, fallback: OrderRow | None) -> OrderRow | None:
        """没有 4 星以上好单时刷新重roll, 直到刷到好单或刷新键变暗。"""
        best = fallback
        while self._cd_can_refresh():
            self.info_set("当前阶段", "刷新订单")
            self.operate_click(*POS.refresh_point, after_sleep=1.8)
            self._cd_refresh_used += 1
            self._cd_log("刷新")
            # 列表换新, 跳过号与滚动状态作废。
            self._cd_skip = set(self._cd_records.entries)
            self._cd_scrolled = False
            if not self.wait_ocr(match=TXT_ORDER_TITLE, time_out=8):
                self.screenshot("cd_refresh_stuck")
                self.log_warning("[运通全城] 刷新后没回到订单列表")
                return best
            best = self._cd_pick()
            if best is not None and best.stars >= REFRESH_MIN_STAR:
                return best
        return best

    # ------------------------------------------------------------ 读订单行

    def read_orders(self) -> list[OrderRow]:
        frame = self.frame
        if frame is None:
            self._cd_debug("拿不到当前画面")
            return []
        boxes = self.ocr(box=self.box_of_screen(*POS.order_list_area))
        rects = merge_line_rects([rect_from_box(box) for box in boxes])
        rows = read_rows(rects, frame)
        if rows:
            brief = ", ".join(
                f"{r.index + 1}:{r.name}{r.stars}星{'占用' if r.taken else ''}" for r in rows
            )
            self._cd_debug(f"列表 {len(rows)} 行 → {brief}")
        else:
            seen = [r.name for r in rects if is_order_name(r.name)]
            self._cd_debug(f"没解析出订单行(OCR 见到: {seen})")
        return rows

    def read_detail_title(self) -> str:
        boxes = self.ocr(box=self.box_of_screen(*POS.detail_title_area))
        return boxes[0].name.strip() if boxes else ""

    # ---------------------------------------------------------------- 收尾

    def leave_delivery_panel(self):
        try:
            self.send_key("esc", after_sleep=1)
            self.ensure_main()
        except Exception as error:  # 退出失败不能盖住上面的真实结果
            self.log_warning(f"[运通全城] 退出界面出错: {error}")

    def _cd_log(self, message: str):
        """只记「做了什么」: 进了哪里、结算、刷新、派了哪单、跳过哪单。不做解释与分析。"""
        self.log_info(f"[运通全城] {message}")

    def _cd_debug(self, message: str):
        """行数/星级/失败细节这类排查信息, 只在 debug 级别出现。"""
        self.log_debug(f"[运通全城] {message}")

    def _cd_fail(self, tag: str, message: str) -> bool:
        self._cd_failed = True
        self.screenshot(tag)
        self.log_error(f"[运通全城] {message}")
        self.add_failed(message)
        return False

    def _cd_stop(self, tag: str, message: str) -> str:
        self._cd_fail(tag, message)
        return DISPATCH_STOP
