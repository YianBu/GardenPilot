"""运行编排 · 单轨自动计划序列控制器。

负责 ``--auto``、后台计划与「立即运行」共用的单轨序列：按编译好的计划步骤逐项启动
任务线程 / 鸣潮每日引擎 / 异环启动器，步骤之间等待上一个模块与游戏完全退出；结束后
写当日完成标记、聚合摘要并发送通知，最后交还运行锁并按需退出。

运行状态保存在宿主窗口（``self.win``）的 ``auto_*`` / ``_auto_*`` 字段上，本类只承载
流程逻辑；窗口的方法保留为同名转发，Qt 控件交互仍在 ``GardenWindow`` 中完成。
"""

from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import QTimer

from ..games import get_game
from ..modules import REGISTRY
from ..plans import split_plan_lanes
from ..tasks import (
    DEFAULT_TASKS,
    schedule_plan_name,
    task_names,
)
from .plan import ENGINE_STEP, build_plan_groups, current_actions, pending_group, plan_target_game
from .summary import aggregate_auto_summary


class AutoSequence:
    """单轨自动计划的步骤调度；状态字段保存在宿主窗口上。"""

    def __init__(self, win) -> None:
        self.win = win
        self._tail_checked = False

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
            acquired = self.win._auto_lock.try_acquire()
        except Exception as exc:  # noqa: BLE001 - do not block a scheduled run
            self.win._auto_lock.release()
            self.win.append_log(f"自动模式：运行锁初始化失败，继续执行：{exc}")
            return True
        if acquired:
            if self.win._auto_waiting:
                self.win._auto_waiting = False
                self.win.append_log("自动模式：上一个任务已结束，开始本次任务。")
                self.win._append_schedule_log("上一个任务已结束，开始本次计划。")
            return True
        self.win._auto_lock.release()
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
        if not self.win._auto_wait_scheduled:
            self.win._auto_wait_scheduled = True
            QTimer.singleShot(2000, self.win._auto_lock_retry)
        return False

    def auto_lock_retry(self) -> None:
        self.win._auto_wait_scheduled = False
        self.win.start_auto()

    def release_auto_lock(self) -> None:
        try:
            self.win._auto_lock.release()
        except Exception:
            pass

    def run_next(self) -> None:
        try:
            self.win._run_next_auto_plan_inner()
        except Exception as exc:  # noqa: BLE001 - release the run lock on any setup error
            self.win.append_log(f"自动计划启动失败：{exc}")
            self.win._abort_auto_sequence(mark_done=False)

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
        if not self.win._auto_plans:
            self.win._finish_auto_sequence()
            return
        kind, keys = self.win._auto_plans.pop(0)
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
            self.win._auto_plans.insert(0, (kind, list(keys)))
            self.win._active_auto_label = None
            self.win._active_auto_step = None
            QTimer.singleShot(3000, self.win._run_next_auto_plan)
            return
        self.win._launch_auto_plan(kind, list(keys), label)

    def launch_plan(self, kind: str, keys: list[str], label: str) -> None:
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
            QTimer.singleShot(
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
        self.win.append_log(f"自动模式：关闭{game_name}后再继续下一个模块…")
        self.win._append_schedule_log(f"等待{game_name}完全退出…")
        self.win._auto_release_pending = True

        def log(message: str) -> None:
            self.win.append_log(message)
            self.win._append_schedule_log(message)

        def done(closed: bool) -> None:
            self.win._auto_release_pending = False
            if closed:
                self.win._active_auto_game = ""
                self.win._append_schedule_log(f"{game_name}已完全退出，继续下一个模块。")
            else:
                self.win._append_schedule_log(f"{game_name}仍在退出，暂不启动下一个模块。")
                self.win.append_log(
                    f"自动模式：{game_name}仍有进程未退出，3 秒后重试，避免前后模块同时操作。"
                )
            if on_result is not None:
                on_result(bool(closed))

        def fail(message: str) -> None:
            log(f"关闭{game_name}失败：{message}")
            done(False)

        self.win._close_session_async(
            lambda log_cb: bool(module.close_session(log_cb)),
            log,
            done,
            on_error=fail,
        )
        return False

    def step_finished(self) -> None:
        if not self.win._auto_sequence_active:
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
        if not self.win._auto_sequence_active or self.win._auto_advance_pending:
            return
        self.win._auto_advance_pending = True
        self.win._auto_advance_attempts = 0
        self.win._auto_advance_logged = False
        QTimer.singleShot(1200, self.win._auto_advance_when_idle)

    def advance_when_idle(self) -> None:
        if not self.win._auto_sequence_active:
            self.win._auto_advance_pending = False
            return
        busy = bool(
            self.win.worker is not None
            or self.win.ww_engine_worker is not None
            or self.win.nte_launch_worker is not None
            or self.win._auto_release_pending
        )
        if busy:
            self.win._auto_advance_attempts += 1
            if not self.win._auto_advance_logged and self.win._auto_advance_attempts >= 3:
                self.win._auto_advance_logged = True
                self.win.append_log("自动模式：等待上一模块的工作线程和游戏进程完全退出…")
                self.win._append_schedule_log("等待上一模块完全退出…")
            if self.win._auto_advance_attempts > 300:
                self.win._auto_advance_pending = False
                self.win.append_log("自动模式：上一模块超过 2 分钟仍未退出，停止后续模块。")
                self.win._append_schedule_log("上一模块未退出，停止后续模块。")
                self.win._abort_auto_sequence(mark_done=False)
                return
            QTimer.singleShot(400, self.win._auto_advance_when_idle)
            return
        self.win._auto_advance_pending = False
        self.win._auto_advance_attempts = 0
        self.win._auto_advance_logged = False
        if not self.win._auto_plans and not self.win._schedule_queue and not self._tail_checked:
            self._tail_checked = True
            self.win._auto_plans.extend(pending_group(self.win.auto_keys))
        if not self.win._auto_plans:
            self.win._finish_auto_sequence()
            return
        self.win._run_next_auto_plan()

    def finish_sequence(self) -> None:
        notification = self.aggregate_summary()
        background = self.win._background_run_active
        if self.win.auto_keys and not self.win._auto_run_failed:
            self.win._mark_plan_done(self.win.auto_keys)
        elif self.win._auto_run_failed:
            self.win.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        self.win._auto_sequence_active = False
        self.win._auto_plans = []
        self.win._active_auto_label = None
        self.win._active_auto_step = None
        self.win._active_auto_game = ""
        self.win._auto_advance_pending = False
        self.win._auto_advance_attempts = 0
        self.win._release_auto_lock()
        self.win._append_schedule_log("全部计划模块已完成。")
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
                self.win.append_log("后台计划完成，GardenPilot 继续在托盘运行。")
                self.win._append_schedule_log("后台计划完成，继续在托盘运行。")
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
                self.win.append_log("自动任务完成，GardenPilot 保持运行。")
                QTimer.singleShot(1500, self.win._pump_schedule_queue)

        self.win._when_closes_done(finish_tail)

    def abort_sequence(self, mark_done: bool = True) -> None:
        if not self.win._auto_sequence_active:
            return
        notification = self.aggregate_summary(
            "failed" if self.win._auto_run_failed else "stopped"
        )
        background = self.win._background_run_active
        if self.win.auto_keys and mark_done:
            # A user stop also counts as today's attempt so the background
            # dispatcher does not immediately restart the same plan.
            self.win._mark_plan_done(self.win.auto_keys)
        self.win._auto_sequence_active = False
        self.win._auto_plans = []
        self.win._active_auto_label = None
        self.win._active_auto_step = None
        self.win._active_auto_game = ""
        self.win._auto_advance_pending = False
        self.win._auto_advance_attempts = 0
        self.win._schedule_queue.clear()
        self.win._background_run_active = False
        self.win._background_plan_name = ""
        self.win._background_marker = ""
        self.win._release_auto_lock()
        self.win._refresh_run_indicators()
        if hasattr(self.win, "schedule_hint"):
            self.win.refresh_schedules()
        self.win.append_log("自动模式已停止。")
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
        self._tail_checked = False
        self.win.auto_keys = list(keys)
        self.win.auto_exit = bool(exit_after)
        self.win.auto_mode = True
        self.win._active_auto_game = ""
        self.win._active_auto_step = None
        self.win._last_schedule_status = ""
        self.win._auto_advance_pending = False
        self.win._auto_advance_attempts = 0
        self.win._auto_advance_logged = False
        self.win._auto_run_failed = False
        self.win._auto_summaries = []
        self.win._auto_started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.win._auto_error = ""
        self.win._auto_plans = self.build_auto_plans(list(self.win.auto_keys))
        if not self.win._auto_plans:
            self.win.append_log("自动模式：没有可执行的每日任务，跳过。")
            self.win._append_schedule_log("没有可执行的计划模块，跳过。")
            self.win._finish_auto_sequence()
            return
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
        self.win._auto_started = True
        if not self.win.auto_keys:
            self.win.auto_keys = list(DEFAULT_TASKS)
        self.win._begin_auto_sequence(self.win.auto_keys, self.win.auto_exit)

    def start_background_plan(
        self,
        keys: list[str],
        name: str,
        marker: str | None = None,
    ) -> bool:
        cloud_keys, client_keys = split_plan_lanes(keys)
        if cloud_keys and client_keys:
            return self.win._start_parallel_background_plan(
                keys,
                name,
                cloud_keys=cloud_keys,
                client_keys=client_keys,
                marker=marker,
            )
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
        self.win._background_run_active = True
        self.win._background_plan_name = name
        self.win._background_marker = marker or "_".join(str(key) for key in keys)
        self.win._auto_started = True
        self.win.auto_wait_previous = False
        self.win.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
        self.win._append_schedule_log(f"后台计划触发：{name}")
        self.win._refresh_run_indicators()
        try:
            self.win._begin_auto_sequence(
                keys,
                exit_after=False,
            )
        except Exception as exc:  # noqa: BLE001 - never leave the background run stuck
            self.win.append_log(f"后台计划启动失败：{exc}")
            self.win._abort_auto_sequence(mark_done=False)
            return False
        return True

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
