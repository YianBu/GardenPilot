"""步骤派发前的模块与位置约束。查询窗口的能力由桌面适配器传入。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from ..modules.base import ExecutionModule
from ..tasks import get_spec
from .plan import report_keys


class Route(Enum):
    WORKER = auto()
    LAUNCH = auto()
    MISSING = auto()


@dataclass(frozen=True)
class WorkerRequest:
    """在启动器之前固定选项，交接时只允许删去已失效的任务。"""

    keys: tuple[str, ...]
    location: object
    scheduled: bool
    use_ocr: bool
    foreground: bool
    exit_game: bool
    following_client: bool
    report_entries: tuple[str, ...]

    def validate(self, keys, location):
        if self.location is not location:
            raise ValueError("运行位置已改变，取消交接。")
        if not keys or any(get_spec(key).game != location.game_key for key in keys):
            raise ValueError("任务与执行位置不匹配，取消交接。")
        remaining = iter(self.keys)
        if any(key not in remaining for key in keys):
            raise ValueError("启动后的任务超出原始请求，取消交接。")

    def recorded_keys(self, keys):
        self.validate(keys, self.location)
        return report_keys(keys, self.report_entries)


def worker_route(module: ExecutionModule, location, allow_launch, *, find_window, ensure_size, log):
    """自管会话不探测窗口，子会话不查询或调整主桌面的游戏窗口。"""
    if location.game_key != module.key:
        raise ValueError("模块与执行位置不匹配。")
    if module.owns_game_session:
        return Route.WORKER
    if location.remote:
        return Route.LAUNCH if allow_launch else Route.WORKER
    if find_window(module.profile) is None:
        return Route.LAUNCH if allow_launch and module.launchable_without_window else Route.MISSING
    if module.keeps_window_size:
        ensure_size(module.profile, log)
    if allow_launch and module.launch_checks_existing_window:
        return Route.LAUNCH
    return Route.WORKER


def make_launcher(owner, module: ExecutionModule, keys, location):
    """创建失败须交给上层报告，不允许绕过启动检查直接运行任务。"""
    if location.remote:
        from .. import child_session

        executor = child_session.launch_executor(owner, module.key, keys)
    else:
        executor = module.launch_executor(owner, keys)
    if executor is None:
        raise RuntimeError(f"{module.profile.name}没有可用的启动器。")
    if executor.game_key != module.key or tuple(executor.task_keys) != tuple(keys):
        raise ValueError("启动器返回的游戏或任务与请求不一致。")
    return executor


def make_engine(owner, module: ExecutionModule, keys, location):
    """模块创建引擎时已受本次会话约束，包括窗口探测。"""
    from ..child_session import use_location

    if location.game_key != module.key or any(get_spec(key).game != module.key for key in keys):
        raise ValueError("引擎任务与执行位置不匹配。")
    with use_location(location):
        executor = module.engine_executor(owner, keys)
    if executor is None:
        raise RuntimeError(f"{module.profile.name}没有可用的引擎执行器。")
    if executor.game_key != module.key or executor.kind != "engine":
        raise ValueError("模块返回的引擎与任务不匹配。")
    executor.location = location
    return executor
