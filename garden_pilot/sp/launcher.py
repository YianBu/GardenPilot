"""白银之城（SP）· 通过官方启动器启动游戏。

上游兼容区自带普通桌面启动链路（``sp_engine.launcher``）：只允许官方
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


def launch_sp(
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    timeout: float = 600.0,
) -> bool:
    """把白银之城从冷启动带到可见的游戏窗口（官方启动器 → 开始游戏）。"""
    if find_game_window("sp") is not None:
        on_log("白银之城已在运行，跳过启动。")
        return True
    from . import engine_config

    engine_config.prepare_paths()
    engine_config.ensure_engine_dirs()
    _apply_configured_launcher()
    on_log("正在通过官方启动器启动白银之城…")
    try:
        from sp_engine import launcher as sp_launcher

        sp_launcher.start_game()
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        on_log(f"启动白银之城失败：{exc}")
        return False
    on_log("已点击启动器「开始游戏」，等待白银之城窗口出现…")

    game = get_game("sp")
    deadline = time.monotonic() + max(60.0, float(timeout))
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
            elif now - appeared_at >= COLD_START_SETTLE_SECONDS:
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
    on_log("等待白银之城窗口超时，请确认启动器是否完成登录或更新。")
    return False
