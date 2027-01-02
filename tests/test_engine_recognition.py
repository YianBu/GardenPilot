"""Recognition regressions against generated images and recorded backend response shapes."""

import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from garden_pilot.runtime.engine.geometry import Box, crop_image
from garden_pilot.runtime.engine.matching import FeatureSet
from garden_pilot.runtime.engine.ocr import (
    EngineTextRecognition, OcrError, OcrModels, backend_lines, normalize_options, paired_lines,
)
from garden_pilot.runtime.engine.templates import TemplateFormatError, crop_filename, read_feature_crops


def _sample():
    rng = np.random.default_rng(713)
    return rng.integers(20, 236, size=(12, 15, 3), dtype=np.uint8)


def _save(path, image):
    success, png = cv2.imencode(".png", image)
    if not success:
        raise AssertionError("生成测试图片失败")
    png.tofile(path)


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.pattern = _sample()
        self.frame = np.zeros((90, 150, 3), dtype=np.uint8)

    def test_direct_template_in_clipped_region_uses_absolute_coordinates(self):
        self.frame[13:25, 21:36] = self.pattern
        match, = FeatureSet().find_feature(
            self.frame, "marked", box=Box(-5, -3, 45, 30), template=self.pattern,
            threshold=0.99, limit=1)
        self.assertEqual((match.x, match.y, match.width, match.height), (21, 13, 15, 12))

    def test_two_matches_are_separated_and_keep_reading_order(self):
        for x, y in ((60, 11), (10, 38)):
            self.frame[y:y + 12, x:x + 15] = self.pattern
        hits = FeatureSet().find_feature(self.frame, "icon", template=self.pattern, threshold=.99)
        self.assertEqual([(box.x, box.y) for box in hits], [(60, 11), (10, 38)])

    def test_bgr_and_single_channel_masks_do_not_mutate_cached_template(self):
        self.frame[13:25, 21:36] = self.pattern
        _save(self.folder / crop_filename("按钮", 150, 90, 21, 13), self.pattern)
        features = FeatureSet(template_folder=self.folder)
        for channels in (1, 3):
            with self.subTest(channels=channels):
                shape = self.pattern.shape[:2] if channels == 1 else self.pattern.shape
                mask = np.full(shape, 255, dtype=np.uint8)
                mask[:3] = 0
                self.assertTrue(features.find_feature(self.frame, "按钮", mask_function=lambda _: mask,
                                                      threshold=.99, use_gray_scale=True))
                self.assertFalse(features.find_feature(self.frame, "按钮", mask_function=lambda _: np.zeros_like(mask)))
        feature = features.get_feature_by_name(self.frame, "按钮")
        np.testing.assert_array_equal(feature.mat, self.pattern)
        self.assertIsNone(feature.mask)

    def test_empty_frame_invalid_processor_and_tiny_search_do_not_match(self):
        features = FeatureSet()
        for frame in (None, np.empty((0, 15, 3), np.uint8), self.frame.astype(np.float64)):
            self.assertFalse(features.find_feature(frame, "fake", template=self.pattern))
        self.assertFalse(features.find_feature(self.frame, "fake", template=self.pattern, box=Box(4, 4, 2, 2)))
        self.assertFalse(features.find_feature(self.frame, "fake", template=self.pattern,
                                               frame_processor=lambda image: image[:2]))
        self.assertEqual(crop_image(self.frame, Box(-30, -30, 4, 4)).size, 0)

    def test_flat_or_nonfinite_scores_cannot_turn_into_a_click_target(self):
        plain = np.full((12, 15, 3), 64, dtype=np.uint8)
        features = FeatureSet()
        self.assertFalse(features.find_feature(self.frame, "fake", template=plain))
        with patch("garden_pilot.runtime.engine.matching.cv2.matchTemplate",
                   return_value=np.array([[np.inf, np.nan, -np.inf]], dtype=np.float32)):
            self.assertFalse(features.find_feature(self.frame, "bad", template=self.pattern,
                                                   threshold=.01, limit=1))

    def test_crop_geometry_rescales_on_resolution_changes(self):
        _save(self.folder / crop_filename("右侧", 150, 90, 122, 21), self.pattern)
        features = FeatureSet(template_folder=self.folder)
        before = features.get_box_by_name(self.frame, "右侧")
        after = features.get_box_by_name(np.zeros((45, 100, 3), np.uint8), "右侧")
        self.assertEqual((before.x, before.y, before.width), (122, 21, 15))
        self.assertEqual((after.x, after.y, after.width, after.height), (86, 10, 8, 6))

    def test_invalid_crop_does_not_poison_other_entries(self):
        (self.folder / crop_filename("坏图", 150, 90, 21, 13)).write_bytes(b"corrupt")
        _save(self.folder / crop_filename("好图", 150, 90, 21, 13), self.pattern)
        # Merely scanning a folder must not decode every PNG.
        valid, *_ = read_feature_crops(self.folder, target_category_name="好图")
        self.assertIn("好图", valid)
        features = FeatureSet(template_folder=self.folder)
        with self.assertRaisesRegex(TemplateFormatError, "坏图"):
            features.get_feature_by_name(self.frame, "坏图")
        self.frame[13:25, 21:36] = self.pattern
        self.assertTrue(features.find_feature(self.frame, "好图", threshold=.99))

    def test_coco_uses_unicode_relative_paths_and_preserves_crop_priority(self):
        self.frame[13:25, 21:36] = self.pattern
        image_path = self.folder / "一帧.png"
        _save(image_path, self.frame)
        manifest = self.folder / "标注.json"
        data = {"images": [{"id": 1, "file_name": image_path.name}],
                "categories": [{"id": 2, "name": "目标"}],
                "annotations": [{"image_id": 1, "category_id": 2, "bbox": [21, 13, 15, 12]}]}
        manifest.write_text(json.dumps(data), encoding="utf8")
        from_coco = FeatureSet(coco_json=manifest)
        hit, = from_coco.find_feature(self.frame, "目标", threshold=.99, limit=1)
        self.assertEqual(hit.center(), (28, 19))
        _save(self.folder / crop_filename("目标", 150, 90, 50, 40), self.pattern)
        from_crop = FeatureSet(coco_json=manifest, template_folder=self.folder)
        self.assertEqual(from_crop.get_box_by_name(self.frame, "目标").x, 50)

    def test_coco_blocks_paths_outside_its_directory(self):
        manifest = self.folder / "data.json"
        manifest.write_text(json.dumps({
            "images": [{"id": 1, "file_name": "../other.png"}],
            "categories": [{"id": 1, "name": "bad"}],
            "annotations": [{"image_id": 1, "category_id": 1, "bbox": [1, 1, 8, 7]}],
        }), encoding="utf8")
        with self.assertRaisesRegex(TemplateFormatError, "资源目录"):
            FeatureSet(coco_json=manifest).get_box_by_name(self.frame, "bad")


