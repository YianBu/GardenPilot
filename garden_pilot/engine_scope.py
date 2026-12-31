"""同一 Python 进程只允许一个引擎修改导入路径、别名、参数和标准流。"""

from __future__ import annotations

import sys
import threading
import time
from contextlib import contextmanager
from functools import wraps
from inspect import signature
from pathlib import Path

_gate = threading.RLock()
_local = threading.local()


def _aliases():
    # 仅回滚宿主明确切换的兼容命名空间，不重置整个解释器的模块缓存。
    return {name: module for name, module in sys.modules.copy().items()
            if name.partition(".")[0] in ("src", "ok")}


@contextmanager
def preparing_imports():
    """允许当前引擎准备依赖，禁止其他线程在运行中切换别名。"""
    if not _gate.acquire(blocking=False):
        raise RuntimeError("引擎正在运行，暂时不能切换导入环境。")
    try:
        yield
    finally:
        _gate.release()


def prepare_runtime() -> None:
    """AP、SP 使用内部包名，仅共享运行时需要顶层导入路径。"""
    with preparing_imports():
        runtime = str(Path(__file__).resolve().parent / "runtime")
        while runtime in sys.path:
            sys.path.remove(runtime)
        sys.path.insert(0, runtime)
        for name, module in _aliases().items():
            loader = getattr(getattr(module, "__spec__", None), "loader", None)
            if type(loader).__name__ == "_ExternalAliasLoader":
                sys.modules.pop(name, None)


@contextmanager
def engine_scope(cancelled, *, timeout=15.0):
    """在改动环境前等待执行权。主线程不阻塞，取消和超时均不进入引擎。"""
    if getattr(_local, "active", False):
        raise RuntimeError("不能在引擎运行期间嵌套启动另一个引擎。")
    deadline = time.monotonic() + timeout
    if threading.current_thread() is threading.main_thread():
        deadline = 0
    while not cancelled():
        if _gate.acquire(timeout=max(0.0, min(0.1, deadline - time.monotonic()))):
            break
        if time.monotonic() >= deadline:
            yield False
            return
    else:
        yield False
        return
    try:
        if cancelled():
            yield False
            return
        _local.active = True
        argv, stdout, stderr = sys.argv, sys.stdout, sys.stderr
        arguments = argv[:] if isinstance(argv, list) else None
        path, entries = sys.path, sys.path[:]
        aliases = _aliases()
        try:
            yield True
        finally:
            if arguments is not None:
                argv[:] = arguments
            sys.argv, sys.stdout, sys.stderr = argv, stdout, stderr
            path[:] = entries
            sys.path = path
            for name in _aliases().keys() - aliases.keys():
                sys.modules.pop(name, None)
            sys.modules.update(aliases)
    finally:
        _local.active = False
        _gate.release()


def engine_entry(*, rejected=None):
    """在公开入口最外层进入保护范围，包含引擎导入、配置准备及清理。"""
    def decorate(fn):
        params = signature(fn)

        @wraps(fn)
        def invoke(*args, **kwargs):
            values = params.bind(*args, **kwargs).arguments
            stop = values.get("stop_requested")
            if stop is None:
                event = values.get("stop_event")
                stop = event.is_set if event is not None else lambda: False
            with engine_scope(stop) as acquired:
                if acquired:
                    return fn(*args, **kwargs)
            stopped = bool(stop())
            error = "" if stopped else "其他引擎尚未退出，本次未启动。"
            if error:
                values["on_log"](error)
            return rejected(stopped, error) if rejected else False

        return invoke

    return decorate
