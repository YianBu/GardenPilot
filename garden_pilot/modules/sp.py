"""白银之城（SP）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import SP
from ..task_spec import TaskSpec
from ..test_spec import TestSpec
from .base import BaseGameModule, RunContext


# 白银之城每日入口展开后的子任务 keys：显示时归并到「白银之城每日」名下。
# 重案回顾（每周最多 3 次）是每日主任务第一步；咖啡工坊在周一随每日入口执行（weekly_day=0）。
SP_DAILY_KEYS: frozenset[str] = frozenset(
    {
        "sp_daily",
        "sp_estate",
        "sp_mail",
        "sp_training",
        "sp_roam",
        "sp_detective",
        "sp_reputation",
        "sp_achievement",
        "sp_coffee",
        "sp_hotel",
        "sp_weekly_review",
    }
)
SP_WEEKLY_KEYS: frozenset[str] = frozenset({"sp_coffee", "sp_hotel"})


SP_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="sp_daily",
        name="白银之城每日",
        description=(
            "一键日常：每日主任务先跑重案回顾（每周最多 3 次，本周做完即跳过），"
            "再跑培养目标 / 所选分类副本，最后按勾选依次执行"
            "城市地产、邮件、城中漫游/足迹与侦探行令附加任务；不保存执行报告。"
        ),
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpDailyTask",
    ),
    TaskSpec(
        key="sp_estate",
        name="城市地产",
        description="进入城中动向 → 地产，核验里程碑与收益后领取普通收益。",
        badge="地产",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpEstateTask",
    ),
    TaskSpec(
        key="sp_mail",
        name="邮件",
        description="打开邮件，只在底部「领取全部」按钮核验通过后领取一次。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpMailTask",
    ),
    TaskSpec(
        key="sp_training",
        name="历练",
        description=(
            "每日主任务（体力刷本）：按培养目标列表优先选副本（重案回顾行优先），"
            "没有时回退到所选分类与副本；自动战斗，按实时精力自动选择倍率并消耗领奖；"
            "不使用稳定剂。"
        ),
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpTrainingTask",
    ),
    TaskSpec(
        key="sp_roam",
        name="城中漫游/足迹",
        description="读取城中漫游任务行与足迹档位，领取已完成项目与对应足迹礼盒。",
        badge="闲趣",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpRoamTask",
    ),
    TaskSpec(
        key="sp_detective",
        name="侦探行令",
        description="进入侦探行令 → 纪事 → 行录，按核验条件一键收取。",
        badge="活动",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpDetectiveTask",
    ),
    TaskSpec(
        key="sp_reputation",
        name="声望奖励",
        description="主菜单 → 履迹：按等级逐档领取可领的免费声望奖励（每日免费奖励，可关闭）。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpReputationTask",
    ),
    TaskSpec(
        key="sp_achievement",
        name="成就奖励",
        description="主菜单第二页 → 成就总览：点「全部领取」领取免费成就奖励（每日免费奖励，可关闭）。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        factory="garden_pilot.sp.tasks:SpAchievementTask",
    ),
    TaskSpec(
        key="sp_coffee",
        name="白银之城-咖啡工坊",
        description=(
            "周一起随每日检查，从咖啡机、营业列表或制作中启动，"
            "按订单选料、布粉与打发，按当前关实际标价自动领取直至剩余行程不足单笔消耗。"
        ),
        badge="周常",
        group="周常任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        weekly=True,
        weekly_day=0,
        factory="garden_pilot.sp.tasks:SpCoffeeTask",
    ),
    TaskSpec(
        key="sp_hotel",
        name="白银之城-旅馆",
        description=(
            "希尔伯特旅馆（周常）：按所选层级、难度与选牌策略刷取，退房结算后退出；"
            "住宿激励宝箱按实时精力自动选倍率（≥120 双倍 120、60~119 单倍 60、<60 放弃）。"
            "「旅馆模式」可选关闭（手动运行）/ 周常（达标前替代每日历练）/ 周常+日常（达标后每天继续跑旅馆）。"
        ),
        badge="周常",
        group="周常任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        weekly=True,
        weekly_day=None,
        factory="garden_pilot.sp.tasks:SpHotelTask",
    ),
    TaskSpec(
        key="sp_weekly_review",
        name="白银之城-重案回顾（每周）",
        description=(
            "重案回顾（每日主任务第一步，每周最多 3 次、每次 60 精力，两个周本共用次数）："
            "勾了培养目标且其列表里有重案回顾行时优先打该行副本，否则打所选副本；"
            "阶段固定最高已解锁；3 次结算（或读到 0/3）后本周标记完成，之后每日跳过。"
        ),
        badge="周常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="sp",
        weekly=True,
        weekly_day=None,
        factory="garden_pilot.sp.tasks:SpWeeklyReviewTask",
    ),
)


SP_TEST_SPECS: tuple[TestSpec, ...] = (
    TestSpec(
        key="sp_training_preview",
        game="sp",
        name="历练 · 入场核对（不消耗精力）",
        description=(
            "启动/进入游戏并导航到所选副本的入场页，核对授权、入场前精力与最高已解锁难度后返回；"
            "不进入战斗、不领奖、不消耗精力。"
        ),
        resource="不消耗精力",
        task_key="sp_training",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「停在入场前（未消耗精力）」，精力与测试前一致",
        order=10,
    ),
    TestSpec(
        key="sp_coffee_preview",
        game="sp",
        name="咖啡工坊 · 不领奖流程（不消耗行程）",
        description="按日常营业流程走一圈到结算页：领取次数为 0，停在结算页不领奖，不扣空闲行程、不续关。",
        resource="不消耗行程",
        task_key="sp_coffee",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「到达结算页，未领取」，行程与测试前一致",
        order=20,
    ),
    TestSpec(
        key="sp_estate",
        game="sp",
        name="城市地产 · 单项运行",
        description="只跑城市地产：城中动向 → 地产，核对里程碑/收益并领取，不跑历练与其他附加任务。",
        resource="常规 · 不消耗体力",
        task_key="sp_estate",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「结果 · 城市地产」与返回状态",
        order=30,
    ),
    TestSpec(
        key="sp_mail",
        game="sp",
        name="邮件 · 单项运行",
        description="只跑邮件：在底部「领取全部」核验通过后领取一次，不跑历练与其他附加任务。",
        resource="常规 · 不消耗体力",
        task_key="sp_mail",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「结果 · 邮件」与返回状态",
        order=40,
    ),
    TestSpec(
        key="sp_roam",
        game="sp",
        name="城中漫游/足迹 · 单项运行",
        description="只跑城中漫游与足迹：读取任务行与档位并领取已完成项，不跑历练与其他附加任务。",
        resource="常规 · 不消耗体力",
        task_key="sp_roam",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「结果 · 城中漫游/足迹」与返回状态",
        order=50,
    ),
    TestSpec(
        key="sp_detective",
        game="sp",
        name="侦探行令 · 单项运行",
        description="只跑侦探行令（纪事 → 行录，按核验条件一键收取），不跑历练与其他附加任务。",
        resource="常规 · 不消耗体力",
        task_key="sp_detective",
        runner="garden_pilot.test_center:run_sp_vendor_test",
        expect="日志出现「结果 · 侦探行令」与返回状态",
        order=60,
    ),
)


class SpModule(BaseGameModule):
    key = "sp"
    profile = SP
    plan_lane = "client"
    keeps_window_size = True
    launchable_without_window = True
    selftest_path = "garden_pilot.sp.selftest"

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return SP_TASKS

    def test_specs(self) -> tuple[TestSpec, ...]:
        return SP_TEST_SPECS

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return (
            (
                "sp_daily",
                "白银之城每日",
                "白银之城每日：先跑重案回顾（每周最多 3 次，本周打完即跳过），再按培养目标或所选分类副本刷本，之后按勾选执行城市地产、邮件、城中漫游/足迹、侦探行令附加任务。",
            ),
        )

    def validate_run_settings(self) -> None:
        from ..sp.settings import load_settings

        load_settings(create_missing=False, strict=True)

    def daily_entry(self) -> str:
        return "sp_daily"

    def hoists_daily_label(self) -> bool:
        return True

    def daily_group_keys(self) -> frozenset[str]:
        return SP_DAILY_KEYS

    daily_alias = "sp_training"

    def daily_actions(self) -> list[str]:
        from ..sp.settings import daily_actions, load_settings

        return daily_actions(load_settings(create_missing=False, strict=True))

    def daily_expansion(self, key: str) -> list[str]:
        if key != self.daily_entry():
            return []
        return [action for action in self.daily_actions() if action != key]

    def build_task(self, key: str, ctx: RunContext):
        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown sp task: {key}")
        return task_class(
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
            stop_check=ctx.stop_check,
        )

    def close_note(self) -> str:
        return "和启动器"

    def close_session(self, on_log) -> bool:
        from ..session import close_game_session

        return close_game_session(self.key, on_log)

    def prepare_child_launch(self, on_log, cancelled) -> None:
        from ..sp.launcher import close_host_launcher

        close_host_launcher(on_log, cancelled)

    def launch_executor(self, window, keys):
        """白银之城窗口缺失时：后台线程通过官方启动器启动游戏。"""
        from ..sp.runtime import SpLaunchExecutor

        return SpLaunchExecutor(window, keys)

    def build_page(self, window):
        from ..sp.ui import SpPage

        page = SpPage()
        page.run_requested.connect(window.start)
        page.stop_requested.connect(window.stop)
        page.snapshot_requested.connect(window.snapshot)
        return page

    def board_for_keys(self, page, keys):
        panels = getattr(page, "panels", None)
        if not panels:
            return self.primary_board(page)
        if any(key not in SP_WEEKLY_KEYS for key in keys) or not keys:
            return panels[0]  # 每日任务页（含主任务与附加任务）
        if len(panels) > 1:
            return panels[1]  # 周常任务页
        return panels[0]

    def start_hotkey(self, window, page) -> None:
        window._hotkey_start_board(window._current_board())

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult
        from ..sp.assets import ASSETS_DIR, VENDOR_ENGINE_DIR, sp_assets_ready

        if sp_assets_ready():
            count = sum(1 for _ in (ASSETS_DIR / "templates").glob("*.png"))
            return [
                CheckResult(
                    "白银之城引擎",
                    "ok",
                    f"{VENDOR_ENGINE_DIR} · 模板 {count} 张",
                )
            ]
        return [
            CheckResult(
                "白银之城引擎",
                "warn",
                f"未找到白银之城内置引擎或素材目录 {ASSETS_DIR}",
            )
        ]

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return (("sp/vendor", "garden_pilot/sp/vendor"),)
