"""OpenCV matching with the game engines' template and region conventions."""

import math
from pathlib import Path
import sys
from threading import RLock

import cv2
import numpy as np

from garden_pilot.runtime.engine.geometry import Box, clip_region, sort_boxes
from garden_pilot.runtime.engine.templates import CocoCatalog, TemplateFormatError, index_crops, read_feature_crops
from garden_pilot.paths import RESOURCE_DIR


def usable_image(image):
    return (isinstance(image, np.ndarray) and image.ndim in (2, 3) and image.size > 0
            # 2-channel templates are Lab a/b slices (e.g. is_current_char) used by direct comparisons.
            and (image.ndim == 2 or image.shape[2] in (1, 2, 3, 4))
            and image.dtype in (np.dtype("uint8"), np.dtype("float32")))


def resize_image(image, frame_height, target_height):
    if target_height <= 0 or frame_height < 1.5 * target_height or not usable_image(image):
        return image, 1.0
    factor = target_height / frame_height
    return _resize(image, factor), factor


def _resize(image, scale, interpolation=cv2.INTER_AREA):
    height, width = image.shape[:2]
    return cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))),
                      interpolation=interpolation)


def scale_box(box, scale_factor):
    box.x, box.y = round(box.x / scale_factor), round(box.y / scale_factor)
    box.width, box.height = max(1, round(box.width / scale_factor)), max(1, round(box.height / scale_factor))


def join_list_elements(value):
    if value is None:
        return ""
    return "".join(map(str, value)) if isinstance(value, list) else str(value)


def _asset_path(path):
    if not path:
        return ""
    path = Path(path)
    if path.is_absolute():
        return str(path)
    entry = Path(sys.executable if getattr(sys, "frozen", False) else sys.argv[0]).resolve().parent
    for base in (entry, Path.cwd(), RESOURCE_DIR):
        guess = base / path
        if guess.exists():
            return str(guess)
    return str((Path.cwd() / path).resolve())


def _native_image(image):
    if not usable_image(image):
        return None
    if image.ndim == 3:
        if image.shape[2] == 1:
            return image[..., 0]
        return image[..., :3]
    return image


def _gray(image):
    return image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _channels_for_match(search, template):
    if search.ndim != template.ndim:
        if search.ndim == 2:
            search = cv2.cvtColor(search, cv2.COLOR_GRAY2BGR)
        else:
            template = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    if search.dtype != template.dtype:
        template = template.astype(search.dtype)
    return search, template


def _prep(image, grayscale, edges):
    if not grayscale and not edges:
        return image
    gray = _gray(image)
    if not edges:
        return gray
    return cv2.Canny(gray.astype(np.uint8, copy=False), *edges)


def _overlap_suppression(scores, threshold, width, height):
    """Select peaks by score and suppress any candidate intersecting a selected rectangle."""
    eligible = np.isfinite(scores) & (scores >= threshold)
    indexes = np.flatnonzero(eligible)
    flat = scores.ravel()
    order = indexes[np.argsort(-flat[indexes], kind="stable")]
    columns = scores.shape[1]
    for index in order:
        y, x = divmod(int(index), columns)
        if not eligible[y, x]:
            continue
        yield (x, y), float(scores[y, x])
        eligible[max(0, y - height + 1):y + height, max(0, x - width + 1):x + width] = False


def filter_and_sort_matches(result, threshold, w, h):
    return list(_overlap_suppression(result, threshold, w, h))


def _score_map(search, template, method, mask):
    if method in (cv2.TM_CCOEFF, cv2.TM_CCOEFF_NORMED):
        # Centered correlation has no evidence when the template has no intensity variation.
        channels = [template] if template.ndim == 2 else np.moveaxis(template, -1, 0)
        distinct = False
        for index, channel in enumerate(channels):
            if mask is None:
                sample = channel
            else:
                active = mask if mask.ndim == 2 else mask[..., index]
                sample = channel[active != 0]
            if sample.size and np.ptp(sample) > 0:
                distinct = True
                break
        if not distinct:
            return None
    scores = cv2.matchTemplate(search, template, method, mask=mask)
    if method == cv2.TM_SQDIFF_NORMED:
        scores = 1.0 - scores
    elif method == cv2.TM_SQDIFF:
        scores = -scores
    np.copyto(scores, -np.inf, where=~np.isfinite(scores))
    # Normalized methods can overshoot a little due to floating point arithmetic.
    if method in (cv2.TM_CCOEFF_NORMED, cv2.TM_CCORR_NORMED, cv2.TM_SQDIFF_NORMED):
        np.minimum(scores, 1, out=scores)
    return scores


