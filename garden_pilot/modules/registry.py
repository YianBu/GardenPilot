"""内置游戏模块注册表。"""

from __future__ import annotations

from collections.abc import Iterable

from ..tasks.spec import TaskSpec
from .base import GameModule, RunContext
from .dna import DnaModule
from .nte import NteModule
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

    def schedule_modules(self, repeat: str) -> tuple[tuple[str, str, str], ...]:
        modules: list[tuple[str, str, str]] = []
        for module in self.modules:
            for item_repeat, key, label, description in module.schedule_modules():
                if item_repeat == repeat:
                    modules.append((key, label, description))
        return tuple(modules)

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


REGISTRY = ModuleRegistry((WwModule(), NteModule(), DnaModule()))
