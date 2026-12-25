"""清理识别结果中的空白文字块。"""
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

# 简中 PC 身份区（识别坐标 1920×1080，右、下不含）：仅左下 UID。
IDENTITY_BOXES = ((0, 995, 530, 1080),)


def _place(box, x, y, w, h):
    """识别坐标区域放进有效画面 (x, y, w, h) 后完整覆盖它的客户区整数区域。"""
    l, t, r, b = box
    return x + l*w//1920, y + t*h//1080, x + (r*w + 1919)//1920, y + (b*h + 1079)//1080


# 隐私路径的贴边暗带测量（不影响输入侧）。一行/一列中亮于 BAR_LEVEL 的像素不超过
# PRIVACY_LINE_BRIGHT 即视为“像黑边”，容纳零星亮点、短亮段和稀疏文字；从边缘向内连续不像
# 黑边的线不超过 PRIVACY_GAP_PX 时继续向内找，容纳细亮边和贴着画面的亮条。只用来核对单帧
# 检测给出的区域：两者不一致时按无法确认处理。
PRIVACY_LINE_BRIGHT = 0.30
PRIVACY_GAP_PX = 48
EDGE_STRIP_PX = 64  # 先读的贴边线数，须大于 PRIVACY_GAP_PX


def _lit_counts(rgb):
    """每行、每列亮于 BAR_LEVEL 的像素数（按各通道最大值判断）。"""
    import numpy as np
    from sp_engine.resolution import BAR_LEVEL
    peak = rgb
    if rgb.ndim == 3:
        peak = rgb[..., 0]
        for c in range(1, rgb.shape[2]):
            peak = np.maximum(peak, rgb[..., c])
    lit = peak > BAR_LEVEL
    return lit.sum(axis=1, dtype=np.int64), lit.sum(axis=0, dtype=np.int64)


def _edge_bands(rgb):
    """四边暗带宽度 (上, 下, 左, 右)。先只读贴边的 EDGE_STRIP_PX 条线；暗带在其中已能
    确定（其后紧跟超过 PRIVACY_GAP_PX 条不像黑边的线）时不再读整帧，否则整帧读一遍。"""
    h, w = rgb.shape[:2]
    strips = ((rgb[:EDGE_STRIP_PX], 0, w), (rgb[::-1][:EDGE_STRIP_PX], 0, w),
              (rgb[:, :EDGE_STRIP_PX], 1, h), (rgb[:, ::-1][:, :EDGE_STRIP_PX], 1, h))
    bands = []
    for strip, axis, length in strips:
        counts = _lit_counts(strip)[axis]
        band = _band(counts, length)
        if band + PRIVACY_GAP_PX >= counts.size and counts.size < (h, w)[axis]:
            break  # 贴边条带内无法确定
        bands.append(band)
    else:
        return tuple(bands)
    rows, cols = _lit_counts(rgb)
    return (_band(rows, w), _band(rows[::-1], w), _band(cols, h), _band(cols[::-1], h))


def _band(counts, length):
    """counts 为从边缘向内每条线的亮像素数，length 为每条线的像素数。返回暗带宽度：
    最后一条像黑边的线到边缘的距离，其间每段不像黑边的线都不超过 PRIVACY_GAP_PX。"""
    import numpy as np
    dark = np.flatnonzero(counts / length <= PRIVACY_LINE_BRIGHT)
    if not dark.size:
        return 0
    starts = np.concatenate(([0], dark[:-1] + 1))
    gaps = np.flatnonzero(dark - starts > PRIVACY_GAP_PX)
    k = int(gaps[0]) if gaps.size else dark.size
    return int(dark[k - 1]) + 1 if k else 0


def _dark_band(rgb, axis, from_end):
    """从一侧边缘量起的暗带宽度（axis=0 为上/下，1 为左/右）；返回 0 表示边缘附近
    PRIVACY_GAP_PX 条线内没有像黑边的线。"""
    top, bottom, left, right = _edge_bands(rgb)
    return ((top, bottom), (left, right))[axis][bool(from_end)]


