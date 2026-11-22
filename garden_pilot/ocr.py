"""Text recognition through the onnxocr package (OpenVINO backend)."""

from __future__ import annotations

import numpy as np


def _collect_texts(node, out: list[str]) -> None:
    if isinstance(node, (list, tuple)):
        if len(node) == 2 and isinstance(node[1], (list, tuple)) and len(node[1]) == 2 and isinstance(node[1][0], str):
            out.append(node[1][0])
            return
        if len(node) == 2 and isinstance(node[0], str):
            out.append(node[0])
            return
        for child in node:
            _collect_texts(child, out)


class TextRecognizer:
    def __init__(self, use_openvino: bool = True, use_npu: bool = False) -> None:
        from onnxocr.onnx_paddleocr import ONNXPaddleOcr

        self._ocr = ONNXPaddleOcr(use_openvino=use_openvino, use_npu=use_npu, use_angle_cls=False)

    def texts(self, image: np.ndarray) -> list[str]:
        if image is None or image.size == 0:
            return []
        try:
            result = self._ocr.ocr(image, det=True, rec=True, cls=False)
        except TypeError:
            result = self._ocr.ocr(image)
        texts: list[str] = []
        _collect_texts(result, texts)
        return texts

    def detections(self, image: np.ndarray) -> list[tuple[str, int, int, int, int]]:
        '''Return (text, x, y, width, height) boxes in image pixels.'''
        if image is None or image.size == 0:
            return []
        try:
            result = self._ocr.ocr(image, det=True, rec=True, cls=False)
        except TypeError:
            result = self._ocr.ocr(image)
        found: list[tuple[str, int, int, int, int]] = []

        def walk(node) -> None:
            if isinstance(node, (list, tuple)):
                if (
                    len(node) == 2
                    and isinstance(node[1], (list, tuple))
                    and len(node[1]) == 2
                    and isinstance(node[1][0], str)
                ):
                    points = node[0]
                    try:
                        xs = [float(point[0]) for point in points]
                        ys = [float(point[1]) for point in points]
                    except Exception:
                        return
                    x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
                    found.append((node[1][0], int(x1), int(y1), int(x2 - x1), int(y2 - y1)))
                    return
                for child in node:
                    walk(child)

        walk(result)
        return found
