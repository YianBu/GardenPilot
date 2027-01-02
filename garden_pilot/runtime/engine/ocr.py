"""OCR backend adapters and screen-coordinate text recognition for GardenPilot."""

from dataclasses import dataclass
from importlib import import_module
import logging
import math
import re
from threading import Lock, RLock, Thread

import cv2
import numpy as np

from garden_pilot.runtime.engine.errors import WaitFailedException
from garden_pilot.runtime.engine.geometry import Box, clip_region, find_boxes_by_name, relative_box, sort_boxes
from garden_pilot.runtime.engine.matching import join_list_elements, resize_image, usable_image


_log = logging.getLogger("gpcore.ocr")


class OcrError(RuntimeError):
    """A recognizer was unavailable or inference could not complete."""


class SerializedBackend:
    """Keep one model instance usable by both the task thread and preview readers."""

    def __init__(self, model):
        self._model = model
        self._lock = RLock()

    def __getattr__(self, key):
        attribute = getattr(self._model, key)
        if not callable(attribute):
            return attribute

        def synchronized(*args, **kwargs):
            with self._lock:
                return attribute(*args, **kwargs)

        return synchronized

    def __call__(self, *args, **kwargs):
        with self._lock:
            return self._model(*args, **kwargs)


def onnx_backend(*, use_openvino=False, use_npu=True, logger=None):
    from onnxocr.onnx_paddleocr import ONNXPaddleOcr

    options = {"use_openvino": use_openvino, "use_npu": use_npu, "use_angle_cls": False}
    if logger is not None:
        options["logger"] = logger
    return SerializedBackend(ONNXPaddleOcr(**options))


def normalize_options(options):
    if not isinstance(options, dict):
        return {}
    normalized = dict(options)
    if "default" not in normalized and normalized.get("lib"):
        normalized["default"] = {key: normalized[key] for key in ("lib", "params", "download_models")
                                 if key in normalized}
    return normalized


class OcrModels:
    def __init__(self, options):
        self.options = normalize_options(options)
        self.models = {}
        self._mutex = Lock()
        self._warmup = None

    def backend_name(self, profile):
        settings = self.options.get(profile)
        if not isinstance(settings, dict) or not isinstance(settings.get("lib"), str):
            raise OcrError(f"OCR 配置不存在 {profile}")
        return settings["lib"]

    def get(self, profile, create):
        with self._mutex:
            if profile not in self.models:
                self.models[profile] = create(profile)
            return self.models[profile]

    def warm(self, load, stopped):
        with self._mutex:
            if "default" not in self.options or self._warmup is not None or stopped():
                return None
            def run():
                if stopped():
                    return
                try:
                    load("default")
                except Exception:
                    _log.warning("默认 OCR 预加载失败", exc_info=True)
            self._warmup = Thread(target=run, name="GardenOcrWarmup", daemon=True)
            self._warmup.start()
            return self._warmup


def create_backend(kind, params, *, logger=None, paddle_device="cpu"):
    params = dict(params or {})
    if kind == "onnxocr":
        return onnx_backend(use_openvino=params.get("use_openvino", False),
                            use_npu=params.get("use_npu", True), logger=logger)
    if kind == "rapidocr":
        constructor = import_module("rapidocr").RapidOCR
        defaults = {"Global.use_cls": False, "Global.max_side_len": 100000,
                    "Global.min_side_len": 0, "EngineConfig.onnxruntime.use_dml": False}
        return SerializedBackend(constructor(params=defaults | params))
    if kind == "dgocr":
        constructor = import_module("dgocr").DGOCR
        params.setdefault("use_dml", True)
        return SerializedBackend(constructor(**params))
    if kind == "paddleocr":
        constructor = import_module("paddleocr").PaddleOCR
        params.update(use_textline_orientation=False, use_doc_unwarping=False,
                      use_doc_orientation_classify=False, device=paddle_device)
        return SerializedBackend(constructor(**params))
    raise OcrError(f"不支持的 OCR 后端 {kind}")


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    bounds: tuple[float, float, float, float]


def _arrayish(value):
    return isinstance(value, (list, tuple, np.ndarray))


def _line(points, text, score):
    if not isinstance(text, str) or not text.strip() or isinstance(score, (bool, np.bool_)):
        return None
    try:
        coords = np.asarray(points, dtype=float)
        confidence = float(score)
        if not np.isfinite(coords).all() or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            return None
        if coords.shape == (4,):
            left, top, right, bottom = coords.tolist()
        elif coords.ndim == 2 and coords.shape[1] == 2 and coords.shape[0] >= 3:
            left, top = coords.min(axis=0)
            right, bottom = coords.max(axis=0)
        else:
            return None
        if left < right and top < bottom:
            return OcrLine(text, confidence, (left, top, right, bottom))
    except (TypeError, ValueError, OverflowError):
        pass
    return None


