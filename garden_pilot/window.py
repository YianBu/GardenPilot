"""Locate a supported game window and report its client geometry."""

from __future__ import annotations

import ctypes
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable

import pywintypes
import win32con
import win32gui
import win32process
from winerror import ERROR_NO_MORE_FILES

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


def _is_zoomed(hwnd: int) -> bool:
    """pywin32 的 win32gui 没有 IsZoomed，直接问 user32。"""
    try:
        return bool(ctypes.windll.user32.IsZoomed(hwnd))
    except Exception:
        return False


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

    def _show_title_bar(self) -> bool:
        """给无边框全屏窗口补上标题栏，让它能接受 SetWindowPos。

        与内置引擎 ``gpcore.util.window.show_title_bar`` 同一做法：无边框全屏的
        Unreal 窗口是 WS_POPUP 且没有 WS_CAPTION，外部调 SetWindowPos 会被游戏
        立刻改回显示器尺寸；先把它变成带标题栏的窗口再调尺寸才会生效。
        """
        try:
            style = win32gui.GetWindowLong(self.hwnd, win32con.GWL_STYLE)
            if style & win32con.WS_CAPTION and not style & win32con.WS_POPUP:
                return True
            new_style = (style | win32con.WS_CAPTION) & ~win32con.WS_POPUP
            win32gui.SetWindowLong(self.hwnd, win32con.GWL_STYLE, new_style)
            win32gui.SetWindowPos(
                self.hwnd,
                0,
                0,
                0,
                0,
                0,
                win32con.SWP_FRAMECHANGED
                | win32con.SWP_NOMOVE
                | win32con.SWP_NOSIZE
                | win32con.SWP_NOZORDER
                | win32con.SWP_NOACTIVATE,
            )
            time.sleep(0.05)
            updated = win32gui.GetWindowLong(self.hwnd, win32con.GWL_STYLE)
            return bool(updated & win32con.WS_CAPTION)
        except Exception:
            return False

    def resize_client(self, width: int, height: int, settle: float = 0.6) -> bool:
        """Resize the outer window so the client area becomes *width* x *height*."""
        width, height = int(width), int(height)
        if self.client_rect() == (width, height):
            return True
        _watch_log(
            f"resize_client 开始 hwnd={self.hwnd} 目标={width}x{height} "
            f"客户区={self.client_rect()} 外框={self.window_rect()} "
            f"最大化={_is_zoomed(self.hwnd)}"
        )
        try:
            # Maximized windows ignore SetWindowPos until they are restored;
            # borderless fullscreen games usually start maximized on a 2K desktop.
            if win32gui.IsIconic(self.hwnd) or _is_zoomed(self.hwnd):
                win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)
            # 先按引擎做法把无边框全屏窗口变成带标题栏的窗口，否则外部
            # SetWindowPos 会被游戏当成无边框全屏重置回 2560x1440。
            self._show_title_bar()
            for _ in range(3):
                if self.client_rect() == (width, height):
                    return True
                left, top, window_width, window_height = self.window_rect()
                client_width, client_height = self.client_rect()
                border_x = max(0, window_width - client_width)
                border_y = max(0, window_height - client_height)
                # 客户区居中到所在显示器：1920x1080 屏幕上的 1920x1080 客户区会落到
                # 外框 (-8,-31)，与游戏自身的无边框位置一致；否则保留原 left/top 会把
                # 加框窗口顶出屏幕，引擎的「窗口在屏幕范围内」检查（±20 像素）不过。
                try:
                    import win32api

                    offset_x, offset_y = self.client_offset()
                    monitor = win32api.MonitorFromWindow(self.hwnd, 2)
                    mon_left, mon_top, mon_right, mon_bottom = win32api.GetMonitorInfo(monitor)["Monitor"]
                    left = mon_left + (mon_right - mon_left - width) // 2 - offset_x
                    top = mon_top + (mon_bottom - mon_top - height) // 2 - offset_y
                except Exception:
                    pass
                try:
                    win32gui.SetWindowPos(
                        self.hwnd,
                        0,
                        int(left),
                        int(top),
                        width + border_x,
                        height + border_y,
                        win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                    )
                except Exception:
                    pass
                deadline = time.time() + max(0.2, settle)
                while time.time() < deadline:
                    if self.client_rect() == (width, height):
                        return True
                    time.sleep(0.1)
                if _is_zoomed(self.hwnd):
                    win32gui.ShowWindow(self.hwnd, win32con.SW_RESTORE)
                    time.sleep(0.2)
                self._show_title_bar()
                time.sleep(0.1)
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


def enumerate_top_level_windows(visit) -> None:
    try:
        win32gui.EnumWindows(visit, None)
    except pywintypes.error as exc:
        # An unattended Windows session can have no desktop windows.
        if exc.winerror != ERROR_NO_MORE_FILES:
            raise


