"""Shared task metadata.

This module stays free of task implementations so game modules can describe
their tasks without importing the global registry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TaskSpec:
    key: str
    name: str
    description: str
    badge: str
    group: str = "每日任务"
    requires_ocr: bool = True
    requires_foreground: bool = False
    game: str = "wuthering"
    kind: str = "task"
    icon: str = ""
