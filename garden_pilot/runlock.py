"""Cross-process run lock used to serialize scheduled auto runs."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

MUTEX_NAME = "Local\\GardenPilot.AutoRun"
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
