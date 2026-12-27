"""定时队列。显式传入时钟、计划快照和防重查询，不访问窗口或文件。"""

from __future__ import annotations

import time
from copy import copy
from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from ..plans import OneOffPlan, Plan, occurrence_key, queue_expired
from .plan import Selection, select_plan

Item = Plan | OneOffPlan


class StartResult(Enum):
    FAILED = "failed"
    EMPTY = "empty"

    def __bool__(self):
        return False


def _identity(item: Item):
    return type(item), item.id, getattr(item, "date_text", ""), item.time_text


def _label(item: Item):
    return "一次性计划" if isinstance(item, OneOffPlan) else "计划"


@dataclass(frozen=True)
class Dispatch:
    item: Item
    selection: Selection


@dataclass(frozen=True)
class ScheduleSnapshot:
    now: datetime
    plans: tuple[Plan, ...]
    one_offs: tuple[OneOffPlan, ...]
    reset_hour: int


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
                updated._queued_at = getattr(queued, "_queued_at", None)
                kept.append(updated)
        self.waiting[:] = kept

    def scan(self, plans, one_offs, now: datetime, *, reset_hour: int, catch_up: int,
             busy: bool, active_marker: str, marked: Callable, log: Callable):
        self.revalidate(plans, one_offs, now, reset_hour, log)
        today = now.date().isoformat()
        self.seen.intersection_update(key for key in self.seen if key.startswith(today + "|"))
        queued = {(type(item), item.id) for item in self.waiting}
        # 同刻沿用常规计划优先，跨类型补跑按实际触发时刻排序。
        ordered = sorted((*plans, *one_offs), key=lambda item: (
            (item.scheduled_at() if isinstance(item, OneOffPlan) else item.scheduled_today(now)) or datetime.max,
            isinstance(item, OneOffPlan), item.name,
        ))
        for item in ordered:
            single = isinstance(item, OneOffPlan)
            if not single and (not item.enabled or not item.active_task_keys):
                continue
            if not item.due(now, catch_up):
                continue
            key = occurrence_key(item, today)
            if key in self.seen:
                continue
            candidate = copy(item)
            candidate._queued_for = item.scheduled_at() if single else item.scheduled_today(now)
            if queue_expired(candidate, now, reset_hour):
                self.seen.add(key)
                log(f"计划「{item.name}」触发时间已跨过有效期，跳过旧任务。")
                continue
            already_marked = marked(item)
            self.seen.add(key)
            if already_marked or (active_marker and active_marker == item.id) or (type(item), item.id) in queued:
                continue
            if busy:
                if not item.wait_previous:
                    log(f"{_label(item)}「{item.name}」到点时另一个 GardenPilot 任务正在运行，本次跳过。")
                    continue
                log(f"{_label(item)}「{item.name}」等待当前任务完成后执行。")
            candidate._queued_at = time.monotonic()
            self.waiting.append(candidate)
            queued.add((type(item), item.id))

    def next_request(self, one_offs, day: str, marked: Callable) -> Dispatch | None:
        while self.waiting:
            item = self.waiting[0]
            if marked(item):
                self.waiting.pop(0)
                continue
            selection = select_plan(item, day, one_offs)
            self.waiting.pop(0)
            return Dispatch(item, selection)
        return None

    def dispatch(self, snapshot: ScheduleSnapshot, *, marked, selected, mark_done, start, log) -> bool:
        """跳过无法启动的计划，一次最多启动一项。返回 False 表示队列已耗尽，可以处理延后任务。"""
        day = snapshot.now.date().isoformat()
        while request := self.next_request(snapshot.one_offs, day, marked):
            item = request.item
            selected(request.selection, item.name)
            if not request.selection.keys:
                mark_done(item.id)
                log(f"一次性计划接管：主计划「{item.name}」今日由一次性计划执行，跳过本次运行。")
                continue
            started = start(list(request.selection.keys), item.name, marker=item.id, plan=item)
            if isinstance(started, StartResult):
                reason = "无可执行项" if started is StartResult.EMPTY else "启动失败"
                log(f"{_label(item)}「{item.name}」{reason}，继续检查下一项。")
                continue
            self.after_attempt(item, started, log)
            return True
        return False

    def after_attempt(self, item: Item, started: bool, log: Callable):
        """补跑不同时刻的任务不互相挤掉。同刻冲突或运行锁被占用时才应用等待选项。"""
        if not started:
            self.waiting.insert(0, item)
        kept = []
        for pending in self.waiting:
            conflict = not started or getattr(pending, "_queued_for", None) == getattr(item, "_queued_for", None)
            if conflict and not pending.wait_previous:
                log(f"{_label(pending)}「{pending.name}」不等待前序任务，本次跳过。")
            else:
                kept.append(pending)
        self.waiting[:] = kept
