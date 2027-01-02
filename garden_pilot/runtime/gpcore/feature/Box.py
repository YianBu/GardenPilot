"""Compatibility exports for GardenPilot geometry."""
from garden_pilot.runtime.engine.geometry import (
    Box,
    average_width,
    box_intersect,
    compare_boxes,
    crop_image,
    find_box_by_name,
    find_boxes_by_name,
    find_boxes_within_boundary,
    find_highest_confidence_box,
    get_bounding_box,
    relative_box,
    sort_boxes,
)

__all__ = [
    "Box",
    "average_width",
    "box_intersect",
    "compare_boxes",
    "crop_image",
    "find_box_by_name",
    "find_boxes_by_name",
    "find_boxes_within_boundary",
    "find_highest_confidence_box",
    "get_bounding_box",
    "relative_box",
    "sort_boxes",
]
