"""Windows 子会话（GardenPilot）· 宿主机侧的配置与启动辅助。

宿主机把子会话运行器需要的游戏窗口信息（进程名、窗口标题提示、窗口类、
基准分辨率）和登录后要关闭的启动项写到共享状态目录，运行器在子会话里按
这份配置查找窗口、清理启动项。
"""

from __future__ import annotations

import atexit
import os
import sys
import threading
import winreg
from pathlib import Path

from ..paths import APP_DIR
from . import config as child_config
from . import protocol

DEFAULT_RESOLUTION = child_config.DEFAULT_RESOLUTION
_EXPLORER_POLICIES_KEY = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def project_dir() -> str:
    return str(APP_DIR)


def pythonw() -> str:
    executable = sys.executable
    folder, name = os.path.split(executable)
    if name.lower() == "python.exe":
        candidate = os.path.join(folder, "pythonw.exe")
        if os.path.exists(candidate):
            return candidate
    return executable


def runner_prefix() -> str:
    """子会话运行器入口前缀：源码为 ``-m ...``，打包后为 exe 的 ``--child-runner``。"""
    if getattr(sys, "frozen", False):
        return "--child-runner"
    return "-m garden_pilot.child_session.runner"


def runner_executable() -> str:
    return sys.executable if getattr(sys, "frozen", False) else pythonw()


def runner_launch_arguments(project_dir: str, elevate: bool = True) -> str:
    tail = "" if elevate else " --no-elevate"
    return f'{runner_prefix()} --project "{project_dir}" --elevated{tail}'


def _game_window_spec(game) -> dict:
    return {
        "name": game.name,
        "exe": [str(name).lower() for name in game.exe_names],
        "title_hints": [str(hint) for hint in game.title_hints],
        "window_classes": [str(name) for name in game.window_classes],
        "screen": [int(game.screen[0]), int(game.screen[1])],
    }


def build_runner_config(settings: dict | None = None) -> dict:
    from ..games import GAMES

    current = settings if isinstance(settings, dict) else child_config.load_settings()
    return {
        "games": {
            game.key: _game_window_spec(game)
            for game in GAMES
            if game.key in child_config.CLIENT_GAMES
        },
        "enabled_games": [
            key for key in child_config.CLIENT_GAMES if current["games"].get(key)
        ],
        "close_apps": list(current.get("close_apps") or ()),
        "elevate": bool(current.get("elevate", True)),
    }


def write_runner_config(data: dict) -> None:
    protocol.write_json(protocol.config_file(), data)


def read_runner_config() -> dict:
    data = protocol.read_json(protocol.config_file())
    return data if isinstance(data, dict) else {}


def sync_runner_config(settings: dict | None = None) -> dict:
    data = build_runner_config(settings)
    write_runner_config(data)
    return data


class StartupAppsLogonGuard:
    """子会话登录期间临时抑制 HKCU/HKLM 的 Run 启动项，超时或退出时还原。"""

    def __init__(self, timeout: float = 15.0):
        self._lock = threading.Lock()
        self._saved: list[tuple[int, str, object]] = []
        self._restored = False
        self._timer: threading.Timer | None = None
        self._apply(winreg.HKEY_CURRENT_USER, "DisableCurrentUserRun")
        self._apply(winreg.HKEY_LOCAL_MACHINE, "DisableLocalMachineRun")
        atexit.register(self.restore)
        if timeout > 0:
            self._timer = threading.Timer(timeout, self.restore)
            self._timer.daemon = True
            self._timer.start()

    def _apply(self, root: int, value_name: str) -> None:
        try:
            with winreg.CreateKeyEx(
                root, _EXPLORER_POLICIES_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
            ) as key:
                try:
                    previous, _ = winreg.QueryValueEx(key, value_name)
                except FileNotFoundError:
                    previous = None
                self._saved.append((root, value_name, previous))
                winreg.SetValueEx(key, value_name, 0, winreg.REG_DWORD, 1)
        except OSError:
            pass

    def restore(self) -> None:
        with self._lock:
            if self._restored:
                return
            self._restored = True
            timer = self._timer
            self._timer = None
            saved = list(self._saved)
            self._saved.clear()
        if timer is not None:
            timer.cancel()
        try:
            atexit.unregister(self.restore)
        except Exception:
            pass
        for root, value_name, previous in saved:
            try:
                with winreg.OpenKey(root, _EXPLORER_POLICIES_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    if previous is None:
                        try:
                            winreg.DeleteValue(key, value_name)
                        except FileNotFoundError:
                            pass
                    else:
                        winreg.SetValueEx(key, value_name, 0, winreg.REG_DWORD, int(previous))
            except OSError:
                pass
