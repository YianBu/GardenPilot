"""Locate a supported game window and report its client geometry."""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass

import win32con
import win32gui
import win32process

from .games import GAMES, GameProfile, WUTHERING, get_game

GAME_EXE = WUTHERING.exe_names[0]
GAME_TITLE_HINTS = WUTHERING.title_hints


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


def find_game_window(profile: GameProfile | str | None = None) -> GameWindow | None:
    """Return the best window for *profile* (defaults to the first module)."""
    if isinstance(profile, str):
        profile = get_game(profile)
    profile = profile or WUTHERING
    candidates: list[tuple[int, GameWindow]] = []
    for hwnd, pid, title, class_name in _iter_windows():
        if pid == os.getpid() or title.startswith("GardenPilot"):
            continue
        exe = os.path.basename(_process_path(pid)).lower()
        score = profile.matches(exe, title, class_name)
        # A title hint alone (50) is too weak: unrelated tools often contain
        # names like "nte". Require the process name or the game window class
        # as well so other windows are not mistaken for a running game.
        if score <= 50:
            continue
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        if right < 320 or bottom < 180:
            continue
        candidates.append(
            (score + right * bottom // 1_000_000, GameWindow(hwnd, pid, title, class_name))
        )

    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def find_window_by_exe(
    exe_names: tuple[str, ...] | list[str], min_width: int = 200, min_height: int = 120
) -> GameWindow | None:
    """Return the largest visible window owned by one of *exe_names*."""
    wanted = {str(name).lower() for name in exe_names if name}
    if not wanted:
        return None
    candidates: list[tuple[int, GameWindow]] = []
    for hwnd, pid, title, class_name in _iter_windows():
        if pid == os.getpid() or title.startswith("GardenPilot"):
            continue
        exe = os.path.basename(_process_path(pid)).lower()
        if exe not in wanted:
            continue
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        if right < min_width or bottom < min_height:
            continue
        candidates.append((right * bottom, GameWindow(hwnd, pid, title, class_name)))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def detect_running_games() -> dict[str, GameWindow]:
    """Return the running games keyed by module key."""
    found: dict[str, GameWindow] = {}
    for game in GAMES:
        window = find_game_window(game)
        if window is not None:
            found[game.key] = window
    return found
