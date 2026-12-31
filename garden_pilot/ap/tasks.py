"""蓝色星原（AP）· 任务包装，接入 GardenPilot 统一任务基类。"""

from __future__ import annotations

from ..errors import StopRequested
from ..failure_policy import engine_step_rows
from ..tasks.base import PilotTask
from .runtime import run_ap_task
from .settings import ApSettings, load_settings


class ApEngineTask(PilotTask):
    """Run one built-in 蓝色星原 task through the headless engine."""

    key = "ap_daily"
    name = "蓝色星原每日"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def safe_to_continue(self) -> bool:
        if getattr(self, "_no_input", False):
            return True
        from .launcher import MAIN_TEMPLATE, MAIN_THRESHOLD, _template_score

        for _ in range(2):
            self.sleep(0.35)
            if not self.refresh() or _template_score(self.frame, MAIN_TEMPLATE) < MAIN_THRESHOLD:
                return False
        return True

    def _on_engine_log(self, message: str) -> None:
        self.log_info(message)
        self._handle_status(message)

    def _handle_status(self, message: str) -> None:
        if message.startswith("开始任务: "):
            step = message[len("开始任务: ") :].strip()
            if step:
                self.status(step)
        elif "以下任务未完成或失败" in message:
            self.status("失败：" + message[:80])
        elif message.startswith("日常完成"):
            self.status("已完成")

    def run(self) -> None:
        settings = load_settings(strict=True)
        self.log_info(f"开始{self.name}")
        self.status("启动引擎")
        if self.key != "ap_daily":
            # 附加任务以自身名称作为步骤状态，运行台据此推进执行流程。
            self.status(self.name)
        result = run_ap_task(
            self.key,
            settings,
            on_log=self._on_engine_log,
            on_status=self.status,
            stop_requested=self.stopped,
        )
        self.timings = list(result.get("timings") or ())
        if self.stopped() or result.get("stopped"):
            self.status("已停止")
            raise StopRequested()
        info = result.get("info") or {}
        self._no_input = bool(info.get("未执行"))
        self.step_results = (
            []
            if self._no_input
            else engine_step_rows(self.key, self.name, "ap", info)
        )
        self.evidence = result.get("evidence", "")
        if self.evidence:
            self.log_info(self.evidence)
        if not result.get("ok"):
            message = str(result.get("error") or "任务未完成")
            self.status("失败：" + message[:60])
            raise RuntimeError(f"{self.name}未完成：{message}")
        self.status("已完成")
        self.log_info(f"{self.name}结束")

    def settings(self) -> ApSettings:
        return load_settings()


class ApDailyTask(ApEngineTask):
    key = "ap_daily"
    name = "蓝色星原每日"
    group = "每日任务"


class ApHomeDailyTask(ApEngineTask):
    key = "ap_home_daily"
    name = "家园每日"
    group = "每日任务"


class ApCommissionDailyTask(ApEngineTask):
    key = "ap_commission_daily"
    name = "委托每日"
    group = "每日任务"


class ApClaimDailyTask(ApEngineTask):
    key = "ap_claim_daily"
    name = "每日收菜"
    group = "每日任务"


class ApHomeProductionTask(ApEngineTask):
    key = "ap_home_production"
    name = "制作出售"
    group = "每日任务"


class ApShinyTreasureTask(ApEngineTask):
    key = "ap_shiny_treasure"
    name = "闪亮奇珍"
    group = "每日任务"


class ApWeeklyWangeTask(ApEngineTask):
    key = "ap_weekly_wange"
    name = "蓝色星原-往厄残影"
    group = "周常任务"


class ApWeeklyCrisisTask(ApEngineTask):
    key = "ap_weekly_crisis"
    name = "蓝色星原-危机讨伐"
    group = "周常任务"
