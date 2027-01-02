"""希尔伯特旅馆登记前的「选择通关奖励」。

登记页（选好层级与难度后）的住宿激励一栏里有一格是更换/自选奖励入口：
辉煌岁月从难度 IV 起才有，窃语与秘辛、摩登时代相当于少了最低档（III 对应辉煌的 IV），
从难度 III 起才出现；入口所在格子随难度档位变化（辉煌 IV=第 4 格、V=第 3 格……）。

点开后是「请选择通关奖励」弹窗：先清空旧选择，再点选配置的两个奖励（只点一下，不长按），
最后点「确认」回到登记页。奖励名单按层级不同，配置里用名字保存。本模块只返回下一步操作，
不发送输入；识别不到或页面还没稳定时返回 None 等待下一帧。
"""
from __future__ import annotations

import json
import re
from unicodedata import normalize

import numpy as np

from garden_pilot.sp.engine.daily_flow.modules import hotel_difficulty
from garden_pilot.sp.engine.daily_flow.ocr import read_region_words as _read

CFG_PICKS = '选择通关奖励'
OPEN_LABEL = '选择通关奖励'
CLEAR_LABEL = '清空已选奖励'
PICK_PREFIX = '选择奖励·'
CONFIRM_LABEL = '确认选择奖励'
FIXED_LABELS = (OPEN_LABEL, CLEAR_LABEL, CONFIRM_LABEL)

# 每个层级可自选的通关奖励（从左到右的固定顺序，配置与点击都按名字对应）。
LEVEL_REWARDS = {
    '辉煌岁月': ('莫戈街惨案', '荒岛生存记', '奉承与真心', '灰姑娘', '红舞鞋', '银中剑', '最后一叶'),
    '窃语与秘辛': ('再见，骑士时代', '亡者归途', '丰草区的理发师', '变虫记', '少年的烦恼', '卑鄙者的王冠', '钻石项链'),
    '摩登时代': ('枯朽之屋的倒塌', '圣骑士之歌', '魔犬的诅咒', '直到死亡分离我们', '雷霆之击', '小办事员之死', '杀死汝爱'),
}
# 窃语与秘辛、摩登时代没有最低档：其 I 对应辉煌的 II，整体上移一档。
LEVEL_SHIFT = {'辉煌岁月': 0, '窃语与秘辛': 1, '摩登时代': 1}
TIERS = ('I', 'II', 'III', 'IV', 'V', 'VI')
FIRST_RANK = 3  # 有效档位序号（0 起）：辉煌 IV / 窃语与秘辛、摩登时代 III 起可自选。
PICK_COUNT = 2

# 登记页住宿激励一栏的四个格子（1920×1080 内容区坐标）。
SLOT_CENTERS = ((1490, 502), (1584, 502), (1678, 502), (1773, 502))
SLOT_ROWS = (478, 526)  # 检测更换图标时每格取的内部横带

# 「请选择通关奖励」弹窗（1920×1080 内容区坐标）。
TITLE_BOX = (435, 252, 730, 332)
COUNT_BOX = (830, 340, 1035, 392)
CONFIRM_BOX = (1035, 742, 1230, 784)
CONFIRM_TEXT = '确认'
TRASH_POINT = (1080, 363)
CONFIRM_POINT = (1131, 761)
TILE_BAND = (425, 495)       # 检测奖励格列用的纵向带
TILE_X_RANGE = (500, 1420)
TILE_CENTER_X = 956.0        # 7 格时整排居中于 x=956，间距 117.667
TILE_PITCH = 117.667
TILE_ROW_Y = 460
BADGE_OFFSET = (41, 43)      # 勾选圆标相对格子中心的偏移（左上角）
BADGE_WINDOW = 16            # 勾选圆标检测半窗
BADGE_WHITE = 250            # 圆标近白像素达到该数量才算已勾选（未选最多几十像素）


def is_action(label):
    return (label in FIXED_LABELS
            or (isinstance(label, str) and label.startswith(PICK_PREFIX)))


def configure(task):
    task.default_config[CFG_PICKS] = ''
    if hasattr(task, 'config_description'):
        task.config_description[CFG_PICKS] = (
            '登记前在住宿激励里自选的通关奖励（按层级分开配置，格式：{层级: [奖励一, 奖励二]}）。'
            '未配置或当前难度不到自选起始档时不执行。'
        )


def effective_rank(level, tier):
    """把各层级的难度折算到辉煌岁月的档位序号（I=0 起）；无法识别返回 None。"""
    shift = LEVEL_SHIFT.get(level)
    if shift is None or not isinstance(tier, str) or tier not in TIERS:
        return None
    return TIERS.index(tier) + shift


def selectable(level, tier):
    """当前层级与难度是否有通关奖励自选入口。"""
    rank = effective_rank(level, tier)
    return rank is not None and rank >= FIRST_RANK


