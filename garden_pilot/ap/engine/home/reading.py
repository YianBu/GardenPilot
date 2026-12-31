"""Text recognition and parsing shared across home views."""

import re
import unicodedata

try:
    from opencc import OpenCC
except ImportError:
    from garden_pilot.ap.engine._shims.opencc import OpenCC

_SIMPLIFY = OpenCC("t2s")


class HomeReadError(RuntimeError):
    """A game view could not be verified well enough to change the order or queue."""


def clean(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def item_name(text):
    # The OCR can alternate between simplified and traditional glyphs for the same label.
    return _SIMPLIFY.convert(clean(text))


def ratio(text):
    match = re.fullmatch(r"([\d,.]+[KkMm万萬]?)\/(\d+)", clean(text))
    if match and int(match[2]) > 0:
        return match[1], int(match[2])
    return None


_OCR_DIGIT_LOOKALIKES = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "!": "1"})


def ratio_candidates(text):
    """候选读法：先按标准 ``当前/总数`` 解析，失败时容忍 OCR 丢掉斜杠（如 ``0160``）。

    丢斜杠后只把纯数字串在所有位置切分；调用方仍须用 ``identify`` 按总数与图标核对，
    不能只凭数字猜订单。
    """
    cleaned = clean(text)
    match = re.fullmatch(r"([\d,.]+[KkMm万萬]?)\/(\d+)", cleaned)
    if match and int(match[2]) > 0:
        return [(match[1], int(match[2]))]
    normalized = cleaned.translate(_OCR_DIGIT_LOOKALIKES)
    if normalized != cleaned:
        match = re.fullmatch(r"([\d,.]+[KkMm万萬]?)\/(\d+)", normalized)
        if match and int(match[2]) > 0:
            return [(match[1], int(match[2]))]
    if not re.fullmatch(r"\d+", normalized):
        return []
    candidates = []
    for index in range(1, len(normalized)):
        current, total = normalized[:index], normalized[index:]
        total_value = int(total)
        if total_value > 0 and int(current) < total_value:
            candidates.append((current, total_value))
    return candidates


def zero_owned_totals(text: str) -> tuple[int, ...]:
    """库存条的斜杠可能漏读或被读成 1、I、l、|。0160 必须保留 60 和 160 两种解释。"""
    text = clean(text)
    totals = []
    if match := re.fullmatch(r"0[1Il|]([1-9][0-9]{0,3})", text):
        totals.append(int(match[1]))
    if match := re.fullmatch(r"0([1-9][0-9]{0,3})", text):
        totals.append(int(match[1]))
    return tuple(totals)


def recognize(task, strips):
    """The locations are known, so skip the text detector and batch the recognizer."""
    if not strips:
        return []
    engine = task.executor.ocr_lib()
    if hasattr(engine, "text_recognizer"):
        return [clean(text) if score >= 0.80 else "" for text, score in engine.text_recognizer(strips)]
    return [clean("".join(box.name for box in task.ocr(0, 0, 1, 1, frame=strip))) for strip in strips]