def paired_lines(result):
    """Decode Paddle-style batches or a single list of (polygon, (text, score)) rows."""
    def parse(node, depth):
        if depth > 3 or not _arrayish(node) or isinstance(node, np.ndarray) and node.ndim == 0:
            return
        if len(node) == 2 and _arrayish(node[1]) and not (isinstance(node[1], np.ndarray) and node[1].ndim == 0):
            payload = node[1]
            if len(payload) == 2 and isinstance(payload[0], str):
                line = _line(node[0], *payload)
                if line is not None:
                    yield line
                return
        for child in node:
            yield from parse(child, depth + 1)
    return list(parse(result, 0))


def _pick(value, default):
    return default if value is None else value


def backend_lines(backend, kind, image):
    try:
        if kind == "onnxocr":
            return paired_lines(backend.ocr(image))
        if kind == "dgocr":
            return paired_lines(backend.run(image))
        if kind == "rapidocr":
            result = backend(image, use_det=True, use_cls=False, use_rec=True)
            if result is None:
                return []
            locations = _pick(result.boxes, ())
            words = _pick(result.txts, ())
            scores = _pick(result.scores, ())
        elif kind == "paddleocr":
            results = backend.predict(image)
            row = next(iter(results if results is not None else ()), {})
            locations = _pick(row.get("rec_boxes"), ())
            words = _pick(row.get("rec_texts"), ())
            scores = _pick(row.get("rec_scores"), ())
        else:
            raise OcrError(f"不支持的 OCR 后端 {kind}")
        if not (len(locations) == len(words) == len(scores)):
            raise OcrError(f"OCR 后端返回的文字、位置与分数数量不一致 {kind}")
        return [line for locus, word, score in zip(locations, words, scores)
                if (line := _line(locus, word, score)) is not None]
    except OcrError:
        raise
    except Exception as exc:
        if "ZE_RESULT_ERROR_DEVICE_LOST" in str(exc):
            raise OcrError("NPU 推理设备断开，请检查 Intel NPU 驱动。") from exc
        raise OcrError(f"OCR 推理失败 {kind}") from exc


def locate_lines(lines, region, source_shape, prepared_shape, threshold):
    top, left = region.y, region.x
    source_h, source_w = source_shape[:2]
    prepared_h, prepared_w = prepared_shape[:2]
    ratio_x, ratio_y = source_w / prepared_w, source_h / prepared_h
    results = []
    for line in lines:
        if line.confidence < threshold:
            continue
        x1, y1, x2, y2 = line.bounds
        x1, y1 = max(0, round(x1 * ratio_x)), max(0, round(y1 * ratio_y))
        x2, y2 = min(source_w, round(x2 * ratio_x)), min(source_h, round(y2 * ratio_y))
        if x2 > x1 and y2 > y1:
            results.append(Box(left + x1, top + y1, x2 - x1, y2 - y1, line.confidence, line.text))
    return results


