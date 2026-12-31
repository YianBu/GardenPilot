"""白银之城（SP）· 任务包装，接入 GardenPilot 统一任务基类。"""

from __future__ import annotations

from datetime import datetime

from .. import weekly
from ..errors import StopRequested
from ..failure_policy import engine_step_rows
from ..tasks.base import PilotTask
from .runtime import run_sp_task
from .settings import load_settings


def _uncertain(info: dict) -> bool:
    if "待核验" in info:
        return bool(info["待核验"])
    text = str(info.get("结果") or "") + str(info.get("任务结果") or "")
    return any(word in text for word in ("待核验", "待验证", "结果不明", "未核验"))


class SpEngineTask(PilotTask):
    """Run one built-in 白银之城 task through the headless engine."""

    key = "sp_daily"
    name = "白银之城每日"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def safe_to_continue(self) -> bool:
        return getattr(self, "_safe", False)

    def run(self) -> None:
        settings = load_settings(strict=True)
        self.log_info(f"开始{self.name}")
        self.status("启动引擎")
        if self.key == "sp_coffee":
            self.status("咖啡工坊")
        elif self.key == "sp_daily":
            self.status("历练")
        else:
            self.status(self.name)
        started = datetime.now() if self.key == "sp_weekly_review" else None
        result = run_sp_task(
            self.key,
            settings,
            weekly_started=started,
            on_log=self.log_info,
            on_status=self.status,
            stop_requested=self.stopped,
        )
        self.timings = list(result.get("timings") or ())
        if self.stopped() or result.get("stopped"):
            self.status("已停止")
            raise StopRequested()
        info = result.get("info") or {}
        # 只锁定本项：本项留有旧的待核验记录，引擎没有发送任何输入，后续独立任务可以继续。
        self._safe = bool(info.get("已安全返回") or info.get("未执行") or info.get("只锁定本项"))
        self.step_results = (
            []
            if info.get("未执行")
            else engine_step_rows(self.key, self.name, "sp", info)
        )
        self.evidence = str(info.get("任务结果") or "")
        if info.get("另有待核验记录"):
            self.log_info("本轮另有未确认的操作：" + "、".join(info["历史锁定项目"]))
        if self.key == "sp_roam" and info.get("结果 · 足迹补满"):
            self.evidence += f" · 足迹补满 {info['结果 · 足迹补满']}"
        if self.key == "sp_coffee":
            self.evidence = f"剩余行程 {info.get('已核验剩余行程')}，不足单笔消耗"
        if self.key == "sp_weekly_review":
            progress = str(info.get("重案回顾进度") or "").strip()
            if progress:
                self.evidence = progress
            # 本周完成 = 详情页读到 0/3，或本次核验领取满 3 场（引擎给出的 重案回顾本周完成）。
            # 精力不足等提前结束不算完成，不写标记；周一 05:00 换周后标记自动失效。
            if started and weekly.week_key(started) != weekly.week_key(datetime.now()):
                notice = "执行期间已换周，本次结果仅归入启动周。下次进入详情页复核新周次数。"
                self.log_info(notice)
                self.evidence = f"{self.evidence} · {notice}"
            if (result.get("ok") and not info.get("未执行") and not _uncertain(info)
                    and info.get("重案回顾本周完成") == "是"):
                marker = weekly.mark_weekly_done(
                    self.key, started, evidence=self.evidence or "重案回顾本周已完成",
                )
                if marker is None:
                    self.failure_state = "uncertain"
                    message = "重案回顾游戏内已完成，但本地完成记录写入失败。请核对游戏内次数，勿重复挑战。"
                    self.status(message)
                    raise RuntimeError(message)
        self.failure_state = "uncertain" if _uncertain(info) else "failed"
        if not result.get("ok"):
            message = str(result.get("error") or "任务未完成")
            self.status("失败：" + message[:60])
            raise RuntimeError(f"{self.name}未完成：{message}")
        if self.step_results and all(row["outcome"] == "empty" for row in self.step_results):
            self.result_state = "empty"
            self.evidence = "；".join(row["evidence"] for row in self.step_results).removesuffix("，已回到主菜单，继续下一项")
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


class SpReputationTask(SpEngineTask):
    key = "sp_reputation"
    name = "声望奖励"
    group = "每日任务"


