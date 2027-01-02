"""蓝色星原（AP）周常任务：往厄残影与星协集会 · 危机讨伐。

两者都是独立的一次性任务（暂不接入每日流程）：

* :class:`WeeklyWangeTask` 往厄残影：先在委托页「往厄残影」卡片读取本周剩余次数（0 次直接跳过），
  进入委托 → 地区委托 → 往厄残影，选择三个副本之一与 I~VI 难度，按剩余次数与体力反复挑战；
  每次领取固定消耗 40 体力、无多倍，进入与战斗沿用委托每日。
* :class:`WeeklyCrisisTask` 危机讨伐：进入委托 → 星协集会 → 危机讨伐，直接读取界面
  右上角的异辉晶钥石（每周 5 枚）与晶钥石（每周 10 枚）数量；常驻目标在晶钥石 ≥3 时
  以 3 倍领取并重复，异辉晶钥石限时本（列表最上面两个）每周各打一次，倍率按周交替
  （基准周 3+2，隔周 2+3）。打过一次的副本会沉到列表底部，选本时自动上下滚动查找。

页面识别以 OCR 为主（模板只作为快速路径），因为周常页面没有上游模板。
"""

from __future__ import annotations

import re
from typing import ClassVar

import cv2
import numpy as np
from gpcore import CannotFindException, find_boxes_by_name

from garden_pilot.ap.engine.combat import Combat
from garden_pilot.ap.engine.core.detector.ocr_detector import OcrDetector
from garden_pilot.ap.engine.data.feature_list import FeatureList
from garden_pilot.ap.engine.data.page import (
    Page,
    page_commission,
    page_commission_crisis,
    page_commission_star,
    page_commission_wange,
    page_main,
)
from garden_pilot.ap.engine.icons import Icons
from garden_pilot.ap.engine.image.button_detector import ButtonThresholds
from garden_pilot.ap.engine.interaction.mouse import InputFocusError
from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
    AUTO_OPTION_GRACE_SECONDS,
    CHEST_CLAIM_BOX,
    CHEST_CLAIM_BUTTON,
    CHEST_DIALOG_BUTTONS_BOX,
    CHEST_POWER_BOX,
    COMMISSION_OBJECTIVE_BOX,
    COMMISSION_RETURN_BOX,
    COMMISSION_RETURN_BUTTON,
    COMMISSION_START_BOX,
    COMMISSION_START_BUTTON,
    DIFFICULTY_KEY,
    DIFFICULTY_LABELS,
    DUNGEON_REWARD_TERMS,
    MAX_DIFFICULTY_CLICKS,
    TEST_MODE_KEY,
    CommissionDailyTask,
    _compact_text,
)
from garden_pilot.ap.settings import crisis_limited_multipliers

# ── 周常配置键（与 ap/runtime.py 的 task_configs 对应） ──
WANGE_TARGET_KEY = "选择副本"
WANGE_IN_GAME_AUTO_KEY = "使用游戏内自动战斗"
CRISIS_TARGET_KEY = "常驻目标"
CRISIS_LIMITED_ONE_KEY = "限时目标一"
CRISIS_LIMITED_TWO_KEY = "限时目标二"
CRISIS_IN_GAME_AUTO_KEY = "使用游戏内自动战斗"
CRISIS_TEST_MODE_KEY = "测试模式（不消耗道具）"
# 测试选项：打完在奖励领取界面点「不领取结算」，不消耗体力/次数/异辉晶钥石/晶钥石。
WEEKLY_NO_CLAIM_TEST_KEY = "测试模式（不领取奖励）"
# 没打过的副本没有自动战斗选项：_enter_weekly_battle 返回该标记表示已进本但无自动战斗。
AUTO_UNAVAILABLE = "unavailable"
# 关卡内左上角目标 OCR（「前往调查 0/1」「宝箱」等；后续击败首领可能变化）。
DUNGEON_OBJECTIVE_TERMS: tuple[str, ...] = (
    "前往调查",
    "调查",
    "宝箱",
    "领取奖励",
    "领取任务奖励",
    "开启宝箱",
    "打开宝箱",
)

# 只读弹窗正文，不把下方的确认按钮和「不再提示」复选框当作授权。
WEEKLY_DIALOG_BOX = (0.28, 0.365, 0.72, 0.494)
WEEKLY_DIALOG_TEXT = {
    "入场": re.compile(r"(?:是否|确认|确定)(?:要)?(?:开始|进入|进行)(?:本次|该|当前)?(?:副本)?挑战"),
    "放弃领奖": re.compile(r"(?:是否|确认|确定)(?:要)?(?:放弃领取|放弃|不领取)(?:本次|本场)?(?:结算奖励|奖励|结算)"),
    "跳过剧情": re.compile(r"(?:是否|确认|确定)(?:要)?跳过(?:本段|当前|这段)?(?:剧情|动画|对话|演出)"),
}

# 往厄残影三个副本（1920x1080 实测底部三张卡片，以副本名选择）。
WANGE_STAGES: tuple[str, ...] = ("暗焰兽", "双翼之舞", "灾陨者")
WANGE_STAGE_CLICK_BOXES: dict[str, tuple[float, float, float, float]] = {
    "暗焰兽": (0.06, 0.86, 0.20, 0.945),
    "双翼之舞": (0.215, 0.86, 0.355, 0.945),
    "灾陨者": (0.375, 0.86, 0.515, 0.945),
}
WANGE_GROUP = "weekly_wange"
WANGE_DEFAULT_COST = 40
WANGE_TIERS = 6
# 往厄残影详情页（1920x1080 实测）：顶部本周剩余次数、右侧副本标题与消耗、单人挑战按钮。
PAGE_TITLE_BOX = (0.008, 0.008, 0.135, 0.080)
WANGE_REMAIN_BOX = (0.700, 0.022, 0.860, 0.075)
# 委托页「往厄残影」卡片上的「本周剩余：3/3」（1920x1080 归一化，用于次数用完时直接跳过）。
WANGE_CARD_REMAIN_BOX = (0.740, 0.440, 0.885, 0.525)
WANGE_TITLE_BOX = (0.720, 0.210, 0.940, 0.320)
# 往厄残影顶部体力读数比委托每日略宽（实测数字右沿到 1763px）。
WANGE_POWER_BOX = (0.860, 0.022, 0.925, 0.062)
WANGE_COST_BOX = (0.715, 0.562, 0.825, 0.598)
WANGE_SOLO_BOX = (0.850, 0.822, 0.966, 0.859)
WANGE_SOLO_BUTTON = ButtonThresholds.for_dark_button(
    require_backdrop=True,
    min_backdrop_ratio=0.75,
    center_x_range=(0.1, 0.9),
    box_name="wange_solo",
)
# 往厄残影难度条为蓝色胶囊，选中档是深蓝圆环（与委托每日的金色档不同）。
WANGE_DIFFICULTY_Y = 374 / 1080
WANGE_DIFFICULTY_CENTERS: tuple[float, ...] = tuple(
    x / 1920 for x in (1452.0, 1518.4, 1584.8, 1651.2, 1717.6, 1784.0)
)
WANGE_RING_MIN_PIXELS = 150
WANGE_MAX_RUNS = 10
# 详情页右侧三条挑战条件（完成委托 / 时间条件1 / 时间条件2）前的星形图标中心（1920x1080 实测 1420,447/493/539）。
# 未点亮为中性灰星形；三颗星全亮表示该难度已完成。
WANGE_STAR_CENTERS: tuple[tuple[float, float], ...] = (
    (1420 / 1920, 447 / 1080),
    (1420 / 1920, 493 / 1080),
    (1420 / 1920, 539 / 1080),
)

# 星协集会 · 危机讨伐。
CRISIS_PERMANENT: tuple[str, ...] = (
    "白费了阳光",
    "别惊扰太多",
    "拿蝶练手",
    "别怪我没拦着",
    "外围清扫",
    "顺便采点草",
    "太烫了，但我想吃",
    "暗焰兽太坏了",
    "卷土重来",
    "……本来想捡海草",
)
# 异辉晶钥石限时本：默认列表最上面两个（拿它们热身 / 已确认目标），每周各打一次；
# 倍率按周交替（本周 3+2、下周 2+3，见 settings.crisis_limited_multipliers），
# 每周一发放 5 枚异辉晶钥石；名称留空跳过。下表为基准周（3+2）对应的键与倍率。
CRISIS_BLUE_STONE_NAME = "异辉晶钥石"
CRISIS_YELLOW_STONE_NAME = "晶钥石"
CRISIS_LIMITED_DEFAULT_NAMES: tuple[str, str] = ("拿它们热身", "已确认目标")
CRISIS_LIMITED_MULTIPLIERS: tuple[tuple[str, int], ...] = (
    (CRISIS_LIMITED_ONE_KEY, 3),
    (CRISIS_LIMITED_TWO_KEY, 2),
)
CRISIS_LIMITED_KEYS: tuple[str, str] = (CRISIS_LIMITED_ONE_KEY, CRISIS_LIMITED_TWO_KEY)
# 奖励领取界面（与委托每日共用）：左侧「不领取结算」按钮与右侧「领取结算」相对。
CHEST_NO_CLAIM_BOX = (0.520, 0.673, 0.625, 0.714)
CHEST_NO_CLAIM_BUTTON = COMMISSION_RETURN_BUTTON.with_(box_name="commission_no_claim")
CRISIS_STAR_CARD_BOX = (0.55, 0.62, 0.82, 0.80)
CRISIS_BLUE_BOX = (0.746, 0.024, 0.788, 0.062)
CRISIS_YELLOW_BOX = (0.842, 0.024, 0.890, 0.062)
CRISIS_LIST_BOX = (0.12, 0.155, 0.55, 0.86)
CRISIS_TITLE_BOX = (0.600, 0.155, 0.880, 0.290)
CRISIS_SOLO_BOX = (0.745, 0.795, 0.820, 0.845)
CRISIS_SOLO_BUTTON = ButtonThresholds.for_dark_button(
    require_backdrop=True,
    min_backdrop_ratio=0.75,
    center_x_range=(0.1, 0.9),
    center_y_range=(0.02, 0.98),
    min_center_ratio=0.40,
    box_name="crisis_solo",
)
CRISIS_PERMANENT_MULTIPLIER = 3
CRISIS_PERMANENT_COST = 3
CRISIS_MAX_RUNS = 10
# 危机讨伐领奖后的两页（1920x1080 实测相对坐标）：
# ① MVP 展示页：右上区域有「MVP」字样（结算页的 MVP 在左侧），点左侧空白处一次进入结算页；
# ② 战斗结算页：右下角「返回」按钮，点击后回到危机讨伐选择页（不是副本详情页）。
CRISIS_MVP_BOX = (0.60, 0.20, 0.95, 0.45)
CRISIS_MVP_BLANK_POINT = (0.22, 0.62)
CRISIS_RESULTS_RETURN_BOX = (0.75, 0.80, 0.98, 0.95)


