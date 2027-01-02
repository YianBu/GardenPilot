"""蓝色星原（AP）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import AP
from ..task_spec import TaskSpec
from ..test_spec import TestSpec
from .base import BaseGameModule, RunContext


# 蓝色星原每日入口展开后的子任务 keys：显示时归并到「蓝色星原每日」名下。
# 往厄残影是每日目标（参照异环异象巡礼，每周开始日起优先执行），危机讨伐是排在最后的附加任务。
AP_DAILY_KEYS: frozenset[str] = frozenset(
    {
        "ap_daily",
        "ap_home_daily",
        "ap_commission_daily",
        "ap_claim_daily",
        "ap_home_production",
        "ap_weekly_wange",
        "ap_weekly_crisis",
    }
)

# 家园大模块页对应的任务：运行时切到「家园」页显示日志。
AP_HOME_KEYS: frozenset[str] = frozenset(
    {
        "ap_home_daily",
        "ap_home_production",
        "ap_shiny_treasure",
    }
)

# 周常任务页的两个任务：详细配置在「周常任务」页，每日页只提供同名勾选项随每日流程执行。
AP_WEEKLY_KEYS: frozenset[str] = frozenset(
    {
        "ap_weekly_wange",
        "ap_weekly_crisis",
    }
)


AP_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="ap_daily",
        name="蓝色星原每日",
        description=(
            "一键日常：从每周开始日起优先执行往厄残影，再执行委托每日；完成后按勾选依次执行"
            "家园每日、每日收菜、制作出售与排在最后的危机讨伐附加任务。"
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
            "先收取家园产出，再按「家园」页设置买种子、调整耕作小屋、提交家园订单并登记制作与出售清单。"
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
        description="按体力可支付的最高倍率领取，最多 3 倍，体力不够再领一次时停止；默认脚本战斗、通关后交给游戏内自动战斗领奖（设置里可勾选游戏内自动战斗全程托管）。",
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
        key="ap_home_production",
        name="制作出售",
        description=(
            "只做不领：按家园每日的制作清单安排开工，不等新批次完工；成品留到下次家园每日收菜时顺带领取。"
            "结束时按出售清单出售可卖库存（仅涨价时出售按当期行情），并处理已完工的待售。"
        ),
        badge="家园",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApHomeProductionTask",
    ),
    TaskSpec(
        key="ap_shiny_treasure",
        name="闪亮奇珍",
        description="按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩。",
        badge="家园",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        factory="garden_pilot.ap.tasks:ApShinyTreasureTask",
    ),
    TaskSpec(
        key="ap_weekly_wange",
        name="蓝色星原-往厄残影",
        description=(
            "周常任务页配置（副本、I～VI 难度、每周开始日、自动战斗等），每日页可勾选「往厄残影」随每日流程优先执行"
            "（参照异环异象巡礼）：委托 → 地区委托 → 往厄残影，按本周剩余次数消耗体力挑战（每次领取固定 40 体力，无多倍）；"
            "先在委托页卡片读本周剩余次数，剩余 0 次直接跳过。与委托每日互不影响；只在每周开始日到周日运行，本周更早的日期自动跳过。"
        ),
        badge="周常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        weekly=True,
        weekly_day=None,
        factory="garden_pilot.ap.tasks:ApWeeklyWangeTask",
    ),
    TaskSpec(
        key="ap_weekly_crisis",
        name="蓝色星原-危机讨伐",
        description=(
            "周常任务页配置（常驻目标、两个异辉晶钥石限时本、自动战斗等），每日页可勾选「危机讨伐」作为附加任务排在最后执行："
            "进入委托 → 星协集会 → 危机讨伐，直接读取右上角的异辉晶钥石与晶钥石数量；"
            "晶钥石 ≥3 时对常驻目标以 3 倍领取并重复，异辉晶钥石限时本按配置各打一次（3 倍与 2 倍）。"
        ),
        badge="周常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="ap",
        weekly=True,
        weekly_day=None,
        factory="garden_pilot.ap.tasks:ApWeeklyCrisisTask",
    ),
)


# 测试页单项：一次性把往厄残影三个副本的难度逐档解锁到 VI（每场打完选不领取结算）。
AP_TEST_SPECS: tuple[TestSpec, ...] = (
    TestSpec(
        key="ap_weekly_wange_unlock",
        game="ap",
        name="往厄残影 · 解锁难度（不领取结算）",
        description=(
            "一次性：依次对暗焰兽 / 双翼之舞 / 灾陨者，从各副本当前锁定档位的上一档开打；"
            "每场打完在奖励领取界面选「不领取结算」并返回，再选更高一档，直到三个副本都解锁并选中 VI。"
            "已全部解锁的副本直接选到 VI。"
        ),
        resource="不消耗体力",
        task_key="ap_weekly_wange_unlock",
        runner="garden_pilot.test_center:run_ap_engine_test",
        expect="日志出现「测试模式（解锁难度）」结算，三个副本均已到达 VI 且体力/本周剩余次数未减少",
        order=10,
    ),
)


class ApModule(BaseGameModule):
    key = "ap"
    profile = AP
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
                "蓝色星原每日：从每周开始日起优先执行往厄残影，再执行委托每日，之后按勾选执行家园每日、每日收菜、制作出售与排在最后的危机讨伐附加任务。",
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
        if settings.weekly_wange_in_daily:
            selected.append("ap_weekly_wange")
        if settings.weekly_crisis_in_daily:
            selected.append("ap_weekly_crisis")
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
        # 每日流程展开（委托 / 收菜，或往厄残影与家园等附加任务一起）时显示每日页；
        # 单独运行周常任务时显示周常任务页，单独运行家园模块时显示家园页。
        if any(key in keys for key in ("ap_daily", "ap_claim_daily")):
            return panels[0]
        weekly = any(key in keys for key in AP_WEEKLY_KEYS)
        home = any(key in keys for key in AP_HOME_KEYS)
        if weekly and home:
            return panels[0]
        if weekly:
            return panels[1] if len(panels) > 1 else panels[0]
        if home:
            return panels[2] if len(panels) > 2 else panels[0]
        return panels[0]

    def start_hotkey(self, window, page) -> None:
        index = page.current_index() if hasattr(page, "current_index") else -1
        panels = getattr(page, "panels", ())
        if index >= 0 and index >= len(panels):
            # 杂项页只放战斗模块配置，不是任务板；停在该页时快捷键不启动任何任务。
            window.append_log("快捷键：杂项页仅用于自动战斗配置，不启动任务。")
            return
        window._hotkey_start_board(window._current_board())

    @staticmethod
    def legacy_screenshot_files(root):
        import re

        for path in sorted(root.glob("ap_launcher_wait_*.jpg")):
            if (re.fullmatch(r"ap_launcher_wait_[0-9]{8}_[0-9]{6}\.jpg", path.name)
                    and not path.is_symlink() and path.is_file()):
                yield path

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult
        from ..ap.assets import ASSETS_DIR, ENGINE_SOURCE_DIR, ap_assets_ready
        from ..paths import LOG_DIR

        old = [path.name for path in self.legacy_screenshot_files(LOG_DIR)]
        notes = [CheckResult("蓝色星原旧版启动截图", "ok", "日志根目录保留：" + "、".join(old))] if old else []
        if ap_assets_ready():
            count = sum(1 for _ in (ASSETS_DIR / "templates").glob("*.png"))
            return notes + [
                CheckResult(
                    "蓝色星原引擎",
                    "ok",
                    f"{ENGINE_SOURCE_DIR} · 模板 {count} 张",
                )
            ]
        return notes + [
            CheckResult(
                "蓝色星原引擎",
                "warn",
                f"未找到蓝色星原内置引擎或素材目录 {ASSETS_DIR}",
            )
        ]

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (f"ap/{folder}", f"garden_pilot/ap/{folder}")
            for folder in ("engine", "assets", "i18n/zh_CN", "licenses")
        )

    def bundle_hidden_imports(self) -> tuple[str, ...]:
        return ("scipy.optimize", "scipy.sparse")
