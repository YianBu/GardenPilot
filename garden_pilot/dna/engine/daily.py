"""二重螺旋每日任务的入口导航与领奖阶段。

每日流程拆成三段，同一个引擎进程里依次执行：

1. DnaDailyEntryTask：启动页 -> 大世界 -> 夜航手册 LV80 -> 模式页 -> 确认选择；
2. 现有 AutoHedge / Auto65ArtifactTask_Fast：打 3 局避险或 3 波扼守；
3. DnaDailyClaimTask：结算页退出委托 -> 今日行程 -> 全部领取 -> 200 档。

这样战斗逻辑完全复用原任务，每日层只负责菜单和领奖。
"""

from __future__ import annotations

import re
import time

from .auto_rounds import AutoRoundsMixin
from .base_task import BaseDNATask
from .menu_nav import DnaMenuNavigationMixin


MODE_HEDGE = "hedge"
MODE_DEFENCE = "defence"

START_GAME = "开始游戏"
CONFIRM = "确定"
ENTER_GAME = "点击进入游戏"
BLANK_HINTS = ("点击空白处", "点击空白区域", "点击任意处", "点击屏幕")
MENU_TILE = "历练"
NIGHT_MANUAL = "夜航手册"
TOP_COMMISSION = "委托"
TOP_DAILY = "今日行程"
MEMO = "备忘手记"
CLAIM_ALL = "全部领取"
EXIT_COMMISSION = "退出委托"
AGAIN = "再次进行"
MODE_HEDGE_TEXT = "避险"
MODE_DEFENCE_TEXT = "扼守"

# 1600x900 基准固定坐标，只做 OCR 失败时的兜底。
COORD_START = (1435, 797)
COORD_CONFIRM = (800, 521)
COORD_CLOSE_NOTICE = (1552, 36)
COORD_ENTER = (800, 812)
COORD_MENU_TILE = (145, 490)
COORD_TOP_COMMISSION = (483, 24)
COORD_TOP_DAILY = (290, 24)
COORD_NIGHT_MANUAL = (465, 140)
COORD_LV80 = (121, 737)
COORD_ROW_TOP = (992, 233)
COORD_ROW_BOTTOM = (992, 326)
COORD_CONFIRM_SELECT = (1253, 806)
COORD_RESULT_EXIT = (1400, 790)
COORD_CLAIM_ALL = (922, 736)
COORD_REWARD_200 = (295, 552)
# 活动/公告弹窗右上角 ×（1600x900 实拍：糖果梦工厂横幅）
COORD_POPUP_CLOSE_X = (0.844, 0.24)

LEVEL_80_RE = re.compile(r"LV\.?\s*80", re.IGNORECASE)
LV_RE = re.compile(r"LV\.?\s*\d+", re.IGNORECASE)
# 每日入口/领奖循环每次迭代都整屏 OCR；同一帧或预算窗口内直接复用上次结果。
TEXT_OCR_BUDGET = 0.45


class _DailyOcrMixin:
    def _refresh_texts(self):
        now = time.time()
        cached = getattr(self, "_daily_ocr_cache", None)
        if cached is not None and now - cached[1] < TEXT_OCR_BUDGET:
            return cached[2]
        frame = self.next_frame()
        if cached is not None and cached[0] is frame:
            return cached[2]
        texts = list(self.ocr(frame=frame) or [])
        self._daily_ocr_cache = (frame, now, texts)
        return texts

    def _names(self, texts):
        return [item.name.strip() for item in texts if item.name and item.name.strip()]

    def _click_text(self, texts, needle, exact=False, after_sleep=0.6):
        for item in texts:
            name = item.name.strip()
            if (name == needle) if exact else (needle in name):
                self.click_box_random(item, after_sleep=after_sleep)
                return True
        return False

    def _handle_blank(self, texts):
        for item in texts:
            if any(hint in item.name for hint in BLANK_HINTS):
                self.click_box_random(item, after_sleep=0.6)
                return True
        return False

    def _mode_of_title(self, texts):
        for item in texts:
            if item.y > 220:
                continue
            name = item.name.strip()
            if MODE_HEDGE_TEXT in name:
                return MODE_HEDGE
            if "制作血清" in name:
                return MODE_HEDGE
            if MODE_DEFENCE_TEXT in name:
                return MODE_DEFENCE
            if "保护探险家" in name:
                return MODE_DEFENCE
        return None

    def _lv80_visible(self, texts):
        """夜航手册左侧等级栏是否已经能看到 LV80（OCR 常只读到数字 80）。"""
        for item in texts:
            name = item.name.strip()
            if LEVEL_80_RE.search(name):
                return True
            if name == "80" and item.x < self.width * 0.2:
                return True
        return False

    def _open_menu(self):
        self.release_pointer_lock()
        self.release_modifiers()
        self.send_key("esc", down_time=0.12)
        self.sleep(1.2)

    def _leave_mission(self):
        """失败重试时从局内退到结算/列表：优先退出结算，其次放弃挑战。"""
        for _ in range(3):
            texts = self._refresh_texts()
            names = self._names(texts)
            if any("复苏" in name for name in names):
                self.log_info("每日重试：角色阵亡，先复苏")
                self._click_text(texts, "复苏")
                self.sleep(1.0)
                continue
            if any(EXIT_COMMISSION in name for name in names):
                self._click_text(texts, EXIT_COMMISSION)
                self.sleep(1.0)
                return True
            if any("放弃挑战" in name for name in names):
                self._click_text(texts, "放弃挑战")
                self.sleep(1.0)
                return True
            if any(CONFIRM == name for name in names):
                self._click_text(texts, CONFIRM, exact=True)
                self.sleep(1.0)
                continue
            self._open_menu()
            texts = self._refresh_texts()
            if self._click_text(texts, "退出结算"):
                self.sleep(1.0)
                continue
            if self._click_text(texts, "放弃挑战"):
                self.sleep(1.0)
                continue
        return False


