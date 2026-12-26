"""Close a game client (and its launcher processes) after automation."""

from __future__ import annotations

import os
import time
from collections import defaultdict
from pathlib import Path
from typing import Callable, Iterable

import win32con
import win32gui
import win32process

from .games import GameProfile, get_game
from .window import find_game_window


def _in_own_session(pid: int) -> bool | None:
    """仅在能确认目标与当前进程属于同一 Windows 会话时允许关闭。"""
    try:
        from .child_session import win_api

        session = win_api.process_session_id(int(pid))
        current = win_api.process_session_id(os.getpid())
    except Exception:
        return None
    if session is None or current is None:
        return None
    return session == current


def _named_processes(names: Iterable[str]):
    import psutil

    wanted = {str(name).lower() for name in names if name}
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = str(process.info.get("name") or "").lower()
            if name in wanted and _in_own_session(process.info["pid"]):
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

    # 每个快照只检查一次候选进程的会话，按父 PID 索引后再遍历启动器子树。
    processes = {}
    children = defaultdict(list)
    local = {}
    matched_pids: set[int] = set()

    def include(pid: int) -> bool:
        if pid not in local:
            local[pid] = _in_own_session(pid)
            if local[pid] is None and processes[pid].is_running():
                raise RuntimeError(f"无法确认进程 {pid} 所属的 Windows 会话")
        if not local[pid]:
            return False
        matched_pids.add(pid)
        return True

    for process in psutil.process_iter(["pid", "ppid", "name", "exe"]):
        info = process.info
        pid = info.get("pid")
        if not pid or pid == own_pid:
            continue
        processes[pid] = process
        children[info.get("ppid")].append(pid)
        name = str(info.get("name") or "").lower()
        if name not in game_names and name not in launcher_names:
            continue
        exe = str(info.get("exe") or "")
        if name not in game_names and markers and not any(marker in exe.lower() for marker in markers):
            continue
        if include(pid) and exe:
            roots.extend(_install_roots(Path(exe).parent, markers))

    # 每个安装目录只解析一次，避免为所有无关进程反复访问文件系统。
    resolved_roots = set()
    for root in set(roots):
        try:
            resolved_roots.add(root.resolve())
        except OSError:
            continue
    if resolved_roots:
        for pid, process in processes.items():
            exe = process.info.get("exe")
            if not exe or pid in matched_pids:
                continue
            path = Path(exe)
            if not any(path.is_relative_to(root) for root in resolved_roots):
                continue
            try:
                resolved = path.resolve()
            except OSError:
                continue
            if any(resolved.is_relative_to(root) for root in resolved_roots):
                include(pid)

    pending = list(matched_pids)
    while pending:
        for pid in children.get(pending.pop(), ()):
            if pid not in matched_pids and include(pid):
                pending.append(pid)

    for pid, process in processes.items():
        if pid in matched_pids:
            yield process


def close_game_session(
    game_key: str,
    on_log: Callable[[str], None],
    extra_names: Iterable[str] = (),
    grace_seconds: float = 6.0,
    *,
    after_run: bool = False,
) -> bool:
    """Ask the game window to close, then terminate game and launcher processes."""
    profile = get_game(game_key)
    try:
        from . import child_session

        routed = child_session.route_close(game_key, on_log, after_run=after_run)
    except Exception as error:
        on_log(f"无法确认{profile.name}的关闭位置，已取消本次关闭：{error}")
        return False
    if routed is not None:
        return bool(routed)

    try:
        return _close_local_session(profile, on_log, tuple(extra_names), grace_seconds)
    except Exception as error:
        on_log(f"无法确认{profile.name}进程已退出：{error}")
        return False


def _close_local_session(profile, on_log, extra_names, grace_seconds) -> bool:
    import psutil

    window = find_game_window(profile)
    if window is not None:
        try:
            _, pid = win32process.GetWindowThreadProcessId(window.hwnd)
            if pid == window.pid and _in_own_session(pid):
                win32gui.PostMessage(window.hwnd, win32con.WM_CLOSE, 0, 0)
                on_log(f"已请求关闭{profile.name}游戏窗口")
        except Exception as error:
            on_log(f"请求关闭{profile.name}游戏窗口失败：{error}")

    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        try:
            if not any(_named_processes(profile.exe_names)):
                break
        except Exception:
            break
        time.sleep(0.3)

    def scan():
        return list(_session_processes(profile, extra_names))

    def wait_and_rescan(targets, timeout):
        # 父进程先退出后，重新扫描可能找不到仍存活的子进程。保留原进程对象，
        # 同时补查等待期间重新拉起的客户端与启动器。
        _, alive = psutil.wait_procs(targets, timeout=timeout)
        return list(dict.fromkeys([*alive, *scan()]))

    targets = scan()
    if not targets:
        on_log(f"未发现需要关闭的{profile.name}进程")
        return True
    for process in targets:
        try:
            process.terminate()
            on_log(f"已关闭{profile.name}进程：{process.info.get('name')}（{process.pid}）")
        except psutil.NoSuchProcess:
            continue  # 游戏或启动器退出时，辅助进程可能已经自行结束。
        except Exception as error:
            on_log(f"关闭{profile.name}进程失败：{error}")

    survivors = wait_and_rescan(targets, 4.0)
    if not survivors:
        return True
    for process in survivors:
        try:
            process.kill()
            on_log(f"强制结束{profile.name}进程：{process.info.get('name')}（{process.pid}）")
        except psutil.NoSuchProcess:
            continue
        except Exception as error:
            on_log(f"强制结束{profile.name}进程失败：{error}")

    remaining = wait_and_rescan(survivors, 1.0)
    if remaining:
        on_log(
            f"仍有{profile.name}进程未退出："
            + "、".join(f"{proc.info.get('name')}（{proc.pid}）" for proc in remaining)
        )
        return False
    return True
