"""运行编排 · 单轨自动计划序列控制器。

负责 ``--auto``、后台计划与「立即运行」共用的单轨序列：按编译好的计划步骤逐项启动
任务线程 / 鸣潮每日引擎 / 异环启动器，步骤之间等待上一个模块与游戏完全退出；结束后
写当日完成标记、聚合摘要并发送通知，最后交还运行锁并按需退出。

SerialRun 负责派发、重试、等待和收尾，RunLease 管理互斥锁占用。
本控制器适配 Qt 计时器与窗口事件，向 HUD 提供当前步骤和剩余队列。
"""

from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import QTimer

from ..games import get_game
from ..modules import REGISTRY
from ..plans import normalize_plan_keys
from ..run_timing import StepTiming
from ..tasks import (
    DEFAULT_TASKS,
    schedule_plan_name,
    task_names,
)
from .plan import ENGINE_STEP, build_plan_groups, current_actions, pending_group, plan_target_game
from .coordinator import RunCoordinator
from .schedule import StartResult
from .serial import Advance
from .state import GameReleaseWait, ReleaseDecision, any_run_active, execution_busy


class AutoSequence(RunCoordinator):
    """将单队列调度决定传给桌面应用。"""

    def __init__(self, win, state=None) -> None:
        # 旧宿主直接暴露状态属性，桌面应用传入独立的 PlanRuntime。
        super().__init__(win if state is None else state)
        self.win = win
        self._waiting_since = None
        self.timing = None
        self._wait_token = None
        self._startup_error = False
        self._compile_issues = []

    def _later(self, delay, callback):
        def invoke():
            if self.state._auto_sequence_active:
                try:
                    callback()
                except Exception as exc:
                    self.startup_failed(exc)

        QTimer.singleShot(delay, self.guarded(invoke))

    def build_auto_plans(self, keys: list[str]):
        self._compile_issues = []
        return build_plan_groups(keys, issues=self._compile_issues)

    def _daily_retry_steps(self, keys):
        """保留每日入口做报告，只过滤一次展开后的执行步骤，避免历练等入口再次展开。"""
        groups = self.build_auto_plans(keys)
        if self._compile_issues:
            raise ValueError("；".join(self._compile_issues))
        pending = []
        for kind, actions in groups:
            game = plan_target_game(kind, actions)
            if kind == ENGINE_STEP:
                if REGISTRY.get(game).daily_complete(self.win, actions):
                    continue
            else:
                board = self.win._lane_board_for_keys([REGISTRY.get(game).daily_entry()])
                actions = board.remaining_daily_keys(actions)
            if actions:
                pending.append((kind, actions))
        return pending

    def try_auto_lock(self, quiet: bool = False) -> bool:
        """Acquire the cross-process lock or schedule a retry when waiting."""
        try:
            acquired = self.lease.acquire(self.win._auto_lock)
        except Exception as exc:
            self._startup_error = True
            self.win.append_log(f"自动模式：运行锁初始化失败，未启动：{exc}")
            if not quiet:
                self._skip_auto_start()
            return False
        if acquired:
            self._wait_token = None
            return True
        # 后台计划只由 ScheduleQueue 按卡片的等待选项重试。
        if quiet:
            return False
        if not self.state.auto_wait_previous:
            self.win.append_log(
                "自动模式：另一个 GardenPilot 自动任务正在运行，本次跳过。"
                "如需排队执行，请新建计划并勾选「等待上一项任务完成」。"
            )
            self.win._append_schedule_log("另一个自动任务正在运行，本次计划跳过。")
            if self.state.auto_exit:
                QTimer.singleShot(600, self.win._request_quit)
            return False
        now = time.time()
        if now - self.state._auto_wait_logged >= 30.0:
            self.win.append_log("自动模式：等待上一个 GardenPilot 任务执行完毕…")
            self.win._append_schedule_log("等待上一个 GardenPilot 任务执行完毕…")
            self.state._auto_wait_logged = now
        if self._waiting_since is None:
            self._waiting_since = time.monotonic()
        self.state._auto_waiting = True
        if self._wait_token is None:
            token = self._wait_token = object()

            def retry():
                if self._wait_token is token:
                    self._wait_token = None
                    self.win.start_auto()

            QTimer.singleShot(2000, retry)
        return False

    def cancel_lock_wait(self):
        if not self.state._auto_waiting:
            return False
        self._wait_token = None
        self._waiting_since = None
        self.state._auto_waiting = False
        self.state.auto_mode = self.state.auto_exit = False
        self.win._append_schedule_log("已取消等待运行锁。")
        self.win._refresh_run_indicators()
        return True

    def release_auto_lock(self) -> None:
        self.release_lock(self.win._auto_lock, busy=execution_busy(self.state))

    def resources_changed(self):
        self.lease.settle(busy=execution_busy(self.state))

    def run_next(self) -> None:
        try:
            self.win._run_next_auto_plan_inner()
        except Exception as exc:  # noqa: BLE001 - release the run lock on any setup error
            self.startup_failed(exc)

    def run_next_inner(self) -> None:
        if not self.state._auto_sequence_active or self.state._auto_release_pending:
            return
        step = self.take_ready(
            wait=self.win._schedule_auto_advance,
            complete=self.win._finish_auto_sequence,
        )
        if step is None:
            return
        kind, keys = step
        if self.run.attempt == 1:
            self.timing = StepTiming()
            if self._waiting_since is not None:
                self.timing.enter("resource_wait", since=self._waiting_since)
            self._waiting_since = None
        label = schedule_plan_name(keys)
        self.state._active_auto_label = label
        self.state._active_auto_step = (kind, list(keys))
        target_game = plan_target_game(kind, keys)
        if target_game and not self.win._release_auto_game_for_next(
            target_game,
            on_result=self.guarded(lambda ok: self.win._on_auto_release(ok, kind, list(keys), label)),
        ):
            return
        self.win._launch_auto_plan(kind, list(keys), label)

    def on_release(self, ok: bool, kind: str, keys: list[str], label: str) -> None:
        if not self.state._auto_sequence_active:
            return
        if not ok:
            if self.run is None:
                self.state._auto_plans.insert(0, (kind, list(keys)))
            elif not self.run.retry():
                return
            self.state._active_auto_label = None
            self.state._active_auto_step = None
            wait = self._release_wait

            def retry() -> None:
                if self._release_wait is wait and self.state._auto_sequence_active:
                    self.win._run_next_auto_plan()

            self._later(3000, retry)
            return
        try:
            self.win._launch_auto_plan(kind, list(keys), label)
        except Exception as exc:
            self.startup_failed(exc)

    def launch_plan(self, kind: str, keys: list[str], label: str) -> None:
        if self.run is not None and not self.run.launch():
            return
        keys = current_actions(keys, self.state._auto_started_at)
        if not keys:
            self.win._append_schedule_log(f"{label}已过期或关闭，跳过启动。")
            self.win._auto_plan_step_finished()
            return
        target_game = plan_target_game(kind, keys)
        switch_ui = not self.state._background_run_active
        if kind == ENGINE_STEP:
            if target_game:
                self.state._active_auto_game = target_game
            if switch_ui and target_game:
                self.win._show_nav(get_game(target_game).name)
                page = self.win.game_pages.get(target_game)
                if page is not None:
                    REGISTRY.get(target_game).show_daily_tab(page)
            board = self.win.boards.get(target_game)
        else:
            self.state._active_auto_game = target_game
            board = self.win._select_plan_board(keys, switch_ui=switch_ui)
        self.win.append_log("自动模式启动：" + label, board)
        self.win._append_schedule_log(f"开始模块：{label}")
        if kind == ENGINE_STEP:
            self._later(
                300, lambda ks=list(keys): self.win._auto_start_engine(ks)
            )
            return
        self.win.start(board, keys=keys, internal=True)

    def release_game_for_next(self, next_game: str, on_result=None) -> bool:
        """Close the previous game before the next module.

        Returns True when the caller may continue immediately; returns False
        after starting a background close which reports through on_result.
        """
        previous = self.state._active_auto_game
        if not previous or previous == next_game:
            return True
        try:
            game_name = get_game(previous).name
        except KeyError:
            self.state._active_auto_game = ""
            return True
        module = REGISTRY.get(previous)
        if module is None:
            self.state._active_auto_game = ""
            return True
        if self.state._auto_release_pending:
            return False
        if self._release_wait is None:
            self._release_wait = GameReleaseWait(game_name)
        wait = self._release_wait

        def log(message: str) -> None:
            self.win.append_log(message)
            self.win._append_schedule_log(message)

        def decide(decision: ReleaseDecision) -> None:
            if not self.state._auto_sequence_active or self._release_wait is not wait:
                return
            self.state._auto_release_pending = False
            if self.timing is not None:
                self.timing.enter("resource_wait" if decision == ReleaseDecision.RETRY else None)
            if decision == ReleaseDecision.RELEASED:
                self._release_wait = None
                self.state._active_auto_game = ""
                self.win._append_schedule_log(f"{game_name}已完全退出，继续下一个模块。")
            elif decision == ReleaseDecision.TIMEOUT:
                self.state._auto_run_failed = True
                self.state._auto_error = wait.error
                self.state._active_auto_label = f"关闭{game_name}"
                log(wait.error)
                self.win._finish_auto_sequence()
                return
            else:
                log(f"自动模式：尚未确认{game_name}已退出，3 秒后重试。")
            if on_result is not None:
                on_result(decision == ReleaseDecision.RELEASED)

        def fail(message: str) -> None:
            log(f"关闭{game_name}失败：{message}")

        done = wait.begin(decide)
        if done is None:
            return False
        if self.timing is not None:
            self.timing.enter("close")
        self.state._auto_release_pending = True
        self.win.append_log(f"自动模式：关闭{game_name}后再继续下一个模块…")
        self.win._append_schedule_log(f"等待{game_name}完全退出…")
        location = getattr(self.state, "_run_location", None)

        def close(log_cb):
            from ..child_session import use_location

            with use_location(location):
                return bool(module.close_session(log_cb))

        self.win._close_session_async(
            close,
            log,
            done,
            on_error=fail,
        )
        return False

    def step_finished(self) -> None:
        if not self.state._auto_sequence_active:
            return
        limits = getattr(self.state, "_plan_limits", None)
        if limits is not None and limits.timed_out:
            self.win._abort_auto_sequence(mark_done=False)
            return
        label = getattr(self.state, "_active_auto_label", "当前模块")
        self.state._active_auto_label = None
        self.state._active_auto_step = None
        if self.state._auto_plans:
            self.win.append_log("自动模式：本项完成，等待上一模块完全退出后继续。")
            self.win._append_schedule_log(f"完成模块：{label}，准备下一项。")
        else:
            self.win._append_schedule_log(f"完成模块：{label}")
        self.win._schedule_auto_advance()

    def schedule_advance(self) -> None:
        if not self.state._auto_sequence_active or self.run is None:
            return
        if self.drain(time.monotonic()):
            self._waiting_since = time.monotonic()
            # 下一轮事件循环即检查，poll 仍会等待执行器和会话释放。
            self._later(0, self.win._auto_advance_when_idle)

    def advance_when_idle(self) -> None:
        if not self.state._auto_sequence_active or self.run is None:
            return
        busy = self.state._auto_release_pending
        decision = self.poll(time.monotonic(), busy=busy,
                             queued=bool(self.win._schedule_queue), pending_group=pending_group)
        if decision is None:
            return
        if decision == Advance.TIMEOUT:
            message = "上一模块超过 2 分钟仍未退出，停止后续模块。"
            self.state._auto_run_failed = True
            self.state._auto_error = message
            self.win.append_log(message)
            self.win._append_schedule_log(message)
            self.win._abort_auto_sequence(mark_done=False)
        elif decision in (Advance.WAIT, Advance.LOG_WAIT):
            if decision == Advance.LOG_WAIT:
                self.win.append_log("自动模式：等待上一模块的工作线程和游戏进程完全退出…")
                self.win._append_schedule_log("等待上一模块完全退出…")
            self._later(400, self.win._auto_advance_when_idle)
        elif decision == Advance.COMPLETE:
            self.win._finish_auto_sequence()
        else:
            self.win._run_next_auto_plan()

    def _deliver_summary(self, notification):
        try:
            if notification and (self.state._auto_summaries or self.state._auto_run_failed):
                self.win._notify_run_finished(notification, is_auto=True)
        except Exception as exc:
            self.win.append_log(f"计划通知发送失败：{exc}")
        finally:
            self.clear_summary()

    def finish_sequence(self) -> None:
        result = self.finalize(mark=self.win._mark_plan_done, log=self.win.append_log)
        if result is None:
            return
        notification, background = result
        self.win._release_auto_lock()
        self.win._append_schedule_log(
            "计划结束（有失败项）。" if self.state._auto_run_failed else "全部计划模块已完成。"
        )
        self._waiting_since = None
        self._deliver_summary(notification)

        finished_run = self.run

        def finish_tail() -> None:
            if self.run is not finished_run:
                return
            if background:
                self.clear_background()
                self.win._refresh_run_indicators()
                if hasattr(self.win, "schedule_hint"):
                    self.win.refresh_schedules()
                limits = getattr(self.state, "_plan_limits", None)
                if limits is not None and limits.complete():
                    return
                self.win._append_schedule_log(
                    "后台计划有失败项，继续在托盘运行。" if self.state._auto_run_failed
                    else "后台计划完成，继续在托盘运行。"
                )
                QTimer.singleShot(1500, self.win._pump_schedule_queue)
                return
            self.state.auto_mode = False
            if self.state.auto_exit:
                if self.win._serverchan_pending:
                    self.win._quit_after_notifications = True
                    self.win.append_log("自动模式结束，等待 Server酱通知发送后退出。")
                else:
                    self.win.append_log("自动模式结束，准备退出。")
                    QTimer.singleShot(600, self.win._request_quit)
            else:
                self.win.append_log(
                    "自动任务有失败项，GardenPilot 保持运行。" if self.state._auto_run_failed
                    else "自动任务完成，GardenPilot 保持运行。"
                )
                QTimer.singleShot(1500, self.win._pump_schedule_queue)

        self.win._when_closes_done(finish_tail)

    def abort_sequence(self, mark_done: bool = True) -> None:
        if not self.state._auto_sequence_active:
            return
        limits = getattr(self.state, "_plan_limits", None)
        timed_out = bool(limits is not None and limits.timed_out)
        if limits is not None:
            limits.cancel()
        result = self.finalize(mark=self.win._mark_plan_done, log=self.win.append_log,
                               aborted=True, mark_stopped=mark_done and not timed_out)
        if result is None:
            return
        notification, background = result
        self.state._child_session_logoff_pending = False
        if timed_out:
            QTimer.singleShot(1500, self.win._pump_schedule_queue)
        else:
            self.win._schedule_queue.clear()
        self.clear_background()
        self.win._release_auto_lock()
        self.win._refresh_run_indicators()
        if hasattr(self.win, "schedule_hint"):
            self.win.refresh_schedules()
        self.win.append_log("自动模式已停止。")
        if timed_out:
            self.win._append_schedule_log("自动计划超时，GardenPilot 保持运行，排队计划保留。")
            if hasattr(self.win, "schedule_status"):
                self.win.schedule_status.setText("当前步骤：计划超时")
        else:
            self.win._append_schedule_log("自动计划已停止，GardenPilot 保持运行。")
            if hasattr(self.win, "schedule_status"):
                self.win.schedule_status.setText("当前步骤：已停止")
        self._waiting_since = None
        self._deliver_summary(notification)
        if background:
            self.win.append_log("后台计划已停止，继续在托盘运行。")

    def begin_sequence(
        self,
        keys: list[str],
        exit_after: bool,
        *,
        steps=None,
    ) -> None:
        keys = normalize_plan_keys(keys)
        self.win._last_schedule_status = ""
        self.timing = None
        self.begin_run(keys, self.build_auto_plans(list(keys)) if steps is None else steps,
                       datetime.now().strftime("%Y-%m-%d %H:%M:%S"), exit_after=exit_after)
        if self._compile_issues:
            self.state._auto_run_failed = True
            self.state._auto_error = "；".join(self._compile_issues)
            self.win.append_log(self.state._auto_error)
            self.win._append_schedule_log(self.state._auto_error)
        if not self.state._auto_plans:
            self._empty_plan = True
            limits = getattr(self.state, "_plan_limits", None)
            if limits is not None:
                limits.cancel()
            self.win.append_log("自动模式：没有可执行的每日任务，跳过。")
            self.win._append_schedule_log("没有可执行的计划模块，跳过。")
            self.win._finish_auto_sequence()
            return
        limits = getattr(self.state, "_plan_limits", None)
        if limits is not None and self.state._background_run_active:
            limits.arm()
        sequence_text = " → ".join(
            schedule_plan_name(keys) for _kind, keys in self.state._auto_plans
        )
        self.win.append_log("自动模式顺序：" + sequence_text)
        self.win._append_schedule_log("计划顺序（按卡片依次执行）：" + sequence_text)
        from .. import child_session

        remote = child_session.dispatch_games()
        if any(remote.get(plan_target_game(kind, group)) for kind, group in self.state._auto_plans):
            self._prepare_child_session(child_session.get_manager())
        else:
            self.win._run_next_auto_plan()

    def _prepare_child_session(self, manager):
        """持有计划锁等待连接，第一张卡片保持待执行，直至运行器握手成功。"""
        run = self.run
        run.begin_connection()
        token = run.token
        self.state._active_auto_label = "连接子会话"

        def cancelled():
            return self.run is not run or not run.accepts(token)

        def progress(message):
            if not cancelled():
                self.win._last_schedule_status = message
                self.win._append_schedule_log(message)
                self.win.append_log(message)

        def ready(ok, error):
            try:
                if not ok:
                    self.state._auto_run_failed = True
                    self.state._auto_error = "计划启动失败，子会话未就绪：" + (error or "连接失败")
                    progress(self.state._auto_error)
                    self.win._finish_auto_sequence()
                    return
                progress("子会话已连接，运行器已就绪。")
                run.connected()
                self.state._active_auto_label = None
                self.win._last_schedule_status = ""
                self.win._run_next_auto_plan()
            except Exception as exc:
                self.startup_failed(exc)

        progress("正在连接子会话，等待桌面和运行器就绪…")
        self.win._refresh_run_indicators()
        manager.prepare_plan(self.guarded(ready), progress, cancelled)

    def _skip_auto_start(self, message=None):
        """等待锁期间若计划失效，撤销等待状态及重试，释放手动运行入口。"""
        self._wait_token = None
        self._waiting_since = None
        self.state._auto_waiting = False
        self.state.auto_mode = False
        if message:
            self.win.append_log(message)
            self.win._append_schedule_log(message)
        if self.state.auto_exit:
            QTimer.singleShot(600, self.win._request_quit)
        self.win._refresh_run_indicators()

    def start_auto(self) -> None:
        if self.state._auto_started:
            return
        # 不改写原始请求。等待锁期间一次性接管可能被修改或撤销。
        keys = self.win._apply_one_off_skips(self.state.auto_keys or list(DEFAULT_TASKS))
        if keys is None:
            self._skip_auto_start()
            return
        if not keys:
            self._skip_auto_start("一次性计划接管：今天的任务由一次性计划执行，主计划跳过。")
            return
        if self.win._plan_done_recently(keys):
            self._skip_auto_start("该计划刚执行过，跳过重复启动。")
            return
        if not self.win._try_auto_lock():
            return
        self._begin_locked(keys, self.state.auto_exit)

    def startup_failed(self, exc: Exception) -> None:
        if self._startup_error:
            return
        self._startup_error = True
        win = self.win
        self._release_wait = None
        step = getattr(self.state, "_step", None)
        thread = getattr(step, "thread", None)
        if thread is not None and thread.isRunning() is True:
            # 已移交给工作线程时，由该线程的结束回调收尾，禁止提前释放运行锁。
            self.state._auto_run_failed = True
            self.state._auto_error = str(exc)
            win.append_log(f"启动后发生异常，正在停止当前步骤：{exc}")
            step.stop()
            return
        self.end_run()
        self.state._step = win._active_step_target = win.run_board = None
        win._active_engine_keys = []
        win._nte_launch_keys = []
        self.clear_progress()
        self.clear_background()
        self.clear_summary()
        self.state._child_session_logoff_pending = False
        self.state._run_location = None
        self.state._auto_run_failed = True
        self.state._auto_error = str(exc)
        win._release_auto_lock()
        limits = getattr(self.state, "_plan_limits", None)
        if limits is not None:
            limits.cancel()
        win.append_log(f"自动计划启动失败：{exc}")
        recorder = getattr(win, "report_recorder", None)
        if recorder is not None:
            win.report_recorder = None
            try:
                recorder.finish("failed", str(exc))
            except Exception as report_error:
                win.append_log(f"启动失败报告写入失败：{report_error}")
        try:
            win._refresh_run_indicators()
        except Exception as refresh_error:
            win.append_log(f"刷新运行状态失败：{refresh_error}")

    def _prune_old_reports(self) -> None:
        """每天计划任务启动时清理过期运行报告；清理失败不能挡住计划启动。"""
        prune = getattr(self.win, "_prune_reports_async", None)
        if callable(prune):
            try:
                prune()
            except Exception:  # noqa: BLE001
                pass

    def _begin_locked(self, keys, exit_after, name=None, marker=None, *, retry_daily=False) -> bool:
        self._startup_error = False
        try:
            steps = self._daily_retry_steps(keys) if retry_daily else None
            if steps == []:
                self._empty_plan = True
                self.win._release_auto_lock()
                return False
            self.state._auto_started = True
            self._prune_old_reports()
            if self.state._auto_waiting:
                self.state._auto_waiting = False
                self.win.append_log("自动模式：上一个任务已结束，开始本次任务。")
                self.win._append_schedule_log("上一个任务已结束，开始本次计划。")
            if name is not None:
                self.prepare_background(keys, name, marker)
                self.win.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
                self.win._append_schedule_log(f"后台计划触发：{name}")
                self.win._refresh_run_indicators()
            self.win._begin_auto_sequence(keys, exit_after=exit_after, steps=steps)
            return not self._startup_error
        except Exception as exc:
            self.startup_failed(exc)
            return False

    def dispatch(self, keys, name, marker=None, plan=None, *, retry_daily=False) -> bool | StartResult:
        """为这次派发固定超时和完成选项，启动失败时撤销其定时器。"""
        from .plan_limits import PlanLimits

        if self.win._any_run_active():
            return False
        previous = getattr(self.state, "_plan_limits", None)
        if previous is not None:
            previous.cancel()
        queued_at = getattr(plan, "_queued_at", None)
        self._waiting_since = queued_at if isinstance(queued_at, (int, float)) else None
        limits = self.state._plan_limits = PlanLimits(self.win, plan)
        self._startup_error = self._empty_plan = False
        started = False
        try:
            started = self.start_background_plan(keys, name, marker=marker, retry_daily=retry_daily)
            if self._empty_plan:
                return StartResult.EMPTY
            return StartResult.FAILED if self._startup_error else started
        finally:
            if not started:
                self._waiting_since = None
                limits.cancel()

    def start_background_plan(
        self,
        keys: list[str],
        name: str,
        marker: str | None = None,
        *,
        retry_daily: bool = False,
    ) -> bool:
        if any_run_active(self.win):
            return False
        keys = normalize_plan_keys(keys)
        if not self.win._try_auto_lock(quiet=True):
            if self._startup_error:
                return False
            now = time.time()
            if now - self.win._schedule_skip_logged_at >= 60.0:
                self.win._schedule_skip_logged_at = now
                self.win.append_log("后台计划：另一个 GardenPilot 任务正在运行，稍后重试。")
            return False
        return self._begin_locked(keys, False, name, marker, retry_daily=retry_daily)

    def continue_after_worker(self, stopped: bool, outcome: str) -> None:
        if self.state.auto_mode and self.state._auto_sequence_active:
            if stopped:
                self.win._abort_auto_sequence()
            else:
                try:
                    self.win._auto_plan_step_finished()
                except Exception as exc:  # noqa: BLE001 - never leak the run lock
                    self.win.append_log(f"自动计划衔接失败：{exc}")
                    self.win._abort_auto_sequence()
            return
        if self.state.auto_mode:
            self.win._release_auto_lock()
        if self.state.auto_mode and self.state.auto_exit:
            self.win.append_log("自动模式结束，准备退出。")
            QTimer.singleShot(600, self.win._request_quit)
        elif self.state.auto_mode:
            self.win.append_log("自动任务完成，GardenPilot 保持运行。")
