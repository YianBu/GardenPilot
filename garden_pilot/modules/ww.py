"""鸣潮（WW）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import WW
from ..tasks.spec import TaskSpec
from .base import RunContext


DAILY_TASK = TaskSpec(
    key="daily",
    icon="routine",
    name="每日任务（完整流程）",
    description="自动完成登录、月卡、体力副本、日常奖励与邮件领取。",
    badge="日常",
    kind="engine",
    requires_ocr=True,
    game="wuthering",
)

GARDEN_TASK = TaskSpec(
    key="garden",
    icon="arch",
    name="鸣潮-周常乐园",
    description="自动完成周常乐园并领取每周积分奖励。",
    badge="周常",
    requires_ocr=False,
    requires_foreground=False,
    game="wuthering",
)


class WwModule:
    key = "wuthering"
    profile = WW

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return (DAILY_TASK, GARDEN_TASK)

    def schedule_modules(self) -> tuple[tuple[str, str, str, str], ...]:
        return (
            ("每天", "daily", "鸣潮每日", "鸣潮每日：自动完成登录、月卡、体力副本与日常领奖。"),
            ("每周", "garden", "鸣潮-周常乐园", "鸣潮-周常乐园：自动完成周常乐园并领取每周积分奖励。"),
        )

    def build_task(self, key: str, ctx: RunContext):
        if key != "garden":
            raise KeyError(f"unknown wuthering task: {key}")
        from ..ww.runner import GardenRunner

        return GardenRunner(
            ctx.templates,
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
        )

    def close_session(self, on_log) -> bool:
        from ..session import close_game_session

        return close_game_session("wuthering", on_log)
