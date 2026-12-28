"""鸣潮（WW）· 周常乐园的共用识别规则、坐标与看门狗参数。

宿主 ``GardenRunner`` 与内置引擎 ``src.task.GardenTask`` 都从这里取
"6000 进度怎么判"「哪些特征优先/跳过」「点击坐标」这类会来回漂移的规则。
"""

from __future__ import annotations

import re

POINTS_TOTAL = 6000
# 结构化进度：「当前/总数」，只认总数正好是 6000 的文本。
POINTS_PAIR_PATTERN = re.compile(r"(0|[1-9][0-9]{0,3})\s*[/／]\s*(6000)")
POINTS_PATTERN = POINTS_PAIR_PATTERN
TRAVEL_LABEL = (
    r"(?:本[周週])?[游遊]\s*[历歷]\s*值|Weekly\s*(?:Points|Progress)|"
    r"(?:Travel|Journey)(?:\s+(?:Value|Points))?"
)
TRAVEL_LABEL_PATTERN = re.compile(rf"(?:{TRAVEL_LABEL})\s*[:：]?", re.I)
TRAVEL_CAP_PATTERN = re.compile(r"已[达達]到?上限|Limit\s*Reached", re.I)
DIGITS_PATTERN = re.compile(r"^[0-9]+$")
AMBIGUOUS_SCORE_PATTERN = re.compile(r"[/／]")
# OCR 偶尔把进度区装饰小字读成低置信度数字串（如「420222」0.69），真正的
# 进度数字和「游历值」置信度都在 0.95 以上；低于该值的识别框不参与读数。
MIN_OCR_CONFIDENCE = 0.8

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
# 右下角最后一个里程碑的小区域，只用于确认周进度页与 6000 上限。
GARDEN_MILESTONE_REGION = (0.847, 0.87, 0.92, 0.95)
GARDEN_SETTLEMENT_REGION = (0.373, 0.346, 0.859, 0.615)

DEFAULT_MAX_RUNTIME_SECONDS = 7200.0
DEFAULT_INACTIVITY_TIMEOUT = 300.0


def garden_feature_names(names) -> list[str]:
    return [name for name in names if str(name).startswith("garden_")]


def _iter_names(texts):
    for item in texts or ():
        confidence = getattr(item, "confidence", None)
        if isinstance(confidence, (int, float)) and confidence < MIN_OCR_CONFIDENCE:
            continue
        name = str(getattr(item, "name", item))
        if name:
            yield name


def _same_row(left, right, *, adjacent=False):
    if not hasattr(left, "x") or not hasattr(right, "x"):
        return True
    overlap = min(left.y + left.height, right.y + right.height) - max(left.y, right.y)
    if overlap < min(left.height, right.height) / 2 or left.x >= right.x:
        return False
    return not adjacent or right.x <= left.x + left.width + max(left.height, right.height)


def _score_text(texts) -> str | None:
    """只拼接同一行的分数。结算页可在游历值之前列出其他统计。"""
    parts = [(box, name.strip()) for box in texts or () for name in _iter_names((box,)) if name.strip()]
    for (left, a), (right, b) in zip(parts, parts[1:]):
        split = a.endswith(("/", "／")) or b.startswith(("/", "／"))
        if (split or TRAVEL_LABEL_PATTERN.fullmatch(a)) and not _same_row(left, right, adjacent=split):
            return None
    text = " ".join(name for _, name in parts)
    fields = re.split(TRAVEL_LABEL, text, flags=re.I)
    if len(fields) == 1:
        return text.removeprefix("本周").strip()
    if len(fields) != 2:
        return None
    before, after = (part.strip(" :：") for part in fields)
    if before and after and (AMBIGUOUS_SCORE_PATTERN.search(before) or TRAVEL_CAP_PATTERN.search(before)
                             or re.fullmatch(r"[\d., +\-]+", before)):
        return None
    if TRAVEL_CAP_PATTERN.fullmatch(after or before):
        return f"{POINTS_TOTAL}/{POINTS_TOTAL}"
    return after or before


def parse_garden_points(texts) -> list[tuple[int, int]]:
    match = POINTS_PAIR_PATTERN.fullmatch(_score_text(texts) or "")
    return [(int(match[1]), POINTS_TOTAL)] if match else []


def garden_progress(texts) -> int | None:
    """多个读数矛盾、缺分母或超出上限时均保留未知。"""
    pairs = parse_garden_points(texts)
    if not pairs or pairs[0][0] > POINTS_TOTAL:
        return None
    return pairs[0][0]


def _trimmed_names(texts) -> list[str]:
    return [name.strip() for name in _iter_names(texts) if name.strip()]


def _split_points(names: list[str]) -> int | None:
    if not names or any(AMBIGUOUS_SCORE_PATTERN.search(name) for name in names):
        return None
    if sum(bool(TRAVEL_LABEL_PATTERN.fullmatch(name)) for name in names) != 1:
        return None
    numbers = [int(name) for name in names if DIGITS_PATTERN.fullmatch(name)]
    if len(numbers) != 1 or numbers[0] > POINTS_TOTAL:
        return None
    return numbers[0]


def parse_garden_split_points(texts) -> int | None:
    """分行周进度页：独立游历值标签 + 唯一合法纯数字 0..6000。

    含斜杠的文本属于原有「当前/总数」格式，这里一律不采信；
    「470%122」这类非纯数字噪声忽略。
    """
    return _split_points(_trimmed_names(texts))


def milestone_confirms_total(texts) -> bool:
    """右下最后一个里程碑小区域必须出现准确 6000，且不能有其它纯数字。"""
    names = _trimmed_names(texts)
    numbers = [name for name in names if DIGITS_PATTERN.fullmatch(name)]
    return bool(numbers) and all(name == str(POINTS_TOTAL) for name in numbers)


def garden_progress_needs_milestone(texts) -> bool:
    """只有分行周进度页才需要同帧 OCR 右下里程碑；严格分数保持原行为。"""
    return _split_points(_trimmed_names(texts)) is not None


def garden_weekly_progress(progress_texts, milestone_texts=None) -> int | None:
    """单帧周页面严格识别。

    - 含斜杠时完全沿用原有严格分数逻辑（含矛盾分数返回 None）。
    - 分行页面需要游历值标签、唯一纯数字和同帧里程碑准确 6000 共同成立。
    """
    boxes = list(progress_texts or ())
    names = _trimmed_names(boxes)
    if any(AMBIGUOUS_SCORE_PATTERN.search(name) or TRAVEL_CAP_PATTERN.search(name) for name in names):
        return garden_progress(boxes)
    progress = _split_points(names)
    if progress is None or not milestone_confirms_total(milestone_texts):
        return None
    return progress


def is_weekly_garden_completed(texts) -> bool:
    return garden_progress(texts) == POINTS_TOTAL


def is_garden_settlement_done(texts) -> bool:
    """仅确认积分未满时允许再开局。其余情况返回周页面复核。"""
    progress = garden_progress(texts)
    return progress is None or progress == POINTS_TOTAL


def choose_best_garden_match(matches):
    """按优先级（跳过/不感兴趣）挑出置信度最高的乐园按钮。"""
    for name in PRIORITY_FEATURES:
        priority = [box for box in matches if getattr(box, "name", None) == name]
        if priority:
            return max(priority, key=lambda box: box.confidence)
    return max(matches, key=lambda box: box.confidence, default=None)
