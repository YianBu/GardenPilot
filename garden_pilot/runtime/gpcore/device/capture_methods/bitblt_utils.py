"""Compatibility imports for GardenPilot's GDI capture backend."""
from garden_pilot.runtime.engine.gdi import (
    PW_RENDERFULLCONTENT, capture_by_bitblt, capture_desktop_by_bitblt, clean_up_bitblt,
    clean_up_desktop_bitblt, composite_hwnds, get_crop_point,
)
