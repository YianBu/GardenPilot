"""异环（NTE）· 轨外之境：完整的原版环线挑战流程。

完整流程位于内置的 vendor 任务
``garden_pilot/nte/combat_vendor/nte_combat/tasks/TracklessRealmTask.py``，
运行在 gpcore 运行时上。
"""

from __future__ import annotations

from ..base import NteTask


class NteTracklessTask(NteTask):
    key = "nte_trackless"
    name = "异环-轨外之境"
    group = "其他"
    requires_ocr = True
    requires_foreground = False

    def run(self) -> None:
        settings = self.settings
        self.ensure_main()
        self.status("启动异环轨外之境")
        self.log_info("使用完整原版轨外之境流程：选择路线与站序、预设编队、连续挑战并自动战斗")
        from ..combat_runner import run_trackless_task

        ok = run_trackless_task(settings, self.log_info, self.stopped)
        if self.stopped():
            self.status("已停止")
            return
        if not ok:
            self.status("失败")
            raise RuntimeError("异环-轨外之境未完成，请查看异环引擎日志")
        self.status("已完成")
        self.log_info("异环-轨外之境结束")