def _iter_windows():
    own_pid = os.getpid()
    windows: list[tuple[int, int, str, str]] = []

    def collect(hwnd: int, _param) -> bool:
        try:
            if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if not pid or pid == own_pid:
                return True
            title = win32gui.GetWindowText(hwnd)
            class_name = win32gui.GetClassName(hwnd)
        except (pywintypes.error, OSError):
            return True
        if title or class_name:
            windows.append((hwnd, pid, title, class_name))
        return True

    enumerate_top_level_windows(collect)
    return windows


# 窗口枚举结果短 TTL 缓存；进程名按 pid 缓存更久，避免每次查询都对所有窗口 OpenProcess。
_WINDOW_CACHE_TTL = 0.4
_PROCESS_NAME_TTL = 5.0
_windows_cache: tuple[float, list[tuple[int, int, str, str]]] | None = None
_process_name_cache: dict[int, tuple[float, str]] = {}
# _WINDOW_CACHE_LOCK 仅用于保护窗口缓存读写，不能在跨窗口枚举时持有，避免读取本进程窗口标题时与 UI 主线程互相等待
_WINDOW_CACHE_LOCK = threading.RLock()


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
    with _WINDOW_CACHE_LOCK:
        now = time.monotonic()
        cache = _windows_cache
    if cache is not None and not force and now - cache[0] < _WINDOW_CACHE_TTL:
        return cache[1]

    scan_start = now
    windows = _iter_windows()

    with _WINDOW_CACHE_LOCK:
        if _windows_cache is None or scan_start >= _windows_cache[0]:
            _windows_cache = (scan_start, windows)
        return _windows_cache[1]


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
        _watch_log(
            f"ensure_game_window_size {profile.name} 目标={target_width}x{target_height} "
            f"客户区={current} 外框={window.window_rect()} 最大化={_is_zoomed(window.hwnd)}"
        )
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


def _watch_log(message: str) -> None:
    """盯窗线程的诊断日志：Qt 信号只在工作线程直连送达，跨线程记录写文件。"""
    try:
        from .paths import LOG_DIR

        with (LOG_DIR / "window_watch.log").open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except Exception:
        pass


def watch_game_window_size(
    profile: GameProfile | str,
    on_log: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
    interval: float = 0.5,
) -> None:
    """运行期间持续把游戏窗口客户区拉回 ``GameProfile.screen``。

    游戏在登录/读图/切场景后会按自身显示设置把窗口改回 2K（2560x1440），
    只在任务开始时调一次不够；这里定时检查，失败只警告一次并放慢重试。
    """
    if isinstance(profile, str):
        profile = get_game(profile)
    target_width, target_height = int(profile.screen[0]), int(profile.screen[1])
    warned = False
    last_state = None
    while stop_event is None or not stop_event.is_set():
        wait = interval
        try:
            window = find_game_window(profile)
            if window is not None and win32gui.IsWindowVisible(window.hwnd):
                try:
                    rect = window.window_rect()
                    state = (window.hwnd, window.client_rect(), rect, _is_zoomed(window.hwnd),
                             bool(win32gui.IsIconic(window.hwnd)))
                except Exception:
                    state = None
                if state is not None and state != last_state:
                    last_state = state
                    try:
                        style = win32gui.GetWindowLong(window.hwnd, win32con.GWL_STYLE)
                    except Exception:
                        style = 0
                    message = (
                        f"{profile.name}窗口状态 {state[1][0]}x{state[1][1]}"
                        f"（外框 {state[2][2]}x{state[2][3]} @ {state[2][0]},{state[2][1]}，"
                        f"最大化={'是' if state[3] else '否'}，最小化={'是' if state[4] else '否'}，"
                        f"style=0x{style:08X}）"
                    )
                    if on_log is not None:
                        on_log(message)
                    _watch_log(message)
                if window.client_rect() != (target_width, target_height):
                    try:
                        before = window.client_rect()
                        ok = window.resize_client(target_width, target_height)
                        _watch_log(
                            f"{profile.name}盯窗调整 {before[0]}x{before[1]} → "
                            f"{window.client_rect()[0]}x{window.client_rect()[1]} ok={ok}"
                        )
                    except Exception as exc:
                        ok = False
                        _watch_log(f"{profile.name}盯窗调整异常：{exc!r}")
                    if ok:
                        if on_log is not None:
                            on_log(
                                f"{profile.name}窗口已固定为 {target_width}x{target_height}。"
                            )
                        warned = False
                    elif not warned:
                        if on_log is not None:
                            on_log(
                                f"警告：{profile.name}窗口未能调整到 "
                                f"{target_width}x{target_height}，"
                                "如果游戏是无边框全屏，请先在游戏内改成窗口化。"
                            )
                        warned = True
                        wait = 2.0
        except Exception:
            pass
        if stop_event is not None:
            stop_event.wait(wait)
        else:
            time.sleep(wait)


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