# ── 文本与识别辅助 ──
def _norm_text(text) -> str:
    """去掉标点与空白，只保留文字和数字，用于 OCR 结果归一化比较。"""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", str(text or ""))


def _parse_fraction(text) -> tuple[int, int] | None:
    match = re.search(r"(\d{1,3})\s*[/／]\s*(\d{1,3})", str(text or ""))
    if not match:
        return None
    return int(match[1]), int(match[2])


def _crisis_count(text: str, limit: int) -> int | None:
    match = re.fullmatch(rf"\s*([0-9]{{1,2}})\s*[/／]\s*{limit}\s*", text)
    if match and int(match[1]) <= limit:
        return int(match[1])
    return None


def _name_matchers(name: str) -> list:
    """副本名 OCR 匹配：允许前后省略号与逗号写法差异（如「……本来想捡海草」）。"""
    parts = [part for part in re.split(r"[，,、\s]+", name) if part]
    body = r"[，,\s]*".join(re.escape(part) for part in parts)
    return [re.compile(r"^[.…。·\s]*" + body + r"[.…。·\s]*$")]


def _ocr_join(task, frame, bounds) -> str:
    if frame is None:
        return ""
    boxes = task.ocr(box=task.box_of_screen(*bounds), frame=frame)
    return " ".join(str(getattr(box, "name", "") or "") for box in boxes)


def _name_in_text(text: str, name: str) -> bool:
    target = _norm_text(name)
    return bool(target and target in _norm_text(text))


def _difficulty_label(level: int) -> str:
    if 1 <= level <= len(DIFFICULTY_LABELS):
        return DIFFICULTY_LABELS[level - 1]
    return str(level)


class WeeklyBaseTask(CommissionDailyTask):
    """周常任务公共部分：周常页面的 OCR 识别与路由。"""

    def _on_commission_star(self, frame) -> bool:
        if frame is None:
            return False
        if self.find_one(FeatureList.commission_star_check, frame=frame):
            return True
        return _name_in_text(_ocr_join(self, frame, CRISIS_STAR_CARD_BOX), "危机讨伐")

    def _on_wange_page(self, frame) -> bool:
        if frame is None:
            return False
        if self.find_one(FeatureList.commission_wange_check, frame=frame):
            return True
        if not _name_in_text(_ocr_join(self, frame, PAGE_TITLE_BOX), "往厄残影"):
            return False
        if _parse_fraction(_ocr_join(self, frame, WANGE_REMAIN_BOX)) is None:
            return False
        return self._single_challenge_button(frame) is not None

    def _on_crisis_page(self, frame) -> bool:
        if frame is None:
            return False
        if self.find_one(FeatureList.commission_crisis_check, frame=frame):
            return True
        if not _name_in_text(_ocr_join(self, frame, PAGE_TITLE_BOX), "危机讨伐"):
            return False
        if _parse_fraction(_ocr_join(self, frame, CRISIS_BLUE_BOX)) is None and _parse_fraction(
            _ocr_join(self, frame, CRISIS_YELLOW_BOX)
        ) is None:
            return False
        return self._single_challenge_button(frame) is not None

    def _ui_page_appear_in_frame(self, page, frame=None) -> bool:
        target = Page.get(page)
        if target in (page_commission_star, page_commission_wange, page_commission_crisis):
            current = frame if frame is not None else self.frame
            if target is page_commission_star and self._on_commission_star(current):
                return True
            if target is page_commission_wange and self._on_wange_page(current):
                return True
            if target is page_commission_crisis and self._on_crisis_page(current):
                return True
        return super()._ui_page_appear_in_frame(target, frame)

    def _weekly_dungeon_visible(self, frame, page) -> bool:
        """关卡内目标文字出现且不在详情/列表页（用于识别已进本但无自动战斗选项）。"""
        if frame is None or self._ui_page_appear_in_frame(page, frame):
            return False
        text = _ocr_join(self, frame, COMMISSION_OBJECTIVE_BOX)
        return any(term in _norm_text(text) or term in text for term in DUNGEON_OBJECTIVE_TERMS)

    def _dialog_kind(self, frame) -> str:
        text = _norm_text(_ocr_join(self, frame, WEEKLY_DIALOG_BOX))
        return next((kind for kind, pattern in WEEKLY_DIALOG_TEXT.items() if pattern.fullmatch(text)), "")

    def _skip_popup_target(self, frame):
        # 通用跳剧情逻辑也能命中带复选框的确认弹窗，不能绕过周常正文核验。
        target = super()._skip_popup_target(frame)
        if target is not None and self._dialog_kind(frame) != "跳过剧情":
            raise RuntimeError("周常弹窗内容无法确认为跳过剧情，已停止操作。")
        return target

    def _weekly_dialog(self, frame, expected: str, previous: str) -> str:
        """先于背景按钮处理弹窗。同一弹窗持续出现时不重复点击。"""
        resolved = self._resolve_confirm_target(frame)
        if resolved is None:
            return ""
        action, button = resolved
        if action == "checkbox":
            button = self.find_confirm_button(frame)
        if action == "ambiguous" or not button:
            raise RuntimeError("周常弹窗按钮状态不明确，已停止操作。")
        kind = self._dialog_kind(frame)
        if not kind or kind not in (expected, "跳过剧情"):
            raise RuntimeError("周常弹窗内容与当前操作不符，未点击确认，请手动核对。")
        if kind != previous:
            # 直接点已经核验的按钮，保留「不再提示」原状。
            if self.click(button) is False:
                raise RuntimeError(f"周常{kind}弹窗点击失败，已停止操作。")
            self.log_info(f"已确认周常{kind}弹窗")
        return kind

    def _enter_weekly_battle(self, page, names, group=None):
        """进入副本；返回自动战斗选项状态。

        - ``True`` / ``False``：已到编队/关卡内且检测到自动战斗开关（开/关）；
        - ``AUTO_UNAVAILABLE``：已进入关卡，但该副本没有自动战斗选项（没打过的副本）；
        - ``None``：超时未进入。
        额外处理确认弹窗与未通关副本（无自动战斗选项）。
        """
        self.ui_ensure(page)
        scroll_box = self.scroll_box
        title_box = self.box_of_screen(*self._commission_title_box())
        listing = self._resolve_detector(OcrDetector(match=names, box=scroll_box))
        desired = self._difficulty_target(group)
        tier_count = self._difficulty_tier_count(group)
        difficulty_clicks = 0
        next_difficulty_click = 0.0
        difficulty_missing_since = None
        next_input = 0.0
        solo_clicked_at = None
        start_clicked_at = None
        loading_after_start = False
        dungeon_seen_at = None
        dialog = ""
        for frame in self.loop(150):
            if frame is None:
                continue
            if self.is_loading_screen(frame):
                if start_clicked_at is not None or solo_clicked_at is not None:
                    loading_after_start = True
                continue
            last_click = start_clicked_at if start_clicked_at is not None else solo_clicked_at
            requested = last_click is not None and self.active_time() - last_click <= 10 and not loading_after_start
            dialog = self._weekly_dialog(frame, "入场" if requested else "", dialog)
            if dialog:
                continue
            if self._handle_skip_animation(frame):
                continue
            if self._handle_bond_level_up(frame):
                continue
            initial_auto = self._game_auto_combat_enabled(frame)
            if initial_auto is not None:
                return initial_auto
            if solo_clicked_at is not None or start_clicked_at is not None:
                # 没打过的副本没有自动战斗选项：开始挑战后看到关卡目标（或加载完成且已离开详情页）即算进本；
                # 进本后先等图标宽限 AUTO_OPTION_GRACE_SECONDS 秒（每帧仍先检测图标），
                # 仍未出现才按未通关副本走脚本战斗。
                in_dungeon = self._weekly_dungeon_visible(frame, page) or (
                    start_clicked_at is not None
                    and loading_after_start
                    and self.active_time() - start_clicked_at >= 2.0
                    and not self._ui_page_appear_in_frame(page, frame)
                    and not self.find_button(
                        self.box_of_screen(*COMMISSION_START_BOX),
                        frame=frame,
                        thresholds=COMMISSION_START_BUTTON,
                    )
                )
                if in_dungeon and dungeon_seen_at is None:
                    dungeon_seen_at = self.active_time()
                if dungeon_seen_at is not None:
                    if self.active_time() - dungeon_seen_at < AUTO_OPTION_GRACE_SECONDS:
                        continue
                    self.log_info("未检测到自动战斗选项（未通关副本），使用脚本战斗。")
                    return AUTO_UNAVAILABLE
            if self.active_time() < next_input:
                continue
            if box := self.find_button(
                self.box_of_screen(*COMMISSION_START_BOX),
                frame=frame,
                thresholds=COMMISSION_START_BUTTON,
            ):
                if self.click(box) is False:
                    raise RuntimeError("周常开始挑战点击失败，已停止入场。")
                start_clicked_at = self.active_time()
                loading_after_start = False
                next_input = self.active_time() + 0.8
                continue
            if self.ocr(match=names, box=title_box, frame=frame) and (
                button := self._single_challenge_button(frame)
            ):
                if desired:
                    selected = self.selected_difficulty(frame, group)
                    if selected is None:
                        if difficulty_missing_since is None:
                            difficulty_missing_since = self.active_time()
                        elif self.active_time() - difficulty_missing_since >= 5:
                            raise RuntimeError(
                                f"未能识别难度条，无法切换到难度 {_difficulty_label(desired)}，已停止。"
                            )
                        continue
                    difficulty_missing_since = None
                    if selected != desired:
                        if self.active_time() >= next_difficulty_click:
                            if difficulty_clicks >= MAX_DIFFICULTY_CLICKS:
                                raise RuntimeError(
                                    f"未能切换到难度 {_difficulty_label(desired)}（可能尚未解锁），已停止。"
                                )
                            self.log_info(
                                f"难度切换：当前 {_difficulty_label(selected)}，"
                                f"选择 {_difficulty_label(desired)}"
                            )
                            self._click_difficulty(tier_count, desired)
                            difficulty_clicks += 1
                            next_difficulty_click = self.active_time() + 1.0
                        continue
                    difficulty_missing_since = None
                if self.click(button) is False:
                    raise RuntimeError("周常单人挑战点击失败，已停止入场。")
                solo_clicked_at = self.active_time()
                start_clicked_at = None
                loading_after_start = False
                next_input = self.active_time() + 0.8
                continue
            if self._ui_page_appear_in_frame(page, frame) and (
                result := self.detect_with_scroll(
                    detector=listing,
                    box=scroll_box,
                    scroll_count=10,
                    visible=lambda current: self._ui_page_appear_in_frame(page, current),
                    raise_if_not_found=False,
                )
            ):
                self.click(result)
                next_input = self.active_time() + 0.8
                continue

    @staticmethod
    def _auto_confirmed(use_game_auto: bool, initial_auto) -> bool:
        """游戏内自动战斗是否已确认开启（无自动战斗选项时为 False）。"""
        return bool(use_game_auto) and initial_auto is True

    @staticmethod
    def _need_script_fight(use_game_auto: bool, initial_auto) -> bool:
        """是否需要脚本战斗：未选游戏内自动，或未通关副本没有自动战斗选项。"""
        return (not use_game_auto) or initial_auto is AUTO_UNAVAILABLE

    # 没有自动战斗选项的保底走位/战斗/开箱弹窗 OCR（_fight_commission、_approach_chest、
    # _chest_dialog_buttons、_battle_results_return）统一在 CommissionDailyTask 基类中，周常直接继承。

    def _decline_reward(self, auto_confirmed: bool) -> bool:
        """战斗结束后选「不领取结算」并回到副本页，返回是否已回到副本页。

        实测流程：击败首领后回到场地（左上目标「打开宝箱，领取任务奖励」，画面有宝箱
        标记）→ 走向宝箱按 F 打开「打开宝箱」弹窗 → 点「不领取结算」→ 跳过过场 →
        结算页（BATTLE RESULTS）点「返回」→ 副本详情页。
        """
        clicked = False
        next_click = 0.0
        next_return = 0.0
        dialog = ""
        next_interact = 0.0
        error = TimeoutError("结算界面未确认「不领取结算」。")
        for frame in self.loop(300, raise_if_time_out=error):
            if frame is None:
                continue
            if self.is_loading_screen(frame):
                continue
            dialog = self._weekly_dialog(frame, "放弃领奖" if clicked else "", dialog)
            if dialog or self._handle_skip_animation(frame):
                continue
            if clicked:
                if self._back_on_commission_page(frame):
                    return True
                if self.active_time() >= next_return:
                    if box := self._battle_results_return(frame):
                        self._record_phase("委托返回")
                        self.click(box)
                        next_return = self.active_time() + 0.6
                continue
            enabled = self._game_auto_combat_enabled(frame)
            if enabled is not None:
                self._record_phase("委托战斗")
                if enabled:
                    auto_confirmed = True
                elif not auto_confirmed:
                    self.send_key("f1")
                self.sleep(self.once_sleep_time)
                continue
            if self.active_time() >= next_click:
                if box := self._chest_dialog_buttons(frame)[0]:
                    self._record_phase("委托结算")
                    self.info_set("不领取测试", "选择不领取结算")
                    if self.click(box) is not False:
                        clicked = True
                    next_click = self.active_time() + 0.8
                    continue
            if box := self._battle_results_return(frame):
                # 弹窗已被手动处理、只剩结算页时也点「返回」回到副本页。
                if self.active_time() >= next_return:
                    self.click(box)
                    next_return = self.active_time() + 0.6
                continue
            if self.active_time() >= next_interact:
                # 没有自动战斗选项（未通关副本）：朝「打开宝箱」标记走位并交互。
                self._approach_chest(frame)
                next_interact = self.active_time() + 0.2
        return False


