"""内置游戏模块注册表。"""

from __future__ import annotations

from collections.abc import Iterable

from ..task_spec import TASK_GROUPS, TaskSpec
from .ap import ApModule
from .base import GameModule, RunContext
from .dna import DnaModule
from .nte import NteModule
from .sp import SpModule
from .ww import WwModule


class ModuleRegistry:
    def __init__(self, modules: Iterable[GameModule]) -> None:
        self.modules = tuple(modules)
        self._by_game: dict[str, GameModule] = {}
        self._by_task: dict[str, TaskSpec] = {}
        specs: list[TaskSpec] = []
        for module in self.modules:
            if module.key in self._by_game:
                raise ValueError(f"duplicate game module: {module.key}")
            self._by_game[module.key] = module
            for spec in module.task_specs():
                if spec.game != module.key:
                    raise ValueError(
                        f"task {spec.key} belongs to {spec.game}, not {module.key}"
                    )
                if spec.key in self._by_task:
                    raise ValueError(f"duplicate task key: {spec.key}")
                if spec.group not in TASK_GROUPS:
                    raise ValueError(
                        f"task {spec.key} has unknown group {spec.group!r}; "
                        f"expected one of {TASK_GROUPS}"
                    )
                if spec.weekly_day is not None:
                    if not spec.weekly:
                        raise ValueError(
                            f"task {spec.key} sets weekly_day without weekly=True"
                        )
                    if not (0 <= int(spec.weekly_day) <= 6):
                        raise ValueError(
                            f"task {spec.key} has invalid weekly_day: {spec.weekly_day}"
                        )
                self._by_task[spec.key] = spec
                specs.append(spec)
        self._specs = tuple(specs)

    def get(self, game_key: str) -> GameModule:
        try:
            return self._by_game[game_key]
        except KeyError as exc:
            raise KeyError(f"unknown game module: {game_key}") from exc

    def specs(self) -> tuple[TaskSpec, ...]:
        return self._specs

    def engine_specs(self) -> tuple[TaskSpec, ...]:
        return tuple(spec for spec in self._specs if spec.kind == "engine")

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return tuple(spec for spec in self._specs if spec.kind != "engine")

    def specs_for(self, game: str) -> tuple[TaskSpec, ...]:
        return tuple(spec for spec in self.task_specs() if spec.game == game)

    def get_spec(self, key: str) -> TaskSpec:
        try:
            return self._by_task[key]
        except KeyError as exc:
            raise KeyError(f"unknown task: {key}") from exc

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        modules: list[tuple[str, str, str]] = []
        for module in self.modules:
            modules.extend(module.schedule_modules())
        return tuple(modules)

    def plan_lane(self, game_key: str) -> str:
        """计划固定行：客户端行 ``client`` 或云游戏行 ``cloud``；未知游戏回落客户端行。"""
        try:
            module = self._by_game[game_key]
        except KeyError:
            return "client"
        return str(getattr(module, "plan_lane", "client") or "client")

    def daily_entries(self) -> tuple[tuple[str, str], ...]:
        """``(game key, 每日入口 task key)``，按模块注册顺序。"""
        entries: list[tuple[str, str]] = []
        for module in self.modules:
            entry = module.daily_entry()
            if entry:
                entries.append((module.key, entry))
        return tuple(entries)

    def daily_task_keys(self) -> frozenset[str]:
        keys: set[str] = set()
        for module in self.modules:
            keys.update(module.daily_task_keys())
        return frozenset(keys)

    def daily_game_keys(self) -> tuple[str, ...]:
        return tuple(module.key for module in self.modules if module.daily_task_keys())

    def build_task(
        self,
        key: str,
        *,
        templates=None,
        capture,
        game_input,
        ocr=None,
        on_log=None,
        on_status=None,
        on_frame=None,
    ):
        spec = self.get_spec(key)
        module = self.get(spec.game)
        ctx = RunContext(
            game=module.profile,
            capture=capture,
            input=game_input,
            ocr=ocr,
            templates=templates,
            on_log=on_log,
            on_status=on_status,
            on_frame=on_frame,
        )
        return module.build_task(key, ctx)


REGISTRY = ModuleRegistry(
    (WwModule(), NteModule(), DnaModule(), ApModule(), SpModule())
)
