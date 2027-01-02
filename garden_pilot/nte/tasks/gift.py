"""异环（NTE）· 羁遇赠礼：匹配角色并赠送已配置的礼物。"""

from __future__ import annotations

import re
import time

import cv2
import numpy as np

from .. import gifts
from ..base import NteDailyStep

ESC_GIFT = (0.808984, 0.709722)
GIFT_TAB = (0.802, 0.124)
CHARACTER_SLOT_X = 0.946
NAME_BOX = (0.524, 0.148, 0.750, 0.222)
COUNTER_BOX = (0.589, 0.763, 0.720, 0.813)
FULL_FAVOR_BOX = (0.789, 0.188, 0.832, 0.252)
SEND_BUTTON = (0.656, 0.787)
COUNTER_RE = re.compile(r"(?<!\d)([0-3])\s*/\s*3(?!\d)")
MAX_TOTAL_GIFTS = 10
NAME_MATCH_THRESHOLD = 0.82
GIFT_MATCH_THRESHOLD = 0.80
GIFT_ITEM_MATCH_THRESHOLD = 0.72
GIFT_HIST_MATCH_THRESHOLD = 0.78
# The character sidebar is a scrolling list, so avatars are located in the
# captured frame instead of relying on fixed row positions.
SIDEBAR_SCAN_BOX = (0.922, 0.085, 0.988, 0.905)
SIDEBAR_CENTER = (0.952, 0.5)
SIDEBAR_SCROLL_NOTCHES = -3
# While visually seeking a profile, advance about three avatar rows per scroll
# and adapt the wheel amount from the measured pixel shift of known avatars.
SIDEBAR_SEEK_SLOTS = 3.0
SIDEBAR_SEEK_START_NOTCHES = 6
SIDEBAR_SEEK_MIN_NOTCHES = 3
SIDEBAR_SEEK_MAX_NOTCHES = 12
SIDEBAR_SCROLL_SETTLE = 0.6
SIDEBAR_STABLE_INTERVAL = 0.25
SIDEBAR_STABLE_TRIES = 8
SIDEBAR_MOVE_THRESHOLD = 3.0
AVATAR_MIN_RADIUS = 0.040
AVATAR_MAX_RADIUS = 0.062
AVATAR_MIN_SPACING = 0.105
AVATAR_VISIBLE_TOP = 0.08
AVATAR_VISIBLE_BOTTOM = 0.895
AVATAR_FINGERPRINT_HALF_RATIO = 0.030
AVATAR_FINGERPRINT_SIZE = 16
AVATAR_FINGERPRINT_SHIFT = 2
AVATAR_MATCH_THRESHOLD = 0.90
AVATAR_SELECTED_RING_RATIO = 0.04
MAX_SIDEBAR_SCROLLS = 150
UNLIMIT_X_OFFSET = 0.10
UNLIMIT_Y_OFFSET = 0.74
UNLIMIT_WIDTH_REDUCTION = 0.45
FULL_FAVOR_RE = re.compile(r"(?<!\d)10(?!\d)")
# The pink chat badge sits at the lower-right of an avatar and must not be
# mistaken for the pink selection ring.
CHAT_BADGE_ANGLE_MIN = 0.2
CHAT_BADGE_ANGLE_MAX = 1.8
# After clicking an avatar the character panel needs a moment to refresh; the
# old name would otherwise be matched and the configured character skipped.
PANEL_WAIT_TIMEOUT = 3.0
PANEL_POLL_INTERVAL = 0.25
PANEL_CHANGE_THRESHOLD = 4.0
CLICK_SETTLE = 0.35
MAX_AVATAR_CLICK_ATTEMPTS = 2
# Visual portrait matching: each profile keeps a small square crop of its
# character's sidebar avatar.  Visible avatars are compared against those
# references so the roster can be scrolled without clicking every unrelated
# character just to read its name.
AVATAR_SIG_CROP = 112
AVATAR_SIG_GRID = 28
AVATAR_SIG_INNER = 0.80
AVATAR_ALIGN_SHIFTS = (-0.06, -0.03, 0.0, 0.03, 0.06)
AVATAR_ALIGN_SCALES = (0.94, 1.0, 1.06)
AVATAR_MATCH_SCORE = 0.66
AVATAR_MIN_VALID_PIXELS = 120
AVATAR_BADGE_ANGLE_MIN = 0.05
AVATAR_BADGE_ANGLE_MAX = 2.0
AVATAR_BADGE_MIN_DIST = 0.42
# Only store a portrait as a profile reference while it sits well inside the
# sidebar; avatars clipped by the viewport edges make poor references.
AVATAR_SAFE_CENTER_TOP = 0.16
AVATAR_SAFE_CENTER_BOTTOM = 0.82
# The bond panel logo sits near (28, 35) at 1920x1080 while the template's
# authored anchor is ~8 px further right, so search the corner explicitly
# instead of burning the whole wait timeout on the anchored lookup.
BOND_PANEL_BOX = (0.0, 0.0, 0.16, 0.12)
# Send animation: wait briefly, then poll the counter until it settles one
# lower instead of sleeping a flat three seconds before checking.
SEND_SETTLE = 1.2
SEND_CONFIRM_TIMEOUT = 6.0


