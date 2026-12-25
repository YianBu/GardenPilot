"""鸣潮（WW）· 通过库洛官方启动器启动游戏并点击「进入游戏」。"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Callable

import psutil
import win32con
import win32gui
import win32process

from ..capture import create_capture
from ..game_paths import find_wuthering_kuro_launcher
from ..input import GameInput
from ..ocr import TextRecognizer
from ..window import GameWindow, find_game_window, find_window_by_exe

LAUNCHER_EXES = ("launcher_main.exe", "launcher.exe", "launcher_updater.exe")
LAUNCHER_TITLE = "库洛游戏"
START_TEXTS = ("进入游戏", "开始游戏", "启动游戏", "进入遊戲", "開始遊戲", "啟動遊戲", "Start Game")
UPDATE_TEXTS = ("更新", "下载", "下載", "校验", "校驗", "正在更新", "Update", "Download")
# 「进入游戏」按钮固定在启动器窗口右下角。
BUTTON_BOX = (0.55, 0.72, 1.0, 1.0)
CLICK_COOLDOWN = 8.0
NOTICE_INTERVAL = 15.0
# 点击「进入游戏」后等待游戏窗口出现的上限（秒）。
GAME_WINDOW_TIMEOUT = 120.0


def find_launcher_window() -> GameWindow | None:
    """Return the Kuro launcher window, including minimized/hidden-to-tray ones."""
    window = find_window_by_exe(LAUNCHER_EXES, min_width=320, min_height=200)
    if window is not None:
        return window
    candidates: list[tuple[int, GameWindow]] = []

    def collect(hwnd, _param):
        title = win32gui.GetWindowText(hwnd)
        if not title:
            return True
        class_name = win32gui.GetClassName(hwnd)
        if LAUNCHER_TITLE not in title and not class_name.startswith("HwndWrapper[launcher_main"):
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid or pid == os.getpid():
            return True
        try:
            name = psutil.Process(pid).name().lower()
        except Exception:
            return True
        if name not in LAUNCHER_EXES:
            return True
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        candidates.append((right * bottom, GameWindow(hwnd, pid, title, class_name)))
        return True

    try:
        win32gui.EnumWindows(collect, None)
    except Exception:
        return None
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1]


def _restore(window: GameWindow) -> None:
    try:
        if win32gui.IsIconic(window.hwnd) or not win32gui.IsWindowVisible(window.hwnd):
            win32gui.ShowWindow(window.hwnd, win32con.SW_RESTORE)
            time.sleep(0.6)
    except Exception:
        pass


def _frame(window: GameWindow):
    for prefer_wgc in (True, False):
        capture = None
        try:
            capture, _backend = create_capture(
                window, screen=(1920, 1080), prefer_wgc=prefer_wgc
            )
            frame = capture.grab()
        except Exception:
            frame = None
        finally:
            if capture is not None:
                try:
                    capture.close()
                except Exception:
                    pass
        if frame is not None and frame.size and float(frame.mean()) >= 2:
            return frame
    return None


def pick_button(detections, frame_size: tuple[int, int]):
    """Pick the launcher button from OCR detections: ('start'|'update', point, text)."""
    width, height = frame_size
    if width <= 0 or height <= 0:
        return None
    x1, y1, x2, y2 = BUTTON_BOX
    update = None
    for text, x, y, w, h in detections:
        compact = str(text).replace(" ", "")
        center_x = x + w / 2.0
        center_y = y + h / 2.0
        if not (x1 * width <= center_x <= x2 * width and y1 * height <= center_y <= y2 * height):
            continue
        if any(keyword in compact for keyword in START_TEXTS):
            return "start", (center_x, center_y), str(text)
        if update is None and any(keyword in compact for keyword in UPDATE_TEXTS):
            update = ("update", (center_x, center_y), str(text))
    return update


def _click_point(
    window: GameWindow,
    frame,
    point,
    on_log: Callable[[str], None],
    label: str = "启动器进入游戏按钮",
) -> None:
    height, width = frame.shape[:2]
    client_width, client_height = window.client_rect()
    if width <= 0 or height <= 0 or client_width <= 0 or client_height <= 0:
        return
    x = int(point[0] / width * client_width)
    y = int(point[1] / height * client_height)
    _restore(window)
    try:
        GameInput(window.hwnd, window.client_rect, use_foreground=True).click_px(
            x, y, down_time=0.15, after_sleep=0.8
        )
        on_log(f"已点击{label}（{x}, {y}）")
    except Exception as error:
        on_log(f"点击{label}失败：{error}")


def start_launcher_process(path: str, on_log: Callable[[str], None]) -> bool:
    try:
        subprocess.Popen(
            [path],
            cwd=str(os.path.dirname(path)),
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        on_log(f"每日任务：已打开库洛启动器（{path}）")
        return True
    except Exception as error:
        on_log(f"每日任务：打开库洛启动器失败：{error}")
        return False


def launch_ww_via_launcher(
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    timeout: float = 300.0,
) -> bool:
    """Start Wuthering Waves through the official launcher and wait for its window.

    Returns True once the game window exists; the engine then attaches to it.
    """
    if find_game_window("wuthering") is not None:
        return True
    path = find_wuthering_kuro_launcher()
    if not path:
        on_log("每日任务：未找到鸣潮官方启动器（launcher.exe）")
        return False
    window = find_launcher_window()
    if window is not None:
        on_log(f"每日任务：检测到鸣潮启动器已打开（{window.title}）")
    elif not start_launcher_process(path, on_log):
        return False
    on_log("每日任务：鸣潮需要通过库洛启动器启动，正在等待启动器窗口…")

    recognizer = None
    clicked_at = 0.0
    last_notice = 0.0
    last_update_notice = 0.0
    deadline = time.monotonic() + max(30.0, timeout)
    while time.monotonic() < deadline:
        if stop_event.is_set():
            on_log("每日任务：已停止通过启动器启动鸣潮")
            return False
        if find_game_window("wuthering") is not None:
            on_log("每日任务：鸣潮窗口已出现，等待游戏窗口就绪…")
            return True
        now = time.monotonic()
        if clicked_at and now - clicked_at < CLICK_COOLDOWN:
            time.sleep(0.4)
            continue
        window = find_launcher_window()
        if window is None or not window.valid:
            if now - last_notice >= NOTICE_INTERVAL:
                on_log("每日任务：正在等待鸣潮启动器窗口…")
                last_notice = now
            time.sleep(1.0)
            continue
        _restore(window)
        frame = _frame(window)
        if frame is None:
            if now - last_notice >= NOTICE_INTERVAL:
                on_log("每日任务：暂未获取到启动器画面，稍后重试…")
                last_notice = now
            time.sleep(1.2)
            continue
        if recognizer is None:
            try:
                recognizer = TextRecognizer()
            except Exception as error:
                on_log(f"每日任务：启动器 OCR 初始化失败：{error}")
                return False
        try:
            detections = recognizer.detections(frame)
        except Exception:
            detections = []
        state = pick_button(detections, (frame.shape[1], frame.shape[0]))
        if state is None:
            if now - last_notice >= NOTICE_INTERVAL:
                on_log("每日任务：正在等待启动器的「进入游戏」按钮出现…")
                last_notice = now
            time.sleep(1.2)
            continue
        kind, point, label = state
        if kind == "update":
            if now - last_update_notice >= NOTICE_INTERVAL * 2:
                on_log(f"每日任务：启动器显示需要更新（{label}），请先在启动器中完成更新")
                last_update_notice = now
            time.sleep(1.5)
            continue
        on_log(f"每日任务：点击启动器「{label}」")
        _click_point(window, frame, point, on_log)
        clicked_at = time.monotonic()
        # 点击后给游戏窗口留出出现时间；超时未出现再重点击。
        wait_until = min(deadline, clicked_at + GAME_WINDOW_TIMEOUT)
        while time.monotonic() < wait_until:
            if stop_event.is_set():
                on_log("每日任务：已停止通过启动器启动鸣潮")
                return False
            if find_game_window("wuthering") is not None:
                on_log("每日任务：鸣潮窗口已出现，等待游戏窗口就绪…")
                return True
            time.sleep(0.5)
    on_log("每日任务：通过库洛启动器启动鸣潮超时，请确认启动器已登录且没有更新中")
    return False
