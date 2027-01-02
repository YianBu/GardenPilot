"""Cloud game page ownership, viewport sizing and capture."""

import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
import logging
from pathlib import Path
import re
from threading import Event, RLock, Thread, current_thread
from time import monotonic
from urllib.parse import urlsplit

import pywintypes
import win32con
import win32gui

from garden_pilot.runtime.engine.capture_api import BaseCaptureMethod
from garden_pilot.runtime.engine.errors import CaptureException
from garden_pilot.runtime.engine.win32 import capture_bounds, find_hwnd, windows_graphics_available
from garden_pilot.runtime.engine.window_frames import window_owner, window_ready
from . import browser_session
from .windows_graphics import WindowsGraphicsCaptureMethod


_log = logging.getLogger("gpcore.browser")


def _origin(url):
    value = urlsplit(url)
    return value.scheme, value.hostname, value.port


class BrowserCaptureMethod(BaseCaptureMethod):
    name = "Browser Capture"
    is_browser_capture = True

    def __init__(self, config, exit_event):
        super().__init__()
        self.config = dict(config)
        self.exit_event = exit_event
        self.keep_browser_on_close = True
        self._size = tuple(config.get("resolution", (1280, 720)))
        self.hwnd = self.x_offset = self.y_offset = 0
        self.exe_full_path = None
        self._owner = None
        self.playwright = self.browser = self.remote = self.page = self.wgc_capture = None
        self._guard = RLock()
        self._loop = None
        self._worker = None

    def get_viewport_rect(self):
        owner = self._owner
        if owner is None:
            return None
        children = []

        def visit(handle, _):
            child = window_owner(handle)
            if (child and child[1] == owner[1] and win32gui.IsWindowVisible(handle)
                    and win32gui.GetClassName(handle) == "Chrome_RenderWidgetHostHWND"):
                children.append(win32gui.GetWindowRect(handle))
            return True
        try:
            win32gui.EnumChildWindows(self.hwnd, visit, None)
        except (OSError, pywintypes.error):
            return None
        return max(children, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=None)

    def update_window_geometry(self):
        if not self.hwnd or win32gui.IsIconic(self.hwnd):
            return False
        viewport = self.get_viewport_rect()
        if viewport is None:
            return False
        left, top, right, bottom = viewport
        width, height = right - left, bottom - top
        if min(width, height) <= 0:
            return False
        expected = tuple(self.config.get("resolution", self._size))
        if self.config.get("lock_viewport") and (width, height) != expected:
            wx, wy, wr, wb = win32gui.GetWindowRect(self.hwnd)
            win32gui.SetWindowPos(self.hwnd, 0, 0, 0, wr - wx + expected[0] - width,
                                  wb - wy + expected[1] - height,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
            return False
        origin_x, origin_y = win32gui.ClientToScreen(self.hwnd, (0, 0))
        self.x_offset, self.y_offset = left - origin_x, top - origin_y
        self._size = width, height
        return True

    def _launch_loop(self):
        if self._loop is not None:
            return
        ready = Event()
        self._loop = loop = asyncio.new_event_loop()

        def run():
            asyncio.set_event_loop(loop)
            loop.call_soon(ready.set)
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()

        self._worker = Thread(target=run, name="CloudGameBrowser", daemon=True)
        self._worker.start()
        if not ready.wait(3):
            raise CaptureException("浏览器会话线程启动超时")

    def run_in_loop(self, coro, *, timeout=45, cleanup=False):
        loop = self._loop
        if loop is None or not loop.is_running() or self._worker is current_thread():
            coro.close()
            raise CaptureException("浏览器会话不可用")
        try:
            future = asyncio.run_coroutine_threadsafe(coro, loop)
        except RuntimeError:
            coro.close()
            raise CaptureException("浏览器会话已结束")
        end = monotonic() + timeout
        try:
            while cleanup or not self._stopping():
                remaining = end - monotonic()
                if remaining <= 0:
                    raise CaptureException("浏览器操作超时")
                try:
                    return future.result(min(.1, remaining))
                except FutureTimeout:
                    pass
            raise CaptureException("浏览器操作已停止")
        finally:
            if not future.done():
                future.cancel()

    def page_ready(self, page):
        return bool(page is not None and page is self.page and not page.is_closed()
                    and _origin(page.url) == _origin(self.config["url"]))

    async def _open(self):
        from playwright.async_api import async_playwright

        url = self.config["url"]
        scheme, host, _ = _origin(url)
        if scheme not in ("https", "http") or not host:
            raise CaptureException("云游戏地址无效")
        width, height = self._size
        if min(width, height) <= 0:
            raise CaptureException("浏览器分辨率无效")
        self.playwright = await async_playwright().start()
        chromium = self.playwright.chromium
        profile = Path(self.config.get("profile_dir", "cache/playwright")).resolve()
        args = [f"--window-size={width},{height}", "--force-device-scale-factor=1",
                "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion"]
        pid = None
        if self.config.get("detachable"):
            self.remote, pid = await browser_session.connect(chromium, self.config, args, profile, self.exit_event)
            if not self.remote.contexts:
                raise CaptureException("浏览器缺少可绑定的云游戏会话")
            self.browser = self.remote.contexts[0]
        else:
            for channel in self.config.get("channels", ("msedge", "chrome", "chromium")):
                try:
                    self.browser = await chromium.launch_persistent_context(
                        str(profile), channel=channel if channel != "chromium" else None,
                        args=args, headless=False, no_viewport=True)
                    break
                except Exception:
                    _log.debug("浏览器启动失败 %s", channel, exc_info=True)
            if self.browser is None:
                raise CaptureException("未找到云游戏浏览器")

        self.page = next((page for page in self.browser.pages if page.url.rstrip("/") == url.rstrip("/")), None)
        if self.page is None:
            self.page = next((page for page in self.browser.pages if page.url == "about:blank"), None)
            if self.page is None:
                self.page = await self.browser.new_page()
            if self.config.get("fake_keyboard_lock"):
                await self.page.add_init_script(
                    "if (navigator.keyboard) navigator.keyboard.lock = async () => undefined;")
            await self.page.goto(url, timeout=max(1, self.config.get("navigation_timeout", 15)) * 1000,
                                 wait_until=self.config.get("navigation_wait_until", "domcontentloaded"))
        await self.page.bring_to_front()

        for _ in range(40):
            if self._stopping() or self.page.is_closed():
                raise CaptureException("云游戏启动已停止")
            title = await self.page.title()
            if title and self.page_ready(self.page):
                if pid is not None:
                    self.hwnd = browser_session.window_for_title(pid, title)
                else:
                    found = find_hwnd(re.compile(re.escape(title)), ("chrome.exe", "msedge.exe", "chromium.exe"),
                                      width, height)
                    self.hwnd, self.exe_full_path = found[1:3]
                self._owner = window_owner(self.hwnd)
                if self._owner and self.update_window_geometry():
                    self.wgc_capture = BrowserWGC(self)
                    return
            await asyncio.sleep(.25)
        raise CaptureException("未能确认云游戏窗口和画面尺寸")

    async def _close_async(self):
        try:
            if self.remote:
                if not self.keep_browser_on_close and self.page and not self.page.is_closed():
                    await self.page.close()
            elif self.browser:
                await self.browser.close()
        finally:
            try:
                if self.playwright:
                    await self.playwright.stop()
            finally:
                self.remote = self.playwright = self.page = self.browser = None

    def start_browser(self):
        with self._guard:
            if self.connected():
                return
            if not windows_graphics_available():
                raise CaptureException("系统没有可用的 Windows Graphics Capture")
            if self._stopping():
                return
            try:
                self._launch_loop()
                self.run_in_loop(self._open())
            except Exception:
                self.close()
                raise

    def close(self):
        with self._guard:
            if self.wgc_capture is not None:
                self.wgc_capture.close()
                self.wgc_capture = None
            loop, worker = self._loop, self._worker
            if loop is not None and loop.is_running():
                try:
                    self.run_in_loop(self._close_async(), timeout=5, cleanup=True)
                except Exception:
                    _log.warning("浏览器会话清理未完成", exc_info=True)
                finally:
                    loop.call_soon_threadsafe(loop.stop)
            self._loop = self._worker = None
            self.hwnd = 0
            self._owner = None
        if worker is not None and worker is not current_thread():
            worker.join(timeout=2)

    def connected(self):
        return bool(self.wgc_capture is not None and self.page_ready(self.page) and self._owner is not None
                    and window_owner(self.hwnd) == self._owner)

    def do_get_frame_wait(self, timeout):
        capture = self.wgc_capture
        if self.connected() and capture is not None and window_ready(self.hwnd) and self.update_window_geometry():
            frame = capture.do_get_frame_wait(timeout)
            return frame if capture is self.wgc_capture and self.connected() else None
        return None

    def do_get_frame(self):
        return self.do_get_frame_wait(0)


class _BrowserWindow:
    def __init__(self, capture):
        self.capture = capture

    @property
    def hwnd(self):
        return self.capture.hwnd

    @property
    def exists(self):
        return self.capture.connected()

    @property
    def app_exit_event(self):
        return self.capture.exit_event

    @property
    def capture_target_signature(self):
        # The WGC producer stays on the same top-level HWND when browser chrome briefly changes.
        return self.hwnd, self.capture._owner


class BrowserWGC(WindowsGraphicsCaptureMethod):
    def __init__(self, capture):
        super().__init__(_BrowserWindow(capture))
        self.capture = capture

    def crop_image(self, frame):
        cloud = self.capture
        width, height = cloud._size
        left, top, _, _ = capture_bounds(cloud.hwnd, frame.shape[1], frame.shape[0])
        cx, cy = win32gui.ClientToScreen(cloud.hwnd, (cloud.x_offset, cloud.y_offset))
        x, y = cx - left, cy - top
        if not (0 <= x < x + width <= frame.shape[1] and 0 <= y < y + height <= frame.shape[0]):
            return None
        return frame[y:y + height, x:x + width].copy()


BrowserWindowAdapter = _BrowserWindow
