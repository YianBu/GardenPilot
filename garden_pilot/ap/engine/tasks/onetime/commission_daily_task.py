from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import cv2
import numpy as np

from gpcore import CannotFindException, find_boxes_by_name

from garden_pilot.ap.engine.combat import Combat
from garden_pilot.ap.engine.core.base_game_task import BaseGameTask
from garden_pilot.ap.engine.core.detector.ocr_detector import OcrDetector, restore_ocr_slash
from garden_pilot.ap.engine.data.feature_list import FeatureList
from garden_pilot.ap.engine.data.page import (
    Page,
    page_commission_daily_boss,
    page_commission_daily_equipment,
    page_commission_daily_material,
    page_main,
)
from garden_pilot.ap.engine.icons import Icons
from garden_pilot.ap.engine.image.button_detector import ButtonThresholds
from garden_pilot.ap.engine.image.combat_hud import battle_visible
from garden_pilot.ap.engine.interaction.mouse import InputFocusError
from garden_pilot.ap.engine._paths import ASSETS_DIR

# 中文名用于持久化配置，语义键对应 assets/lang/commission.json 的游戏内名称。
COMMISSION_NAME_KEYS = {
    "daily_material": {
        "银光闪闪": "silver_glimmer",
        "结晶萃取": "crystal_extraction",
        "千锤百炼": "hundredfold_tempering",
    },
    "daily_boss": {
        "无惧之战砧": "fearless_anvil",
        "凋零的挽歌": "withering_elegy",
        "温和的雷鸣": "gentle_thunder",
        "深巢梦魇": "deep_nest_nightmare",
        "林间幻梦": "forest_dream",
        "吞噬之渊": "devouring_abyss",
        "焚灼之域": "scorching_domain",
    },
    "daily_equipment": {
        "苍雷之卫": "azure_thunder_guard",
        "烈炎之佑": "blazing_flame_guard",
        "常青之庇": "evergreen_shelter",
        "湍流之守": "torrent_guard",
        "丘薮之陲": "hill_frontier",
        "长风之护": "gale_guard",
        "厚岩之盾": "stone_shield",
        "严寒之屏": "frost_barrier",
        "日月之捍": "sun_moon_guard",
        "急炽之御": "searing_guard",
    },
    "event": {"祖灵战歌": "ancestral_war_song"},
}
ALL_COMISSIONS = {group: list(stages) for group, stages in COMMISSION_NAME_KEYS.items()}

COMMISSION_PAGES = {
    "daily_material": page_commission_daily_material,
    "daily_boss": page_commission_daily_boss,
    "daily_equipment": page_commission_daily_equipment,
}

MAX_CLAIM_MULTIPLIER = 3
# 没打过的副本没有自动战斗选项：进入后返回该标记，由脚本走位/战斗并交互开宝箱。
AUTO_UNAVAILABLE = "unavailable"
# 脚本自动战斗沿用上游自动战斗的默认证据阈值（不提供配置）：
# 入战红条灵敏度 100%、脱战红条灵敏度 70%、填充要求 55%，倒计时检测开启。
AUTO_COMBAT_RED_THRESHOLD = 1.0
AUTO_COMBAT_EXIT_RED_THRESHOLD = 0.7
AUTO_COMBAT_BAR_FILL = 0.55
AUTO_COMBAT_DETECT_TIMER = True
# 跳过剧情/动画：右上角跳过图标后的确认弹窗与剧情梗概复选框（与跳剧情触发任务一致）。
SKIP_REMEMBER_BOX = (0.36, 0.497, 0.48, 0.53)
SKIP_CONFIRM_BOX = (0.5755, 0.5935, 0.5979, 0.6352)
SKIP_STORY_REMEMBER_BOX = (0.52, 0.647, 0.68, 0.686)
# 关卡内「打开宝箱」目标标记：深色圆底（白色宝箱图标）约 42px（1080p），带距离文字。
CHEST_MARKER_MIN_W = 0.020
CHEST_MARKER_MAX_W = 0.060
CHEST_MARKER_MIN_H = 0.022
CHEST_MARKER_MAX_H = 0.060
CHEST_MARKER_MOVE_DURATION = 0.5
# 宝箱目标标记模板匹配：模板按 960x540 截图裁取（assets/data/chest_marker.png），匹配前把画面缩到 960x540。
CHEST_MARKER_MATCH_THRESHOLD = 0.80
_CHEST_MARKER_TEMPLATE = None
# 宝箱标记下方显示距离（如「34m」）。距离长时间不减少说明被岩石/地形挡住：
# 先朝一侧斜向绕路一段再继续朝宝箱走；同一侧连续多次没进展就换另一边。
CHEST_DISTANCE_BOX_OFFSET = (-0.030, 0.004, 0.070, 0.050)  # 相对标记中心的 (dx0, dy0, dx1, dy1)
CHEST_DISTANCE_INTERVAL = 0.6
CHEST_STUCK_SECONDS = 3.0
CHEST_DETOUR_SECONDS = 2.0
CHEST_DETOUR_MOVE_DURATION = 1.0
CHEST_DETOUR_SIDE_TRIES = 3
CHEST_APPROACH_SESSION_GAP = 5.0
# 标记落在屏幕底部或左右边缘表示目标在身后/画面外（方向指示）：先用鼠标把视角转向
# 宝箱，面向宝箱后再走，否则会一直朝空气墙跑。实测约 90° 需要 1170 鼠标计数，每次转
# 一小段，下一帧重新读标记位置，转到宝箱出现在画面里再恢复走位。
CHEST_MARKER_BEHIND_Y = 0.62
CHEST_MARKER_EDGE_X = 0.06
CHEST_CAMERA_TURN_COUNTS = 390
CHEST_CAMERA_LOOK_INTERVAL = 0.25
# 调视角后标记 4 秒不动说明鼠标位移没生效（或转了 20 秒还没把目标转到画面里）：
# 退回键盘转身（偏左按 W+D、偏右按 W+A，8 秒没转出来换边）。
CHEST_LOOK_STALL_SECONDS = 4.0
CHEST_LOOK_MAX_SECONDS = 20.0
CHEST_TURN_FLIP_SECONDS = 8.0
# 没有自动战斗选项的副本兜底（未通关副本及以后新增的无托管副本共用）：
# 脱战后目标文字变为「打开宝箱，领取任务奖励」才算胜利；整场都显示的「击败当前敌人/完成委托」不算。
DUNGEON_REWARD_TERMS: tuple[str, ...] = ("宝箱", "领取", "结算", "开启宝箱", "打开宝箱")
# 打开宝箱弹窗底部两个按钮的文字区（「✕ 不领取结算」「✓ 领取结算」）：OCR 读到按钮文字
# 才认为弹窗真的打开，避免战斗结束瞬间、过场或背景里的深色区域被按钮检测器误判。
CHEST_DIALOG_BUTTONS_BOX = (0.470, 0.655, 0.820, 0.730)
# GardenPilot 测试页：走到委托页核对目标/体力/挑战按钮后停在开战前，不消耗体力。
TEST_MODE_KEY = "测试模式（不消耗体力）"
# GardenPilot 首领挑战顺序轮换：按顺序每打完一个退出再打下一个，进度写到本地文件。
BOSS_ROTATION_ORDER_KEY = "首领挑战顺序"
BOSS_ROTATION_START_KEY = "首领挑战起始"
BOSS_ROTATION_STATE_KEY = "首领挑战进度文件"
# GardenPilot 委托难度：进本前在详情面板的难度条选择对应档位，0 表示不指定。
DIFFICULTY_KEY = "委托难度"
DIFFICULTY_LABELS = ("I", "II", "III", "IV", "V", "VI")
MAX_DIFFICULTY_CLICKS = 3
# 截图 1920x1080 实测：难度条在详情标题下方，选中档金色圆环+金字，未选中白字。
COMMISSION_DIFFICULTY_Y = 390 / 1080
# 6 档 I~VI 与 5 档 I~V 的数字中心（等距排列，两套位置不同）。
COMMISSION_DIFFICULTY_CENTERS: dict[int, tuple[float, ...]] = {
    6: tuple(x / 1920 for x in (1444.0, 1510.4, 1576.8, 1643.2, 1709.6, 1776.0)),
    5: tuple(x / 1920 for x in (1471.5, 1538.1, 1604.7, 1671.3, 1737.9)),
}
COMMISSION_DIFFICULTY_TIERS = {"daily_material": 6, "daily_boss": 6, "daily_equipment": 5}

