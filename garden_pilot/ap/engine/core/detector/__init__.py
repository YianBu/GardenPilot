"""识别器读取当前帧，返回统一的 Hit 或 None。

四类识别源与对应适配器：

| 识别源 | 适配器 | 包装的底层原语 |
|---|---|---|
| 模板匹配 | ``TemplateDetector`` | ``find_feature`` / ``find_one`` |
| YOLO | ``YoloDetector`` | ``yolo_detect`` |
| OCR | ``OcrDetector`` | ``ocr`` |
| 按钮检测 | ``ButtonDetectorAdapter`` | ``find_button`` |

兜底与组合：``PredicateDetector``、``InvertedDetector``、``MultiBoxDetector``、
``FirstHitDetector``、``BlindPointDetector``。

Example:
    >>> detector = TemplateDetector(FeatureList.treasure_icon).attach(self)
    >>> hit = detector.detect(frame)
"""

from garden_pilot.ap.engine.core.detector.base import Detector, InvertedDetector, PredicateDetector
from garden_pilot.ap.engine.core.detector.button_adapter import ButtonDetectorAdapter
from garden_pilot.ap.engine.core.detector.combinators import (
    BlindPointDetector,
    FirstHitDetector,
    MultiBoxDetector,
)
from garden_pilot.ap.engine.core.detector.hit import (
    SOURCE_BUTTON,
    SOURCE_OCR,
    SOURCE_PREDICATE,
    SOURCE_TEMPLATE,
    SOURCE_YOLO,
    Hit,
)
from garden_pilot.ap.engine.core.detector.ocr_detector import OcrDetector
from garden_pilot.ap.engine.core.detector.template_detector import TemplateDetector
from garden_pilot.ap.engine.core.detector.yolo_detector import YoloDetector

__all__ = [
    "SOURCE_BUTTON",
    "SOURCE_OCR",
    "SOURCE_PREDICATE",
    "SOURCE_TEMPLATE",
    "SOURCE_YOLO",
    "BlindPointDetector",
    "ButtonDetectorAdapter",
    "Detector",
    "FirstHitDetector",
    "Hit",
    "InvertedDetector",
    "MultiBoxDetector",
    "OcrDetector",
    "PredicateDetector",
    "TemplateDetector",
    "YoloDetector",
]
