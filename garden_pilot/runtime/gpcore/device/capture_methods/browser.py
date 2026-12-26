import asyncio
import ctypes
import os
import re
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlsplit
from ctypes import wintypes

import cv2
import numpy as np
import win32con
import win32gui

from gpcore.core.events import communicate
from gpcore.task.exceptions import CaptureBusyException, CaptureException
from gpcore.util.logger import Logger
from gpcore.util.window import DWMWA_EXTENDED_FRAME_BOUNDS, windows_graphics_available, find_hwnd

from gpcore.device.capture_methods.base import BaseCaptureMethod
from gpcore.device.capture_methods.browser_webrtc import (
    PEER_CONNECTION_REGISTRY_JS,
    STATUS_ENDED,
    TAP_JS,
    WebRtcFrameReceiver,
    parse_message,
    place_in_viewport,
)
from gpcore.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod

logger = Logger.get_logger(__name__)

# WebRTC capture mode: how often to look for (or re-check) the page's video, and how long a
# Playwright screenshot may take when there is no video.
TAP_CHECK_INTERVAL = 1.0
SCREENSHOT_TIMEOUT_MS = 3000
FRAME_SOURCE_TIMEOUT = 10
TAP_RETRY_AFTER_FAILURE = 30

# Pages ask for pointer lock on mouse down (e.g. cloud game SDKs). The automated browser window is
# usually not the OS foreground window, so Chromium rejects the lock (pointerlockerror) and such pages
# fall back to cursor mode, drop the click or send Esc. Fake a granted lock; pages still release it
# through exitPointerLock exactly as with a real lock. Disable with browser config 'fake_pointer_lock': False.
FAKE_POINTER_LOCK_JS = '''() => {
  if (window.__okFakePointerLock === undefined) {
    window.__okFakePointerLock = null;
    Object.defineProperty(Document.prototype, 'pointerLockElement', {configurable: true,
      get() { return window.__okFakePointerLock; }});
    window.__okRequestPointerLock = function () {
      if (window.__okFakePointerLock !== this) {
        window.__okFakePointerLock = this;
        document.dispatchEvent(new Event('pointerlockchange'));
      }
      return Promise.resolve();
    };
    Element.prototype.requestPointerLock = window.__okRequestPointerLock;
    Document.prototype.exitPointerLock = function () {
      if (window.__okFakePointerLock) {
        window.__okFakePointerLock = null;
        document.dispatchEvent(new Event('pointerlockchange'));
      }
    };
  }
  // Already loaded pages may have cached the native function on the element itself.
  for (const el of document.querySelectorAll('video, canvas')) {
    if (Object.prototype.hasOwnProperty.call(el, 'requestPointerLock')) {
      el.requestPointerLock = window.__okRequestPointerLock;
    }
  }
  return true;
}'''


# Cloud games call navigator.keyboard.lock() while pointer lock is active, which
# makes Alt+Tab / Win / Ctrl disappear into the page. Report the lock as granted
# but leave the real keyboard with Windows. Disable with browser config
# 'fake_keyboard_lock': False.
FAKE_KEYBOARD_LOCK_JS = '''() => {
  const patch = (obj, name, value) => {
    try {
      Object.defineProperty(obj, name, {configurable: true, writable: true, value});
      return true;
    } catch (e) {
      try { obj[name] = value; return true; } catch (e2) { return false; }
    }
  };
  const apply = () => {
    const kb = navigator.keyboard;
    if (!kb) return false;
    const proto = Object.getPrototypeOf(kb) ||
      (typeof Keyboard !== 'undefined' ? Keyboard.prototype : null);
    if (!proto) return false;
    try { if (typeof kb.unlock === 'function') kb.unlock(); } catch (e) {}
    if (!window.__gpFakeKeyboardLock) {
      window.__gpFakeKeyboardLock = true;
      const realGetLayoutMap = typeof kb.getLayoutMap === 'function'
        ? kb.getLayoutMap.bind(kb) : null;
      patch(proto, 'lock', function () { return Promise.resolve(); });
      patch(proto, 'unlock', function () {});
      if (realGetLayoutMap) {
        patch(proto, 'getLayoutMap', function () { return realGetLayoutMap(); });
      }
      patch(kb, 'lock', function () { return Promise.resolve(); });
      patch(kb, 'unlock', function () {});
    }
    return true;
  };
  if (!apply() && document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', apply, {once: true});
  }
  return true;
}'''


