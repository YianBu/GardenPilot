"""Visual diagnostics adapter for GardenPilot's template matcher."""

from garden_pilot.runtime.engine.geometry import Box
from garden_pilot.runtime.engine.matching import FeatureSet as _Matcher, filter_and_sort_matches, join_list_elements, resize_image, scale_box
from garden_pilot.runtime.engine.templates import (
    Feature, TemplateFormatError, adjust_coordinates, crop_filename, read_feature_crops, read_from_json,
)
from gpcore.core.events import communicate

__all__ = [
    "Feature", "FeatureSet", "TemplateFormatError", "adjust_coordinates", "crop_filename",
    "filter_and_sort_matches", "join_list_elements", "read_feature_crops", "read_from_json", "resize_image", "scale_box",
]


class FeatureSet(_Matcher):
    def _draw_boxes_enabled(self):
        from gpcore import og

        config = getattr(og, "config", None) or {}
        app_settings = getattr(getattr(og, "app", None), "gp_config", None) or {}
        return self.debug or bool(app_settings.get("use_overlay") or config.get("screenshots_folder")
                                  or config.get("click_screenshots_folder"))

    def _emit_match(self, name, hits, region, screenshot, frame, search, query, box):
        if screenshot:
            communicate.screenshot.emit(frame, "mat", True, None)
            communicate.screenshot.emit(search, "search_area", False, box)
            communicate.screenshot.emit(query, "template", False, None)
        if name and self._draw_boxes_enabled():
            left, top, right, bottom = region
            communicate.emit_draw_box(name, hits, "red")
            label = f"search_{name}"
            communicate.emit_draw_box(label, Box(left, top, right - left, bottom - top, name=label), "blue")
