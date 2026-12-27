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
        win = self.win
        recorders = [win.report_recorder]
        prun = win._parallel_run
        if prun is not None:
            for lane in list(prun.lanes.values()):
                if lane.recorder is not None:
                    recorders.append(lane.recorder)
        for r in recorders:
            if r is not None:
                try:
                    r.add_issue("计划超时", message)
                except Exception:
                    pass

    def expire(self):
        win = self.win
        if not self._is_current() or self.timed_out:
            return
        if not win._auto_sequence_active or not win._background_run_active:
            return
        prun = win._parallel_run
        if prun is not None and prun.aborted:
            return
        self.timed_out = True
        win._child_session_logoff_pending = False
        name = win._background_plan_name or ""
        message = "计划%s超过 %d 小时限制，已请求停止" % (name, self.timeout_hours)
        win._auto_run_failed = True
        win._auto_error = "计划“%s”超时（%d 小时）" % (name, self.timeout_hours)
        win._append_schedule_log("计划超时：%s（%d 小时）" % (name, self.timeout_hours))
        self._record_timeout(message)
        if prun is not None:
            win._abort_parallel_run(mark_done=False)
        elif win._step is not None:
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

    def _try_logoff(self):
        win = self.win
        if self._run is not None and getattr(win.sequence, "run", None) is not self._run:
            return
        if win._any_run_active():
            return
        if win._schedule_queue or _deferred_work_pending():
            win._child_session_logoff_pending = True
            return
        win._logoff_child_session_after_plan()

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
