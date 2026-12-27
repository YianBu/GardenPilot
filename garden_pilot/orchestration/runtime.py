"""宿主持有的一份运行状态。无 Qt 依赖，UI 控件和线程仍由各适配器管理。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from .plan import Step


@dataclass
class PlanRuntime:
    auto_mode: bool = False
    auto_exit: bool = False
    auto_keys: list[str] = field(default_factory=list)
    auto_wait_previous: bool = False
    _auto_started: bool = False
    _auto_waiting: bool = False
    _auto_wait_logged: float = 0.0
    _auto_sequence_active: bool = False
    _auto_plans: list[Step] = field(default_factory=list)
    _active_auto_step: Step | None = None
    _active_auto_label: str | None = None
    _active_auto_game: str = ""
    _auto_release_pending: bool = False
    _background_run_active: bool = False
    _background_plan_name: str = ""
    _background_marker: str = ""
    _auto_summaries: list[dict] = field(default_factory=list)
    _auto_started_at: str = ""
    _auto_error: str = ""
    _auto_run_failed: bool = False
    _child_session_logoff_pending: bool = False
    _run_location: object | None = None
    _step: object | None = None
    _pending_closes: int = 0
    _after_close_callbacks: list[Callable] = field(default_factory=list)
    _run_exit_game: bool = False
    _run_failed: bool = False
    _last_run_error: str = ""
    _plan_limits: object | None = None


def start_close(state, submit, on_done, on_error, flush_callbacks):
    """每次关闭仅释放自己的占用一次，即使提交失败或返回多个事件。"""
    state._pending_closes += 1

    settled = False

    def finish(ok: bool, error=None) -> None:
        nonlocal settled
        if settled:
            return
        settled = True
        try:
            if error is not None and on_error is not None:
                on_error(error)
        finally:
            state._pending_closes -= 1
            try:
                if on_done is not None:
                    on_done(bool(ok))
            finally:
                flush_callbacks()

    try:
        submit(finish, lambda message: finish(False, message))
    except Exception as exc:
        if settled:
            raise
        finish(False, str(exc))


def when_idle(state, callback) -> None:
    if state._pending_closes <= 0:
        callback()
        return
    state._after_close_callbacks.append(callback)


def flush(state, resources_changed, log) -> None:
    if state._pending_closes > 0:
        return
    while not state._pending_closes and state._after_close_callbacks:
        callback = state._after_close_callbacks.pop(0)
        try:
            callback()
        except Exception as exc:  # noqa: BLE001 - never stall the queue
            log(f"关闭游戏后的后续处理失败：{exc}")
    # 后续处理可能再次发起关闭，最后核对实际占用再结算运行锁。
    resources_changed()
