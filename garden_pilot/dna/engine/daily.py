"""二重螺旋每日任务的入口导航与领奖阶段。

每日流程拆成五段，同一个引擎进程里依次执行：

1. DnaDailyEntryTask：启动页 -> 大世界 -> 夜航手册 LV80 -> 模式页 -> 确认选择；
2. 现有 AutoHedge / Auto65ArtifactTask_Fast：打 3 局避险或 3 波扼守；
3. DnaDailyClaimTask：结算页退出委托 -> 今日行程 -> 全部领取 -> 200 档；
4. DnaBardPoemClaimTask：ESC 主菜单 -> 吟游诗集 -> 转述见闻全部领取并关弹窗
   -> 见闻报酬全部领取并关弹窗 -> ESC 返回主菜单；
5. DnaGuildClaimTask：主菜单 -> 协会 -> 活跃徽章图标 -> 每日/每周考察逐个领取
   -> 1500 活跃礼物盒（发光才领，灰勾跳过）。

这样战斗逻辑完全复用原任务，每日层只负责菜单和领奖。
"""

from __future__ import annotations

import re
import time

from .auto_rounds import AutoRoundsMixin
from .base_task import BaseDNATask
from .menu_nav import DnaMenuNavigationMixin
from .ui_defs import COORD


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
# 200 档今天已领过时，再点奖励圈打开的是「奖励一览」详情而不是领奖弹窗（子会话实机）。
REWARD_LIST = "奖励一览"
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
COORD_RESULT_EXIT = (1400, 790)
COORD_CLAIM_ALL = (922, 736)
COORD_REWARD_200 = (295, 552)
# 「奖励一览」面板右上角红 X（1600x900 实拍，子会话 20:54 错误帧）
COORD_REWARD_LIST_CLOSE = (0.739, 0.289)
# 活动/公告弹窗右上角 ×（1600x900 实拍：糖果梦工厂横幅）
COORD_POPUP_CLOSE_X = (0.844, 0.24)

# 吟游诗集 / 协会领奖
BARD_TILE = "吟游诗集"
BARD_TAB_REWARD = "见闻报酬"
BARD_TAB_TRANSCRIPT = "转述见闻"
BARD_TAB_BIND = "装订报酬"
GUILD_TILE = "协会"
# 吟游诗集分「转述见闻」与「见闻报酬」两个页签：先切到转述见闻全部领取并关弹窗，
# 再切回见闻报酬全部领取并关弹窗。页面判据只认各自独有的文字，页签文字两页都有。
BARD_TRANSCRIPT_MARKERS = ("每日见闻", "每周见闻", "当季见闻")
BARD_REWARD_MARKERS = ("精装诗集", "待扩展")
BARD_PAGE_MARKERS = (
    "见闻报酬", "转述见闻", "装订报酬", "装饰报酬", "购买等级", "等级进度",
    "解锁精装诗集", "待扩展", "每日见闻", "每周见闻", "当季见闻",
)
BARD_POPUP_MARKERS = ("未领取的见闻任务奖励", "已自动补领")
BARD_NO_POPUP_WAIT = 6.0
BARD_POPUP_SETTLE = 0.8
BARD_TAB_RETRY = 2.0
BARD_CLAIM_TIMEOUT = 120.0
GUILD_DETAIL_MARKERS = ("协会公告", "协会动态", "协会商店", "协会驻地", "协会详情")
GUILD_TAB_DAILY = "每日考察"
GUILD_TAB_WEEKLY = "每周考察"
GUILD_CLAIM_BUTTON = "领取"
GUILD_TAB_MAX_SCROLLS = 6
GUILD_GIFT_MAX_TRIES = 3
GUILD_GIFT_POPUP_WAIT = 4.0
# 1500 礼物盒发光判据（采样区 SCREEN_BOX.GUILD_GIFT_1500_AREA，BGR 帧）：
# 红点、金色发光圈或整体高亮任一命中即视为可领；已领取的灰勾三者都不命中。
GUILD_GIFT_RED_RATIO = 0.002
GUILD_GIFT_GOLD_RATIO = 0.02
GUILD_GIFT_BRIGHT_RATIO = 0.05


