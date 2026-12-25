"""Close a game client (and its launcher processes) after automation."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, Iterable

import win32con
import win32gui

from .games import GameProfile, get_game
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


def _configured_root(profile: GameProfile) -> Path | None:
    """Return the configured install path for this game, if any."""
    try:
        from . import game_paths

        value = game_paths._configured_value(profile.key)
    except Exception:
        return None
    if not value:
        return None
    try:
        candidate = Path(os.path.expandvars(str(value).strip().strip('"')))
        if candidate.is_file():
            candidate = candidate.parent
        if candidate.is_dir():
            return candidate
    except OSError:
        return None
    return None


def _install_roots(path: Path, markers: tuple[str, ...]) -> list[Path]:
    """只接纳带有本游戏标识的目录，不能把共用游戏库或桌面当作安装目录。"""
    roots = []
    for ancestor in (path, path.parent, path.parent.parent):
        if not any(marker in ancestor.name.lower() for marker in markers):
            continue
        try:
            if ancestor.is_dir():
                roots.append(ancestor)
        except OSError:
            continue
    return roots


def _session_processes(profile: GameProfile, extra_names: Iterable[str]):
    """Yield game, launcher and helper processes belonging to this game session.

    Launcher processes are matched by name only when their executable path also
    contains one of the game's path markers (or sits under a resolved install
    root / configured path), so generic names such as ``launcher.exe`` never
    match unrelated software.
    """
    import psutil

    game_names = {str(name).lower() for name in (*profile.exe_names, *tuple(extra_names)) if name}
    launcher_names = {str(name).lower() for name in profile.launcher_exe_names if name}
    markers = tuple(str(marker).lower() for marker in profile.launcher_path_markers if marker)
    own_pid = os.getpid()

    roots: list[Path] = []
    configured = _configured_root(profile)
    if configured is not None:
        roots.extend(_install_roots(configured, markers))

    processes = []
    try:
        processes = list(psutil.process_iter(["pid", "ppid", "name", "exe"]))
    except Exception:
        return

    matched_pids: set[int] = set()
    for process in processes:
        info = getattr(process, "info", {}) or {}
        pid = info.get("pid")
        if not pid or pid == own_pid:
            continue
        name = str(info.get("name") or "").lower()
        exe = str(info.get("exe") or "")
        exe_lower = exe.lower().replace("/", "\\")
        is_game = name in game_names
        is_launcher = name in launcher_names and (
            not markers or any(marker.lower().replace("/", "\\") in exe_lower for marker in markers)
        )
        if is_game or is_launcher:
            matched_pids.add(pid)
            if exe:
                for root in _install_roots(Path(exe).parent, markers):
                    if root not in roots:
                        roots.append(root)

    # Any process whose executable lives inside one of the game's install
    # folders (launcher helpers / Electron children / embedded browsers).
    for process in processes:
        info = getattr(process, "info", {}) or {}
        pid = info.get("pid")
        if not pid or pid == own_pid or pid in matched_pids:
            continue
        exe = str(info.get("exe") or "")
        if not exe or not roots:
            continue
        try:
            exe_path = Path(exe).resolve()
        except OSError:
            continue
        for root in roots:
            try:
                exe_path.relative_to(root.resolve())
            except (ValueError, OSError):
                continue
            matched_pids.add(pid)
            break

    # Helper processes spawned by the launcher (for example embedded browsers).
    changed = True
    while changed:
        changed = False
        for process in processes:
            info = getattr(process, "info", {}) or {}
            pid = info.get("pid")
            if not pid or pid == own_pid or pid in matched_pids:
                continue
            if info.get("ppid") in matched_pids:
                matched_pids.add(pid)
                changed = True

    for process in processes:
        info = getattr(process, "info", {}) or {}
        if info.get("pid") in matched_pids:
            yield process


def close_game_session(
    game_key: str,
    on_log: Callable[[str], None],
    extra_names: Iterable[str] = (),
    grace_seconds: float = 6.0,
) -> bool:
    """Ask the game window to close, then terminate game and launcher processes."""
    profile = get_game(game_key)
    game_names = tuple(profile.exe_names)
    target_names = tuple(dict.fromkeys((*game_names, *tuple(extra_names))))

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
    for process in list(_session_processes(profile, target_names)):
        try:
            name = str(process.info.get("name") or "")
            process.terminate()
            closed += 1
            on_log(f"已关闭{profile.name}进程：{name}（{process.pid}）")
        except Exception as error:
            on_log(f"关闭{profile.name}进程失败：{error}")

    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        if not list(_session_processes(profile, target_names)):
            break
        time.sleep(0.25)
    for process in list(_session_processes(profile, target_names)):
        try:
            process.kill()
            closed += 1
            on_log(f"强制结束{profile.name}进程：{process.info.get('name')}（{process.pid}）")
        except Exception:
            pass

    remaining = list(_session_processes(profile, target_names))
    if remaining:
        on_log(
            f"仍有{profile.name}进程未退出："
            + "、".join(f"{proc.info.get('name')}（{proc.pid}）" for proc in remaining)
        )
        return False
    if closed == 0:
        on_log(f"未发现需要关闭的{profile.name}进程")
    return True
