"""白银之城（SP）· 通过官方启动器启动游戏。

内置引擎提供普通桌面启动链路（``garden_pilot.sp.engine.launcher``）：只允许官方
Launcher.exe，先用 UIAutomation 核对唯一的前台启动器窗口及「开始游戏」
按钮后再点击；游戏客户端需要启动器下发的短时 token，不能直接执行 exe。
"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable

from ..games import get_game
from ..window import ensure_game_window_size, find_game_window

COLD_START_SETTLE_SECONDS = 16.0
WAIT_NOTICE_INTERVAL = 20.0
LAUNCH_FRESH_SECONDS = 240.0

_LAST_LAUNCHED_AT = 0.0


def recently_launched(max_age: float = LAUNCH_FRESH_SECONDS) -> bool:
    """本次冷启动得到的游戏窗口仍在等待标题页进入（供运行时区分冷/热启动）。"""
    return _LAST_LAUNCHED_AT > 0 and time.time() - _LAST_LAUNCHED_AT <= max_age


def clear_recently_launched() -> None:
    global _LAST_LAUNCHED_AT
    _LAST_LAUNCHED_AT = 0.0


def _apply_configured_launcher() -> None:
    """Use config/game_paths.json 的 ``sp`` 作为启动器路径（上游会再做签名核验）。"""
    if (os.environ.get("GARDENPILOT_SP_LAUNCHER_PATH") or "").strip():
        return
    try:
        from ..game_paths import _configured_value

        value = _configured_value("sp")
    except Exception:
        return
    if not value:
        return
    candidate = value
    if os.path.isdir(candidate):
        for name in ("Launcher.exe", "SilverPalaceLauncherCN.exe"):
            path = os.path.join(candidate, name)
            if os.path.isfile(path):
                candidate = path
                break
    if os.path.isfile(candidate):
        os.environ["GARDENPILOT_SP_LAUNCHER_PATH"] = candidate


def _launcher_processes():
    """Only the SP launcher and its named monitor, never the game or a process tree."""
    import psutil
    from ..child_session.win_api import process_session_id

    markers = get_game("sp").launcher_path_markers
    for proc in psutil.process_iter(["name"]):
        name = (proc.info.get("name") or "").casefold()
        if name == "launcher.exe":
            try:
                path = proc.exe().casefold()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
            if not any(marker in path for marker in markers):
                continue
        elif name not in ("silverpalacelaunchercn.exe", "silverpalacemonitorcn.exe"):
            continue
        session = process_session_id(proc.pid)
        if session is not None:
            yield proc, session


def close_host_launcher(on_log, cancelled) -> None:
    """Release the single-instance launcher on the host before child dispatch."""
    import psutil
    from ..child_session import in_runner, win_api

    host = win_api.process_session_id(os.getpid())
    if not host or in_runner():
        raise RuntimeError("无法确认白银之城主桌面启动器所在会话")
    for attempt in range(3):
        if cancelled():
            return
        targets = [proc for proc, session in _launcher_processes() if session == host]
        if not targets:
            if attempt:
                on_log("主桌面白银之城启动器已退出，继续在子会话启动。")
            return
        if attempt == 2:
            raise RuntimeError("主桌面白银之城启动器仍在运行，已停止本次启动")
        for proc in targets:
            if cancelled():
                return
            try:
                if not proc.is_running() or win_api.process_session_id(proc.pid) != host:
                    continue
                on_log(f"正在关闭主桌面白银之城启动器组件 {proc.info['name']}（{proc.pid}）")
                proc.terminate()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied as exc:
                raise RuntimeError("权限不足，无法关闭主桌面白银之城启动器") from exc
        psutil.wait_procs(targets, timeout=2.0)


def _other_session_launcher() -> int | None:
    from ..child_session.win_api import current_session_id

    here = current_session_id()
    return next((session for proc, session in _launcher_processes()
                 if session != here and proc.info["name"].casefold() != "silverpalacemonitorcn.exe"), None)


def launch_sp(
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    timeout: float = 600.0,
) -> bool:
    """把白银之城从冷启动带到可见的游戏窗口（官方启动器 → 开始游戏）。"""
    if stop_event.is_set():
        return False
    if find_game_window("sp") is not None:
        on_log("白银之城已在运行，跳过启动。")
        return True
    other = _other_session_launcher()
    if other is not None:
        on_log(f"白银之城启动器已在其他 Windows 会话 #{other} 运行，请退出该启动器后重试。")
        return False
    from . import engine_config

    engine_config.prepare_paths()
    engine_config.ensure_engine_dirs()
    _apply_configured_launcher()
    on_log("正在通过官方启动器启动白银之城…")
    deadline = time.monotonic() + float(timeout)
    try:
        from garden_pilot.sp.engine import launcher as sp_launcher

        sp_launcher.start_game(stop_event=stop_event, timeout=timeout, on_status=on_log)
        if stop_event.is_set():
            return False
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        on_log(f"启动白银之城失败：{exc}")
        return False
    on_log("正在等待白银之城窗口出现…")

    game = get_game("sp")
    last_notice = time.monotonic()
    appeared_at: float | None = None
    stable_key = None
    while time.monotonic() < deadline:
        if stop_event.is_set():
            on_log("已停止启动白银之城。")
            return False
        window = find_game_window("sp")
        if window is not None:
            if appeared_at is None:
                appeared_at = time.monotonic()
                on_log(f"白银之城窗口已出现：{window.title or 'SilverPalace'}")
            adjusted = False
            try:
                if window.client_rect() != (game.screen[0], game.screen[1]):
                    ensure_game_window_size(game, on_log)
                    window = find_game_window("sp") or window
                    adjusted = True
            except Exception:
                pass
            try:
                key = (window.hwnd, window.client_rect())
            except Exception:
                key = None
            now = time.monotonic()
            # 冷启动后游戏会自己把窗口切回 1600x1000 一次（实机约 7–13 秒后）；
            # 尺寸稳定满 16 秒（期间被切回就重新计时）才交给引擎，避免进游戏瞬间变窗。
            if key != stable_key or adjusted:
                stable_key = key
                appeared_at = now
            elif key is not None and now - appeared_at >= COLD_START_SETTLE_SECONDS:
                global _LAST_LAUNCHED_AT
                _LAST_LAUNCHED_AT = time.time()
                on_log("白银之城已启动，等待进入游戏后开始执行任务。")
                return True
        else:
            appeared_at = None
            stable_key = None
            now = time.monotonic()
            if now - last_notice >= WAIT_NOTICE_INTERVAL:
                last_notice = now
                on_log("正在等待白银之城窗口出现…")
        stop_event.wait(0.5)
    on_log("白银之城窗口尺寸未稳定，启动超时。" if appeared_at is not None else "白银之城启动后未等到游戏窗口。")
    return False
