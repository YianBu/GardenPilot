"""通过 ok-script 读取局部文字；保留既有裁图及规范化规则。"""
from unicodedata import normalize


def read_region_words(frame, task, x, y, r, b):
    import cv2
    crop = cv2.resize(frame[y:b, x:r, :3], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    words = task.ocr(frame=crop, threshold=.75, log=False, screenshot=False)
    return tuple(''.join(normalize('NFKC', w.name).split()) for w in words or ())
