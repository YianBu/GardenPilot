"""二重螺旋（DNA）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import DNA
from ..tasks.spec import TaskSpec
from .base import RunContext


DNA_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="dna_daily",
        icon="routine",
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
    ),
    TaskSpec(
        key="dna_mijin",
        icon="maze",
        name="二重螺旋-迷津",
        description="在云游戏中自动进入迷津，按角色手法战斗、领取时之纺线并循环下一局。",
        badge="活动",
        group="周常任务",
        requires_ocr=False,
        requires_foreground=False,
        game="dna",
    ),
)


class DnaModule:
    key = "dna"
    profile = DNA
    # The cloud client lives in a Playwright-controlled Edge window, so the
    # generic window lookup must not expect a game process.
    owns_game_session = True

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return DNA_TASKS

    def schedule_modules(self):
        return (
            ("每天", "dna_daily", "二重螺旋每日", "二重螺旋每日：自动完成夜航手册 3 轮与每日领奖。"),
            (
                "每周",
                "dna_mijin",
                "二重螺旋-迷津",
                "二重螺旋-迷津：自动进入迷津并按止流角色循环战斗，领取本周行迹奖励。",
            ),
        )

    def build_task(self, key: str, ctx: RunContext):
        from ..dna.tasks import DnaDailyTask, DnaMijinTask

        task_class = {
            "dna_daily": DnaDailyTask,
            "dna_mijin": DnaMijinTask,
        }.get(key)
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
