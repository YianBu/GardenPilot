"""Windows 子会话（GardenPilot）· 子会话登录密码保存。

密码只保存在当前 Windows 用户的凭据管理器（Generic 凭据）里，日志绝不输出
密码。写入凭据管理器失败（例如计划任务自启动触发错误码 1312）时，退回用
DPAPI 加密保存到 ``config/child_session_cred.dat``。
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

from ..paths import CONFIG_DIR

CRED_TARGET = "GardenPilot/child-session/localhost"
# 兼容用户在 mstsc 里为本机保存的远程桌面凭据。
CONNECT_TARGETS = (CRED_TARGET, "TERMSRV/localhost")
_FALLBACK_FILE = Path(CONFIG_DIR) / "child_session_cred.dat"


def _decode_blob(blob) -> str:
    if isinstance(blob, str):
        return blob.rstrip("\0")
    if not blob:
        return ""
    if len(blob) % 2 == 0:
        return blob.decode("utf-16-le", errors="ignore").rstrip("\0")
    return blob.decode("utf-8", errors="ignore").rstrip("\0")


def _read_target(target: str):
    import win32cred

    for cred_type in (win32cred.CRED_TYPE_GENERIC, win32cred.CRED_TYPE_DOMAIN_PASSWORD):
        try:
            cred = win32cred.CredRead(target, cred_type)
        except Exception:
            continue
        user_name = cred.get("UserName") or ""
        password = _decode_blob(cred.get("CredentialBlob"))
        if user_name and password:
            return user_name, password
    return None


def _save_fallback(user_name: str, password: str) -> None:
    import win32crypt

    data = json.dumps({"user": user_name, "password": password}, ensure_ascii=False).encode("utf-8")
    protected = win32crypt.CryptProtectData(data, "GardenPilot child session", None, None, None, 0)
    _FALLBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    _FALLBACK_FILE.write_text(base64.b64encode(protected).decode("ascii"), encoding="ascii")


def _load_fallback():
    if not _FALLBACK_FILE.is_file():
        return None
    try:
        import win32crypt

        raw = base64.b64decode(_FALLBACK_FILE.read_text(encoding="ascii"))
        data = win32crypt.CryptUnprotectData(raw, None, None, None, 0)[1]
        payload = json.loads(data.decode("utf-8"))
        user = str(payload.get("user") or "")
        password = str(payload.get("password") or "")
        if user and password:
            return user, password
    except Exception:
        return None
    return None


def load():
    """读取保存的子会话登录 ``(user_name, password)``，没有则 None。"""
    found = _read_target(CRED_TARGET)
    return found if found is not None else _load_fallback()


def load_for_connect():
    """依次查子会话凭据、Windows 远程桌面保存的凭据、DPAPI 备用文件。"""
    for target in CONNECT_TARGETS:
        found = _read_target(target)
        if found is not None:
            return found
    return _load_fallback()


def exists() -> bool:
    return load() is not None


def save(user_name: str, password: str) -> None:
    import win32cred

    try:
        win32cred.CredWrite(
            {
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": CRED_TARGET,
                "UserName": user_name,
                "CredentialBlob": password,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                "Comment": "GardenPilot 子会话登录",
            },
            0,
        )
    except Exception:
        # 凭据管理器拒绝写入（例如非交互登录会话）时用 DPAPI 文件兜底。
        _save_fallback(user_name, password)
        return
    try:
        if _FALLBACK_FILE.is_file():
            _FALLBACK_FILE.unlink()
    except OSError:
        pass


def forget() -> bool:
    removed = False
    try:
        import win32cred

        win32cred.CredDelete(CRED_TARGET, win32cred.CRED_TYPE_GENERIC, 0)
        removed = True
    except Exception:
        pass
    try:
        if _FALLBACK_FILE.is_file():
            _FALLBACK_FILE.unlink()
            removed = True
    except OSError:
        pass
    return removed