class FeatureSet:
    def __init__(self, debug=False, coco_json=None, default_horizontal_variance=0.002,
                 default_vertical_variance=0.002, default_threshold=0.95, feature_processor=None,
                 hcenter_features=None, vcenter_features=None, template_folder=None):
        self.coco_json = _asset_path(coco_json)
        self.template_folder = _asset_path(template_folder)
        self._crops = index_crops(self.template_folder)
        self._coco = None
        self._processed_images = set()
        self.feature_processor = feature_processor
        self.hcenter_features = set(hcenter_features or ())
        self.vcenter_features = set(vcenter_features or ())
        self.debug = debug
        self.default_horizontal_variance = default_horizontal_variance
        self.default_vertical_variance = default_vertical_variance
        self.default_threshold = default_threshold or 0.95
        self.feature_dict, self.box_dict = {}, {}
        self.width, self.height = 0, 0
        self.load_success = False
        self.lock = RLock()

    def _clear(self):
        self.feature_dict.clear()
        self.box_dict.clear()
        self._processed_images.clear()

    def _available(self):
        return bool(self._crops or self.coco_json and Path(self.coco_json).is_file())

    def check_size(self, frame):
        if not usable_image(frame):
            return False
        height, width = frame.shape[:2]
        with self.lock:
            if (width, height) != (self.width, self.height):
                self.width, self.height = width, height
                self._clear()
                self.load_success = self._available()
            return self.load_success

    def _merge_features(self, features, boxes, image_keys=None, namespace=None, overwrite=False):
        with self.lock:
            pending = []
            for name, feature in features.items():
                key = f"{namespace}/{name}" if namespace else name
                if not overwrite and key in self.feature_dict:
                    continue
                if self.feature_processor:
                    self.feature_processor(key, feature)
                if not usable_image(feature.mat):
                    raise TemplateFormatError(f"预处理后模板无效 {key}")
                pending.append((key, feature, boxes[name].copy(name=key)))
            for key, feature, box in pending:
                self.feature_dict[key], self.box_dict[key] = feature, box
            self._processed_images.update(image_keys or ())

    def process_data(self, feature_name=None):
        with self.lock:
            if feature_name is None:
                self._clear()
            self.load_success = self._available()
            if self._crops and (feature_name is None or feature_name in self._crops):
                features, boxes, *_ = read_feature_crops(
                    self.template_folder, self.width, self.height, self.hcenter_features, self.vcenter_features,
                    feature_name, index=self._crops)
                self._merge_features(features, boxes)
            if self.coco_json and Path(self.coco_json).is_file() and feature_name not in self.feature_dict:
                if self._coco is None:
                    self._coco = CocoCatalog(self.coco_json)
                features, boxes, _, _, keys = self._coco.load(
                    self.width, self.height, self.hcenter_features, self.vcenter_features, feature_name,
                    processed=self._processed_images)
                self._merge_features(features, boxes, keys)
            return self.load_success

    def ensure_feature(self, feature_name):
        with self.lock:
            if feature_name is not None and feature_name not in self.feature_dict:
                self.process_data(feature_name)

    def feature_exists(self, feature_name):
        self.ensure_feature(feature_name)
        return feature_name in self.feature_dict

    def empty(self):
        return not self.feature_dict and not self.box_dict

    def get_feature_by_name(self, mat, name):
        if not usable_image(mat):
            return None
        with self.lock:
            self.check_size(mat)
            self.ensure_feature(name)
            return self.feature_dict.get(name)

    def get_box_by_name(self, mat, category_name):
        if not usable_image(mat):
            return None
        with self.lock:
            self.check_size(mat)
            self.ensure_feature(category_name)
            return self.box_dict.get(category_name)

    def save_images(self, target_folder):
        root = Path(target_folder).resolve()
        for name, feature in self.feature_dict.items():
            path = (root / (name + ".png")).resolve()
            if not path.is_relative_to(root):
                raise ValueError("模板名称不能用于导出路径")
            path.parent.mkdir(parents=True, exist_ok=True)
            written, data = cv2.imencode(".png", feature.mat)
            if not written:
                raise TemplateFormatError(f"无法导出模板 {name}")
            data.tofile(path)

    def _region(self, frame, feature, box, x, y, to_x, to_y, width, height, horizontal, vertical):
        sh, sw = frame.shape[:2]
        if box is not None:
            return clip_region(frame, box.x, box.y, box.x + box.width, box.y + box.height)
        if x != -1 and y != -1:
            right = to_x if width == -1 else x + width
            bottom = to_y if height == -1 else y + height
            return clip_region(frame, sw * x, sh * y, sw * right, sh * bottom)
        if feature is None:
            return 0, 0, sw, sh
        dx = sw * (horizontal or self.default_horizontal_variance)
        dy = sh * (vertical or self.default_vertical_variance)
        return clip_region(frame, feature.x - dx, feature.y - dy,
                           feature.x + feature.width + dx, feature.y + feature.height + dy)

    def find_one_feature(self, mat, category_name, horizontal_variance=0, vertical_variance=0, threshold=0,
                         use_gray_scale=False, x=-1, y=-1, to_x=-1, to_y=-1, width=-1, height=-1, box=None,
                         canny_lower=0, canny_higher=0, frame_processor=None, template=None, mask_function=None,
                         match_method=cv2.TM_CCOEFF_NORMED, screenshot=False, limit=0, target_height=0):
        frame = _native_image(mat)
        if frame is None:
            return []
        feature = self.get_feature_by_name(frame, category_name) if template is None else None
        if template is None:
            if feature is None:
                raise TemplateFormatError(f"未找到模板 {category_name}")
            template = feature.mat
        left, top, right, bottom = self._region(
            frame, feature, box, x, y, to_x, to_y, width, height, horizontal_variance, vertical_variance)
        query = _native_image(template)
        if right <= left or bottom <= top or query is None:
            return []
        model_size = query.shape[:2]
        edges = (canny_lower, canny_higher) if canny_lower and canny_higher else None
        mask = mask_function(template.copy()) if mask_function is not None else (feature.mask if feature else None)
        if mask is not None:
            if not isinstance(mask, np.ndarray) or mask.shape[:2] != model_size or (
                    mask.ndim != 2 and (mask.ndim != 3 or mask.shape[2] not in (1, 3))):
                raise TemplateFormatError(f"模板遮罩尺寸无效 {category_name}")
            if mask.ndim == 3 and mask.shape[2] == 1:
                mask = mask[..., 0]
            if np.issubdtype(mask.dtype, np.floating):
                mask = np.nan_to_num(mask.astype(np.float32), nan=0, posinf=0, neginf=0).clip(0, 1)
            else:
                mask = np.where(mask != 0, np.uint8(255), np.uint8(0))
            if not mask.any():
                return []
        prepared = _prep(frame[top:bottom, left:right], use_gray_scale, edges)
        if frame_processor is not None:
            processed = _native_image(frame_processor(prepared.copy()))
            if processed is None or processed.shape[:2] != prepared.shape[:2]:
                return []
            prepared = processed
        prepared, factor = resize_image(prepared, frame.shape[0], target_height)
        cache_key = (bool(use_gray_scale), edges)
        if feature is not None and cache_key in feature.template_cache:
            query = feature.template_cache[cache_key]
        else:
            query = _prep(query, use_gray_scale, edges)
            if feature is not None and (use_gray_scale or edges):
                feature.template_cache.setdefault(cache_key, query)
        if factor != 1:
            query = _resize(query, factor)
            if mask is not None:
                mask = cv2.resize(mask, (query.shape[1], query.shape[0]), interpolation=cv2.INTER_NEAREST)
                if not mask.any():
                    return []
        if any(t > p for t, p in zip(query.shape[:2], prepared.shape[:2])):
            return []
        if (prepared.dtype == np.float32 and not np.isfinite(prepared).all()
                or query.dtype == np.float32 and not np.isfinite(query).all()):
            return []
        prepared, query = _channels_for_match(prepared, query)
        if mask is not None and mask.ndim == 3 and query.ndim == 2:
            mask = mask.max(axis=2)
        scores = _score_map(prepared, query, match_method, mask)
        if scores is None:
            return []
        cutoff = float(threshold or self.default_threshold)
        if not math.isfinite(cutoff):
            return []
        if limit == 1:
            _, maximum, _, position = cv2.minMaxLoc(scores)
            peaks = [(position, maximum)] if math.isfinite(maximum) and maximum >= cutoff else []
        else:
            peaks = _overlap_suppression(scores, cutoff, query.shape[1], query.shape[0])
        th, tw = model_size
        hits = [Box(left + round(px / factor), top + round(py / factor), tw, th, confidence, category_name)
                for (px, py), confidence in peaks]
        hits = sort_boxes(hits)
        if limit > 0:
            hits = hits[:limit]
        self._emit_match(category_name, hits, (left, top, right, bottom), screenshot, mat, prepared, query, box)
        return hits

    def _emit_match(self, name, hits, region, screenshot, frame, search, query, box):
        """A host can attach screenshot and recognition-overlay diagnostics."""

    def find_feature(self, mat, category_name, *args, **options):
        if isinstance(category_name, (list, tuple)):
            return sort_boxes([box for name in category_name
                               for box in self.find_one_feature(mat, name, *args, **options)])
        return self.find_one_feature(mat, category_name, *args, **options)