class DnaDailyEntryTask(_DailyOcrMixin, DnaMenuNavigationMixin, AutoRoundsMixin, BaseDNATask):
    """从任意界面走到夜航手册模式页并确认选择。"""

    stop_at_world = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.daily_mode = None
        self.forced_mode = None
        self._last_state = ""
        self._lv80_selected = False
        self.recovering = False
        self._start_attempts = 0
        self._level_scroll_attempts = 0
        self._menu_attempts = 0
        self._pause_until = 0.0
        self._unknown_since = 0.0
        self._last_unknown_esc = 0.0
        self._unknown_x_tried = False

    def _set_state(self, state):
        if state != self._last_state:
            self._last_state = state
            self.log_info(f"每日入口：{state}")

    def run(self):
        if self.recovering:
            self._lv80_selected = False
        deadline = time.time() + 300
        while time.time() < deadline:
            if time.time() < self._pause_until:
                self.sleep(0.5)
                continue
            texts = self._refresh_texts()
            names = self._names(texts)
            known_markers = (
                START_GAME, CONFIRM, ENTER_GAME, "活动公告", "系统公告", "签到",
                EXIT_COMMISSION, "再次进行", "当前等级", MEMO, "入门指南",
                NIGHT_MANUAL, MENU_TILE, MODE_HEDGE_TEXT,
                MODE_DEFENCE_TEXT,
            )
            known = any(
                any(marker in name for marker in known_markers) for name in names
            ) or self.is_open_world() or self.in_team()
            if known:
                self._unknown_since = 0.0
                self._unknown_x_tried = False

            if self.stop_at_world and (
                self.is_open_world()
                or any(name.strip() == MENU_TILE for name in names)
                or any(NIGHT_MANUAL in name or TOP_DAILY in name or MEMO in name
                       for name in names)
            ):
                self._set_state("已进入大世界，交给迷津导航")
                self.info_set("client_ready", True)
                return

            if self.daily_mode and self.in_team():
                if self.recovering:
                    self._set_state("重试：先退出当前副本")
                    self._leave_mission()
                    continue
                self._set_state("已在局内，交给战斗阶段")
                self.info_set("daily_mode", self.daily_mode)
                return

            mode = self._mode_of_title(texts)
            if mode:
                if self.forced_mode and mode != self.forced_mode:
                    self._set_state(
                        "模式与目标不符，ESC 返回重选："
                        + ("避险" if self.forced_mode == MODE_HEDGE else "扼守/无尽")
                    )
                    self._open_menu()
                    self._lv80_selected = True
                    self.sleep(1.0)
                    continue
                self.daily_mode = mode
                self._set_state("识别到模式页：" + ("避险" if mode == MODE_HEDGE else "扼守/无尽"))
                self.ensure_auto_rounds_off()
                if not self._click_text(texts, "确认选择"):
                    self.click_ui_coord(COORD_CONFIRM_SELECT, name="daily_confirm_select",
                                        after_sleep=1.0)
                self.info_set("daily_mode", mode)
                self.sleep(2.0)
                return

            if any("确认选择" in name for name in names) and any(
                "自动轮次" in name for name in names
            ):
                mode = self.daily_mode or MODE_HEDGE
                self.daily_mode = mode
                self._set_state(
                    "模式页标题未识别，按当前模式兜底："
                    + ("避险" if mode == MODE_HEDGE else "扼守/无尽")
                )
                self.ensure_auto_rounds_off()
                if not self._click_text(texts, "确认选择"):
                    self.click_ui_coord(COORD_CONFIRM_SELECT,
                                        name="daily_confirm_select", after_sleep=1.0)
                self.info_set("daily_mode", mode)
                self.sleep(2.0)
                return

            if self._handle_blank(texts):
                self._set_state("关闭空白提示")
                continue

            if any("启动失败" in name or "请重试" in name for name in names):
                self._set_state("游戏启动失败弹窗，点确定后重试开始游戏")
                if any("我知道了" in name for name in names):
                    self._click_text(texts, "我知道了", after_sleep=1.0)
                elif not self._click_text(texts, CONFIRM):
                    self.click_ui_coord(COORD_CONFIRM, name="daily_start_failed_ok",
                                        after_sleep=1.0)
                self.sleep(2.0)
                continue

            if any(CONFIRM in name for name in names):
                self._set_state("点击启动提示确定")
                if not self._click_text(texts, CONFIRM):
                    self.click_ui_coord(COORD_CONFIRM, name="daily_dialog_confirm",
                                        after_sleep=1.0)
                self.sleep(1.5)
                continue

            if any(ENTER_GAME in name for name in names):
                self._set_state("点击进入游戏")
                for _ in range(2):
                    self._click_text(texts, ENTER_GAME, after_sleep=0.8)
                self._wait_world_after_login()
                continue

            if any(START_GAME in name for name in names):
                self._start_attempts += 1
                if self._start_attempts >= 3:
                    self._set_state("开始游戏点不动，先点空白关闭云游戏弹窗")
                    self.click_relative(0.5, 0.3, after_sleep=1.0)
                    self._start_attempts = 0
                else:
                    self._set_state("点击开始游戏")
                    if not self._click_text(texts, START_GAME):
                        self.click_ui_coord(COORD_START, name="daily_start_game",
                                            after_sleep=1.0)
                self.sleep(2.0)
                continue

            if any("活动公告" in name or "系统公告" in name for name in names):
                self._set_state("关闭公告")
                self.click_ui_coord(COORD_CLOSE_NOTICE, name="daily_close_notice",
                                    after_sleep=1.0)
                continue

            if any("签到" in name for name in names):
                self._set_state("关闭签到界面")
                self.send_key("esc", down_time=0.12)
                self.sleep(1.0)
                continue

            if any(
                "7日内不再提醒" in name or "活动期间" in name
                for name in names
            ):
                self._set_state("关闭活动弹窗")
                self.release_pointer_lock()
                self.release_modifiers()
                self.click_relative(*COORD_POPUP_CLOSE_X, after_sleep=1.5)
                continue

            if any(EXIT_COMMISSION in name for name in names):
                self._set_state("结算页退出委托")
                self._click_text(texts, EXIT_COMMISSION, after_sleep=1.2)
                continue

            if any("再次进行" in name for name in names):
                self._set_state("结算页，先退出委托")
                self._click_text(texts, EXIT_COMMISSION, after_sleep=1.2)
                continue

            if (
                self._lv80_selected
                and self._lv80_visible(texts)
                and any("前往" in name for name in names)
            ):
                self._set_state("LV80 列表，选择前两行")
                if self._select_mode_row(texts):
                    return

            if any("当前等级" in name for name in names):
                self._set_state("夜航手册，滚动到 LV80")
                if self._lv80_visible(texts):
                    # 等级栏能看到 LV80 就说明已经在该等级的委托页，不再点等级/滚动。
                    self._lv80_selected = True
                    self.sleep(0.5)
                else:
                    self.release_pointer_lock()
                    self.release_modifiers()
                    self._level_scroll_attempts += 1
                    if self._level_scroll_attempts >= 5:
                        self.scroll(120, 500, -5)
                        self._level_scroll_attempts = 0
                    else:
                        self.swipe(120, 730, 120, 300, duration=0.5)
                    self.sleep(0.8)
                continue

            if any(MEMO in name or "入门指南" in name for name in names):
                self._set_state("今日行程页，切回委托")
                if not self._click_text(texts, TOP_COMMISSION, exact=True):
                    self.click_ui_coord(COORD_TOP_COMMISSION, name="daily_top_commission",
                                        after_sleep=1.0)
                continue

            if any(NIGHT_MANUAL in name for name in names) and any(
                "委托密函" in name or "悬赏委托" in name or TOP_DAILY in name
                for name in names
            ):
                self._set_state("委托页，打开夜航手册")
                self._click_text(texts, NIGHT_MANUAL, after_sleep=1.0)
                self._pause_until = time.time() + 2.0
                continue

            if any(MENU_TILE in name for name in names) or (
                any(name.strip() in ("商店", "活动") for name in names)
                and any("委托密函" in name or "周边商城" in name for name in names)
            ):
                self._set_state("主菜单，点历练")
                self.release_pointer_lock()
                self.release_modifiers()
                self._menu_attempts += 1
                # 注意上面还有「历练经验获取」页签；这里直接短按下方历练瓦片，
                # 不走随机框点击，避免云游戏把按住过程识别成拖动。
                self.click(COORD_MENU_TILE[0], COORD_MENU_TILE[1],
                           down_time=0.02, after_sleep=2.0)
                self._pause_until = time.time() + 2.5
                if self._menu_attempts >= 3:
                    self.log_info("历练瓦片连续点击仍未进入，重点图标中心")
                    self.click(145, 480, down_time=0.02, after_sleep=1.0)
                    self._menu_attempts = 0
                continue

            if self.is_open_world():
                self._set_state("大世界，打开菜单")
                self._open_menu()
                continue

            if self.in_team():
                self._set_state("局内但模式未知，先退出副本")
                self._leave_mission()
                continue

            # 不认识的页面不盲点：等过场结束，持续认不出就 ESC 返回上一页。
            now = time.time()
            if not self._unknown_since:
                self._unknown_since = now
            if (now - self._unknown_since >= 3.0
                    and now - self._last_unknown_esc >= 5.0):
                if not self._unknown_x_tried:
                    self._unknown_x_tried = True
                    self._set_state("未知页面，尝试关闭通用弹窗")
                    self.release_pointer_lock()
                    self.release_modifiers()
                    self.click_relative(*COORD_POPUP_CLOSE_X, after_sleep=1.0)
                else:
                    self._set_state("未知页面，ESC 返回")
                    self.release_pointer_lock()
                    self.release_modifiers()
                    self.send_key("esc", down_time=0.12)
                    self._last_unknown_esc = now
                    self._unknown_since = 0.0
                    self._unknown_x_tried = False
                    self.sleep(1.2)
            else:
                self._set_state("等待页面加载或识别")
                self.sleep(0.6)

        self.log_info("每日入口：超时未进入夜航手册模式页")
        raise RuntimeError("每日入口超时")

    def _select_mode_row(self, texts):
        """先点第一行前往，识别模式；失败再按 ESC 回来点第二行。"""
        rows = [
            ("第一行", COORD_ROW_TOP, MODE_HEDGE),
            ("第二行", COORD_ROW_BOTTOM, MODE_DEFENCE),
        ]
        if self.forced_mode:
            rows.sort(key=lambda row: 0 if row[2] == self.forced_mode else 1)
        for label, coord, row_mode in rows:
            self._set_state(f"点击 LV80 {label}前往")
            self.release_pointer_lock()
            self.release_modifiers()
            self.click_ui_coord(coord, name=f"daily_row_{label}", after_sleep=1.5)
            for _ in range(30):
                page = self._refresh_texts()
                mode = self._mode_of_title(page)
                if mode is None:
                    page_names = self._names(page)
                    if any("确认选择" in name for name in page_names) and any(
                        "自动轮次" in name for name in page_names
                    ):
                        # OCR 没读到标题时按截图顺序兜底：第一行避险，第二行扼守。
                        mode = MODE_HEDGE if label == "第一行" else MODE_DEFENCE
                if mode:
                    if self.forced_mode and mode != self.forced_mode:
                        self._set_state(
                            "进入模式与目标不符，ESC 返回换一行"
                        )
                        self._open_menu()
                        self.sleep(0.8)
                        break
                    self.daily_mode = mode
                    self._set_state(
                        "进入模式页：" + ("避险" if mode == MODE_HEDGE else "扼守/无尽")
                    )
                    self.ensure_auto_rounds_off()
                    if not self._click_text(page, "确认选择"):
                        self.click_ui_coord(COORD_CONFIRM_SELECT,
                                            name="daily_confirm_select", after_sleep=1.0)
                    self.info_set("daily_mode", mode)
                    self.sleep(2.0)
                    return True
                self.sleep(0.5)
            self._open_menu()
        return False

    def _wait_world_after_login(self):
        """点完进入游戏后，每 2 秒 ESC，直到大世界/菜单/夜航页被识别。"""
        self._set_state("进入游戏后等待大世界")
        deadline = time.time() + 90
        next_esc = 0.0
        while time.time() < deadline:
            texts = self._refresh_texts()
            names = self._names(texts)
            if (
                self.is_open_world()
                or any(name.strip() == MENU_TILE for name in names)
                or self._mode_of_title(texts)
                or any("当前等级" in name for name in names)
                or any(MEMO in name or "入门指南" in name for name in names)
            ):
                self._set_state("已连接到大世界/菜单")
                return
            if any("7日内不再提醒" in name or "活动期间" in name for name in names):
                self.release_pointer_lock()
                self.release_modifiers()
                self.click_relative(*COORD_POPUP_CLOSE_X, after_sleep=1.0)
                continue
            if any("我知道了" in name for name in names):
                self._click_text(texts, "我知道了", after_sleep=1.0)
                continue
            now = time.time()
            if now >= next_esc:
                self.release_pointer_lock()
                self.release_modifiers()
                self.click_relative(*COORD_POPUP_CLOSE_X, after_sleep=0.5)
                self.send_key("esc", down_time=0.12)
                next_esc = now + 2.0
                self.sleep(1.0)
            else:
                self.sleep(0.4)