class WeeklyWangeTask(WeeklyBaseTask):
    """往厄残影：逻辑同日常委托，三个副本 + I~VI 难度 + 本周剩余次数。"""

    sub_task_default_config: ClassVar[dict] = {
        WANGE_TARGET_KEY: WANGE_STAGES[0],
        DIFFICULTY_KEY: 0,
        WANGE_IN_GAME_AUTO_KEY: False,
        TEST_MODE_KEY: False,
        WEEKLY_NO_CLAIM_TEST_KEY: False,
    }
    sub_task_config_description: ClassVar[dict] = {
        WANGE_TARGET_KEY: "往厄残影三个副本之一，进入详情页后先切换到该副本。",
        DIFFICULTY_KEY: "进入副本前在难度条选择 I~VI（0 为不指定，保持游戏内当前难度）。",
        WANGE_IN_GAME_AUTO_KEY: "关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励。",
        WEEKLY_NO_CLAIM_TEST_KEY: "测试选项：打完在奖励领取界面选择「不领取结算」，不消耗体力与本周次数。",
    }
    sub_task_config_type: ClassVar[dict] = {
        WANGE_TARGET_KEY: {"type": "drop_down", "options": list(WANGE_STAGES)},
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "往厄残影"
        self.icon = Icons.Task
        self.description = self.tr(
            "在委托 → 地区委托 → 往厄残影中选择副本与难度，按本周剩余次数与体力挑战；"
            "每次领取固定消耗 40 体力，无多倍。"
        )

    # ── 难度条：蓝色胶囊 + 深蓝选中圆环 ──
    def _difficulty_tier_count(self, group) -> int:
        if group == WANGE_GROUP:
            return WANGE_TIERS
        return super()._difficulty_tier_count(group)

    def _difficulty_target(self, group) -> int:
        if group != WANGE_GROUP:
            return 0
        raw = (self.config or {}).get(DIFFICULTY_KEY, 0)
        if isinstance(raw, bool):
            return 0
        try:
            level = int(raw)
        except (TypeError, ValueError):
            return 0
        if level <= 0:
            return 0
        return min(level, WANGE_TIERS)

    def _click_difficulty(self, tier_count: int, level: int) -> None:
        if tier_count == WANGE_TIERS:
            self.click(WANGE_DIFFICULTY_CENTERS[level - 1], WANGE_DIFFICULTY_Y)
            return
        super()._click_difficulty(tier_count, level)

    @staticmethod
    def selected_difficulty(frame, group) -> int | None:
        if group != WANGE_GROUP:
            return CommissionDailyTask.selected_difficulty(frame, group)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if height < 2 or width < 2:
            return None
        cy = int(round(height * WANGE_DIFFICULTY_Y))
        y0, y1 = max(0, cy - 16), min(height, cy + 16)
        scores: list[int] = []
        for center in WANGE_DIFFICULTY_CENTERS:
            cx = int(round(width * center))
            roi = frame[y0:y1, max(0, cx - 22) : min(width, cx + 22), :3]
            if roi.size == 0 or getattr(roi, "ndim", 0) != 3 or roi.shape[2] < 3:
                return None
            blue = roi[..., 0].astype(np.int16)
            green = roi[..., 1].astype(np.int16)
            red = roi[..., 2].astype(np.int16)
            # 选中档圆环为深蓝（蓝通道明显高于红、整体偏暗），其余档为白色文字/锁。
            ring = (blue > red + 35) & (blue < 175) & (blue > 80) & (red < 110)
            scores.append(int(ring.sum()))
        best = max(range(len(scores)), key=lambda index: scores[index])
        if scores[best] < WANGE_RING_MIN_PIXELS or any(
            scores[index] * 2 >= scores[best] for index in range(len(scores)) if index != best
        ):
            return None
        return best + 1

    @staticmethod
    def locked_difficulty_tiers(frame) -> list[int]:
        """识别难度条上被锁定的档位（1 起）。

        锁定档位显示白色实心锁图标（15x21 像素左右的连通块），未锁定档位是细笔画罗马数字或
        选中档的圆环弧线，按白色连通块的宽高与面积即可区分。
        """
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return []
        height, width = frame.shape[:2]
        if height < 2 or width < 2:
            return []
        cy = int(round(height * WANGE_DIFFICULTY_Y))
        y0, y1 = max(0, cy - 16), min(height, cy + 16)
        locked: list[int] = []
        for index, center in enumerate(WANGE_DIFFICULTY_CENTERS):
            cx = int(round(width * center))
            roi = frame[y0:y1, max(0, cx - 22) : min(width, cx + 22), :3]
            if roi.size == 0 or getattr(roi, "ndim", 0) != 3 or roi.shape[2] < 3:
                continue
            blue = roi[..., 0].astype(np.int16)
            green = roi[..., 1].astype(np.int16)
            red = roi[..., 2].astype(np.int16)
            white = (
                (red > 180) & (green > 180) & (blue > 180) & (np.abs(red - blue) < 50)
            ).astype(np.uint8)
            count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(white, 8)
            for i in range(1, count):
                _x, _y, w, h, area = stats[i]
                if 12 <= w <= 20 and 18 <= h <= 24 and area >= 150:
                    locked.append(index + 1)
                    break
        return locked

    @staticmethod
    def star_conditions_lit(frame) -> list[bool] | None:
        """识别详情页右侧三条条件前星形图标是否点亮（亮=该条件/该难度已完成）。"""
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        height, width = frame.shape[:2]
        if height < 2 or width < 2:
            return None
        half_x = max(6, int(round(width * 13 / 1920)))
        half_y = max(6, int(round(height * 13 / 1080)))
        lit: list[bool] = []
        for cx_f, cy_f in WANGE_STAR_CENTERS:
            cx, cy = int(round(width * cx_f)), int(round(height * cy_f))
            roi = frame[
                max(0, cy - half_y) : min(height, cy + half_y),
                max(0, cx - half_x) : min(width, cx + half_x),
                :3,
            ]
            if roi.size == 0 or getattr(roi, "ndim", 0) != 3 or roi.shape[2] < 3:
                return None
            hsv = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2HSV)
            saturation = hsv[..., 1]
            value = hsv[..., 2]
            # 点亮：星形变为彩色（金/蓝/绿等）或不再呈中性灰（变亮/换成其它图标）。
            colored = int(((saturation > 70) & (value > 100)).sum())
            gray = cv2.cvtColor(np.ascontiguousarray(roi), cv2.COLOR_BGR2GRAY)
            dark = int((gray < 200).sum())
            contrast = float(gray.std())
            # 点亮：星形变为彩色，或原灰色星形被替换成高对比的亮色图标（空白背景 contrast 很低）。
            lit.append(colored >= 20 or (dark <= 70 and contrast >= 8))
        return lit

    def _single_challenge_button(self, frame):
        return self.find_button(
            self.box_of_screen(*WANGE_SOLO_BOX),
            frame=frame,
            thresholds=WANGE_SOLO_BUTTON,
        )

    @property
    def commission_name(self):
        return getattr(self, "_wange_target", "") or str((self.config or {}).get(WANGE_TARGET_KEY) or "")

    def _back_on_commission_page(self, frame) -> bool:
        return self._ui_page_appear_in_frame(page_commission_wange, frame)

    def _summary_text(self, power) -> str:
        rounds = f"已结算 {len(self._multipliers)} 场"
        target = getattr(self, "_wange_target", "")
        remaining = getattr(self, "_wange_remaining", None)
        total = getattr(self, "_wange_total", 3)
        tail = f" · 本周剩余次数 {remaining}/{total}" if remaining is not None else ""
        return f"往厄残影 · {target} · {rounds} · 剩余体力 {power}{tail}"

    def _wange_done_summary(self, target: str) -> str:
        total = getattr(self, "_wange_total", 3)
        return (
            f"往厄残影 · {target} · 已结算 0 场 · 本周剩余次数 0/{total}"
            "（本周奖励次数已领完，跳过）"
        )

    def _claim_multiplier(self, power: int, cost: int) -> int:
        # 往厄残影开箱弹窗固定一次领取 40 体力，无多倍。
        return 1

    # 固定单次领取：正常领奖一次只会扣 40 体力，不需要再核对扣费差额。
    _verify_claim_debit = False

    def _claim_info_text(self, multiplier: int, cost: int) -> str:
        return f"消耗 {cost} 体力（无多倍）"

    def _chest_action(self, frame, claim, cost, *, power=None):
        """往厄残影的「打开宝箱」弹窗固定单次领取：OCR 核对按钮文字与体力后直接点「领取结算」。"""
        if frame is None or claim is None:
            return None
        if self._chest_dialog_buttons(frame)[1] is None:
            return None
        if power is None:
            power = self._read_power(frame, CHEST_POWER_BOX)
        if power is None or power < cost:
            return None
        self.log_info(f"往厄残影确认领取：消耗 {cost} 体力（无多倍），领取前体力 {power}")
        return claim

    def _reset_weekly_state(self, target: str) -> None:
        self._wange_target = target
        self._wange_cost = WANGE_DEFAULT_COST
        self._wange_remaining = None
        self._wange_total = 3
        self.daily_summary = ""
        self._entry_power = 0
        self._multipliers = []
        self._pending_claim = None
        self._pending_stage = ""
        self._rotation_current = ""
        self._rotation_stages = []
        self._rotation_next = ""
        self._stage_multipliers = {}

    # ── 页面字段读取 ──
    def _stage_title_matches(self, frame, stage: str) -> bool:
        return _name_in_text(_ocr_join(self, frame, WANGE_TITLE_BOX), stage)

    def _select_wange_stage(self, stage: str, timeout: float = 24.0) -> bool:
        box = WANGE_STAGE_CLICK_BOXES[stage]
        next_click = 0.0
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame) or self._handle_bond_level_up(frame):
                continue
            if self._stage_title_matches(frame, stage):
                return True
            if self.active_time() < next_click:
                continue
            if not self._on_wange_page(frame):
                continue
            self.click(self.box_of_screen(*box))
            next_click = self.active_time() + 1.0
        return False

    def _read_wange_remaining(self, timeout: float = 20.0) -> int | None:
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            parsed = _parse_fraction(_ocr_join(self, frame, WANGE_REMAIN_BOX))
            if parsed is not None:
                self._wange_remaining, self._wange_total = parsed
                return parsed[0]
        return None

    def _read_wange_card_remaining(self, timeout: float = 8.0) -> int | None:
        """在委托页「往厄残影」卡片上读取「本周剩余：x/3」；读不到返回 None。"""
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            parsed = _parse_fraction(_ocr_join(self, frame, WANGE_CARD_REMAIN_BOX))
            if parsed is not None:
                value, total = parsed
                if total:
                    self._wange_total = total
                self._wange_remaining = value
                return value
        return None

    def _wait_wange_remaining(self, previous: int, timeout: float = 20.0) -> int | None:
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                candidate = None
                continue
            parsed = _parse_fraction(_ocr_join(self, frame, WANGE_REMAIN_BOX))
            if parsed is None:
                candidate = None
                continue
            value, total = parsed
            if total:
                self._wange_total = total
            if value < previous:
                if candidate == value:
                    self._wange_remaining = value
                    return value
                candidate = value
            else:
                candidate = None
        return None

    def _read_wange_power(self, frame) -> int | None:
        return self._read_power(frame, WANGE_POWER_BOX) if frame is not None else None

    def _get_power(self):
        if self._pending_claim is not None:
            self._record_phase("委托扣费核验")
        error = CannotFindException("Failed to get power.")
        for frame in self.loop(3, raise_if_time_out=error):
            if frame is not None and (power := self._read_wange_power(frame)) is not None:
                self._record_balance(power)
                if self._pending_claim is None:
                    return power

    def _read_wange_cost(self) -> int | None:
        frame = self.next_frame()
        if frame is None:
            return None
        digits = re.findall(r"\d+", _ocr_join(self, frame, WANGE_COST_BOX))
        if digits:
            try:
                value = int(digits[-1])
            except ValueError:
                return None
            if 1 <= value <= 300:
                return value
        return None

    def _wait_wange_remaining_equal(self, before: int, timeout: float = 20.0) -> int | None:
        """不领取奖励测试：等回到详情页并核对本周剩余次数没有减少。"""
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                candidate = None
                continue
            if not self._on_wange_page(frame):
                candidate = None
                continue
            parsed = _parse_fraction(_ocr_join(self, frame, WANGE_REMAIN_BOX))
            if parsed is None:
                candidate = None
                continue
            value, total = parsed
            if value == before:
                self._wange_remaining = value
                self._wange_total = total or self._wange_total
                return value
            if candidate == value:
                raise RuntimeError(f"测试不领取奖励异常：本周剩余次数 {before} → {value}（不应减少），已停止。")
            candidate = value
        return None

    def _wait_wange_power_unchanged(self, before: int, timeout: float = 20.0) -> int | None:
        """不领取奖励测试：核对体力没有因本次战斗扣除（允许自然恢复增加）。"""
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                candidate = None
                continue
            if not self._on_wange_page(frame):
                candidate = None
                continue
            power = self._read_wange_power(frame)
            if power is None:
                candidate = None
                continue
            if power >= before:
                return power
            if candidate == power:
                raise RuntimeError(f"测试不领取奖励异常：体力 {before} → {power}（不应扣除），已停止。")
            candidate = power
        return None

    def _run_wange_no_claim_test(self, target: str) -> None:
        """测试选项：正常战斗一场，在奖励领取界面选「不领取结算」，核对未消耗体力/次数。"""
        remaining = self._read_wange_remaining()
        if remaining is None:
            raise RuntimeError("未能读取往厄残影本周剩余次数，无法测试不领取奖励。")
        if remaining <= 0:
            raise RuntimeError("往厄残影本周剩余次数为 0，无法测试不领取奖励。")
        power_before = self._get_power()
        if power_before < self._wange_cost:
            raise RuntimeError(
                f"体力 {power_before} 不足以进入往厄残影（需要 {self._wange_cost}），无法测试不领取奖励。"
            )
        use_game_auto = bool((self.config or {}).get(WANGE_IN_GAME_AUTO_KEY, False))
        desired = self._difficulty_target(WANGE_GROUP)
        self._record_phase("委托导航与入场")
        initial_auto = self._enter_weekly_battle(page_commission_wange, [target], WANGE_GROUP)
        if initial_auto is None:
            raise RuntimeError("未能进入往厄残影战斗。")
        self._record_phase("委托战斗")
        if self._need_script_fight(use_game_auto, initial_auto):
            self._fight_commission()
        if not self._decline_reward(self._auto_confirmed(use_game_auto, initial_auto)):
            raise RuntimeError("未确认往厄残影结算界面选择「不领取结算」。")
        remaining_after = self._wait_wange_remaining_equal(remaining)
        power_after = self._wait_wange_power_unchanged(power_before)
        if remaining_after is None or power_after is None:
            self.log_warning("测试不领取奖励：未能读取结算后的次数或体力。")
        verified = remaining_after is not None and power_after is not None
        summary = (
            f"测试模式（不领取奖励）：往厄残影 · {target} · "
            f"难度 {_difficulty_label(desired) if desired else '当前'}"
            f" · 已战斗并选择不领取结算"
            f" · 体力 {power_before}→{power_after if power_after is not None else '未识别'}"
            f" · 本周剩余次数 {remaining}→{remaining_after if remaining_after is not None else '未识别'}"
            + ("（未消耗，已核对）" if verified else "（未能核对数量）")
        )
        self.daily_summary = summary
        self.info["周常结算"] = summary
        self.log_info(summary)
        self.ui_ensure(page_main)

    # ── 运行 ──
    def run_once(self, previous=None):
        self._record_phase("委托扣费核验" if previous else "委托导航与入场")
        use_game_auto = bool((self.config or {}).get(WANGE_IN_GAME_AUTO_KEY, False))
        initial_auto = self._enter_weekly_battle(page_commission_wange, [self._wange_target], WANGE_GROUP)
        if initial_auto is None:
            raise RuntimeError("未能进入往厄残影战斗。")
        self._record_phase("委托战斗")
        if self._need_script_fight(use_game_auto, initial_auto):
            self._fight_commission()
        self._finish_commission(self._auto_confirmed(use_game_auto, initial_auto), self._wange_cost)

    def _run_wange_preview(self, target: str) -> str:
        remaining = self._read_wange_remaining(timeout=8.0)
        frame = self.next_frame()
        power = self._read_wange_power(frame)
        cost = self._read_wange_cost() or WANGE_DEFAULT_COST
        desired = self._difficulty_target(WANGE_GROUP)
        selected = self.selected_difficulty(frame, WANGE_GROUP) if frame is not None else None
        button = self._single_challenge_button(frame) if frame is not None else None
        level = selected if selected is not None else 0
        summary = (
            f"{target} · 当前难度 {_difficulty_label(level) if level else '未识别'}"
            + (f"（目标 {_difficulty_label(desired)}）" if desired else "")
            + f" · 本周剩余次数 {remaining if remaining is not None else '未识别'}"
            + f" · 体力 {power if power is not None else '未识别'}/300 · 单次消耗 {cost}"
            + f" · 单人挑战按钮{'已识别' if button is not None else '未识别'}"
            + " · 停在开战前（未消耗体力）"
        )
        self.daily_summary = summary
        if button is not None:
            self._garden_preview_receipt = "ap_weekly_wange"
        self.info["周常结算"] = "测试模式：" + summary
        self.log_info("往厄残影测试：" + summary)
        self.ui_ensure(page_main)
        return summary

    def run(self):
        target = str((self.config or {}).get(WANGE_TARGET_KEY) or "").strip()
        if target not in WANGE_STAGES:
            raise ValueError(f"往厄残影副本无效：{target or '未设置'}")
        no_claim = bool((self.config or {}).get(WEEKLY_NO_CLAIM_TEST_KEY))
        preview = (not no_claim) and (
            bool(getattr(self, "_garden_preview_only", False))
            or bool((self.config or {}).get(TEST_MODE_KEY))
        )
        self._reset_weekly_state(target)
        # 先在委托页「往厄残影」卡片上读本周剩余次数：3 次领完后直接跳过。
        self.ui_ensure(page_commission)
        if not preview and not no_claim:
            card_remaining = self._read_wange_card_remaining()
            if card_remaining is not None and card_remaining <= 0:
                summary = self._wange_done_summary(target)
                self.daily_summary = summary
                self.info["周常结算"] = summary
                self.log_info(summary)
                self.ui_ensure(page_main)
                return
        self.ui_ensure(page_commission_wange)
        if not self._select_wange_stage(target):
            raise RuntimeError(f"未能选中往厄残影副本：{target}")
        if preview:
            self._run_wange_preview(target)
            return
        cost = self._read_wange_cost()
        if cost:
            self._wange_cost = cost
        if no_claim:
            self._run_wange_no_claim_test(target)
            return
        self.log_info(f"往厄残影：{target} · 单次消耗 {self._wange_cost} 体力（无多倍）")
        runs = 0
        done = False
        while runs < WANGE_MAX_RUNS:
            if not self._select_wange_stage(target):
                raise RuntimeError(f"未能选中往厄残影副本：{target}")
            remaining = self._read_wange_remaining()
            if remaining is None:
                raise RuntimeError("未能读取往厄残影本周剩余次数，已停止。")
            if remaining <= 0:
                self.log_info("往厄残影本周奖励次数已用完。")
                done = True
                break
            power = self._get_power()
            if power < self._wange_cost:
                self.log_info(f"体力 {power} 不足以领取一次（需要 {self._wange_cost}），停止往厄残影。")
                break
            self._record_phase("委托导航与入场")
            self.run_once()
            runs += 1
            after = self._wait_wange_remaining(remaining)
            if after is None:
                self.log_warning("往厄残影结算后本周剩余次数没有减少，已停止继续挑战。")
                break
        if self._pending_claim is not None:
            # 最后一场可能把次数用尽：仍读取一次体力完成扣费核验并计入结算。
            self._get_power()
        if done and not self._multipliers:
            summary = self._wange_done_summary(target)
        else:
            summary = self._summary_text(self._entry_power)
        self.daily_summary = summary
        self.info["周常结算"] = summary
        self.log_info(summary)
        self.ui_ensure(page_main)


