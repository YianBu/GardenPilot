"""内置游戏模块的共享接口。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from ..games import GameProfile
from ..tasks.spec import TaskSpec


@dataclass
class RunContext:
    """Everything a task implementation needs from the launcher."""

    game: GameProfile
    capture: object
    input: object
    ocr: object | None = None
    templates: object | None = None
    on_log: Callable[[str], None] | None = None
    on_status: Callable[[str], None] | None = None
    on_frame: Callable[[object], None] | None = None
    stop_check: Callable[[], bool] | None = None


class GameModule(Protocol):
    """A game's metadata, task catalogue and task factory."""

    key: str
    profile: GameProfile

    def task_specs(self) -> tuple[TaskSpec, ...]: ...

    def schedule_modules(self) -> tuple[tuple[str, str, str, str], ...]: ...

    def build_task(self, key: str, ctx: RunContext): ...

    def close_session(self, on_log: Callable[[str], None]) -> bool: ...
