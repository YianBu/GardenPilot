"""读取脱敏视觉回归样本"""

from pathlib import Path

import cv2
import numpy as np

_FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "vision"


def load_frame(name: str) -> np.ndarray:
    """读取测试帧PNG,返回BGR图像(不改变通道)。"""
    path = _FIXTURES_DIR / f"{name}.png"
    if not path.is_file():
        raise FileNotFoundError(f"缺少测试帧文件: {name} ({path})")
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        raise ValueError(f"测试帧文件为空: {name} ({path})")
    image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if image is None:
        raise ValueError(f"测试帧文件损坏,无法解码: {name} ({path})")
    if image.dtype != np.uint8:
        raise ValueError(f"测试帧类型必须为uint8: {name} ({path}), 实际为{image.dtype}")
    if image.shape != (1080, 1920, 3):
        raise ValueError(f"测试帧形状必须为(1080,1920,3): {name} ({path}), 实际为{image.shape}")
    return image
