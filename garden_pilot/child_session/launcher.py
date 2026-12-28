"""Windows 子会话（GardenPilot）· 把子会话运行器直接启动进目标子会话。

参考同类脚本管理器的启动方式：优先用目标会话的登录令牌
（``WTSQueryUserToken`` 或 explorer 等交互进程的令牌）通过
``CreateProcessAsUserW`` 直接启动；主进程是管理员时创建一个一次性 SYSTEM
计划任务来启动；否则弹一次 UAC 让提权助手创建该计划任务。这样运行器在
子会话里以管理员身份启动，不需要在子会话内部再确认 UAC。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
import time
import uuid
from ctypes import wintypes
from xml.sax.saxutils import escape as xml_escape

from . import host, win_api

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_DUPLICATE = 0x0002
_TOKEN_QUERY = 0x0008
_TOKEN_ADJUST_PRIVILEGES = 0x0020
_SE_PRIVILEGE_ENABLED = 0x00000002
_MAXIMUM_ALLOWED = 0x02000000
_SECURITY_IMPERSONATION = 2
_TOKEN_PRIMARY = 1
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NO_WINDOW = 0x08000000
_TOKEN_ELEVATION_TYPE = 18
_TOKEN_LINKED_TOKEN = 19
_TOKEN_ELEVATION_TYPE_LIMITED = 3
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_ERROR_CANCELLED = 1223

_ANCHOR_PROCESSES = ("explorer.exe", "sihost.exe")


class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class _LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", _LUID), ("Attributes", wintypes.DWORD)]


class _TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", _LUID_AND_ATTRIBUTES * 1)]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def _advapi32():
    lib = ctypes.WinDLL("advapi32", use_last_error=True)
    lib.OpenProcessToken.restype = wintypes.BOOL
    lib.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    lib.LookupPrivilegeValueW.restype = wintypes.BOOL
    lib.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(_LUID)]
    lib.AdjustTokenPrivileges.restype = wintypes.BOOL
    lib.AdjustTokenPrivileges.argtypes = [
        wintypes.HANDLE,
        wintypes.BOOL,
        ctypes.POINTER(_TOKEN_PRIVILEGES),
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    lib.GetTokenInformation.restype = wintypes.BOOL
    lib.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    lib.DuplicateTokenEx.restype = wintypes.BOOL
    lib.DuplicateTokenEx.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    lib.CreateProcessAsUserW.restype = wintypes.BOOL
    lib.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOW),
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    return lib


def _kernel32():
    lib = ctypes.WinDLL("kernel32", use_last_error=True)
    lib.GetCurrentProcess.restype = wintypes.HANDLE
    lib.GetCurrentProcess.argtypes = []
    lib.OpenProcess.restype = wintypes.HANDLE
    lib.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    lib.CloseHandle.restype = wintypes.BOOL
    lib.CloseHandle.argtypes = [wintypes.HANDLE]
    lib.WaitForSingleObject.restype = wintypes.DWORD
    lib.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    lib.GetExitCodeProcess.restype = wintypes.BOOL
    lib.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    return lib


def _wtsapi32():
    lib = ctypes.WinDLL("wtsapi32", use_last_error=True)
    lib.WTSQueryUserToken.restype = wintypes.BOOL
    lib.WTSQueryUserToken.argtypes = [wintypes.ULONG, ctypes.POINTER(wintypes.HANDLE)]
    return lib


def _userenv():
    lib = ctypes.WinDLL("userenv", use_last_error=True)
    lib.CreateEnvironmentBlock.restype = wintypes.BOOL
    lib.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.BOOL]
    lib.DestroyEnvironmentBlock.restype = wintypes.BOOL
    lib.DestroyEnvironmentBlock.argtypes = [ctypes.c_void_p]
    return lib


def _try_enable_privilege(privilege_name: str) -> None:
    advapi = _advapi32()
    kernel = _kernel32()
    token = wintypes.HANDLE()
    try:
        if not advapi.OpenProcessToken(
            kernel.GetCurrentProcess(), _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY, ctypes.byref(token)
        ):
            return
        luid = _LUID()
        if not advapi.LookupPrivilegeValueW(None, privilege_name, ctypes.byref(luid)):
            return
        tp = _TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
        advapi.AdjustTokenPrivileges(token, False, ctypes.byref(tp), 0, None, None)
    except Exception:
        pass
    finally:
        if token.value:
            kernel.CloseHandle(token)


def _try_get_linked_elevated_token(token: wintypes.HANDLE):
    advapi = _advapi32()
    kernel = _kernel32()
    elev_type = wintypes.DWORD()
    ret_len = wintypes.DWORD()
    if not advapi.GetTokenInformation(
        token, _TOKEN_ELEVATION_TYPE, ctypes.byref(elev_type), ctypes.sizeof(elev_type), ctypes.byref(ret_len)
    ):
        return None
    if elev_type.value != _TOKEN_ELEVATION_TYPE_LIMITED:
        return None
    raw_linked = wintypes.HANDLE()
    if not advapi.GetTokenInformation(
        token, _TOKEN_LINKED_TOKEN, ctypes.byref(raw_linked), ctypes.sizeof(raw_linked), ctypes.byref(ret_len)
    ):
        return None
    if not raw_linked.value:
        return None
    primary = wintypes.HANDLE()
    try:
        if advapi.DuplicateTokenEx(
            raw_linked, _MAXIMUM_ALLOWED, None, _SECURITY_IMPERSONATION, _TOKEN_PRIMARY, ctypes.byref(primary)
        ):
            return primary
        return None
    finally:
        kernel.CloseHandle(raw_linked)


def _create_process_as_user(
    primary_token: wintypes.HANDLE, session_id: int, command_line: str, work_dir: str, elevated: bool
) -> tuple[bool, int, str]:
    if not win_api.token_matches_session(primary_token.value, session_id):
        return False, 0, f"子会话 {session_id} 的令牌与登录用户不符或用户尚未就绪"
    advapi = _advapi32()
    kernel = _kernel32()
    userenv = _userenv()
    env_block = ctypes.c_void_p()
    try:
        if not userenv.CreateEnvironmentBlock(ctypes.byref(env_block), primary_token, False) or not env_block.value:
            return False, 0, f"子会话 {session_id} 用户环境尚未就绪（错误 {ctypes.get_last_error()}）"
        si = _STARTUPINFOW()
        si.cb = ctypes.sizeof(_STARTUPINFOW)
        si.lpDesktop = r"winsta0\default"
        pi = _PROCESS_INFORMATION()
        cmd_buf = ctypes.create_unicode_buffer(command_line)
        if advapi.CreateProcessAsUserW(
            primary_token,
            None,
            cmd_buf,
            None,
            None,
            False,
            _CREATE_UNICODE_ENVIRONMENT | _CREATE_NO_WINDOW,
            env_block,
            work_dir,
            ctypes.byref(si),
            ctypes.byref(pi),
        ):
            pid = int(pi.dwProcessId)
            kernel.CloseHandle(pi.hThread)
            kernel.CloseHandle(pi.hProcess)
            role = "管理员" if elevated else "普通用户"
            return True, pid, f"已在子会话 {session_id} 中启动运行器（{role}，PID {pid}）"
        err = ctypes.get_last_error()
        return False, 0, f"CreateProcessAsUserW 启动子会话 {session_id} 失败（错误 {err}）"
    finally:
        if env_block.value:
            userenv.DestroyEnvironmentBlock(env_block)


def _launch_from_token(
    token: wintypes.HANDLE, session_id: int, command_line: str, work_dir: str, elevate: bool
) -> tuple[bool, int, str]:
    advapi = _advapi32()
    kernel = _kernel32()
    linked = None
    primary = wintypes.HANDLE()
    try:
        if elevate:
            linked = _try_get_linked_elevated_token(token)
            if linked is not None:
                ok, pid, msg = _create_process_as_user(
                    linked, session_id, command_line, work_dir, elevated=True
                )
                if ok:
                    return ok, pid, msg
        if not advapi.DuplicateTokenEx(
            token, _MAXIMUM_ALLOWED, None, _SECURITY_IMPERSONATION, _TOKEN_PRIMARY, ctypes.byref(primary)
        ):
            err = ctypes.get_last_error()
            return False, 0, f"DuplicateTokenEx 失败（错误 {err}）"
        return _create_process_as_user(primary, session_id, command_line, work_dir, elevated=False)
    finally:
        if primary.value:
            kernel.CloseHandle(primary)
        if linked is not None and linked.value:
            kernel.CloseHandle(linked)


def desktop_process_ids(session_id: int) -> list[int]:
    import psutil

    by_name = {name: [] for name in _ANCHOR_PROCESSES}
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            name = (proc.info["name"] or "").lower()
            if name in by_name and win_api.process_session_id(proc.info["pid"]) == session_id:
                by_name[name].append(proc.info["pid"])
        except Exception:
            continue
    pids = []
    for name in _ANCHOR_PROCESSES:
        pids.extend(by_name[name])
    return pids


def launch_in_session(
    session_id: int,
    executable: str,
    arguments: str,
    working_dir: str | None = None,
    elevate: bool = True,
) -> tuple[bool, int, str]:
    """用 WTS 会话令牌或交互进程令牌把可执行文件启动进 ``session_id``。"""
    if not os.path.exists(executable):
        return False, 0, f"找不到可执行文件：{executable}"
    for priv in ("SeDebugPrivilege", "SeAssignPrimaryTokenPrivilege", "SeIncreaseQuotaPrivilege", "SeTcbPrivilege"):
        _try_enable_privilege(priv)

    command_line = f'"{executable}" {arguments}'.strip()
    work_dir = working_dir or os.path.dirname(executable) or os.getcwd()
    kernel = _kernel32()
    advapi = _advapi32()

    wts_token = wintypes.HANDLE()
    if _wtsapi32().WTSQueryUserToken(int(session_id), ctypes.byref(wts_token)) and wts_token.value:
        try:
            ok, pid, msg = _launch_from_token(wts_token, session_id, command_line, work_dir, elevate=elevate)
            if ok:
                return ok, pid, msg
        finally:
            kernel.CloseHandle(wts_token)

    anchor_pids = desktop_process_ids(session_id)
    if not anchor_pids:
        return False, 0, f"子会话 {session_id} 里还没有交互桌面进程"
    last_error = "未尝试启动"
    for pid in anchor_pids:
        h_proc = kernel.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h_proc:
            last_error = f"OpenProcess(pid={pid}) 失败（错误 {ctypes.get_last_error()}）"
            continue
        h_token = wintypes.HANDLE()
        try:
            if not advapi.OpenProcessToken(h_proc, _TOKEN_DUPLICATE | _TOKEN_QUERY, ctypes.byref(h_token)):
                last_error = f"OpenProcessToken(pid={pid}) 失败（错误 {ctypes.get_last_error()}）"
                continue
            ok, new_pid, msg = _launch_from_token(h_token, session_id, command_line, work_dir, elevate=elevate)
            if ok:
                return ok, new_pid, msg
            last_error = msg
        finally:
            if h_token.value:
                kernel.CloseHandle(h_token)
            kernel.CloseHandle(h_proc)
    return False, 0, last_error


def _build_system_task_xml(executable: str, arguments: str, working_dir: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        "  <Principals>\n"
        '    <Principal id="Author">\n'
        "      <UserId>S-1-5-18</UserId>\n"
        "      <RunLevel>HighestAvailable</RunLevel>\n"
        "    </Principal>\n"
        "  </Principals>\n"
        "  <Settings>\n"
        "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
        "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
        "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
        "    <AllowHardTerminate>true</AllowHardTerminate>\n"
        "    <StartWhenAvailable>false</StartWhenAvailable>\n"
        "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n"
        "    <AllowStartOnDemand>true</AllowStartOnDemand>\n"
        "    <Enabled>true</Enabled>\n"
        "    <Hidden>true</Hidden>\n"
        "    <ExecutionTimeLimit>PT1M</ExecutionTimeLimit>\n"
        "  </Settings>\n"
        '  <Actions Context="Author">\n'
        "    <Exec>\n"
        f"      <Command>{xml_escape(executable)}</Command>\n"
        f"      <Arguments>{xml_escape(arguments)}</Arguments>\n"
        f"      <WorkingDirectory>{xml_escape(working_dir)}</WorkingDirectory>\n"
        "    </Exec>\n"
        "  </Actions>\n"
        "</Task>\n"
    )


def _run_schtasks(args: list[str], timeout: float = 15.0) -> tuple[int, str]:
    proc = subprocess.run(
        ["schtasks.exe", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW,
    )
    output = f"{proc.stdout or ''} {proc.stderr or ''}".strip()
    return proc.returncode, output


def launch_via_system_task(session_id: int, project_dir: str, elevate: bool = True) -> tuple[bool, str]:
    """在本机创建一个一次性 SYSTEM 计划任务，把运行器启动进子会话。"""
    task_name = f"GardenPilot_ChildRunner_{uuid.uuid4().hex}"
    xml_path = os.path.join(tempfile.gettempdir(), f"{task_name}.xml")
    no_elev = "" if elevate else " --no-elevate"
    arguments = (
        f'{host.runner_prefix()} --launch-in-session {int(session_id)} '
        f'--project "{project_dir}"{no_elev}'
    )
    xml = _build_system_task_xml(host.runner_executable(), arguments, project_dir)
    created = False
    try:
        with open(xml_path, "w", encoding="utf-16") as handle:
            handle.write(xml)
        code, out = _run_schtasks(["/Create", "/TN", task_name, "/XML", xml_path, "/F"])
        if code != 0:
            return False, f"schtasks /Create 失败（{code}）：{out}"
        created = True
        code, out = _run_schtasks(["/Run", "/TN", task_name])
        if code != 0:
            return False, f"schtasks /Run 失败（{code}）：{out}"
        return True, f"已创建一次性 SYSTEM 任务启动子会话 {session_id} 的运行器"
    except Exception as exc:
        return False, f"一次性 SYSTEM 任务启动失败：{exc}"
    finally:
        try:
            os.remove(xml_path)
        except OSError:
            pass
        if created:
            time.sleep(1.5)
            try:
                _run_schtasks(["/Delete", "/TN", task_name, "/F"])
            except Exception:
                pass


def _launch_via_host_uac(session_id: int, project_dir: str, elevate: bool = True) -> tuple[bool, str]:
    """宿主机弹一次 UAC，由提权助手创建一次性 SYSTEM 任务。"""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.restype = wintypes.BOOL
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_SHELLEXECUTEINFOW)]
    kernel = _kernel32()

    no_elev = "" if elevate else " --no-elevate"
    params = (
        f'{host.runner_prefix()} --launch-helper {int(session_id)} '
        f'--project "{project_dir}"{no_elev}'
    )
    sei = _SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
    sei.fMask = _SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = host.runner_executable()
    sei.lpParameters = params
    sei.lpDirectory = project_dir
    sei.nShow = 0
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        err = ctypes.get_last_error()
        if err == _ERROR_CANCELLED:
            return False, "已取消启动子会话运行器所需的 UAC 提权"
        return False, f"ShellExecuteExW(runas) 失败（错误 {err}）"
    if not sei.hProcess:
        return False, "提权助手没有返回进程句柄"
    try:
        kernel.WaitForSingleObject(sei.hProcess, 30000)
        exit_code = wintypes.DWORD()
        if kernel.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code)) and exit_code.value == 0:
            return True, f"已通过 UAC 助手在子会话 {session_id} 中启动运行器"
        return False, f"提权助手退出码 {exit_code.value}"
    finally:
        kernel.CloseHandle(sei.hProcess)


def launch_runner_in_session(session_id: int, project_dir: str, elevate: bool = True) -> tuple[bool, str]:
    """把 GardenPilot 子会话运行器启动进指定子会话。

    1. 直接用 CreateProcessAsUserW（主进程已是管理员时成功）；
    2. 主进程是管理员时创建一个一次性 SYSTEM 计划任务；
    3. 否则弹一次宿主机 UAC，由提权助手执行第 2 步。
    """
    ok, _pid, msg = launch_in_session(
        session_id,
        host.runner_executable(),
        host.runner_launch_arguments(project_dir, elevate=elevate),
        working_dir=project_dir,
        elevate=elevate,
    )
    if ok:
        return True, msg
    if win_api.is_elevated():
        return launch_via_system_task(session_id, project_dir, elevate=elevate)
    return _launch_via_host_uac(session_id, project_dir, elevate=elevate)
