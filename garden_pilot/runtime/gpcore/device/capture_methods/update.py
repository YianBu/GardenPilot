"""Select a usable capture backend for the current game window."""

import logging
from time import monotonic

from gpcore.util.window import windows_graphics_available
from .bitblt import BitBltCaptureMethod, ForegroundBitBltCaptureMethod
from .desktop_duplication import DesktopDuplicationCaptureMethod
from .windows_graphics import WindowsGraphicsCaptureMethod


_log = logging.getLogger("gpcore.capture")
WGC_FIRST_FRAME_TIMEOUT = 1.5


def get_capture(capture_method, target_method, hwnd, exit_event):
    if type(capture_method) is not target_method:
        if capture_method is not None:
            capture_method.close()
        capture_method = target_method(hwnd)
    capture_method.hwnd_window = hwnd
    if exit_event is not None:
        capture_method.exit_event = exit_event
    return capture_method


def get_win_graphics_capture(capture_method, hwnd, exit_event):
    if not windows_graphics_available():
        return None
    method = get_capture(capture_method, WindowsGraphicsCaptureMethod, hwnd, exit_event)
    deadline = monotonic() + WGC_FIRST_FRAME_TIMEOUT
    try:
        if method.start_or_stop():
            frame = method.get_frame(busy_wait=max(.001, deadline - monotonic()))
            if frame is not None:
                return method
    except Exception:
        _log.debug("没有取得 WGC 首帧", exc_info=True)
    method.close()
    return None


def update_capture_method(config, capture_method, hwnd, exit_event=None, selected_method=None):
    raw_choices = config.get("capture_method", [])
    choices = [raw_choices] if isinstance(raw_choices, str) else list(raw_choices or ())
    if selected_method in choices:
        choices = [selected_method, *choices]
    want = list(dict.fromkeys(choices))
    current = capture_method
    for name in want:
        if exit_event is not None and exit_event.is_set():
            break
        try:
            if name == "WGC":
                method = get_win_graphics_capture(current, hwnd, exit_event)
                if method is None and not (exit_event is not None and exit_event.is_set()):
                    method = get_win_graphics_capture(None, hwnd, exit_event)
                if method is not None:
                    if exit_event is not None and exit_event.is_set():
                        method.close()
                        return None
                    return method
            elif name in ("BitBlt", "BitBlt_RenderFull"):
                method = get_capture(current, BitBltCaptureMethod, hwnd, exit_event)
                method.print_window = name == "BitBlt_RenderFull"
                method.allow_plain_fallback = method.print_window and "BitBlt" in want
                return method
            elif name in ("ForegroundBitBlt", "Foreground BitBlt", "Foreground", "LosslessScaling", "Lossless Scaling"):
                return get_capture(current, ForegroundBitBltCaptureMethod, hwnd, exit_event)
            elif name == "DXGI":
                return get_capture(current, DesktopDuplicationCaptureMethod, hwnd, exit_event)
        except Exception:
            _log.warning("无法使用截图方式 %s", name, exc_info=True)
        if name == "WGC" and current is not None:
            current.close()
            current = None
    if current is not None:
        current.close()
    return None
