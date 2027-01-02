"""同一账号的一次制作回访。等待、让位和结束由调用方决定。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from garden_pilot.ap.engine.home.market import SaleWindow
from garden_pilot.ap.engine.home.sales import HomeSales
from garden_pilot.ap.engine.home.advanced.scheduler import CommitConflictError, due_for_collection, process_sales, run_once
from garden_pilot.ap.engine.home.advanced.terminal import HomeTerminal

if TYPE_CHECKING:
    from garden_pilot.ap.engine.tasks.daily.home_config import HomeSettings

# GardenPilot 不需要在等待回访时关闭游戏，这里仅保留上游接口的接收位。
WAIT_REPORT_INTERVAL = 60.0
# 保底只排上半成品时最多等这么久，避免整轮计划一直被半成品拖住。
AWAIT_INTERMEDIATE_LIMIT = 120 * 60.0


def has_production_work(snapshot) -> bool:
    """账本中有需要制作、收取或完工出售的工作。未来的定时出售单独处理。"""
    return bool(snapshot["requests"] or snapshot["batches"] or snapshot.get("sales"))


@dataclass
class ProductionJob:
    terminal: HomeTerminal
    scanned: set[int] = field(default_factory=set)
    sale_window: SaleWindow | None = None
    close_game_after: float | None = None
    sale_plan: dict[int, str] | None = None

    @classmethod
    def from_settings(cls, task, terminal, settings: HomeSettings, *, close_game_after=None, scanned=None):
        job = cls(terminal, scanned if scanned is not None else set())
        job.sale_plan = settings.sale_plan
        if settings.minutes_before_reset is not None and settings.policy:
            job.sale_window = SaleWindow(
                HomeSales(task).account(), settings.sale_items, settings.policy, settings.minutes_before_reset
            )
        job.close_game_after = close_game_after
        ctx = vars(task).get("queue_context")
        if ctx and terminal is getattr(ctx.host, "home_terminal", None):
            ctx.host.sale_plan = job.sale_plan
            ctx.host.sale_window = job.sale_window
            ctx.host.close_game_after = job.close_game_after
        return job

    def has_work(self):
        now = time.time()
        return has_production_work(self.terminal.read()) or (
            self.sale_window is not None and self.sale_window.next_at(now) <= now
        )

    def deadline(self, eta: float) -> float:
        if self.sale_window:
            return min(eta, self.sale_window.next_at(time.time()))
        return eta

    def advance(self, task, *, produce=True, include_equipment=True):
        """执行到需要等待或已结束为止。一次访问内合并到点收菜和完工出售。"""
        now = time.time()
        sale_at = self.sale_window.next_at(now) if self.sale_window else None
        if sale_at is not None and sale_at <= now:
            process_sales(task, self.terminal, self.scanned, window=self.sale_window, sale_plan=self.sale_plan)
        if not produce:
            return "done", None
        status, detail = run_once(
            task, self.terminal, scanned=self.scanned, include_equipment=include_equipment, sale_plan=self.sale_plan
        )
        deadline = time.time() + AWAIT_INTERMEDIATE_LIMIT
        while status == "awaiting" and detail <= deadline:
            # 配平失效时的保底只排上了半成品：等半成品完工收菜后继续下成品单；成品批本身不等。
            stamp = datetime.fromtimestamp(detail).strftime("%m-%d %H:%M:%S")
            task.info_set(task.tr("预计完工"), stamp)
            task.log_info(f"等待半成品完工：预计 {stamp}")
            while (delay := detail - time.time()) > 0:
                task.executor.check_enabled()
                task.sleep(min(delay, 1.0))
            status, detail = run_once(
                task, self.terminal, scanned=self.scanned, include_equipment=include_equipment, sale_plan=self.sale_plan
            )
        if status == "awaiting":
            status = "waiting"
        if status == "waiting":
            detail = self.deadline(detail)
        elif sale_at is not None and now < sale_at <= time.time():
            process_sales(task, self.terminal, self.scanned, window=self.sale_window, sale_plan=self.sale_plan)
        if status != "blocked" and self.sale_plan and self.sale_window is None:
            # 只做不领无法等到定时回访：结束前按出售清单处理手里已有的现货，仅涨价时出售由行情是否上涨决定。
            process_sales(task, self.terminal, self.scanned, sale_plan=self.sale_plan, planned=True)
        return status, detail


def run_production(
    task,
    terminal,
    scanned,
    *,
    request_id=None,
    include_equipment=True,
    sale_window=None,
    close_game_after=None,
    sale_plan=None,
):
    """独立制作没有其他成员可让位，等待期间仍检查到期批次和定时出售。"""
    job = ProductionJob(terminal, scanned, sale_window, close_game_after, sale_plan)
    cooldowns = {}
    wake_at = 0
    last_report = None
    for _ in task.loop(time_out=float("inf"), yield_frame=False):
        task.executor.check_enabled()
        if request_id is not None and not any(r["id"] == request_id for r in terminal.read()["requests"]):
            return False
        now = time.time()
        delay = wake_at - now
        if delay > 0 and not due_for_collection(
            terminal.read()["batches"], now, cooldowns, include_equipment=include_equipment
        ):
            # GardenPilot 以日志判断任务是否仍有进度：等待期间定时报告回访时间。
            if (
                last_report is None
                or last_report[0] != wake_at
                or now - last_report[1] >= WAIT_REPORT_INTERVAL
            ):
                stamp = datetime.fromtimestamp(wake_at).strftime("%m-%d %H:%M:%S")
                task.info_set(task.tr("预计回访"), stamp)
                task.log_info(f"等待制作/定时出售：预计 {stamp} 回访")
                last_report = (wake_at, now)
            task.sleep(min(delay, 1.0))
            continue
        last_report = None
        try:
            status, detail = job.advance(task, include_equipment=include_equipment)
        except CommitConflictError as exc:
            task.log_warning(str(exc))
            task.info_set(task.tr("待核对"), str(exc))
            return False
        if request_id is not None and not any(r["id"] == request_id for r in terminal.read()["requests"]):
            return True
        if status == "waiting":
            wake_at = detail
        elif status == "blocked":
            task.log_warning(detail[1])
            task.info_set(task.tr("Error"), detail[1])
            return False
        elif status == "done":
            return True
        else:
            raise ValueError(status)