_WORD = [[2, 2], [8, 2], [8, 5], [2, 5]]


class _Task(EngineTextRecognition):
    def __init__(self):
        self.event = Event()
        self.backend = Mock()
        self.backend.ocr.return_value = [[[_WORD, ("开始", 0.98)]]]
        self.executor = SimpleNamespace(
            config={"ocr": {"lib": "onnxocr"}}, paused=False,
            frame=np.zeros((100, 160, 3), np.uint8), exit_event=self.event,
            ocr_lib=Mock(return_value=self.backend), check_enabled=Mock(),
            ocr_po_translation=None, text_fix={})
        self.get_box_by_name = Mock(return_value=None)
        self.screenshot = Mock()
        self.sleep = Mock()
        self.click_box = Mock()


class TextRecognitionTests(unittest.TestCase):
    def test_missing_named_region_and_empty_images_never_fall_back_to_full_frame(self):
        task = _Task()
        self.assertEqual(task.ocr(box="找不到"), [])
        self.assertEqual(task.ocr(box=Box(180, 10, 9, 8)), [])
        self.assertEqual(task.ocr(frame=np.empty((0, 2, 3), np.uint8)), [])
        self.assertEqual(task.ocr(frame_processor=lambda image: None), [])
        task.executor.ocr_lib.assert_not_called()

    def test_resized_result_maps_back_to_original_crop_and_preserves_caller_box(self):
        task = _Task()
        area = Box(20, 10, 40, 50)
        result, = task.ocr(box=area, frame_processor=lambda im: cv2.resize(im, None, fx=.5, fy=.5),
                           match=re.compile("开始"))
        self.assertEqual((result.x, result.y, result.width, result.height), (24, 14, 12, 6))
        self.assertIsNone(area.name)

    def test_rotated_words_and_malformed_scores_are_distinguished(self):
        result = [[
            ([[5, 0], [12, 4], [9, 13], [1, 9]], ("valid", 0.9)),
            (_WORD, ("NaN", float("nan"))),
            ([(1, 1)] * 4, ("flat", 1.0)),
            (_WORD, ("bad", "nothing")),
        ]]
        line, = paired_lines(result)
        self.assertEqual(line.text, "valid")
        self.assertEqual(line.bounds, (1, 0, 12, 13))
        self.assertEqual(paired_lines([None]), [])

    def test_ocr_does_not_mutate_regexes_when_translation_is_invalid(self):
        task = _Task()
        task.executor.ocr_po_translation = SimpleNamespace(gettext=lambda value: "[" if value == "^开" else value)
        match = [re.compile("^开", re.IGNORECASE)]
        with self.assertLogs("gpcore.ocr", level="WARNING"):
            self.assertEqual([item.name for item in task.ocr(match=match)], ["开始"])
        self.assertEqual(match[0].pattern, "^开")
        self.assertTrue(match[0].flags & re.IGNORECASE)

    def test_backend_failure_is_reported_once_without_trying_another_backend(self):
        task = _Task()
        task.backend.ocr.side_effect = TypeError("bad model request")
        with self.assertRaises(OcrError) as failure:
            task.ocr()
        self.assertIsInstance(failure.exception.__cause__, TypeError)
        task.backend.ocr.assert_called_once()
        task.screenshot.assert_called_once()

    def test_backend_alignment_guard_and_paddle_results(self):
        fake = Mock(return_value=SimpleNamespace(boxes=[_WORD, _WORD], txts=["a"], scores=[0.9]))
        frame = np.zeros((12, 20, 3), np.uint8)
        with self.assertRaisesRegex(OcrError, "数量不一致"):
            backend_lines(fake, "rapidocr", frame)
        paddle = Mock()
        paddle.predict.return_value = iter([{"rec_boxes": np.array([[1, 2, 8, 6]]),
                                            "rec_texts": ["继续"], "rec_scores": [0.97]}])
        line, = backend_lines(paddle, "paddleocr", frame)
        self.assertEqual(line.bounds, (1, 2, 8, 6))
        self.assertEqual(line.text, "继续")

    def test_late_ocr_result_does_not_reach_click_path(self):
        task = _Task()
        def stopped(_image):
            task.event.set()
            return [[[_WORD, ("开始", 0.98)]]]
        task.backend.ocr.side_effect = stopped
        task.wait_until = lambda condition, **_options: condition()
        self.assertIsNone(task.wait_click_ocr(match="开始"))
        task.click_box.assert_not_called()

    def test_recheck_uses_fresh_frame_and_honors_recheck_delay(self):
        task = _Task()
        stale = np.ones((100, 160, 3), np.uint8)
        seen = []
        def read(image):
            seen.append(int(image[0, 0, 0]))
            return [[[_WORD, ("开始", 0.98)]]] if len(seen) == 1 else [None]
        task.backend.ocr.side_effect = read
        task.wait_until = lambda condition, **_options: condition()
        self.assertIsNone(task.wait_click_ocr(match="开始", frame=stale, recheck_time=0.3))
        self.assertEqual(seen, [1, 0])
        task.sleep.assert_called_once_with(0.3)
        task.click_box.assert_not_called()

    def test_model_store_retries_failed_initialization_and_shares_one_warm_model(self):
        flat = {"lib": "onnxocr", "params": {"use_openvino": True}}
        self.assertNotIn("default", flat)
        self.assertEqual(normalize_options(flat)["default"], flat)
        models = OcrModels(flat)
        shared = object()
        create = Mock(side_effect=[OcrError("offline"), shared])
        with self.assertRaises(OcrError):
            models.get("default", create)
        done = []
        threads = [Thread(target=lambda: done.append(models.get("default", create))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(2)
        self.assertEqual(done, [shared] * 3)
        self.assertEqual(create.call_count, 2)


if __name__ == "__main__":
    unittest.main()
