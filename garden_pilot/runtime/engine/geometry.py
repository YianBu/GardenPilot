"""Pixel geometry shared by engine template matches, OCR and input targets."""

from dataclasses import dataclass
from functools import cmp_to_key
from math import hypot
from random import uniform
import re


@dataclass(init=False, repr=False)
class Box:
    x: int
    y: int
    width: int
    height: int
    confidence: float
    name: str | None

    def __init__(self, x, y, width=0, height=0, confidence=1.0, name=None, to_x=-1, to_y=-1):
        self.x, self.y = round(x), round(y)
        self.width = round(width if to_x == -1 else to_x - x) or 1
        self.height = round(height if to_y == -1 else to_y - y) or 1
        if self.width < 0 or self.height < 0:
            raise ValueError("识别框的宽和高必须为正数")
        self.confidence, self.name = confidence, name

    @property
    def right(self):
        return self.x + self.width

    @property
    def bottom(self):
        return self.y + self.height

    def __repr__(self):
        return f"{self.name}_{self.confidence:.2f}"

    def __str__(self):
        label = f"name={self.name!r}, " if self.name is not None else ""
        return (f"Box({label}x={self.x}, y={self.y}, width={self.width}, "
                f"height={self.height}, confidence={round(100 * self.confidence)})")

    def area(self):
        return self.width * self.height

    def in_boundary(self, boxes):
        return [other for other in boxes if self.contains(other)]

    def contains(self, other):
        return self.x <= other.x and self.y <= other.y and other.right <= self.right and other.bottom <= self.bottom

    def scale(self, width_ratio, height_ratio=None):
        height_ratio = width_ratio if height_ratio is None else height_ratio
        width, height = round(self.width * width_ratio), round(self.height * height_ratio)
        return Box(max(0, round(self.x + (self.width - width) / 2)),
                   max(0, round(self.y + (self.height - height) / 2)),
                   width, height, self.confidence, self.name)

    def closest_distance(self, other):
        return hypot(max(0, self.x - other.right, other.x - self.right),
                     max(0, self.y - other.bottom, other.y - self.bottom))

    def center_distance(self, other):
        x, y = self.center()
        ox, oy = other.center()
        return hypot(x - ox, y - oy)

    def relative_with_variance(self, relative_x=0.5, relative_y=0.5):
        jitter = uniform(0, 0.1)
        return round(self.x + self.width * relative_x + jitter), round(self.y + self.height * relative_y + jitter)

    def copy(self, x_offset=0, y_offset=0, width_offset=0, height_offset=0, name=None):
        return Box(self.x + x_offset, self.y + y_offset, self.width + width_offset,
                   self.height + height_offset, self.confidence, name or self.name)

    def crop_frame(self, frame):
        if frame is None:
            return None
        left, top, right, bottom = clip_region(frame, self.x, self.y, self.right, self.bottom)
        return frame[top:bottom, left:right]

    def center(self):
        return round(self.x + self.width / 2), round(self.y + self.height / 2)

    def find_closest_box(self, direction, boxes, condition=None):
        def is_in_direction(other):
            if direction == "up":
                return other.y + other.height / 2 <= self.y
            if direction == "down":
                return other.y >= self.y + self.height / 2
            if direction == "left":
                return other.x + other.width / 2 <= self.x
            if direction == "right":
                return other.x >= self.x + self.width / 2
            return direction == "all"

        return min((other for other in boxes if other is not self and is_in_direction(other)
                    and (condition is None or condition(other))), key=self.closest_distance, default=None)


def clip_region(frame, left, top, right, bottom):
    height, width = frame.shape[:2]
    left = max(0, min(width, round(left)))
    top = max(0, min(height, round(top)))
    return left, top, max(left, min(width, round(right))), max(top, min(height, round(bottom)))


def box_intersect(first, second):
    """Return whether two vertical spans are on the same reading line."""
    return max(first.y, second.y) <= min(first.bottom, second.bottom)


def compare_boxes(first, second):
    first_axes = (first.x, first.y) if box_intersect(first, second) else (first.y, first.x)
    second_axes = (second.x, second.y) if box_intersect(first, second) else (second.y, second.x)
    for left, right in zip(first_axes, second_axes):
        if left != right:
            return left - right
    confidence_delta = int((first.confidence - second.confidence) * 1000)
    if confidence_delta or first.name is None or second.name is None:
        return confidence_delta
    return (first.name > second.name) - (first.name < second.name)


def sort_boxes(boxes):
    boxes.sort(key=cmp_to_key(compare_boxes))
    return boxes


def find_highest_confidence_box(boxes):
    return max(boxes or (), key=lambda box: box.confidence, default=None)


def _labels(names):
    return (names,) if isinstance(names, (str, re.Pattern)) else tuple(names or ())


def _matches(label, text):
    return label == text if isinstance(label, str) else (
        isinstance(label, re.Pattern) and isinstance(text, str) and label.search(text) is not None
    )


def find_box_by_name(boxes, names):
    # Priority follows the caller's label order, with frame order breaking ties.
    return next((box for label in _labels(names) for box in boxes if _matches(label, box.name)), None)


def find_boxes_by_name(boxes, names):
    labels = _labels(names)
    return [box for box in boxes if any(_matches(label, box.name) for label in labels)]


def get_bounding_box(boxes):
    if not boxes:
        raise ValueError("无法求空列表的边界框")
    left, top = min(box.x for box in boxes), min(box.y for box in boxes)
    return Box(left, top, to_x=max(box.right for box in boxes), to_y=max(box.bottom for box in boxes))


def find_boxes_within_boundary(boxes, boundary_box, sort=True):
    boundary = Box(boundary_box.x, boundary_box.y, boundary_box.width, boundary_box.height)
    selected = boundary.in_boundary(boxes)
    return sort_boxes(selected) if sort else selected


def average_width(boxes):
    return int(sum(box.width for box in boxes) / len(boxes)) if boxes else 0


def crop_image(image, box=None):
    if image is None or box is None:
        return image
    cropped = box.crop_frame(image)
    return cropped[..., :3] if cropped.ndim == 3 else cropped


def relative_box(frame_width, frame_height, x, y, to_x=1, to_y=1, width=0, height=0, name=None, confidence=1.0):
    return Box(x * frame_width, y * frame_height, (width or to_x - x) * frame_width,
               (height or to_y - y) * frame_height, confidence, name)
