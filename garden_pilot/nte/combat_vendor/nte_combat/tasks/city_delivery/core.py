"""运通全城·同城派送纯逻辑(行定位/星级/占用判定)。订单行不许写死 y, 一律由 OCR 名称框推出。"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

# 订单名以这三种后缀结尾。
ORDER_SUFFIXES = ("运送", "服务", "派送")
# 长得像订单名但其实不是的界面文字。
NOT_ORDER = frozenset(
    (
        "今日派送",
        "同城派送",
        "亲自派遣",
        "派遣管理",
        "全部结算",
        "派遣司机",
        "派遣中",
        "本周都市活力",
        "司机列表",
    )
)
# 占用行右侧有倒计时/已完成。
STATUS_RE = re.compile(r"(已完成|派遣中|后刷新|\d+\s*(?:小时|时|分钟|分|天))")

# 行距 116px/1080, OCR 只认出一行时兜底。
ROW_PITCH = 116.0 / 1080
# 星带 = 名称框中心往下 0.18~0.80 个行距。
STAR_BAND = (0.18, 0.80)
# 星间距 28px、星列窗 172px、单颗星宽 9px、命中像素 25。
STAR_PITCH = 28.0 / 1080
STAR_WINDOW = 172.0 / 1080
STAR_MIN_WIDTH = 9.0 / 1080
STAR_MIN_PIXELS = 25.0 / 1080 / 1080
# 司机头像/倒计时条: 相对订单名框左边缘的 x 偏移, y 是行距比例。
AVATAR_X = (194.0 / 1080, 305.0 / 1080)
AVATAR_Y = (0.07, 0.97)
# 头像是一整块立绘; 选中行描边只一两像素厚, 用「竖实列」比例区分。
AVATAR_MIN_SOLID = 0.07
AVATAR_SOLID_COLUMN = 0.15
# 实心星橙金色, 空心星偏灰白。
GOLD_BGR = {"b": (0, 125), "g": (130, 235), "r": (195, 255)}
# 鲜艳判定 S>=90, 等价于 (max-min)/max >= 0.353。
VIVID_S = 90.0 / 255.0
VIVID_V = 90
# 刷新键亮/暗: 白底中位亮度 212, 灰底 131, 取中间当门槛。
REFRESH_LIT_LEVEL = 175.0

_HOUR_RE = re.compile(r"(\d+)\s*(?:小时|时)")
_MIN_RE = re.compile(r"(\d+)\s*分")


@dataclass(frozen=True)
class Rect:
    """OCR 文本框(帧像素)。"""

    name: str
    x: int
    y: int
    w: int
    h: int

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h


@dataclass(frozen=True)
class OrderRow:
    """一行订单。index 是本次读取里的顺序(0 起), stars=0 表示读不到。"""

    index: int
    name: str
    cx: int
    cy: int
    stars: int
    taken: bool


# ------------------------------------------------------------------ 文字分类


def is_order_name(text: str | None) -> bool:
    if not text:
        return False
    clean = str(text).strip()
    if len(clean) < 3 or clean in NOT_ORDER:
        return False
    return clean.endswith(ORDER_SUFFIXES)


def is_status_text(text: str | None) -> bool:
    if not text or is_order_name(text):
        return False
    return bool(STATUS_RE.search(str(text)))


def same_order(left: str | None, right: str | None) -> bool:
    """两个订单名是不是同一单(容忍 OCR 断字/漏字)。"""

    def norm(text):
        return re.sub(r"[\s·・,，。.!！?？:：]", "", str(text or ""))

    a, b = norm(left), norm(right)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 4 and short in long_


def rect_from_box(box) -> Rect:
    return Rect(str(box.name), int(box.x), int(box.y), int(box.width), int(box.height))


def merge_line_rects(rects, tolerance: float = 0.6) -> list[Rect]:
    """把 OCR 拆开的同一行相邻碎片拼回去(竖着重叠超 tolerance 才拼)。"""
    merged: list[Rect] = []
    for rect in sorted(rects, key=lambda r: r.cx):
        for i, cur in enumerate(merged):
            overlap = min(cur.y2, rect.y2) - max(cur.y, rect.y)
            if overlap <= 0 or overlap < min(cur.h, rect.h) * tolerance:
                continue
            gap = rect.x - cur.x2
            if gap > max(cur.h, rect.h) * 2:
                continue
            left, right = (cur, rect) if cur.x <= rect.x else (rect, cur)
            name = left.name + right.name if right.x - left.x2 <= left.h else f"{left.name} {right.name}"
            merged[i] = Rect(name, left.x, min(left.y, right.y), right.x2 - left.x,
                             max(left.y2, right.y2) - min(left.y, right.y))
            break
        else:
            merged.append(rect)
    return merged


# ------------------------------------------------------------------ 行/星带


def split_orders(rects) -> tuple[list[Rect], list[Rect]]:
    """拆成(订单名框, 状态文字框), 订单名按 y 从上到下。"""
    names = [r for r in rects if is_order_name(r.name)]
    status = [r for r in rects if is_status_text(r.name)]
    names.sort(key=lambda r: r.cy)
    return names, status


def row_pitch(centers, frame_height: int) -> float:
    """相邻订单名中心的间距中位数; 只有一行时退回 116/1080 行距。"""
    values = sorted(centers)
    diffs = [b - a for a, b in zip(values, values[1:]) if b - a > 0]
    if not diffs:
        return ROW_PITCH * frame_height
    diffs.sort()
    return float(diffs[len(diffs) // 2])


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(round(value))))


def crop_area(frame, area):
    """按归一化 (x0, y0, x1, y1) 裁一块; 裁空了返回 None。"""
    if frame is None:
        return None
    height, width = frame.shape[:2]
    x0 = _clamp(area[0] * width, 0, width - 1)
    x1 = _clamp(area[2] * width, x0 + 1, width)
    y0 = _clamp(area[1] * height, 0, height - 1)
    y1 = _clamp(area[3] * height, y0 + 1, height)
    region = frame[y0:y1, x0:x1]
    return region if region.size else None


def is_bright(region, level: float = REFRESH_LIT_LEVEL) -> bool:
    """亮底(还能点)还是暗底(灰掉点不动)。取中位亮度, 文字笔画不改变结论。"""
    if region is None or region.size == 0:
        return False
    gray = region if region.ndim == 2 else region.mean(axis=2)
    return float(np.median(gray)) >= level


def _status_owner(names: list[Rect], statuses: list[Rect], pitch: float) -> set[int]:
    """状态文字归给纵向最近的那一行(倒计时落在行中下部)。"""
    owners: set[int] = set()
    for status in statuses:
        best, best_gap = None, None
        for i, name in enumerate(names):
            gap = abs(status.cy - (name.cy + 0.52 * pitch))
            if best_gap is None or gap < best_gap:
                best, best_gap = i, gap
        if best is not None and best_gap is not None and best_gap <= 0.5 * pitch:
            owners.add(best)
    return owners


def _stars_region(frame, name: Rect, pitch: float):
    height, width = frame.shape[:2]
    x0 = _clamp(name.x - 4 * height / 1080, 0, width - 1)
    x1 = _clamp(x0 + STAR_WINDOW * height, x0 + 1, width)
    y0 = _clamp(name.cy + STAR_BAND[0] * pitch, 0, height - 1)
    y1 = _clamp(name.cy + STAR_BAND[1] * pitch, y0 + 1, height)
    return frame[y0:y1, x0:x1]


def _avatar_region(frame, name: Rect, pitch: float):
    height, width = frame.shape[:2]
    x0 = _clamp(name.x + AVATAR_X[0] * height, 0, width - 1)
    x1 = _clamp(name.x + AVATAR_X[1] * height, x0 + 1, width)
    y0 = _clamp(name.cy + AVATAR_Y[0] * pitch, 0, height - 1)
    y1 = _clamp(name.cy + AVATAR_Y[1] * pitch, y0 + 1, height)
    return frame[y0:y1, x0:x1]


def gold_mask(bgr) -> np.ndarray:
    """实心星的金色掩膜(BGR 三通道同时落在区间内)。"""
    blue = bgr[:, :, 0].astype(np.int16)
    green = bgr[:, :, 1].astype(np.int16)
    red = bgr[:, :, 2].astype(np.int16)
    return (
        (red >= GOLD_BGR["r"][0])
        & (red <= GOLD_BGR["r"][1])
        & (green >= GOLD_BGR["g"][0])
        & (green <= GOLD_BGR["g"][1])
        & (blue >= GOLD_BGR["b"][0])
        & (blue <= GOLD_BGR["b"][1])
    )


def count_stars(region, frame_height: int) -> int:
    """星带里按行投影取最厚的一条星线, 再按列分段数实心星。"""
    if region is None or region.size == 0:
        return 0
    mask = gold_mask(region)
    rows = mask.sum(axis=1)
    hits = np.where(rows > 2)[0]
    if not len(hits):
        return 0
    groups = []
    start = prev = int(hits[0])
    for y in hits[1:]:
        y = int(y)
        if y - prev > 2:
            groups.append((start, prev))
            start = y
        prev = y
    groups.append((start, prev))
    top, bottom = max(groups, key=lambda g: int(mask[g[0]:g[1] + 1].sum()))

    columns = mask[top:bottom + 1].sum(axis=0)
    min_width = STAR_MIN_WIDTH * frame_height
    min_pixels = STAR_MIN_PIXELS * frame_height * frame_height
    count, start, px = 0, None, 0
    for x, value in enumerate(columns):
        if value > 0:
            if start is None:
                start = x
            px += int(value)
            continue
        if start is not None:
            if x - start >= min_width and px >= min_pixels:
                count += 1
            start, px = None, 0
    if start is not None and len(columns) - start >= min_width and px >= min_pixels:
        count += 1
    return count


def solid_color_fraction(region, min_vertical: float = AVATAR_SOLID_COLUMN) -> float:
    """竖向上够厚的鲜艳列占比, 用来区分头像与选中描边。"""
    if region is None or region.size == 0:
        return 0.0
    upper = region.max(axis=2).astype(np.float32)
    lower = region.min(axis=2).astype(np.float32)
    safe = np.maximum(upper, 1.0)
    sat = (upper - lower) / safe
    vivid = (sat >= VIVID_S) & (upper >= VIVID_V)
    solid = vivid.sum(axis=0) >= min_vertical * region.shape[0]
    return float(solid.mean())


def read_rows(rects, frame) -> list[OrderRow]:
    """OCR 结果 + 当前帧 -> 订单行(含星级与是否被占用)。"""
    if frame is None:
        return []
    height = frame.shape[0]
    names, statuses = split_orders(rects)
    if not names:
        return []
    pitch = row_pitch([name.cy for name in names], height)
    taken_by_status = _status_owner(names, statuses, pitch)

    rows: list[OrderRow] = []
    for index, name in enumerate(names):
        stars = count_stars(_stars_region(frame, name, pitch), height)
        avatar = solid_color_fraction(_avatar_region(frame, name, pitch))
        taken = index in taken_by_status or avatar >= AVATAR_MIN_SOLID
        rows.append(OrderRow(index, name.name, name.cx, name.cy, stars, taken))
    return rows


def pick_row(rows, exclude=(), exclude_names=()) -> OrderRow | None:
    """星级最高、没被占用、读得到星、且不在排除集合里的行; 同星取靠前。

    订单行会随刷新和滚动改变位置，跨帧记录跳过项时请优先使用
    ``exclude_names``（订单名）而不是易变化的 ``exclude``（行号）。
    """
    skipped_names = [str(name) for name in exclude_names]

    def blocked(row: OrderRow) -> bool:
        return row.index in exclude or any(
            same_order(row.name, name) for name in skipped_names
        )

    usable = [r for r in rows if r.stars >= 1 and not r.taken and not blocked(r)]
    if not usable:
        return None
    return sorted(usable, key=lambda r: (-r.stars, r.index))[0]


# ------------------------------------------------------------------ 数值解析


def parse_countdown(text: str | None) -> int | None:
    """"2小时11分钟" -> 分钟数; 时间和分钟都读不到返回 None。"""
    if not text:
        return None
    hours, minutes = _HOUR_RE.search(text), _MIN_RE.search(text)
    if not hours and not minutes:
        return None
    return (int(hours.group(1)) if hours else 0) * 60 + (int(minutes.group(1)) if minutes else 0)
