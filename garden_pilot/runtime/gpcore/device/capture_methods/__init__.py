"""Capture backends exposed to the embedded game engines."""
from .base import BaseCaptureMethod, BaseWindowsCaptureMethod
from .bitblt import BitBltCaptureMethod, ForegroundBitBltCaptureMethod
from .bitblt_utils import (PW_RENDERFULLCONTENT, capture_by_bitblt, capture_desktop_by_bitblt,
                          clean_up_bitblt, clean_up_desktop_bitblt, composite_hwnds, get_crop_point)
from .browser import BrowserCaptureMethod, BrowserWGC, BrowserWindowAdapter
from .desktop_duplication import DesktopDuplicationCaptureMethod
from .hwnd_window import (HwndWindow, check_pos, get_monitors_bounds, get_mute_state,
                          is_window_in_screen_bounds, set_mute_state)
from .image import ImageCaptureMethod
from .update import get_capture, get_win_graphics_capture, update_capture_method
from .windows_graphics import WindowsGraphicsCaptureMethod

__all__ = [
    "BaseCaptureMethod", "BaseWindowsCaptureMethod", "BitBltCaptureMethod", "ForegroundBitBltCaptureMethod",
    "BrowserCaptureMethod", "BrowserWGC", "BrowserWindowAdapter", "DesktopDuplicationCaptureMethod",
    "HwndWindow", "ImageCaptureMethod", "WindowsGraphicsCaptureMethod", "PW_RENDERFULLCONTENT",
    "capture_by_bitblt", "capture_desktop_by_bitblt", "clean_up_bitblt", "clean_up_desktop_bitblt",
    "composite_hwnds", "get_crop_point", "check_pos", "get_monitors_bounds", "get_mute_state",
    "is_window_in_screen_bounds", "set_mute_state", "get_capture", "get_win_graphics_capture",
    "update_capture_method",
]
