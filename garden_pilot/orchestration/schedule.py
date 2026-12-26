"""定时队列。显式传入时钟、计划快照和防重查询，不访问窗口或文件。"""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from ..plans import OneOffPlan, Plan, occurrence_key, queue_expired
from .plan import Selection, select_plan

Item = Plan | OneOffPlan


def _identity(item: Item):
    return type(item), item.id, getattr(item, "date_text", ""), item.time_text


def _label(item: Item):
    return "一次性计划" if isinstance(item, OneOffPlan) else "计划"


@dataclass(frozen=True)
class Dispatch:
    item: Item
    selection: Selection


@dataclass
class ScheduleQueue:
    waiting: list[Item] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)

    def revalidate(self, plans, one_offs, now: datetime, reset_hour: int, log: Callable):
        """排队中编辑卡片时使用新内容，保持原触发时刻。改期或删除则取消。"""
        enabled = [p for p in plans if p.enabled and p.active_task_keys]
        current = {_identity(item): item for item in [*enabled, *one_offs]}
        kept = []
        for queued in self.waiting:
            if queue_expired(queued, now, reset_hour):
                log(f"排队计划「{queued.name}」已跨过有效期，跳过旧任务。")
                continue
            item = current.get(_identity(queued))
            if item is not None:
                updated = copy(item)
                updated._queued_for = getattr(queued, "_queued_for", None)
                kept.append(updated)
        self.waiting[:] = kept

    def scan(self, plans, one_offs, now: datetime, *, reset_hour: int, catch_up: int,
             busy: bool, active_marker: str, marked: Callable, log: Callable):
        self.revalidate(plans, one_offs, now, reset_hour, log)
        today = now.date().isoformat()
        self.seen.intersection_update(key for key in self.seen if key.startswith(today + "|"))
        queued = {(type(item), item.id) for item in self.waiting}
        ordered = sorted(plans, key=lambda item: (item.time_text, item.name))
        for item in [*ordered, *one_offs]:
            single = isinstance(item, OneOffPlan)
            if not single and (not item.enabled or not item.active_task_keys):
                continue
            if not item.due(now, catch_up):
                continue
            key = occurrence_key(item, today)
            if key in self.seen:
                continue
            self.seen.add(key)
            candidate = copy(item)
            candidate._queued_for = item.scheduled_at() if single else item.scheduled_today(now)
            if queue_expired(candidate, now, reset_hour):
                log(f"计划「{item.name}」触发时间已跨过有效期，跳过旧任务。")
                continue
            if marked(item) or (active_marker and active_marker == item.id) or (type(item), item.id) in queued:
                continue
            if busy:
                if not item.wait_previous:
                    log(f"{_label(item)}「{item.name}」到点时另一个 GardenPilot 任务正在运行，本次跳过。")
                    continue
                log(f"{_label(item)}「{item.name}」等待当前任务完成后执行。")
            self.waiting.append(candidate)
            queued.add((type(item), item.id))

    def next_request(self, one_offs, day: str, marked: Callable) -> Dispatch | None:
        while self.waiting:
            item = self.waiting.pop(0)
            if not marked(item):
                return Dispatch(item, select_plan(item, day, one_offs))
        return None

    def after_attempt(self, item: Item, started: bool, log: Callable):
        """锁冲突时等待项回队首。同一批中不等待的其余项按原规则跳过。"""
        if not started:
            self.waiting.insert(0, item)
        for pending in self.waiting:
            if not pending.wait_previous:
                log(f"{_label(pending)}「{pending.name}」不等待前序任务，本次跳过。")
        self.waiting[:] = [pending for pending in self.waiting if pending.wait_previous]
