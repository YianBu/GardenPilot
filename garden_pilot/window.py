"""Locate a supported game window and report its client geometry."""

from __future__ import annotations

import ctypes
import os
import time
from dataclasses import dataclass
from typing import Callable

import win32con
import win32gui
import win32process

from .games import GAMES, WW, GameProfile, get_game

GAME_EXE = WW.exe_names[0]
GAME_TITLE_HINTS = WW.title_hints


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class GameWindow:
    hwnd: int
    pid: int
    title: str
    class_name: str

    @property
    def valid(self) -> bool:
        return bool(self.hwnd) and bool(win32gui.IsWindow(self.hwnd))

    def window_rect(self) -> tuple[int, int, int, int]:
        left, top, right, bottom = win32gui.GetWindowRect(self.hwnd)
        return left, top, right - left, bottom - top

    def client_rect(self) -> tuple[int, int]:
        _, _, right, bottom = win32gui.GetClientRect(self.hwnd)
        return int(right), int(bottom)

    def client_offset(self) -> tuple[int, int]:
        left, top, _, _ = self.window_rect()
        client_x, client_y = win32gui.ClientToScreen(self.hwnd, (0, 0))
        return int(client_x - left), int(client_y - top)

    def resize_client(self, width: int, height: int, settle: float = 0.6) -> bool:
        """Resize the outer window so the client area becomes *width* x *height*."""
        width, height = int(width), int(height)
        if self.client_rect() == (width, height):
            return True
        try:
            # Maximized windows ignore SetWindowPos until they are restored;
            # borderless fullscreen games usually start maximized on a 2K desktop.
            if win32gui.IsIconic(self.hwnd) or win32gui.IsZoomed(self.hwnd):
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)
            for _ in range(2):
                if self.client_rect() == (width, height):
                    return True
                left, top, window_width, window_height = self.window_rect()
                client_width, client_height = self.client_rect()
                border_x = max(0, window_width - client_width)
                border_y = max(0, window_height - client_height)
                win32gui.SetWindowPos(
                    self.hwnd,
                    0,
                    int(left),
                    int(top),
                    width + border_x,
                    height + border_y,
                    win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                )
                deadline = time.time() + max(0.2, settle)
                while time.time() < deadline:
                    if self.client_rect() == (width, height):
                        return True
                    time.sleep(0.1)
                if not win32gui.IsZoomed(self.hwnd):
                    break
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)
        except Exception:
            return False
        return self.client_rect() == (width, height)


def _process_path(pid: int) -> str:
    process_handle = None
    try:
        process_handle = win32process.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid
        )
        return win32process.GetModuleFileNameEx(process_handle, 0) or ""
    except Exception:
        return ""
    finally:
        if process_handle:
            try:
                win32process.CloseHandle(process_handle)
            except Exception:
                pass


def _iter_windows():
    windows: list[tuple[int, int, str, str]] = []

    def collect(hwnd: int, _param) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        class_name = win32gui.GetClassName(hwnd)
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if title or class_name:
            windows.append((hwnd, pid, title, class_name))
        return True

    win32gui.EnumWindows(collect, None)
    return windows


# 窗口枚举结果短 TTL 缓存；进程名按 pid 缓存更久，避免每次查询都对所有窗口 OpenProcess。
_WINDOW_CACHE_TTL = 0.4
_PROCESS_NAME_TTL = 5.0
_windows_cache: tuple[float, list[tuple[int, int, str, str]]] | None = None
_process_name_cache: dict[int, tuple[float, str]] = {}


def _process_name(pid: int) -> str:
    if not pid:
        return ""
    now = time.monotonic()
    cached = _process_name_cache.get(pid)
    if cached is not None and now - cached[0] < _PROCESS_NAME_TTL:
        return cached[1]
    name = os.path.basename(_process_path(pid)).lower()
    _process_name_cache[pid] = (now, name)
    if len(_process_name_cache) > 2048:
        expired = [
            key
            for key, (stamp, _name) in _process_name_cache.items()
            if now - stamp >= _PROCESS_NAME_TTL
        ]
        for key in expired:
            _process_name_cache.pop(key, None)
    return name


def _windows_snapshot(force: bool = False) -> list[tuple[int, int, str, str]]:
    global _windows_cache
    now = time.monotonic()
    if (
        not force
        and _windows_cache is not None
        and now - _windows_cache[0] < _WINDOW_CACHE_TTL
    ):
        return _windows_cache[1]
    windows = _iter_windows()
    _windows_cache = (now, windows)
    return windows