def _gift_region_glowing(region):
    """判断 1500 礼物盒采样区（BGR）是否发光可领（图9 对图10）。"""
    if region is None or getattr(region, "size", 0) == 0:
        return False
    rgb = region.astype("int16")
    blue = rgb[..., 0]
    green = rgb[..., 1]
    red = rgb[..., 2]
    red_dot = (red > 150) & (green < 95) & (blue < 95)
    if float(red_dot.mean()) >= GUILD_GIFT_RED_RATIO:
        return True
    gold = (red > 170) & (green > 130) & (blue < 150) & ((red - blue) > 50)
    if float(gold.mean()) >= GUILD_GIFT_GOLD_RATIO:
        return True
    bright = rgb.mean(axis=2) > 170
    return float(bright.mean()) >= GUILD_GIFT_BRIGHT_RATIO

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

    def _handle_reward_popup(self, texts):
        """按老方法关闭空白提示/获得物品弹窗；返回 'blank' / 'reward' / ''。"""
        if self._handle_blank(texts):
            return "blank"
        for item in texts:
            if "获得物品" in item.name:
                # 点屏幕下方空白处关闭，避免点到中间的奖励图标
                self.click_relative(0.5, 0.88, after_sleep=1.0)
                return "reward"
        return ""

    def _find_text_box(self, texts, needle, exact=False, min_x=0.0, max_x=1.0,
                       min_y=0.0, max_y=1.0):
        width = self.width or 1600
        height = self.height or 900
        for item in texts:
            name = item.name.strip()
            matched = (name == needle) if exact else (needle in name)
            if not matched:
                continue
            cx = (item.x + item.width / 2.0) / width
            cy = (item.y + item.height / 2.0) / height
            if min_x <= cx <= max_x and min_y <= cy <= max_y:
                return item
        return None

    def _ensure_main_menu(self, deadline=None):
        """ESC 回到大世界 ESC 主菜单（图1），顺手关掉空白/获得物品弹窗。"""
        if deadline is None:
            deadline = time.time() + 20
        next_esc = 0.0
        while time.time() < deadline:
            texts = self._refresh_texts()
            handled = self._handle_reward_popup(texts)
            if handled:
                self.log_info("关闭弹窗：" + ("空白提示" if handled == "blank" else "获得物品"))
                self.sleep(0.4)
                continue
            is_menu, _ = self.scan_main_menu_items()
            if is_menu:
                return True
            now = time.time()
            if now >= next_esc:
                self._open_menu()
                next_esc = time.time() + 1.2
            else:
                self.sleep(0.4)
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

    def _wait_transition(self, seconds, read_ready):
        """只在两个独立画面识别到同一目标页时提前结束。过渡期间不发送输入。"""
        end = time.monotonic() + seconds
        previous = last_frame = None
        while True:
            remaining = end - time.monotonic()
            if remaining <= 0:
                return
            delay = .5 if previous else .25
            self.sleep(min(remaining, delay))
            if remaining <= delay:
                return
            frame = self.next_frame()
            if frame is None or frame is last_frame:
                previous = None
                continue
            last_frame = frame
            # 不把操作前或节流窗口内缓存的 OCR 当成第二帧。
            self._daily_ocr_cache = None
            getattr(self, "_nav_ocr_cache", {}).pop("MAIN_MENU_TILES", None)
            ready = read_ready(frame)
            if ready and ready == previous:
                return
            previous = ready

    def _open_menu(self):
        self.release_pointer_lock()
        self.release_modifiers()
        self.send_key("esc", down_time=0.12)
        if isinstance(self, DnaMenuNavigationMixin):
            self._wait_transition(1.2, lambda _: self.scan_main_menu_items()[0])
        else:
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
        missing_title = 0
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
                self._set_state("识别到模式页：" + ("避险" if mode == MODE_HEDGE else "扼守/无尽"))
                self._confirm_mode(mode)
                return

            if any("确认选择" in name for name in names) and any(
                "自动轮次" in name for name in names
            ):
                self._set_state("等待确认模式页标题")
                missing_title += 1
                if missing_title >= 6:
                    raise RuntimeError("未读清模式页标题，未启动战斗")
                self.sleep(.5)
                continue
            missing_title = 0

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

    def _confirm_mode(self, mode):
        if self.forced_mode and mode != self.forced_mode:
            raise RuntimeError("当前模式与目标不符，未确认选择")
        if not self.ensure_auto_rounds_off():
            raise RuntimeError("自动轮次未确认关闭，未确认选择")
        # 关闭开关后面板会移位。只使用同一新帧上的标题、关闭状态和唯一确认按钮。
        for attempt in range(4):
            if attempt:
                self.sleep(.3)
            frame = self.next_frame()
            if frame is None:
                continue
            on, _ = self.find_auto_rounds(frame)
            if on is not False:
                continue
            texts = list(self.ocr(frame=frame) or [])
            buttons = [item for item in texts if item.name.strip() == "确认选择"]
            if len(buttons) == 1 and self._mode_of_title(texts) == mode:
                self.click_box_random(buttons[0], after_sleep=.6)
                self.daily_mode = mode
                self.info_set("daily_mode", mode)
                self.sleep(2.0)
                return
        raise RuntimeError("未确认模式、自动轮次和选择按钮，未启动战斗")

    def _ready_mode(self, frame):
        texts = list(self.ocr(frame=frame) or [])
        names = self._names(texts)
        if "确认选择" in names and "自动轮次" in names:
            return self._mode_of_title(texts)
        return None

    def _select_mode_row(self, texts):
        """先点第一行前往，识别模式；失败再按 ESC 回来点第二行。"""
        rows = [
            ("第一行", COORD_ROW_TOP, MODE_HEDGE),
            ("第二行", COORD_ROW_BOTTOM, MODE_DEFENCE),
        ]
        if self.forced_mode:
            rows.sort(key=lambda row: 0 if row[2] == self.forced_mode else 1)
        for label, coord, _ in rows:
            self._set_state(f"点击 LV80 {label}前往")
            self.release_pointer_lock()
            self.release_modifiers()
            self.click_ui_coord(coord, name=f"daily_row_{label}", after_sleep=0)
            self._wait_transition(1.5, self._ready_mode)
            for _ in range(30):
                page = self._refresh_texts()
                mode = self._mode_of_title(page)
                if mode:
                    if self.forced_mode and mode != self.forced_mode:
                        self._set_state(
                            "进入模式与目标不符，ESC 返回换一行"
                        )
                        self._open_menu()
                        self.sleep(0.8)
                        break
                    self._set_state(
                        "进入模式页：" + ("避险" if mode == MODE_HEDGE else "扼守/无尽")
                    )
                    self._confirm_mode(mode)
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
        next_esc = 0.0
        while time.time() < deadline:
            texts = self._refresh_texts()
            names = self._names(texts)
            if self._handle_blank(texts):
                self.log_info("每日领奖：关闭空白提示")
                continue
            if any("获得物品" in name for name in names):
                self.log_info("每日领奖：关闭获得物品弹窗")
                self.click_relative(0.5, 0.88, after_sleep=1.0)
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
                    self.claim_pending = True
                    self.log_info("每日领奖：点击 200 档")
                    self.click_ui_coord(COORD_REWARD_200, name="daily_reward_200",
                                        after_sleep=1.2)
                    self._verify_200()
                    self.info_set("daily_claimed", True)
                    self.claim_pending = False
                    return
                self.sleep(0.8)
                continue
            # 从大世界直接开始领奖（夜航手册已跳过）时先按 ESC 打开主菜单。
            now = time.time()
            if now >= next_esc:
                self.log_info("每日领奖：打开主菜单")
                self._open_menu()
                next_esc = now + 2.0
            self.sleep(0.4)
        self.log_info("每日领奖：超时，未确认全部领取")
        raise RuntimeError("每日领奖超时")

    def _verify_200(self):
        """点击后只核对这一笔，弱提示不触发导航、重复领取或外层重试。"""
        deadline = time.monotonic() + 6
        blank_closed = False
        while time.monotonic() < deadline:
            texts = self._refresh_texts()
            names = {"".join(name.split()) for name in self._names(texts)}
            if any(word in name for name in names for word in ("网络错误", "连接中断", "连接失败", "请求超时")):
                break
            if "获得物品" in names:
                self.click_relative(0.5, 0.88, after_sleep=1.0)
                self.log_info("每日领奖：已确认获得物品。")
                return
            # 实机已领取时，点击该档直接打开「奖励一览」。排除普通说明中的同名片段。
            if REWARD_LIST in names:
                self.click_relative(*COORD_REWARD_LIST_CLOSE, after_sleep=0.6)
                self.log_info("每日领奖：200 档已领取，关闭奖励一览。")
                return
            if any(re.fullmatch(r"200档?(?:今日)?已领取", name) for name in names):
                self.log_info("每日领奖：200 档显示已领取。")
                return
            if not blank_closed and self._handle_blank(texts):
                blank_closed = True
                self.log_info("每日领奖：已关闭提示，继续核对 200 档。")
            self.sleep(0.4)
        raise RuntimeError("200 档已点击，未识别到账，待核验")

    def _is_memo_page(self, names):
        return any(
            marker in name
            for name in names
            for marker in (MEMO, "入门指南", "完成度", "剩余时间", CLAIM_ALL)
        )


