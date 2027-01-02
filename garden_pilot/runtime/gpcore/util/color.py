"""Color masks and connected rectangles for BGR game frames."""
import cv2
import numpy as np

from gpcore.feature.Box import Box


def color_range_to_bound(color_range):
    low, high = zip(*(color_range[channel] for channel in "bgr"))
    return np.array(low, np.uint8), np.array(high, np.uint8)


def _bgr(frame):
    return frame[..., :3]


def get_mask_in_color_range(image, color_range):
    image = _bgr(image)
    if not image.size:
        return np.zeros(image.shape[:2], np.uint8), 0
    mask = cv2.inRange(image, *color_range_to_bound(color_range))
    return mask, cv2.countNonZero(mask)


def calculate_color_percentage(image, color_ranges, box=None):
    h, w = image.shape[:2]
    if box is not None:
        x, y = box.x, box.y
        right, bottom = x + box.width, y + box.height
        if not (0 <= x < right <= w and 0 <= y < bottom <= h):
            return 0
        image = image[y:bottom, x:right]
    mask, count = get_mask_in_color_range(image, color_ranges)
    return count / mask.size if mask.size else 0


def find_color_rectangles(image, color_range, min_width, min_height,
                          max_width=-1, max_height=-1, threshold=0.95, box=None):
    x0 = y0 = 0
    if box is not None:
        x0, y0 = box.x, box.y
        image = image[y0:y0 + box.height, x0:x0 + box.width]
    mask, _ = get_mask_in_color_range(image, color_range)
    if not mask.size:
        return []
    contours = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
    matches = []
    for x, y, w, h in map(cv2.boundingRect, contours):
        if w < min_width or h < min_height or (0 <= max_width < w) or (0 <= max_height < h):
            continue
        density = cv2.countNonZero(mask[y:y + h, x:x + w]) / (w * h)
        if density >= threshold:
            matches.append(Box(x0 + x, y0 + y, w, h, confidence=density))
    return matches


def mask_white(image, lower_white=255):
    bright = image >= lower_white if image.ndim == 2 else np.all(_bgr(image) >= lower_white, axis=2)
    return bright.astype(np.uint8) * 255


def is_pure_black(frame):
    return not np.any(frame)
