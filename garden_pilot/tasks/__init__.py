"""Automation tasks bundled with GardenPilot."""

from .registry import (
    DAILY_ENGINE_TASKS,
    DEFAULT_TASKS,
    SCHEDULE_MODULES,
    SCHEDULE_MODULES_DAILY,
    SCHEDULE_MODULES_WEEKLY,
    TASK_SPECS,
    TaskSpec,
    build_task,
    get_spec,
    group_by_game,
    group_task_keys,
    notification_task_label,
    report_task_label,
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
    "TASK_SPECS",
    "TaskSpec",
    "build_task",
    "get_spec",
    "group_by_game",
    "group_task_keys",
    "notification_task_label",
    "report_task_label",
    "schedule_plan_name",
    "schedule_modules_for",
    "task_names",
]
