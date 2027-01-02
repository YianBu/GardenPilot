"""Read the selected display's active color space through DXGI."""
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import logging
from uuid import UUID


_log = logging.getLogger(__name__)
_PQ_BT2020 = 12


@dataclass(frozen=True)
class GpuDriverPostProcessing:
    vendor: str
    feature: str
    enabled: bool
    detail: str = ""


class _OutputDescription(ct.Structure):
    _fields_ = [("device", wt.WCHAR * 32), ("bounds", wt.RECT), ("attached", wt.BOOL),
                ("rotation", ct.c_int), ("monitor", wt.HANDLE), ("bits", wt.UINT),
                ("space", ct.c_int), ("primaries_and_white", ct.c_float * 8),
                ("luminance", ct.c_float * 3)]


def _uuid(value):
    return (ct.c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


def _method(ptr, index, result, *args):
    vtable = ct.cast(ptr, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    return ct.WINFUNCTYPE(result, ct.c_void_p, *args)(vtable[index])


def _release(ptr):
    _method(ptr, 2, wt.ULONG)(ptr)


def _enumerate(ptr, index):
    operation = _method(ptr, index, ct.c_long, wt.UINT, ct.POINTER(ct.c_void_p))
    for ordinal in range(128):
        item = ct.c_void_p()
        if operation(ptr, ordinal, ct.byref(item)) < 0 or not item:
            return
        try:
            yield item
        finally:
            _release(item)


def _display_colors():
    factory = ct.c_void_p()
    iid = _uuid("770aae78-f26f-4dba-a829-253c83d1b387")
    if ct.windll.dxgi.CreateDXGIFactory1(ct.byref(iid), ct.byref(factory)) < 0 or not factory:
        return []
    output6 = _uuid("068346e8-aaec-4b84-add7-137f513f77a1")
    colors = []
    try:
        for adapter in _enumerate(factory, 12):  # IDXGIFactory1.EnumAdapters1
            for output in _enumerate(adapter, 7):  # IDXGIAdapter.EnumOutputs
                extended = ct.c_void_p()
                qi = _method(output, 0, ct.c_long, ct.c_void_p, ct.POINTER(ct.c_void_p))
                if qi(output, ct.byref(output6), ct.byref(extended)) < 0 or not extended:
                    continue
                try:
                    description = _OutputDescription()
                    get_info = _method(extended, 27, ct.c_long, ct.POINTER(_OutputDescription))
                    if get_info(extended, ct.byref(description)) == 0 and description.attached:
                        colors.append((description.monitor, description.space, description.device))
                finally:
                    _release(extended)
    finally:
        _release(factory)
    return colors


def is_windows_hdr_enabled(target_hwnd=None):
    import win32api

    monitor = win32api.MonitorFromWindow(target_hwnd, 2) if target_hwnd else None
    for handle, space, name in _display_colors():
        if (monitor is None or int(monitor) == handle) and space == _PQ_BT2020:
            return GpuDriverPostProcessing("Windows", "HDR", True, name)
    return None


def get_enabled_gpu_driver_post_processing(target_exe_path=None, target_hwnd=None):
    # A driver's per-game filters cannot be confirmed from the monitor color space.
    # This check is informational and must never choose a capture backend.
    try:
        result = is_windows_hdr_enabled(target_hwnd)
        return [result] if result else []
    except Exception:
        _log.debug("当前 Windows 会话无法查询显示色彩模式", exc_info=True)
        return []


def is_gpu_post_processing_enabled():
    return bool(get_enabled_gpu_driver_post_processing())
