"""运行报告的记录、收尾和展示"""

from __future__ import annotations

from PySide6.QtCore import QTimer

from garden_pilot import evidence as evidence_mod
from garden_pilot.background_task import BackgroundTask
from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration import summary as orch_summary
from garden_pilot.results import task_result
from garden_pilot.run_reports import (
    DAILY_TASK_KEYS,
    RunReportRecorder,
    build_daily_report,
    load_history,
    prune_logs,
    prune_reports,
)
from garden_pilot.tasks import get_spec, report_task_label, task_names
from garden_pilot.ui_reports import ReportsPage
from garden_pilot.weekly import week_key


class ReportsWindowMixin:
    # ----------------------------------------------------------- run reports
    def _ensure_reports_page(self):
        page = self.reports_page
        if page is not None:
            return page
        placeholder = getattr(self, "_reports_placeholder", None)
        page = ReportsPage()
        self.reports_page = page
        if placeholder is not None and self.pages.indexOf(placeholder) >= 0:
            index = self.pages.indexOf(placeholder)
            self.pages.insertWidget(index, page)
            self.pages.removeWidget(placeholder)
            placeholder.deleteLater()
            self._reports_placeholder = None
            self.pages.setCurrentIndex(self.pages.indexOf(page))
        return page

    def _schedule_reports_refresh(self) -> None:
        """运行报告页可见时防抖刷新，避免每次收尾都同步重建树。"""
        if self.reports_page is None or self._reports_refresh_pending:
            return
        self._reports_refresh_pending = True

        def run() -> None:
            self._reports_refresh_pending = False
            page = self.reports_page
            if page is not None and self.pages.currentWidget() is page:
                page.refresh()

        QTimer.singleShot(500, run)

    def _prune_logs_async(self) -> None:
        """启动后后台清理过期轮转日志与旧截图，不阻塞界面。"""
        def work(_log):
            return prune_logs()

        def done(result):
            try:
                removed = int((result or {}).get("files", 0))
            except Exception:
                removed = 0
            if removed > 0:
                self.append_log(f"已清理过期日志/截图：{removed} 个文件")

        BackgroundTask(self).start(work, on_result=done)

    def _prune_reports_async(self) -> None:
        """每日计划任务启动时后台清理过期运行报告，不阻塞计划启动。"""
        def work(_log):
            removed = 0
            try:
                before = len(load_history())
                removed = max(0, before - len(prune_reports()))
            except Exception as exc:  # noqa: BLE001 - 清理失败不影响计划执行
                from .runtime_log import append_runtime_log
                append_runtime_log(f"计划启动清理旧报告失败：{type(exc).__name__}")
            return {"reports": removed}

        def done(result):
            try:
                removed = int((result or {}).get("reports", 0))
            except Exception:
                removed = 0
            if removed > 0:
                self.append_log(f"已清理过期运行报告：{removed} 条")
                self._schedule_reports_refresh()

        BackgroundTask(self).start(work, on_result=done)

    def _attach_report_evidence(self, recorder, game_keys) -> None:
        """给运行报告挂上事件取证（低帧率环形缓冲，只在出错/警告/停止时落盘）。"""
        game_key = next((str(key) for key in game_keys if key), "")
        if not game_key:
            return
        try:
            source = evidence_mod.WindowFrameSource(game_key)
            evidence = evidence_mod.EvidenceRecorder(
                recorder.folder / "evidence",
                label=recorder.label,
                game_key=game_key,
                frame_source=source,
            )
            recorder.attach_evidence(evidence)
            evidence.start()
        except Exception as exc:  # noqa: BLE001 - 取证失败不能挡住运行
            self.append_log(f"取证录制未启用：{exc}")

    def _begin_report(self, label: str, task_keys, game_keys) -> None:
        self._report_ticket = object()
        old = self.report_recorder
        if old is not None:
            BackgroundTask(self).start(lambda _log: old.finish("stopped"))
        self.report_recorder = RunReportRecorder(
            label, list(task_keys), list(game_keys), timing=getattr(self, "_step_timing", None),
        )
        location = getattr(self, "_run_location", None)
        remote = bool(location and location.remote)
        self.report_recorder.location = location
        self.report_recorder.start(capture=not remote)
        if not remote:
            self._attach_report_evidence(self.report_recorder, game_keys)
        self._run_failed = False
        self._last_run_error = ""

    def _unstarted_report(self, keys, message, *, scheduled=False, timing=None):
        games = list(dict.fromkeys(get_spec(key).game for key in keys))
        recorder = RunReportRecorder(report_task_label(keys) or task_names(keys), keys, games, timing=timing)
        recorder.start(capture=False)
        recorder.add_issue("未启动", message)
        for key in keys:
            recorder.results.append(task_result(key, "unstarted", message, attempts=0))
            if scheduled:
                REGISTRY.get(get_spec(key).game).defer_blocked(key, week_key(), launch_failed=True)
        return recorder

    def _report_start_failure(self, keys, message, *, launcher=None):
        auto = self._auto_sequence_active
        self.report_recorder = self._unstarted_report(
            keys, message, scheduled=auto, timing=getattr(self, "_step_timing", None),
        )
        location = getattr(launcher, "location", None) or getattr(self, "_run_location", None)
        self.report_recorder.location = location
        if launcher is not None and location and location.remote:
            frame = getattr(launcher, "last_frame", None)
            if frame is not None:
                self.report_recorder.frame(frame, captured_at=getattr(launcher, "last_frame_at", None))
            if update := getattr(launcher, "update_notice", ""):
                self.report_recorder.log(update)
            if progress := getattr(launcher, "last_progress", ""):
                self.report_recorder.log("最后进展：" + progress)
            stage = getattr(launcher, "last_stage", "") or "等待子会话启动器返回状态"
            prefix = "子会话" if frame is not None else "子会话未返回画面，"
            self.report_recorder.log(prefix + "最后阶段：" + stage)
        self._finish_report("failed", message, blocking=True)

    def _finish_report_recorder(
        self,
        recorder: RunReportRecorder | None,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
        is_current=None,
    ) -> None:
        """Finalize one recorder off the GUI thread and report the summary via on_done."""
        if recorder is None:
            if on_done is not None:
                on_done(None)
            return
        limits = getattr(self, "_plan_limits", None)
        if limits is not None and limits.timed_out:
            outcome, error = "failed", self._auto_error or "计划超时"
        summary = orch_summary.recorder_summary(recorder, outcome, error)
        outcome, error = summary["outcome"], summary["error"]
        reset_hour = int(getattr(self.app_settings, "daily_reset_hour", 5))
        is_daily = outcome == "success" and bool(
            set(str(key) for key in recorder.task_keys) & DAILY_TASK_KEYS
        )

        def work(_log):
            path = ""
            try:
                path = str(recorder.finish(outcome, error) or "")
            except Exception as exc:
                from .runtime_log import append_runtime_log
                append_runtime_log(f"报告收尾失败：{type(exc).__name__}")
                path = ""
            daily_path = ""
            if is_daily:
                try:
                    daily_path = str(build_daily_report(reset_hour=reset_hour) or "")
                except Exception:
                    daily_path = ""
            try:
                prune_logs()
            except Exception:
                pass
            return path, daily_path

        def complete(value) -> None:
            if is_current is not None and not is_current():
                return
            path, daily_path = value if value else ("", "")
            if path:
                self._last_report_path = path
                summary["report_path"] = path
            if daily_path:
                summary["daily_report_path"] = daily_path
            self._last_run_summary = summary
            try:
                if hasattr(self, "progress_panel"):
                    self._refresh_harvest()
                self._schedule_reports_refresh()
                self._refresh_task_statuses()
            except Exception as exc:
                self.append_log(f"刷新报告界面失败：{exc}")
            finally:
                if on_done is not None:
                    on_done(summary)

        def handle_error(message: str) -> None:
            self.append_log(f"保存运行报告失败：{message}")
            complete(("", ""))

        if blocking:
            try:
                value = work(None)
            except Exception as exc:  # noqa: BLE001 - shutdown must continue
                self.append_log(f"保存运行报告失败：{exc}")
                value = ("", "")
            complete(value)
            return
        BackgroundTask(self).start(work, on_result=complete, on_error=handle_error)

    def _finish_report(
        self,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        recorder = self.report_recorder
        self.report_recorder = None
        self._run_failed = False
        ticket = self._report_ticket = object()
        auto = self._auto_sequence_active
        batch = self._auto_summaries if auto else None

        def current():
            # 写盘可以继续，旧结果不能覆盖最新报告、发送手动通知或推进下一轮。
            return (self._report_ticket is ticket and self._auto_sequence_active == auto
                    and (not auto or self._auto_summaries is batch))

        def complete(summary) -> None:
            if not current():
                return
            self._report_ticket = None
            if summary is not None:
                if self._auto_sequence_active and self._parallel_run is None:
                    if summary["outcome"] == "failed":
                        self._auto_run_failed = True
                    self._auto_summaries.append(summary)
                elif self._parallel_run is None:
                    self._notify_run_finished(summary, is_auto=False)
            if on_done is not None:
                on_done()

        self._finish_report_recorder(
            recorder, outcome, error, on_done=complete, blocking=blocking, is_current=current
        )
