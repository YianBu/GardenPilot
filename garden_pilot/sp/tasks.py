"""白银之城（SP）· 任务包装，接入 GardenPilot 统一任务基类。"""

from __future__ import annotations

from ..errors import StopRequested
from ..failure_policy import engine_step_rows
from ..tasks.base import PilotTask
from .runtime import run_sp_task
from .settings import load_settings


class SpEngineTask(PilotTask):
    """Run one vendored 白银之城 task through the headless engine."""

    key = "sp_daily"
    name = "白银之城每日"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def safe_to_continue(self) -> bool:
        return getattr(self, "_safe", False)

    def run(self) -> None:
        settings = load_settings()
        self.log_info(f"开始{self.name}")
        self.status("启动引擎")
        if self.key == "sp_coffee":
            self.status("咖啡工坊")
        elif self.key != "sp_daily":
            # 附加任务以自身名称作为步骤状态，运行台据此推进执行流程。
            self.status(self.name)
        result = run_sp_task(
            self.key,
            settings,
            on_log=self.log_info,
            on_status=self.status,
            stop_requested=self.stopped,
        )
        if self.stopped() or result.get("stopped"):
            self.status("已停止")
            raise StopRequested()
        info = result.get("info") or {}
        self._safe = bool(info.get("已安全返回") or info.get("未执行"))
        self.step_results = (
            []
            if info.get("未执行")
            else engine_step_rows(self.key, self.name, "sp", info)
        )
        self.evidence = str(info.get("任务结果") or "")
        if self.key == "sp_coffee":
            self.evidence = f"剩余行程 {info.get('已核验剩余行程')}，不足 20"
        if info.get("待核验") or self.key == "sp_coffee":
            self.failure_state = "uncertain"
        if not result.get("ok"):
            message = str(result.get("error") or "任务未完成")
            self.status("失败：" + message[:60])
            raise RuntimeError(f"{self.name}未完成：{message}")
        self.status("已完成")
        self.log_info(f"{self.name}结束")


class SpDailyTask(SpEngineTask):
    key = "sp_daily"
    name = "白银之城每日"
    group = "每日任务"


class SpEstateTask(SpEngineTask):
    key = "sp_estate"
    name = "城市地产"
    group = "每日任务"


class SpMailTask(SpEngineTask):
    key = "sp_mail"
    name = "邮件"
    group = "每日任务"


class SpTrainingTask(SpEngineTask):
    key = "sp_training"
    name = "历练"
    group = "每日任务"


class SpRoamTask(SpEngineTask):
    key = "sp_roam"
    name = "城中漫游/足迹"
    group = "每日任务"


class SpDetectiveTask(SpEngineTask):
    key = "sp_detective"
    name = "侦探行令"
    group = "每日任务"


class SpCoffeeTask(SpEngineTask):
    key = "sp_coffee"
    name = "白银之城-咖啡工坊"
    group = "周常任务"