def _avatar_grid_mask() -> np.ndarray:
    lin = np.linspace(-1.0, 1.0, AVATAR_SIG_GRID, dtype=np.float32)
    u = lin[None, :].repeat(AVATAR_SIG_GRID, 0)
    v = lin[:, None].repeat(AVATAR_SIG_GRID, 1)
    dist = np.sqrt(u * u + v * v)
    angle = np.arctan2(v, u)
    mask = dist <= 1.0
    # The pink chat badge covers the lower-right of the circle; it is not part
    # of the portrait and must not influence the comparison.
    mask &= ~(
        (angle > AVATAR_BADGE_ANGLE_MIN)
        & (angle < AVATAR_BADGE_ANGLE_MAX)
        & (dist > AVATAR_BADGE_MIN_DIST)
    )
    return mask


_AVATAR_VALID_MASK = _avatar_grid_mask()


class NteGiftTask(NteDailyStep):
    key = "nte_gift"
    name = "羁遇赠礼"
    group = "赠礼"
    requires_ocr = True
    requires_foreground = True
    required_templates = ("bond_panel", "unlimit_gift")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._sent = 0
        self._visited: list[np.ndarray] = []
        self._failed_profiles: list[str] = []
        self._avatar_refs: dict[str, list | None] = {}
        self._avatar_checked: set[str] = set()
        self._frame_cache: dict[str, np.ndarray | None] = {}

    def run_step(self) -> bool:
        self.require_ocr()
        profiles = {
            key: item
            for key, item in gifts.load_profiles().items()
            if item.get("enabled") and item.get("selected_slots")
        }
        if not profiles:
            self.result_state = "empty"
            self.evidence = "无启用的赠礼档案"
            self.log_info("没有已启用且配置了礼物的赠礼档案，跳过羁遇赠礼")
            return True
        self.status("打开羁遇赠礼")
        if not self._open_gift_panel():
            return False
        self.click_ratio(*GIFT_TAB, after_sleep=1.0)

        remaining = dict(profiles)
        self._sent = 0
        self._visited = []
        self._failed_profiles = []
        self._avatar_refs = {}
        self._avatar_checked = set()
        self._frame_cache = {}
        self._scroll_sidebar(reset=True)
        self._try_current_profile(remaining)
        self._scan_roster(remaining)
        self.ensure_main()
        if self._sent >= MAX_TOTAL_GIFTS and (remaining or self._failed_profiles):
            names = "、".join([*self._failed_profiles, *(p["display_name"] for p in remaining.values())])
            self.log_warning(f"羁遇赠礼未完成：本次已达 {MAX_TOTAL_GIFTS} 次上限，未达标或未核验：{names}")
            return False
        if self._failed_profiles:
            names = "、".join(self._failed_profiles)
            self.log_warning(f"羁遇赠礼未完成：{names} 送礼失败")
            self.log_info(f"羁遇赠礼结束，共赠送 {self._sent} 次")
            return False
        if remaining:
            # Configured characters are part of the daily routine: not finding
            # one must fail the task instead of silently reporting success.
            names = "、".join(item["display_name"] for item in remaining.values())
            self.log_warning(f"未在角色列表中找到：{names}")
            self.log_warning(f"羁遇赠礼未完成：已启用档案未匹配（{names}）")
            self.log_info(f"羁遇赠礼结束，共赠送 {self._sent} 次")
            return False
        self.log_info(f"羁遇赠礼结束，共赠送 {self._sent} 次")
        return True

    def _scan_roster(self, remaining: dict) -> None:
        """Walk the character sidebar and gift the remaining profiles.

        Profiles with a portrait reference are located visually first: the
        list is scrolled without clicking unrelated avatars and only avatars
        that resemble a remaining profile are clicked, then verified by name.
        If the visual pass reaches the end without finding everything, the
        click-every-avatar walk runs as a safety net so no profile is missed.
        """
        phase = "seek"
        seek_notches = -SIDEBAR_SEEK_START_NOTCHES
        scrolls = 0
        end_reached = False
        empty_scans = 0
        while remaining and self._sent < MAX_TOTAL_GIFTS and not self._failed_profiles:
            self.check_stop()
            frame = self._wait_sidebar_stable()
            avatars = self._detect_avatars(frame)
            if not avatars:
                # No avatars detected on screen means the frame is not usable
                # yet, not that the list ended; retry briefly before giving up.
                empty_scans += 1
                if empty_scans >= 5:
                    self.log_warning("未能识别角色列表中的头像")
                    break
                self.sleep(0.4)
                continue
            empty_scans = 0
            if phase == "seek":
                hits = self._avatar_candidates(frame, avatars, remaining)
                if hits is None:
                    # No remaining profile has a usable portrait reference.
                    phase = "walk"
                    scrolls = 0
                    end_reached = False
                    continue
                if hits:
                    score, profile_id, avatar, crop = hits[0]
                    self._visited.append(avatar["fingerprints"])
                    name = remaining[profile_id]["display_name"]
                    self.log_info(f"头像匹配：{name}（相似度 {score:.2f}）")
                    self._visit_avatar(avatar, remaining, crop=crop, relocate=True)
                    continue
                scrolls += 1
                if scrolls > MAX_SIDEBAR_SCROLLS:
                    break
                spacing = self._avatar_spacing(avatars)
                moved, shift = self._scroll_roster_measured(seek_notches, avatars)
                if moved and shift is not None and spacing > 0.0 and seek_notches:
                    per_notch = abs(shift) / abs(seek_notches)
                    if per_notch >= 1.0:
                        wanted = round(spacing * SIDEBAR_SEEK_SLOTS / per_notch)
                        wanted = max(
                            SIDEBAR_SEEK_MIN_NOTCHES,
                            min(SIDEBAR_SEEK_MAX_NOTCHES, wanted),
                        )
                        seek_notches = -wanted
                if not moved:
                    self.log_info("头像识别未命中，改为逐个查看角色")
                    self._scroll_sidebar(reset=True)
                    phase = "walk"
                    scrolls = 0
                    end_reached = False
                continue
            fresh = [
                avatar
                for avatar in avatars
                if not avatar["selected"] and not self._is_visited(avatar["fingerprints"])
            ]
            if not fresh:
                if end_reached or scrolls >= MAX_SIDEBAR_SCROLLS:
                    break
                scrolls += 1
                if not self._scroll_roster(SIDEBAR_SCROLL_NOTCHES):
                    end_reached = True
                    self.log_info("已到达角色列表末尾")
                continue
            # Only click avatars that were not visited yet; a small scroll
            # leaves most of the previous page visible, and re-clicking those
            # rows was pure wasted time.  Re-scan after every click in case
            # selecting an avatar re-centers the list.
            avatar = fresh[0]
            radius = self._median_avatar_radius(avatars)
            crop = self._avatar_crop(frame, avatar["x"], avatar["y"], radius)
            self._visited.append(avatar["fingerprints"])
            self._visit_avatar(avatar, remaining, crop=crop)

    def _open_gift_panel(self) -> bool:
        for attempt in range(3):
            if not self.open_esc_panel():
                self.log_warning(f"第 {attempt + 1} 次没有打开菜单")
                self.sleep(0.8)
                self.ensure_main()
                continue
            self.click_ratio(*ESC_GIFT, after_sleep=1.0)
            if self.wait_for("bond_panel", time_out=6.0, box=BOND_PANEL_BOX) is not None:
                self.log_info("已打开羁遇赠礼面板")
                return True
            if self.has_text("赠礼", region=(0.0, 0.0, 1.0, 0.3)):
                self.log_info("模板未命中，按文字识别到羁遇赠礼面板")
                return True
            self.log_warning(f"第 {attempt + 1} 次没有找到羁遇赠礼面板")
            self.press("esc")
            self.sleep(0.8)
            self.ensure_main()
        self.screenshot("gift_panel_missing")
        self.log_warning("没有找到羁遇赠礼面板（已保存截图）")
        return False

    def _scroll_sidebar(self, reset: bool = False) -> None:
        if reset:
            for _ in range(3):
                self.scroll_at(*SIDEBAR_CENTER, 40)
                self.sleep(0.25)
            self._wait_sidebar_stable()

    def _sidebar_diff(self, before, after) -> float:
        if before is None or after is None or before.shape != after.shape:
            return 255.0
        if before.size == 0:
            return 0.0
        return float(cv2.absdiff(before, after).mean())

    def _wait_sidebar_stable(self, tries: int = SIDEBAR_STABLE_TRIES):
        """Return the frame once the sidebar stops animating after a scroll."""
        self.next_frame()
        previous = self.frame_crop(SIDEBAR_SCAN_BOX)
        for _ in range(max(1, tries)):
            self.sleep(SIDEBAR_STABLE_INTERVAL)
            self.next_frame()
            current = self.frame_crop(SIDEBAR_SCAN_BOX)
            if self._sidebar_diff(previous, current) < SIDEBAR_MOVE_THRESHOLD:
                return self.frame
            previous = current
        return self.frame

    def _scroll_roster(self, notches: int) -> bool:
        """Scroll the avatar list once and report whether it actually moved."""
        moved, _shift = self._scroll_roster_measured(notches, None)
        return moved

    def _scroll_roster_measured(self, notches: int, before_avatars):
        """Scroll once; also measure how many pixels tracked avatars moved."""
        self.next_frame()
        before = self.frame_crop(SIDEBAR_SCAN_BOX)
        self.scroll_at(*SIDEBAR_CENTER, notches)
        self.sleep(SIDEBAR_SCROLL_SETTLE)
        settled = self._wait_sidebar_stable()
        after = self.frame_crop(SIDEBAR_SCAN_BOX)
        moved = self._sidebar_diff(before, after) >= SIDEBAR_MOVE_THRESHOLD
        if not moved or not before_avatars or settled is None:
            return moved, None
        shifts = []
        for current in self._detect_avatars(settled):
            best_score = 0.0
            best_old = None
            for old in before_avatars:
                if not old.get("fingerprints"):
                    continue
                score = max(
                    (
                        float(np.dot(a, b))
                        for a in current["fingerprints"]
                        for b in old["fingerprints"]
                    ),
                    default=0.0,
                )
                if score > best_score:
                    best_score = score
                    best_old = old
            if best_old is not None and best_score >= AVATAR_MATCH_THRESHOLD:
                shifts.append(current["y"] - best_old["y"])
        if not shifts:
            return moved, None
        return moved, float(np.median(shifts))

    @staticmethod
    def _avatar_spacing(avatars) -> float:
        ys = sorted(float(item["y"]) for item in avatars)
        gaps = [second - first for first, second in zip(ys, ys[1:]) if second - first > 1.0]
        if not gaps:
            return 0.0
        return float(np.median(gaps))

    # -------------------------------------------------------------- avatars
    def _detect_avatars(self, frame, fingerprints: bool = True) -> list[dict]:
        """Locate fully visible character avatars in the scrolling sidebar."""
        if frame is None or frame.size == 0:
            return []
        height, width = frame.shape[:2]
        x1 = max(0, min(width - 2, round(SIDEBAR_SCAN_BOX[0] * width)))
        y1 = max(0, min(height - 2, round(SIDEBAR_SCAN_BOX[1] * height)))
        x2 = max(x1 + 1, min(width, round(SIDEBAR_SCAN_BOX[2] * width)))
        y2 = max(y1 + 1, min(height, round(SIDEBAR_SCAN_BOX[3] * height)))
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0:
            return []
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        min_radius = max(6, round(height * AVATAR_MIN_RADIUS))
        max_radius = max(min_radius + 1, round(height * AVATAR_MAX_RADIUS))
        min_distance = max(8, round(height * AVATAR_MIN_SPACING))
        try:
            circles = cv2.HoughCircles(
                gray,
                cv2.HOUGH_GRADIENT,
                dp=1.2,
                minDist=min_distance,
                param1=80,
                param2=30,
                minRadius=min_radius,
                maxRadius=max_radius,
            )
        except cv2.error:
            return []
        if circles is None:
            return []
        avatars: list[dict] = []
        for cx, cy, radius in circles[0]:
            x = float(cx) + x1
            y = float(cy) + y1
            radius = float(radius)
            # Skip half-clipped avatars at the list edges: they become fully
            # visible after the next scroll and must not be clicked twice.
            if y - radius < height * AVATAR_VISIBLE_TOP:
                continue
            if y + radius > height * AVATAR_VISIBLE_BOTTOM:
                continue
            if fingerprints:
                avatar_fingerprints = self._avatar_fingerprints(frame, x, y)
                if not avatar_fingerprints:
                    continue
            else:
                avatar_fingerprints = []
            avatars.append(
                {
                    "x": x,
                    "y": y,
                    "radius": radius,
                    "fingerprints": avatar_fingerprints,
                    "selected": self._avatar_selected(frame, x, y, radius),
                }
            )
        avatars.sort(key=lambda item: item["y"])
        return avatars

    @staticmethod
    def _avatar_fingerprints(frame, x: float, y: float) -> list:
        """Small normalised portrait crops around slight centre jitter.

        The circle detector can move a centre by a pixel or two between
        frames; comparing every shifted crop keeps the same avatar matched
        without depending on the detected radius.
        """
        height, width = frame.shape[:2]
        half = max(4, round(height * AVATAR_FINGERPRINT_HALF_RATIO))
        size = 2 * half
        vectors = []
        for dy in (-AVATAR_FINGERPRINT_SHIFT, 0, AVATAR_FINGERPRINT_SHIFT):
            for dx in (-AVATAR_FINGERPRINT_SHIFT, 0, AVATAR_FINGERPRINT_SHIFT):
                left = int(round(x)) + dx - half
                top = int(round(y)) + dy - half
                if left < 0 or top < 0 or left + size > width or top + size > height:
                    continue
                crop = frame[top : top + size, left : left + size]
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                gray = cv2.GaussianBlur(gray, (5, 5), 0)
                small = cv2.resize(
                    gray,
                    (AVATAR_FINGERPRINT_SIZE, AVATAR_FINGERPRINT_SIZE),
                    interpolation=cv2.INTER_AREA,
                )
                vector = small.astype(np.float32).reshape(-1)
                vector -= float(vector.mean())
                norm = float(np.linalg.norm(vector))
                if norm < 1e-3:
                    continue
                vectors.append(vector / norm)
        return vectors

    @staticmethod
    def _avatar_selected(frame, x: float, y: float, radius: float) -> bool:
        """Detect the pink selection ring drawn around the active avatar."""
        height, width = frame.shape[:2]
        margin = int(round(radius * 1.18)) + 2
        left = max(0, int(round(x)) - margin)
        top = max(0, int(round(y)) - margin)
        right = min(width, int(round(x)) + margin + 1)
        bottom = min(height, int(round(y)) + margin + 1)
        crop = frame[top:bottom, left:right]
        if crop.size == 0:
            return False
        yy, xx = np.ogrid[: crop.shape[0], : crop.shape[1]]
        dx = xx + left - x
        dy = yy + top - y
        distance = np.sqrt(dx**2 + dy**2)
        ring = (distance >= radius * 0.84) & (distance <= radius * 1.18)
        # Exclude the lower-right chat badge area so a pink badge alone never
        # marks an unselected avatar as selected (and skipped).
        angle = np.arctan2(dy, dx)
        ring &= ~((angle > CHAT_BADGE_ANGLE_MIN) & (angle < CHAT_BADGE_ANGLE_MAX))
        if not ring.any():
            return False
        blue = crop[:, :, 0].astype(np.int16)
        green = crop[:, :, 1].astype(np.int16)
        red = crop[:, :, 2].astype(np.int16)
        pink = (
            (red > 220)
            & (green < 110)
            & (blue > 100)
            & (blue < 210)
            & (red - green > 100)
        )
        return float(pink[ring].mean()) >= AVATAR_SELECTED_RING_RATIO

    def _is_visited(self, fingerprints) -> bool:
        if not fingerprints:
            return False
        for seen in self._visited:
            for current in fingerprints:
                for reference in seen:
                    if float(np.dot(current, reference)) >= AVATAR_MATCH_THRESHOLD:
                        return True
        return False

    # ------------------------------------------------------------ portraits
    @staticmethod
    def _avatar_crop(frame, x: float, y: float, radius: float):
        """Extract a canonical square portrait crop centred on an avatar."""
        if frame is None or getattr(frame, "size", 0) == 0 or frame.ndim < 2:
            return None
        half = float(radius) * AVATAR_SIG_INNER
        if half < 4.0:
            return None
        size = AVATAR_SIG_CROP
        source = np.float32(
            [[x - half, y - half], [x + half, y - half], [x + half, y + half]]
        )
        target = np.float32([[0, 0], [size, 0], [size, size]])
        try:
            matrix = cv2.getAffineTransform(source, target)
            return cv2.warpAffine(
                frame,
                matrix,
                (size, size),
                flags=cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REPLICATE,
            )
        except cv2.error:
            return None

    @staticmethod
    def _avatar_lab(crop):
        lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
        sigma = AVATAR_SIG_CROP / AVATAR_SIG_GRID * 0.06
        return cv2.GaussianBlur(lab, (0, 0), sigma)

    @staticmethod
    def _avatar_sample(lab, shift=(0.0, 0.0), scale: float = 1.0):
        size = AVATAR_SIG_CROP
        center = size / 2.0
        half = size / 2.0 * scale
        offset_x = shift[0] * size / 2.0 * scale
        offset_y = shift[1] * size / 2.0 * scale
        lin = np.linspace(-half, half, AVATAR_SIG_GRID, dtype=np.float32)
        grid_x = (
            (center + offset_x + lin[None, :]).repeat(AVATAR_SIG_GRID, 0).astype(np.float32)
        )
        grid_y = (
            (center + offset_y + lin[:, None]).repeat(AVATAR_SIG_GRID, 1).astype(np.float32)
        )
        sample = cv2.remap(
            lab,
            grid_x,
            grid_y,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        inside = (
            (grid_x >= 0) & (grid_x <= size - 1) & (grid_y >= 0) & (grid_y <= size - 1)
        )
        return sample, _AVATAR_VALID_MASK & inside

    @classmethod
    def _avatar_reference(cls, crop) -> list:
        """Pre-sample a reference portrait over small shift/scale offsets."""
        lab = cls._avatar_lab(crop)
        variants = []
        for scale in AVATAR_ALIGN_SCALES:
            for dx in AVATAR_ALIGN_SHIFTS:
                for dy in AVATAR_ALIGN_SHIFTS:
                    variants.append(cls._avatar_sample(lab, (dx, dy), scale))
        return variants

    @staticmethod
    def _avatar_score(sample, valid, reference) -> float:
        """Mean per-channel Lab correlation against a reference portrait."""
        best = -1.0
        for ref_sample, ref_valid in reference:
            mask = valid & ref_valid
            if int(mask.sum()) < AVATAR_MIN_VALID_PIXELS:
                continue
            first = sample[mask]
            second = ref_sample[mask]
            first = first - first.mean(axis=0)
            second = second - second.mean(axis=0)
            numerator = (first * second).sum(axis=0)
            denominator = (
                np.sqrt((first * first).sum(axis=0) * (second * second).sum(axis=0)) + 1e-9
            )
            score = float((numerator / denominator).mean())
            if score > best:
                best = score
        return best

    @staticmethod
    def _median_avatar_radius(avatars) -> float:
        radii = [float(item.get("radius", 0.0)) for item in avatars]
        return float(np.median(radii)) if radii else 0.0

    @staticmethod
    def _avatar_safe_to_store(avatar: dict, height: int) -> bool:
        y = float(avatar.get("y", 0.0))
        return (
            height * AVATAR_SAFE_CENTER_TOP
            <= y
            <= height * AVATAR_SAFE_CENTER_BOTTOM
        )

    def _profile_frame(self, profile: dict):
        """Decode a profile's saved screenshot once per run."""
        if not isinstance(profile, dict):
            return None
        frame_id = str(profile.get("frame_id", "")).strip()
        if not frame_id:
            return None
        if frame_id not in self._frame_cache:
            self._frame_cache[frame_id] = gifts.load_frame(profile)
        return self._frame_cache[frame_id]

    def _selected_avatar_crop(self, frame):
        """Portrait crop of the sidebar avatar that is currently selected."""
        if frame is None or getattr(frame, "size", 0) == 0:
            return None
        avatars = self._detect_avatars(frame, fingerprints=False)
        selected = [avatar for avatar in avatars if avatar["selected"]]
        if not selected:
            return None
        avatar = selected[0]
        if not self._avatar_safe_to_store(avatar, frame.shape[0]):
            return None
        radius = self._median_avatar_radius(avatars)
        return self._avatar_crop(frame, avatar["x"], avatar["y"], radius)

    def _load_avatar_reference(self, profile_id: str, profile: dict):
        """Return (and cache) a profile's reference portrait signature."""
        if profile_id in self._avatar_checked:
            return self._avatar_refs.get(profile_id)
        self._avatar_checked.add(profile_id)
        crop = gifts.load_avatar_frame(profile)
        if crop is None:
            # Older profiles only have the full screenshot; the selected
            # sidebar avatar in it belongs to the profile's character.
            crop = self._selected_avatar_crop(self._profile_frame(profile))
            if crop is not None:
                frame_id = str(profile.get("frame_id", "")).strip()
                if frame_id:
                    try:
                        gifts.save_avatar_frame(frame_id, crop)
                    except OSError:
                        pass
        reference = None
        if crop is not None and getattr(crop, "size", 0):
            reference = self._avatar_reference(crop)
        self._avatar_refs[profile_id] = reference
        return reference

    def _learn_avatar_reference(self, profile_id: str, profile: dict, crop) -> None:
        """Persist a freshly matched avatar portrait for later runs."""
        if crop is None or getattr(crop, "size", 0) == 0:
            return
        frame_id = str(profile.get("frame_id", "")).strip()
        if frame_id:
            try:
                gifts.save_avatar_frame(frame_id, crop)
            except OSError:
                pass
        self._avatar_checked.add(profile_id)
        self._avatar_refs[profile_id] = self._avatar_reference(crop)

    def _learn_selected_avatar(self, profile_id: str, profile: dict, frame=None) -> None:
        frame = frame if frame is not None else self.frame
        crop = self._selected_avatar_crop(frame)
        if crop is not None:
            self._learn_avatar_reference(profile_id, profile, crop)

    def _avatar_candidates(self, frame, avatars, remaining: dict):
        """Rank visible avatars that look like a remaining profile.

        Returns ``None`` when no remaining profile has a portrait reference.
        """
        references = {}
        for profile_id, profile in remaining.items():
            reference = self._load_avatar_reference(profile_id, profile)
            if reference:
                references[profile_id] = reference
        if not references:
            return None
        radius = self._median_avatar_radius(avatars)
        hits = []
        for avatar in avatars:
            if avatar["selected"] or self._is_visited(avatar["fingerprints"]):
                continue
            crop = self._avatar_crop(frame, avatar["x"], avatar["y"], radius)
            if crop is None:
                continue
            sample, valid = self._avatar_sample(self._avatar_lab(crop))
            for profile_id, reference in references.items():
                score = self._avatar_score(sample, valid, reference)
                if score >= AVATAR_MATCH_SCORE:
                    hits.append((score, profile_id, avatar, crop))
        hits.sort(key=lambda item: item[0], reverse=True)
        return hits

    # --------------------------------------------------------------- matching
    @staticmethod
    def _crop_ratio(frame, box):
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        left = max(0, min(width - 1, round(x1 * width)))
        top = max(0, min(height - 1, round(y1 * height)))
        right = max(left + 1, min(width, round(x2 * width)))
        bottom = max(top + 1, min(height, round(y2 * height)))
        return frame[top:bottom, left:right]

    @staticmethod
    def _crop_pixels(frame, box):
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        left = max(0, min(width - 1, int(x1)))
        top = max(0, min(height - 1, int(y1)))
        right = max(left + 1, min(width, int(x2)))
        bottom = max(top + 1, min(height, int(y2)))
        return frame[top:bottom, left:right]

    @staticmethod
    def _gift_item_crop(frame, box):
        """Crop the gift icon and skip the count badge in the lower-right."""
        x1, y1, x2, y2 = box
        width = max(1, x2 - x1)
        height = max(1, y2 - y1)
        left = x1 + round(width * 0.06)
        top = y1 + round(height * 0.06)
        right = x2 - round(width * 0.26)
        bottom = y2 - round(height * 0.20)
        if right <= left or bottom <= top:
            return frame[max(0, y1) : max(1, y2), max(0, x1) : max(1, x2)]
        return frame[top:bottom, left:right]

    @staticmethod
    def _hist_score(first, second) -> float:
        if first is None or second is None or first.size == 0 or second.size == 0:
            return 0.0
        try:
            first_hist = cv2.calcHist([first], [0, 1], None, [8, 8], [0, 256, 0, 256])
            second_hist = cv2.calcHist([second], [0, 1], None, [8, 8], [0, 256, 0, 256])
            cv2.normalize(first_hist, first_hist)
            cv2.normalize(second_hist, second_hist)
            return float(cv2.compareHist(first_hist, second_hist, cv2.HISTCMP_CORREL))
        except cv2.error:
            return 0.0

    @staticmethod
    def _match_score(current, saved) -> float:
        if current is None or saved is None or current.size == 0 or saved.size == 0:
            return 0.0
        if current.shape != saved.shape:
            saved = cv2.resize(saved, (current.shape[1], current.shape[0]))
        if float(saved.std()) < 4.0 or float(current.std()) < 4.0:
            return 0.0
        try:
            result = cv2.matchTemplate(current, saved, cv2.TM_CCOEFF_NORMED)
            score = float(result[0, 0])
            return score if np.isfinite(score) else 0.0
        except cv2.error:
            return 0.0

    @staticmethod
    def _resize_frame(saved, current):
        if saved.shape[:2] == current.shape[:2]:
            return saved
        return cv2.resize(saved, (current.shape[1], current.shape[0]), interpolation=cv2.INTER_AREA)

    def _read_name(self) -> str:
        boxes = self.texts(NAME_BOX)
        return "".join(box.name for box in boxes).strip()

    def _read_remaining(self) -> int | None:
        self.next_frame()
        for box in self.texts(COUNTER_BOX):
            match = COUNTER_RE.search(box.name)
            if match:
                return int(match.group(1))
        return None

    def _wait_count_decrease(self, before: int, time_out: float = SEND_CONFIRM_TIMEOUT) -> int | None:
        deadline = time.time() + time_out
        while time.time() < deadline:
            remaining = self._read_remaining()
            if remaining == before - 1 and self._read_remaining() == remaining:
                return remaining
            self.sleep(0.2)
        return None

    def _match_current_profile(self, profiles: dict[str, dict]) -> str | None:
        current = self.frame
        if current is None:
            current = self.next_frame()
        current_name = self._crop_ratio(current, NAME_BOX)
        for profile_id, profile in profiles.items():
            saved = self._profile_frame(profile)
            if saved is None:
                continue
            saved = self._resize_frame(saved, current)
            saved_name = self._crop_ratio(saved, NAME_BOX)
            if self._match_score(current_name, saved_name) >= NAME_MATCH_THRESHOLD:
                return profile_id
        name = self._read_name()
        if name:
            found = gifts.find_profile(name, profiles)
            if found is not None:
                return found[0]
        return None

    def _gift_boxes(self, frame) -> list[tuple[int, int, int, int]]:
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gifts.GIFT_FIRST
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        boxes = []
        for row in range(gifts.GIFT_ROWS):
            for column in range(gifts.GIFT_COLUMNS):
                x1 = (first_x + column * gifts.GIFT_COLUMN_STEP) * width
                y1 = (first_y + row * gifts.GIFT_ROW_STEP) * height
                boxes.append(
                    (
                        round(x1),
                        round(y1),
                        round(x1 + box_width * width),
                        round(y1 + box_height * height),
                    )
                )
        return boxes

    def _has_unlimit_badge(self, frame, box) -> bool:
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = box
        box_width = max(1, x2 - x1)
        box_height = max(1, y2 - y1)
        left = max(0, x1 - round(box_width * UNLIMIT_X_OFFSET))
        top = max(0, y1 - round(box_height * UNLIMIT_Y_OFFSET))
        right = max(left + 1, x2 - round(box_width * UNLIMIT_WIDTH_REDUCTION))
        bottom = max(top + 1, y2 - round(box_height * UNLIMIT_Y_OFFSET))
        region = (left / width, top / height, right / width, bottom / height)
        return self.find("unlimit_gift", box=region, threshold=0.8) is not None

    @staticmethod
    def _gift_banner(frame) -> bool:
        # A full-width dark affinity banner covers the first gift row while
        # the counter underneath already shows the next remaining count.
        h, w = frame.shape[:2]
        strip = frame[round(.473*h):round(.525*h), round(.52*w):round(.85*w), :3]
        return bool(strip.size and np.mean(np.max(strip, axis=2) < 65) > 0.88)

    def _clear_gift_frame(self):
        for _ in range(16):
            self.check_stop()
            frame = self.next_frame()
            if frame is not None and not self._gift_banner(frame):
                return frame
            self.sleep(0.20)
        return None

    def _find_gift_box(self, profile: dict):
        saved = self._profile_frame(profile)
        if saved is None:
            return None
        blocked = set(profile.get("blocked_slots", []))

        def match_current(current):
            resized = self._resize_frame(saved, current)
            saved_boxes = self._gift_boxes(resized)
            current_boxes = self._gift_boxes(current)
            for saved_index in profile.get("selected_slots", []):
                if saved_index in blocked or saved_index >= len(saved_boxes):
                    continue
                saved_crop = self._crop_pixels(resized, saved_boxes[saved_index])
                saved_item = self._gift_item_crop(resized, saved_boxes[saved_index])
                for current_box in current_boxes:
                    current_crop = self._crop_pixels(current, current_box)
                    current_item = self._gift_item_crop(current, current_box)
                    score = self._match_score(current_crop, saved_crop)
                    if score < GIFT_MATCH_THRESHOLD:
                        # Quantity badges change after every gift; compare the
                        # icon centre separately so 48 -> 46 does not break it.
                        score = self._match_score(current_item, saved_item)
                    if score < GIFT_ITEM_MATCH_THRESHOLD:
                        score = self._hist_score(current_item, saved_item)
                        if score < GIFT_HIST_MATCH_THRESHOLD:
                            continue
                    if self._has_unlimit_badge(current, current_box):
                        self.log_warning("检测到无限礼物，跳过该格")
                        continue
                    return current_box
            return None

        # Read the original page again after the toast/selection animation.
        # A large wheel jump can skip both visible rows.
        for attempt, notches in enumerate((0, 0, 3, 3, -3, -3, -3, -3)):
            self.check_stop()
            if notches:
                self.scroll_at(0.78, 0.60, notches)
            if attempt:
                self.sleep(0.45)
            current = self._clear_gift_frame()
            if current is None:
                self.log_warning("赠礼提示仍遮挡列表，停止本次赠送")
                return None
            box = match_current(current)
            if box is not None:
                if notches:
                    self.log_info(f"滚动礼物列表后找到配置礼物（第 {attempt - 1} 次）")
                return box
        self.log_warning("没有找到已配置的礼物")
        self.screenshot("gift_not_found")
        return None

    def _try_current_profile(self, remaining: dict) -> None:
        """Match the character that is already selected when the tab opens."""
        frame = self._wait_sidebar_stable()
        profile_id = self._match_current_profile(remaining)
        if not profile_id:
            return
        profile = remaining.pop(profile_id)
        self.log_info(f"匹配角色：{profile['display_name']}")
        self._learn_selected_avatar(profile_id, profile, frame)
        if not self._give(profile_id, profile):
            self._failed_profiles.append(profile["display_name"])

    def _name_signature(self, frame) -> np.ndarray | None:
        if frame is None or frame.size == 0:
            return None
        crop = self._crop_ratio(frame, NAME_BOX)
        if crop.size == 0:
            return None
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (96, 32), interpolation=cv2.INTER_AREA).astype(np.int16)

    @staticmethod
    def _signature_diff(first, second) -> float:
        if first is None or second is None or first.shape != second.shape:
            return 255.0
        return float(np.abs(first - second).mean())

    def _wait_panel_change(self, before, timeout: float = PANEL_WAIT_TIMEOUT) -> bool:
        """Wait until the character panel shows a name different from *before*."""
        deadline = time.time() + timeout
        while True:
            self.next_frame()
            after = self._name_signature(self.frame)
            if self._signature_diff(before, after) >= PANEL_CHANGE_THRESHOLD:
                return True
            if time.time() >= deadline:
                return False
            self.sleep(PANEL_POLL_INTERVAL)

    def _locate_avatar(self, frame, avatar):
        """在最新画面上重新定位目标头像（角色栏可能仍在缓慢滚动）。"""
        target = avatar.get("fingerprints") or []
        best, best_score = None, 0.0
        for candidate in self._detect_avatars(frame):
            score = 0.0
            for left in target:
                for right in candidate["fingerprints"]:
                    dot = float(np.dot(left, right))
                    if dot > score:
                        score = dot
            if score > best_score:
                best, best_score = candidate, score
        return best if best is not None and best_score >= AVATAR_MATCH_THRESHOLD else None

    def _visit_avatar(self, avatar: dict, remaining: dict, crop=None, *, relocate: bool = False) -> None:
        frame = self.frame if self.frame is not None else self.next_frame()
        height, width = frame.shape[:2]
        if crop is None:
            crop = self._avatar_crop(
                frame, avatar["x"], avatar["y"], float(avatar.get("radius", 0.0))
            )
        current = avatar
        changed = False
        profile_id = None
        skipped = ""
        for _attempt in range(MAX_AVATAR_CLICK_ATTEMPTS):
            if relocate:
                # 头像视觉匹配后点击前重新定位：列表惯性会让旧坐标点到相邻角色。
                frame = self._wait_sidebar_stable()
                located = self._locate_avatar(frame, avatar)
                if located is not None:
                    current = located
                height, width = frame.shape[:2]
                before = self._name_signature(frame)
            else:
                frame = self.frame if self.frame is not None else self.next_frame()
                height, width = frame.shape[:2]
                before = self._name_signature(frame)
            x = current["x"] / width
            y = current["y"] / height
            self.click_ratio(x, y, after_sleep=CLICK_SETTLE)
            changed = self._wait_panel_change(before)
            if not changed:
                continue
            profile_id = self._match_current_profile(remaining)
            if profile_id:
                break
            name = self._read_name()
            if name:
                skipped = name
            if not relocate:
                break
        if not profile_id:
            if skipped:
                self.log_info(f"跳过角色：{skipped}")
            elif not changed:
                self.log_info("点击角色头像后人物面板没有刷新")
            return
        profile = remaining.pop(profile_id)
        self.log_info(f"匹配角色：{profile['display_name']}")
        if self._avatar_safe_to_store(current, height):
            self._learn_avatar_reference(profile_id, profile, crop)
        if not self._give(profile_id, profile):
            # Stop the roster traversal instead of continuing to click
            # through unrelated characters after a failed gift.
            self._failed_profiles.append(profile["display_name"])

    def _give(self, profile_id, profile: dict) -> bool:
        from ...action_log import DailyActions

        records = DailyActions("nte_gifts")
        self.next_frame()
        if any(
            FULL_FAVOR_RE.search(box.name.replace(" ", ""))
            for box in self.texts(FULL_FAVOR_BOX)
        ):
            self.log_info(f"{profile['display_name']} 好感度已满，跳过赠送")
            return True
        remaining = self._read_remaining()
        if remaining is None or self._read_remaining() != remaining:
            self.log_warning(f"{profile['display_name']}：无法读取赠送次数")
            self.screenshot("gift_count_unreadable")
            return False
        pending = records.pending(profile_id)
        if pending:
            if remaining != pending["before"] - 1:
                self.failure_state = "uncertain"
                self.log_warning(f"{profile['display_name']}：上次送礼待核验，未重复赠送")
                return False
            records.finish([profile_id], remaining)
        requested = min(3, max(1, int(profile.get("target_count", 3))))
        sent = 3 - remaining
        if sent >= requested:
            self.log_info(f"{profile['display_name']} 已达赠送目标 {sent}/{requested}")
            return True
        while sent < requested and remaining > 0 and self._sent < MAX_TOTAL_GIFTS:
            self.check_stop()
            box = self._find_gift_box(profile)
            if box is None:
                return False
            before = remaining
            height, width = self.frame.shape[:2]
            x1, y1, x2, y2 = box
            self.click_ratio((x1 + x2) / 2 / width, (y1 + y2) / 2 / height, after_sleep=0.3)
            self.check_stop()
            records.begin({profile_id: before})
            self.click_ratio(*SEND_BUTTON, after_sleep=SEND_SETTLE)
            new_remaining = self._wait_count_decrease(before, SEND_CONFIRM_TIMEOUT)
            if new_remaining is None:
                self.failure_state = "uncertain"
                self.log_warning(f"{profile['display_name']}：点击后剩余赠送次数未减少")
                self.screenshot("gift_count_unchanged")
                return False
            records.finish([profile_id], new_remaining)
            remaining = new_remaining
            sent += 1
            self._sent += 1
            self.log_info(f"{profile['display_name']} 已赠送 {sent}/{requested}")
        if sent < requested:
            self.log_warning(f"{profile['display_name']} 赠送 {sent}/{requested}，还差 {requested - sent} 次")
            return False
        return True
