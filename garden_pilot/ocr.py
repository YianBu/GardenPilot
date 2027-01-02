"""Text recognition for GardenPilot's launcher, replay and diagnostics."""

from garden_pilot.runtime.engine.ocr import backend_lines, onnx_backend
from garden_pilot.runtime.engine.matching import usable_image


class TextRecognizer:
    def __init__(self, use_openvino: bool = True, use_npu: bool = False) -> None:
        self._ocr = onnx_backend(use_openvino=use_openvino, use_npu=use_npu)

    def _lines(self, image):
        return backend_lines(self._ocr, "onnxocr", image) if usable_image(image) else []

    def texts(self, image):
        return [line.text for line in self._lines(image)]

    def detections(self, image):
        """Return (text, x, y, width, height) in image pixels."""
        matches = []
        for line in self._lines(image):
            left, top, right, bottom = line.bounds
            matches.append((line.text, int(left), int(top), int(right - left), int(bottom - top)))
        return matches
