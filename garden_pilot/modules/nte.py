"""异环（NTE）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import NTE
from ..task_spec import TaskSpec
from ..test_spec import TestSpec
from .base import BaseGameModule, RunContext


# 异环每日入口展开后的子任务 keys：显示时归并到「异环每日」名下。
NTE_DAILY_KEYS: frozenset[str] = frozenset(
    {
        "nte_routine",
        "nte_daily",
        "nte_coffee",
        "nte_store",
        "nte_cinema",
        "nte_anomaly_domain",
        "nte_pilgrimage",
        "nte_hunter",
        "nte_gift",
        "nte_city_delivery",
        "nte_volleyball",
        "nte_volleyball_energy",
    }
)


NTE_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="nte_routine",
        name="异环每日",
        description="自动登录后按配置执行异象、领取、一咖舍、商店、影院约会与羁遇赠礼。",
        badge="日常",
        group="每日任务",
        requires_ocr=True,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteRoutineTask",
    ),
    TaskSpec(
        key="nte_fishing",
        name="异环-钓鱼",
        description="自动前往钓鱼点并完成抛竿、控条、结算与补饵。",
        badge="钓鱼",
        group="钓鱼",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
        weekly=True,
        factory="garden_pilot.nte.tasks:NteFishingTask",
    ),
    TaskSpec(
        key="nte_volleyball",
        name="异环-排球之星",
        description="在周常联赛球员选择界面启动，自动完成自动周赛的追球、接发球与扣球。",
        badge="闲趣",
        group="其他",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
        weekly=True,
        weekly_day=0,
        factory="garden_pilot.nte.tasks:NteVolleyballTask",
    ),
    TaskSpec(
        key="nte_volleyball_energy",
        name="异环-排球清活力",
        description=(
            "进入新秀赛事「热身时间 01」反复比赛；胜利每场消耗 40 点活力，"
            "离开后读图确认活力清空。"
        ),
        badge="闲趣",
        group="其他",
        requires_ocr=True,
        requires_foreground=True,
        game="nte",
        weekly=True,
        weekly_day=1,  # 最早周二，还需运通在本周前一日或更早已达上限。
        factory="garden_pilot.nte.tasks:NteVolleyballEnergyTask",
    ),
    TaskSpec(
        key="nte_fish_frenzy",
        name="异环-渔获大作战",
        description="在渔获大作战 NPC 旁启动，自动交互并持续刷取等级，不自动卖鱼。",
        badge="活动",
        group="其他",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        weekly=True,
        factory="garden_pilot.nte.tasks:NteFishFrenzyTask",
    ),
    TaskSpec(
        key="nte_daily",
        name="每日领取",
        description="依次领取邮件、F1 活跃度奖励与 F2 环期任务奖励，再回到大世界。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteDailyTask",
    ),
    TaskSpec(
        key="nte_coffee",
        name="一咖舍",
        description="F5 进入一咖舍，只领取累计收益，不补货、不优化商品、不购买。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteCoffeeTask",
    ),
    TaskSpec(
        key="nte_store",
        name="商店购买",
        description="F4 进入常驻活动的九百九十九夜商店，买满异构单元。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteStoreTask",
    ),
    TaskSpec(
        key="nte_cinema",
        name="影院约会",
        description="传送到影院、走到前台并邀请列表顶部的可选目标。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteCinemaTask",
    ),
    TaskSpec(
        key="nte_gift",
        name="羁遇赠礼",
        description="按赠礼档案扫描角色列表，给匹配到的角色赠送已配置的礼物。",
        badge="赠礼",
        group="赠礼",
        requires_ocr=True,
        requires_foreground=True,
        game="nte",
        factory="garden_pilot.nte.tasks:NteGiftTask",
    ),
    TaskSpec(
        key="nte_city_delivery",
        name="运通全城",
        description="进入都市闲趣的同城派送，先结算昨日派遣，再按订单星级自动派单。",
        badge="闲趣",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteCityDeliveryTask",
    ),
    TaskSpec(
        key="nte_anomaly_domain",
        name="异象界域",
        description="F1 副本选择类型与序号，传送、战斗并领取双倍/单倍奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteAnomalyDomainTask",
    ),
    TaskSpec(
        key="nte_pilgrimage",
        name="异象巡礼",
        description="固定挑战选定的巡礼副本，按本周剩余次数重复挑战并领取奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NtePilgrimageTask",
    ),
    TaskSpec(
        key="nte_hunter",
        name="异象追猎",
        description="F1 追猎页选择目标，传送后战斗并领取 BOSS 宝箱。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
        factory="garden_pilot.nte.tasks:NteHunterTask",
    ),
)


NTE_TEST_SPECS: tuple[TestSpec, ...] = (
    TestSpec(
        key="nte_energy_probe",
        game="nte",
        name="排球清活力 · 活力余额只读探测（不开赛）",
        description=(
            "只读打开地图并识别排球活力余额后关闭地图（引擎 probe_only 路径）；"
            "不进入球场、不开赛、不消耗活力。"
        ),
        resource="不消耗活力",
        task_key="",
        runner="garden_pilot.test_center:run_nte_energy_probe",
        expect="日志出现「余额已核验，延后开赛」或活力读数",
        order=10,
    ),
)


class NteModule(BaseGameModule):
    legacy_screenshots = (
        "nte_wait_world", "gift_count_unreadable", "gift_count_unchanged",
        "gift_panel_missing", "gift_not_found", "map_travel_missing", "map_travel_stuck", "f1_domain_missing",
    )

    key = "nte"
    profile = NTE
    plan_lane = "client"
    keeps_window_size = True
    launchable_without_window = True
    tray_enabled = True
    selftest_path = "garden_pilot.nte.selftest"

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return NTE_TASKS

    def test_specs(self) -> tuple[TestSpec, ...]:
        return NTE_TEST_SPECS

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return (
            ("nte_routine", "异环每日", "异环每日：自动登录后执行异象、领取、咖舍、商店等配置。"),
        )

    def validate_run_settings(self) -> None:
        from ..nte.settings import load_settings

        load_settings(create_missing=False, strict=True)

    def daily_entry(self) -> str:
        return "nte_routine"

    def hoists_daily_label(self) -> bool:
        return True

    def daily_group_keys(self) -> frozenset[str]:
        return NTE_DAILY_KEYS

    def daily_expansion(self, key: str) -> list[str]:
        """异环每日按 config/nte.json 的附加任务配置展开子任务。"""
        if key != "nte_routine":
            return []
        from ..nte.settings import active_nte_extras, load_settings

        extras = load_settings(create_missing=False, strict=True).extra_tasks
        return list(active_nte_extras(extras))

    def defer_blocked(self, key, week, *, launch_failed=False):
        from ..nte import energy

        if key == energy.KEY:
            energy.defer(week, immediate=not launch_failed,
                         reason="启动失败" if launch_failed else "未能确认返回大世界")

    def allows_scheduled(self, key, now):
        from ..nte import energy
        from ..nte.settings import load_settings
        from ..weekly import week_key

        if key == "nte_city_delivery":
            return energy.delivery_due(now)
        if key != energy.KEY:
            return True
        return energy.can_start(week_key(now), now) and key in load_settings().extra_tasks

    def pending_task(self):
        from ..nte import energy

        return energy.KEY if energy.ready() else ""

    def cancel_pending(self):
        from ..nte.energy import cancel

        cancel()

    def capture_backend_warning(self, backend: str) -> str:
        if backend == "WGC":
            return ""
        from ..child_session import in_runner

        if in_runner():
            # 子会话里异环游戏窗口主动使用 PrintWindow，避免 windows_capture 的 WGC 原生崩溃。
            return ""
        return (
            "警告：异环客户端以管理员权限运行，当前抓图回退到桌面捕获；"
            "请以管理员身份重启 GardenPilot，否则自动登录和后台点击可能失效。"
        )

    def prefer_wgc_capture(self, *, in_child_session: bool = False) -> bool:
        # windows_capture 的 WGC 在子会话里捕获刚启动的异环窗口会出现原生访问冲突
        # （windows_capture.pyd 0xc0000005），子会话改用已验证可用的 PrintWindow。
        return not in_child_session

    def build_task(self, key: str, ctx: RunContext):
        from ..nte.settings import load_settings

        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown nte task: {key}")
        return task_class(
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            templates=ctx.templates,
            settings=load_settings(strict=True),
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
        )

    def close_session(self, on_log) -> bool:
        from ..nte.launcher import close_nte_session

        return close_nte_session(on_log)

    def build_page(self, window):
        from ..nte.ui import NtePage

        page = NtePage()
        page.run_requested.connect(window.start)
        page.stop_requested.connect(window.stop)
        page.snapshot_requested.connect(window.snapshot)
        return page

    def board_for_keys(self, page, keys):
        panels = getattr(page, "panels", None)
        if not panels:
            return self.primary_board(page)
        from ..nte.ui import NTE_DAILY_STEPS

        if "nte_routine" in keys or any(
            key in NTE_DAILY_STEPS for key in keys if key != "nte_gift"
        ):
            return panels[0]
        if "nte_gift" in keys:
            return panels[2]
        return panels[1]

    def start_hotkey(self, window, page) -> None:
        index = page.current_index()
        panels = page.panels
        if 0 <= index < len(panels):
            panel = panels[index]
            if index == 2 and not window._gift_ready(panel):
                return
            window._hotkey_start_board(panel)
        elif index == len(panels):
            # 角色中心分段：沿用最近一次显示的赠礼 / 周常面板。
            panel = page.current_board or panels[0]
            if panel is panels[2] and not window._gift_ready(panel):
                return
            window._hotkey_start_board(panel)

    def launch_executor(self, window, keys):
        """异环窗口缺失时：用启动器后台线程自动拉起游戏。"""
        from ..nte.runtime import NteLaunchExecutor
        from ..ui_common import is_admin

        return NteLaunchExecutor(window, keys, admin=is_admin())

    def start_daily(self, window) -> bool:
        """托盘入口：切到异环每日页，用该面板当前选中的模块开始运行。"""
        page = getattr(window, "nte_page", None)
        panels = getattr(page, "panels", None) if page is not None else None
        if not panels:
            return False
        panel = panels[0]
        keys = panel.selected_keys()
        if not keys:
            window.append_log(f"托盘：{self.daily_label()}没有选中模块。")
            return False
        window.show_main_window()
        window._show_nav(self.profile.name)
        if hasattr(page, "show_tab"):
            page.show_tab(0)
        window.start(panel, keys=keys)
        return True

    def sync_page_settings(self, window) -> None:
        page = getattr(window, "nte_page", None)
        panels = getattr(page, "panels", None) if page is not None else None
        routine_page = panels[0] if panels else None
        if routine_page is None:
            return
        try:
            routine_page._save()
        except Exception:  # noqa: BLE001 - saving page settings must not block plans
            pass

    def legacy_screenshot_files(self, root):
        import re

        for path in sorted(root.glob("*.png")):
            match = re.fullmatch(r"(.+)_[0-9]{8}_[0-9]{6}\.png", path.name)
            if match and match[1] in self.legacy_screenshots and not path.is_symlink() and path.is_file():
                yield path

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult
        from ..paths import LOG_DIR, TEMPLATE_DIR

        old = [path.name for path in self.legacy_screenshot_files(LOG_DIR)]
        notes = [CheckResult("异环旧版自动截图", "ok", "日志根目录保留：" + "、".join(old))] if old else []

        folder = TEMPLATE_DIR / "nte"
        count = sum(1 for _ in folder.rglob("*.png")) if folder.is_dir() else 0
        if count:
            return notes + [CheckResult("异环模板", "ok", f"{folder} · {count} 个 PNG")]
        return notes + [CheckResult("异环模板", "warn", f"未找到异环模板目录 {folder}")]

    def close_note(self) -> str:
        return "和启动器"

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return (
            ("nte/app_home", "garden_pilot/nte/app_home"),
            ("nte/combat_assets", "garden_pilot/nte/combat_assets"),
            ("nte/combat_vendor", "garden_pilot/nte/combat_vendor"),
        )

    def bundle_pathex(self) -> tuple[str, ...]:
        return ("nte/combat_vendor",)

    def bundle_collect_packages(self) -> tuple[str, ...]:
        from pathlib import Path

        vendor = Path(__file__).resolve().parent.parent / "nte" / "combat_vendor"
        return ("nte_combat",) if vendor.is_dir() else ()
