"""Cinema date: teleport, walk to the desk and invite a partner."""

from __future__ import annotations

import time

from ..base import NteDailyStep

SELECT_GREEN = {"r": (55, 65), "g": (185, 195), "b": (160, 170)}
CLOSE_BOX = (0.960, 0.031, 0.984, 0.073)
TARGET_COLUMN = (0.907, 0.232, 0.947, 0.907)
CONFIRM_BOX = (0.650, 0.608, 0.705, 0.707)


class NteCinemaTask(NteDailyStep):
    key = "nte_cinema"
    name = "影院约会"
    group = "每日任务"
    requires_ocr = False
    requires_foreground = False

    def run_step(self) -> bool:
        from ..combat_runner import run_daily_nte_task

        return run_daily_nte_task(
            "cinema",
            self.settings,
            self.log_info,
            self.stopped,
        )

    def _legacy_run_step(self) -> bool:
        for attempt in range(1, 4):
            self.check_stop()
            try:
                if self._flow():
                    return True
            except Exception as exc:  # noqa: BLE001 - retry the whole route
                self.log_warning(f"影院约会第 {attempt} 次失败：{exc}")
            self._release_keys()
            self.ensure_main()
        return False

    def _release_keys(self) -> None:
        for key in ("w", "a", "s", "d", "space", "shift"):
            try:
                self.input.key_up(key)
            except Exception:
                pass

    def _hold(self, key: str, seconds: float) -> None:
        self.input.hold(key, seconds, stop=self.stopped)

    def _flow(self) -> bool:
        self._teleport()
        self._walk_to_front_desk()
        if not self._open_invite():
            return False
        if not self._select_target():
            return False
        self._return_to_world()
        return True

    def _teleport(self) -> None:
        self.status("传送到影院")
        if not self.open_f1_domain():
            raise RuntimeError("没有打开副本入口")
        self.click_ratio(0.90, 0.15, after_sleep=0.5)
        self.scroll_at(0.5, 0.5, -40)
        self.sleep(0.5)
        self.click_ratio(0.862, 0.780, after_sleep=0.5)
        if not self.click_travel():
            raise RuntimeError("没有找到地图传送按钮")
        if not self.wait_in_team(300):
            raise RuntimeError("传送后未回到大世界")

    def _walk_to_front_desk(self) -> None:
        self.status("走向影院前台")
        try:
            self._hold("w", 1.91)
            self.sleep(0.33)
            self._hold("d", 3.36)
            self.sleep(0.52)
            self.input.key_down("a")
            self.input.key_down("s")
            try:
                self.sleep(2.25)
                self.input.key_up("a")
                deadline = time.time() + 3.5
                while time.time() < deadline:
                    self.check_stop()
                    self.press("a", times=1, interval=0.5)
                    self.sleep(0.1)
            finally:
                self.input.key_up("s")
            self.sleep(0.65)
            self._hold("s", 0.45)
            self.press("space")
            self.sleep(1.71)
            self._hold("a", 1.20)
            self.sleep(1.0)
        finally:
            self._release_keys()
        if self.wait_for("interactable", time_out=20.0, threshold=0.7) is None:
            raise RuntimeError("前台没有出现交互提示")

    def _open_invite(self) -> bool:
        self.status("打开约会邀请")
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.find("close_button", box=CLOSE_BOX, threshold=0.7) is not None:
                break
            if self.is_in_team():
                self.send_interact()
            else:
                self.click_ratio(0.715, 0.543, after_sleep=1.0)
            self.sleep(0.5)
        else:
            self.log_warning("没有打开约会面板")
            return False
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self._targets():
                return True
            self.sleep(0.5)
        self.log_warning("约会面板没有可选目标")
        return False

    def _targets(self) -> list:
        return self.find_color_regions(SELECT_GREEN, box=TARGET_COLUMN, min_area=0.001)

    def _select_target(self) -> bool:
        self.status("选择约会目标")
        targets = self._targets()
        if not targets:
            return False
        top = min(targets, key=lambda item: item.y)
        self.click(box=top, after_sleep=0.5)
        deadline = time.time() + 6
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            button = self.find_confirm(box=CONFIRM_BOX)
            if button is not None:
                self.click(box=button, after_sleep=1.0)
                return True
            self.sleep(0.3)
        self.log_warning("没有出现确认按钮")
        return False

    def _return_to_world(self) -> None:
        self.status("返回大世界")
        deadline = time.time() + 30
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.is_in_team():
                return
            self.input.alt_click_norm(0.029, 0.053, after_sleep=1.0)
        self.log_warning("未能确认回到大世界")