class WeeklyCrisisTask(WeeklyBaseTask):
    """星协集会 · 危机讨伐：右上角直接读异辉晶钥石/晶钥石，常驻本晶钥石 3 倍领取，限时本每周轮替 3+2 / 2+3。"""

    sub_task_default_config: ClassVar[dict] = {
        CRISIS_TARGET_KEY: CRISIS_PERMANENT[0],
        CRISIS_LIMITED_ONE_KEY: CRISIS_LIMITED_DEFAULT_NAMES[0],
        CRISIS_LIMITED_TWO_KEY: CRISIS_LIMITED_DEFAULT_NAMES[1],
        CRISIS_IN_GAME_AUTO_KEY: False,
        CRISIS_TEST_MODE_KEY: False,
        WEEKLY_NO_CLAIM_TEST_KEY: False,
    }
    sub_task_config_description: ClassVar[dict] = {
        CRISIS_TARGET_KEY: "常驻目标：晶钥石 ≥3 时与此本以 3 倍领取，直到晶钥石少于 3。",
        CRISIS_LIMITED_ONE_KEY: "异辉晶钥石限时本一（列表最上面）：每周一次，倍率按周与限时本二交替（本周 3+2 / 下周 2+3）；留空跳过。",
        CRISIS_LIMITED_TWO_KEY: "异辉晶钥石限时本二：每周一次，倍率与限时本一交替；留空跳过。",
        CRISIS_IN_GAME_AUTO_KEY: "关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励。",
        WEEKLY_NO_CLAIM_TEST_KEY: "测试选项：打完在奖励领取界面选择「不领取结算」，不消耗异辉晶钥石/晶钥石。",
    }
    sub_task_config_type: ClassVar[dict] = {
        CRISIS_TARGET_KEY: {"type": "drop_down", "options": list(CRISIS_PERMANENT)},
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "危机讨伐"
        self.icon = Icons.Task
        self.description = self.tr(
            "进入委托 → 星协集会 → 危机讨伐，直接读取右上角的异辉晶钥石与晶钥石数量："
            "常驻目标在晶钥石 ≥3 时 3 倍领取，异辉晶钥石限时本各打一次（倍率按周交替 3+2 / 2+3）。"
        )
        self._active_boss = ""
        self._crisis_log: list[str] = []

    # ── 页面与按钮 ──
    @property
    def scroll_box(self):
        return self.box_of_screen(*CRISIS_LIST_BOX)

    def _commission_title_box(self):
        return CRISIS_TITLE_BOX

    def _single_challenge_button(self, frame):
        return self.find_button(
            self.box_of_screen(*CRISIS_SOLO_BOX),
            frame=frame,
            thresholds=CRISIS_SOLO_BUTTON,
        )

    def _back_on_commission_page(self, frame) -> bool:
        return self._ui_page_appear_in_frame(page_commission_crisis, frame)

    def _summary_text(self, power) -> str:
        return " · ".join(self._crisis_log) if self._crisis_log else "危机讨伐"

    def _read_crisis_counters(
        self, timeout: float = 20.0, *, previous: tuple[int, int] | None = None
    ) -> tuple[int, int]:
        """同帧核对两种道具，连续两帧一致才采用。结算后跳过尚未刷新的余额。"""
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame) or not self._on_crisis_page(frame):
                candidate = None
                continue
            blue = _crisis_count(_ocr_join(self, frame, CRISIS_BLUE_BOX), 5)
            yellow = _crisis_count(_ocr_join(self, frame, CRISIS_YELLOW_BOX), 10)
            if blue is None or yellow is None or (blue, yellow) == previous:
                candidate = None
                continue
            if candidate == (blue, yellow):
                return blue, yellow
            candidate = blue, yellow
        if previous is None:
            raise RuntimeError(
                f"未能识别危机讨伐{CRISIS_BLUE_STONE_NAME}和{CRISIS_YELLOW_STONE_NAME}的稳定数量，已停止挑战。"
            )
        raise RuntimeError(
            f"危机讨伐领取待核验：道具数量未减少或读数不稳定，领取前{CRISIS_BLUE_STONE_NAME} {previous[0]}、"
            f"{CRISIS_YELLOW_STONE_NAME} {previous[1]}。"
        )

    def _verify_crisis_claim(
        self, blue: int, yellow: int, *, blue_cost: int = 0, yellow_cost: int = 0
    ) -> tuple[int, int]:
        expected = blue - blue_cost, yellow - yellow_cost
        after = self._read_crisis_counters(timeout=25.0, previous=(blue, yellow))
        if after != expected:
            raise RuntimeError(
                f"危机讨伐领取待核验：{CRISIS_BLUE_STONE_NAME} {blue} → {after[0]}，"
                f"{CRISIS_YELLOW_STONE_NAME} {yellow} → {after[1]}，"
                f"预期消耗 {blue_cost} {CRISIS_BLUE_STONE_NAME}、{yellow_cost} {CRISIS_YELLOW_STONE_NAME}，已停止挑战。"
            )
        if ctx := vars(self).get("queue_context"):
            ctx.pending_review = ""
        return after

    def _wait_crisis_counter_unchanged(self, bounds, before: int, timeout: float = 20.0) -> int | None:
        """不领取奖励测试：核对道具数量没有变化（连续两次读到相同的新值才判异常）。"""
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                candidate = None
                continue
            if not self._on_crisis_page(frame):
                candidate = None
                continue
            value = _crisis_count(_ocr_join(self, frame, bounds), 5 if bounds == CRISIS_BLUE_BOX else 10)
            if value is None:
                candidate = None
                continue
            if candidate == value:
                if value == before:
                    return value
                raise RuntimeError(f"测试不领取奖励异常：道具数量 {before} → {value}（不应变化），已停止。")
            candidate = value
        return None

    def _select_crisis_boss(self, name: str, timeout: float = 20.0) -> bool:
        """在列表里选中指定副本；打过一次的副本会沉到列表最下面，找不到时上下滚动再找。"""
        names = _name_matchers(name)
        scroll_box = self.box_of_screen(*CRISIS_LIST_BOX)
        title_box = self.box_of_screen(*CRISIS_TITLE_BOX)
        # OcrDetector 必须绑定宿主任务后才能直接 detect，否则会抛「未绑定任务宿主」。
        listing = self._resolve_detector(OcrDetector(match=names, box=scroll_box))
        next_action = 0.0
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame) or self._handle_bond_level_up(frame):
                continue
            if self.ocr(match=names, box=title_box, frame=frame):
                return True
            if self.active_time() < next_action:
                continue
            if not self._on_crisis_page(frame):
                continue
            hit = listing.detect(frame)
            if hit is None:
                hit = self.detect_with_scroll(
                    detector=listing,
                    box=scroll_box,
                    scroll_count=10,
                    max_scrolls=6,
                    max_attempts=2,
                    delay=0.2,
                    raise_if_not_found=False,
                )
            if hit is not None:
                self.click(hit)
                next_action = self.active_time() + 1.0
            else:
                next_action = self.active_time() + 0.5
        return False

    # ── 战斗与结算 ──
    def _run_crisis_boss(self, name: str, use_game_auto: bool, multiplier: int) -> None:
        self._active_boss = name
        self._record_phase("委托导航与入场")
        initial_auto = self._enter_weekly_battle(page_commission_crisis, _name_matchers(name), None)
        if initial_auto is None:
            raise RuntimeError(f"未能进入危机讨伐：{name}")
        self._record_phase("委托战斗")
        if self._need_script_fight(use_game_auto, initial_auto):
            self._fight_commission()
        self._finish_crisis(self._auto_confirmed(use_game_auto, initial_auto), multiplier)

    def _crisis_mvp_page(self, frame) -> bool:
        """领奖后的 MVP 展示页：右上方 OCR 到「MVP」字样（战斗结算页的 MVP 在左侧）。"""
        if frame is None:
            return False
        boxes = self.ocr(box=self.box_of_screen(*CRISIS_MVP_BOX), frame=frame)
        text = "".join(str(getattr(box, "name", "") or "") for box in boxes).upper()
        return "MVP" in re.sub(r"\s+", "", text)

    def _crisis_results_return(self, frame):
        """战斗结算页右下角「返回」：OCR 读到「返回」才返回点击框，点击后回到危机讨伐选择页。"""
        if frame is None:
            return None
        boxes = self.ocr(box=self.box_of_screen(*CRISIS_RESULTS_RETURN_BOX), frame=frame)
        for box in boxes:
            if "返回" in _compact_text(getattr(box, "name", "")):
                return box
        return None

    def _finish_crisis(self, auto_confirmed: bool, multiplier: int) -> None:
        """结算领取：无自动战斗选项时先走到宝箱按 F 打开「打开宝箱」弹窗，再按固定倍率领取。

        与委托每日共用 ``_chest_dialog_buttons`` / ``_approach_chest`` / ``_chest_action``：
        「打开宝箱」弹窗按 OCR 读到「领取结算」/「不领取结算」才认为打开，避免弹窗下方
        暗色背景被 ``COMMISSION_RETURN_BUTTON`` 误判成结算页「返回」。

        领取后依次经过 MVP 展示页（点左侧空白处一次）与战斗结算页（右下角「返回」），
        返回危机讨伐选择页后结束。
        """
        ctx = vars(self).get("queue_context")
        submitted = False
        settled = False
        next_return = 0.0
        next_mvp_click = 0.0
        error = TimeoutError("危机讨伐结算超时，未确认领取奖励。")
        # 与委托每日一致：开启游戏内自动战斗时本循环同时覆盖整场战斗与领奖，留足 480 秒。
        for frame in self.loop(480, raise_if_time_out=error):
            if frame is None:
                continue
            if self.is_loading_screen(frame):
                self._record_phase("委托加载")
                settled |= submitted
                continue
            if self._handle_skip_animation(frame):
                continue
            if submitted:
                if self._back_on_commission_page(frame):
                    return
                if box := self._crisis_results_return(frame):
                    # 战斗结算页：点右下角「返回」回到危机讨伐选择页。
                    self._record_phase("委托返回")
                    settled = True
                    if self.active_time() >= next_return:
                        self.click(box)
                        next_return = self.active_time() + 0.8
                    continue
                if self._crisis_mvp_page(frame):
                    # 领奖后的 MVP 展示页：点一次左侧空白处进入战斗结算页。
                    if self.active_time() >= next_mvp_click:
                        self._record_phase("委托结算")
                        next_mvp_click = self.active_time() + 1.5
                        self.click(*CRISIS_MVP_BLANK_POINT)
                    continue
            enabled = self._game_auto_combat_enabled(frame)
            if enabled is not None:
                self._record_phase("委托战斗")
                if enabled:
                    auto_confirmed = True
                elif not auto_confirmed:
                    self.send_key("f1")
                # 开箱动画里游戏会自行关闭托管，与委托每日一致只等结算。
                self.sleep(self.once_sleep_time)
                continue
            chest_no_claim, chest_claim = self._chest_dialog_buttons(frame)
            chest_dialog_open = chest_claim is not None or chest_no_claim is not None
            if not chest_dialog_open and not submitted:
                if box := self.find_button(
                    self.box_of_screen(*COMMISSION_RETURN_BOX),
                    frame=frame,
                    thresholds=COMMISSION_RETURN_BUTTON,
                ):
                    self._record_phase("委托返回")
                    settled = True
                    if self.active_time() >= next_return:
                        self.click(box)
                        next_return = self.active_time() + 0.6
                    continue
            claim = chest_claim
            if claim is None:
                claim = self.find_button(
                    self.box_of_screen(*CHEST_CLAIM_BOX),
                    frame=frame,
                    thresholds=CHEST_CLAIM_BUTTON,
                )
            if claim:
                self._record_phase("委托结算")
                if not settled and not submitted:
                    # 危机讨伐按固定倍率领取：1 份道具/倍，把倍率当作可支付份数交给 _chest_action。
                    action = self._chest_action(frame, claim, 1, power=multiplier)
                    if action is not None:
                        if action is claim:
                            submitted = True
                            self._pending_stage = self._active_boss
                            self.info_set("危机讨伐领取", f"{self._active_boss} · {multiplier} 倍领取")
                            if ctx:
                                ctx.pending_review = self.tr("危机讨伐领取待核验，请核对道具数量与奖励。")
                        if self.click(action) is False and action is claim:
                            raise RuntimeError("危机讨伐领奖未确认，已停止重复点击")
                self.sleep(self.once_sleep_time)
                continue
            if not settled and not submitted:
                # 没有自动战斗选项（脚本战斗）：朝宝箱标记走位并按 F 打开「打开宝箱」弹窗。
                self._approach_chest(frame)
            if self._back_on_commission_page(frame) and (settled or submitted):
                if not submitted:
                    raise RuntimeError("危机讨伐已返回列表但未提交领取，请核验奖励。")
                return

    # ── 预览（不消耗道具） ──
    def _run_crisis_preview(self, target: str, limited) -> str:
        blue, yellow = self._read_crisis_counters()
        selected = self._select_crisis_boss(target, timeout=20.0)
        frame = self.next_frame()
        button = self._single_challenge_button(frame) if frame is not None else None
        summary = (
            f"{target} · {CRISIS_BLUE_STONE_NAME} {blue if blue is not None else '未识别'}/5"
            f" · {CRISIS_YELLOW_STONE_NAME} {yellow if yellow is not None else '未识别'}/10"
            f" · 限时本 {'、'.join(f'{name}（{m}倍）' for name, m in limited if name) or '未配置'}"
            f" · 常驻目标{'已选中' if selected else '未选中'}"
            f" · 单人挑战按钮{'已识别' if button is not None else '未识别'}"
            " · 停在开战前（未消耗道具）"
        )
        if button is not None and selected:
            self._garden_preview_receipt = "ap_weekly_crisis"
        self.daily_summary = summary
        self.info["周常结算"] = "测试模式：" + summary
        self.log_info("危机讨伐测试：" + summary)
        self.ui_ensure(page_main)
        return summary

    def _run_crisis_no_claim_test(self, target: str, use_game_auto: bool) -> None:
        """测试选项：正常战斗一场，在奖励领取界面选「不领取结算」，核对道具未消耗。"""
        blue, yellow = self._read_crisis_counters()
        if not self._select_crisis_boss(target, timeout=20.0):
            raise RuntimeError(f"危机讨伐未找到常驻目标：{target}")
        self._active_boss = target
        self._record_phase("委托导航与入场")
        initial_auto = self._enter_weekly_battle(page_commission_crisis, _name_matchers(target), None)
        if initial_auto is None:
            raise RuntimeError(f"未能进入危机讨伐：{target}")
        self._record_phase("委托战斗")
        if self._need_script_fight(use_game_auto, initial_auto):
            self._fight_commission()
        if not self._decline_reward(self._auto_confirmed(use_game_auto, initial_auto)):
            raise RuntimeError("未确认危机讨伐结算界面选择「不领取结算」。")
        yellow_after = (
            self._wait_crisis_counter_unchanged(CRISIS_YELLOW_BOX, yellow) if yellow is not None else None
        )
        blue_after = (
            self._wait_crisis_counter_unchanged(CRISIS_BLUE_BOX, blue) if blue is not None else None
        )
        if (yellow is not None and yellow_after is None) or (blue is not None and blue_after is None):
            self.log_warning(f"测试不领取奖励：未能读取结算后的{CRISIS_BLUE_STONE_NAME}或{CRISIS_YELLOW_STONE_NAME}数量。")
        verified = yellow_after is not None and blue_after is not None
        summary = (
            f"测试模式（不领取奖励）：危机讨伐 · 常驻 {target}"
            f" · 已战斗并选择不领取结算"
            f" · {CRISIS_YELLOW_STONE_NAME} {yellow if yellow is not None else '未识别'}→"
            f"{yellow_after if yellow_after is not None else '未识别'}"
            f" · {CRISIS_BLUE_STONE_NAME} {blue if blue is not None else '未识别'}→"
            f"{blue_after if blue_after is not None else '未识别'}"
            + ("（未消耗，已核对）" if verified else "（未能核对数量）")
        )
        self.daily_summary = summary
        self.info["周常结算"] = summary
        self.log_info(summary)
        self.ui_ensure(page_main)

    def run(self):
        target = str((self.config or {}).get(CRISIS_TARGET_KEY) or "").strip()
        if target not in CRISIS_PERMANENT:
            raise ValueError(f"危机讨伐常驻目标无效：{target or '未设置'}")
        multipliers = crisis_limited_multipliers()
        limited = [
            (str((self.config or {}).get(key) or "").strip(), multiplier)
            for key, multiplier in zip(CRISIS_LIMITED_KEYS, multipliers)
        ]
        use_game_auto = bool((self.config or {}).get(CRISIS_IN_GAME_AUTO_KEY, False))
        no_claim = bool((self.config or {}).get(WEEKLY_NO_CLAIM_TEST_KEY))
        preview = (not no_claim) and (
            bool(getattr(self, "_garden_preview_only", False))
            or bool((self.config or {}).get(CRISIS_TEST_MODE_KEY))
        )
        self._crisis_log = []
        self._multipliers = []
        self._pending_claim = None
        self.daily_summary = ""
        # 危机讨伐界面右上角直接显示异辉晶钥石与晶钥石数量，不需要再去周常活跃页领奖。
        self.ui_ensure(page_commission_crisis)
        if preview:
            self._run_crisis_preview(target, limited)
            return
        if no_claim:
            self._run_crisis_no_claim_test(target, use_game_auto)
            return
        blue, yellow = self._read_crisis_counters()
        self.log_info(
            f"危机讨伐：{CRISIS_BLUE_STONE_NAME} {blue} · {CRISIS_YELLOW_STONE_NAME} {yellow}"
            f" · 限时本倍率 {multipliers[0]}+{multipliers[1]}"
        )
        # 异辉晶钥石限时本：每周各打一次，倍率按周交替（本周 3+2 / 下周 2+3）；名称未配置或数量不足时跳过。
        for name, multiplier in limited:
            if not name:
                continue
            if blue < multiplier:
                self.log_info(f"{CRISIS_BLUE_STONE_NAME}不足 {multiplier} 枚，跳过限时本：{name}")
                continue
            if not self._select_crisis_boss(name, timeout=15.0):
                self.log_warning(f"危机讨伐未找到限时本「{name}」，已跳过。")
                continue
            self._run_crisis_boss(name, use_game_auto, multiplier)
            new_blue, _ = self._verify_crisis_claim(blue, yellow, blue_cost=multiplier)
            self._multipliers.append(multiplier)
            self._crisis_log.append(f"限时 {name} 1 场（{multiplier}倍）")
            self.log_info(f"危机讨伐限时本 {name} 已领取，{CRISIS_BLUE_STONE_NAME} {blue} → {new_blue}")
            blue = new_blue
        # 常驻本：晶钥石 ≥3 时以 3 倍领取，直到少于 3。
        runs = 0
        while yellow >= CRISIS_PERMANENT_COST and runs < CRISIS_MAX_RUNS:
            if not self._select_crisis_boss(target, timeout=20.0):
                raise RuntimeError(f"危机讨伐未找到常驻目标：{target}")
            self._run_crisis_boss(target, use_game_auto, CRISIS_PERMANENT_MULTIPLIER)
            _, new_yellow = self._verify_crisis_claim(blue, yellow, yellow_cost=CRISIS_PERMANENT_COST)
            self._multipliers.append(CRISIS_PERMANENT_MULTIPLIER)
            runs += 1
            self.log_info(
                f"危机讨伐常驻 {target} 第 {runs} 场已领取，"
                f"{CRISIS_YELLOW_STONE_NAME} {yellow} → {new_yellow}"
            )
            yellow = new_yellow
        parts = []
        if runs:
            parts.append(f"常驻 {target} {runs} 场（3倍）")
        if any("限时" in item for item in self._crisis_log):
            parts.extend(item for item in self._crisis_log if "限时" in item)
        if not parts:
            parts.append(
                f"未挑战（{CRISIS_YELLOW_STONE_NAME} {yellow if yellow is not None else '未识别'}，"
                f"{CRISIS_BLUE_STONE_NAME} {blue if blue is not None else '未识别'}）"
            )
        summary = (
            "危机讨伐 · "
            + " · ".join(parts)
            + f" · {CRISIS_YELLOW_STONE_NAME}剩 {yellow if yellow is not None else '未识别'}"
            + f" · {CRISIS_BLUE_STONE_NAME}剩 {blue if blue is not None else '未识别'}"
        )
        self.daily_summary = summary
        self.info["周常结算"] = summary
        self.log_info(summary)
        self.ui_ensure(page_main)