def slot_index(level, tier):
    """住宿激励栏里更换/自选入口所在的格子（1 起）：辉煌 IV→4、V→3，窃语与秘辛 III→4、IV→3。"""
    rank = effective_rank(level, tier)
    if rank is None or rank < FIRST_RANK:
        return None
    index = 7 - rank
    return index if 1 <= index <= len(SLOT_CENTERS) else None


def _valid_picks(level, value):
    if isinstance(value, str):
        names = [part.strip() for part in value.split(',') if part.strip()]
    elif isinstance(value, (list, tuple)):
        names = [str(part).strip() for part in value]
    else:
        return None
    if len(names) != PICK_COUNT or len(set(names)) != PICK_COUNT:
        return None
    choices = LEVEL_REWARDS.get(level, ())
    if any(name not in choices for name in names):
        return None
    return tuple(names)


def parse_picks(raw):
    """解析配置里的各层级奖励：JSON 对象优先，也兼容 `层级=名1,名2;...` 和仅写两个名字。"""
    if isinstance(raw, dict):
        items = raw.items()
    elif isinstance(raw, str) and raw.strip():
        text = raw.strip()
        if text.startswith(('{', '[')):
            try:
                data = json.loads(text)
            except (TypeError, ValueError):
                return {}
            if not isinstance(data, dict):
                return {}
            items = data.items()
        elif '=' in text:
            pairs = []
            for chunk in re.split(r'[;|]', text):
                level, sep, value = chunk.partition('=')
                if sep:
                    pairs.append((level.strip(), value))
            items = pairs
        else:
            items = (('', text),)
    else:
        return {}
    picks = {}
    for level, value in items:
        found = _valid_picks(level, value)
        if found:
            picks[level] = found
    return picks


def picks_for(task, level):
    """当前任务配置给该层级选定的两个奖励；未配置或无效返回 None。"""
    config = getattr(task, 'config', None)
    if not isinstance(config, dict) or level not in LEVEL_REWARDS:
        return None
    raw = config.get(CFG_PICKS)
    if isinstance(raw, dict) or (isinstance(raw, str) and raw.strip()):
        picks = parse_picks(raw)
        if level in picks:
            return picks[level]
        if isinstance(raw, str) and raw.strip() and '=' not in raw and not raw.strip().startswith(('{', '[')):
            # 纯「名1,名2」只给当前设置的旅馆层级用。
            if config.get(hotel_difficulty.LEVEL) == level:
                return _valid_picks(level, raw)
    return None


def has_config(task):
    return any(picks_for(task, level) for level in LEVEL_REWARDS)


def _text(frame, task, box):
    return ''.join(normalize('NFKC', word).replace(' ', '') for word in _read(frame, task, *box))


def _refresh_like(crop):
    """住宿激励格子像不像灰色循环箭头的更换图标：无彩色、无纯白、中央偏暗、中等亮度像素只有一圈。"""
    rgb = crop[:, :, :3]
    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    sat = mx - mn
    lum = rgb.mean(axis=2)
    colorful = float(((sat > 35) & (mx > 70)).mean())
    white = float((mn > 170).mean())
    mid = (mx > 72) & (sat < 28)
    mid_fraction = float(mid.mean())
    other_bright = float(((mx > 72) & ~mid).mean())
    height, width = mx.shape
    y0, x0 = height // 2 - 6, width // 2 - 6
    center_dark = float((lum[y0:y0 + 12, x0:x0 + 12] < 65).mean())
    return (colorful < .02 and white < .03 and .06 <= mid_fraction <= .28
            and other_bright < .04 and center_dark >= .45 and 24 <= float(lum.mean()) <= 60)


def refresh_slot(frame):
    """住宿激励一栏中更换/自选图标所在的格子序号（1 起）；认不准返回 None。"""
    if getattr(frame, 'shape', ())[:2] != (1080, 1920):
        return None
    hits = []
    for index, (cx, _cy) in enumerate(SLOT_CENTERS, 1):
        crop = frame[SLOT_ROWS[0]:SLOT_ROWS[1], cx - 34:cx + 34]
        if crop.size and _refresh_like(crop):
            hits.append(index)
    return hits[0] if len(hits) == 1 else None


def open_point(frame, level, tier):
    """登记页打开选择奖励弹窗的点击点；当前难度没有该入口返回 None。"""
    index = slot_index(level, tier)
    if index is None:
        return None
    found = refresh_slot(frame)
    return SLOT_CENTERS[(found or index) - 1]


def page(frame, task):
    """当前画面是不是「请选择通关奖励」弹窗。"""
    return (getattr(frame, 'shape', ())[:2] == (1080, 1920)
            and callable(getattr(task, 'ocr', None))
            and '选择通关奖励' in _text(frame, task, TITLE_BOX))


