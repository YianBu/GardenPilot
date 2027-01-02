"""鸣潮（WW）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from pathlib import Path

from ..games import WW
from ..task_spec import TaskSpec
from .base import BaseGameModule, RunContext


DAILY_TASK = TaskSpec(
    key="ww_daily",
    name="鸣潮每日",
    description="自动完成登录、月卡、体力副本、日常奖励与邮件领取。",
    badge="日常",
    kind="engine",
    requires_ocr=True,
    game="wuthering",
)

FUSION_TASK = TaskSpec(
    key="ww_fusion", name="鸣潮-手动标准融合", group="其他", badge="手动", kind="engine",
    description="仅限手动确认后运行，连续融合未锁定声骸，无法撤销。",
    requires_ocr=True, game="wuthering",
)

GARDEN_TASK = TaskSpec(
    key="garden",
    name="鸣潮-周常乐园",
    description="自动完成周常乐园并领取每周积分奖励。",
    badge="周常",
    group="周常任务",
    requires_ocr=True,
    requires_foreground=False,
    game="wuthering",
    weekly=True,
    weekly_day=0,
    factory="garden_pilot.ww.runner:GardenRunner",
)


class WwModule(BaseGameModule):
    key = "wuthering"
    profile = WW
    keeps_window_size = True
    launchable_without_window = True
    tray_enabled = True
    selftest_path = "garden_pilot.ww.selftest"

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return (DAILY_TASK, GARDEN_TASK, FUSION_TASK)

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return (
            ("ww_daily", "鸣潮每日", "鸣潮每日：自动完成登录、月卡、体力副本与日常领奖。"),
        )

    def validate_run_settings(self) -> None:
        from ..ww.settings import load_settings

        load_settings(strict=True)

    def daily_entry(self) -> str:
        return "ww_daily"

    def allows_scheduled(self, key, now) -> bool:
        return key != FUSION_TASK.key

    def hoists_daily_label(self) -> bool:
        return True

    def build_task(self, key: str, ctx: RunContext):
        task_class = self.task_class(key)
        if task_class is None:
            raise KeyError(f"unknown wuthering task: {key}")
        return task_class(
            ctx.templates,
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
        )

    def launch_executor(self, window, keys):
        from ..ww.runtime import WwLaunchExecutor

        return WwLaunchExecutor(window, keys)

    def close_session(self, on_log) -> bool:
        from ..session import close_game_session

        return close_game_session("wuthering", on_log)

    def start_daily(self, window) -> bool:
        """托盘入口：切到鸣潮每日页并启动每日引擎。"""
        window.show_main_window()
        window._show_nav(self.profile.name)
        page = window.game_pages.get(self.key)
        if page is not None and hasattr(page, "show_tab"):
            page.show_tab(0)
        window.start_ww_daily()
        return True

    def sync_page_settings(self, window) -> None:
        page = getattr(window, "ww_page", None)
        daily = getattr(page, "daily", None)
        if daily is None or not hasattr(daily, "settings"):
            return
        from ..ww import save_settings as save_daily_settings

        save_daily_settings(daily.settings())

    def diagnostics(self) -> list:
        from ..diagnostics import CheckResult

        from ..ww.paths import CONFIG_DIR, DEFAULT_CONFIG_DIR

        configs = CONFIG_DIR if (CONFIG_DIR / "DailyTask.json").is_file() else DEFAULT_CONFIG_DIR
        if (configs / "DailyTask.json").is_file():
            return [CheckResult("鸣潮引擎配置", "ok", str(configs))]
        return [CheckResult("鸣潮引擎配置", "warn", f"未找到 {configs / 'DailyTask.json'}")]

    def load_templates(self, template_root, screen):
        """鸣潮模板放在共享模板根目录，并对齐中心特征使用宽松搜索。"""
        from run_garden import HCENTER_FEATURES, VCENTER_FEATURES

        from ..features import TemplateSet
        from ..game_packs import template_folder

        return TemplateSet(
            template_folder(self.key, template_root),
            screen=screen,
            hcenter=HCENTER_FEATURES,
            vcenter=VCENTER_FEATURES,
        )

    def build_page(self, window):
        from ..ww.ui import WwPage

        page = WwPage()
        page.daily.run_requested.connect(lambda: window.start_ww_daily())

        def start_fusion(*_args):
            if window._any_run_active():
                return
            page.misc._fusion_confirmed = True
            try:
                window.start_engine([FUSION_TASK.key])
            finally:
                page.misc._fusion_confirmed = False

        page.misc.run_requested.connect(start_fusion)
        page.misc.stop_requested.connect(lambda _page: window.stop_ww_engine())
        page.daily.stop_requested.connect(window.stop_ww_engine)
        page.weekly.run_requested.connect(window.start)
        page.weekly.stop_requested.connect(window.stop)
        page.weekly.snapshot_requested.connect(window.snapshot)
        return page

    def start_hotkey(self, window, page) -> None:
        if page.current_index() == 0:
            from ..ww.runtime import append_ww_engine_log

            append_ww_engine_log(
                window,
                getattr(page.daily, "log_view", None),
                "快捷键：启动鸣潮每日流程",
            )
            window.start_ww_daily()
        else:
            window._hotkey_start_board(window.boards.get(self.key))

    def daily_complete(self, window, keys):
        if list(keys) != ["ww_daily"]:
            return None
        daily = getattr(getattr(window, "ww_page", None), "daily", None)
        check = getattr(daily, "all_work_done_note", None)
        note = check() if callable(check) else ""
        if not note:
            return None
        try:
            daily.set_status("已完成")
        except Exception:  # noqa: BLE001 - status refresh is optional
            pass
        return note, daily

    def engine_executor(self, window, keys):
        """鸣潮每日引擎步骤：读取并保存每日页设置，返回 WwEngineExecutor。"""
        from ..ui_common import is_admin
        from ..window import find_game_window
        from ..ww import save_settings as save_daily_settings
        from ..ww.runtime import WwEngineExecutor

        mode = "character" if list(keys) == ["character"] else "ww_daily"
        page = getattr(window, "ww_page", None)
        daily = getattr(page, "daily", None)
        misc = getattr(page, "misc", None)
        from ..ww.settings import load_settings

        saved = load_settings(strict=True)
        scheduled = getattr(window, "_auto_sequence_active", False) is True
        if FUSION_TASK.key in keys:
            if (list(keys) != [FUSION_TASK.key] or scheduled or getattr(window, "_background_run_active", False)
                    or getattr(misc, "_fusion_confirmed", False) is not True):
                raise ValueError("请在鸣潮页面手动确认本次标准融合")
            misc._fusion_confirmed = False
            mode = FUSION_TASK.key
        settings = saved if scheduled or not hasattr(daily, "settings") else daily.settings()
        if mode == FUSION_TASK.key:
            settings = {"_confirmed_standard_fusion": True}
        if mode == "ww_daily":
            if not settings:
                raise ValueError("每日设置为空，已取消执行")
            if not scheduled:
                save_daily_settings(settings)
            skip = getattr(daily, "skip_steps_for_engine", None)
            settings["_skip_steps"] = list(skip()) if callable(skip) else []
        from .. import child_session

        location = child_session.bound_location() or getattr(window, "_run_location", None)
        remote = location.remote if location else child_session.enabled_for(self.key)
        launching = not remote and find_game_window(self.profile) is None
        display_page = misc if mode == FUSION_TASK.key and misc is not None else daily
        return WwEngineExecutor(
            window,
            mode,
            settings,
            daily_page=display_page,
            launching=launching,
            admin=is_admin(),
        )

    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        return tuple(
            (f"ww/engine/{folder}", f"garden_pilot/ww/engine/{folder}")
            for folder in ("assets", "configs", "i18n")
        )
