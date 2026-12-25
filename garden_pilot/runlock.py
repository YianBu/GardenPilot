"""Cross-process run lock used to serialize scheduled auto runs."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import win32con
import win32gui
import win32process

MUTEX_NAME = "Local\\GardenPilot.AutoRun"
INSTANCE_MUTEX_NAME = "Local\\GardenPilot.Instance"
MAIN_WINDOW_TITLE = "GardenPilot · 二游自动化小助手"
SHOW_MAIN_WINDOW = win32gui.RegisterWindowMessage("GardenPilot.ShowMainWindow")
WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.ReleaseMutex.argtypes = (wintypes.HANDLE,)
_kernel32.ReleaseMutex.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
_kernel32.CloseHandle.restype = wintypes.BOOL


class AutoRunLock:
    """A named mutex that lives only for one automatic run."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self.name = name
        self.handle = None
        self.owned = False

    def _ensure_handle(self) -> None:
        if self.handle is not None:
            return
        self.handle = _kernel32.CreateMutexW(None, False, self.name)
        if not self.handle:
            error = ctypes.get_last_error()
            raise OSError(error, f"CreateMutexW failed ({error})")

    def try_acquire(self) -> bool:
        """Try to own the lock without blocking."""
        self._ensure_handle()
        result = int(_kernel32.WaitForSingleObject(self.handle, 0))
        if result in (WAIT_OBJECT_0, WAIT_ABANDONED):
            self.owned = True
            return True
        return False

    def release(self) -> None:
        """Release ownership (if held) and close the handle."""
        handle = self.handle
        if handle is None:
            return
        try:
            if self.owned:
                _kernel32.ReleaseMutex(handle)
        finally:
            self.owned = False
            self.handle = None
            _kernel32.CloseHandle(handle)

    def close(self) -> None:
        self.release()


class SingleInstance:
    """Keep one GardenPilot process per interactive session.

    Scheduled wake-ups can start GardenPilot while the tray copy is already
    running.  The second process must exit instead of creating another tray
    icon and a second plan dispatcher.
    """

    @staticmethod
    def show_existing_window() -> bool:
        """手动再次启动时唤出同一会话的主窗口，允许首个实例完成初始化。"""
        for _ in range(30):
            hwnd = win32gui.FindWindow(None, MAIN_WINDOW_TITLE)
            if hwnd:
                break
            time.sleep(0.1)
        else:
            return False
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            user32 = ctypes.windll.user32
            user32.AllowSetForegroundWindow(pid)
            handled = ctypes.c_size_t()
            if not user32.SendMessageTimeoutW(
                wintypes.HWND(hwnd), SHOW_MAIN_WINDOW, 0, 0, win32con.SMTO_ABORTIFHUNG,
                2000, ctypes.byref(handled),
            ):
                return False
            if handled.value:
                return True
            # 兼容仍运行着旧版代码的托盘实例。
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return bool(win32gui.IsWindowVisible(hwnd))
        except (OSError, win32gui.error):
            return False

    def __init__(self, name: str = INSTANCE_MUTEX_NAME) -> None:
        self.name = name
        self.handle = None
        self.owned = False

    def acquire(self, wait_ms: int = 0) -> bool:
        if self.handle is not None:
            return self.owned
        handle = _kernel32.CreateMutexW(None, False, self.name)
        if not handle:
            error = ctypes.get_last_error()
            raise OSError(error, f"CreateMutexW failed ({error})")
        result = int(_kernel32.WaitForSingleObject(handle, max(0, int(wait_ms))))
        if result in (WAIT_OBJECT_0, WAIT_ABANDONED):
            self.handle = handle
            self.owned = True
            return True
        _kernel32.CloseHandle(handle)
        return False

    def release(self) -> None:
        handle = self.handle
        if handle is None:
            return
        try:
            if self.owned:
                _kernel32.ReleaseMutex(handle)
        finally:
            self.owned = False
            self.handle = None
            _kernel32.CloseHandle(handle)
