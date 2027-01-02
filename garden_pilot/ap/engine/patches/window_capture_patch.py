"""Recover capture when input restores the same game window."""
from contextlib import suppress


def reset_restored_wgc(hwnd):
    from gpcore import og
    from gpcore.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod
    from gpcore.task.exceptions import CaptureBusyException

    method = getattr(og.device_manager, "capture_method", None)
    if not isinstance(method, WindowsGraphicsCaptureMethod):
        return
    signature = method.capture_target_signature
    if signature and signature[0] == hwnd == method.get_capture_hwnd():
        method.close()
        with suppress(CaptureBusyException):
            method.start_or_stop()


def install_window_capture_patch():
    """Compatibility entry; the shared WGC adapter provides timestamps directly."""
