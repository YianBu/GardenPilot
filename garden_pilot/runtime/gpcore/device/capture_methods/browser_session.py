"""管理独立浏览器配置目录，拒绝接管其他应用的调试端口。"""
import asyncio
import os
from pathlib import Path
import subprocess

import psutil
import win32gui
import win32process


def _browser_path(channel, chromium):
    if channel == "chromium":
        return Path(chromium.executable_path)
    suffix = {"msedge": "Microsoft/Edge/Application/msedge.exe",
              "chrome": "Google/Chrome/Application/chrome.exe"}.get(channel)
    if suffix:
        for key in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            root = os.environ.get(key)
            if root and (path := Path(root) / suffix).is_file():
                return path
    return None


def listener_pid(port, profile):
    for endpoint in psutil.net_connections(kind="tcp"):
        if endpoint.status != psutil.CONN_LISTEN or endpoint.laddr.port != port:
            continue
        if endpoint.laddr.ip != "127.0.0.1" or not endpoint.pid:
            raise RuntimeError("云游戏端口已被占用")
        proc = psutil.Process(endpoint.pid)
        args = proc.cmdline()
        if (proc.name().lower() not in {"msedge.exe", "chrome.exe", "chromium.exe"}
                or f"--user-data-dir={profile}" not in args
                or f"--remote-debugging-port={port}" not in args):
            raise RuntimeError("端口不属于云游戏专用浏览器")
        return endpoint.pid
    return None


async def connect(chromium, config, args, profile, stop):
    port = int(config.get("cdp_port", 19333))
    if not 1024 <= port <= 65535:
        raise ValueError("云游戏端口不合法")
    pid = listener_pid(port, profile)
    if not pid:
        profile.mkdir(parents=True, exist_ok=True)
        for channel in config.get("channels", ("msedge", "chrome", "chromium")):
            exe = _browser_path(channel, chromium)
            if not exe or not exe.is_file():
                continue
            try:
                subprocess.Popen([str(exe), *args, "--no-first-run", "--no-default-browser-check",
                                  "--remote-debugging-address=127.0.0.1",
                                  f"--remote-debugging-port={port}", f"--user-data-dir={profile}", "about:blank"],
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
            except OSError:
                continue
            break
        else:
            raise FileNotFoundError("找不到可用的云游戏浏览器")
    for _ in range(60):
        if stop.is_set():
            raise RuntimeError("云游戏启动已取消")
        pid = listener_pid(port, profile)
        if pid:
            browser = await chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=8000)
            return browser, pid
        await asyncio.sleep(0.2)
    raise TimeoutError("等待云游戏浏览器超时")


def window_for_title(pid, title):
    matches = []

    def collect(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and title in win32gui.GetWindowText(hwnd)
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
            matches.append(hwnd)
        return True

    win32gui.EnumWindows(collect, None)
    return matches[0] if len(matches) == 1 else 0