class SpAchievementTask(SpEngineTask):
    key = "sp_achievement"
    name = "成就奖励"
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


class SpHotelTask(SpEngineTask):
    key = "sp_hotel"
    name = "白银之城-旅馆"
    group = "周常任务"

    def run(self) -> None:
        settings = load_settings(strict=True)
        self.log_info(f"开始{self.name}")
        self.status(self.name)
        result = run_sp_task(
            self.key,
            settings,
            on_log=self.log_info,
            on_status=self.status,
            stop_requested=self.stopped,
        )
        self.timings = list(result.get("timings") or ())
        if self.stopped() or result.get("stopped"):
            self.status("已停止")
            raise StopRequested()
        info = result.get("info") or {}
        # 只锁定本项：本项留有旧的待核验记录，引擎没有发送任何输入，后续独立任务可以继续。
        self._safe = bool(info.get("已安全返回") or info.get("未执行") or info.get("只锁定本项"))
        self.step_results = (
            []
            if info.get("未执行")
            else engine_step_rows(self.key, self.name, "sp", info)
        )
        self.evidence = str(info.get("任务结果") or "")
        if _uncertain(info):
            self.failure_state = "uncertain"
        ok = bool(result.get("ok"))
        error = str(result.get("error") or "任务未完成")
        if ok and info.get("旅馆跳过"):
            self.result_state = "empty"
            self.status("已跳过：" + str(info["旅馆跳过"]))
            return
        # 旅馆达标日（周常）或保留进度兜底退回大世界后：当天补跑选定/常规的普通历练。
        if str(info.get("旅馆需补跑历练") or "否") == "是" and not self.stopped():
            train_ok, train_error, train_safe = self._run_follow_up_training(settings, info)
            if self.stopped():
                self.status("已停止")
                raise StopRequested()
            if not train_ok:
                ok = False
                self._safe = bool(self._safe and train_safe)
                error = train_error if bool(result.get("ok")) else f"{error}；{train_error}"
        if not ok:
            self.status("失败：" + error[:60])
            raise RuntimeError(f"{self.name}未完成：{error}")
        self.status("已完成")
        self.log_info(f"{self.name}结束")

    def _run_follow_up_training(self, settings, info) -> tuple[bool, str, bool]:
        """补跑今日普通历练；返回 (是否成功, 失败说明, 是否确认可继续)。"""
        minimum = info.get("补跑历练最低精力")
        if isinstance(minimum, bool) or not isinstance(minimum, (int, float)):
            minimum = 0
        minimum = max(0, int(minimum))
        note = (
            f"周常已达标，补跑今日普通历练（入场下限 {minimum} 精力，剩 0~{minimum - 1} 精力时跳过）"
            if minimum else "旅馆已保留进度并退回大世界，今日改跑普通历练"
        )
        self.log_info(note)
        self.status("补跑历练")
        daily = run_sp_task(
            "sp_daily",
            settings,
            on_log=self.log_info,
            on_status=self.status,
            stop_requested=self.stopped,
            min_entry_energy=minimum,
        )
        self.timings.extend(daily.get("timings") or ())
        if self.stopped() or daily.get("stopped"):
            return False, "补跑历练已停止", False
        dinfo = daily.get("info") or {}
        if dinfo.get("未执行"):
            reason = str(daily.get("error") or dinfo.get("任务结果") or "未执行")
            return False, "补跑历练未执行：" + reason, True
        self.step_results.extend(engine_step_rows("sp_daily", "补跑历练", "sp", dinfo))
        headline = str(dinfo.get("任务结果") or dinfo.get("结论") or dinfo.get("结果") or "")
        if headline:
            self.evidence = (self.evidence + "｜补跑历练：" + headline) if self.evidence else "补跑历练：" + headline
        if not daily.get("ok"):
            derr = str(daily.get("error") or headline or "补跑历练未完成")
            return False, "补跑历练：" + derr, bool(dinfo.get("已安全返回") or dinfo.get("只锁定本项"))
        return True, "", True


class SpWeeklyReviewTask(SpEngineTask):
    key = "sp_weekly_review"
    name = "白银之城-重案回顾（每周）"
    group = "每日任务"