COMMISSION_COSTS = {
    "daily_material": 30,
    "daily_boss": 30,
    "daily_equipment": 40,
}

# 卡片名称随卡面高低错落，详情标题的高度也随界面布局变化。
COMMISSION_LABEL_BOX = (0.082, 0.52, 0.645, 0.743)
COMMISSION_TITLE_BOX = (0.681, 0.219, 0.981, 0.320)
# 副本内左上角的当前目标，下面另列的三星条件在战斗期间也会显示。
COMMISSION_OBJECTIVE_BOX = (0.012, 0.110, 0.350, 0.150)
# 两种布局中「单人挑战」都位于「多人匹配」右侧。
COMMISSION_SOLO_BOXES = ((0.863, 0.716, 0.953, 0.746), (0.837, 0.800, 0.956, 0.838))
COMMISSION_SOLO_BUTTON = ButtonThresholds.for_dark_button(
    require_backdrop=True,
    min_backdrop_ratio=0.78,
    center_x_range=(0.1, 0.9),
    box_name="commission_solo",
)

# 取按钮内侧避开圆角，中央检测区域为不同语言的文字留出宽度。
COMMISSION_START_BOX = (0.728, 0.851, 0.914, 0.897)
COMMISSION_START_BUTTON = ButtonThresholds.for_button(
    text_hsv=((8, 65, 35), (36, 255, 155)),
    backdrop_hsv=((18, 60, 195), (35, 255, 255)),
    name="commission_start",
    center_x_range=(0.15, 0.85),
    min_backdrop_ratio=0.80,
)
# 结算页两个深灰按钮并排，「返回」在「再次挑战」左侧。
COMMISSION_RETURN_BOX = (0.608, 0.853, 0.727, 0.894)
COMMISSION_RETURN_BUTTON = ButtonThresholds.for_dark_button(
    require_backdrop=True,
    min_backdrop_ratio=0.80,
    center_x_range=(0.15, 0.85),
    box_name="commission_return",
)

BOARD_POWER_BOX = (0.8693, 0.0278, 0.9172, 0.0537)

# F1 活动列表和活动关卡页共用左上标题位置。关卡页的体力在活动货币左边。
EVENT_HEADER_BOX = (0.043, 0.012, 0.19, 0.068)
EVENT_LIST_BOX = (0.012, 0.105, 0.214, 0.936)
# 上下预留留白，避免过扁的裁剪导致短按钮文字（如日文「確認」）在 OCR 检测时漏框。
EVENT_VIEW_BOX = (0.710, 0.750, 0.925, 0.860)
EVENT_POWER_BOX = (0.763, 0.023, 0.818, 0.058)
EVENT_COST_BOX = (0.900, 0.600, 0.921, 0.645)
EVENT_CHAPTER_BOX = (0.68, 0.150, 0.915, 0.215)
EVENT_TEAM_TITLE_BOX = (0.14, 0.34, 0.445, 0.418)
EVENT_CHALLENGE_BOX = (0.731, 0.900, 0.862, 0.942)
EVENT_OBJECTIVE_BOX = (0.022, 0.296, 0.350, 0.337)

# 开箱弹窗右侧是「领取结算」，左侧是「不领取结算」。体力位置与委托列表不同。
EVENT_CHEST_POWER_BOX = (0.797, 0.021, 0.858, 0.060)
CHEST_POWER_BOX = (0.910, 0.032, 0.963, 0.071)
CHEST_CLAIM_BOX = (0.676, 0.673, 0.781, 0.714)
CHEST_CLAIM_BUTTON = COMMISSION_RETURN_BUTTON.with_(box_name="commission_claim")
# 同一行显示消耗和当前倍数，下拉选项在其下方。按数字定位，兼容不同语言的文字宽度。
CHEST_REWARD_BOX = (0.22, 0.35, 0.805, 0.528)


@dataclass(frozen=True)
class EventStage:
    chapter: str
    power: int
    cost: int


