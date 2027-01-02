"""Windows 子会话（GardenPilot）· 宿主机与子会话运行器之间的线路协议。

每条消息是一行 UTF-8 JSON；带 ``len`` 时后面紧跟 ``len`` 字节的二进制负载
（当前只用于预留的预览帧）。请求/应答用 ``id`` 对应，事件不带 ``id``，以
``event`` 字段区分（log / status / failed / finished）。

传输通道有两条：
- **命名管道**（主通道）：内核对象命名空间，跨会话、跨完整性级别都可达，
  不经过 TCP/IP 栈，不受本机回环防火墙/安全软件分流影响；使用重叠 I/O，
  读写互不阻塞。
- **本地回环 TCP**（兼容旧版运行器）：仅在状态文件没有管道名或管道连接失败
  时尝试。

双方属于同一个 Windows 用户，共享同一个项目目录：状态文件放在项目 ``cache``
目录下，避免子会话里的用户配置目录 ACL 拒绝写入。
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import socket
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

from ..game_packs import runner_revision

try:  # Windows 专属；其它平台只保留协议编解码（离线自检用 socketpair）。
    import _winapi
except ImportError:  # pragma: no cover - non-Windows
    _winapi = None  # type: ignore[assignment]

PROTOCOL_VERSION = 1
BUILD_ID = f"20270102.1-{runner_revision()}".rstrip("-")
AGENT_VERSION = 3  # 单项测试与运行位置绑定，旧运行器需重启。
HOST = "127.0.0.1"
PIPE_PREFIX = "GardenPilot-child-runner-"
PIPE_BUFFER = 65536
PIPE_MAX_INSTANCES = 128


class AgentError(RuntimeError):
    """运行器返回错误或无法连接。"""


def state_dir() -> str:
    override = (os.environ.get("GARDENPILOT_CHILD_STATE_DIR") or "").strip()
    if override:
        path = Path(override)
    else:
        from ..paths import APP_DIR

        path = Path(APP_DIR) / "cache" / "child_session"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def runner_file() -> str:
    return os.path.join(state_dir(), "runner.json")


def config_file() -> str:
    return os.path.join(state_dir(), "runner_config.json")


def project_key(project_dir: str) -> str:
    return hashlib.sha1(
        os.path.normcase(os.path.abspath(project_dir)).encode("utf-8")
    ).hexdigest()[:12]


def pipe_name(project_dir: str) -> str:
    """运行器命名管道全名（按项目目录区分，本机全局可见）。"""
    return "\\\\.\\pipe\\" + PIPE_PREFIX + project_key(project_dir)


def read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_json(path: str, data) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1, default=str)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def send_message(sock, message: dict, payload: bytes | None = None) -> None:
    if payload:
        message = dict(message, len=len(payload))
    data = json.dumps(message, ensure_ascii=False, default=str).encode("utf-8") + b"\n"
    sock.sendall(data + payload if payload else data)


def read_message(reader):
    """读取一条消息，返回 ``(message, payload)``。"""
    line = reader.readline()
    if not line:
        raise ConnectionError("子会话运行器已关闭连接")
    message = json.loads(line)
    length = int(message.get("len") or 0)
    payload = b""
    while len(payload) < length:
        chunk = reader.read(length - len(payload))
        if not chunk:
            raise ConnectionError("子会话运行器在传输负载时关闭了连接")
        payload += chunk
    return message, payload


# ---------------------------------------------------------------- 命名管道


class _PipeReader:
    """把 :class:`PipeChannel` 包装成带缓冲的二进制读流（readline / read）。"""

    def __init__(self, channel: "PipeChannel") -> None:
        self._channel = channel
        self._buffer = bytearray()

    def _fill(self) -> None:
        chunk = self._channel._read_some(PIPE_BUFFER)  # noqa: SLF001 - internal reader
        if not chunk:
            raise ConnectionError("子会话运行器已关闭连接")
        self._buffer.extend(chunk)

    def readline(self) -> bytes:
        while True:
            index = self._buffer.find(b"\n")
            if index >= 0:
                line = bytes(self._buffer[: index + 1])
                del self._buffer[: index + 1]
                return line
            self._fill()

    def read(self, size: int) -> bytes:
        size = int(size)
        if size <= 0:
            return b""
        while len(self._buffer) < size:
            self._fill()
        data = bytes(self._buffer[:size])
        del self._buffer[:size]
        return data


class PipeChannel:
    """重叠 I/O 的命名管道连接，接口仿 socket（sendall / makefile / settimeout / close）。

    ``settimeout(None)`` 时读操作一直阻塞到有数据或连接断开；设置超时后读操作
    超时会取消挂起的读取并抛 :class:`TimeoutError`（已到达的数据照常返回）。
    """

    def __init__(self, handle: int, name: str = "") -> None:
        if _winapi is None:  # pragma: no cover - Windows only
            raise AgentError("命名管道仅支持 Windows")
        self._handle = int(handle)
        self.name = name
        self._reader = _PipeReader(self)
        self._send_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._timeout: float | None = None
        self._closed = False
        self._read_ov = None
        self._write_ov = None

    def settimeout(self, seconds) -> None:
        self._timeout = None if seconds is None else max(0.0, float(seconds))

    def gettimeout(self):
        return self._timeout

    def makefile(self, mode: str = "rb"):
        return self._reader

    # -- send
    def sendall(self, data) -> None:
        view = memoryview(data)
        with self._send_lock:
            while len(view):
                with self._state_lock:
                    if self._closed:
                        raise ConnectionError("命名管道已关闭")
                    try:
                        ov, err = _winapi.WriteFile(self._handle, bytes(view), overlapped=True)
                    except OSError as exc:
                        raise ConnectionError(f"命名管道写入失败：{exc}") from exc
                    self._write_ov = ov
                try:
                    if err == _winapi.ERROR_IO_PENDING:
                        _winapi.WaitForMultipleObjects([ov.event], False, _winapi.INFINITE)
                    written, err = ov.GetOverlappedResult(True)
                except OSError as exc:
                    raise ConnectionError(f"命名管道写入失败：{exc}") from exc
                finally:
                    with self._state_lock:
                        self._write_ov = None
                if err == _winapi.ERROR_OPERATION_ABORTED:
                    raise ConnectionError("命名管道已关闭")
                if err != 0 or written <= 0:
                    raise ConnectionError(f"命名管道写入失败（{err}）")
                view = view[written:]

    # -- receive
    def _read_some(self, size: int) -> bytes:
        timeout = self._timeout
        with self._state_lock:
            if self._closed:
                raise ConnectionError("命名管道已关闭")
            try:
                ov, err = _winapi.ReadFile(self._handle, int(size), overlapped=True)
            except OSError as exc:
                raise ConnectionError(f"子会话运行器已断开：{exc}") from exc
            self._read_ov = ov
        try:
            wait = _winapi.WAIT_OBJECT_0
            if err == _winapi.ERROR_IO_PENDING:
                wait_ms = _winapi.INFINITE if timeout is None else max(1, int(timeout * 1000))
                wait = _winapi.WaitForMultipleObjects([ov.event], False, wait_ms)
                if wait != _winapi.WAIT_OBJECT_0:
                    try:
                        ov.cancel()
                    except Exception:
                        pass
            try:
                nread, err = ov.GetOverlappedResult(True)
            except OSError as exc:
                if wait != _winapi.WAIT_OBJECT_0:
                    raise TimeoutError("子会话运行器响应超时") from exc
                raise ConnectionError(f"子会话运行器已断开：{exc}") from exc
            if wait != _winapi.WAIT_OBJECT_0:
                if err == 0 and nread > 0:
                    return bytes(ov.getbuffer())
                raise TimeoutError("子会话运行器响应超时")
            if err != 0:
                raise ConnectionError(f"子会话运行器已断开（{err}）")
            if nread <= 0:
                raise ConnectionError("子会话运行器已关闭连接")
            return bytes(ov.getbuffer())
        finally:
            with self._state_lock:
                self._read_ov = None

    # -- close
    def shutdown(self, how: int = socket.SHUT_RDWR) -> None:
        self.close()

    def close(self) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            handle = self._handle
            self._handle = 0
            pending = [ov for ov in (self._read_ov, self._write_ov) if ov is not None]
        for ov in pending:
            try:
                ov.cancel()
            except Exception:
                pass
        try:
            _winapi.CloseHandle(handle)
        except Exception:
            pass


def _pipe_security_descriptor_ptr():
    """只允许当前用户、SYSTEM 与 Administrators 访问管道的安全描述符（失败返回 None）。"""
    try:
        import win32api
        import win32security

        token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        sddl = "D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GA;;;%s)" % win32security.ConvertSidToStringSid(sid)
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
        ]
        descriptor = ctypes.c_void_p()
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, 1, ctypes.byref(descriptor), None
        ):
            return None
        return descriptor
    except Exception:
        return None


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


def create_pipe_instance(name: str, first: bool = False) -> int:
    """创建并返回一个等待连接的命名管道实例句柄（重叠 I/O，字节流模式）。"""
    if _winapi is None:  # pragma: no cover - Windows only
        raise AgentError("命名管道仅支持 Windows")
    flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
    if first:
        flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
    # PIPE_TYPE_BYTE(0) | PIPE_READMODE_BYTE(0) | PIPE_WAIT(0)
    open_mode = 0 | _winapi.PIPE_WAIT
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    descriptor = _pipe_security_descriptor_ptr()
    attributes = _SecurityAttributes()
    attributes.nLength = ctypes.sizeof(_SecurityAttributes)
    attributes.lpSecurityDescriptor = descriptor.value if descriptor else None
    attributes.bInheritHandle = False
    try:
        handle = kernel32.CreateNamedPipeW(
            name,
            flags,
            open_mode,
            PIPE_MAX_INSTANCES,
            PIPE_BUFFER,
            PIPE_BUFFER,
            0,
            ctypes.byref(attributes) if descriptor else None,
        )
        if not handle or handle == wintypes.HANDLE(-1).value:
            error = ctypes.get_last_error()
            raise OSError(error, ctypes.FormatError(error).strip(), name)
        return int(handle)
    finally:
        if descriptor:
            try:
                ctypes.WinDLL("kernel32", use_last_error=True).LocalFree(descriptor)
            except Exception:
                pass


def accept_pipe(handle: int, stop_event=None, poll: float = 0.5) -> bool:
    """等待客户端连接已创建的管道实例；``stop_event`` 置位时放弃并返回 False。"""
    if _winapi is None:  # pragma: no cover - Windows only
        raise AgentError("命名管道仅支持 Windows")
    try:
        ov = _winapi.ConnectNamedPipe(handle, overlapped=True)
    except OSError as exc:
        if exc.winerror == _winapi.ERROR_PIPE_CONNECTED:
            return True
        if exc.winerror == _winapi.ERROR_NO_DATA:
            return False
        raise
    interval = max(50, int(poll * 1000))
    while True:
        wait = _winapi.WaitForMultipleObjects([ov.event], False, interval)
        if wait == _winapi.WAIT_OBJECT_0:
            break
        if stop_event is not None and stop_event.is_set():
            try:
                ov.cancel()
            except Exception:
                pass
            try:
                ov.GetOverlappedResult(True)
            except OSError:
                pass
            return False
    try:
        _nread, err = ov.GetOverlappedResult(True)
    except OSError as exc:
        if exc.winerror in (
            _winapi.ERROR_NO_DATA,
            _winapi.ERROR_OPERATION_ABORTED,
            233,  # ERROR_PIPE_NOT_CONNECTED
        ):
            return False
        raise
    if err in (0,):
        return True
    if err in (_winapi.ERROR_NO_DATA, _winapi.ERROR_OPERATION_ABORTED):
        return False
    raise OSError(err, "ConnectNamedPipe 失败")


def connect_pipe(name: str, timeout: float = 3.0) -> PipeChannel:
    """连接运行器命名管道；管道实例短暂繁忙时在超时内重试。"""
    if _winapi is None:  # pragma: no cover - Windows only
        raise AgentError("命名管道仅支持 Windows")
    deadline = time.monotonic() + max(0.05, float(timeout))
    last_error: OSError | None = None
    while True:
        remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
        try:
            _winapi.WaitNamedPipe(name, min(remaining_ms, 200))
            handle = _winapi.CreateFile(
                name,
                _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
                0,
                0,
                _winapi.OPEN_EXISTING,
                _winapi.FILE_FLAG_OVERLAPPED,
                0,
            )
            return PipeChannel(handle, name)
        except OSError as exc:
            last_error = exc
            if exc.winerror not in (
                _winapi.ERROR_SEM_TIMEOUT,
                _winapi.ERROR_PIPE_BUSY,
                2,  # ERROR_FILE_NOT_FOUND：运行器还没创建第一个管道实例
            ):
                raise AgentError(f"无法连接子会话运行器命名管道：{exc}") from exc
            if time.monotonic() >= deadline:
                raise AgentError(f"无法连接子会话运行器命名管道：{exc}") from exc
            time.sleep(0.03)
