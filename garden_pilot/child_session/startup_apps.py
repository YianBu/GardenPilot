"""Keep the configured startup apps out of the Windows child session."""

from __future__ import annotations

import os
import threading

from . import config, win_api

_ERROR_REPORTERS = {"werfault.exe", "werfaultsecure.exe"}
_ERROR_SUFFIXES = (
    " - application error", " - system error", " has stopped working",
    " - 应用程序错误", " - 系统错误", "已停止工作",
)


class StartupAppCleanup:
    def __init__(self, session: int, log) -> None:
        self._session = session
        self._log = log
        self._lock = threading.Lock()
        self._denied: set[int] = set()
        self._scan_failed = False

    def sweep(self) -> None:
        with self._lock:
            names = {name.casefold() for name in config.load_settings()["close_apps"]}
            try:
                if names:
                    self._close_matches(names)
                else:
                    self._denied.clear()
                self._scan_failed = False
            except (OSError, ImportError) as exc:
                if not self._scan_failed:
                    self._log(f"警告：子会话启动程序清理暂时不可用（{type(exc).__name__}）。")
                    self._scan_failed = True

    def _close_matches(self, names: set[str]) -> None:
        import psutil

        reporters: set[int] = set()
        denied: set[int] = set()
        for proc in psutil.process_iter(["name"]):
            name = (proc.info["name"] or "").casefold()
            if name not in names and name not in _ERROR_REPORTERS:
                continue
            if proc.pid == os.getpid() or win_api.process_session_id(proc.pid) != self._session:
                continue
            if name in _ERROR_REPORTERS:
                reporters.add(proc.pid)
                continue
            try:
                proc.kill()
                self._log(f"子会话已关闭启动程序 {name}（PID {proc.pid}）。")
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                denied.add(proc.pid)
                if proc.pid not in self._denied:
                    self._log(f"警告：子会话无权限关闭 {name}（PID {proc.pid}），请检查运行器的管理员设置。")
        self._denied = denied
        if reporters:
            self._close_error_dialogs(names, reporters)

    def _close_error_dialogs(self, names: set[str], reporters: set[int]) -> None:
        import pywintypes
        import win32con
        import win32gui
        import win32process

        titles = set(names)
        titles.update(name.removesuffix(".exe") for name in names)
        if "memreduct.exe" in names:
            titles.add("mem reduct")

        def close_dialog(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd) or win32gui.GetClassName(hwnd) != "#32770":
                    return
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid not in reporters:
                    return
                title = win32gui.GetWindowText(hwnd).strip().casefold()
                if any(title.endswith(suffix) and title.removesuffix(suffix).rstrip() in titles
                       for suffix in _ERROR_SUFFIXES):
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    self._log("子会话已请求关闭名单内启动程序的异常弹窗。")
            except pywintypes.error:
                return  # 窗口可能在枚举期间退出。

        try:
            win32gui.EnumWindows(close_dialog, None)
        except pywintypes.error:
            pass
