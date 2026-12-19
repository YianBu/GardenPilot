"""异环（NTE）· 启动启动器并等待游戏窗口。"""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import win32con
import win32gui
import win32process

from ..capture import create_capture
from ..game_paths import find_nte_launcher
from ..input import GameInput
from ..ocr import TextRecognizer
from ..window import GameWindow, find_game_window, find_window_by_exe

LAUNCHER_EXES = (
    "NTELauncher.exe",
    "NTEGame.exe",
    "NTEGlobalGame.exe",
    "NTETWGame.exe",
)
CLOSE_PROCESS_NAMES = ("HTGame.exe", *LAUNCHER_EXES)
START_TEXTS = ("开始游戏", "进入游戏", "開始遊戲", "啟動遊戲", "Start Game")
UPDATE_TEXTS = ("更新", "下载", "下載", "校验", "校驗", "更新中", "正在更新", "Update", "Download")
COMBAT_TEMPLATES = Path(__file__).resolve().parent / "combat_assets" / "templates"
LAUNCHER_START = "launcher_start"
LAUNCHER_UPDATE = "launcher_update"
LAUNCHER_POPUP_CLOSE = "launcher_popup_close"
BUTTON_TEMPLATE_BOX = (0.68, 0.80, 0.90, 0.96)
POPUP_TEMPLATE_BOX = (0.50, 0.10, 0.90, 0.60)
BUTTON_READY_BOX = (0.8137, 0.8678, 0.8387, 0.9022)

_launcher_matcher = None


def _matcher():
    """Build the scaling matcher once; launcher captures are normalised."""
    global _launcher_matcher
    if _launcher_matcher is None:
        from ..features import get_template_set
        from ..vision import Matcher

        templates = get_template_set(COMBAT_TEMPLATES, screen=(1920, 1080))
        _launcher_matcher = Matcher(templates, default_threshold=0.82)
    return _launcher_matcher


def _launcher_window() -> GameWindow | None:
    window = find_window_by_exe(LAUNCHER_EXES, min_width=320, min_height=200)
    if window is not None:
        return window
    # The process path can be unavailable for elevated launchers; the Qt
    # window class and title still identify the launcher reliably.
    candidates: list[tuple[int, GameWindow]] = []

    def collect(hwnd, _param):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd)
        lowered = title.lower()
        if not title or title.startswith("GardenPilot"):
            return True
        if not any(hint in lowered for hint in ("异环", "neverness", "nte")):
            return True
        class_name = win32gui.GetClassName(hwnd)
        if "QWindow" not in class_name and not class_name.startswith("Qt"):
            return True
        _, _, right, bottom = win32gui.GetClientRect(hwnd)
        if right < 320 or bottom < 200:
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        candidates.append(
            (
                right * bottom,
                GameWindow(hwnd, pid, title, class_name),
            )
        )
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
        if win32gui.IsIconic(window.hwnd):
            win32gui.ShowWindow(window.hwnd, win32con.SW_RESTORE)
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


def _ocr_button_point(frame, recognizer: TextRecognizer):
    height, width = frame.shape[:2]
    for text, x, y, w, h in recognizer.detections(frame):
        compact = str(text).replace(" ", "")
        center_x = x + w / 2
        center_y = y + h / 2
        if center_x < width * 0.62 or center_y < height * 0.78:
            continue
        if any(keyword in compact for keyword in START_TEXTS):
            return "start", (center_x, center_y), text
        if any(keyword in compact for keyword in UPDATE_TEXTS):
            return "update", (center_x, center_y), text
    return None


def _template_point(frame, name: str, threshold: float, box=None):
    """Match a launcher template after scaling it to the capture size."""
    if frame is None:
        return None
    try:
        found = _matcher().find(name, frame, threshold=threshold, region=box, limit=1)
    except Exception:
        return None
    if found is None:
        return None
    x, y = found.center
    return (x, y), found.confidence


def _template_start_point(frame):
    found = _template_point(frame, LAUNCHER_START, 0.82, BUTTON_TEMPLATE_BOX)
    if found is None:
        return None
    point, score = found
    return point, f"启动按钮图标 {score:.2f}"


def _template_update_point(frame):
    found = _template_point(frame, LAUNCHER_UPDATE, 0.82, BUTTON_TEMPLATE_BOX)
    if found is None:
        return None
    point, score = found
    return point, f"更新按钮图标 {score:.2f}"