def _collect_game_candidates(
    profile: GameProfile, windows
) -> list[tuple[int, GameWindow]]:
    candidates: list[tuple[int, GameWindow]] = []
    for hwnd, pid, title, class_name in windows:
        if pid == os.getpid() or title.startswith("GardenPilot"):
            continue
        if not win32gui.IsWindow(hwnd):
            continue
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        if right < 320 or bottom < 180:
            continue
        exe = _process_name(pid)
        score = profile.matches(exe, title, class_name)
        # A title hint alone (50) is too weak: unrelated tools often contain
        # names like "nte". Require the process name or the game window class
        # as well so other windows are not mistaken for a running game.
        if score <= 50:
            continue
        candidates.append(
            (score + right * bottom // 1_000_000, GameWindow(hwnd, pid, title, class_name))
        )
    return candidates


def find_game_window(profile: GameProfile | str | None = None) -> GameWindow | None:
    """Return the best window for *profile* (defaults to the first module)."""
    if isinstance(profile, str):
        profile = get_game(profile)
    profile = profile or WW
    candidates = _collect_game_candidates(profile, _windows_snapshot())
    if not candidates:
        # Snapshot may predate a window that just appeared; re-enumerate once
        # (process names stay cached, so this is still cheap).
        candidates = _collect_game_candidates(profile, _windows_snapshot(force=True))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def ensure_game_window_size(
    profile: GameProfile | str,
    on_log: Callable[[str], None] | None = None,
    settle: float = 0.6,
) -> bool:
    """把已存在的游戏窗口客户区调整到 ``GameProfile.screen``。

    窗口不存在时返回 False（由调用方决定是否等待游戏启动）。
    """
    if isinstance(profile, str):
        profile = get_game(profile)
    window = find_game_window(profile)
    if window is None:
        return False

    def log(message: str) -> None:
        if on_log is not None:
            on_log(message)

    target_width, target_height = int(profile.screen[0]), int(profile.screen[1])
    try:
        current = window.client_rect()
        if current == (target_width, target_height):
            return True
        log(
            f"{profile.name}窗口当前 {current[0]}x{current[1]}，"
            f"正在调整为 {target_width}x{target_height}…"
        )
        if window.resize_client(target_width, target_height, settle=settle):
            log(f"{profile.name}窗口已固定为 {target_width}x{target_height}。")
            return True
    except Exception:
        return False
    log(
        f"警告：{profile.name}窗口未能调整到 {target_width}x{target_height}，"
        "如果游戏是无边框全屏，请先在游戏内改成窗口化。"
    )
    return False


def find_window_by_exe(
    exe_names: tuple[str, ...] | list[str], min_width: int = 200, min_height: int = 120
) -> GameWindow | None:
    """Return the largest visible window owned by one of *exe_names*."""
    wanted = {str(name).lower() for name in exe_names if name}
    if not wanted:
        return None

    def collect(windows) -> list[tuple[int, GameWindow]]:
        found: list[tuple[int, GameWindow]] = []
        for hwnd, pid, title, class_name in windows:
            if pid == os.getpid() or title.startswith("GardenPilot"):
                continue
            if not win32gui.IsWindow(hwnd):
                continue
            _, _, right, bottom = win32gui.GetClientRect(hwnd)
            if right < min_width or bottom < min_height:
                continue
            exe = _process_name(pid)
            if exe not in wanted:
                continue
            found.append((right * bottom, GameWindow(hwnd, pid, title, class_name)))
        return found

    candidates = collect(_windows_snapshot())
    if not candidates:
        candidates = collect(_windows_snapshot(force=True))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def detect_running_games() -> dict[str, GameWindow]:
    """Return the running games keyed by module key."""
    found: dict[str, GameWindow] = {}
    best_scores: dict[str, int] = {}
    for hwnd, pid, title, class_name in _windows_snapshot():
        if pid == os.getpid() or title.startswith("GardenPilot"):
            continue
        if not win32gui.IsWindow(hwnd):
            continue
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        if right < 320 or bottom < 180:
            continue
        exe = _process_name(pid)
        for game in GAMES:
            score = game.matches(exe, title, class_name)
            if score <= 50:
                continue
            weight = score + right * bottom // 1_000_000
            if weight > best_scores.get(game.key, -1):
                best_scores[game.key] = weight
                found[game.key] = GameWindow(hwnd, pid, title, class_name)
    return found