# 截图隐私的布局判定（只用于保存和预览，不影响 resolution.detect_content_area 和输入侧）。
# 通用检查（#60，未通过时仅另行复核咖啡控件）：只有确认无留边的 16:9 画面按原来的整帧比例遮挡身份区后输出；
# 有留边（黑边布局尚未开放）或无法确认的帧，通用检查返回未确认。确认无留边须同时满足：
# 16:9 客户区；单帧检测给出整个客户区；隐私路径另量的四边暗带都为 0；四边贴边的 EDGE_LINES
# 条线（避开身份区所在的一段）都像游戏画面（不是单色，也不是无结构的噪声）；靠近四边的
# 1/4 客户区内没有连续 BAR_MIN_PX 条像黑边的线。量不到暗带不等于无留边。
EDGE_LINES = 8          # 每条边检查的线数
FLAT_TOL = 8            # 与该线中位色各通道相差不超过此值的像素视为“同色”
FLAT_FRACTION = 0.5     # 同色像素占比达到此值即视为单色线（留边，可带提示或文字）
MIN_LINE_STD = 8        # 线上亮度标准差低于此值视为单色
NOISE_RATIO = 0.6       # 相邻像素平均差超过标准差的此倍数视为噪声而非画面
EDGE_MARGIN_PX = 6      # 检查贴边线时与身份区所在一段保持的距离
# 仅在判断边缘纹理时跳过贴边 UI（含两侧顶部面板）。这里不决定截图遮挡范围。
_EDGE_SKIP = {'top': ((0, 824), (1430, 1920)), 'bottom': ((0, 530),),
              'left': ((0, 336), (995, 1080)), 'right': ((0, 117),)}


def _segments(start, length, base, skips):
    """识别坐标 [0, base) 去掉 skips 后的各段，换算到 start 起长 length 的客户区，两端各收 EDGE_MARGIN_PX。"""
    out, pos = [], 0
    margin = EDGE_MARGIN_PX
    for lo, hi in sorted(skips) + [(base, base)]:
        if lo > pos:
            a = start + (pos * length + base - 1) // base + (margin if pos else 0)
            b = start + lo * length // base - (margin if lo < base else 0)
            if b - a >= 16:
                out.append((a, b))
        pos = max(pos, hi)
    return out


def _picture_line(line):
    """一条线（像素 × 通道）是否像游戏画面：不是单色、不是噪声。"""
    import numpy as np
    line = line.reshape(line.shape[0], -1).astype(np.int16)
    near = np.all(np.abs(line - np.median(line, axis=0)) <= FLAT_TOL, axis=1)
    if near.mean() >= FLAT_FRACTION:
        return False
    luma = line.mean(axis=1)
    std = float(luma.std())
    if std < MIN_LINE_STD:
        return False
    return float(np.abs(np.diff(luma)).mean()) <= NOISE_RATIO * std


def _edges_look_like_picture(rgb, area):
    """有效区域四条内沿各 EDGE_LINES 条线（避开身份区）是否都像游戏画面。"""
    x, y, w, h = area
    sides = {'top': [rgb[y + i] for i in range(EDGE_LINES)],
             'bottom': [rgb[y + h - 1 - i] for i in range(EDGE_LINES)],
             'left': [rgb[:, x + i] for i in range(EDGE_LINES)],
             'right': [rgb[:, x + w - 1 - i] for i in range(EDGE_LINES)]}
    for side, lines in sides.items():
        horizontal = side in ('top', 'bottom')
        segs = (_segments(x, w, 1920, _EDGE_SKIP[side]) if horizontal
                else _segments(y, h, 1080, _EDGE_SKIP[side]))
        if not segs:
            return False
        for line in lines:
            if not all(_picture_line(line[a:b]) for a, b in segs):
                return False
    return True


