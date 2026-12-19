"""二重螺旋（DNA）· 引擎使用的轻量无界面应用对象。

gpcore expects config['my_app'] to provide a few services that the ported
tasks use: a shared frame slot, a thread pool for the fidget worker and a
stop hook. The desktop project used a Qt Globals object; in GardenPilot
those tasks run headless, so this stays Qt-free.
"""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import time

logger = logging.getLogger(__name__)


class DnaApp:
    def __init__(self, exit_event=None) -> None:
        self.exit_event = exit_event
        self.shared_frame = None
        self.thread_pool_executor = None
        self._max_workers = 0
        self.thread_pool_exit_event = threading.Event()

    def get_thread_pool_executor(self, max_workers: int = 6):
        if (
            self.thread_pool_executor is not None
            and max_workers > self._max_workers
        ):
            logger.info(
                "thread pool max_workers not enough, reset %s -> %s",
                self._max_workers,
                max_workers,
            )
            self.shutdown_thread_pool_executor()
        if self.thread_pool_executor is None:
            self.thread_pool_exit_event.clear()
            self.thread_pool_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=max_workers
            )
            self._max_workers = max_workers
        return self.thread_pool_executor

    def shutdown_thread_pool_executor(self) -> None:
        if self.thread_pool_executor is not None:
            self.thread_pool_exit_event.set()
            self.thread_pool_executor.shutdown(wait=False, cancel_futures=True)
            self.thread_pool_executor = None
            self._max_workers = 0

    def submit_periodic_task(self, delay, task, *args, **kwargs) -> None:
        executor = self.get_thread_pool_executor()

        def loop_wrapper() -> None:
            while not self.thread_pool_exit_event.is_set():
                should_stop = False
                try:
                    if task(*args, **kwargs) is False:
                        should_stop = True
                except Exception as error:  # noqa: BLE001 - keep the loop alive
                    logger.error("periodic task failed: %s", error)
                if should_stop:
                    break
                if self.thread_pool_exit_event.wait(timeout=delay):
                    break

        executor.submit(loop_wrapper)

    def stop(self) -> None:
        self.shutdown_thread_pool_executor()

    def get_overlay_view(self):
        return None


def browser_resolution_lock(target, interval: float = 2.0, tolerance: int = 2):
    """Return a starter that keeps the Playwright Edge window at target size.

    Without this the browser writes a manually resized window back into its
    capture size and the game stays at the smaller resolution. Minimised
    windows are left alone; maximised windows are restored first.
    """

    def start(capture) -> threading.Event:
        stop_event = threading.Event()

        def tick() -> None:
            import win32con
            import win32gui

            from gpcore.device.capture_methods.browser import BrowserCaptureMethod
            from gpcore.util.window import find_hwnd

            if not isinstance(capture, BrowserCaptureMethod):
                return
            hwnd = getattr(capture, "hwnd", 0)
            if not hwnd or not getattr(capture, "wgc_capture", None):
                return
            if not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
                return
            if win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & win32con.WS_MAXIMIZE:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)
            result = find_hwnd(
                None,
                ["chrome.exe", "msedge.exe", "chromium.exe"],
                target[0],
                target[1],
                selected_hwnd=hwnd,
            )
            if not result or not result[1]:
                return
            _, found_hwnd, _, _, _, real_w, real_h, _ = result
            if found_hwnd != hwnd or real_w <= 10 or real_h <= 10:
                return
            if (
                abs(real_w - target[0]) <= tolerance
                and abs(real_h - target[1]) <= tolerance
            ):
                return
            rect = win32gui.GetWindowRect(hwnd)
            outer_w, outer_h = rect[2] - rect[0], rect[3] - rect[1]
            new_w = outer_w + (target[0] - real_w)
            new_h = outer_h + (target[1] - real_h)
            logger.info(
                "云游戏窗口被改成了 %sx%s，锁回 %sx%s",
                real_w, real_h, target[0], target[1],
            )
            win32gui.SetWindowPos(
                hwnd, 0, 0, 0, new_w, new_h,
                win32con.SWP_NOMOVE
                | win32con.SWP_NOZORDER
                | win32con.SWP_NOACTIVATE,
            )

        def run() -> None:
            while not stop_event.wait(interval):
                try:
                    tick()
                except Exception as error:  # noqa: BLE001 - keep locking
                    logger.debug("browser resolution lock failed: %s", error)

        threading.Thread(
            target=run, daemon=True, name="DnaBrowserResolutionLock"
        ).start()
        return stop_event

    return start
