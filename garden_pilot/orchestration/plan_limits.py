from PySide6.QtCore import QTimer, Qt


def _deferred_work_pending() -> bool:
    """计划主体结束后是否还有延后执行的工作（如异环清活力待办）。"""
    try:
        from . import plan as orch_plan

        return bool(orch_plan.pending_group())
    except Exception:  # noqa: BLE001 - 查询失败不阻止注销
        return False


class PlanLimits:
    """计划级超时、退出与子会话注销控制：每次调度一个对象，外部挂在 win._plan_limits。"""

    def __init__(self, win, plan):
        self.win = win
        self._run = None
        self.timer = None
        try:
            hours = int(getattr(plan, "timeout_hours", 0) or 0)
        except (TypeError, ValueError):
            hours = 0
        self.timeout_hours = max(0, min(24, hours))
        self.exit_after = bool(getattr(plan, "exit_after", False))
        self.logoff_child_session = bool(
            getattr(plan, "logoff_child_session", False)
        )
        self.timed_out = False

    def _is_current(self):
        return getattr(self.win, "_plan_limits", None) is self

    def arm(self):
        if not self._is_current() or self.timeout_hours <= 0 or self.timer is not None:
            return
        t = QTimer(self.win)
        t.setSingleShot(True)
        t.setTimerType(Qt.PreciseTimer)
        t.setInterval(self.timeout_hours * 3600 * 1000)
        t.timeout.connect(self.expire)
        self.timer = t
        t.start()

    def _stop_timer(self):
        t, self.timer = self.timer, None
        if t is not None:
            t.stop()
            t.deleteLater()

    def cancel(self):
        self._stop_timer()
        if self._is_current():
            self.win._plan_limits = None

    def _record_timeout(self, message):
        recorder = self.win.report_recorder
        if recorder is not None:
            try:
                recorder.add_issue("计划超时", message)
            except Exception:  # noqa: BLE001
                pass

    def expire(self):
        win = self.win
        if not self._is_current() or self.timed_out:
            return
        if not win._auto_sequence_active or not win._background_run_active:
            return
        self.timed_out = True
        win._child_session_logoff_pending = False
        name = win._background_plan_name or ""
        message = "计划%s超过 %d 小时限制，已请求停止" % (name, self.timeout_hours)
        win._auto_run_failed = True
        win._auto_error = "计划“%s”超时（%d 小时）" % (name, self.timeout_hours)
        win._append_schedule_log("计划超时：%s（%d 小时）" % (name, self.timeout_hours))
        self._record_timeout(message)
        if win._step is not None:
            win._step.stop()
        else:
            win._abort_auto_sequence(mark_done=False)

    def complete(self):
        win = self.win
        self._stop_timer()
        if not self._is_current():
            return False
        if self.timed_out:
            win._child_session_logoff_pending = False
            self.cancel()
            return False
        pending = bool(getattr(win, "_child_session_logoff_pending", False))
        logoff = bool(self.logoff_child_session or pending)
        if win._schedule_queue or ((logoff or self.exit_after) and _deferred_work_pending()):
            if logoff:
                win._child_session_logoff_pending = True
                win._append_schedule_log("仍有排队计划，全部完成后再注销子会话。")
            if self.exit_after:
                win._append_schedule_log("仍有排队计划，本次不退出 GardenPilot。")
            self.cancel()
            return False
        if logoff:
            self._run = getattr(getattr(win, "sequence", None), "run", None)
            win._child_session_logoff_pending = False
            win._append_schedule_log("计划已完成，准备注销子会话。")
            QTimer.singleShot(500, self._try_logoff)
        if self.exit_after:
            win._append_schedule_log("计划已完成，准备退出 GardenPilot。")
            QTimer.singleShot(500, self._try_quit)
            return True
        self.cancel()
        return False

    LOGOFF_RETRY_MS = 500
    LOGOFF_RETRY_LIMIT = 40

    def _try_logoff(self, attempt: int = 0):
        win = self.win
        try:
            current = getattr(getattr(win, "sequence", None), "run", None)
            if self._run is not None and current is not self._run and win._any_run_active():
                # 新计划已接管：交给下一个计划的收尾或队列空闲后的冲刷来注销。
                win._child_session_logoff_pending = True
                return
            if win._any_run_active():
                # 收尾回调与执行器关闭可能有先后：短时间轮询，不能静默放弃。
                if attempt < self.LOGOFF_RETRY_LIMIT:
                    QTimer.singleShot(self.LOGOFF_RETRY_MS,
                                      lambda: self._try_logoff(attempt + 1))
                else:
                    win._child_session_logoff_pending = True
                    win._append_schedule_log("任务仍在运行，子会话将在空闲后注销。")
                return
            if win._schedule_queue or _deferred_work_pending():
                win._child_session_logoff_pending = True
                return
            win._child_session_logoff_pending = False
            win._logoff_child_session_after_plan()
        except Exception as exc:  # noqa: BLE001 - 注销失败要留痕，不能静默丢失
            try:
                win._append_schedule_log(f"注销子会话失败：{exc}")
            except Exception:
                pass

    def _try_quit(self):
        win = self.win
        if not self._is_current():
            return
        if (win._any_run_active() or win._schedule_queue
                or win._force_quit):
            self.cancel()
            return
        if _deferred_work_pending():
            self.cancel()
            win._pump_schedule_queue()
            return
        if win._serverchan_pending or win._pending_closes:
            QTimer.singleShot(500, self._try_quit)
            return
        self.cancel()
        win._request_quit()