def _hidden_dark_run(rgb, bars):
    """bars（上、下、左、右）之外，靠近四边的 1/4 客户区内是否有连续 BAR_MIN_PX 条像黑边的线。

    贴边一段像游戏画面的内容（超过 PRIVACY_GAP_PX）可能盖住外侧，里面仍是黑边；
    这样的帧无法确认。亮像素占比按每 4 个像素抽 1 个估计。"""
    import numpy as np
    from sp_engine.resolution import BAR_LEVEL, BAR_MIN_PX

    def peak(part):
        if part.ndim == 2:
            return part
        out = part[..., 0]
        for c in range(1, part.shape[2]):
            out = np.maximum(out, part[..., c])
        return out
    rows = (peak(rgb[:, ::4]) > BAR_LEVEL).mean(axis=1) <= PRIVACY_LINE_BRIGHT
    cols = (peak(rgb[::4]) > BAR_LEVEL).mean(axis=0) <= PRIVACY_LINE_BRIGHT
    top, bottom, left, right = bars
    for flags, bar in ((rows, top), (rows[::-1], bottom), (cols, left), (cols[::-1], right)):
        n = flags.size
        window = flags[bar:max(bar, n // 4)]
        if window.size >= BAR_MIN_PX:
            runs = np.convolve(window.astype(np.int32), np.ones(BAR_MIN_PX, np.int32), 'valid')
            if int(runs.max()) >= BAR_MIN_PX:
                return True
    return False


def privacy_layout(frame):
    """返回 ('full', None)（确认无留边的 16:9 画面）或 ('uncertain', 原因)。"""
    import numpy as np
    from sp_engine.resolution import _aspect_16_9, detect_content_area
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim not in (2, 3)
            or not frame.size):
        return 'uncertain', '不是 8 位图像'
    height, width = frame.shape[:2]
    if width < 4 * EDGE_LINES or height < 4 * EDGE_LINES:
        return 'uncertain', '画面过小'
    if not _aspect_16_9(width, height):
        return 'uncertain', '非 16:9 客户区，身份区位置未确认'
    area, reason = detect_content_area(frame)
    if area is None:
        return 'uncertain', reason
    full = (0, 0, width, height)
    if area != full:
        return 'uncertain', '有留边，黑边布局尚未开放'
    rgb = frame if frame.ndim == 2 else frame[..., :3]
    if any(_edge_bands(rgb)):
        return 'uncertain', '贴边有暗带，可能有留边'
    if not _edges_look_like_picture(rgb, full):
        return 'uncertain', '画面边缘不像游戏画面，可能有纯色或其他留边'
    if _hidden_dark_run(rgb, (0, 0, 0, 0)):
        return 'uncertain', '靠边处有整行/整列暗带，可能是被画面状内容盖住的留边'
    return 'full', None


def _placeholder(frame):
    """无法确认布局时的占位图：同尺寸、同类型的黑图，中央写一行说明，不含原图任何像素。"""
    import numpy as np
    out = np.zeros(frame.shape, frame.dtype)
    if out.ndim == 3 and out.shape[2] == 4:
        out[..., 3] = 255
    try:
        import cv2
        h, w = out.shape[:2]
        scale = max(.5, w / 1920)
        text = 'Hidden: game layout not confirmed (privacy)'
        (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
        if tw + 8 > w or th + base + 8 > h:
            return out
        top, left = (h - th - base) // 2 - 4, (w - tw) // 2 - 4
        band = np.zeros((th + base + 8, tw + 8) + out.shape[2:3], out.dtype)
        cv2.putText(band, text, (4, th + 4), cv2.FONT_HERSHEY_SIMPLEX, scale,
                    (128,) * (band.shape[2] if band.ndim == 3 else 1), 2, cv2.LINE_AA)
        if band.ndim == 3 and band.shape[2] == 4:
            band[..., 3] = 255
        out[top:top + band.shape[0], left:left + band.shape[1]] = band
    except Exception:
        pass
    return out


# 暗场有时也有贴边暗线。仅用于诊断，复用随包模板和识别坐标，不改变输入侧判定。
@lru_cache(maxsize=8)
def _coffee_anchor(name):
    import cv2
    import numpy as np
    folder = Path(__file__).resolve().parents[1] / 'assets' / 'templates'
    path, = folder.glob(f'sp_auto_coffee_{name}_1920x1080_*.png')
    x, y = map(int, path.stem.split('_')[-2:])
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.std(axis=(0, 1)).max() < 8:
        raise ValueError('无效的咖啡模板')
    return x, y, image


def _coffee_diagnostic(frame):
    """逐帧核对有效画面和分散的固定控件。只确认局部时，其他区域全部清空。"""
    import cv2
    import numpy as np
    from sp_engine.resolution import detect_content_area, normalize_frame, supported_size
    if frame.ndim != 3 or frame.shape[2] not in (3, 4) or frame.dtype != np.uint8:
        return None
    area, _ = detect_content_area(frame)
    confirmed = area is not None
    if not confirmed:
        # 内沿过暗时，居中黑边只提供查找控件的候选，不据此输出全帧。
        from sp_engine.resolution import BAR_MIN_PX, BAR_SYMMETRY_PX, _edge_run
        rgb = frame[..., :3]
        t, b, l, r = (_edge_run(rgb, axis, end) for axis in (0, 1) for end in (False, True))
        if (abs(t-b) > BAR_SYMMETRY_PX or abs(l-r) > BAR_SYMMETRY_PX
                or max(min(t, b), min(l, r)) < BAR_MIN_PX):
            # 单侧暗带或细边时，只用客户区作为查找控件的候选，不据此输出整张图。
            area = (0, 0, frame.shape[1], frame.shape[0])
        else:
            area = (l, t, frame.shape[1]-l-r, frame.shape[0]-t-b)
    if not supported_size(area[2:]):
        return None
    x, y, w, h = area
    view = normalize_frame(frame[y:y+h, x:x+w, :3])

    def hit(name):
        ax, ay, template = _coffee_anchor(name)
        th, tw = template.shape[:2]
        roi = view[ay-2:ay+th+2, ax-2:ax+tw+2]
        return cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED).max() >= .92

    if (hit('beans') and hit('cups')) or (hit('extras') and hit('syrup')):
        # 完整布局未确认时只留右侧选项。左侧另核对首格豆图标，再保留本单。
        if confirmed and hit('next'):
            regions = [(0, 0, 1920, 1080)]
        else:
            regions = [(1426, 135, 1890, 820)]
            if any(hit(bean) for bean in ('fruit', 'wine', 'wood')):
                regions.append((148, 208, 558, 345))
    elif hit('heat') and (hit('powder') or hit('foam')):
        regions = [(1280, 405, 1860, 950)]
    else:
        return None

    out = np.zeros_like(frame)
    for region in regions:
        l, t, r, b = _place(region, *area)
        out[t:b, l:r] = frame[t:b, l:r]
    # 留边本身不输出。对齐误差和缩放舍入额外留出安全距离。
    margin = (8*w + 1919)//1920
    for box in IDENTITY_BOXES:
        l, t, r, b = _place(box, *area)
        out[max(0, t-margin):b+margin, max(0, l-margin):r+margin] = 0
    if out.shape[2] == 4:
        out[..., 3] = 255
    return out


def private_screenshot(frame):
    """保存或预览时遮住身份区。暗场仅对有独立控件证据的咖啡画面补充判定。"""
    if frame is None:
        return None
    if privacy_layout(frame)[0] != 'full':
        try:
            diagnostic = _coffee_diagnostic(frame)
        except Exception:
            # 模板缺失、解码或匹配失败均不能让保存框架回退到原图。
            diagnostic = None
        return diagnostic if diagnostic is not None else _placeholder(frame)
    masked = frame.copy()
    height, width = frame.shape[:2]
    for l, t, r, b in (_place(box, 0, 0, width, height) for box in IDENTITY_BOXES):
        block = masked[t:b, l:r]
        block[...] = 0
        if masked.ndim == 3 and masked.shape[2] == 4:
            block[:, :, 3] = 255
    return masked


def recognized_text(boxes: Iterable[object] | None) -> list[str]:
    result = []
    for box in boxes or ():
        value = getattr(box, 'name', None)
        if isinstance(value, str) and value.strip():
            result.append(value.strip())
    return result
