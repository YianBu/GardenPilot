"""异环（NTE）· 每日流程编排。"""

from __future__ import annotations

import time
from datetime import datetime

from ...errors import StopRequested
from ...input import GameInput
from ..base import NteDailyStep
from .cinema import NteCinemaTask
from .coffee import NteCoffeeTask
from .daily_claim import NteDailyClaimTask
from .gift import NteGiftTask
from .store import NteStoreTask
from .anomaly import NteAnomalyDomainTask, NteHunterTask, NtePilgrimageTask

ROUTINE_STEPS = (
    ("pilgrimage", "异象巡礼", NtePilgrimageTask),
    ("domain", "异象界域", NteAnomalyDomainTask),
    ("hunter", "异象追猎", NteHunterTask),
    ("coffee", "一咖舍", NteCoffeeTask),
    ("claim", "每日领取", NteDailyClaimTask),
    ("cinema", "影院约会", NteCinemaTask),
    ("gift", "羁遇赠礼", NteGiftTask),
    ("store", "商店购买", NteStoreTask),
)

ROUTINE_NAMES = {key: name for key, name, _ in ROUTINE_STEPS}


def ordered_routine_keys(steps: list[str] | tuple[str, ...]) -> list[str]:
    """Return enabled steps in execution priority order."""
    selected = set(steps)
    return [key for key, _name, _task_class in ROUTINE_STEPS if key in selected]


class NteRoutineTask(NteDailyStep):
    key = "nte_daily"
    name = "异环每日"
    group = "每日任务"
    requires_ocr = False

    def _split_enabled(self):
        """启用的日常步骤里，区分今日已完成（跳过）与仍需执行的步骤。"""
        enabled = ordered_routine_keys(self.settings.routine_steps)
        try:
            from ...daily_progress import done_steps

            done = set(done_steps("nte"))
        except Exception:  # noqa: BLE001 - progress is optional
            done = set()
        pending = [key for key in enabled if key not in done]
        skipped = [key for key in enabled if key in done]
        return enabled, pending, skipped

    def run(self) -> None:
        enabled, pending, skipped = self._split_enabled()
        if enabled and not pending:
            if skipped:
                self.log_info(
                    "跳过今日已完成：" + "、".join(ROUTINE_NAMES[key] for key in skipped)
                )
            self.log_info("今日日常步骤均已完成，无需重复执行")
            self.step_results = []
            return
        super().run()

    def run_step(self) -> bool:
        enabled, pending, skipped = self._split_enabled()
        if not enabled:
            self.log_warning("config/nte.json 的 routine_steps 为空，跳过日常流程")
            return True
        if skipped:
            self.log_info("跳过今日已完成：" + "、".join(ROUTINE_NAMES[key] for key in skipped))
        if not pending:
            self.log_info("今日日常步骤均已完成，无需重复执行")
            return True

        self.log_info("日常任务顺序：" + "、".join(ROUTINE_NAMES[key] for key in pending))
        from ...results import task_result

        self.step_results = []
        results: dict[str, bool] = {}
        for key, name, task_class in ROUTINE_STEPS:
            if key not in pending:
                continue
            self.check_stop()
            started, clock = datetime.now(), time.monotonic()
            self.status(name)
            # A login/world failure must abort the whole routine instead of
            # spending another timeout on every remaining step.
            self.ensure_main()
            step = None
            reason = ""
            try:
                step_input = self.input
                if (
                    getattr(task_class, "requires_foreground", False)
                    and not getattr(self.input, "use_foreground", False)
                ):
                    try:
                        step_input = GameInput(
                            self.input.hwnd,
                            self.input.client_size,
                            use_foreground=True,
                        )
                    except Exception:
                        step_input = self.input
                step = task_class(
                    self.capture,
                    step_input,
                    ocr=self.recognizer,
                    templates=self.templates,
                    settings=self.settings,
                    on_log=self.on_log,
                    on_status=self.on_status,
                    on_frame=self.on_frame,
                    stop_check=self.stopped,
                    preview_interval=10,
                )
                ok = bool(step.run_step())
            except StopRequested:
                raise
            except Exception as exc:  # noqa: BLE001 - one step must not abort the routine
                ok = False
                reason = str(exc)
                self.log_warning(f"{name}失败：{exc}")
            self.step_results.extend(getattr(step, "step_results", ()))
            safe = ok or self.safe_to_continue()
            row = task_result(
                task_class.key, "success" if ok else "failed", reason or ("流程完成" if ok else "未确认完成"),
                started=started, seconds=time.monotonic() - clock, safe=None if ok else safe,
            )
            samples = getattr(step, "timings", None)
            if isinstance(samples, list) and samples:
                row["timings"] = list(samples)
            self.step_results.append(row)
            if not safe:
                self.step_results.extend(
                    task_result(cls.key, "blocked", "未确认返回大世界", attempts=0)
                    for other, _, cls in ROUTINE_STEPS if other in pending[pending.index(key)+1:]
                )
                raise RuntimeError(f"{name}未完成，未确认返回大世界")
            results[name] = ok
            self.log_info(f"{name}{'完成' if ok else '失败'}")

        self.ensure_main()
        success = sum(1 for value in results.values() if value)
        failed = len(results) - success
        self.log_info(f"日常结束：成功 {success} 项，失败 {failed} 项")
        if failed:
            failed_names = "、".join(
                name for name, ok in results.items() if not ok
            )
            self.status("失败")
            raise RuntimeError(f"{failed_names}未完成")
        return True