# Remember when the page last had real pointer lock: Chromium may release it
# before the outer watchdog observes the window losing focus.
POINTER_LOCK_TRACKER_JS = '''() => {
  if (!window.__gpPointerLockTracker) {
    window.__gpPointerLockTracker = true;
    window.__okPointerLockedAt = document.pointerLockElement ? Date.now() : 0;
    document.addEventListener('pointerlockchange', () => {
      if (document.pointerLockElement) window.__okPointerLockedAt = Date.now();
    }, true);
  }
  return true;
}'''


class BrowserCaptureMethod(BaseCaptureMethod):
    """Run the target page in a Playwright-controlled system browser and capture it.

    Browser config keys (app config 'browser'):
        url: page to open.
        resolution: page viewport (width, height); default (1280, 720).
        channels: browsers to try in order; default ['msedge', 'chrome', 'chromium'].
        args: extra browser command-line arguments.
        navigation_timeout: seconds to wait for the page to load; default 60, 0 waits without limit.
        fake_pointer_lock: grant pointer lock requests without OS focus; default True.
        capture: 'wgc' (default) captures the browser window with Windows Graphics Capture.
            'webrtc' reads the decoded frames of the page's largest WebRTC <video> directly (or,
            when the page draws the stream on a canvas, the video track its peer connection
            receives), which keeps working while the window is minimized but captures only the
            video (page elements over or around it are black) and uses more CPU. While the page
            shows no such video, frames come from Playwright screenshots, which are slower.
    """
    name = "Browser Capture"
    description = "Capture from Browser using Playwright and Windows Graphics Capture"
    capture_mode = 'wgc'

    def __init__(self, config, exit_event, global_config=None):
        super().__init__()
        self.config = config
        self.exit_event = exit_event
        self.global_config = global_config
        self._audio_mute = None
        res = config.get('resolution', (1280, 720))
        self._size = (res[0], res[1])
        logger.info(f'BrowserCaptureMethod init {self._size}')
        self.playwright = None
        self.browser = None
        self.page = None
        self.latest_frame = None
        self.wgc_capture = None
        self.capture_mode = config.get('capture', 'wgc')
        # Detachable mode starts the system browser as an independent process
        # and drives it over CDP instead of letting Playwright own it. Only in
        # this mode can close() leave the browser running (keep_browser_on_close).
        self.detachable = bool(config.get('detachable', False))
        self.cdp_port = int(config.get('cdp_port', 19333))
        self.keep_browser_on_close = False
        self._cdp_browser = None
        self._close_lock = threading.Lock()
        # start_browser() 会被 MainThread(check_device_error)、RefreshAdb 的 do_refresh
        # 并发调用：不加锁会同时 launch/Popen 两次 Edge、互相 close 掉对方的 CDP 页面，
        # 最后挂到一个正在退出的旧窗口上导致 WGC 一直拿不到帧。
        self._start_lock = threading.Lock()
        self._webrtc = None
        self._tap_offset = (0.0, 0.0)
        self._next_tap_check = 0.0
        self._frame_source = None
        self._frame_lock = threading.Lock()
        self._loopback_origins = set()
        self.loop = asyncio.new_event_loop()
        self.loop_thread = threading.Thread(target=self._start_loop, daemon=True, name="PlaywrightLoop")
        self.loop_thread.start()

        self.hwnd = 0
        self.x_offset = 0
        self.y_offset = 0
        self.last_width = 0
        self.last_height = 0
        self.last_hwnd = 0
        self.exe_full_path = None

    def _start_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run_in_loop(self, coro):
        if self.loop.is_running():
            future = asyncio.run_coroutine_threadsafe(coro, self.loop)
            try:
                return future.result()
            except Exception as e:
                logger.error(f"Playwright execution error: {e}")
        return None

    async def _start_browser_async(self):
        # A start that fails part way (navigation timeout, window not found) must not leave a page
        # behind: connected() and start_browser() treat a live page as a started browser.
        try:
            await self._launch_browser_async()
        except Exception:
            await self._close_async(bool(self.keep_browser_on_close))
            if self.wgc_capture:
                self.wgc_capture.close()
                self.wgc_capture = None
            self.browser = None
            self.playwright = None
            self.page = None
            self._cdp_browser = None
            self.hwnd = 0
            # Wait for a failed detached Edge to actually release the CDP port,
            # otherwise the retry attaches to the dying instance and its window
            # handle goes stale (WGC then never receives frames).
            for _ in range(20):
                if not await asyncio.to_thread(self._cdp_endpoint_ready, self.cdp_port):
                    break
                await asyncio.sleep(0.25)
            raise

    @staticmethod
    def _cdp_endpoint_ready(port):
        try:
            with urllib.request.urlopen(
                f'http://127.0.0.1:{port}/json/version', timeout=1
            ) as response:
                return response.status == 200
        except Exception:
            return False

    def _find_browser_executable(self, channel):
        if channel == 'chromium':
            try:
                path = self.playwright.chromium.executable_path
                if path and os.path.isfile(path):
                    return path
            except Exception:
                pass
            return None
        exe_name = 'msedge.exe' if channel == 'msedge' else 'chrome.exe'
        try:
            import winreg

            app_paths = 'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\' + exe_name
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for sub in (app_paths, app_paths.replace('SOFTWARE\\', 'SOFTWARE\\WOW6432Node\\', 1)):
                    try:
                        with winreg.OpenKey(hive, sub) as key:
                            path = str(winreg.QueryValue(key, None)).strip('"')
                        if path and os.path.isfile(path):
                            return path
                    except OSError:
                        continue
        except Exception:
            pass
        vendor, folder = ('Microsoft', 'Edge') if channel == 'msedge' else ('Google', 'Chrome')
        for env in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
            base = os.environ.get(env)
            if not base:
                continue
            path = os.path.join(base, vendor, folder, 'Application', exe_name)
            if os.path.isfile(path):
                return path
        return None

    async def _launch_detached_browser_async(self, user_data_dir, width, height, args):
        """Start the system browser as its own process and attach over CDP.

        The browser is not owned by the Playwright driver, so disconnecting
        (or the engine process exiting) leaves the cloud game window open.
        """
        port = self.cdp_port
        endpoint = f'http://127.0.0.1:{port}'
        if not await asyncio.to_thread(self._cdp_endpoint_ready, port):
            profile = os.path.abspath(user_data_dir)
            os.makedirs(profile, exist_ok=True)
            common = [
                f'--user-data-dir={profile}',
                f'--remote-debugging-port={port}',
                '--no-first-run',
                '--no-default-browser-check',
                '--disable-background-networking',
                '--disable-breakpad',
                '--disable-component-update',
                '--disable-default-apps',
                '--disable-extensions',
                '--disable-sync',
                '--disable-search-engine-choice-screen',
                '--disable-session-crashed-bubble',
                '--hide-crash-restore-bubble',
                '--edge-skip-compat-layer-relaunch',
                '--enable-automation',
                *args,
                'about:blank',
            ]
            last_error = None
            for channel in self.config.get('channels', ['msedge', 'chrome', 'chromium']):
                exe = self._find_browser_executable(channel)
                if not exe:
                    continue
                logger.info(f'Launching detached browser with channel: {channel} ({exe})')
                try:
                    subprocess.Popen(
                        [exe, *common],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=(
                            getattr(subprocess, 'DETACHED_PROCESS', 0)
                            | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                        ),
                    )
                except OSError as error:
                    last_error = error
                    logger.warning(f'Failed to launch {channel}: {error}')
                    continue
                for _ in range(60):
                    if await asyncio.to_thread(self._cdp_endpoint_ready, port):
                        break
                    await asyncio.sleep(0.5)
                if await asyncio.to_thread(self._cdp_endpoint_ready, port):
                    break
                last_error = RuntimeError(f'{channel} CDP endpoint not ready on port {port}')
            else:
                raise Exception(f'Failed to launch system browser: {last_error}')
        self._cdp_browser = await self.playwright.chromium.connect_over_cdp(endpoint)
        contexts = self._cdp_browser.contexts
        self.browser = contexts[0] if contexts else await self._cdp_browser.new_context()
        logger.info(f'Attached to detached browser over CDP on port {port}')

    async def _launch_browser_async(self):
        from playwright.async_api import async_playwright
        self.playwright = await async_playwright().start()
        self._loopback_origins = set()

        width, height = self._size


        disable_features = ["CalculateNativeWinOcclusion"]
        if self.detachable:
            # 与 Playwright 自带启动参数保持一致，避免关闭/启动时丢 profile 或弹首次运行页。
            disable_features.extend([
                "AvoidUnnecessaryBeforeUnloadCheckSync",
                "BoundaryEventDispatchTracksNodeRemoval",
                "DestroyProfileOnBrowserClose",
                "DialMediaRouteProvider",
                "GlobalMediaControls",
                "HttpsUpgrades",
                "LensOverlay",
                "MediaRouter",
                "OptimizationHints",
                "PaintHolding",
                "RenderDocument",
                "ThirdPartyStoragePartitioning",
                "Translate",
                "AutoDeElevate",
            ])

        args = [
            f"--window-size={width},{height}",
            "--force-device-scale-factor=1",
            "--high-dpi-support=1",
            "--disable-infobars",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
        ]


        args.append(f"--disable-features={','.join(disable_features)}")
        args.extend(self.config.get('args', []))

        user_data_dir = os.path.join('cache', 'playwright')

        if self.detachable:
            await self._launch_detached_browser_async(user_data_dir, width, height, args)
        else:
            channels = self.config.get('channels', ['msedge', 'chrome', 'chromium'])
            for channel in channels:
                try:
                    logger.info(f'Attempting to launch persistent context with channel: {channel}')
                    self.browser = await self.playwright.chromium.launch_persistent_context(
                        user_data_dir=user_data_dir,
                        channel=channel,
                        headless=False,
                        args=args,
                        viewport={'width': width, 'height': height},
                        device_scale_factor=1
                    )
                    logger.info(f'Successfully launched {channel}')
                    break
                except Exception as e:
                    logger.warning(f"Failed to launch {channel}: {e}")

            if self.browser is None:
                raise Exception("Failed to launch system browser.")

        fake_pointer_lock = self.config.get('fake_pointer_lock', True)
        if fake_pointer_lock:
            await self.browser.add_init_script(script=f'({FAKE_POINTER_LOCK_JS})()')
        fake_keyboard_lock = self.config.get('fake_keyboard_lock', True)
        if fake_keyboard_lock:
            await self.browser.add_init_script(script=f'({FAKE_KEYBOARD_LOCK_JS})()')
        if self.capture_mode == 'webrtc':
            await self.browser.add_init_script(script=f'({PEER_CONNECTION_REGISTRY_JS})()')

        await asyncio.sleep(0.1)

        self.page = None
        url = self.config.get('url')

        if len(self.browser.pages) > 1:
            for p in self.browser.pages:
                if p.url == "about:blank":
                    try:
                        await p.close()
                    except:
                        pass

        if url:
            for p in self.browser.pages:
                logger.debug(f'BrowserCaptureMethod checking page: {p.url}')
                if p.url.rstrip('/') == url.rstrip('/'):
                    self.page = p
                    logger.info(f'Reusing existing page with URL: {p.url}')
                    break

        if self.page is None:
            if self.browser.pages:
                self.page = self.browser.pages[0]
            else:
                self.page = await self.browser.new_page()

            if url:
                # Cloud-game pages can keep loading past the navigation timeout;
                # the page and window are still usable, so continue instead of
                # aborting capture.
                try:
                    timeout = self.config.get('navigation_timeout', 60)
                    wait_until = self.config.get('navigation_wait_until', 'load')
                    await self.page.goto(
                        url, wait_until=wait_until, timeout=timeout * 1000
                    )
                except Exception as error:  # noqa: BLE001 - page stays usable
                    logger.warning(
                        f'BrowserCaptureMethod page.goto failed, continuing: {error}'
                    )

        if fake_pointer_lock:
            # A reused page loaded before the init script was registered.
            await self.page.evaluate(FAKE_POINTER_LOCK_JS)
        if fake_keyboard_lock:
            # A reused page may already hold a real keyboard lock.
            await self.page.evaluate(FAKE_KEYBOARD_LOCK_JS)
            logger.info('Browser keyboard lock disabled (system shortcuts stay with Windows)')
        if self.capture_mode == 'webrtc':
            # Connections a reused page already created stay unregistered until it reloads.
            await self.page.evaluate(PEER_CONNECTION_REGISTRY_JS)

        await self.page.bring_to_front()
        # With a locked window, size the native renderer before applying emulation.
        # Otherwise it can report the requested size even when partially clipped.
        lock_viewport = self.config.get('lock_viewport', False)
        if not lock_viewport:
            await self.page.set_viewport_size({'width': width, 'height': height})
        await self._enable_page_focus()

        for p in self.browser.pages:
            if p != self.page:
                try:
                    await p.close()
                except:
                    pass

        logger.info(f'BrowserCaptureMethod start browser {width, height} {url}')

        for _ in range(20):
            try:
                target_title = await self.page.title()
            except Exception as error:
                logger.debug(f'BrowserCaptureMethod page.title failed: {error}')
                target_title = ''
            if target_title:
                title_pattern = re.compile(re.escape(target_title))
                res = find_hwnd(title_pattern, ['chrome.exe', 'msedge.exe', 'chromium.exe'], width, height)
            else:
                res = (None, 0, None, 0, 0, 0, 0, [])
            if res[1] <= 0 and not lock_viewport:
                # Titles from cloud pages may be blank while loading. Fall back
                # to the largest Chromium window so WGC capture can still attach.
                res = find_hwnd(
                    None, ['chrome.exe', 'msedge.exe', 'chromium.exe'], width, height
                )
            if res[1] > 0:
                self.hwnd = res[1]
                self.exe_full_path = res[2]
                self.x_offset = res[3]
                self.y_offset = res[4]

                if not self.update_window_geometry():
                    await asyncio.sleep(0.1)
                    continue

                if lock_viewport:
                    await self.page.set_viewport_size({'width': width, 'height': height})
                logger.info(
                    f"Browser window '{target_title}' found: {self.hwnd} offsets: {self.x_offset},{self.y_offset} size: {self._size}")
                if self.capture_mode != 'webrtc':
                    self.wgc_capture = BrowserWGC(self)
                if getattr(self, 'global_config', None) is not None:
                    from gpcore.device.browser_audio import BrowserAudioMute
                    self._audio_mute = BrowserAudioMute(
                        self.page,
                        lambda: win32gui.GetForegroundWindow() == self.hwnd,
                        lambda: self.global_config.get_config('Basic Options').get(
                            'Mute Game while in Background'), self.exit_event)
                    self._audio_mute.start()
                return
            await asyncio.sleep(0.5)

        logger.warning('BrowserCaptureMethod could not attach to a Chromium window')

    async def _enable_page_focus(self):
        """Let the page act focused while its Edge window stays in the background."""
        page = self.page
        if page is None:
            return
        try:
            cdp = getattr(self, '_focus_cdp', None)
            if cdp is None or getattr(self, '_focus_cdp_page', None) is not page:
                cdp = await page.context.new_cdp_session(page)
                self._focus_cdp = cdp
                self._focus_cdp_page = page
            await cdp.send('Emulation.setFocusEmulationEnabled', {'enabled': True})
            try:
                await cdp.send('Page.setWebLifecycleState', {'state': 'active'})
            except Exception as error:
                logger.debug(f'Browser page lifecycle active failed: {error}')
            logger.info('Browser page focus emulation enabled (background input)')
        except Exception as error:
            logger.warning(f'Browser page focus emulation failed: {error}')
        try:
            await page.evaluate(POINTER_LOCK_TRACKER_JS)
        except Exception as error:
            logger.debug(f'Browser pointer lock tracker failed: {error}')

    def get_viewport_rect(self):
        """Return the visible page renderer's bounds in screen coordinates."""
        rects = []

        def collect(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd)
                    and win32gui.GetClassName(hwnd) == 'Chrome_RenderWidgetHostHWND'):
                left, top, right, bottom = win32gui.GetClientRect(hwnd)
                if right > left and bottom > top:
                    x, y = win32gui.ClientToScreen(hwnd, (left, top))
                    rects.append((x, y, x + right - left, y + bottom - top))
            return True

        win32gui.EnumChildWindows(self.hwnd, collect, None)
        return max(rects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=None)

    def update_window_geometry(self):
        lock_viewport = self.config.get('lock_viewport', False)
        if lock_viewport:
            if win32gui.IsIconic(self.hwnd):
                return False
            if win32gui.GetWindowLong(self.hwnd, win32con.GWL_STYLE) & win32con.WS_MAXIMIZE:
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
                return False
        viewport = self.get_viewport_rect()
        if viewport is None:
            return False
        client_x, client_y = win32gui.ClientToScreen(self.hwnd, (0, 0))
        self.x_offset = viewport[0] - client_x
        self.y_offset = viewport[1] - client_y
        width, height = self._size
        _, _, client_w, client_h = win32gui.GetClientRect(self.hwnd)
        delta_w = self.x_offset + width - client_w
        delta_h = self.y_offset + height - client_h
        if lock_viewport:
            # The renderer excludes all four browser borders, toolbars and infobars.
            # Playwright's emulated viewport alone does not resize this native area.
            delta_w = max(delta_w, width - (viewport[2] - viewport[0]))
            delta_h = max(delta_h, height - (viewport[3] - viewport[1]))
        else:
            delta_w = max(0, delta_w)
            delta_h = max(0, delta_h)
        if delta_w or delta_h:
            left, top, right, bottom = win32gui.GetWindowRect(self.hwnd)
            win32gui.SetWindowPos(self.hwnd, 0, 0, 0,
                                 right - left + delta_w, bottom - top + delta_h,
                                 win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
            return False
        return True

    async def _close_async(self, keep_browser=False):
        logger.info(f'BrowserCaptureMethod _close_async keep_browser={keep_browser}')
        if getattr(self, '_audio_mute', None) is not None:
            await self._audio_mute.close()
            self._audio_mute = None
        if self.detachable:
            cdp_browser = self._cdp_browser
            self._cdp_browser = None
            if keep_browser:
                # Only drop the DevTools connection; the detached Edge window
                # (the cloud game) keeps running on its own.
                if cdp_browser is not None:
                    try:
                        await cdp_browser.close()
                    except Exception:
                        pass
            else:
                closed = False
                if cdp_browser is not None:
                    try:
                        session = await cdp_browser.new_browser_cdp_session()
                        await session.send('Browser.close')
                        closed = True
                    except Exception as error:
                        logger.debug(f'BrowserCaptureMethod Browser.close failed: {error}')
                if not closed and self.page:
                    try:
                        await self.page.close()
                    except Exception:
                        pass
                if cdp_browser is not None:
                    try:
                        await cdp_browser.close()
                    except Exception:
                        pass
            if self.playwright:
                try:
                    await self.playwright.stop()
                except Exception:
                    pass
            return
        if self.page:
            try:
                await self.page.close()
            except:
                pass
        if self.browser:
            try:
                await self.browser.close()
            except:
                pass
        if self.playwright:
            try:
                await self.playwright.stop()
            except:
                pass

    def start_browser(self):
        if not windows_graphics_available():
            raise CaptureException("Windows Graphics Capture is not supported on this system.")
        with self._start_lock:
            if self.page is not None and not self.page.is_closed():
                if self.wgc_capture is not None and self.hwnd > 0:
                    return
                self.run_in_loop(self._reattach_window_async())
                return
            self.run_in_loop(self._start_browser_async())

    async def _reattach_window_async(self):
        """Re-attach WGC after the page stayed open but the window handle was lost."""
        await self._enable_page_focus()
        width, height = self._size
        for _ in range(20):
            try:
                target_title = await self.page.title()
            except Exception:
                target_title = ''
            res = (None, 0, None, 0, 0, 0, 0, [])
            if target_title:
                res = find_hwnd(
                    re.compile(re.escape(target_title)),
                    ['chrome.exe', 'msedge.exe', 'chromium.exe'],
                    width,
                    height,
                )
            if res[1] <= 0 and not self.config.get('lock_viewport', False):
                res = find_hwnd(
                    None, ['chrome.exe', 'msedge.exe', 'chromium.exe'], width, height
                )
            if res[1] > 0:
                self.hwnd = res[1]
                self.exe_full_path = res[2]
                self.x_offset = res[3]
                self.y_offset = res[4]
                if not self.update_window_geometry():
                    await asyncio.sleep(0.1)
                    continue
                if self.capture_mode != 'webrtc':
                    self.wgc_capture = BrowserWGC(self)
                logger.info(f'Browser window re-attached: {self.hwnd}')
                return
            await asyncio.sleep(0.5)
        logger.warning('BrowserCaptureMethod could not re-attach to a Chromium window')

    def close(self):
        with self._close_lock:
            keep_browser = bool(self.keep_browser_on_close)
            logger.info(f'BrowserCaptureMethod close browser keep_browser={keep_browser}')
            if self._webrtc is not None:
                self._webrtc.close()
                self._webrtc = None
            if self.wgc_capture:
                self.wgc_capture.close()
                self.wgc_capture = None

            if self.loop.is_running():
                self.run_in_loop(self._close_async(keep_browser))
                self.loop.call_soon_threadsafe(self.loop.stop)
            else:
                try:
                    if not self.loop.is_closed():
                        self.loop.run_until_complete(self._close_async(keep_browser))
                except Exception as e:
                    logger.warning(f"Failed to run _close_async in stopped loop: {e}")
                logger.info(f'BrowserCaptureMethod close not loop.is_running')

            self.browser = None
            self.playwright = None
            self.page = None
            self._cdp_browser = None
            self.latest_frame = None
            if self.loop_thread.is_alive():
                self.loop_thread.join(timeout=1)

            self.hwnd = 0
            self.last_hwnd = 0

    def do_get_frame(self):
        return self.do_get_frame_wait(0)

    def do_get_frame_wait(self, timeout):
        if self.exit_event.is_set():
            logger.info(f'BrowserCaptureMethod self.exit_event.is_set()')
            self.close()
            return None

        if self.page is None or self.page.is_closed():
            if self.loop.is_running() and self.page is None:
                pass
            elif self.page is not None:
                logger.warning('BrowserCaptureMethod page closed')
                self.page = None
                self.browser = None
                communicate.notification.emit('Paused because browser exited', None, True, True, "start", None, None)
            return None

        if self.capture_mode == 'webrtc':
            acquired = self._frame_lock.acquire(timeout=timeout) if timeout > 0 else self._frame_lock.acquire(False)
            if not acquired:
                raise CaptureBusyException('Browser capture is busy')
            try:
                return self._webrtc_or_screenshot_frame()
            finally:
                self._frame_lock.release()

        if self.wgc_capture:
            if not self.update_window_geometry():
                return None
            return self.wgc_capture.do_get_frame_wait(timeout)

        return None

    def _webrtc_or_screenshot_frame(self):
        frame, source = self._webrtc_frame(), 'WebRTC video'
        if frame is None:
            frame, source = self._screenshot_frame(), 'Playwright screenshot'
        if frame is not None and source != self._frame_source:
            logger.info(f'BrowserCaptureMethod capturing from {source}')
            self._frame_source = source
        return frame

    def _webrtc_frame(self):
        if self._webrtc is None:
            self._webrtc = WebRtcFrameReceiver()
        if time.monotonic() >= self._next_tap_check:
            # Also re-checks a running tap: the page may have replaced or moved its video.
            self._next_tap_check = time.monotonic() + TAP_CHECK_INTERVAL
            result, offset = self._run_quietly(self._install_tap_async()) or ('error', None)
            if result != 'ok':
                if result == 'ws-failed':
                    logger.warning('BrowserCaptureMethod page cannot connect to the WebRTC frame receiver; '
                                   f'retrying in {TAP_RETRY_AFTER_FAILURE}s')
                    self._next_tap_check = time.monotonic() + TAP_RETRY_AFTER_FAILURE
                self._webrtc.disconnect()
                return None
            self._tap_offset = offset
        message = self._webrtc.request()
        if message is None:
            return None
        status, frame, content_rect, element_rect = parse_message(message)
        if status == STATUS_ENDED:
            self._webrtc.disconnect()
            self._next_tap_check = 0.0
        if frame is None:
            return None
        return place_in_viewport(frame, content_rect, element_rect, self._size, self._tap_offset)

    async def _install_tap_async(self):
        """Stream from the largest live WebRTC video in any frame of the page.

        Returns ('ok', offset of that frame in the page), ('no-video', None) or ('ws-failed', None).
        """
        page = self.page
        frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame]
        result = 'no-video'
        for frame in frames:
            try:
                await self._allow_loopback_async(frame.url)
                status = await frame.evaluate(TAP_JS, {'wsUrl': self._webrtc.url})
                if status == 'ws-failed':
                    result = status
                if status != 'ok':
                    continue
                if frame == page.main_frame:
                    return 'ok', (0.0, 0.0)
                box = await (await frame.frame_element()).bounding_box()
                if box is not None:
                    return 'ok', (box['x'], box['y'])
            except Exception as e:
                logger.debug(f'WebRTC tap not installed in {frame.url}: {e}')
        return result, None

    async def _allow_loopback_async(self, url):
        """Let a public page reach the loopback frame receiver without Chrome's Local Network Access prompt."""
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https'):
            return
        origin = f'{parts.scheme}://{parts.netloc}'
        if origin in self._loopback_origins:
            return
        self._loopback_origins.add(origin)
        try:
            await self.browser.grant_permissions(['local-network-access'], origin=origin)
        except Exception as e:
            logger.info(f'BrowserCaptureMethod cannot grant local network access to {origin}: {e}')

    def _screenshot_frame(self):
        data = self._run_quietly(self.page.screenshot(type='png', timeout=SCREENSHOT_TIMEOUT_MS))
        if not data:
            return None
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)

    def _run_quietly(self, coro):
        """run_in_loop without error logs: frame polling failures are expected (navigation, minimized)."""
        if not self.loop.is_running():
            coro.close()
            return None
        try:
            return asyncio.run_coroutine_threadsafe(coro, self.loop).result(FRAME_SOURCE_TIMEOUT)
        except Exception as e:
            logger.debug(f'BrowserCaptureMethod frame source failed: {e}')
            return None

    def connected(self):
        connected = self.page is not None and not self.page.is_closed()
        return connected



