"""二重螺旋（DNA）· 任务包装，接入统一任务基类。"""

from __future__ import annotations

from ..errors import StopRequested
from ..tasks.base import PilotTask
from .engine_runner import run_dna_task


class DnaEngineTask(PilotTask):
    task_key = ""
    scheduled = False
    requires_ocr = False
    requires_foreground = False

    def run(self) -> None:
        from .settings import load_settings

        if self.task_key == "dna_daily":
            load_settings(strict=True)
        self.log_info(f"开始{self.name}")
        self.step_results = []
        self.failure_state = "uncertain"
        skip_steps: list[str] = []
        if self.task_key == "dna_daily":
            try:
                from ..daily_progress import done_steps

                done = done_steps("dna")
                skip_steps = [
                    key for key in ("battle", "claim", "bard", "guild", "mijin")
                    if key in done
                ]
            except Exception:  # noqa: BLE001 - progress is optional
                skip_steps = []
        last_notice = ""

        def engine_log(message):
            nonlocal last_notice
            last_notice = str(message)
            self.log_info(message)

        ok = run_dna_task(
            self.task_key,
            on_log=engine_log,
            on_status=self.status,
            on_frame=self.on_frame,
            stop_check=self.stopped,
            close_on_finish=bool(self.scheduled),
            results=self.step_results,
            skip_steps=skip_steps,
        )
        if self.stopped():
            raise StopRequested()
        if not ok:
            if not any(row.get("outcome") == "uncertain" for row in self.step_results):
                self.failure_state = "failed"
            raise RuntimeError(last_notice or f"{self.name}未收到结束回执")
        if self.key == "dna_mijin":
            row = self.step_results.pop()
            self.timings = row.get("timings", [])
            self.evidence = row["evidence"]
        self.log_info(f"{self.name}结束")


class DnaMijinTask(DnaEngineTask):
    task_key = "dna_mijin"
    key = "dna_mijin"
    name = "二重螺旋-迷津"
    group = "周常任务"


class DnaDailyTask(DnaEngineTask):
    task_key = "dna_daily"
    key = "dna_daily"
    name = "二重螺旋每日"
    group = "每日任务"


