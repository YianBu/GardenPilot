"""WGC availability compatibility for Windows 10 builds (GardenPilot runtime).

Adapted from upstream ``src/wgc_compat.py``: gpcore keeps the window helpers
in ``gpcore.util.window`` instead of ``ok.util.win32_window``.
"""
import sys


def _probe():
    # 沿用原生激活接口探测，按调用线程初始化 WinRT。
    from gpcore.rotypes.roapi import GetActivationFactory
    from gpcore.rotypes.Windows.Graphics.Capture import IGraphicsCaptureItemInterop
    GetActivationFactory('Windows.Graphics.Capture.GraphicsCaptureItem').astype(
        IGraphicsCaptureItemInterop)
    return True


def install():
    from gpcore.util import window as win32_window
    build = win32_window.WINDOWS_BUILD_NUMBER
    # 当前捕获实现使用的光标控制属性从 19041 起存在。
    # 20348 起的系统保留上游判断；更早的系统仍不启用此适配。
    if not 19041 <= build < 20348:
        return
    original = win32_window.windows_graphics_available
    if getattr(original, '_oksp_win10_wgc', False) is True:
        return

    def available():
        try:
            supported = _probe()
            win32_window.logger.info(
                f'WGC Win10 compatibility probe: build={build}, available={bool(supported)}')
            return bool(supported)
        except Exception as error:
            win32_window.logger.error('WGC Win10 compatibility probe failed', exception=error)
            return False

    available._oksp_win10_wgc = True
    for name in ('gpcore', 'gpcore.util.window',
                 'gpcore.device.DeviceManager', 'gpcore.device.capture_methods.update',
                 'gpcore.device.capture_methods.browser'):
        module = sys.modules.get(name)
        if module is not None and vars(module).get('windows_graphics_available') is original:
            module.windows_graphics_available = available
    win32_window.windows_graphics_available = available
