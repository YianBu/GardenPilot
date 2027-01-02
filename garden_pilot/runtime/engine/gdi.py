"""Game-window and foreground desktop pixels using the Windows GDI interfaces."""

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import logging

import cv2
import numpy as np
import pywintypes
import win32con
import win32gui
import win32ui

from garden_pilot.runtime.engine.window_frames import window_owner, window_ready


_print_window = ctypes.windll.user32.PrintWindow
_print_window.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
_print_window.restype = wintypes.BOOL
PW_RENDERFULLCONTENT = 2

_log = logging.getLogger("gpcore.capture")


def get_crop_point(frame_width, frame_height, target_width, target_height):
    border = max(0, round((frame_width - target_width) / 2))
    return border, max(0, frame_height - target_height - border)


def _pixels(bitmap, width, height):
    pixels = np.frombuffer(bitmap.GetBitmapBits(True), dtype=np.uint8)
    if pixels.size != height * width * 4:
        return None
    return pixels.reshape(height, width, 4)[..., :3].copy()


def capture_region(hwnd, x, y, width, height, *, print_window=False):
    """Capture a physical rectangle relative to a window DC, or to the screen."""
    width, height = int(width), int(height)
    if min(width, height) < 1:
        return None
    identity = window_owner(hwnd) if hwnd else None
    if hwnd and (identity is None or not window_ready(hwnd)):
        return None
    try:
        full_w, full_h = width, height
        if print_window and hwnd:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            full_w, full_h = right - left, bottom - top
            if not (0 <= x < x + width <= full_w and 0 <= y < y + height <= full_h):
                return None
        with ExitStack() as cleanup:
            dc_handle = win32gui.GetWindowDC(hwnd)
            if not dc_handle:
                return None
            cleanup.callback(win32gui.ReleaseDC, hwnd, dc_handle)
            device = win32ui.CreateDCFromHandle(dc_handle)
            output = device.CreateCompatibleDC()
            cleanup.callback(output.DeleteDC)
            bitmap = win32ui.CreateBitmap()
            bitmap.CreateCompatibleBitmap(device, full_w, full_h)
            cleanup.callback(win32gui.DeleteObject, bitmap.GetHandle())
            original = output.SelectObject(bitmap)
            if original is not None:
                cleanup.callback(output.SelectObject, original)
            if print_window and hwnd:
                if not _print_window(hwnd, output.GetSafeHdc(), PW_RENDERFULLCONTENT):
                    return None
                frame = _pixels(bitmap, full_w, full_h)
                frame = frame[y:y + height, x:x + width] if frame is not None else None
            else:
                output.BitBlt((0, 0), (width, height), device, (int(x), int(y)), win32con.SRCCOPY)
                frame = _pixels(bitmap, width, height)
        if hwnd and (not window_ready(hwnd) or window_owner(hwnd) != identity):
            return None
        return frame
    except (OSError, pywintypes.error, win32ui.error):
        _log.debug("GDI 无法捕获窗口", exc_info=True)
        return None


def capture_by_bitblt(context, hwnd, width, height, x, y, render_full_content):
    return capture_region(hwnd, x, y, width, height, print_window=render_full_content)


def capture_desktop_by_bitblt(context, width, height, x, y):
    return capture_region(0, x, y, width, height)


def clean_up_desktop_bitblt(context):
    """The scoped device context has already been released."""


def clean_up_bitblt(context):
    """The scoped device context has already been released."""


def _merge(base, over, x, y):
    h, w = base.shape[:2]
    top, left = max(0, y), max(0, x)
    bottom, right = min(h, y + over.shape[0]), min(w, x + over.shape[1])
    if top < bottom and left < right:
        channels = min(base.shape[2], over.shape[2])
        base[top:bottom, left:right, :channels] = over[top-y:bottom-y, left-x:right-x, :channels]


def composite_hwnds(base, window, contexts, render_full):
    layers = getattr(window, "hwnds", None) or ()
    if base is None or len(layers) < 2:
        return base
    base = base.copy()
    origin = getattr(window, "get_capture_origin", lambda: (window.x, window.y))()
    for hwnd, _, width, height, left, top, *_ in reversed(layers):
        if hwnd == window.hwnd or not window_ready(hwnd):
            continue
        try:
            ox, oy, _, _ = win32gui.GetWindowRect(hwnd)
        except (OSError, pywintypes.error):
            continue
        overlay = capture_region(hwnd, left - ox, top - oy, width, height, print_window=render_full)
        if overlay is not None:
            _merge(base, overlay, left - origin[0], top - origin[1])
    return base