class WeeklyWangeUnlockTask(WeeklyWangeTask):
    """一次性测试：依次把往厄残影三个副本的难度逐档打到 VI（每场选不领取结算）。"""

    sub_task_default_config: ClassVar[dict] = {
        WANGE_IN_GAME_AUTO_KEY: False,
        TEST_MODE_KEY: False,
    }
    sub_task_config_description: ClassVar[dict] = {
        WANGE_IN_GAME_AUTO_KEY: "关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励。",
        TEST_MODE_KEY: "保留的兼容键，不用于解锁难度。",
    }
    sub_task_config_type: ClassVar[dict] = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "往厄残影解锁难度"
        self.description = self.tr(
            "一次性测试：依次对暗焰兽 / 双翼之舞 / 灾陨者从当前锁定档位的上一档开打，"
            "每场在奖励领取界面选「不领取结算」，返回后选更高一档，直到三个副本都解锁并选中 VI。"
        )

    def _read_locked_tiers(self, timeout: float = 12.0) -> list[int] | None:
        """读难度条锁定档位；同一结果稳定 0.8 秒才返回，避免切副本时读到上一个副本的旧难度条。"""
        candidate = None
        stable_since = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame) or not self._on_wange_page(frame):
                candidate = None
                stable_since = None
                continue
            current = tuple(self.locked_difficulty_tiers(frame))
            now = self.active_time()
            if current != candidate:
                candidate = current
                stable_since = now
            elif stable_since is not None and now - stable_since >= 0.8:
                return list(current)
        return None

    def _select_difficulty(self, level: int, timeout: float = 15.0) -> bool:
        clicks = 0
        next_click = 0.0
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            if self.selected_difficulty(frame, WANGE_GROUP) == level:
                return True
            if self.active_time() < next_click:
                continue
            if clicks >= MAX_DIFFICULTY_CLICKS:
                return False
            self._click_difficulty(WANGE_TIERS, level)
            clicks += 1
            next_click = self.active_time() + 1.0
        return False

    def _fight_unlock_round(self, stage: str, use_game_auto: bool) -> None:
        self._record_phase("委托导航与入场")
        initial_auto = self._enter_weekly_battle(page_commission_wange, [stage], WANGE_GROUP)
        if initial_auto is None:
            raise RuntimeError(f"未能进入往厄残影战斗：{stage}")
        self._record_phase("委托战斗")
        if self._need_script_fight(use_game_auto, initial_auto):
            self._fight_commission()
        if not self._decline_reward(self._auto_confirmed(use_game_auto, initial_auto)):
            raise RuntimeError("未确认往厄残影结算界面选择「不领取结算」。")

    def _read_star_conditions(self, timeout: float = 6.0) -> list[bool] | None:
        """读当前选中难度的三颗条件星是否点亮（连续两帧一致）。"""
        candidate = None
        for frame in self.loop(timeout, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame) or not self._on_wange_page(frame):
                candidate = None
                continue
            current = tuple(self.star_conditions_lit(frame) or ())
            if not current:
                candidate = None
                continue
            if candidate == current:
                return list(current)
            candidate = current
        return None

    def _unlock_stage(self, stage: str, use_game_auto: bool) -> str:
        played: list[int] = []
        previous_locks: tuple[int, ...] | None = None
        for _ in range(WANGE_TIERS):
            locked = self._read_locked_tiers()
            if locked is None:
                raise RuntimeError(f"未能识别 {stage} 的难度条状态。")
            if not locked:
                if not self._select_difficulty(WANGE_TIERS):
                    # 刚切换副本时可能读到旧难度条；稍等后重读再判断。
                    self.sleep(0.8)
                    retry_locked = self._read_locked_tiers()
                    if not retry_locked:
                        raise RuntimeError(f"{stage} 已解锁但未能选中难度 VI。")
                    continue
                self.log_info(f"解锁难度：{stage} 已全部解锁并选中 VI")
                self.sleep(0.4)
                stars = self._read_star_conditions()
                if stars is not None and all(stars):
                    self.log_info(f"解锁难度：{stage} VI 三颗星已亮，无需再打")
                    if played:
                        detail = "、".join(_difficulty_label(level) for level in played)
                        return (
                            f"{stage} 从 {_difficulty_label(played[0])} 逐档到 VI"
                            f"（不领取结算 {len(played)} 场：{detail}；VI 已完成，无需再打）"
                        )
                    return f"{stage} 已解锁且 VI 已完成（三颗星已亮），无需再打"
                lit_count = sum(stars) if stars is not None else "未识别"
                self.log_info(f"解锁难度：{stage} VI 三颗星未全亮（{lit_count}/3），打一场不领取结算")
                self._fight_unlock_round(stage, use_game_auto)
                played.append(WANGE_TIERS)
                self.sleep(0.4)
                self._select_difficulty(WANGE_TIERS)
                stars_after = self._read_star_conditions()
                detail = "、".join(_difficulty_label(level) for level in played)
                if stars_after is not None:
                    after_count = sum(stars_after)
                    if after_count == 3:
                        self.log_info(f"解锁难度：{stage} VI 三颗星已亮，完成")
                        star_text = "；VI 三颗星已亮"
                    else:
                        self.log_warning(f"{stage} VI 已打完但三颗星只亮了 {after_count} 颗")
                        star_text = f"；VI 已打完（三颗星 {after_count}/3）"
                else:
                    self.log_warning(f"{stage} VI 已打完但未能识别三颗星状态")
                    star_text = "；VI 已打完（三颗星状态未识别）"
                if len(played) == 1 and played[0] == WANGE_TIERS:
                    return f"{stage} VI 打了一场不领取结算{star_text}"
                return (
                    f"{stage} 从 {_difficulty_label(played[0])} 逐档到 VI"
                    f"（不领取结算 {len(played)} 场：{detail}{star_text}）"
                )
            if previous_locks is not None and tuple(locked) == previous_locks:
                locks_text = "、".join(_difficulty_label(level) for level in locked)
                raise RuntimeError(
                    f"打完 {stage} 难度 {_difficulty_label(previous_locks[0] - 1)} 后仍未解锁下一档"
                    f"（仍锁定 {locks_text}），已停止。"
                )
            first_locked = min(locked)
            if first_locked <= 1:
                raise RuntimeError(f"{stage} 难度 I 即被锁定，无法从上一档开始。")
            current = first_locked - 1
            if not self._select_difficulty(current):
                raise RuntimeError(f"{stage} 无法选择难度 {_difficulty_label(current)}。")
            locks_text = "、".join(_difficulty_label(level) for level in locked)
            self.log_info(
                f"解锁难度：{stage} 当前锁定 {locks_text}，从难度 {_difficulty_label(current)} 开打"
            )
            self._fight_unlock_round(stage, use_game_auto)
            played.append(current)
            self.log_info(f"解锁难度：{stage} 难度 {_difficulty_label(current)} 已打完并选择不领取结算")
            previous_locks = tuple(locked)
        raise RuntimeError(f"{stage} 解锁循环超出上限，已停止。")

    def run(self):
        use_game_auto = bool((self.config or {}).get(WANGE_IN_GAME_AUTO_KEY, False))
        self._reset_weekly_state(WANGE_STAGES[0])
        self.ui_ensure(page_commission_wange)
        cost = self._read_wange_cost()
        if cost:
            self._wange_cost = cost
        power_before = self._read_wange_power(self.next_frame())
        remaining_before = self._read_wange_remaining()
        summaries: list[str] = []
        for stage in WANGE_STAGES:
            if not self._select_wange_stage(stage):
                raise RuntimeError(f"未能选中往厄残影副本：{stage}")
            self._wange_target = stage
            self.log_info(f"解锁难度：切换到副本 {stage}")
            summaries.append(self._unlock_stage(stage, use_game_auto))
        remaining_after = self._read_wange_remaining()
        power_after = self._read_wange_power(self.next_frame())
        if (
            remaining_before is not None
            and remaining_after is not None
            and remaining_after < remaining_before
        ):
            raise RuntimeError(
                f"解锁难度异常：本周剩余次数 {remaining_before} → {remaining_after}（不应减少），已停止。"
            )
        if power_before is not None and power_after is not None and power_after < power_before:
            raise RuntimeError(f"解锁难度异常：体力 {power_before} → {power_after}（不应扣除），已停止。")
        unverified = any(
            value is None for value in (remaining_before, remaining_after, power_before, power_after)
        )
        summary = (
            "测试模式（解锁难度）："
            + "；".join(summaries)
            + f" · 体力 {power_before if power_before is not None else '未识别'}"
            f"→{power_after if power_after is not None else '未识别'}"
            + f" · 本周剩余次数 {remaining_before if remaining_before is not None else '未识别'}"
            f"→{remaining_after if remaining_after is not None else '未识别'}"
            + ("（未能核对数量）" if unverified else "（未消耗，已核对）")
        )
        self.daily_summary = summary
        self.info["周常结算"] = summary
        self.info["测试结果"] = summary
        self.log_info(summary)
        self.ui_ensure(page_main)
