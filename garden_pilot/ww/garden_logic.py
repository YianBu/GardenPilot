"""鸣潮（WW）· 周常乐园的共用识别规则、坐标与看门狗参数。

宿主 ``GardenRunner`` 与内置引擎 ``src.task.GardenTask`` 都从这里取
"6000 进度怎么判"「哪些特征优先/跳过」「点击坐标」这类会来回漂移的规则。
"""

from __future__ import annotations

import re

POINTS_TOTAL = 6000
# 结构化进度：「当前/总数」，只认总数正好是 6000 的文本。
POINTS_PAIR_PATTERN = re.compile(r"(\d+)\s*/\s*(\d+)")
# 兜底：OCR 丢斜杠或只读出总数时，只认独立数字 6000（不匹配 16000/60000）。
POINTS_TOKEN_PATTERN = re.compile(r"(?<!\d)6000(?!\d)")
POINTS_PATTERN = POINTS_PAIR_PATTERN

PRIORITY_FEATURES = ("garden_get_skip", "garden_not_interested_confirm")
SKIPPED_FEATURES = ("garden_get_confirm_gray", "garden_not_interested_confirm")

GARDEN_ENTER_CLICK = (0.246, 0.486)
GARDEN_BLESSING_CLICKS = (
    (965 / 1920, 860 / 1080),
    (700 / 1920, 666 / 1080),
    (1600 / 1920, 900 / 1080),
)
GARDEN_WEEKLY_PAGE_CLICKS = (
    (0.343, 0.129),
    (0.927, 0.893),
    (0.927, 0.893),
)
GARDEN_BACK_PAGE_CLICKS = (
    (0.927, 0.893),
    (0.927, 0.893),
)
GARDEN_PROGRESS_REGION = (0.102, 0.793, 0.284, 0.956)
GARDEN_SETTLEMENT_REGION = (0.373, 0.346, 0.859, 0.615)

DEFAULT_MAX_RUNTIME_SECONDS = 7200.0
DEFAULT_INACTIVITY_TIMEOUT = 300.0


def garden_feature_names(names) -> list[str]:
    return [name for name in names if str(name).startswith("garden_")]


def _iter_names(texts):
    for item in texts or ():
        name = str(getattr(item, "name", item))
        if name:
            yield name


def parse_garden_points(texts) -> list[tuple[int, int]]:
    """Return (current, total) pairs whose total is exactly 6000."""
    pairs: list[tuple[int, int]] = []
    for name in _iter_names(texts):
        for match in POINTS_PAIR_PATTERN.finditer(name):
            current, total = int(match.group(1)), int(match.group(2))
            if total == POINTS_TOTAL:
                pairs.append((current, total))
    return pairs


def _has_pair_syntax(texts) -> bool:
    return any(POINTS_PAIR_PATTERN.search(name) for name in _iter_names(texts))


def is_weekly_garden_completed(texts) -> bool:
    """本周乐园进度是否已满：优先看 ``x/6000`` 且 x>=6000，退化时看独立 6000。"""
    pairs = parse_garden_points(texts)
    if pairs:
        return any(current >= total for current, total in pairs)
    if _has_pair_syntax(texts):
        return False
    return any(POINTS_TOKEN_PATTERN.search(name) for name in _iter_names(texts))


def is_garden_settlement_done(texts) -> bool:
    """结算页是否该直接返回（已达上限/无法判断），否则 False 表示还能「再次进行」。"""
    pairs = parse_garden_points(texts)
    if pairs:
        return not any(current < total for current, total in pairs)
    if _has_pair_syntax(texts):
        return True
    tokens = sum(len(POINTS_TOKEN_PATTERN.findall(name)) for name in _iter_names(texts))
    return tokens != 1


def choose_best_garden_match(matches):
    """按优先级（跳过/不感兴趣）挑出置信度最高的乐园按钮。"""
    for name in PRIORITY_FEATURES:
        priority = [box for box in matches if getattr(box, "name", None) == name]
        if priority:
            return max(priority, key=lambda box: box.confidence)
    return max(matches, key=lambda box: box.confidence, default=None)
