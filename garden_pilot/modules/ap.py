"""蓝色星原（AP）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import AP
from ..task_spec import TaskSpec
from ..test_spec import TestSpec
from .base import BaseGameModule, RunContext


# 蓝色星原每日入口展开后的子任务 keys：显示时归并到「蓝色星原每日」名下。
AP_DAILY_KEYS: frozenset[str] = frozenset(
    {
        "ap_daily",
        "ap_home_daily",
        "ap_commission_daily",
        "ap_claim_daily",
        "ap_home_order",
    }
)


AP_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="ap_daily",
        name="蓝色星原每日",
        description=(
            "一键日常：先执行委托每日，完成后按勾选依次执行家园每日、每日收菜与一键家园订单附加任务。"
        ),
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApDailyTask",
    ),
    TaskSpec(
        key="ap_home_daily",
        name="家园每日",
        description=(
            "收取家园产出；可在「家园」页开启自动买种子、自动添加种子与闪亮奇珍。"
        ),
        badge="家园",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApHomeDailyTask",
    ),
    TaskSpec(
        key="ap_commission_daily",
        name="委托每日",
        description="按体力可支付的最高倍率领取，最多 3 倍，体力不够再领一次时停止；可勾选使用游戏内自动战斗。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApCommissionDailyTask",
    ),
    TaskSpec(
        key="ap_claim_daily",
        name="每日收菜",
        description="领取邮件、每日惊喜盒子、日常/周常活跃与大月卡奖励。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApClaimDailyTask",
    ),
    TaskSpec(
        key="ap_home_order",
        name="一键家园订单",
        description=(
            "提交可交付的家园订单，缺少的物品加入家园终端；可在「家园」页配置自动制作与元素石炉转换。"
        ),
        badge="家园",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApHomeOrderTask",
    ),
)


AP_TEST_SPECS: tuple[TestSpec, ...] = (
    TestSpec(
        key="ap_commission_preview",
        game="ap",
        name="委托每日 · 入场核对（不消耗体力）",
        description=(
            "启动/进入游戏并打开委托页，核对目标关卡、当前体力、单次消耗与单人挑战按钮后返回主界面；"
            "不进入战斗、不领取、不消耗体力。"
        ),
        resource="不消耗体力",
        task_key="ap_commission_daily",
        runner="garden_pilot.test_center:run_ap_vendor_test",
        expect="日志出现「停在开战前（未消耗体力）」，体力与测试前一致",
        order=10,
    ),
    TestSpec(
        key="ap_home_order_preview",
        game="ap",
        name="一键家园订单 · 扫描核对（不提交）",
        description="进入家园订单板逐行只读扫描卡片与按钮文字并汇报可提交数量；不提交、不刷新、不安排制作。",
        resource="不提交订单 · 不耗材料",
        task_key="ap_home_order",
        runner="garden_pilot.test_center:run_ap_vendor_test",
        expect="日志出现「只读扫描，未提交、未刷新」",
        order=20,
    ),
    TestSpec(
        key="ap_claim_daily",
        game="ap",
        name="每日收菜 · 单项运行",
        description="只跑每日收菜（邮件、惊喜盒子、活跃与大月卡奖励），不跑委托每日、家园与订单。",
        resource="常规 · 不消耗体力",
        task_key="ap_claim_daily",
        runner="garden_pilot.test_center:run_ap_vendor_test",
        expect="日志出现「每日收菜结束」",
        order=30,
    ),
)


class ApModule(BaseGameModule):
    key = "ap"
    profile = AP
    plan_lane = "client"
    keeps_window_size = True
    launchable_without_window = True
    launch_checks_existing_window = True
    selftest_path = "garden_pilot.ap.selftest"

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return AP_TASKS

    def test_specs(self) -> tuple[TestSpec, ...]:
        return AP_TEST_SPECS

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return (
            (
                "ap_daily",
                "蓝色星原每日",
                "蓝色星原每日：一键日常委托每日，之后按勾选执行家园每日、每日收菜、一键家园订单附加任务。",
            ),
        )

    def validate_run_settings(self) -> None:
        from ..ap.settings import load_settings

        load_settings(create_missing=False, strict=True)

    def daily_entry(self) -> str:
        return "ap_daily"

    def hoists_daily_label(self) -> bool:
        return True

    def daily_group_keys(self) -> frozenset[str]:
        return AP_DAILY_KEYS

    daily_alias = "ap_commission_daily"

    def daily_actions(self) -> list[str]:
        from ..ap.settings import daily_actions, load_settings

        settings = load_settings(create_missing=False, strict=True)
        selected = list(settings.extra_tasks)
        selected.extend(settings.daily_tasks)
        return daily_actions(selected)

    def daily_expansion(self, key: str) -> list[str]:
        if key != self.daily_entry():
            return []
        return [action for action in self.daily_actions() if action != key]

    def build_task(self, key: str, ctx: RunContext):
        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown ap task: {key}")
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

    def launch_executor(self, window, keys):
        """蓝色星原窗口缺失时：后台线程启动游戏本体并点击「开始旅程」进入主界面。"""
        from ..ap.runtime import ApLaunchExecutor
        from ..ui_common import is_admin

        return ApLaunchExecutor(window, keys, admin=is_admin())

    def build_page(self, window):
        from ..ap.ui import ApPage

        page = ApPage()
        page.run_requested.connect(window.start)
        page.stop_requested.connect(window.stop)
        page.snapshot_requested.connect(window.snapshot)
        return page

    def board_for_keys(self, page, keys):
        panels = getattr(page, "panels", None)
        if not panels:
            return self.primary_board(page)
        if "ap_daily" in keys:
            return panels[0]
        if "ap_home_daily" in keys or "ap_home_order" in keys:
            return panels[2] if len(panels) > 2 else panels[0]
        return panels[0]

    def start_hotkey(self, window, page) -> None:
        window._hotkey_start_board(window._current_board())

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult
        from ..ap.assets import ASSETS_DIR, VENDOR_ENGINE_DIR, ap_assets_ready

        if ap_assets_ready():
            count = sum(1 for _ in (ASSETS_DIR / "templates").glob("*.png"))
            return [
                CheckResult(
                    "蓝色星原引擎",
                    "ok",
                    f"{VENDOR_ENGINE_DIR} · 模板 {count} 张",
                )
            ]
        return [
            CheckResult(
                "蓝色星原引擎",
                "warn",
                f"未找到蓝色星原内置引擎或素材目录 {ASSETS_DIR}",
            )
        ]

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return (("ap/vendor", "garden_pilot/ap/vendor"),)
