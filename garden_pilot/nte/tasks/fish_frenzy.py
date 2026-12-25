"""异环（NTE）· 渔获大作战：原版活动刷等级流程。

完整流程位于内置的 vendor 任务
``garden_pilot/nte/combat_vendor/nte_combat/tasks/FishFrenzyTask.py``，
运行在 gpcore 运行时上。
"""

from __future__ import annotations

from ..base import NteTask


class NteFishFrenzyTask(NteTask):
    key = "nte_fish_frenzy"
    name = "异环-渔获大作战"
    group = "其他"
    requires_ocr = False
    requires_foreground = False

    def run(self) -> None:
        settings = self.settings
        self.ensure_main()
        self.status("启动异环渔获大作战")
        self.log_info("使用完整原版渔获大作战流程：在可交互 NPC 位置启动，只刷等级不自动卖鱼")
        from ..combat_runner import run_fish_frenzy_task

        ok = run_fish_frenzy_task(settings, self.log_info, self.stopped)
        if self.stopped():
            self.status("已停止")
            return
        if not ok:
            self.status("失败")
            raise RuntimeError("异环-渔获大作战未完成，请查看异环引擎日志")
        self.status("已完成")
        self.log_info("异环-渔获大作战结束")
