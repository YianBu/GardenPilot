"""Automation tasks bundled with GardenPilot."""

from .registry import (
    DAILY_ENGINE_TASKS,
    DEFAULT_TASKS,
    SCHEDULE_MODULES,
    SCHEDULE_MODULES_DAILY,
    SCHEDULE_MODULES_WEEKLY,
    SCHEDULE_PLANS,
    SCHEDULE_TASKS,
    TASK_SPECS,
    TaskSpec,
    build_task,
    expand_schedule_keys,
    get_spec,
    group_by_game,
    schedule_plan_name,
    schedule_modules_for,
    task_names,
)

__all__ = [
    "DAILY_ENGINE_TASKS",
    "DEFAULT_TASKS",
    "SCHEDULE_MODULES",
    "SCHEDULE_MODULES_DAILY",
    "SCHEDULE_MODULES_WEEKLY",
    "SCHEDULE_PLANS",
    "SCHEDULE_TASKS",
    "TASK_SPECS",
    "TaskSpec",
    "build_task",
    "expand_schedule_keys",
    "get_spec",
    "group_by_game",
    "schedule_plan_name",
    "schedule_modules_for",
    "task_names",
]
