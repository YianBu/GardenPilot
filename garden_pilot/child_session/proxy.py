"""Read Windows manual proxy settings and probe loopback from the child session."""

from __future__ import annotations

import ipaddress
import socket
import winreg
from urllib.parse import urlsplit

_INTERNET_SETTINGS = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"


def loopback_endpoints(server: str) -> tuple[tuple[str, int], ...]:
    endpoints: dict[tuple[str, int], None] = {}
    for entry in server.split(";"):
        scheme, assigned, address = entry.strip().partition("=")
        if not assigned:
            address = scheme
            scheme = "http"
        address = address.strip()
        try:
            url = urlsplit(address if "://" in address else "//" + address)
            host = url.hostname
            protocol = url.scheme or scheme.strip().lower()
            default_port = 1080 if protocol.startswith("socks") else 443 if url.scheme == "https" else 80
            port = url.port if url.port is not None else default_port
            if host and port and (host == "localhost" or ipaddress.ip_address(host).is_loopback):
                endpoints[(host, port)] = None
        except ValueError:
            continue
    return tuple(endpoints)


def loopback_proxy_warning() -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _INTERNET_SETTINGS) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if not enabled:
                return ""
            server, _ = winreg.QueryValueEx(key, "ProxyServer")
    except OSError:
        return ""
    if not isinstance(server, str):
        return ""

    for endpoint in loopback_endpoints(server):
        try:
            with socket.create_connection(endpoint, timeout=0.35):
                continue
        except OSError:
            return (
                "警告：子会话连不上 Windows 系统代理的本机端口，可能影响游戏登录。"
                "请确认代理正在监听且允许子会话连接，或在代理客户端关闭「设为系统代理」后重启游戏。"
            )
    return ""
