"""Render the GardenPilot application icon.

Run from the repository root:

    python tools/make_icon.py
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


SIZE = 1024
SS = 3
W = SIZE * SS

WHITE = (250, 255, 253, 255)
BADGE_TOP = (94, 198, 208)
BADGE_BOTTOM = (47, 130, 152)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=radius, fill=255
    )
    return mask


def _vertical_gradient(size: int, top, bottom) -> Image.Image:
    t = np.linspace(0, 1, size, dtype=np.float32)[:, None, None]
    rgb = np.array(top, dtype=np.float32) * (1 - t) + np.array(
        bottom, dtype=np.float32
    ) * t
    rgb = np.repeat(rgb, size, axis=1).astype(np.uint8)
    return Image.fromarray(rgb, "RGB").convert("RGBA")


def _background() -> Image.Image:
    y, x = np.mgrid[0:W, 0:W].astype(np.float32)
    t = (x / W) * 0.5 + (y / W) * 0.5
    start = np.array([242, 253, 251], dtype=np.float32)
    end = np.array([183, 226, 219], dtype=np.float32)
    rgb = start[None, None, :] * (1 - t[..., None]) + end[None, None, :] * t[..., None]

    for cx, cy, radius, color, strength in (
        (0.24, 0.16, 0.80, (255, 255, 255), 24),
        (0.82, 0.86, 0.68, (111, 205, 193), 30),
    ):
        distance = np.sqrt((x - cx * W) ** 2 + (y - cy * W) ** 2) / (radius * W)
        glow = np.clip(1 - distance, 0, 1) ** 2.1
        rgb += glow[..., None] * np.array(color, dtype=np.float32) * (strength / 100)

    rgb = np.clip(rgb, 0, 255).astype(np.uint8)
    image = Image.fromarray(rgb, "RGB").convert("RGBA")
    image.putalpha(_rounded_mask(W, round(W * 0.225)))

    inset = round(W * 0.016)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (inset, inset, W - 1 - inset, W - 1 - inset),
        radius=round(W * 0.207),
        outline=(255, 255, 255, 195),
        width=round(W * 0.006),
    )
    draw.rounded_rectangle(
        (
            inset + round(W * 0.008),
            inset + round(W * 0.008),
            W - 1 - inset - round(W * 0.008),
            W - 1 - inset - round(W * 0.008),
        ),
        radius=round(W * 0.198),
        outline=(140, 200, 194, 120),
        width=round(W * 0.003),
    )
    return image


def _circle_mask(center: float, radius: float) -> Image.Image:
    mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(mask).ellipse(
        (center - radius, center - radius, center + radius, center + radius),
        fill=255,
    )
    return mask


def _badge(image: Image.Image) -> Image.Image:
    cx = cy = W / 2
    radius = W * 0.338

    shadow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse(
        (
            cx - radius,
            cy - radius + W * 0.014,
            cx + radius,
            cy + radius + W * 0.014,
        ),
        fill=(20, 74, 80, 95),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(W * 0.030))
    image = Image.alpha_composite(image, shadow)

    badge = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    badge.paste(
        _vertical_gradient(W, BADGE_TOP, BADGE_BOTTOM),
        (0, 0),
        _circle_mask(cx, radius),
    )

    highlight = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(highlight).ellipse(
        (
            cx - radius * 0.72,
            cy - radius * 0.82,
            cx + radius * 0.18,
            cy - radius * 0.04,
        ),
        fill=(255, 255, 255, 42),
    )
    highlight = highlight.filter(ImageFilter.GaussianBlur(W * 0.030))
    badge = Image.alpha_composite(badge, highlight)

    ring = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse(
        (cx - radius, cy - radius, cx + radius, cy + radius),
        outline=(250, 255, 253, 225),
        width=round(W * 0.008),
    )
    badge = Image.alpha_composite(badge, ring)
    return Image.alpha_composite(image, badge)


def _leaf_polygon(origin, length, width, angle_deg):
    angle = math.radians(angle_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    points = []
    steps = 46
    for i in range(steps + 1):
        t = i / steps
        x = t * length
        half = width * (math.sin(math.pi * t) ** 0.8) * (1 - 0.12 * t)
        points.append((x, -half))
    for i in range(steps, -1, -1):
        t = i / steps
        x = t * length
        half = width * (math.sin(math.pi * t) ** 0.8) * (1 - 0.12 * t)
        points.append((x, half))
    return [
        (origin[0] + px * cos_a - py * sin_a, origin[1] + px * sin_a + py * cos_a)
        for px, py in points
    ]


def _sprout() -> tuple[Image.Image, Image.Image]:
    cx, cy = W / 2, W / 2
    emblem = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw = ImageDraw.Draw(emblem)

    stem_w = W * 0.028
    draw.rounded_rectangle(
        (cx - stem_w / 2, cy + W * 0.005, cx + stem_w / 2, cy + W * 0.178),
        radius=stem_w / 2,
        fill=WHITE,
    )

    leaves = (
        ((cx, cy + W * 0.074), W * 0.246, W * 0.096, -90),
        ((cx - W * 0.004, cy + W * 0.083), W * 0.234, W * 0.088, -149),
        ((cx + W * 0.004, cy + W * 0.083), W * 0.234, W * 0.088, -31),
    )
    for origin, length, half_width, angle in leaves:
        draw.polygon(_leaf_polygon(origin, length, half_width, angle), fill=WHITE)

    shadow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    shadow.paste(emblem, (0, round(W * 0.010)), emblem)
    shadow = shadow.filter(ImageFilter.GaussianBlur(W * 0.011))
    dark = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    dark.paste((20, 84, 90, 85), (0, 0), shadow.getchannel("A"))
    return dark, emblem


def render() -> Image.Image:
    image = _background()
    image = _badge(image)
    shadow, emblem = _sprout()
    image = Image.alpha_composite(image, shadow)
    image = Image.alpha_composite(image, emblem)
    return image.resize((SIZE, SIZE), Image.LANCZOS)


def _preview(icon: Image.Image) -> Image.Image:
    sizes = (16, 24, 32, 48, 64, 128)
    gap = 24
    width = sum(sizes) + gap * (len(sizes) + 1)
    height = max(sizes) + gap * 2
    sheet = Image.new("RGBA", (width, height), (237, 249, 248, 255))
    x = gap
    for size in sizes:
        preview = icon.resize((size, size), Image.LANCZOS)
        top = gap + (max(sizes) - size) // 2
        sheet.alpha_composite(preview, (x, top))
        x += size + gap
    return sheet


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    output = root / "assets" / "icon.png"
    icon = render()
    icon.save(output)
    ico_path = root / "assets" / "icon.ico"
    icon.save(
        ico_path,
        format="ICO",
        sizes=[(size, size) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)],
    )
    preview_path = root / "logs" / "icon_preview.png"
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    _preview(icon).save(preview_path)
    print(output)
    print(ico_path)


if __name__ == "__main__":
    main()
