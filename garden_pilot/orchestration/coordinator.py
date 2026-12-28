"""单队列的运行周期。由宿主传入资源状态和时钟，核心不依赖窗口和事件循环。"""

from __future__ import annotations

from .runtime import PlanRuntime
from .serial import Phase, RunLease, SerialRun
from .state import GameReleaseWait, execution_busy
from .summary import aggregate_auto_summary


class RunCoordinator:
    def __init__(self, state=None):
        self.state = PlanRuntime() if state is None else state
        self.run: SerialRun | None = None
        self.lease = RunLease()
        self._release_wait: GameReleaseWait | None = None

    def prepare_background(self, keys, name, marker):
        state = self.state
        state._background_run_active = True
        state._background_plan_name = name
        state._background_marker = marker or "_".join(keys)
        state.auto_wait_previous = False

    def clear_background(self):
        state = self.state
        state._background_run_active = False
        state._background_plan_name = state._background_marker = ""
        state._auto_started = state.auto_mode = state.auto_exit = False

    def begin_run(self, keys, steps, started_at, *, exit_after=False):
        if self.run is not None and self.run.phase != Phase.FINISHED:
            raise RuntimeError("上一计划尚未结束")
        if execution_busy(self.state) or self.lease.releasing:
            raise RuntimeError("上一执行器或会话尚未退出")
        self._release_wait = None
        self.run = SerialRun(tuple(keys), steps, started_at)
        state = self.state
        state.auto_keys = list(self.run.keys)
        state.auto_exit = bool(exit_after)
        state.auto_mode = True
        state._run_location = None
        state._active_auto_game = ""
        state._active_auto_label = state._active_auto_step = None
        state._auto_run_failed = not bool(self.run.pending)
        state._auto_summaries = []
        state._auto_started_at = started_at
        state._auto_error = "" if self.run.pending else "没有可执行的计划模块"
        state._auto_plans = self.run.pending
        state._auto_sequence_active = bool(self.run.pending)
        return self.run.pending

    def clear_progress(self):
        """标记和摘要取完后撤销执行权。未关闭的执行器和位置由实际退出回调释放。"""
        state = self.state
        state._auto_sequence_active = state._auto_release_pending = False
        state._auto_plans = []
        state._active_auto_label = state._active_auto_step = None
        state._active_auto_game = ""

    def clear_summary(self):
        self.state._auto_summaries = []
        self.state._auto_started_at = self.state._auto_error = ""

    def aggregate_summary(self, outcome: str | None = None) -> dict:
        return aggregate_auto_summary(
            summaries=list(self.state._auto_summaries),
            auto_keys=self.state.auto_keys,
            background_plan_name=self.state._background_plan_name,
            auto_error=self.state._auto_error,
            auto_run_failed=self.state._auto_run_failed,
            active_auto_label=getattr(self.state, "_active_auto_label", None) or "",
            started_at=self.state._auto_started_at,
            outcome=outcome,
        )

    def finalize(self, *, mark, log, aborted=False, mark_stopped=False):
        """终态只提交一次。汇总和标记在启动时间、计划 ID 被清空前完成。"""
        if not self.end_run():
            return None
        state = self.state
        background = state._background_run_active
        notification = None
        try:
            outcome = ("failed" if state._auto_run_failed else "stopped") if aborted else None
            notification = self.aggregate_summary(outcome)
            if not aborted and notification and notification.get("outcome") != "success":
                state._auto_run_failed = True
            saved = True
            if aborted:
                if state.auto_keys and mark_stopped:
                    saved = mark(state.auto_keys, stopped=True)
            elif state._auto_run_failed:
                log("计划存在失败项，不写当日完成标记，便于补跑。")
            elif state.auto_keys:
                saved = mark(state.auto_keys)
            if saved is False:
                action = "已停止" if aborted else "已执行"
                raise OSError(f"任务{action}，部分防重标记未保存。重启前请核对，勿重复执行。")
        except Exception as exc:
            state._auto_run_failed = True
            state._auto_error = str(exc)
            log(f"计划汇总或防重标记写入失败：{exc}")
            if notification is not None:
                notification = self.aggregate_summary("failed")
        finally:
            self.clear_progress()
        return notification, background

    def end_run(self) -> bool:
        self._release_wait = None
        return self.run is None or self.run.finish()

    def guarded(self, callback):
        """每次注册只消费一个回调，跨计划、跨步骤或跨阶段的旧事件作废。"""
        run = self.run
        token = run.token if run is not None else None
        consumed = False

        def invoke(*args, **kwargs):
            nonlocal consumed
            if consumed or self.run is not run or (run is not None and not run.accepts(token)):
                return
            consumed = True
            return callback(*args, **kwargs)

        return invoke

    def take_ready(self, *, wait, complete, busy=False):
        run = self.run
        if run is None or run.phase != Phase.READY:
            return None
        if busy or execution_busy(self.state):
            wait()
            return None
        step = run.take()
        if step is None:
            complete()
        return step

    def drain(self, now):
        return self.run is not None and self.run.drain(now)

    def poll(self, now, *, busy, queued, pending_group):
        run = self.run
        if run is None or run.phase not in (Phase.DRAINING, Phase.READY):
            return None
        return run.advance(now, busy=busy or execution_busy(self.state), queued=queued, pending_group=pending_group)

    def release_lock(self, lock, *, busy):
        # 兼容已由旧入口取得锁的运行。
        if self.lease.lock is None and getattr(lock, "owned", False):
            self.lease.lock = lock
        self.lease.release(busy=busy)
