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
from ..tasks import (
    DEFAULT_TASKS,
    schedule_plan_name,
    task_names,
)
from .plan import ENGINE_STEP, build_plan_groups, current_actions, pending_group, plan_target_game
from .serial import Advance, Phase, RunLease, SerialRun
from .state import GameReleaseWait, ReleaseDecision
from .summary import aggregate_auto_summary


class AutoSequence:
    """将单队列调度决定传给桌面应用。"""

    def __init__(self, win) -> None:
        self.win = win
        self.run: SerialRun | None = None
        self.lease = RunLease()
        self._wait_token = None
        self._startup_error = False
        self._release_wait: GameReleaseWait | None = None

    def _later(self, delay, callback):
        run = self.run
        token = run.token if run is not None else None

        def invoke():
            if (self.win._auto_sequence_active and run is self.run
                    and (run is None or run.accepts(token))):
                try:
                    callback()
                except Exception as exc:
                    self.startup_failed(exc)

        QTimer.singleShot(delay, invoke)

    def build_auto_plans(self, keys: list[str]):
        return build_plan_groups(keys)

    def aggregate_summary(self, outcome: str | None = None) -> dict:
        win = self.win
        return aggregate_auto_summary(
            summaries=list(win._auto_summaries),
            auto_keys=win.auto_keys,
            background_plan_name=win._background_plan_name,
            auto_error=win._auto_error,
            auto_run_failed=win._auto_run_failed,
            active_auto_label=getattr(win, "_active_auto_label", None) or "",
            started_at=win._auto_started_at,
            outcome=outcome,
        )

    def try_auto_lock(self, quiet: bool = False) -> bool:
        """Acquire the cross-process lock or schedule a retry when waiting."""
        try:
            acquired = self.lease.acquire(self.win._auto_lock)
        except Exception as exc:
            self.win.append_log(f"自动模式：运行锁初始化失败，未启动：{exc}")
            return False
        if acquired:
            self._wait_token = None
            return True
        if not self.win.auto_wait_previous:
            if not quiet:
                self.win.append_log(
                    "自动模式：另一个 GardenPilot 自动任务正在运行，本次跳过。"
                    "如需排队执行，请新建计划并勾选「等待上一项任务完成」。"
                )
                self.win._append_schedule_log("另一个自动任务正在运行，本次计划跳过。")
            if self.win.auto_exit:
                QTimer.singleShot(600, self.win._request_quit)
            return False
        now = time.time()
        if now - self.win._auto_wait_logged >= 30.0:
            self.win.append_log("自动模式：等待上一个 GardenPilot 任务执行完毕…")
            self.win._append_schedule_log("等待上一个 GardenPilot 任务执行完毕…")
            self.win._auto_wait_logged = now
        self.win._auto_waiting = True
        if self._wait_token is None:
            token = self._wait_token = object()

            def retry():
                if self._wait_token is token:
                    self._wait_token = None
                    self.win.start_auto()

            QTimer.singleShot(2000, retry)
        return False

    def cancel_lock_wait(self):
        if not self.win._auto_waiting:
            return False
        self._wait_token = None
        self.win._auto_waiting = False
        self.win.auto_mode = self.win.auto_exit = False
        self.win._append_schedule_log("已取消等待运行锁。")
        self.win._refresh_run_indicators()
        return True

    def _resources_busy(self):
        return bool(getattr(self.win, "_pending_closes", 0) or getattr(self.win, "_step", None) is not None)

    def release_auto_lock(self) -> None:
        # 兼容已由旧入口取得锁的运行。
        if self.lease.lock is None and getattr(self.win._auto_lock, "owned", False):
            self.lease.lock = self.win._auto_lock
        self.lease.release(busy=self._resources_busy())

    def resources_changed(self):
        self.lease.settle(busy=self._resources_busy())

    def run_next(self) -> None:
        try:
            self.win._run_next_auto_plan_inner()
        except Exception as exc:  # noqa: BLE001 - release the run lock on any setup error
            self.startup_failed(exc)

    def run_next_inner(self) -> None:
        if not self.win._auto_sequence_active:
            return
        if self.win._auto_release_pending:
            return
        if (
            self.win.worker is not None
            or self.win.ww_engine_worker is not None
            or self.win.nte_launch_worker is not None
        ):
            self.win._schedule_auto_advance()
            return
        run = self.run
        if run is None or run.phase != Phase.READY:
            return
        step = run.take()
        if step is None:
            self.win._finish_auto_sequence()
            return
        kind, keys = step
        label = schedule_plan_name(keys)
        self.win._active_auto_label = label
        self.win._active_auto_step = (kind, list(keys))
        target_game = plan_target_game(kind, keys)
        if target_game and not self.win._release_auto_game_for_next(
            target_game,
            on_result=lambda ok, k=kind, ks=list(keys), lb=label: self.win._on_auto_release(
                ok, k, ks, lb
            ),
        ):
            return
        self.win._launch_auto_plan(kind, list(keys), label)

    def on_release(self, ok: bool, kind: str, keys: list[str], label: str) -> None:
        if not self.win._auto_sequence_active:
            return
        if not ok:
            if self.run is None:
                self.win._auto_plans.insert(0, (kind, list(keys)))
            elif not self.run.retry():
                return
            self.win._active_auto_label = None
            self.win._active_auto_step = None
            wait = self._release_wait

            def retry() -> None:
                if self._release_wait is wait and self.win._auto_sequence_active:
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
        keys = current_actions(keys, self.win._auto_started_at)
        if not keys:
            self.win._append_schedule_log(f"{label}已过期或关闭，跳过启动。")
            self.win._auto_plan_step_finished()
            return
        target_game = plan_target_game(kind, keys)
        switch_ui = not self.win._background_run_active
        if kind == ENGINE_STEP:
            if target_game:
                self.win._active_auto_game = target_game
            if switch_ui and target_game:
                self.win._show_nav(get_game(target_game).name)
                page = self.win.game_pages.get(target_game)
                if page is not None:
                    REGISTRY.get(target_game).show_daily_tab(page)
            board = self.win.boards.get(target_game)
        else:
            self.win._active_auto_game = target_game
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
        previous = self.win._active_auto_game
        if not previous or previous == next_game:
            return True
        try:
            game_name = get_game(previous).name
        except KeyError:
            self.win._active_auto_game = ""
            return True
        module = REGISTRY.get(previous)
        if module is None:
            self.win._active_auto_game = ""
            return True
        if self.win._auto_release_pending:
            return False
        if self._release_wait is None:
            self._release_wait = GameReleaseWait(game_name)
        wait = self._release_wait

        def log(message: str) -> None:
            self.win.append_log(message)
            self.win._append_schedule_log(message)

        def decide(decision: ReleaseDecision) -> None:
            if not self.win._auto_sequence_active or self._release_wait is not wait:
                return
            self.win._auto_release_pending = False
            if decision == ReleaseDecision.RELEASED:
                self._release_wait = None
                self.win._active_auto_game = ""
                self.win._append_schedule_log(f"{game_name}已完全退出，继续下一个模块。")
            elif decision == ReleaseDecision.TIMEOUT:
                self.win._auto_run_failed = True
                self.win._auto_error = wait.error
                self.win._active_auto_label = f"关闭{game_name}"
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
        self.win._auto_release_pending = True
        self.win.append_log(f"自动模式：关闭{game_name}后再继续下一个模块…")
        self.win._append_schedule_log(f"等待{game_name}完全退出…")
        location = getattr(self.win, "_run_location", None)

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
        if not self.win._auto_sequence_active:
            return
        limits = getattr(self.win, "_plan_limits", None)
        if limits is not None and limits.timed_out:
            self.win._abort_auto_sequence(mark_done=False)
            return
        label = getattr(self.win, "_active_auto_label", "当前模块")
        self.win._active_auto_label = None
        self.win._active_auto_step = None
        if self.win._auto_plans:
            self.win.append_log("自动模式：本项完成，等待上一模块完全退出后继续。")
            self.win._append_schedule_log(f"完成模块：{label}，准备下一项。")
        else:
            self.win._append_schedule_log(f"完成模块：{label}")
        self.win._schedule_auto_advance()

    def schedule_advance(self) -> None:
        if not self.win._auto_sequence_active or self.run is None:
            return
        if self.run.drain(time.monotonic()):
            self._later(1200, self.win._auto_advance_when_idle)

    def advance_when_idle(self) -> None:
        if not self.win._auto_sequence_active or self.run is None:
            return
        busy = (self.win.worker is not None or self.win.ww_engine_worker is not None
                or self.win.nte_launch_worker is not None or self.win._auto_release_pending)
        decision = self.run.advance(time.monotonic(), busy=busy,
                                    queued=bool(self.win._schedule_queue), pending_group=pending_group)
        if decision == Advance.TIMEOUT:
            message = "上一模块超过 2 分钟仍未退出，停止后续模块。"
            self.win._auto_run_failed = True
            self.win._auto_error = message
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

    def finish_sequence(self) -> None:
        if self.run is not None and not self.run.finish():
            return
        self._release_wait = None
        notification = self.aggregate_summary()
        background = self.win._background_run_active
        if notification and notification.get("outcome") != "success":
            self.win._auto_run_failed = True
        if self.win.auto_keys and not self.win._auto_run_failed:
            self.win._mark_plan_done(self.win.auto_keys)
        elif self.win._auto_run_failed:
            self.win.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        self.win._auto_sequence_active = False
        self.win._auto_plans = []
        self.win._active_auto_label = None
        self.win._active_auto_step = None
        self.win._active_auto_game = ""
        self.win._release_auto_lock()
        self.win._append_schedule_log(
            "计划结束（有失败项）。" if self.win._auto_run_failed else "全部计划模块已完成。"
        )
        if notification and (self.win._auto_summaries or self.win._auto_run_failed):
            self.win._notify_run_finished(notification, is_auto=True)
        self.win._auto_summaries = []
        self.win._auto_started_at = ""
        self.win._auto_error = ""

        def finish_tail() -> None:
            if background:
                self.win._background_run_active = False
                self.win._background_plan_name = ""
                self.win._background_marker = ""
                self.win._auto_started = False
                self.win.auto_mode = False
                self.win.auto_exit = False
                self.win._refresh_run_indicators()
                if hasattr(self.win, "schedule_hint"):
                    self.win.refresh_schedules()
                limits = getattr(self.win, "_plan_limits", None)
                if limits is not None and limits.complete():
                    return
                self.win._append_schedule_log(
                    "后台计划有失败项，继续在托盘运行。" if self.win._auto_run_failed
                    else "后台计划完成，继续在托盘运行。"
                )
                QTimer.singleShot(1500, self.win._pump_schedule_queue)
                return
            if self.win.auto_exit:
                if self.win._serverchan_pending:
                    self.win._quit_after_notifications = True
                    self.win.append_log("自动模式结束，等待 Server酱通知发送后退出。")
                else:
                    self.win.append_log("自动模式结束，准备退出。")
                    QTimer.singleShot(600, self.win._request_quit)
            else:
                self.win.append_log(
                    "自动任务有失败项，GardenPilot 保持运行。" if self.win._auto_run_failed
                    else "自动任务完成，GardenPilot 保持运行。"
                )
                QTimer.singleShot(1500, self.win._pump_schedule_queue)

        self.win._when_closes_done(finish_tail)

    def abort_sequence(self, mark_done: bool = True) -> None:
        if not self.win._auto_sequence_active:
            return
        if self.run is not None:
            self.run.finish()
        self._release_wait = None
        self.win._auto_release_pending = False
        notification = self.aggregate_summary(
            "failed" if self.win._auto_run_failed else "stopped"
        )
        limits = getattr(self.win, "_plan_limits", None)
        timed_out = bool(limits is not None and limits.timed_out)
        if limits is not None:
            limits.cancel()
        background = self.win._background_run_active
        if self.win.auto_keys and mark_done and not timed_out:
            # 继续防止当天自动重启，手动停止不再伪装成完成。
            self.win._mark_plan_done(self.win.auto_keys, stopped=True)
        self.win._auto_sequence_active = False
        self.win._auto_plans = []
        self.win._child_session_logoff_pending = False
        self.win._active_auto_label = None
        self.win._active_auto_step = None
        self.win._active_auto_game = ""
        if timed_out:
            QTimer.singleShot(1500, self.win._pump_schedule_queue)
        else:
            self.win._schedule_queue.clear()
        self.win._background_run_active = False
        self.win._background_plan_name = ""
        self.win._background_marker = ""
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
        # A user stop must not inherit the schedule's -e exit flag.  Leaving
        # auto_exit set would close the app after the next manual run too.
        self.win.auto_mode = False
        self.win.auto_exit = False
        self.win._auto_started = False
        if notification and (self.win._auto_summaries or self.win._auto_run_failed):
            self.win._notify_run_finished(notification, is_auto=True)
        self.win._auto_summaries = []
        self.win._auto_started_at = ""
        self.win._auto_error = ""
        if background:
            self.win.append_log("后台计划已停止，继续在托盘运行。")

    def begin_sequence(
        self,
        keys: list[str],
        exit_after: bool,
    ) -> None:
        self._release_wait = None
        self.run = None
        self.win._run_location = None
        self.win.auto_keys = normalize_plan_keys(keys)
        self.win.auto_exit = bool(exit_after)
        self.win.auto_mode = True
        self.win._active_auto_game = ""
        self.win._active_auto_step = None
        self.win._last_schedule_status = ""
        self.win._auto_run_failed = False
        self.win._auto_summaries = []
        self.win._auto_started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.win._auto_error = ""
        self.run = SerialRun(tuple(self.win.auto_keys), self.build_auto_plans(list(self.win.auto_keys)),
                             self.win._auto_started_at)
        self.win._auto_plans = self.run.pending
        if not self.win._auto_plans:
            self.win.append_log("自动模式：没有可执行的每日任务，跳过。")
            self.win._append_schedule_log("没有可执行的计划模块，跳过。")
            self.win._finish_auto_sequence()
            return
        limits = getattr(self.win, "_plan_limits", None)
        if limits is not None and self.win._background_run_active:
            limits.arm()
        self.win._auto_sequence_active = True
        sequence_text = " → ".join(
            schedule_plan_name(keys) for _kind, keys in self.win._auto_plans
        )
        self.win.append_log("自动模式顺序：" + sequence_text)
        self.win._append_schedule_log("计划顺序（按卡片依次执行）：" + sequence_text)
        self.win._run_next_auto_plan()

    def start_auto(self) -> None:
        if self.win._auto_started:
            return
        if self.win.auto_keys:
            filtered = self.win._apply_one_off_skips(self.win.auto_keys)
            if not filtered:
                message = "一次性计划接管：今天的任务由一次性计划执行，主计划跳过。"
                self.win.append_log(message)
                self.win._append_schedule_log(message)
                if self.win.auto_exit:
                    QTimer.singleShot(600, self.win._request_quit)
                return
            self.win.auto_keys = filtered
        if self.win.auto_keys and self.win._plan_done_recently(self.win.auto_keys):
            self.win.append_log("该计划刚执行过，跳过重复启动。")
            self.win._append_schedule_log("该计划刚执行过，跳过重复启动。")
            if self.win.auto_exit:
                QTimer.singleShot(600, self.win._request_quit)
            return
        if not self.win._try_auto_lock():
            return
        self._begin_locked(self.win.auto_keys or list(DEFAULT_TASKS), self.win.auto_exit)

    def startup_failed(self, exc: Exception) -> None:
        if self._startup_error:
            return
        self._startup_error = True
        win = self.win
        self._release_wait = None
        step = getattr(win, "_step", None)
        thread = getattr(step, "thread", None)
        if thread is not None and thread.isRunning() is True:
            # 已移交给工作线程时，由该线程的结束回调收尾，禁止提前释放运行锁。
            win._auto_run_failed = True
            win._auto_error = str(exc)
            win.append_log(f"启动后发生异常，正在停止当前步骤：{exc}")
            step.stop()
            return
        if self.run is not None:
            self.run.finish()
        win._step = win._active_step_target = win.run_board = None
        win._active_engine_keys = []
        win._nte_launch_keys = []
        win._auto_sequence_active = win._auto_started = False
        win._background_run_active = win.auto_mode = win.auto_exit = False
        win._background_marker = win._background_plan_name = ""
        win._auto_started_at = win._active_auto_game = ""
        win._child_session_logoff_pending = False
        win._run_location = None
        win._auto_summaries = []
        win._active_auto_label = win._active_auto_step = None
        win._auto_release_pending = False
        win._auto_plans = []
        win._auto_run_failed = True
        win._auto_error = str(exc)
        win._release_auto_lock()
        limits = getattr(win, "_plan_limits", None)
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

    def _begin_locked(self, keys, exit_after, name=None, marker=None) -> bool:
        self._startup_error = False
        try:
            self.win._auto_started = True
            if self.win._auto_waiting:
                self.win._auto_waiting = False
                self.win.append_log("自动模式：上一个任务已结束，开始本次任务。")
                self.win._append_schedule_log("上一个任务已结束，开始本次计划。")
            if name is not None:
                self.win._background_run_active = True
                self.win._background_plan_name = name
                self.win._background_marker = marker or "_".join(keys)
                self.win.auto_wait_previous = False
                self.win.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
                self.win._append_schedule_log(f"后台计划触发：{name}")
                self.win._refresh_run_indicators()
            self.win._begin_auto_sequence(keys, exit_after=exit_after)
            return not self._startup_error
        except Exception as exc:
            self.startup_failed(exc)
            return False

    def dispatch(self, keys, name, marker=None, plan=None) -> bool:
        """为这次派发固定超时和完成选项，启动失败时撤销其定时器。"""
        from .plan_limits import PlanLimits

        if self.win._any_run_active():
            return False
        previous = getattr(self.win, "_plan_limits", None)
        if previous is not None:
            previous.cancel()
        limits = self.win._plan_limits = PlanLimits(self.win, plan)
        started = False
        try:
            started = self.start_background_plan(keys, name, marker=marker)
            return started
        finally:
            if not started:
                limits.cancel()

    def start_background_plan(
        self,
        keys: list[str],
        name: str,
        marker: str | None = None,
    ) -> bool:
        if getattr(self.win, "_test_thread", None) is not None:
            return False
        if getattr(self.win, "_pending_closes", 0) or getattr(self.win, "_auto_release_pending", False):
            return False
        keys = normalize_plan_keys(keys)
        if (
            self.win._background_run_active
            or self.win._auto_sequence_active
            or self.win._parallel_run is not None
            or self.win.worker is not None
            or self.win.ww_engine_worker is not None
            or self.win.nte_launch_worker is not None
        ):
            return False
        if not self.win._try_auto_lock(quiet=True):
            now = time.time()
            if now - self.win._schedule_skip_logged_at >= 60.0:
                self.win._schedule_skip_logged_at = now
                self.win.append_log("后台计划：另一个 GardenPilot 任务正在运行，稍后重试。")
            return False
        return self._begin_locked(keys, False, name, marker)

    def continue_after_worker(self, stopped: bool, outcome: str) -> None:
        if self.win.auto_mode and self.win._auto_sequence_active:
            if stopped:
                self.win._abort_auto_sequence()
            else:
                try:
                    self.win._auto_plan_step_finished()
                except Exception as exc:  # noqa: BLE001 - never leak the run lock
                    self.win.append_log(f"自动计划衔接失败：{exc}")
                    self.win._abort_auto_sequence()
            return
        if self.win.auto_mode:
            self.win._release_auto_lock()
        if self.win.auto_mode and self.win.auto_exit:
            self.win.append_log("自动模式结束，准备退出。")
            QTimer.singleShot(600, self.win._request_quit)
        elif self.win.auto_mode:
            self.win.append_log("自动任务完成，GardenPilot 保持运行。")