def _button_ready_ratio(frame) -> float:
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = BUTTON_READY_BOX
    left = max(0, int(x1 * width))
    top = max(0, int(y1 * height))
    right = max(left + 1, int(x2 * width))
    bottom = max(top + 1, int(y2 * height))
    region = frame[top:bottom, left:right]
    if region.size == 0:
        return 1.0
    mask = cv2.inRange(region, np.array([215, 215, 215]), np.array([225, 225, 225]))
    return float((mask > 0).mean())


def _click_point(
    window: GameWindow,
    frame,
    point,
    on_log: Callable[[str], None],
    label: str = "异环启动按钮",
) -> None:
    height, width = frame.shape[:2]
    client_width, client_height = window.client_rect()
    if width <= 0 or height <= 0:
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


def _start_process(path: str, on_log: Callable[[str], None]) -> bool:
    try:
        exe = Path(path)
        working_dir = exe.parent.parent if exe.parent.name.lower() == "ntelauncher" else exe.parent
        subprocess.Popen(
            [path],
            cwd=str(working_dir),
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        on_log(f"已启动异环：{path}")
        return True
    except Exception as error:
        on_log(f"启动异环失败：{error}")
        return False


def _launcher_candidates(path: str) -> list[str]:
    candidates = [path]
    base = Path(path)
    if base.name.lower() == "ntelauncher.exe":
        for name in ("NTEGame.exe", "NTEGlobalGame.exe", "NTETWGame.exe"):
            candidate = base.parent / name
            if candidate.is_file():
                candidates.append(str(candidate))
    return candidates


def launch_nte(
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    timeout: float = 300,
) -> bool:
    """Launch NTE, click the launcher button when needed, and wait for HTGame."""
    if find_game_window("nte") is not None:
        on_log("异环已在运行，跳过启动")
        return True

    path = find_nte_launcher()
    if not path:
        on_log("未找到异环启动器，请在 config/game_paths.json 填写 nte 路径")
        return False

    is_game = Path(path).name.lower() == "htgame.exe"
    launcher = None if is_game else _launcher_window()
    started: list[str] = []
    candidates = _launcher_candidates(path)

    def start_next() -> bool:
        for candidate in candidates:
            if candidate not in started and _start_process(candidate, on_log):
                started.append(candidate)
                return True
        return False

    if launcher is not None:
        on_log(f"检测到异环启动器已打开：{launcher.title}")
    elif not start_next():
        return False

    deadline = time.monotonic() + max(30.0, timeout)
    launcher_deadline = deadline
    last_start = time.monotonic()
    last_click = 0.0
    last_start_click = 0.0
    last_notice = time.monotonic()
    seen_hwnd = launcher.hwnd if launcher is not None else None
    recognizer = None
    last_state = None
    last_state_log = 0.0
    update_deadline = None
    while time.monotonic() < deadline:
        if stop_event.is_set():
            on_log("已停止启动异环")
            return False
        game = find_game_window("nte")
        if game is not None:
            if launcher is not None:
                try:
                    win32gui.ShowWindow(launcher.hwnd, win32con.SW_MINIMIZE)
                    on_log("异环已启动，启动器已最小化")
                except Exception:
                    pass
            on_log(
                f"异环窗口已出现：{game.title}；"
                "任务将自动登录并等待进入大世界。"
            )
            return True
        current = _launcher_window()
        if current is not None:
            if current.hwnd != seen_hwnd:
                on_log(f"异环启动器窗口已就绪：{current.title}")
                seen_hwnd = current.hwnd
            launcher = current
        elif launcher is not None and not launcher.valid:
            launcher = None
        if launcher is None and time.monotonic() - last_start >= 20:
            if start_next():
                last_start = time.monotonic()
        if (
            launcher is not None
            and time.monotonic() < launcher_deadline
            and time.monotonic() - last_click >= 4
        ):
            _restore(launcher)
            frame = _frame(launcher)
            if frame is not None:
                popup = _template_point(frame, LAUNCHER_POPUP_CLOSE, 0.8, POPUP_TEMPLATE_BOX)
                if popup is not None:
                    on_log("检测到异环启动器弹窗，尝试关闭")
                    _click_point(
                        launcher, frame, popup[0], on_log, "启动器弹窗关闭按钮"
                    )
                    last_click = time.monotonic()
                    time.sleep(1.0)
                    continue
                state = None
                if recognizer is None:
                    try:
                        recognizer = TextRecognizer()
                    except Exception as error:
                        on_log(f"启动器 OCR 初始化失败：{error}")
                        recognizer = False
                update = _template_update_point(frame)
                start = _template_start_point(frame)
                if update is not None:
                    state = ("update", update[0], update[1])
                elif start is not None:
                    state = ("start", start[0], start[1])
                elif recognizer:
                    state = _ocr_button_point(frame, recognizer)

                if state is None:
                    last_state = None
                else:
                    kind, point, label = state
                    now = time.monotonic()
                    ready_ratio = _button_ready_ratio(frame)
                    ready = ready_ratio > 0.8
                    if kind == "update":
                        if update_deadline is None:
                            update_deadline = now + 1800
                        deadline = max(deadline, update_deadline)
                        launcher_deadline = deadline
                        if last_state != "update" or now - last_state_log >= 15:
                            on_log(
                                f"检测到异环需要更新（{label}，按钮就绪度 {ready_ratio:.2f}）"
                            )
                            last_state = "update"
                            last_state_log = now
                        if ready:
                            on_log("更新按钮已就绪，开始更新异环")
                            _click_point(launcher, frame, point, on_log, "更新按钮")
                        last_click = now
                    elif kind == "start":
                        if last_state != "start" or now - last_state_log >= 15:
                            on_log(
                                f"检测到启动按钮（{label}，按钮就绪度 {ready_ratio:.2f}）"
                            )
                            last_state = "start"
                            last_state_log = now
                        if ready:
                            if now - last_start_click >= 15.0:
                                on_log("启动按钮已就绪，点击进入游戏")
                                _click_point(launcher, frame, point, on_log)
                                last_start_click = now
                        last_click = now
        if time.monotonic() - last_notice >= 15:
            if last_state is None:
                on_log("正在等待异环启动器/游戏窗口…")
            last_notice = time.monotonic()
        time.sleep(1.2)

    on_log(
        "启动异环超时。请确认启动器已登录、没有更新中，"
        "或手动打开游戏后重新运行任务。"
    )
    return False


def _named_processes(names):
    import psutil

    wanted = {str(name).lower() for name in names if name}
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = str(process.info.get("name") or "").lower()
            if name in wanted:
                yield process
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue


def close_nte_session(
    on_log: Callable[[str], None],
    grace_seconds: float = 6.0,
) -> bool:
    """Close the NTE game and every launcher process.

    The game gets a normal WM_CLOSE first; if it is still running after the
    grace period, the remaining game and launcher processes are terminated.
    """
    window = find_game_window("nte")
    if window is not None:
        try:
            win32gui.PostMessage(window.hwnd, win32con.WM_CLOSE, 0, 0)
            on_log("已请求关闭异环游戏窗口")
        except Exception as error:
            on_log(f"请求关闭异环游戏窗口失败：{error}")

    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        try:
            if not any(
                str(proc.info.get("name") or "").lower() == "htgame.exe"
                for proc in _named_processes(("HTGame.exe",))
            ):
                break
        except Exception:
            break
        time.sleep(0.3)

    closed = 0
    for process in list(_named_processes(CLOSE_PROCESS_NAMES)):
        try:
            name = str(process.info.get("name") or "")
            process.terminate()
            closed += 1
            on_log(f"已关闭异环进程：{name}（{process.pid}）")
        except Exception as error:
            on_log(f"关闭异环进程失败：{error}")

    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        survivors = list(_named_processes(CLOSE_PROCESS_NAMES))
        if not survivors:
            break
        time.sleep(0.25)
    for process in list(_named_processes(CLOSE_PROCESS_NAMES)):
        try:
            process.kill()
            closed += 1
            on_log(f"强制结束异环进程：{process.info.get('name')}（{process.pid}）")
        except Exception:
            pass

    remaining = list(_named_processes(CLOSE_PROCESS_NAMES))
    if remaining:
        on_log("仍有异环进程未退出：" + "、".join(
            f"{proc.info.get('name')}（{proc.pid}）" for proc in remaining
        ))
        return False
    if closed == 0:
        on_log("未发现需要关闭的异环进程")
    return True