class EngineTextRecognition:
    ocr_default_threshold = 0.2
    ocr_target_height = 0

    def fix_match_regex(self, match):
        catalog = self.executor.ocr_po_translation
        if match is None or catalog is None:
            return match
        labels = [match] if isinstance(match, (str, re.Pattern)) else list(match)
        for index, pattern in enumerate(labels):
            if isinstance(pattern, re.Pattern):
                translated = catalog.gettext(pattern.pattern)
                try:
                    if isinstance(translated, str) and translated:
                        labels[index] = re.compile(translated, pattern.flags)
                except re.error:
                    _log.warning("OCR 译文正则无效，继续使用原规则")
        return labels

    def fix_texts(self, boxes):
        executor = self.executor
        options = executor.config.get("ocr") or {}
        catalog = executor.ocr_po_translation
        converter = None
        if options.get("auto_simplify") and executor.locale.name().startswith(("zh_TW", "zh_HK", "zh_MO")):
            try:
                from opencc import OpenCC
                if not hasattr(self, "_ocr_converter"):
                    self._ocr_converter = OpenCC("jp2t"), OpenCC("t2s")
                converter = self._ocr_converter
            except ImportError:
                _log.warning("未安装繁简转换组件，保留原识别文字")
        for result in boxes:
            name = result.name
            if converter:
                jp_to_trad, trad_to_simple = converter
                name = trad_to_simple.convert(jp_to_trad.convert(name))
            name = name.strip()
            if catalog is not None:
                translated = catalog.gettext(name)
                compact = name.replace(" ", "")
                alternate = catalog.gettext(compact) if translated == name and compact != name else compact
                name = alternate if alternate != compact else translated
            result.name = executor.text_fix.get(name) or name

    def add_text_fix(self, fixes):
        self.executor.text_fix.update(fixes)

    def ocr(self, x=0, y=0, to_x=1, to_y=1, match=None, width=0, height=0, box=None, name=None,
            threshold=0, frame=None, target_height=0, use_grayscale=False, log=False,
            screenshot=False, frame_processor=None, lib="default"):
        executor = self.executor
        source = executor.frame if frame is None else frame
        if not usable_image(source):
            return []
        if isinstance(box, str):
            box = self.get_box_by_name(box)
            if box is None:
                return []
        if executor.paused:
            executor.sleep(1)
        if executor.exit_event.is_set():
            return []
        height_px, width_px = source.shape[:2]
        try:
            if box is None:
                box = relative_box(width_px, height_px, x, y, to_x, to_y, width, height, name)
            left, top, right, bottom = clip_region(source, box.x, box.y, box.x + box.width, box.y + box.height)
        except (OverflowError, ValueError):
            return []
        if left == right or top == bottom:
            return []
        crop = source[top:bottom, left:right]
        if crop.ndim == 3:
            crop = crop[..., 0] if crop.shape[2] == 1 else crop[..., :3]
        room = Box(left, top, right - left, bottom - top, name=box.name or name)
        prepared = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if use_grayscale and crop.ndim == 3 else crop
        prepared, _ = resize_image(prepared, height_px, target_height)
        if frame_processor is not None:
            prepared = frame_processor(prepared.copy())
        if not usable_image(prepared):
            return []
        if prepared.dtype == np.float32:
            if not np.isfinite(prepared).all():
                return []
            prepared = np.clip(prepared, 0, 255).astype(np.uint8)
        if prepared.ndim == 3:
            prepared = prepared[..., 0] if prepared.shape[2] == 1 else prepared[..., :3]
        cutoff = self.ocr_default_threshold if threshold == 0 else threshold
        if not math.isfinite(cutoff):
            return []
        try:
            backend = executor.ocr_lib(lib)
            settings = normalize_options(executor.config.get("ocr"))
            if lib not in settings:
                raise OcrError(f"OCR 配置不存在 {lib}")
            lines = backend_lines(backend, settings[lib]["lib"], np.ascontiguousarray(prepared))
        except (OcrError, ImportError) as exc:
            try:
                self.screenshot("ocr_exception", frame=prepared)
            except Exception:
                _log.debug("OCR 诊断截图不可用")
            if isinstance(exc, OcrError):
                raise
            raise OcrError("未安装配置的 OCR 后端") from exc
        if executor.exit_event.is_set():
            return []
        hits = locate_lines(lines, room, crop.shape, prepared.shape, cutoff)
        self.fix_texts(hits)
        count = len(hits)
        labels = self.fix_match_regex(match)
        if labels is not None:
            hits = find_boxes_by_name(hits, labels)
        self._emit_ocr(join_list_elements(name), room, hits)
        if screenshot:
            self.screenshot("ocr", frame=source, show_box=True, frame_box=room)
        if log:
            _log.info("OCR 区域 (%s, %s, %s, %s) 返回 %s 项，命中 %s 项",
                      left, top, right, bottom, count, len(hits))
        return sort_boxes(hits)

    def _emit_ocr(self, name, region, hits):
        """Optional host diagnostics."""

    def wait_ocr(self, x=0, y=0, to_x=1, to_y=1, width=0, height=0, name=None, box=None, match=None, threshold=0,
                 frame=None, target_height=0, time_out=0, post_action=None, raise_if_not_found=False,
                 log=False, screenshot=False, settle_time=-1, lib="default"):
        def recognize():
            return self.ocr(x, y, to_x, to_y, match=match, width=width, height=height, box=box, name=name,
                            threshold=threshold, frame=frame, target_height=target_height, log=log,
                            screenshot=screenshot, lib=lib)
        return self.wait_until(recognize, time_out=time_out, post_action=post_action,
                               raise_if_not_found=raise_if_not_found, settle_time=settle_time)

    def wait_click_ocr(self, x=0, y=0, to_x=1, to_y=1, width=0, height=0, box=None, name=None, match=None, threshold=0,
                       frame=None, target_height=0, time_out=0, raise_if_not_found=False, recheck_time=0,
                       after_sleep=0, post_action=None, log=False, screenshot=False, settle_time=-1, lib="default"):
        options = dict(width=width, height=height, box=box, name=name, match=match, threshold=threshold,
                       target_height=target_height, log=log, screenshot=screenshot, lib=lib)
        hits = self.wait_ocr(x, y, to_x, to_y, frame=frame, time_out=time_out, post_action=post_action,
                             raise_if_not_found=raise_if_not_found, settle_time=settle_time, **options)
        if hits and recheck_time > 0:
            self.sleep(recheck_time)
            hits = self.ocr(x, y, to_x, to_y, **options)
        if hits:
            self.executor.check_enabled()
            if self.executor.exit_event.is_set():
                return None
            self.click_box(hits, after_sleep=after_sleep)
            return hits
        if raise_if_not_found and not self.executor.exit_event.is_set():
            raise WaitFailedException("未确认 OCR 点击目标")
        return None
