"""Windows 子会话（GardenPilot）· 子会话 API（WTS / 凭据 / 本地回环证书）。

参考同类脚本管理器的子会话做法：通过 WTS 接口确认并启用 Windows
子会话；用 ``WTSGetChildSessionId`` 从父会话取子会话编号；子会话内的进程用
“不是控制台会话 + 远程会话 + 客户端名等于本机名”判断自己在子会话里。
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import time
import winreg
from ctypes import wintypes

import pywintypes

NO_SESSION = 0xFFFFFFFF
_WTS_CONNECT_STATE = 14
_WTS_CLIENT_NAME = 10
_WTS_IS_REMOTE_SESSION = 29
_STATES = (
    "Active",
    "Connected",
    "ConnectQuery",
    "Shadow",
    "Disconnected",
    "Idle",
    "Listen",
    "Reset",
    "Down",
    "Init",
)
BS = chr(92)
_RDP_LOCALHOST_KEY = r"Software\Microsoft\Terminal Server Client\Servers\localhost"


def _wts():
    return ctypes.WinDLL("wtsapi32", use_last_error=True)


def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def is_enabled() -> bool:
    enabled = wintypes.BOOL()
    return bool(_wts().WTSIsChildSessionsEnabled(ctypes.byref(enabled)) and enabled.value)


def enable(enabled: bool = True) -> bool:
    """打开/关闭本机的 Windows 子会话开关（需要管理员权限）。"""
    return bool(_wts().WTSEnableChildSessions(bool(enabled)))


def current_session_id() -> int:
    session = wintypes.DWORD()
    kernel32 = _kernel32()
    kernel32.ProcessIdToSessionId(kernel32.GetCurrentProcessId(), ctypes.byref(session))
    return int(session.value)


def process_session_id(pid: int):
    session = wintypes.DWORD()
    if _kernel32().ProcessIdToSessionId(int(pid), ctypes.byref(session)):
        return int(session.value)
    return None


def child_session_id():
    """从父会话取当前用户的子会话编号；没有或已在子会话内时返回 None。"""
    session = wintypes.ULONG()
    if _wts().WTSGetChildSessionId(ctypes.byref(session)) and session.value != NO_SESSION:
        return int(session.value)
    return None


def _session_info(session: int, info_class: int):
    wts = _wts()
    buf = ctypes.c_void_p()
    size = wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(
        None, int(session), info_class, ctypes.byref(buf), ctypes.byref(size)
    ):
        return None
    try:
        return ctypes.string_at(buf, size.value)
    finally:
        wts.WTSFreeMemory(buf)


def session_state(session: int):
    raw = _session_info(session, _WTS_CONNECT_STATE)
    if not raw or len(raw) < 4:
        return None
    value = int.from_bytes(raw[:4], "little")
    return _STATES[value] if value < len(_STATES) else str(value)


def session_user_sid(session: int):
    """只接受已登录的交互用户。WTS 分配会话号时用户信息可能还没就绪。"""
    import win32security
    import win32ts

    if session <= 0 or session == NO_SESSION or session_state(session) != "Active":
        return None
    try:
        user = win32ts.WTSQuerySessionInformation(0, session, win32ts.WTSUserName)
        domain = win32ts.WTSQuerySessionInformation(0, session, win32ts.WTSDomainName)
        if not user or not domain:
            return None
        sid, _, kind = win32security.LookupAccountName(None, f"{domain}{BS}{user}")
        if kind != win32security.SidTypeUser:
            return None
        return sid
    except (OSError, pywintypes.error):
        return None


def token_matches_session(token, session: int) -> bool:
    """校验最终用于创建进程的令牌，管理员权限标志无法区分用户和 SYSTEM。"""
    import win32security

    try:
        if win32security.GetTokenInformation(token, win32security.TokenSessionId) != session:
            return False
        sid, _ = win32security.GetTokenInformation(token, win32security.TokenUser)
        if win32security.ConvertSidToStringSid(sid) in {"S-1-5-18", "S-1-5-19", "S-1-5-20"}:
            return False
        expected = session_user_sid(session)
        return expected is not None and sid == expected
    except (OSError, pywintypes.error):
        return False


def current_user_matches_session() -> bool:
    import win32api
    import win32con
    import win32security

    try:
        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
        try:
            return token_matches_session(token, current_session_id())
        finally:
            token.Close()
    except (OSError, pywintypes.error):
        return False


def in_child_session():
    """返回 ``(是否在子会话, 判断依据)``。"""
    current = current_session_id()
    if current == _kernel32().WTSGetActiveConsoleSessionId():
        return False, "console session"
    remote = _session_info(current, _WTS_IS_REMOTE_SESSION)
    client = _session_info(current, _WTS_CLIENT_NAME)
    client_name = client.decode("utf-16-le", errors="ignore").rstrip("\0") if client else ""
    is_remote = bool(remote and remote[0])
    same_computer = client_name.lower() == os.environ.get("COMPUTERNAME", "").lower()
    return is_remote and same_computer, f"remote={is_remote} client={client_name!r}"


def logoff(session: int, wait: bool = True) -> bool:
    """注销子会话；子会话里运行的游戏会随之关闭。"""
    return bool(_wts().WTSLogoffSession(None, int(session), bool(wait)))


def is_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class _USER_INFO_24(ctypes.Structure):
    _fields_ = [
        ("internet_identity", wintypes.BOOL),
        ("flags", wintypes.DWORD),
        ("internet_provider_name", wintypes.LPWSTR),
        ("internet_principal_name", wintypes.LPWSTR),
        ("user_sid", ctypes.c_void_p),
    ]


def sign_in_name() -> str:
    """本地回环 RDP 登录用的用户名（微软账户为 MicrosoftAccount\\邮箱）。"""
    user = os.environ.get("USERNAME", "")
    netapi = ctypes.WinDLL("netapi32")
    buf = ctypes.c_void_p()
    if netapi.NetUserGetInfo(None, user, 24, ctypes.byref(buf)) == 0 and buf:
        try:
            info = ctypes.cast(buf, ctypes.POINTER(_USER_INFO_24)).contents
            if info.internet_identity and info.internet_principal_name:
                return f"{info.internet_provider_name}{BS}{info.internet_principal_name}"
        finally:
            netapi.NetApiBufferFree(buf)
    return f"{os.environ.get('COMPUTERNAME', '.')}{BS}{user}"


class _CRYPT_INTEGER_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


class _CRYPT_ALGORITHM_IDENTIFIER(ctypes.Structure):
    _fields_ = [("pszObjId", ctypes.c_char_p), ("Parameters", _CRYPT_INTEGER_BLOB)]


class _CERT_INFO(ctypes.Structure):
    _fields_ = [
        ("dwVersion", wintypes.DWORD),
        ("SerialNumber", _CRYPT_INTEGER_BLOB),
        ("SignatureAlgorithm", _CRYPT_ALGORITHM_IDENTIFIER),
        ("Issuer", _CRYPT_INTEGER_BLOB),
        ("NotBefore", wintypes.FILETIME),
        ("NotAfter", wintypes.FILETIME),
    ]


class _CERT_CONTEXT(ctypes.Structure):
    _fields_ = [
        ("dwCertEncodingType", wintypes.DWORD),
        ("pbCertEncoded", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbCertEncoded", wintypes.DWORD),
        ("pCertInfo", ctypes.POINTER(_CERT_INFO)),
        ("hCertStore", ctypes.c_void_p),
    ]


def _latest_rdp_cert_sha256():
    """本机「远程桌面」证书存储里最新一张证书的 SHA-256，或 None。"""
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    crypt32.CertOpenStore.restype = ctypes.c_void_p
    crypt32.CertOpenStore.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.LPCWSTR,
    ]
    crypt32.CertEnumCertificatesInStore.restype = ctypes.POINTER(_CERT_CONTEXT)
    crypt32.CertEnumCertificatesInStore.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_CERT_CONTEXT),
    ]
    crypt32.CertCloseStore.restype = wintypes.BOOL
    crypt32.CertCloseStore.argtypes = [ctypes.c_void_p, wintypes.DWORD]

    cert_store_prov_system_w = ctypes.c_void_p(10)
    flags = 0x00020000 | 0x00008000  # LOCAL_MACHINE | READONLY
    store = crypt32.CertOpenStore(cert_store_prov_system_w, 0, None, flags, "Remote Desktop")
    if not store:
        return None
    best = None
    ctx = None
    try:
        while True:
            ctx = crypt32.CertEnumCertificatesInStore(store, ctx)
            if not ctx:
                break
            cert = ctx.contents
            ft = cert.pCertInfo.contents.NotAfter
            not_after = (ft.dwHighDateTime << 32) | ft.dwLowDateTime
            der = ctypes.string_at(cert.pbCertEncoded, cert.cbCertEncoded)
            digest = hashlib.sha256(der).digest()
            if best is None or not_after > best[0]:
                best = (not_after, digest)
    finally:
        crypt32.CertCloseStore(store, 0)
    return best[1] if best is not None else None


def ensure_localhost_rdp_cert_trusted() -> bool:
    """预先信任本机回环 RDP 的 TLS 证书，避免子会话自动登录被证书提示挡住。"""
    try:
        digest = _latest_rdp_cert_sha256()
        if not digest:
            return False
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, _RDP_LOCALHOST_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as key:
            try:
                existing, _ = winreg.QueryValueEx(key, "CertHash")
                if existing == digest:
                    return True
            except FileNotFoundError:
                pass
            winreg.SetValueEx(key, "CertHash", 0, winreg.REG_BINARY, digest)
            return True
    except Exception:
        return False


def wait_child_session_id(timeout: float = 20.0, interval: float = 0.15):
    """轮询等待子会话出现（RDP 登录成功后由 Windows 创建）。"""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        session = child_session_id()
        if session is not None:
            return session
        if time.monotonic() >= deadline:
            return None
        time.sleep(interval)
