"""Home harvest and level-up dialog handling."""

from gpcore import TaskDisabledException

from garden_pilot.ap.engine.data.feature_list import FeatureList
from garden_pilot.ap.engine.data.page import page_home
from garden_pilot.ap.engine.home.buildings import BuildingNavigator
from garden_pilot.ap.engine.image.frame_processes import local_contrast_map


def find_levelup_popup(task, frame):
    """以经验条缎带的左折角识别升级弹窗，避开与收获页共用的变色徽章。"""
    if frame is None:
        return None
    name = task.get_feature_by_resolution(FeatureList.home_levelup_popup)
    templates = task.executor.feature_set
    feature = templates.get_feature_by_name(frame, name)
    if feature is None:
        return None
    return task.find_one(
        name,
        frame=frame,
        box=templates.get_box_by_name(frame, name).scale(1.5),
        template=local_contrast_map(feature.mat),
        frame_processor=local_contrast_map,
        threshold=0.70,
    )


_CLAIM_FEATURES = (
    FeatureList.home_building_claim,
    FeatureList.home_ranch_claim,
)
_CLAIM_RESULT_TIMEOUT = 5.0
_CLAIM_LOOP_TIMEOUT = 50.0 + len(_CLAIM_FEATURES) * _CLAIM_RESULT_TIMEOUT

# 1920x1080 实测的“部分元素微粒存储上限已满”无损领取弹窗区域与右侧确认按钮位置。
_LOSSLESS_POPUP_REGION = (0.234, 0.352, 0.766, 0.685)
_LOSSLESS_CONFIRM_POSITION = (0.655, 0.612)
_LOSSLESS_CONFIRM_TOLERANCE = (0.08, 0.08)
_LOSSLESS_OCR_INTERVAL = 0.5
_LOSSLESS_REQUIRED_TEXTS = (
    "上限已满", "部分元素微粒存储上限已满，是否仍要领取?",
    "只能领取未达到存储上限的元素微粒", "取消",
)
_LOSSLESS_CONFIRM_TEXT = "确认"
_LOSSLESS_REJECT_WORDS = ("消耗", "购买", "付费", "兑换", "充值")


def _normalize_lossless_text(text):
    return "".join(text.split()).replace("？", "?").replace(",", "，")


def find_lossless_claim_confirm(task, frame):
    """仅识别精确的无损领取弹窗，并返回右侧唯一的“确认”按钮。"""
    boxes = task.ocr(*_LOSSLESS_POPUP_REGION, frame=frame) or []
    names = [getattr(box, "name", "") for box in boxes]
    if any(word in name for name in names for word in _LOSSLESS_REJECT_WORDS):
        return None
    normalized = [_normalize_lossless_text(name) for name in names]
    confirms = [box for box, name in zip(boxes, normalized) if name == _LOSSLESS_CONFIRM_TEXT]
    required = [_normalize_lossless_text(text) for text in _LOSSLESS_REQUIRED_TEXTS]
    if len(confirms) != 1 or not all(text in normalized for text in required):
        return None
    height, width = frame.shape[:2]
    cx, cy = confirms[0].center()
    px, py = _LOSSLESS_CONFIRM_POSITION
    tx, ty = _LOSSLESS_CONFIRM_TOLERANCE
    if abs(cx / width - px) > tx or abs(cy / height - py) > ty:
        return None
    return confirms[0]


def claim_home(task):
    """收获结果出现后才记为完成，徽标残留不能触发重复收获。"""
    frame = task.next_frame()
    if not find_levelup_popup(task, frame):
        # 先核实建筑列表已退出，再按日常任务的节奏进入家园。
        nav = BuildingNavigator(task)
        if nav.list_visible(frame):
            nav.leave_list()
        elif nav.detail_visible(frame):
            nav.close()
            nav.leave_list()
        # Keep harvest navigation at the daily task's pace even for fast order scans.
        if not task.ui_goto(page_home, interval=1.5):
            raise TaskDisabledException()

    completed = set()
    pending = None
    pending_confirmed = False
    retry_at = 0.0
    next_ocr_at = None
    home_since = None
    for frame in task.loop(_CLAIM_LOOP_TIMEOUT):
        if frame is None:
            home_since = None
            continue
        if find_levelup_popup(task, frame):
            task.click(task.safe_box)
            home_since = None
            task.sleep(0.1)
            continue
        if close := task.find_one(FeatureList.home_claim_cross, frame=frame):
            if pending is not None:
                completed.add(pending)
                pending, pending_confirmed, next_ocr_at = None, False, None
            task.click(close)
            home_since = None
            task.sleep(0.1)
            continue
        now = task.active_time()
        on_home = bool(task.find_one(FeatureList.home_kibo_manage, frame=frame))
        if pending is not None and not pending_confirmed:
            if next_ocr_at is None or now >= next_ocr_at:
                next_ocr_at = now + _LOSSLESS_OCR_INTERVAL
                confirm = find_lossless_claim_confirm(task, frame)
                if confirm is not None:
                    # 每个待领取位置只点一次确认，残留弹窗不重复点击。
                    task.click(confirm)
                    pending_confirmed = True
                    home_since = None
                    task.sleep(0.1)
                    continue
        if on_home:
            if home_since is None:
                home_since = now
            elapsed = now - home_since
            if pending is not None:
                if elapsed >= _CLAIM_RESULT_TIMEOUT:
                    # 个别位置没有可领物品，但徽标仍然存在。保留另一个位置的领取机会。
                    completed.add(pending)
                    pending, pending_confirmed, next_ocr_at = None, False, None
                elif not pending_confirmed and elapsed >= 0.5 and now >= retry_at and (target := task.find_one(pending, frame=frame)):
                    task.click(target)
                    retry_at = now + 1
                if pending is not None:
                    continue
            for feature in _CLAIM_FEATURES:
                if feature not in completed and (target := task.find_one(feature, frame=frame)):
                    task.click(target)
                    pending, pending_confirmed, next_ocr_at = feature, False, None
                    retry_at = now + 1
                    home_since = now
                    break
            else:
                if elapsed >= 1:
                    return
            continue
        home_since = None
        task.sleep(0.1)