class BrowserWindowAdapter:
    def __init__(self, capture):
        self.capture = capture

    @property
    def hwnd(self):
        return self.capture.hwnd

    @property
    def exists(self):
        return self.capture.connected() and self.capture.hwnd > 0

    @property
    def app_exit_event(self):
        return self.capture.exit_event

    @property
    def width(self):
        return self.capture.width

    @property
    def height(self):
        return self.capture.height

    @property
    def exe_full_path(self):
        return self.capture.exe_full_path

    @property
    def capture_target_signature(self):
        return (
            self.hwnd,
            self.width,
            self.height,
            self.capture.x_offset,
            self.capture.y_offset,
            self.capture.exe_full_path,
        )

    def get_abs_cords(self, x, y):
        try:
            return win32gui.ClientToScreen(
                self.capture.hwnd, (self.capture.x_offset + x, self.capture.y_offset + y))
        except:
            return x, y



class BrowserWGC(WindowsGraphicsCaptureMethod):

    def __init__(self, browser_method):
        self.browser_method = browser_method
        super().__init__(BrowserWindowAdapter(browser_method))

    def crop_image(self, frame):
        if frame is None:
            return None

        fh, fw = frame.shape[:2]
        target_w = int(getattr(self.hwnd_window, "width", 0) or 0)
        target_h = int(getattr(self.hwnd_window, "height", 0) or 0)
        if target_w <= 0 or target_h <= 0:
            return frame

        # WGC excludes the invisible resize borders, whereas renderer offsets
        # are relative to the native client area. Convert both to screen space.
        bounds = wintypes.RECT()
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            self.browser_method.hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds))
        if result != 0:
            return None
        screen_x, screen_y = self.hwnd_window.get_abs_cords(0, 0)
        x = screen_x - bounds.left
        y = screen_y - bounds.top
        if x < 0 or y < 0 or x + target_w > fw or y + target_h > fh:
            return None
        return frame[y:y + target_h, x:x + target_w]