class DnaDailyClaimTask(_DailyOcrMixin, BaseDNATask):
    """结算页退出委托，回今日行程领取全部奖励和 200 档。"""

    def run(self):
        deadline = time.time() + 90
        phase = "navigate"
        clicked_200 = 0
        while time.time() < deadline:
            texts = self._refresh_texts()
            names = self._names(texts)
            if self._handle_blank(texts):
                self.log_info("每日领奖：关闭空白提示")
                if phase == "click200" and clicked_200:
                    self.info_set("daily_claimed", True)
                    self.log_info("每日领奖：已看到领奖弹窗，日常完成")
                    return
                continue
            if any("获得物品" in name for name in names):
                self.log_info("每日领奖：关闭获得物品弹窗")
                # 点屏幕下方空白处关闭，避免点到中间的奖励图标
                self.click_relative(0.5, 0.88, after_sleep=1.0)
                if phase == "click200" and clicked_200:
                    self.info_set("daily_claimed", True)
                    self.log_info("每日领奖：已看到领奖弹窗，日常完成")
                    return
                continue
            if any(CONFIRM == name for name in names):
                self.log_info("每日领奖：点击确定")
                self._click_text(texts, CONFIRM, exact=True)
                self.sleep(1.0)
                continue
            if any(EXIT_COMMISSION in name for name in names):
                self.log_info("每日领奖：退出委托")
                self._click_text(texts, EXIT_COMMISSION, after_sleep=1.2)
                continue
            memo_page = self._is_memo_page(names)
            if any(TOP_DAILY in name for name in names) and not memo_page:
                self.log_info("每日领奖：打开今日行程")
                self._click_text(texts, TOP_DAILY, after_sleep=1.2)
                continue
            if memo_page:
                if phase == "navigate":
                    self.log_info("每日领奖：先点全部领取")
                    if not self._click_text(texts, CLAIM_ALL, after_sleep=1.2):
                        self.click_ui_coord(COORD_CLAIM_ALL, name="daily_claim_all",
                                            after_sleep=1.2)
                    phase = "claim_all"
                    self.sleep(1.0)
                    continue
                if phase == "claim_all":
                    phase = "click200"
                    self.sleep(0.5)
                    continue
                if phase == "click200":
                    if clicked_200 >= 5:
                        self.info_set("daily_claimed", True)
                        self.log_info("每日领奖：200 已点击 5 次，按日常完成处理")
                        return
                    clicked_200 += 1
                    self.log_info(f"每日领奖：点击 200 档（第 {clicked_200}/5 次）")
                    self.click_ui_coord(COORD_REWARD_200, name="daily_reward_200",
                                        after_sleep=1.2)
                    continue
                self.sleep(0.8)
                continue
            self.sleep(0.8)
        self.log_info("每日领奖：超时，未确认全部领取")
        raise RuntimeError("每日领奖超时")

    def _is_memo_page(self, names):
        return any(
            marker in name
            for name in names
            for marker in (MEMO, "入门指南", "完成度", "剩余时间", CLAIM_ALL)
        )


class DnaClientEntryTask(DnaDailyEntryTask):
    """只负责从云游戏启动页进入大世界，后续交给迷津任务。"""

    stop_at_world = True
