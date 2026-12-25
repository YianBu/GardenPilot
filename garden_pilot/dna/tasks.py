"""二重螺旋（DNA）· 任务包装，接入统一任务基类。"""

from __future__ import annotations

from ..errors import StopRequested
from ..tasks.base import PilotTask
from .engine_runner import run_dna_task

_CLOSE_ON_FINISH = False


def set_close_on_finish(value: bool) -> None:
    global _CLOSE_ON_FINISH
    _CLOSE_ON_FINISH = bool(value)


class DnaEngineTask(PilotTask):
    task_key = ""
    requires_ocr = False
    requires_foreground = False

    def run(self) -> None:
        self.log_info(f"开始{self.name}")
        self.step_results = []
        self.failure_state = "uncertain"
        ok = run_dna_task(
            self.task_key,
            on_log=self.log_info,
            on_status=self.status,
            on_frame=self.on_frame,
            stop_check=self.stopped,
            close_on_finish=_CLOSE_ON_FINISH,
            results=self.step_results,
        )
        if self.stopped():
            raise StopRequested()
        if not ok:
            raise RuntimeError(f"{self.name}未完成，请查看上方日志")
        if self.key == "dna_mijin":
            self.evidence = self.step_results.pop()["evidence"]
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


