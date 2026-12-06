"""Auto fishing for the NTE board.

The full scene flow lives in the bundled vendor task
``garden_pilot/nte/combat_vendor/nte_combat/tasks/FishingTask.py`` and runs on
the gpcore runtime.  This module keeps the lightweight template helpers used
by diagnostics and the UI, but it never substitutes a simplified fishing loop.
"""

from __future__ import annotations

from ..base import NteTask
from ..vision import detect_bar_state, is_valid_bar_state

BAR_BOX = (0.3164, 0.0646, 0.6875, 0.0743)
START_CONFIRM_BOX = (0.927, 0.827, 0.975, 0.912)
EXTRA_CONFIRM_BOX = (0.656, 0.618, 0.700, 0.699)
BAIT_LIST_BOX = (0.025, 0.118, 0.344, 0.516)


class NteFishingTask(NteTask):
    key = "nte_fishing"
    name = "自动钓鱼"
    group = "钓鱼"
    requires_ocr = False
    requires_foreground = True

    # --------------------------------------------------------------- states
    def _visible(self, name: str, threshold: float = 0.72) -> bool:
        return self.find(name, threshold=threshold) is not None

    def ready_to_cast(self) -> bool:
        return self._visible("fish_bait") and self._visible("fish_start")

    def waiting_bite(self) -> bool:
        return not self._visible("fish_bait") and self._visible("fish_start")

    def success_overlay(self) -> bool:
        return self._visible("fish_sucess", threshold=0.7)

    def playing(self) -> bool:
        if self._visible("fish_bait") or self._visible("fish_start"):
            return False
        return is_valid_bar_state(detect_bar_state(self.frame_crop(BAR_BOX)))

    def require_templates(self) -> None:
        if self.templates is None:
            raise RuntimeError("缺少异环模板目录 assets/templates/nte")
        needed = (
            "fish_start",
            "fish_bait",
            "fish_sucess",
            "fish_sell",
            "fish_hold",
            "fish_shop",
            "default_fish_bait",
            "fish_one_click_sell",
        )
        missing = [name for name in needed if name not in self.templates]
        if missing:
            raise RuntimeError("缺少异环钓鱼模板：" + "、".join(missing))

    # ----------------------------------------------------------------- run
    def run(self) -> None:
        """Delegate to the complete original fishing task."""
        settings = self.settings
        self.ensure_login_if_needed()
        self.status("启动异环钓鱼")
        self.log_info(
            "使用完整原版钓鱼流程：自动赛前导航、跟随追踪图标到钓点、"
            "抛竿、等咬钩、控条、成功结算与卖鱼补饵"
        )
        from ..combat_runner import run_fishing_task

        ok = run_fishing_task(settings, self.log_info, self.stopped)
        if self.stopped():
            self.status("已停止")
            return
        if not ok:
            self.status("失败")
            raise RuntimeError("自动钓鱼未完成，请查看异环引擎日志")
        self.status("已完成")
        self.log_info("自动钓鱼结束")