class DnaClientEntryTask(DnaDailyEntryTask):
    """只负责从云游戏启动页进入大世界，后续交给迷津任务。"""

    stop_at_world = True


class DnaBardPoemClaimTask(_DailyOcrMixin, DnaMenuNavigationMixin, BaseDNATask):
    """ESC 主菜单进入吟游诗集，按「转述见闻 → 见闻报酬」两页依次全部领取并关弹窗。"""

    def run(self):
        deadline = time.time() + BARD_CLAIM_TIMEOUT
        stage = "menu"        # menu -> transcript -> transcript_popup -> reward -> reward_popup
        completed = False
        tile_clicked_at = 0.0
        next_esc = 0.0
        tab_clicked_at = 0.0
        claim_clicked_at = 0.0
        popup_seen = False
        popup_closed_at = 0.0
        while time.time() < deadline:
            texts = self._refresh_texts()
            handled = self._handle_reward_popup(texts)
            if handled:
                self.log_info(
                    "吟游诗集：关闭"
                    + ("空白提示弹窗" if handled == "blank" else "获得物品弹窗")
                )
                if stage in ("transcript_popup", "reward_popup"):
                    popup_seen = True
                    popup_closed_at = time.time()
                continue
            is_menu, menu_items = self.scan_main_menu_items()

            if stage == "menu":
                if is_menu:
                    now = time.time()
                    if now - tile_clicked_at < 2.2:
                        self.sleep(0.4)
                        continue
                    tile = next(
                        (item for item in menu_items if item.name.strip() == BARD_TILE),
                        None,
                    )
                    if tile is not None:
                        self.log_info("吟游诗集：点击主菜单瓦片")
                        self.click_box_random(tile, after_sleep=1.5)
                    else:
                        self.log_info("吟游诗集：主菜单没读到瓦片文字，按固定坐标点击")
                        self.click_ui_coord(COORD.BARD_TILE, name="bard_menu_tile",
                                            after_sleep=1.5)
                    tile_clicked_at = time.time()
                    continue
                if self._is_bard_page(texts):
                    stage = "transcript"
                    tab_clicked_at = 0.0
                    continue
                now = time.time()
                # 刚点完瓦片给页面留加载时间，别立刻 ESC 把它退掉
                if now - tile_clicked_at < 4.0:
                    self.sleep(0.4)
                    continue
                if now >= next_esc:
                    self._open_menu()
                    next_esc = time.time() + 1.2
                else:
                    self.sleep(0.4)
                continue

            if is_menu:
                # 中途意外退回主菜单：重新点瓦片进入
                stage = "menu"
                continue

            if stage == "transcript":
                if not self._is_bard_transcript_page(texts):
                    if self._click_bard_tab(texts, BARD_TAB_TRANSCRIPT,
                                            COORD.BARD_TAB_TRANSCRIPT,
                                            "bard_tab_transcript", tab_clicked_at):
                        tab_clicked_at = time.time()
                    else:
                        self.sleep(0.4)
                    continue
                claim_box = self._find_bard_claim_button(texts)
                if claim_box is not None:
                    self.log_info("吟游诗集：转述见闻点击全部领取")
                    self.click_box_random(claim_box, after_sleep=1.2)
                else:
                    self.log_info("吟游诗集：转述见闻未读到全部领取文字，按固定坐标点击")
                    self.click_ui_coord(COORD.BARD_CLAIM_ALL,
                                        name="bard_transcript_claim_all",
                                        after_sleep=1.2)
                claim_clicked_at = time.time()
                popup_seen = False
                popup_closed_at = 0.0
                stage = "transcript_popup"
                continue

            if stage == "transcript_popup":
                now = time.time()
                if not self._is_bard_transcript_page(texts):
                    # 弹窗还盖着或页面在过渡；超过等待仍认不出页面就不重试领取。
                    if not popup_seen and now - claim_clicked_at >= BARD_NO_POPUP_WAIT:
                        self.claim_pending = True
                        raise RuntimeError("吟游诗集领取后页面未确认")
                    self.sleep(0.4)
                    continue
                if popup_seen:
                    if now - popup_closed_at >= BARD_POPUP_SETTLE:
                        self.log_info("吟游诗集：转述见闻领奖完成")
                        stage = "reward"
                        tab_clicked_at = 0.0
                        continue
                    self.sleep(0.3)
                    continue
                if now - claim_clicked_at >= BARD_NO_POPUP_WAIT:
                    if self._find_bard_claim_button(texts) is not None:
                        self.claim_pending = True
                        raise RuntimeError("吟游诗集领取后页面未确认")
                    self.log_info("吟游诗集：转述见闻已无领取按钮")
                    stage = "reward"
                    tab_clicked_at = 0.0
                    continue
                self.sleep(0.4)
                continue

            if stage == "reward":
                if not self._is_bard_reward_page(texts):
                    if self._click_bard_tab(texts, BARD_TAB_REWARD,
                                            COORD.BARD_TAB_REWARD,
                                            "bard_tab_reward", tab_clicked_at):
                        tab_clicked_at = time.time()
                    else:
                        self.sleep(0.4)
                    continue
                claim_box = self._find_bard_claim_button(texts)
                if claim_box is not None:
                    self.log_info("吟游诗集：见闻报酬点击全部领取")
                    self.click_box_random(claim_box, after_sleep=1.2)
                else:
                    self.log_info("吟游诗集：见闻报酬未读到全部领取文字，按固定坐标点击")
                    self.click_ui_coord(COORD.BARD_CLAIM_ALL,
                                        name="bard_reward_claim_all",
                                        after_sleep=1.2)
                claim_clicked_at = time.time()
                popup_seen = False
                popup_closed_at = 0.0
                stage = "reward_popup"
                continue

            if stage == "reward_popup":
                now = time.time()
                if not self._is_bard_reward_page(texts):
                    if not popup_seen and now - claim_clicked_at >= BARD_NO_POPUP_WAIT:
                        self.claim_pending = True
                        raise RuntimeError("吟游诗集领取后页面未确认")
                    self.sleep(0.4)
                    continue
                if popup_seen:
                    if now - popup_closed_at >= BARD_POPUP_SETTLE:
                        self.log_info("吟游诗集：已关闭领取弹窗，领奖完成")
                        completed = True
                        break
                    self.sleep(0.3)
                    continue
                if now - claim_clicked_at >= BARD_NO_POPUP_WAIT:
                    if self._find_bard_claim_button(texts) is not None:
                        self.claim_pending = True
                        raise RuntimeError("吟游诗集领取后页面未确认")
                    self.log_info("吟游诗集：确认当前无领取按钮")
                    completed = True
                    break
                self.sleep(0.4)
                continue

        if not completed:
            self.log_info("吟游诗集：超时未完成领奖")
            raise RuntimeError("吟游诗集领奖超时")
        self.info_set("bard_claimed", True)
        self.log_info("吟游诗集：ESC 返回主菜单")
        if not self._ensure_main_menu(time.time() + 20):
            raise RuntimeError("吟游诗集：未能回到主菜单")

    def _is_bard_page(self, texts):
        if self._find_bard_claim_button(texts) is not None:
            return True
        return any(
            marker in item.name for item in texts for marker in BARD_PAGE_MARKERS
        )

    def _is_bard_transcript_page(self, texts):
        return any(
            marker in item.name for item in texts for marker in BARD_TRANSCRIPT_MARKERS
        )

    def _is_bard_reward_page(self, texts):
        if self._is_bard_transcript_page(texts):
            return False
        return any(
            marker in item.name for item in texts for marker in BARD_REWARD_MARKERS
        )

    def _find_bard_tab(self, texts, label):
        width = self.width or 1600
        height = self.height or 900
        for item in texts:
            name = "".join(str(item.name).split())
            if label not in name:
                continue
            cx = (item.x + item.width / 2.0) / width
            cy = (item.y + item.height / 2.0) / height
            if 0.08 <= cx <= 0.55 and cy <= 0.09:
                return item
        return None

    def _click_bard_tab(self, texts, label, coord, name, last_clicked_at):
        now = time.time()
        if now - last_clicked_at < BARD_TAB_RETRY:
            return False
        tab = self._find_bard_tab(texts, label)
        if tab is not None:
            self.log_info(f"吟游诗集：点击「{label}」页签")
            self.click_box_random(tab, after_sleep=1.0)
        else:
            self.log_info(f"吟游诗集：未读到「{label}」页签文字，按固定坐标点击")
            self.click_ui_coord(coord, name=name, after_sleep=1.0)
        return True

    def _find_bard_claim_button(self, texts):
        # 右下角按键提示「Space 全部领取」也含这四个字，只认下方中间的金色按钮
        return self._find_text_box(texts, CLAIM_ALL, exact=True,
                                   min_x=0.30, max_x=0.70,
                                   min_y=0.60, max_y=0.92)


