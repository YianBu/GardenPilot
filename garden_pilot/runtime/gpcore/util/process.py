"""Launch games and manage the engine's Windows process services."""
import argparse
import ctypes
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread

import psutil


_log = logging.getLogger(__name__)
WINDOWS_START_METHOD_START = "start"
WINDOWS_START_METHOD_OS_STARTFILE = "os.startfile"
_mutexes = {}


def is_admin():
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def run_in_new_thread(func):
    thread = Thread(target=func, name=getattr(func, "__name__", "EngineWorker"), daemon=True)
    thread.start()
    return thread


def check_mutex():
    import win32api
    import win32event
    import winerror
    import uuid

    folder = os.path.normcase(os.path.realpath(os.getcwd()))
    if folder not in _mutexes:
        lock = win32event.CreateMutex(None, False, "GardenPilot-" + str(uuid.uuid5(uuid.NAMESPACE_URL, folder)))
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            lock.Close()
            _log.warning("此目录已有运行中的引擎")
            return False
        _mutexes[folder] = lock
    return True


def _command_parts(command):
    value = os.fspath(command).strip()
    if value.startswith('"'):
        end = value.find('"', 1)
        if end > 0:
            return value[1:end], value[end + 1:].strip()
    if Path(value).is_file():
        return value, ""
    for boundary in re.finditer(r"\s+", value):
        candidate = value[:boundary.start()]
        if Path(candidate).is_file():
            return candidate, value[boundary.end():]
    return value, ""


def get_path(input_string):
    return _command_parts(input_string)[0]


def execute(game_cmd, arguments=None, start_method=WINDOWS_START_METHOD_START):
    if not game_cmd:
        return False
    try:
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", os.fspath(game_cmd)):
            os.startfile(game_cmd)
            return True
        program, existing_args = _command_parts(game_cmd)
        path = Path(program).absolute()
        if not path.is_file():
            return False
        args = " ".join(str(value) for value in (existing_args, arguments) if value)
        if start_method == WINDOWS_START_METHOD_OS_STARTFILE or path.suffix.lower() != ".exe":
            os.startfile(str(path), "open", args or None, str(path.parent), 5)
        else:
            command_line = subprocess.list2cmdline([str(path)])
            if args:
                command_line += " " + args
            subprocess.Popen(command_line, executable=str(path), cwd=str(path.parent),
                             creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
        return True
    except (OSError, ValueError, TypeError):
        _log.exception("无法启动游戏 %r", game_cmd)
        return False


def kill_exe(relative_path=None, abs_path=None):
    path = abs_path or relative_path
    if not path:
        return
    target = os.path.normcase(os.path.realpath(path))
    folder_match = not abs_path and os.path.isdir(target)
    own_processes = {os.getpid(), os.getppid()}
    for process in psutil.process_iter(["exe"]):
        if process.pid in own_processes or not process.info.get("exe"):
            continue
        candidate = os.path.normcase(os.path.realpath(process.info["exe"]))
        if candidate != target and not (folder_match and candidate.startswith(target.rstrip(os.sep) + os.sep)):
            continue
        try:
            if os.path.normcase(os.path.realpath(process.exe())) == candidate:
                process.kill()
        except psutil.NoSuchProcess:
            continue
        except psutil.Error:
            _log.warning("无法停止游戏进程 %s", process.pid, exc_info=True)


def _nvidia_smi(*flags):
    try:
        return subprocess.check_output(["nvidia-smi", *flags], text=True, errors="replace", timeout=3,
                                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""


def get_first_gpu_free_memory_mib():
    rows = _nvidia_smi("--query-gpu=memory.free", "--format=csv,noheader,nounits").splitlines()
    return int(rows[0].strip()) if rows and rows[0].strip().isdigit() else 0


def is_cuda_12_or_above():
    match = re.search(r"CUDA Version:\s*(\d+)\.", _nvidia_smi())
    return bool(match and int(match[1]) >= 12)


def parse_arguments_to_map(description="main script"):
    parser = argparse.ArgumentParser(description=description, add_help=False)
    parser.add_argument("--help", action="help")
    parser.add_argument("-t", "--task", type=int, default=0)
    parser.add_argument("-e", "--exit", action="store_true")
    parser.add_argument("-h", "--headless", action="store_true")
    return vars(parser.parse_known_args()[0])


def create_shortcut(exe_path=None, shortcut_name_post=None, description=None, target_path=None, arguments=None):
    from win32com.client import Dispatch

    target = Path(exe_path).absolute() if exe_path else Path(sys.executable) if getattr(sys, "frozen", False) else None
    if target is None or not target.is_file():
        return False
    base = Path(target_path) if target_path else Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
    if not base.is_dir():
        return False
    name = target.stem + (shortcut_name_post or "")
    destination = base / (name + ".lnk")
    try:
        shortcut = Dispatch("WScript.Shell").CreateShortcut(str(destination))
        shortcut.TargetPath = str(target)
        shortcut.WorkingDirectory = str(target.parent)
        shortcut.Description = description or name
        shortcut.IconLocation = str(target)
        shortcut.Arguments = arguments or ""
        shortcut.Save()
        return str(destination)
    except Exception:
        _log.exception("无法创建游戏任务快捷方式")
        return False


def prevent_sleeping(yes=True):
    flags = 0x80000000 | (0x2 if yes else 0)
    return ctypes.windll.kernel32.SetThreadExecutionState(flags)
