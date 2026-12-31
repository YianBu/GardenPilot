"""Fallback ``opencc`` module when the optional dependency is not installed.

Upstream uses ``OpenCC("t2s")`` to normalise traditional Chinese OCR text to
simplified Chinese before comparisons.  Without the package the text passes
through unchanged; GardenPilot's target locale is Simplified Chinese.
"""

from __future__ import annotations


class OpenCC:
    def __init__(self, config: str = "t2s") -> None:
        self.config = config

    def convert(self, text):
        return text

    def __call__(self, text):
        return self.convert(text)
