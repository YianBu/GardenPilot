"""Colour analysis for the NTE fishing mini-game bar."""

from __future__ import annotations

import cv2
import numpy as np

_KERNEL = np.ones((3, 3), dtype=np.uint8)


def _mask(hsv: np.ndarray, low, high) -> np.ndarray:
    mask = cv2.inRange(hsv, np.array(low, dtype=np.uint8), np.array(high, dtype=np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _KERNEL)
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, _KERNEL)


def _pointer_center(yellow: np.ndarray) -> tuple[int, int]:
    contours, _ = cv2.findContours(yellow, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return -1, -1
    contour = max(contours, key=cv2.contourArea)
    x, _, width, _ = cv2.boundingRect(contour)
    return x + width // 2, width


def _control_zone(green: np.ndarray) -> tuple[int, int] | None:
    contours, _ = cv2.findContours(green, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if width >= 5 and height >= 5:
            candidates.append((x, y, width, height, width * height))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[4], reverse=True)
    top = sorted(candidates[:2], key=lambda item: item[0])
    left = top[0][0]
    if len(top) == 1:
        right = top[0][0] + top[0][2]
    else:
        right = max(top[0][0] + top[0][2], top[1][0] + top[1][2])
    return left, right


def detect_bar_state(image: np.ndarray | None) -> dict | None:
    """Return pointer/zone metrics for the fishing bar, or None."""
    if image is None or image.size == 0:
        return None
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    green = _mask(hsv, (50, 150, 160), (160, 220, 255))
    yellow = _mask(hsv, (20, 60, 195), (55, 200, 255))

    pointer_center, pointer_width = _pointer_center(yellow)
    zone = _control_zone(green)
    if zone is None:
        return None
    zone_left, zone_right = zone
    zone_width = zone_right - zone_left
    return {
        "zone_left": zone_left,
        "zone_right": zone_right,
        "zone_center": zone_left + zone_width // 2,
        "zone_width": zone_width,
        "image_width": int(image.shape[1]),
        "pointer_center": pointer_center,
        "pointer_width": pointer_width,
        "in_zone": zone_left <= pointer_center <= zone_right,
    }


def is_valid_bar_state(state: dict | None) -> bool:
    if state is None:
        return False
    zone_left = int(state.get("zone_left", 0))
    zone_right = int(state.get("zone_right", 0))
    pointer_center = int(state.get("pointer_center", -1))
    pointer_width = int(state.get("pointer_width", -1))
    image_width = max(1, int(state.get("image_width", 1)))
    zone_width = max(0, int(state.get("zone_width", zone_right - zone_left)))
    ratio = zone_width / image_width
    if not (0.05 <= ratio <= 0.55):
        return False
    if not (0 <= pointer_center < image_width):
        return False
    if pointer_width < 0:
        return False
    edge_zone = zone_left <= 1 or zone_right >= image_width - 2
    if edge_zone and abs(pointer_center - int((zone_left + zone_right) / 2)) > int(
        image_width * 0.38
    ):
        return False
    return True