class DnaGuildClaimTask(_DailyOcrMixin, DnaMenuNavigationMixin, BaseDNATask):
    """从大世界 ESC 主菜单进入协会任务，逐个领取考察奖励和 1500 活跃礼物盒。"""

    def run(self):
        deadline = time.time() + 180
        stage = "enter"       # enter -> badge -> tabs -> gift -> leave
        done = False
        current_tab = "daily"
        tab_synced = False
        tab_scrolls = 0
        tile_clicked_at = 0.0
        next_action_at = 0.0
        badge_clicked_at = 0.0
        gift_tries = 0
        gift_clicked_at = 0.0
        gift_awaiting_popup = False
        gift_cooldown_until = 0.0
        unknown_since = 0.0
        while time.time() < deadline:
            texts = self._refresh_texts()
            names = self._names(texts)
            handled = self._handle_reward_popup(texts)
            if handled:
                self.log_info(
                    "协会领奖：关闭"
                    + ("空白提示弹窗" if handled == "blank" else "获得物品弹窗")
                )
                if gift_awaiting_popup:
                    gift_awaiting_popup = False
                    gift_cooldown_until = time.time() + 0.8
                unknown_since = 0.0
                continue

            if stage == "leave":
                done = True
                break

            is_menu, menu_items = self.scan_main_menu_items()
            if is_menu:
                unknown_since = 0.0
                now = time.time()
                if now - tile_clicked_at < 2.2:
                    self.sleep(0.4)
                    continue
                tile = next(
                    (item for item in menu_items if item.name.strip() == GUILD_TILE),
                    None,
                )
                if tile is not None:
                    self.log_info("协会领奖：点击主菜单「协会」瓦片")
                    self.click_box_random(tile, after_sleep=1.5)
                else:
                    self.log_info("协会领奖：主菜单没读到协会瓦片文字，按固定坐标点击")
                    self.click_ui_coord(COORD.GUILD_TILE, name="guild_menu_tile",
                                        after_sleep=1.5)
                tile_clicked_at = time.time()
                if stage == "enter":
                    stage = "badge"
                elif stage in ("tabs", "gift"):
                    stage = "badge"
                continue

            if self._is_guild_detail_page(names):
                unknown_since = 0.0
                now = time.time()
                if now - badge_clicked_at < 2.0:
                    self.sleep(0.4)
                    continue
                point = self._guild_badge_point(texts)
                self.log_info("协会领奖：点击「本周个人活跃」左侧金色徽章图标")
                self.click_ui_coord(point, name="guild_activity_badge", after_sleep=1.5)
                badge_clicked_at = now
                stage = "badge"
                continue

            if self._is_guild_tasks_page(names):
                unknown_since = 0.0
                if stage in ("enter", "badge"):
                    stage = "tabs"
                    current_tab = "daily"
                    tab_synced = False
                    tab_scrolls = 0
                    gift_tries = 0
                    gift_awaiting_popup = False
                now = time.time()
                if stage == "tabs":
                    if not tab_synced:
                        tab_name = (GUILD_TAB_DAILY if current_tab == "daily"
                                    else GUILD_TAB_WEEKLY)
                        tab_box = self._find_text_box(texts, tab_name, exact=True,
                                                      min_x=0.0, max_x=0.45,
                                                      min_y=0.0, max_y=0.6)
                        self.log_info("协会领奖：切换到" + tab_name)
                        if tab_box is not None:
                            self.click_box_random(tab_box, after_sleep=1.0)
                        else:
                            tab_coord = (COORD.GUILD_DAILY_TAB
                                         if current_tab == "daily"
                                         else COORD.GUILD_WEEKLY_TAB)
                            self.click_ui_coord(tab_coord,
                                                name=f"guild_tab_{current_tab}",
                                                after_sleep=1.0)
                        tab_synced = True
                        tab_scrolls = 0
                        continue
                    claim_box = self._find_guild_claim_button(texts)
                    if claim_box is not None:
                        self.log_info(
                            "协会领奖：领取"
                            + ("每日考察" if current_tab == "daily" else "每周考察")
                            + "任务奖励"
                        )
                        self.click_box_random(claim_box, after_sleep=1.2)
                        continue
                    if tab_scrolls < GUILD_TAB_MAX_SCROLLS:
                        tab_scrolls += 1
                        self.scroll(int((self.width or 1600) * 0.62),
                                    int((self.height or 900) * 0.45), -5)
                        self.sleep(0.8)
                        continue
                    if current_tab == "daily":
                        current_tab = "weekly"
                        tab_synced = False
                        tab_scrolls = 0
                        continue
                    self.log_info("协会领奖：每日考察与每周考察已无可领取奖励，检查 1500 活跃礼物盒")
                    stage = "gift"
                    gift_tries = 0
                    gift_awaiting_popup = False
                    continue

                if stage == "gift":
                    if (gift_awaiting_popup
                            and now - gift_clicked_at < GUILD_GIFT_POPUP_WAIT):
                        self.sleep(0.3)
                        continue
                    gift_awaiting_popup = False
                    if now < gift_cooldown_until:
                        self.sleep(0.3)
                        continue
                    if not self._guild_gift_glowing():
                        self.log_info("协会领奖：1500 活跃礼物盒无发光（灰勾已完成），跳过")
                        stage = "leave"
                        continue
                    if gift_tries >= GUILD_GIFT_MAX_TRIES:
                        self.log_info(
                            f"协会领奖：1500 礼物盒点击 {gift_tries} 次后仍发光，按已处理结束"
                        )
                        stage = "leave"
                        continue
                    gift_tries += 1
                    self.log_info(f"协会领奖：点击 1500 活跃礼物盒（第 {gift_tries} 次）")
                    gift_clicked_at = time.time()
                    self.click_ui_coord(COORD.GUILD_GIFT_1500, name="guild_gift_1500",
                                        after_sleep=1.5)
                    gift_awaiting_popup = True
                    gift_cooldown_until = time.time() + 0.8
                    continue
                continue

            # 未知页面（加载过场、没读到文字的弹窗等）：先等，持续认不出再处理
            now = time.time()
            if not unknown_since:
                unknown_since = now
            if now - unknown_since >= 3.0 and now >= next_action_at:
                if stage in ("enter", "badge"):
                    self.log_info("协会领奖：页面未识别，ESC 退回上层重走")
                    self._open_menu()
                    next_action_at = now + 2.0
                else:
                    self.log_info("协会领奖：页面未识别，点左侧空白尝试关闭弹窗")
                    self.click_relative(0.04, 0.5, after_sleep=0.8)
                    next_action_at = now + 2.5
                unknown_since = 0.0
                continue
            self.sleep(0.4)

        if not done:
            self.log_info("协会领奖：超时未完成领奖")
            raise RuntimeError("协会领奖超时")
        self.info_set("guild_claimed", True)
        self.log_info("协会领奖：ESC 退回主菜单")
        if not self._ensure_main_menu(time.time() + 20):
            raise RuntimeError("协会领奖：未能回到主菜单")

    def _is_guild_detail_page(self, names):
        return any(marker in name for name in names for marker in GUILD_DETAIL_MARKERS)

    def _is_guild_tasks_page(self, names):
        return (
            any(name.strip() in (GUILD_TAB_DAILY, GUILD_TAB_WEEKLY) for name in names)
            or any("协会任务" in name for name in names)
        )

    def _guild_badge_point(self, texts):
        box = self._find_text_box(texts, "本周个人活跃")
        if box is None:
            return COORD.GUILD_ACTIVITY_BADGE
        # 文字左侧约 50px、下方约 42px 是金色徽章图标中心（1600x900 基准）；
        # 用户强调不能点「本周个人活跃」文字本身。
        width = self.width or 1600
        height = self.height or 900
        x = box.x * 1600.0 / width - 50
        y = box.y * 900.0 / height + 42
        return (max(8, int(round(x))), max(8, int(round(y))))

    def _find_guild_claim_button(self, texts):
        width = self.width or 1600
        height = self.height or 900
        candidates = []
        for item in texts:
            if item.name.strip() != GUILD_CLAIM_BUTTON:
                continue
            cx = (item.x + item.width / 2.0) / width
            cy = (item.y + item.height / 2.0) / height
            # 排除右下角「Space 全部领取」提示，只认任务行右侧的「领取」按钮
            if cx >= 0.45 and cy <= 0.80:
                candidates.append(item)
        if not candidates:
            return None
        return min(candidates, key=lambda item: (item.y, item.x))

    def _guild_gift_glowing(self):
        try:
            frame = self.next_frame()
        except Exception:
            frame = self.frame
        if frame is None:
            return False
        box = self.screen_box("GUILD_GIFT_1500_AREA")
        height, width = frame.shape[:2]
        x0 = max(0, int(box.x))
        y0 = max(0, int(box.y))
        x1 = min(width, int(box.x + box.width))
        y1 = min(height, int(box.y + box.height))
        if x1 - x0 < 8 or y1 - y0 < 8:
            return False
        return _gift_region_glowing(frame[y0:y1, x0:x1])
