"""Close a game client (and optional launcher processes) after automation."""

from __future__ import annotations

import time
from typing import Callable, Iterable

import win32con
import win32gui

from .games import get_game
from .window import find_game_window


def _named_processes(names: Iterable[str]):
    import psutil

    wanted = {str(name).lower() for name in names if name}
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = str(process.info.get("name") or "").lower()
            if name in wanted:
                yield process
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue


def close_game_session(
    game_key: str,
    on_log: Callable[[str], None],
    extra_names: Iterable[str] = (),
    grace_seconds: float = 6.0,
) -> bool:
    """Ask the game window to close, then terminate game/launcher processes."""
    profile = get_game(game_key)
    game_names = tuple(profile.exe_names)
    all_names = tuple(dict.fromkeys((*game_names, *tuple(extra_names))))

    window = find_game_window(profile)
    if window is not None:
        try:
            win32gui.PostMessage(window.hwnd, win32con.WM_CLOSE, 0, 0)
            on_log(f"已请求关闭{profile.name}游戏窗口")
        except Exception as error:
            on_log(f"请求关闭{profile.name}游戏窗口失败：{error}")

    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        try:
            if not list(_named_processes(game_names)):
                break
        except Exception:
            break
        time.sleep(0.3)

    closed = 0
    for process in list(_named_processes(all_names)):
        try:
            name = str(process.info.get("name") or "")
            process.terminate()
            closed += 1
            on_log(f"已关闭{profile.name}进程：{name}（{process.pid}）")
        except Exception as error:
            on_log(f"关闭{profile.name}进程失败：{error}")

    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        if not list(_named_processes(all_names)):
            break
        time.sleep(0.25)
    for process in list(_named_processes(all_names)):
        try:
            process.kill()
            closed += 1
            on_log(f"强制结束{profile.name}进程：{process.info.get('name')}（{process.pid}）")
        except Exception:
            pass

    remaining = list(_named_processes(all_names))
    if remaining:
        on_log(
            f"仍有{profile.name}进程未退出："
            + "、".join(f"{proc.info.get('name')}（{proc.pid}）" for proc in remaining)
        )
        return False
    if closed == 0:
        on_log(f"未发现需要关闭的{profile.name}进程")
    return True