def tile_spans(frame):
    """弹窗里横排奖励格的横向区间（左, 右），识别不稳返回 None。"""
    if getattr(frame, 'shape', ())[:2] != (1080, 1920):
        return None
    y0, y1 = TILE_BAND
    x0, x1 = TILE_X_RANGE
    profile = frame[y0:y1, x0:x1, :3].max(axis=2).mean(axis=0)
    background = float(np.percentile(profile, 10))
    active = np.flatnonzero(profile > background + 8)
    if not len(active):
        return None
    runs = np.split(active, np.flatnonzero(np.diff(active) > 5) + 1)
    spans = [(int(run[0] + x0), int(run[-1] + x0)) for run in runs if len(run) >= 55]
    spans = [span for span in spans if 80 <= span[1] - span[0] <= 135]
    if not 1 <= len(spans) <= 12:
        return None
    if len(spans) > 1:
        centers = [(left + right) / 2 for left, right in spans]
        gaps = np.diff(centers)
        if float(np.ptp(gaps)) > 25:
            return None
    return spans


def tile_centers(count):
    first = TILE_CENTER_X - (count - 1) * TILE_PITCH / 2
    return tuple((round(first + index * TILE_PITCH), TILE_ROW_Y) for index in range(count))


def marked_tiles(frame, centers):
    """每格左上角是否有白底圆形勾选标记。"""
    marks = []
    for cx, cy in centers:
        bx, by = cx - BADGE_OFFSET[0], cy - BADGE_OFFSET[1]
        badge = frame[by - BADGE_WINDOW:by + BADGE_WINDOW + 1,
                      bx - BADGE_WINDOW:bx + BADGE_WINDOW + 1, :3]
        marks.append(bool(badge.size and int((badge.min(axis=2) > 190).sum()) >= BADGE_WHITE))
    return tuple(marks)


_COUNT_RE = re.compile(r'选择数量(\d+)/(\d+)')
_ANY_COUNT_RE = re.compile(r'(\d+)/(\d+)')


def read_count(frame, task):
    """读取「选择数量 N/total」的 (N, total)；读不到返回 None。"""
    text = _text(frame, task, COUNT_BOX)
    match = _COUNT_RE.search(text) or _ANY_COUNT_RE.search(text)
    return (int(match[1]), int(match[2])) if match else None


def confirm_ready(frame, task):
    """「确认」按钮已可点（选满 2 个后才从「请先选择奖励」变为「确认」）。"""
    return _text(frame, task, CONFIRM_BOX) == CONFIRM_TEXT


def decide(marks, desired, count, confirm):
    """按当前勾选情况给出下一步：清空 / 补选目标 / 确认；状态不明返回 None。

    marks 为每格是否已勾选，desired 为目标格下标（0 起，长度 PICK_COUNT），
    count 为 OCR 读到的 (已选数, 总数) 或 None，confirm 为确认按钮文字。
    """
    if len(desired) != PICK_COUNT or len(set(desired)) != PICK_COUNT:
        return None
    marked = {index for index, on in enumerate(marks) if on}
    if count is not None and (count[0] != len(marked) or count[1] != PICK_COUNT):
        return None
    target = set(desired)
    if marked == target:
        return (CONFIRM_LABEL, None) if confirm == CONFIRM_TEXT else None
    if marked <= target and len(marked) < PICK_COUNT:
        for index in desired:
            if index not in marked:
                return (PICK_PREFIX, index)
        return None
    return (CLEAR_LABEL, None)


def entry_action(frame, task):
    """在「请选择通关奖励」弹窗上返回 (动作名, 点击点)；不在该页或状态不明返回 None。"""
    if getattr(frame, 'shape', ())[:2] != (1080, 1920) or task is None:
        return None
    level = getattr(task, '_hotel_reward_level', None)
    config = getattr(task, 'config', None)
    if not isinstance(level, str) or level not in LEVEL_REWARDS:
        level = config.get(hotel_difficulty.LEVEL) if isinstance(config, dict) else None
    picks = picks_for(task, level)
    if not picks or not page(frame, task):
        return None
    spans = tile_spans(frame)
    if not spans:
        return None
    choices = LEVEL_REWARDS[level]
    desired = tuple(choices.index(name) for name in picks)
    if max(desired) >= len(spans):
        return None
    centers = tile_centers(len(spans))
    marks = marked_tiles(frame, centers)
    step = decide(marks, desired, read_count(frame, task), _text(frame, task, CONFIRM_BOX))
    if step is None:
        return None
    label, index = step
    if label == PICK_PREFIX:
        return PICK_PREFIX + picks[desired.index(index)], centers[index]
    if label == CLEAR_LABEL:
        return CLEAR_LABEL, TRASH_POINT
    return CONFIRM_LABEL, CONFIRM_POINT
