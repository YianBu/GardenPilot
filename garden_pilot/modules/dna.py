"""二重螺旋（DNA）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from pathlib import Path

from ..games import DNA
from ..task_spec import TaskSpec
from .base import BaseGameModule, RunContext


DNA_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="dna_daily",
        name="二重螺旋每日",
        description=(
            "自动启动云游戏，完成夜航手册 LV80 与避险或扼守 3 轮，"
            "回今日行程领取全部奖励和 200 档。"
        ),
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="dna",
        factory="garden_pilot.dna.tasks:DnaDailyTask",
    ),
    TaskSpec(
        key="dna_mijin",
        name="二重螺旋-迷津",
        description="在云游戏中自动进入迷津，按角色手法战斗、领取时之纺线并循环下一局。",
        badge="活动",
        group="周常任务",
        requires_ocr=False,
        requires_foreground=False,
        game="dna",
        weekly=True,
        weekly_day=0,
        factory="garden_pilot.dna.tasks:DnaMijinTask",
    ),
)


class DnaModule(BaseGameModule):
    key = "dna"
    profile = DNA
    schedule_last = True
    plan_lane = "cloud"
    # The cloud client lives in a Playwright-controlled Edge window, so the
    # generic window lookup must not expect a game process.
    owns_game_session = True
    selftest_path = "garden_pilot.dna.selftest"

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return DNA_TASKS

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return (
            ("dna_daily", "二重螺旋每日", "二重螺旋每日：自动完成夜航手册 3 轮与每日领奖。"),
        )

    def validate_run_settings(self) -> None:
        from ..dna.settings import (
            DAILY_COMBAT_CONFIGS, DAILY_COMBAT_DEFAULTS, load_mijin_task_config, load_settings, load_task_config,
        )

        settings = load_settings(strict=True)
        for name in DAILY_COMBAT_CONFIGS:
            load_task_config(name, DAILY_COMBAT_DEFAULTS, strict=True)
        if "mijin" in settings.extra_tasks:
            load_mijin_task_config(strict=True)

    def daily_entry(self) -> str:
        return "dna_daily"

    def build_task(self, key: str, ctx: RunContext):
        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown dna task: {key}")
        return task_class(
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
            stop_check=ctx.stop_check,
        )

    def close_session(self, on_log) -> bool:
        return True

    def close_after_run(self, on_log) -> bool:
        """运行成功后的「完成后退出」：关闭云游戏客户端进程。"""
        from ..session import close_game_session

        return close_game_session(self.key, on_log, after_run=True)

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult

        entry = Path(__file__).resolve().parent.parent / "dna" / "engine_main.py"
        if entry.is_file():
            return [CheckResult("二重螺旋引擎", "ok", str(entry))]
        return [CheckResult("二重螺旋引擎", "warn", f"未找到 {entry}")]

    def build_page(self, window):
        from ..dna.ui import DnaPage

        page = DnaPage()
        page.run_requested.connect(window.start)
        page.stop_requested.connect(window.stop)
        page.snapshot_requested.connect(window.snapshot)
        return page

    def board_for_keys(self, page, keys):
        panels = getattr(page, "panels", None)
        if not panels:
            return self.primary_board(page)
        return panels[1] if "dna_mijin" in keys else panels[0]

    def start_hotkey(self, window, page) -> None:
        window._hotkey_start_board(window._current_board())

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return (("dna/assets", "garden_pilot/dna/assets"),)

    def bundle_hidden_imports(self) -> tuple[str, ...]:
        return (
            "garden_pilot.dna.tasks",
            "garden_pilot.dna.engine_main",
            "garden_pilot.dna.engine_config",
            "garden_pilot.dna.runtime",
            "garden_pilot.dna.engine.mijin",
            "garden_pilot.dna.engine.config_tasks",
            "garden_pilot.dna.engine.daily",
            "garden_pilot.dna.engine.hedge",
            "garden_pilot.dna.engine.defence",
            "garden_pilot.dna.engine.dungeon_flow",
        )
