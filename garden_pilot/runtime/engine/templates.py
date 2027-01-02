"""Template catalogs for the built-in game engines."""

from collections import defaultdict
from dataclasses import dataclass, field
import json
import math
from pathlib import Path, PurePosixPath
import re

import cv2
import numpy as np
from PIL import Image

from garden_pilot.runtime.engine.geometry import Box
from garden_pilot.features import _anchor


class TemplateFormatError(ValueError):
    """A template or its annotation does not describe a usable image."""


@dataclass(eq=False)
class Feature:
    mat: np.ndarray
    x: int = 0
    y: int = 0
    scaling: float = 1
    mask: np.ndarray | None = field(default=None, init=False)
    template_cache: dict = field(default_factory=dict, init=False)

    def __post_init__(self):
        self.x, self.y = round(self.x), round(self.y)

    @property
    def width(self):
        return self.mat.shape[1]

    @property
    def height(self):
        return self.mat.shape[0]


def crop_filename(name, width, height, x, y):
    return f"{name}_{width}x{height}_{x}_{y}.png"


def adjust_coordinates(x, y, w, h, screen_width, screen_height, image_width, image_height,
                       hcenter=False, vcenter=False):
    if min(image_width, image_height) <= 0:
        raise TemplateFormatError("模板参考尺寸必须大于零")
    if min(screen_width, screen_height) <= 0:
        return round(x), round(y), round(w), round(h), 1
    ratio = min(screen_width / image_width, screen_height / image_height)
    return (_anchor(x, image_width, screen_width, ratio, hcenter),
            _anchor(y, image_height, screen_height, ratio, vcenter),
            round(w * ratio), round(h * ratio), ratio)


def read_bgr(path):
    try:
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except (OSError, cv2.error) as exc:
        raise TemplateFormatError(f"无法读取模板图片 {path}") from exc
    if image is None:
        raise TemplateFormatError(f"无法解码模板图片 {path}")
    return image


def index_crops(folder):
    records = {}
    if folder:
        for path in sorted(Path(folder).rglob("*.png")):
            parsed = re.fullmatch(r"(.+)_(\d+)x(\d+)_(-?\d+)_(-?\d+)", path.stem)
            if parsed:
                name, *geometry = parsed.groups()
                # Existing catalogs sometimes provide multiple sizes under the same label.
                # Keep the same stable path precedence used by the game definitions.
                records[name] = (path, *map(int, geometry))
    return records


def _feature(name, image, origin, reference, screen, horizontal, vertical):
    x, y = origin
    height, width = image.shape[:2]
    x, y, w, h, ratio = adjust_coordinates(
        x, y, width, height, *screen, *reference, name in horizontal, name in vertical)
    w, h = max(1, w), max(1, h)
    if (w, h) != (width, height):
        image = cv2.resize(image, (w, h), interpolation=cv2.INTER_LINEAR)
    return Feature(image, x, y, ratio), Box(x, y, w, h, name=name)


def read_feature_crops(template_folder, width=-1, height=-1, hcenter_features=None,
                       vcenter_features=None, target_category_name=None, adjust=True, *, index=None):
    records = index_crops(template_folder) if index is None else index
    names = records if target_category_name is None else (
        (target_category_name,) if isinstance(target_category_name, str) else target_category_name
    )
    screen = (width, height) if adjust else (-1, -1)
    features, boxes = {}, {}
    for name in names:
        if name in records:
            path, source_width, source_height, x, y = records[name]
            if min(source_width, source_height) <= 0:
                raise TemplateFormatError(f"模板参考尺寸无效 {path}")
            features[name], boxes[name] = _feature(
                name, read_bgr(path), (x, y), (source_width, source_height), screen,
                hcenter_features or (), vcenter_features or ())
    return features, boxes, False, bool(records), set(features)


