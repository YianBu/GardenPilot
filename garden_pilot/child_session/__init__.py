"""Windows 子会话（GardenPilot）。

把占用鼠标键盘的 Windows 客户端游戏（鸣潮 / 异环 / 蓝色星原 / 白银之城）与
二重螺旋云游戏放进当前用户的 Windows 子会话运行（参考脚本管理器把自动化进程
放进子会话的做法），宿主机界面、计划、日志与报告保持可用，日常使用电脑不再
被自动化抢走鼠标。二重螺旋启用后，其引擎辅助进程与 Playwright 接管的云游戏
Edge 也都在子会话内运行。
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from .config import (
    CLIENT_GAMES,
    DEFAULT_CLOSE_APPS,
    DEFAULTS,
    dispatch_games,
    enabled_for,
    enabled_for_keys,
    enabled_games,
    format_close_apps,
    games_enabled,
    load_settings,
    normalize_close_apps,
    parse_close_apps,
    save_settings,
    settings_path,
)

_manager = None
_manager_lock = threading.Lock()


def in_runner() -> bool:
    """当前进程是否是子会话里的运行器。"""
    return os.environ.get("GARDENPILOT_CHILD_RUNNER") == "1"


@dataclass(frozen=True)
class RunLocation:
    game_key: str
    remote: bool
    runner_build: str = field(default="", init=False, compare=False)
    runner_version: int | None = field(default=None, init=False, compare=False)
    _identity: tuple[int, int] | None = field(default=None, init=False, compare=False)
    _lock: object = field(default_factory=threading.Lock, init=False, compare=False, repr=False)

    @property
    def identity(self):
        return self._identity

    def bind(self, info):
        """第一次握手绑定 Windows 会话与进程，后续步骤只允许同一运行器。"""
        identity = (info.get("session"), info.get("pid"))
        if not self.remote or any(type(n) is not int or n <= 0 for n in identity):
            raise ValueError("无法确认子会话运行器身份")
        with self._lock:
            if self._identity is None:
                object.__setattr__(self, "_identity", identity)
                object.__setattr__(self, "runner_version", info.get("version"))
                object.__setattr__(self, "runner_build", str(info.get("build") or ""))
            elif self._identity != identity:
                raise ValueError("子会话或运行器已经改变，已阻止派发")


_location = ContextVar("garden_run_location", default=None)


@contextmanager
def use_location(location):
    token = _location.set(location)
    try:
        yield
    finally:
        _location.reset(token)


def bound_location() -> RunLocation | None:
    """获取当前派发范围已绑定的位置，不重新查询用户配置。"""
    return _location.get()


def resolve_location(game_key):
    return RunLocation(game_key, not in_runner() and enabled_for(game_key))


def get_manager():
    """宿主机子会话管理器单例（主界面线程创建，其它线程复用）。"""
    global _manager
    if in_runner():
        return None
    with _manager_lock:
        if _manager is None:
            from .manager import ChildSessionManager

            _manager = ChildSessionManager()
        return _manager


def peek_manager():
    return _manager


def reset_manager_for_tests() -> None:
    global _manager
    with _manager_lock:
        _manager = None


def route_game_for_keys(keys) -> str | None:
    """全部任务属于同一款已启用子会话的客户端游戏时返回该游戏 key。"""
    if in_runner():
        return None
    try:
        from ..tasks import get_spec

        games = {get_spec(str(key)).game for key in keys or ()}
    except Exception:  # noqa: BLE001 - unknown keys stay on the local path
        return None
    if len(games) != 1:
        return None
    game_key = next(iter(games))
    return game_key if enabled_for(game_key) else None


def launch_executor(owner, game_key: str, keys):
    from .executors import ChildLaunchExecutor

    return ChildLaunchExecutor(owner, game_key, keys)


def route_close(game_key: str, on_log, *, after_run: bool = False) -> bool | None:
    """仅在当前进程应负责关闭时返回 None。子会话不可达时禁止改关主桌面。"""
    if in_runner():
        return None
    location = _location.get()
    if location is not None and location.game_key != game_key:
        on_log("运行位置与关闭目标不一致，已阻止关闭。")
        return False
    if not (location.remote if location is not None else enabled_for(str(game_key))):
        return None
    if location is not None and location.identity is None:
        on_log("运行器身份未绑定，已阻止关闭。")
        return False
    manager = _manager
    if manager is None or not manager.runner_connected():
        on_log("子会话运行器未连接，无法确认游戏已退出，已跳过主桌面操作。")
        return False
    params = {"game_key": str(game_key)}
    if after_run:
        params["after_run"] = True
    options = {"location": location} if location is not None else {}
    result = manager.run_step("close_session", params, on_log=on_log, **options)
    error = str(result.get("error") or "")
    if error:
        try:
            on_log(f"子会话：关闭{game_key}失败：{error}")
        except Exception:  # noqa: BLE001
            pass
        return False
    return bool(result.get("ok"))


def run_engine_remote(mode, settings, on_log, results, stop_requested, *, location=None, on_frame=None,
                      on_error=None) -> bool:
    manager = get_manager()
    if manager is None:
        if on_error:
            on_error("子会话管理器不可用")
        return False
    payload = manager.run_step(
        "run_engine",
        {"mode": str(mode), "settings": dict(settings or {})},
        on_log=on_log,
        stop_requested=stop_requested,
        location=location,
        on_frame=on_frame,
    )
    from ..results import resolve_completion

    rows = payload.get("results")
    rows = rows if isinstance(rows, list) else []
    if results is not None:
        results.extend(row for row in rows if isinstance(row, dict))
    if payload.get("stopped") or (stop_requested and stop_requested()):
        return False
    final = resolve_completion(
        "success" if payload.get("ok") else "failed", rows,
        failures=payload.get("failures"),
        error=payload.get("error") or ("缺少每日任务结果" if mode == "ww_daily" and not rows else ""),
    )
    if final.error:
        if on_error:
            on_error(final.error)
        try:
            on_log("每日任务：子会话执行失败 - " + final.error)
        except Exception:  # noqa: BLE001
            pass
    return final.outcome == "success"


def cancel_pending() -> None:
    manager = _manager
    if manager is not None:
        try:
            manager.cancel_pending()
        except Exception:  # noqa: BLE001
            pass


def logoff_after_plan() -> tuple[bool, str]:
    """计划完成后关闭并注销子会话（GardenPilot 继续运行）。返回 (是否已注销, 说明)。"""
    manager = _manager
    if manager is None:
        return False, "子会话未连接，无需注销。"
    try:
        return manager.logoff_for_plan()
    except Exception as exc:  # noqa: BLE001
        return False, f"注销子会话失败：{exc}"


def shutdown() -> None:
    """退出 GardenPilot 时停止运行器、断开预览并按设置注销子会话。"""
    manager = _manager
    if manager is not None:
        try:
            manager.shutdown()
        except Exception:  # noqa: BLE001
            pass