def _reward_multiplier(power: int, cost: int) -> int:
    """按本关单次消耗选择可支付的最高倍率。"""
    return min(MAX_CLAIM_MULTIPLIER, power // cost)


def _compact_text(text) -> str:
    """去掉标点与空白，只保留文字和数字，用于 OCR 按钮文字比较。"""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", str(text or ""))


def _fraction_pair(text) -> tuple[int, int] | None:
    """解析 OCR 文本里的进度分数（如「1/1」「0／2」）。"""
    match = re.search(r"(\d{1,3})\s*[/／]\s*(\d{1,3})", str(text or ""))
    if not match:
        return None
    return int(match[1]), int(match[2])


class CommissionDailyTask(BaseGameTask):
    """委托每日任务：消耗体力反复刷选定的每日委托。

    独立运行；也可由 ``DailyFeature`` 包装后接入一键日常（日常不继承本类）。
    """

    # ── 子任务参数（供 DailyFeature 接入日常时复用） ──
    # 账号覆盖存储挂的任务名；参数配置文件即 configs/<sub_task_config_name>.json，
    # 由框架加载进本实例的 self.config。
    sub_task_config_name = "CommissionDailyTask"
    # 参数声明：{配置键: 默认值}。声明后：
    #   1. 本任务面板可编辑（_init_commission_daily_config 注册）
    #   2. 被日常执行时经 _sub_task_cfg 读取（多账号覆盖 → 自身配置 → 默认值）
    #   3. 「账号配置」页可按账号覆盖（account_config_tab 收集声明了参数的子任务）
    sub_task_default_config: ClassVar[dict] = {
        "选择委托": "银光闪闪",
        "使用游戏内自动战斗": False,
        BOSS_ROTATION_ORDER_KEY: [],
        BOSS_ROTATION_START_KEY: "",
        BOSS_ROTATION_STATE_KEY: "",
        DIFFICULTY_KEY: 0,
    }
    # 与 sub_task_default_config 同键的说明文案
    sub_task_config_description: ClassVar[dict] = {
        "选择委托": "活动委托会挑战游戏中当前选中的关卡，请先三星通关。",
        "使用游戏内自动战斗": "关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励。",
        BOSS_ROTATION_ORDER_KEY: "首领挑战按此顺序轮流挑战：每打完一场退出换下一个，体力不够一次时停止。",
        BOSS_ROTATION_START_KEY: "本轮第一个挑战的首领；留空或不在顺序里时从顺序第一个开始。",
        BOSS_ROTATION_STATE_KEY: "每完成一场后写入下一次的起始首领与当天记录。",
        DIFFICULTY_KEY: "进入副本前在详情面板选择对应难度（1~6，0 为不指定）；武备获取只有 I~V，超出按 V 执行。",
    }
    # 与 sub_task_default_config 同键的控件类型
    sub_task_config_type: ClassVar[dict] = {
        "选择委托": {
            "type": "drop_down",
            "options": [stage for stages in ALL_COMISSIONS.values() for stage in stages],
            "option_groups": {
                "每日委托-基础材料": ALL_COMISSIONS["daily_material"],
                "每日委托-首领挑战": ALL_COMISSIONS["daily_boss"],
                "每日委托-武备获取": ALL_COMISSIONS["daily_equipment"],
                "活动": ALL_COMISSIONS["event"],
            },
        },
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "委托每日"
        self.icon = Icons.Task
        self.description = self.tr(
            "请先解锁该关的自动战斗。出现开箱弹窗时，按当前体力选择可领取的最高倍数，最多 3 倍。"
        )
        # 注册子任务参数声明（含控件类型）
        self._init_commission_daily_config()

        self.commission_types = {name: group for group, stages in COMMISSION_NAME_KEYS.items() for name in stages}

    def _init_commission_daily_config(self):
        """把参数声明注册进本任务的 default_config / config_description / config_type。"""
        self.default_config.update(self.sub_task_default_config)
        self.config_description.update(self.sub_task_config_description)
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update(self.sub_task_config_type)

    @property
    def commission_name(self):
        current = getattr(self, "_rotation_current", "")
        if current:
            return current
        return self._sub_task_cfg("选择委托")

    @property
    def commission_type(self):
        return self.commission_types[self.commission_name]

    def _rotation_order(self) -> list[str]:
        """配置给本任务的同日首领轮换顺序（只接受首领挑战关卡，去重保序）。"""
        raw = (self.config or {}).get(BOSS_ROTATION_ORDER_KEY)
        if not isinstance(raw, (list, tuple)):
            return []
        order: list[str] = []
        for value in raw:
            name = str(value)
            if name in COMMISSION_NAME_KEYS["daily_boss"] and name not in order:
                order.append(name)
        return order

    def _rotation_start_index(self, order: list[str]) -> int:
        start = str((self.config or {}).get(BOSS_ROTATION_START_KEY) or "").strip()
        return order.index(start) if start in order else 0

    def should_ensure_main_on_start(self):
        if self.commission_type == "event":
            # 允许在 F1 菜单或手动选好章节后直接启动，保留其它页面的登录和归位流程。
            frame = self.next_frame()
            if frame is not None and not self.is_loading_screen(frame):
                names = self.lang.commission.matchers_for_all_locales(
                    COMMISSION_NAME_KEYS["event"][self.commission_name]
                )
                if self._event_challenge(frame, names) or self._event_menu_visible(frame):
                    return False
        return super().should_ensure_main_on_start()

    @property
    def scroll_box(self):
        return self.box_of_screen(*COMMISSION_LABEL_BOX)

    def _single_challenge_button(self, frame):
        for bounds in COMMISSION_SOLO_BOXES:
            if button := self.find_button(self.box_of_screen(*bounds), frame=frame, thresholds=COMMISSION_SOLO_BUTTON):
                return button
        return None

    def ui_page_appear(self, page):
        if super().ui_page_appear(page):
            return True
        # 部分布局的页签图标偏离模板位置，可用挑战按钮和该分类下的关卡标题确认页面。
        page = Page.get(page)
        group = next((group for group, target in COMMISSION_PAGES.items() if target == page), None)
        if group is None:
            return False
        frame = self.frame
        if frame is None or not self._single_challenge_button(frame):
            return False
        box = self.box_of_screen(*COMMISSION_TITLE_BOX)
        keys = COMMISSION_NAME_KEYS[group].values()
        names = [name for key in keys for name in self.lang.commission.matchers_for_all_locales(key)]
        return bool(names and self.ocr(match=names, box=box, frame=frame))

    def _read_power(self, frame, bounds) -> int | None:
        boxes = self.ocr(box=self.box_of_screen(*bounds), frame=frame)
        text = "".join(box.name for box in boxes)
        if "/" in text or "／" in text:
            match = re.fullmatch(r"\s*(\d{1,3})\s*[/／]\s*300\s*", text)
            return int(match[1]) if match and int(match[1]) <= 300 else None
        # OCR 偶尔把「/300」读成「1300」。缺少明确分隔符时，只接受常规体力范围。
        if match := re.fullmatch(r"\s*(\d{1,3})/300", restore_ocr_slash(text, 300)):
            power = int(match[1])
            return power if power <= 300 else None
        return None

    def _record_balance(self, power):
        # 开箱、返回按钮都可能连续出现。只在再次读到关卡余额且已扣体力后计入一场。
        if self._pending_claim is not None:
            before, multiplier, cost = self._pending_claim
            # 短暂结算窗口允许跨过一次自然恢复。须连续两次读到同一笔可解释的扣费。
            delta = before - power
            actual = next((n for n in range(1, multiplier + 1) if n * cost - delta in (0, 1)), None)
            if actual is None:
                self._claim_candidate = None
                if power >= before:
                    return
                raise RuntimeError(f"委托领取待核验：体力 {before} → {power}，与单价 {cost} 不符，停止入场。")
            if getattr(self, "_claim_candidate", None) != power:
                self._claim_candidate = power
                return
            self._claim_candidate = None
            if actual != multiplier:
                self.log_warning(f"选择 {multiplier} 倍后体力从 {before} 变为 {power}，按 {actual} 倍记录")
            self._multipliers.append(actual)
            stage = getattr(self, "_pending_stage", "") or self.commission_name
            stage_multipliers = getattr(self, "_stage_multipliers", None)
            if not isinstance(stage_multipliers, dict):
                stage_multipliers = self._stage_multipliers = {}
            stage_multipliers.setdefault(stage, []).append(actual)
            self._pending_claim = None
            if ctx := vars(self).get("queue_context"):
                ctx.pending_review = ""
        self._entry_power = power
        self.daily_summary = self._summary_text(power)
        self.info["委托每日结算"] = self.daily_summary

    def _summary_text(self, power) -> str:
        detail = "、".join(f"{n}倍" for n in self._multipliers)
        rounds = f"已结算 {len(self._multipliers)} 场" + (f"（{detail}）" if detail else "")
        if getattr(self, "_rotation_stages", None):
            parts = []
            for stage, values in getattr(self, "_stage_multipliers", {}).items():
                if values:
                    detail = "、".join(f"{n}倍" for n in values)
                    parts.append(f"{stage} {len(values)} 场（{detail}）")
            text = "首领挑战轮换：" + ("、".join(parts) if parts else "尚未结算") + f" · 剩余体力 {power}"
            if getattr(self, "_rotation_next", ""):
                text += f" · 下次 {self._rotation_next}"
            return text
        return f"{self.commission_name} · {rounds} · 剩余体力 {power}"

    def _get_power(self):
        if self._pending_claim is not None:
            self._record_phase("委托扣费核验")
        for frame in self.loop(3, raise_if_time_out=CannotFindException("Failed to get power.")):
            if frame is not None and (power := self._read_power(frame, BOARD_POWER_BOX)) is not None:
                self._record_balance(power)
                if self._pending_claim is None:
                    return power

    def _chest_action(self, frame, claim, cost, *, power=None):
        """每帧只决定一次点击。展开、选倍数、确认领取分别使用新帧。"""
        if power is None:
            power = self._read_power(frame, CHEST_POWER_BOX)
        if power is None or power < cost:
            return None
        target = _reward_multiplier(power, cost)
        boxes = self.ocr(box=self.box_of_screen(*CHEST_REWARD_BOX), frame=frame)
        amounts = []
        options = {}
        selector = None
        for box in boxes:
            digits = re.findall(r"\d+", box.name)
            if len(digits) != 1:
                continue
            value = int(digits[0])
            x, y = box.center()
            if y < self.height * 0.40:
                if x > self.width * 0.55 and 1 <= value <= MAX_CLAIM_MULTIPLIER:
                    selector = (value, box)
                else:
                    amounts.append(value)
            # 菜单按 1、2、3 倍从上到下排列。核对行位置，排除奖励图标上的数字。
            elif x > self.width * 0.55 and 1 <= value <= MAX_CLAIM_MULTIPLIER and abs(y / self.height - (0.382 + value * 0.041)) < 0.018:
                options[value] = box

        if selector is None:
            return None
        current, button = selector
        if options:
            option = options.get(target)
            return option.copy(name=f"选择 {target} 倍") if option else None
        if current != target:
            return button.copy(name=f"展开倍率菜单，目标 {target} 倍")
        # 切换后等新帧中的倍数和实际消耗都更新，避免按旧值结算。
        if amounts == [target * cost]:
            self.log_info(f"委托确认领取 {target} 倍，消耗 {target * cost}，领取前体力 {power}")
            return claim
        return None

    def _game_auto_combat_enabled(self, frame) -> bool | None:
        if self.find_one(FeatureList.auto_combat_setting, frame=frame):
            return True
        if self.find_one(FeatureList.auto_combat_check, frame=frame):
            return False
        return None

    # ── 跳过剧情动画（关卡内过场/首领出场动画） ──
    def _skip_popup_target(self, frame):
        """跳过剧情确认弹窗：未勾选时先点「不再提示」复选框，勾选后返回确认按钮。"""
        confirm = self.find_one(
            FeatureList.confirm_button_2,
            box=self.box_of_screen(*SKIP_CONFIRM_BOX),
            frame=frame,
        )
        if not confirm:
            return None
        checkbox = self.find_one(
            [FeatureList.dialog_remember_uncheck, FeatureList.dialog_remember_check],
            box=self.box_of_screen(*SKIP_REMEMBER_BOX),
            frame=frame,
        )
        if checkbox and checkbox.name == FeatureList.dialog_remember_check:
            return confirm
        return checkbox

    def _skip_animation_target(self, frame):
        if frame is None:
            return None
        popup = self._skip_popup_target(frame)
        if popup is not None:
            return popup
        skip = self.find_one(FeatureList.skip_dialog, frame=frame)
        if skip is not None:
            return skip
        story = self.find_skip_story_button(frame=frame)
        if story is not None:
            checkbox = self.find_one(
                [FeatureList.story_remember_uncheck, FeatureList.story_remember_check],
                box=self.box_of_screen(*SKIP_STORY_REMEMBER_BOX),
                frame=frame,
            )
            if checkbox is not None and checkbox.name != FeatureList.story_remember_check:
                return checkbox
            return story
        return None

    def _handle_skip_animation(self, frame) -> bool:
        """检测到跳过剧情/动画按钮或确认弹窗时点击；返回本帧是否有跳过界面。"""
        target = self._skip_animation_target(frame)
        if target is None:
            return False
        now = self.active_time()
        name = getattr(target, "name", None)
        if getattr(self, "_skip_target_name", None) == name and now < getattr(self, "_skip_retry_at", 0.0):
            return True
        self.log_info("跳过剧情动画")
        try:
            self.click(target)
        except InputFocusError:
            return False
        self._skip_target_name = name
        self._skip_retry_at = now + 0.5
        return True

    # ── 无自动战斗选项时走向宝箱并交互 ──
    @staticmethod
    def _marker_template():
        global _CHEST_MARKER_TEMPLATE
        if _CHEST_MARKER_TEMPLATE is None:
            path = ASSETS_DIR / "data" / "chest_marker.png"
            image = None
            try:
                if path.is_file():
                    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            except Exception:
                image = None
            _CHEST_MARKER_TEMPLATE = image if image is not None else False
        if _CHEST_MARKER_TEMPLATE is False:
            return None
        return _CHEST_MARKER_TEMPLATE

    @staticmethod
    def find_chest_marker(frame):
        """找关卡里「打开宝箱」目标标记（深色圆底 + 白色宝箱图标），返回 (x, y) 相对坐标。

        优先用模板匹配（对浅色地面和暗色紫色地面都有效），模板缺失时回落到暗色圆点检测。
        """
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        height, width = frame.shape[:2]
        if height < 2 or width < 2:
            return None
        bgr = np.ascontiguousarray(frame[:, :, :3])
        template = CommissionDailyTask._marker_template()
        if template is not None:
            if height != 540:
                small = cv2.resize(
                    bgr,
                    (max(1, int(round(width * 540.0 / height))), 540),
                    interpolation=cv2.INTER_AREA,
                )
            else:
                small = bgr
            sh, sw = small.shape[:2]
            x0, x1 = int(0.03 * sw), int(0.86 * sw)
            y0, y1 = int(0.18 * sh), int(0.88 * sh)
            roi = small[y0:y1, x0:x1]
            if roi.shape[0] >= template.shape[0] and roi.shape[1] >= template.shape[1]:
                result = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
                _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                if max_val >= CHEST_MARKER_MATCH_THRESHOLD:
                    cx = (max_loc[0] + template.shape[1] / 2.0 + x0) / sw
                    cy = (max_loc[1] + template.shape[0] / 2.0 + y0) / sh
                    if not (cx > 0.68 and cy > 0.80):
                        return cx, cy
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        x0, x1 = int(0.03 * width), int(0.86 * width)
        y0, y1 = int(0.18 * height), int(0.88 * height)
        roi = gray[y0:y1, x0:x1]
        mask = (roi < 90).astype(np.uint8)
        count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
        for i in range(1, count):
            x, y, w, h, area = stats[i]
            if w < CHEST_MARKER_MIN_W * width or w > CHEST_MARKER_MAX_W * width:
                continue
            if h < CHEST_MARKER_MIN_H * height or h > CHEST_MARKER_MAX_H * height:
                continue
            aspect = w / max(1, h)
            if not 0.75 <= aspect <= 1.35:
                continue
            fill = area / max(1, w * h)
            if not 0.45 <= fill <= 0.85:
                continue
            cx, cy = centroids[i][0] + x0, centroids[i][1] + y0
            if cx > 0.68 * width and cy > 0.80 * height:
                continue  # 右下角技能按钮区
            inner = gray[
                int(cy - h * 0.22) : int(cy + h * 0.22),
                int(cx - w * 0.22) : int(cx + w * 0.22),
            ]
            if inner.size == 0 or (inner > 135).mean() < 0.10:
                continue
            return cx / width, cy / height
        return None

    # ── 没有自动战斗选项时走向宝箱 ──
    def _reset_chest_approach(self, now: float) -> None:
        """开始一段新的走向宝箱（每场结算一次）：清空距离进度与绕路状态。"""
        self._chest_best_dist = None
        self._chest_best_at = now
        self._chest_dist_last = None
        self._chest_dist_at = -1e9
        self._chest_detour_until = 0.0
        self._chest_detour_side = 1
        self._chest_detour_base_best = None
        self._chest_last_detour_side = None
        self._chest_detour_failed = 0
        self._chest_look_at = 0.0
        self._chest_look_failed = False
        self._chest_offscreen_active = False
        self._chest_offscreen_entered_at = 0.0
        self._chest_offscreen_sig = None
        self._chest_offscreen_since = 0.0
        self._chest_turn_side = 0
        self._chest_turn_started = 0.0
        self._chest_last_marker_x = None
        self._chest_marker_seen_at = -1e9

    @staticmethod
    def _chest_marker_offscreen(marker) -> bool:
        """标记落在屏幕底部或左右边缘：目标在身后/画面外，只是方向指示而不是脚下目标。"""
        return (
            marker[1] >= CHEST_MARKER_BEHIND_Y
            or marker[0] <= CHEST_MARKER_EDGE_X
            or marker[0] >= 1.0 - CHEST_MARKER_EDGE_X
        )

    def _chest_dialog_buttons(self, frame):
        """OCR 打开宝箱弹窗底部的两个按钮文字，返回 ``(不领取结算框, 领取结算框)``。

        弹窗未打开时返回 ``(None, None)``。必须真的读到按钮文字才认为弹窗打开：
        战斗结束瞬间、过场和场地背景里都出现过深色按钮检测器的误判。
        """
        if frame is None:
            return None, None
        boxes = self.ocr(box=self.box_of_screen(*CHEST_DIALOG_BUTTONS_BOX), frame=frame)
        no_claim = claim = None
        for box in boxes:
            text = _compact_text(getattr(box, "name", ""))
            if "不领取" in text:
                if no_claim is None:
                    no_claim = box
            elif "领取" in text and claim is None:
                claim = box
        return no_claim, claim

    def _battle_results_return(self, frame):
        """结算页（BATTLE RESULTS）的「返回」按钮：OCR 在按钮区域读到「返回」才返回点击框。"""
        if frame is None:
            return None
        boxes = self.ocr(box=self.box_of_screen(*COMMISSION_RETURN_BOX), frame=frame)
        for box in boxes:
            if "返回" in _compact_text(getattr(box, "name", "")):
                return box
        return None

    def _read_chest_distance(self, frame, marker) -> int | None:
        """读取宝箱标记下方显示的距离数字（米）；读不出或跳变过大时返回 None。"""
        dx0, dy0, dx1, dy1 = CHEST_DISTANCE_BOX_OFFSET
        box = self.box_of_screen(
            max(0.0, marker[0] + dx0),
            max(0.0, marker[1] + dy0),
            min(1.0, marker[0] + dx1),
            min(1.0, marker[1] + dy1),
        )
        boxes = self.ocr(box=box, frame=frame)
        text = "".join(str(getattr(item, "name", "") or "") for item in boxes)
        match = re.search(r"\d{1,3}", text)
        if not match:
            return None
        value = int(match.group(0))
        if not 0 < value <= 200:
            return None
        last = getattr(self, "_chest_dist_last", None)
        if last is not None and abs(value - last) > 15:
            return None
        self._chest_dist_last = value
        return value

    def _approach_chest(self, frame) -> bool:
        """没有自动战斗选项时走向宝箱标记：按标记位置走位并定期按 F。

        标记有两种形态：
        * 画面内的位置标记（在宝箱上方，y 较小）：偏左按 W+A、偏右按 W+D、居中按 W。
          标记下方显示距离（如 34m），约 3 秒没有减少视为被地形挡住：朝一侧斜向绕路
          一段再继续朝宝箱走；同一侧连续多次绕路仍没进展时换另一侧。
        * 屏幕底部或左右边缘的方向指示（目标在身后/画面外）：不能朝前走（会一直顶
          空气墙）。先原地用鼠标把视角转向宝箱（偏左的左转、偏右的右转），把宝箱转到
          画面里再走；若调视角后标记迟迟不动（鼠标位移未生效），退回键盘转身。
        """
        now = self.active_time()
        if now - getattr(self, "_chest_call_at", -1e9) > CHEST_APPROACH_SESSION_GAP:
            self._reset_chest_approach(now)
        self._chest_call_at = now
        if now >= getattr(self, "_chest_interact_at", 0.0):
            try:
                self.send_key("f")
            except InputFocusError:
                pass
            self._chest_interact_at = now + 0.8
        marker = self.find_chest_marker(frame)
        if marker is not None:
            self._chest_last_marker_x = marker[0]
            self._chest_marker_seen_at = now
        duration = CHEST_MARKER_MOVE_DURATION
        if marker is not None and self._chest_marker_offscreen(marker):
            if not getattr(self, "_chest_offscreen_active", False):
                self._chest_offscreen_active = True
                self._chest_offscreen_entered_at = now
                self._chest_offscreen_sig = None
                self._chest_offscreen_since = now
            sig = (round(marker[0], 2), round(marker[1], 2))
            if sig != getattr(self, "_chest_offscreen_sig", None):
                self._chest_offscreen_sig = sig
                self._chest_offscreen_since = now
            # 调视角期间不做「被挡住」判定与绕路，也不往前走。
            self._chest_best_at = now
            self._chest_detour_until = 0.0
            if not getattr(self, "_chest_look_failed", False):
                if (
                    now - getattr(self, "_chest_offscreen_since", now) >= CHEST_LOOK_STALL_SECONDS
                    or now - getattr(self, "_chest_offscreen_entered_at", now) >= CHEST_LOOK_MAX_SECONDS
                ):
                    self._chest_look_failed = True
                else:
                    # 先原地调视角：偏左的左转（鼠标左移）、偏右的右转。
                    if now >= getattr(self, "_chest_look_at", 0.0):
                        side = -1 if marker[0] < 0.5 else 1
                        self.active_and_send_mouse_delta(side * CHEST_CAMERA_TURN_COUNTS, 0)
                        self._chest_look_at = now + CHEST_CAMERA_LOOK_INTERVAL
                    return True
            # 鼠标调视角没让标记移动：退回键盘转身（偏左按 W+D、偏右按 W+A，太久没转出来换边）。
            turn_side = getattr(self, "_chest_turn_side", 0)
            if not turn_side:
                turn_side = -1 if marker[0] < 0.5 else 1
                self._chest_turn_side = turn_side
                self._chest_turn_started = now
            elif now - getattr(self, "_chest_turn_started", now) >= CHEST_TURN_FLIP_SECONDS:
                turn_side = -turn_side
                self._chest_turn_side = turn_side
                self._chest_turn_started = now
            keys = ["w", "d"] if turn_side < 0 else ["w", "a"]
        else:
            self._chest_offscreen_active = False
            self._chest_turn_side = 0
            self._chest_offscreen_sig = None
            self._chest_look_failed = False
            if now < getattr(self, "_chest_detour_until", 0.0):
                keys = ["w", "d"] if getattr(self, "_chest_detour_side", 1) >= 0 else ["w", "a"]
                duration = CHEST_DETOUR_MOVE_DURATION
            elif marker is None:
                last_x = getattr(self, "_chest_last_marker_x", None)
                if last_x is None or now - getattr(self, "_chest_marker_seen_at", -1e9) > 8.0:
                    return False
                # 绕路或调视角后宝箱标记暂时不在画面里：朝它消失的方向转回去。
                keys = ["w", "a"] if last_x < 0.5 else ["w", "d"]
            else:
                keys = ["w"]
                if marker[0] < 0.44:
                    keys = ["w", "a"]
                elif marker[0] > 0.56:
                    keys = ["w", "d"]
                if now >= getattr(self, "_chest_dist_at", -1e9) + CHEST_DISTANCE_INTERVAL:
                    self._chest_dist_at = now
                    dist = self._read_chest_distance(frame, marker)
                    if dist is not None:
                        best = getattr(self, "_chest_best_dist", None)
                        if best is None or dist < best:
                            self._chest_best_dist = dist
                            self._chest_best_at = now
                best = getattr(self, "_chest_best_dist", None)
                if best is not None and now - getattr(self, "_chest_best_at", now) >= CHEST_STUCK_SECONDS:
                    last_side = getattr(self, "_chest_last_detour_side", None)
                    failed = getattr(self, "_chest_detour_failed", 0)
                    if last_side is None:
                        side, failed = 1, 0
                    elif best == getattr(self, "_chest_detour_base_best", None):
                        # 上次绕路后距离仍未减少：同一侧再试，连续多次无效才换边。
                        failed += 1
                        if failed >= CHEST_DETOUR_SIDE_TRIES:
                            side, failed = -last_side, 0
                        else:
                            side = last_side
                    else:
                        side, failed = last_side, 0
                    self._chest_detour_side = side
                    self._chest_last_detour_side = side
                    self._chest_detour_failed = failed
                    self._chest_detour_base_best = best
                    self._chest_detour_until = now + CHEST_DETOUR_SECONDS
                    # 绕路结束后再给一个完整的「卡住」观察窗口。
                    self._chest_best_at = now + CHEST_DETOUR_SECONDS
                    keys = ["w", "d"] if side >= 0 else ["w", "a"]
                    duration = CHEST_DETOUR_MOVE_DURATION
        if now >= getattr(self, "_chest_move_at", 0.0):
            try:
                self.move_keys(keys, duration)
            except InputFocusError:
                pass
            self._chest_move_at = self.active_time() + 0.2
        return True

    # ── 脚本自动战斗（上游「自动战斗」默认参数） ──
    def _auto_combat_evidence(self, red_threshold: float) -> bool:
        return battle_visible(
            self.frame,
            bar_threshold=AUTO_COMBAT_BAR_FILL,
            red_threshold=red_threshold,
            detect_timer=AUTO_COMBAT_DETECT_TIMER,
        )

    def _new_auto_combat(self) -> Combat:
        """创建脚本自动战斗：默认入战/脱战证据，入场自动锁定目标，并衔接跳过动画。"""
        return Combat(
            self,
            battle_visible=lambda: self._auto_combat_evidence(AUTO_COMBAT_RED_THRESHOLD),
            keep_battle_visible=lambda: self._auto_combat_evidence(AUTO_COMBAT_EXIT_RED_THRESHOLD),
            interrupt_action=lambda: self._handle_skip_animation(self.frame),
            auto_lock_by_default=True,
        )

    def _fight_commission(self, objective_bounds=COMMISSION_OBJECTIVE_BOX):
        """没有自动战斗选项时的保底脚本战斗：走位、战斗，脱战后按胜利条件返回。

        脱战后看到宝箱目标标记、「打开宝箱」弹窗，或目标文字变为「打开宝箱，领取任务奖励」
        等（宝箱/领取）即算胜利，交给结算阶段走位开箱。关卡里整场都显示的
        「挑战目标：击败当前敌人 / 完成委托」不能当作胜利条件。
        """
        combat = self._new_auto_combat()
        time_out = 480
        deadline = self.active_time() + time_out
        combat.combat_end_condition = lambda: self.active_time() >= deadline
        objective_box = self.box_of_screen(*objective_bounds)
        investigate = self.lang.commission.matchers_for_all_locales("investigate_objective")
        reward = self.lang.commission.matchers_for_all_locales("reward_objective")
        for frame in self.loop(time_out):
            if frame is None or self.is_loading_screen(frame):
                continue
            if self._handle_skip_animation(frame):
                continue
            enabled = self._game_auto_combat_enabled(frame)
            if enabled is True:
                # 游戏内自动战斗开着：先按 F1 关掉交给脚本。
                try:
                    self.send_key("f1")
                except InputFocusError:
                    pass
                self.sleep(self.once_sleep_time)
                continue
            try:
                if combat.combat_once(raise_if_not_found=False):
                    # 换波和演出也可能短暂脱战，下一帧再核对目标。
                    continue
                if self.find_chest_marker(frame) is not None:
                    # 首领已击败：场地里出现「打开宝箱」目标标记。
                    return
                if self._chest_dialog_buttons(frame)[0] is not None:
                    # 开箱弹窗已经打开（例如用户已按 F），直接交给结算阶段。
                    return
                objective = self.ocr(box=objective_box, frame=frame)
                text = "".join(str(getattr(box, "name", "") or "") for box in objective)
                if find_boxes_by_name(objective, reward) or any(term in text for term in DUNGEON_REWARD_TERMS):
                    return
                if find_boxes_by_name(objective, investigate) or any(
                    term in text for term in ("前往调查", "调查")
                ):
                    progress = _fraction_pair(text)
                    if progress is not None and progress[1] > 0 and progress[0] >= progress[1]:
                        # 目标进度已满（如 1/1），停止前进，交给结算阶段找宝箱/领奖界面。
                        return
                    self.send_key("w", down_time=0.6)
            except InputFocusError:
                # 游戏窗口暂时不在前台（例如用户正在操作其它窗口）：不终止整个委托，下一帧重试。
                self.sleep(self.once_sleep_time)

    def _event_challenge(self, frame, names):
        button = self.find_button(
            self.box_of_screen(*EVENT_CHALLENGE_BOX), frame=frame, thresholds=COMMISSION_START_BUTTON
        )
        if button and self.ocr(box=self.box_of_screen(*EVENT_HEADER_BOX), frame=frame, match=names):
            return button
        return None

    def _read_event_stage(self, frame) -> EventStage | None:
        power = self._read_power(frame, EVENT_POWER_BOX)
        if power is None:
            return None
        costs = self.ocr(box=self.box_of_screen(*EVENT_COST_BOX), frame=frame)
        if len(costs) != 1 or costs[0].name not in ("20", "30"):
            return None
        chapters = self.ocr(box=self.box_of_screen(*EVENT_CHAPTER_BOX), frame=frame)
        if len(chapters) == 1 and chapters[0].name:
            return EventStage(chapters[0].name, power, int(costs[0].name))
        return None

    def _event_menu_visible(self, frame):
        menu = self.lang.commission.matchers_for_all_locales("event_menu")
        return bool(self.ocr(box=self.box_of_screen(*EVENT_HEADER_BOX), frame=frame, match=menu))

    def _event_menu_target(self, frame, names):
        rows = self.ocr(box=self.box_of_screen(*EVENT_LIST_BOX), frame=frame, match=names)
        if len(rows) != 1:
            return None
        # 选中行的文字会从图标旁移到立绘右侧。其它活动也有「前往查看」。
        if rows[0].x < self.width * 0.072:
            return rows[0]
        view = self.lang.commission.matchers_for_all_locales("event_view")
        buttons = self.ocr(box=self.box_of_screen(*EVENT_VIEW_BOX), frame=frame, match=view)
        return buttons[0] if len(buttons) == 1 else None

    def _enter_event(self, names, previous: EventStage | None):
        """只挑战活动页当前选中的章节。体力不足时从关卡页逐层退出。"""
        next_input = 0.0
        selected = None
        leaving = False
        stale_since = None
        error = TimeoutError(self.tr("未能确认活动入口、关卡或体力，已停止委托。"))
        for frame in self.loop(60, raise_if_time_out=error):
            if frame is None or self.is_loading_screen(frame) or self._handle_bond_level_up(frame):
                continue
            if selected is not None and (enabled := self._game_auto_combat_enabled(frame)) is not None:
                return selected, enabled
            if self.active_time() < next_input:
                continue
            if leaving:
                if self._ui_page_appear_in_frame(page_main, frame):
                    return None
                if not (self._event_challenge(frame, names) or self._event_menu_visible(frame)):
                    continue
                self.send_key("esc")
            elif selected is not None and (
                start := self.find_button(
                    self.box_of_screen(*COMMISSION_START_BOX), frame=frame, thresholds=COMMISSION_START_BUTTON
                )
            ):
                if not self.ocr(box=self.box_of_screen(*EVENT_TEAM_TITLE_BOX), frame=frame, match=selected.chapter):
                    continue
                self.click(start)
            elif challenge := self._event_challenge(frame, names):
                stage = self._read_event_stage(frame)
                # 结算返回时可能暂时显示旧体力。未确认扣除或章节变化时不再开战。
                if stage is None:
                    continue
                if previous and stage.power >= previous.power:
                    # 结算页手动点了「不领取奖励」时体力不会扣除：明确报错而不是原地等待。
                    if stale_since is None:
                        stale_since = self.active_time()
                        self.log_warning(
                            self.tr("体力没有扣除（可能选择了不领取奖励），正在等待结算刷新。")
                        )
                    elif self.active_time() - stale_since >= 3.0:
                        raise TimeoutError(
                            self.tr("体力没有扣除（可能选择了不领取奖励），已停止委托。")
                        )
                    continue
                stale_since = None
                expected = selected or previous
                if expected and (stage.chapter != expected.chapter or stage.cost != expected.cost):
                    continue
                self._record_balance(stage.power)
                if self._pending_claim is not None:
                    continue
                if stage.power < stage.cost:
                    leaving = True
                    continue
                self._record_phase("委托导航与入场")
                selected = stage
                self.click(challenge)
            elif self._event_menu_visible(frame):
                if not (target := self._event_menu_target(frame, names)):
                    continue
                self.click(target)
            elif self._ui_page_appear_in_frame(page_main, frame):
                self.send_key("f1")
            else:
                continue
            next_input = self.active_time() + 0.8

    def _commission_dungeon_visible(self, frame, page) -> bool:
        """关卡内左上角目标文字出现且不在原页面（未通关副本无自动战斗选项时用来判进本）。"""
        if frame is None or self._ui_page_appear_in_frame(page, frame):
            return False
        boxes = self.ocr(box=self.box_of_screen(*COMMISSION_OBJECTIVE_BOX), frame=frame)
        text = "".join(str(getattr(box, "name", "") or "") for box in boxes)
        return any(
            term in text for term in ("前往调查", "调查", "宝箱", "领取奖励", "领取任务奖励")
        )

    def _enter_daily(self, page, names, group=None):
        self.ui_ensure(page)
        scroll_box = self.scroll_box
        title_box = self.box_of_screen(*self._commission_title_box())
        listing = OcrDetector(match=names, box=scroll_box)
        desired = self._difficulty_target(group)
        tier_count = self._difficulty_tier_count(group)
        difficulty_clicks = 0
        next_difficulty_click = 0.0
        difficulty_missing_since = None
        solo_clicked_at = None
        start_clicked_at = None
        loading_after_start = False

        for frame in self.loop(120):
            if frame is None:
                continue
            if self.is_loading_screen(frame):
                if solo_clicked_at is not None or start_clicked_at is not None:
                    loading_after_start = True
                continue
            if self._handle_skip_animation(frame):
                continue
            initial_auto = self._game_auto_combat_enabled(frame)
            if initial_auto is not None:
                return initial_auto
            if solo_clicked_at is not None or start_clicked_at is not None:
                # 没打过的副本没有自动战斗选项：看到关卡目标（或开始后加载完成离开原页）即算进本。
                if self._commission_dungeon_visible(frame, page):
                    self.log_info("未检测到自动战斗选项（未通关副本），使用脚本战斗。")
                    return AUTO_UNAVAILABLE
                if (
                    start_clicked_at is not None
                    and loading_after_start
                    and self.active_time() - start_clicked_at >= 2.0
                    and not self._ui_page_appear_in_frame(page, frame)
                    and not self.find_button(
                        self.box_of_screen(*COMMISSION_START_BOX),
                        frame=frame,
                        thresholds=COMMISSION_START_BUTTON,
                    )
                ):
                    self.log_info("未检测到自动战斗选项（未通关副本），使用脚本战斗。")
                    return AUTO_UNAVAILABLE

            if box := self.find_button(
                self.box_of_screen(*COMMISSION_START_BOX),
                frame=frame,
                thresholds=COMMISSION_START_BUTTON,
            ):
                self.click(box)
                start_clicked_at = self.active_time()
                self.sleep(0.1)
                continue

            if self.ocr(match=names, box=title_box, frame=frame) and (button := self._single_challenge_button(frame)):
                if desired:
                    selected = self.selected_difficulty(frame, group)
                    if selected is None:
                        if difficulty_missing_since is None:
                            difficulty_missing_since = self.active_time()
                        elif self.active_time() - difficulty_missing_since >= 5:
                            raise RuntimeError(
                                f"未能识别难度条，无法切换到难度 {self._difficulty_label(desired)}，已停止委托。"
                            )
                        continue
                    difficulty_missing_since = None
                    if selected != desired:
                        # 先确认详情面板的难度条已切到目标难度，再点单人挑战。
                        if self.active_time() >= next_difficulty_click:
                            if difficulty_clicks >= MAX_DIFFICULTY_CLICKS:
                                raise RuntimeError(
                                    f"未能切换到难度 {self._difficulty_label(desired)}（可能尚未解锁），已停止委托。"
                                )
                            self.log_info(
                                f"委托难度切换：当前 {self._difficulty_label(selected)}，"
                                f"选择 {self._difficulty_label(desired)}"
                            )
                            self._click_difficulty(tier_count, desired)
                            difficulty_clicks += 1
                            next_difficulty_click = self.active_time() + 1.0
                        continue
                    difficulty_missing_since = None
                self.click(button)
                solo_clicked_at = self.active_time()
                self.sleep(self.once_sleep_time)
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
                self.sleep(0.1)
                continue

    def _difficulty_tier_count(self, group) -> int:
        """当日委托各分类的难度档数；周常子类可覆盖为固定档数。"""
        return COMMISSION_DIFFICULTY_TIERS.get(group or "", 0)

    def _click_difficulty(self, tier_count: int, level: int) -> None:
        self.click(COMMISSION_DIFFICULTY_CENTERS[tier_count][level - 1], COMMISSION_DIFFICULTY_Y)

    def _commission_title_box(self) -> tuple[float, float, float, float]:
        """详情面板中副本标题的识别区域；周常子类使用自己的面板布局。"""
        return COMMISSION_TITLE_BOX

    def _back_on_commission_page(self, frame) -> bool:
        """结算返回后是否已回到委托列表页（周常子类改为自己的页面）。"""
        return any(self._ui_page_appear_in_frame(page, frame) for page in COMMISSION_PAGES.values())

    def _difficulty_target(self, group) -> int:
        """配置的目标难度（1 起）；未指定、活动或无效时为 0，武备等档位少的按最高档。"""
        tier_count = COMMISSION_DIFFICULTY_TIERS.get(group or "", 0)
        if not tier_count:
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
        return min(level, tier_count)

    @staticmethod
    def _difficulty_label(level: int) -> str:
        if 1 <= level <= len(DIFFICULTY_LABELS):
            return DIFFICULTY_LABELS[level - 1]
        return str(level)

    @staticmethod
    def selected_difficulty(frame, group) -> int | None:
        """识别详情面板难度条上当前选中的档位（1 起）；不适用或读不出时返回 None。"""
        tier_count = COMMISSION_DIFFICULTY_TIERS.get(group or "", 0)
        centers = COMMISSION_DIFFICULTY_CENTERS.get(tier_count)
        if frame is None or not centers or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if height < 2 or width < 2:
            return None
        cy = int(round(height * COMMISSION_DIFFICULTY_Y))
        y0, y1 = max(0, cy - 14), min(height, cy + 14)
        scores: list[int] = []
        for center in centers:
            cx = int(round(width * center))
            roi = frame[y0:y1, max(0, cx - 24) : min(width, cx + 24), :3]
            if roi.size == 0 or getattr(roi, "ndim", 0) != 3 or roi.shape[2] < 3:
                return None
            blue = roi[..., 0].astype(np.int16)
            green = roi[..., 1].astype(np.int16)
            red = roi[..., 2].astype(np.int16)
            # 选中档数字与圆环为金色（红明显高于蓝），未选中档为白色。
            gold = ((red - blue) >= 35) & (red >= 130) & (green >= 110)
            scores.append(int(gold.sum()))
        best = max(range(tier_count), key=lambda index: scores[index])
        if scores[best] < 25 or any(
            scores[index] * 2 >= scores[best] for index in range(tier_count) if index != best
        ):
            return None
        return best + 1

    def _record_phase(self, name):
        callback = getattr(getattr(self, "executor", None), "_garden_phase", None)
        if callable(callback):
            callback(name)

    def _run_boss_rotation(self, order):
        """首领挑战按顺序轮换：每打完一场退出换下一个，体力不够一次时停止。"""
        stages = list(order)
        index = self._rotation_start_index(stages)
        self._rotation_stages = stages
        self._rotation_next = stages[index]
        self._stage_multipliers = {}
        self._rotation_current = ""
        self._record_phase("委托导航与入场")
        self.ui_ensure(COMMISSION_PAGES["daily_boss"])
        cost = COMMISSION_COSTS["daily_boss"]
        power = self._get_power()
        while power >= cost:
            stage = stages[index]
            self._rotation_current = stage
            self._rotation_next = stage
            self.log_info(
                f"首领挑战轮换：挑战 {stage}（顺序 {index + 1}/{len(stages)}，"
                f"下一个 {stages[(index + 1) % len(stages)]}）"
            )
            confirmed = len(self._multipliers)
            self.run_once()
            if self._pending_claim is None or self._pending_stage != stage:
                raise RuntimeError(f"首领挑战 {stage} 未确认提交领取，未推进轮换，请核验奖励。")
            # 只有列表页连续两次读到可解释的扣费才能推进，包括体力耗尽的最后一场。
            power = self._get_power()
            if self._pending_claim is not None or len(self._multipliers) != confirmed + 1:
                raise RuntimeError(f"首领挑战 {stage} 扣费待核验，未推进轮换。")
            index = (index + 1) % len(stages)
            self._advance_rotation(stage, stages, index)
        self._rotation_next = stages[index]
        self._rotation_current = ""
        self.info["委托每日结算"] = self._summary_text(self._entry_power)
        self.ui_ensure(page_main)

    def _advance_rotation(self, stage, stages, next_index):
        next_stage = stages[next_index]
        path = str((self.config or {}).get(BOSS_ROTATION_STATE_KEY) or "").strip()
        if path:
            try:
                from garden_pilot.ap.boss_rotation import record_clear

                state = record_clear(stages, stage, path=Path(path))
                next_stage = state.get("next") or next_stage
            except Exception as exc:
                note = f"{stage} 已扣费，轮换进度保存失败，请核对后从 {next_stage} 继续。"
                self.info["首领挑战进度"] = note
                if ctx := vars(self).get("queue_context"):
                    ctx.pending_review = note
                raise RuntimeError(note) from exc
        self._rotation_next = next_stage
        self.daily_summary = self._summary_text(self._entry_power)
        self.info["委托每日结算"] = self.daily_summary
        note = f"已打完 {stage}，下次从 {self._rotation_next} 开始"
        self.info["首领挑战进度"] = note
        self.log_info(note)

    def run_once(self, previous: EventStage | None = None):
        self._record_phase("委托扣费核验" if previous else "委托导航与入场")
        stage = self.commission_name
        use_game_auto = self._sub_task_cfg("使用游戏内自动战斗")
        group = self.commission_types[stage]
        key = COMMISSION_NAME_KEYS[group][stage]
        names = self.lang.commission.matchers_for_all_locales(key) or [stage]
        event = None
        if group == "event":
            entry = self._enter_event(names, previous)
            if entry is None:
                return None
            event, initial_auto = entry
            cost = event.cost
        else:
            initial_auto = self._enter_daily(COMMISSION_PAGES[group], names, group)
            cost = COMMISSION_COSTS[group]

        self._record_phase("委托战斗")
        if not use_game_auto or initial_auto is AUTO_UNAVAILABLE:
            self._fight_commission(EVENT_OBJECTIVE_BOX if event else COMMISSION_OBJECTIVE_BOX)

        self._finish_commission(
            use_game_auto and initial_auto is True,
            cost,
            event_names=names if event else None,
        )
        return event

    def _finish_commission(self, auto_confirmed, cost, *, event_names=None):
        ctx = vars(self).get("queue_context")
        power_box = EVENT_CHEST_POWER_BOX if event_names else CHEST_POWER_BOX
        submitted_power = None
        low_read_since = None
        settled = False
        next_return = 0.0
        for frame in self.loop(480):
            if frame is None:
                continue
            if self.is_loading_screen(frame):
                self._record_phase("委托加载")
                settled |= submitted_power is not None
                continue
            if self._handle_skip_animation(frame):
                continue
            enabled = self._game_auto_combat_enabled(frame)
            if enabled is not None:
                self._record_phase("委托战斗")
                if enabled:
                    auto_confirmed = True
                elif not auto_confirmed:
                    self.send_key("f1")
                # 游戏在开箱动画中会自行关闭托管，此时只需等结算。
                self.sleep(self.once_sleep_time)
                continue
            chest_no_claim, chest_claim = self._chest_dialog_buttons(frame)
            chest_dialog_open = chest_claim is not None or chest_no_claim is not None
            if not chest_dialog_open:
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
            claim = None
            if chest_dialog_open:
                # 「打开宝箱」弹窗确实打开（OCR 读到按钮文字）：先于「返回」处理领取，
                # 避免弹窗下方的暗色背景被 COMMISSION_RETURN_BUTTON 误判成结算页「返回」。
                claim = chest_claim
            if claim is None:
                claim = self.find_button(
                    self.box_of_screen(*CHEST_CLAIM_BOX),
                    frame=frame,
                    thresholds=CHEST_CLAIM_BUTTON,
                )
            if claim:
                self._record_phase("委托结算")
                power = self._read_power(frame, power_box)
                # 入场至开箱尚未扣费。若少读高位会降低倍率，先等体力刷新，不能直接按低倍领取。
                if (not settled and submitted_power is None and power is not None
                        and _reward_multiplier(power, cost) < _reward_multiplier(self._entry_power, cost)):
                    if low_read_since is None:
                        low_read_since = self.active_time()
                    elif self.active_time() - low_read_since >= 3:
                        raise RuntimeError(f"入场体力 {self._entry_power}，开箱仅识别到 {power}，未提交领取")
                    self.sleep(self.once_sleep_time)
                    continue
                low_read_since = None
                if submitted_power is not None and power is not None and power <= submitted_power - cost:
                    self.info_set("领取后体力", power)
                    settled = True
                if (
                    not settled
                    and submitted_power is None
                    and power is not None
                    and (action := self._chest_action(frame, claim, cost, power=power))
                ):
                    if action is claim:
                        submitted_power = power
                        multiplier = _reward_multiplier(power, cost)
                        self._claim_candidate = None
                        self._pending_claim = power, multiplier, cost
                        self._pending_stage = self.commission_name
                        self.info_set("委托领取", f"{multiplier} 倍，消耗 {multiplier * cost} 体力")
                        self.info_set("领取前体力", power)
                        self.info_set("领取关卡", self.commission_name)
                        if ctx:
                            ctx.pending_review = self.tr("委托领取待核验，请核对剩余体力与奖励。")
                    if self.click(action) is False and action is claim:
                        raise RuntimeError("委托领奖未确认，已停止重复点击")
                self.sleep(self.once_sleep_time)
                continue
            if not event_names and not settled:
                # 没有自动战斗选项（未通关副本）：朝宝箱标记走位并交互，等领奖界面出现。
                self._approach_chest(frame)
            if event_names:
                if settled and self._event_challenge(frame, event_names):
                    return
            elif self._back_on_commission_page(frame):
                break

    def _run_preview(self):
        """测试页：核对委托页、体力与单人挑战按钮，不进入战斗、不领取、不消耗体力。"""
        self.daily_summary = ""
        self._entry_power = 0
        self._multipliers = []
        self._pending_claim = None
        self.ui_ensure(COMMISSION_PAGES[self.commission_type])
        power = self._get_power()
        cost = COMMISSION_COSTS[self.commission_type]
        frame = self.next_frame()
        button = self._single_challenge_button(frame) if frame is not None else None
        multiplier = _reward_multiplier(power, cost)
        summary = (
            f"{self.commission_name} · 体力 {power}/300 · 单次消耗 {cost} · "
            f"最高可领 {multiplier} 倍 · 单人挑战按钮"
            f"{'已识别' if button is not None else '未识别'} · 停在开战前（未消耗体力）"
        )
        self.daily_summary = summary
        if button is not None:
            self._garden_preview_receipt = "ap_commission_daily"
        self.info["委托每日结算"] = "测试模式：" + summary
        self.log_info("委托每日测试：" + summary)
        self.ui_ensure(page_main)
        return summary

    def run(self):
        self.daily_summary = ""
        self._entry_power = 0
        self._multipliers = []
        self._pending_claim = None
        self._pending_stage = ""
        self._rotation_current = ""
        self._rotation_stages = []
        self._rotation_next = ""
        self._stage_multipliers = {}
        if getattr(self, "_garden_preview_only", False) is True or (self.config or {}).get(TEST_MODE_KEY) is True:
            self._run_preview()
            return
        if order := self._rotation_order():
            self._run_boss_rotation(order)
            return
        if self.commission_type == "event":
            previous = None
            for _ in self.loop(7200, yield_frame=False):
                previous = self.run_once(previous)
                if previous is None:
                    return
        self._record_phase("委托导航与入场")
        self.ui_ensure(COMMISSION_PAGES[self.commission_type])
        while self._get_power() >= COMMISSION_COSTS[self.commission_type]:
            self.run_once()
        self.ui_ensure(page_main)