def _catalog_file(root, filename):
    # Rebase absolute paths exported by older annotation tools when the images directory exists locally.
    recorded = PurePosixPath(filename.replace("\\", "/"))
    parts = recorded.parts
    if recorded.is_absolute() or (parts and parts[0].endswith(":")):
        indexes = [index for index, item in enumerate(parts) if item.lower() == "images"]
        if not indexes:
            raise TemplateFormatError(f"COCO 图片不在资源目录中 {recorded.name}")
        parts = parts[indexes[-1]:]
    actual = root.joinpath(*parts).resolve()
    if not actual.is_relative_to(root):
        raise TemplateFormatError(f"COCO 图片不在资源目录中 {recorded.name}")
    return actual


class CocoCatalog:
    def __init__(self, filename):
        self.path = Path(filename).resolve()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
            self.images = {item["id"]: item["file_name"] for item in data["images"]}
            labels = {item["id"]: item["name"] for item in data["categories"]}
            pairs = defaultdict(list)
            self.by_image = defaultdict(list)
            for row in data["annotations"]:
                image_id = row["image_id"]
                label = labels[row["category_id"]]
                if image_id not in self.images or not isinstance(label, str) or not label:
                    raise ValueError("无效的图片或类别编号")
                self.by_image[image_id].append((label, row["bbox"]))
                if image_id not in pairs[label]:
                    pairs[label].append(image_id)
            self.by_label = dict(pairs)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise TemplateFormatError(f"COCO 模板标注无法读取 {self.path.name}") from exc

    def load(self, width, height, horizontal, vertical, target, adjust=True, processed=None, prefix=None):
        features, boxes, loaded = {}, {}, set()
        compressed = None
        positions = self.images if target is None else self.by_label.get(target, ())
        if adjust:
            horizontal = set(horizontal or ()) | {key for key in self.by_label if "hcenter" in key}
            vertical = set(vertical or ()) | {key for key in self.by_label if "vcenter" in key}
        screen = (width, height) if adjust else (-1, -1)
        for image_id in positions:
            key = (prefix, str(self.path), image_id)
            if processed and key in processed:
                continue
            rows = self.by_image.get(image_id)
            if not rows:
                continue
            src = _catalog_file(self.path.parent, self.images[image_id])
            full = read_bgr(src)
            image_height, image_width = full.shape[:2]
            if compressed is None:
                try:
                    with Image.open(src) as image:
                        compressed = bool({"gp_compressed", "ok_compressed"} & image.info.keys())
                except OSError:
                    compressed = False
            for label, bbox in rows:
                try:
                    x, y, w, h = bbox
                    if not all(type(value) in (float, int) and math.isfinite(value) for value in bbox):
                        raise ValueError("无效标注坐标")
                    x1, y1 = round(x), round(y)
                    x2, y2 = min(image_width, round(x + w)), min(image_height, round(y + h))
                    if not (0 <= x1 < x2 and 0 <= y1 < y2):
                        raise ValueError("标注不在图片内")
                except (TypeError, ValueError, OverflowError) as exc:
                    raise TemplateFormatError(f"COCO 模板区域无效 {label}，图片 {src.name}") from exc
                cropped = full[y1:y2, x1:x2].copy()
                feature, box = _feature(label, cropped, (x1, y1), (image_width, image_height),
                                        screen, horizontal or (), vertical or ())
                if label in boxes and boxes[label] != box:
                    raise TemplateFormatError(f"COCO 模板名称重复 {label}")
                features.setdefault(label, feature)
                boxes.setdefault(label, box)
            loaded.add(key)
        return features, boxes, compressed, True, loaded


def read_from_json(coco_json, width=-1, height=-1, hcenter_features=None, vcenter_features=None, adjust=True,
                   target_category_name=None, processed_images=None, image_key_prefix=None):
    return CocoCatalog(coco_json).load(width, height, hcenter_features, vcenter_features,
                                       target_category_name, adjust, processed_images, image_key_prefix)
