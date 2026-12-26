"""Compile the desktop and tray icons from icon.svg and icon-small.svg.

Run python tools/make_icon.py from a checkout with PySide6 and Pillow.
"""

from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parents[1] / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render(source: str = "icon.svg") -> Image.Image:
    renderer = QSvgRenderer(str(ASSETS / source))
    if not renderer.isValid():
        raise ValueError(f"Cannot render assets/{source}")
    surface = QImage(1024, 1024, QImage.Format_RGBA8888)
    surface.fill(Qt.transparent)
    with QPainter(surface) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        renderer.render(painter)
    return Image.frombytes("RGBA", (surface.width(), surface.height()), bytes(surface.bits()))


def main() -> None:
    image = render()
    small = render("icon-small.svg")
    image.save(ASSETS / "icon.png")
    frames = [
        (small if size <= 24 else image).resize((size, size), Image.Resampling.LANCZOS)
        for size in SIZES
    ]
    image.save(ASSETS / "icon.ico", sizes=[frame.size for frame in frames], append_images=frames)
    # Preserve the rail asset path for existing installations.
    (ASSETS / "emblem.svg").write_bytes((ASSETS / "icon.svg").read_bytes())


if __name__ == "__main__":
    main()
