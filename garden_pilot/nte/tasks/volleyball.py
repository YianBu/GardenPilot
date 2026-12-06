"""Volleyball star for the NTE board.

The complete upstream flow is kept in
``garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballTask.py``.  It
handles serving, spiking, the four-pass reset, experience farming, three-star
clears and weekly matches with the two recorded player clicks.
"""

from __future__ import annotations

from ..base import NteTask

WHITE = {"r": (244, 255), "g": (244, 255), "b": (244, 255)}
SPIKE_BLUE = {"r": (71, 100), "g": (155, 175), "b": (167, 187)}
SERVICE_UPPER = (0.947, 0.405, 0.965, 0.419)
SERVICE_LOWER = (0.947, 0.514, 0.965, 0.530)
SPIKE_BOX = (0.8562, 0.8500, 0.9137, 0.9243)

MODE_NAMES = {"wc": "自动周赛"}


class NteVolleyballTask(NteTask):
    key = "nte_volleyball"
    name = "排球之星"
    group = "其他"
    requires_ocr = False
    requires_foreground = True

    def _in_match(self) -> bool:
        return (
            self.find("exit_1", threshold=0.7) is not None
            or self.find("exit_2", threshold=0.7) is not None
        )

    def _is_service(self) -> bool:
        return self.find_color_percentage(SERVICE_UPPER, WHITE) > self.find_color_percentage(
            SERVICE_LOWER, WHITE
        )

    def _is_spike(self) -> bool:
        return self.find_color_percentage(SPIKE_BOX, SPIKE_BLUE) > 0.06

    def run(self) -> None:
        """Delegate to the complete original volleyball task."""
        settings = self.settings
        self.ensure_login_if_needed()
        minutes = float(getattr(settings, "volleyball_minutes", 60.0))
        self.status("排球之星")
        self.log_info(
            f"使用完整原版排球流程：{MODE_NAMES['wc']}，"
            f"运行 {minutes:g} 分钟"
        )
        from ..combat_runner import run_volleyball_task

        ok = run_volleyball_task(settings, self.log_info, self.stopped)
        if self.stopped():
            self.status("已停止")
            return
        self._return_to_world()
        if not ok:
            self.status("失败")
            raise RuntimeError("排球之星未完成，请查看异环引擎日志")
        self.status("已完成")
        self.log_info("排球之星结束")

    def _return_to_world(self) -> None:
        """排球结束后可能还停在比赛/菜单里，多按几次 ESC 回到大世界。"""
        for _ in range(6):
            if self.is_in_team():
                self.sleep(0.8)
                if self.is_in_team():
                    self.log_info("已回到大世界")
                    return
            self.log_info("排球结束，按 ESC 返回大世界")
            self.press_foreground("esc", times=1, interval=0.3)
            self.sleep(1.2)
