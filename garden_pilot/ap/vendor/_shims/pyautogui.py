"""Small ``pyautogui`` subset backed by Win32 mouse_event.

Upstream's ``click_at`` (map / UI drag helpers) imports pyautogui.  The
GardenPilot environment does not ship pyautogui, so this fallback provides the
few calls the vendored runtime makes.
"""

from __future__ import annotations

import time

import win32api
import win32con

_DOWN = {"left": win32con.MOUSEEVENTF_LEFTDOWN, "right": win32con.MOUSEEVENTF_RIGHTDOWN, "middle": win32con.MOUSEEVENTF_MIDDLEDOWN}
_UP = {"left": win32con.MOUSEEVENTF_LEFTUP, "right": win32con.MOUSEEVENTF_RIGHTUP, "middle": win32con.MOUSEEVENTF_MIDDLEUP}


class FailSafeException(Exception):
    pass


PAUSE = 0.0


def position():
    return win32api.GetCursorPos()


def size():
    return (win32api.GetSystemMetrics(0), win32api.GetSystemMetrics(1))


def moveTo(x, y, duration: float = 0, **_kwargs):
    win32api.SetCursorPos((int(x), int(y)))
    if duration and duration > 0:
        time.sleep(duration)


def _event(flag: int) -> None:
    win32api.mouse_event(flag, 0, 0, 0, 0)


def mouseDown(button: str = "left", **_kwargs) -> None:
    _event(_DOWN.get(str(button).lower(), win32con.MOUSEEVENTF_LEFTDOWN))


def mouseUp(button: str = "left", **_kwargs) -> None:
    _event(_UP.get(str(button).lower(), win32con.MOUSEEVENTF_LEFTUP))


def click(x=None, y=None, clicks: int = 1, interval: float = 0.0, button: str = "left", **_kwargs):
    if x is not None and y is not None:
        win32api.SetCursorPos((int(x), int(y)))
    for index in range(max(1, int(clicks))):
        mouseDown(button)
        time.sleep(0.02)
        mouseUp(button)
        if interval and index + 1 < clicks:
            time.sleep(interval)


def rightClick(x=None, y=None, **_kwargs):
    click(x, y, button="right", **_kwargs)


def doubleClick(x=None, y=None, **_kwargs):
    click(x, y, clicks=2, **_kwargs)


def scroll(clicks: int, x=None, y=None, **_kwargs):
    if x is not None and y is not None:
        win32api.SetCursorPos((int(x), int(y)))
    amount = int(clicks) * win32con.WHEEL_DELTA
    win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, amount, 0)
