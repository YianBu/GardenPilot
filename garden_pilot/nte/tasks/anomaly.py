"""Combat dailies: domain, pilgrimage and hunter (simplified combat)."""

from __future__ import annotations

import time
import traceback

from ..base import NteDailyStep

DOMAIN_TABS = {
    "exp": (0.171094, 0.15),
    "skill": (0.294922, 0.15),
    "arc": (0.417969, 0.15),
    "console": (0.543359, 0.15),
}
DOMAIN_CONFIRM_BOX = (0.925, 0.190, 0.982, 0.760)
DOMAIN_SUB_X = 0.0852
DOMAIN_SUB_Y = 0.1715
DOMAIN_SUB_STEP = 0.1091
DOMAIN_START = (0.8008, 0.9042)
PILGRIMAGE_TAB = (0.664063, 0.152778)
PILGRIMAGE_CHALLENGE = (0.879, 0.860, 0.941, 0.953)
PILGRIMAGE_TEAM = (0.341, 0.883, 0.407, 0.973)
HUNTER_TAB = (0.913281, 0.151389)
HUNTER_TARGETS = ("音霸魔王", "无首铁驭", "塞润尼缇", "黑之书", "海囚", "围巢鸟", "斑蝶")
HUNTER_X = 0.867
HUNTER_FIRST_Y = 0.262
HUNTER_SECOND_Y = 0.468
HUNTER_Y_STEP = 0.148


class _DungeonTask(NteDailyStep):
    requires_ocr = False
    requires_foreground = False
    COMBAT_TIMEOUT = 180.0

    # ------------------------------------------------------------- movement
    def _travel(
        self,
        confirm_box=DOMAIN_CONFIRM_BOX,
        goto_y: float | None = None,
        goto_x: float = 0.916797,
    ) -> None:
        if goto_y is not None:
            self.click_ratio(goto_x, goto_y, after_sleep=0.5)
            if not self.click_travel():
                raise RuntimeError("没有找到地图传送按钮")
            if not self.wait_in_team(300):
                raise RuntimeError("传送后未回到大世界")
            return
        deadline = time.time() + 10
        button = None
        while time.time() < deadline and button is None:
            self.check_stop()
            self.next_frame()
            buttons = self.find_many("confirm_btn_1", box=confirm_box, threshold=0.7)
            buttons += self.find_many("confirm_btn_2", box=confirm_box, threshold=0.7)
            if buttons:
                button = min(buttons, key=lambda item: item.y)
        if button is not None:
            self.click(box=button, after_sleep=0.5)
        if not self.click_travel():
            raise RuntimeError("没有找到地图传送按钮")
        if not self.wait_in_team(300):
            raise RuntimeError("传送后未回到大世界")

    def _approach_and_interact(self, time_out: float = 20.0) -> bool:
        if self._stamina_visible():
            return True
        self.middle_click()
        deadline = time.time() + time_out
        found = False
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.find_interactable() is not None:
                found = True
                break
            self.input.hold("w", 0.5, stop=self.stopped)
            self.sleep(0.2)
        if not found:
            self.log_warning("没有走到副本交互点")
            return False
        self.sleep(0.5)
        click_deadline = time.time() + 10
        while time.time() < click_deadline:
            self.check_stop()
            self.next_frame()
            interac = self.find_interactable()
            if interac is None:
                break
            self._click_interact(interac)
            self.sleep(0.8)
        stamina_deadline = time.time() + 10
        while time.time() < stamina_deadline:
            self.check_stop()
            self.next_frame()
            if self._stamina_visible():
                return True
            interac = self.find_interactable()
            if interac is not None:
                self._click_interact(interac)
            self.sleep(0.3)
        self.log_warning("交互后没有出现副本详情面板")
        self.screenshot("dungeon_entry_missing")
        return False

    def _stamina_visible(self) -> bool:
        return (
            self.find(
                "stamina_icon",
                threshold=0.8,
                x_variance=0.1,
                y_variance=0.025,
            )
            is not None
        )

    def _click_interact(self, interac) -> None:
        self.press("f")
        self.sleep(0.3)
        if self.find_interactable() is None:
            return
        try:
            self.input.key_down("alt")
            self.click(box=interac, after_sleep=0.3)
        finally:
            self.input.key_up("alt")

    # --------------------------------------------------------------- combat
    def _combat(self) -> bool:
        self.status("战斗中")
        from ..combat_runner import run_auto_combat

        ok = run_auto_combat(
            self.COMBAT_TIMEOUT,
            self.log_info,
            self.stopped,
        )
        self.next_frame()
        if (
            self.find("claim_icon", threshold=0.7) is not None
            or self.find("exit_1", threshold=0.7) is not None
            or self.find("exit_2", threshold=0.7) is not None
        ):
            return True
        if not ok:
            self.log_warning("自动战斗引擎未能启动")
        return ok

    def _claim(self) -> bool:
        self.status("领取奖励")
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            claims = self.find_many("claim_icon", threshold=0.7)
            if claims:
                target = max(claims, key=lambda item: item.x)
                self.click(box=target, after_sleep=1.0)
                return True
            button = self.find_confirm()
            if button is not None:
                self.click(box=button, after_sleep=1.0)
                return True
            self.sleep(0.5)
        return False

    def _exit(self) -> None:
        self.status("退出副本")
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.is_in_team():
                return
            if self.find_click("exit_1", threshold=0.7, after_sleep=1.0):
                continue
            if self.find_click("exit_2", threshold=0.7, after_sleep=1.0):
                continue
            self.press("esc")
            self.sleep(1.0)

    def _run_dungeon(self) -> bool:
        if not self._approach_and_interact():
            self.log_warning("没有找到副本交互点")
            return False
        self._combat()
        claimed = self._claim()
        self._exit()
        return claimed


class NteAnomalyDomainTask(_DungeonTask):
    key = "nte_anomaly_domain"
    name = "异象界域"
    group = "每日任务"
    COMBAT_TIMEOUT = 180.0

    def run_step(self) -> bool:
        from ..combat_runner import run_anomaly_task

        return run_anomaly_task(
            "domain",
            self.settings,
            self.log_info,
            self.stopped,
        )

    def _legacy_run_step(self) -> bool:
        settings = self.settings
        domain_type = getattr(settings, "anomaly_domain_type", settings.anomaly_domain_tab)
        if domain_type not in DOMAIN_TABS:
            domain_type = settings.anomaly_domain_tab
        tab = DOMAIN_TABS.get(domain_type, DOMAIN_TABS["exp"])
        if domain_type == "exp":
            index = {"char": 0, "arc": 1, "coin": 2}.get(
                getattr(settings, "anomaly_domain_exp_target", "char"), 0
            )
        elif domain_type == "skill":
            index = max(0, min(4, int(settings.anomaly_domain_ability_id) - 1))
        elif domain_type == "arc":
            index = max(0, min(4, int(settings.anomaly_domain_arc_id) - 1))
        else:
            index = max(0, min(5, int(settings.anomaly_domain_console_id) - 1))
        claim_count = int(
            getattr(settings, "anomaly_domain_claim_count", settings.anomaly_domain_rounds)
        )
        rounds = claim_count if claim_count > 0 else None
        results = []
        attempt = 0
        while rounds is None or attempt < rounds:
            attempt += 1
            self.check_stop()
            try:
                if not self.open_f1_domain():
                    raise RuntimeError("没有打开副本入口")
                self.click_ratio(*tab, after_sleep=0.5)
                if rounds is None:
                    stamina = self.get_stamina()
                    if stamina >= 0:
                        computed = stamina // 40
                        if computed <= 0:
                            self.log_warning(f"当前体力 {stamina}，不足一次（40），停止异象界域")
                            return False
                        rounds = min(10, computed)
                        self.log_info(f"当前体力 {stamina}，本次领取奖励 {rounds} 次")
                    else:
                        rounds = 1
                        self.log_warning("体力识别失败，按 1 次执行")
                self.status(f"异象界域 {attempt}/{rounds}")
                self._travel()
                if not self._approach_and_interact():
                    raise RuntimeError("没有找到副本交互点")
                self.click_ratio(
                    DOMAIN_SUB_X, DOMAIN_SUB_Y + index * DOMAIN_SUB_STEP, after_sleep=0.4
                )
                self.click_ratio(*DOMAIN_START, after_sleep=1.5)
                self._combat()
                results.append(self._claim())
            except Exception as exc:  # noqa: BLE001 - keep the remaining rounds
                self.log_warning(f"第 {attempt} 次异象界域失败：{exc}")
                self.log_info(traceback.format_exc())
                results.append(False)
            self._exit()
        return all(results)


class NtePilgrimageTask(_DungeonTask):
    key = "nte_pilgrimage"
    name = "异象巡礼"
    group = "每日任务"

    def run_step(self) -> bool:
        from ..combat_runner import run_anomaly_task

        return run_anomaly_task(
            "pilgrimage",
            self.settings,
            self.log_info,
            self.stopped,
        )

    def _legacy_run_step(self) -> bool:
        from datetime import datetime

        settings = self.settings
        weekdays = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
        start_day = getattr(settings, "pilgrimage_start_day", "")
        if start_day in weekdays and datetime.now().weekday() < weekdays.index(start_day):
            self.log_info(f"今天不在巡礼运行日（{start_day} 起），跳过")
            return True
        if settings.pilgrimage_targets:
            self.log_info("巡礼目标清单：" + "、".join(settings.pilgrimage_targets))
        row_y = float(settings.pilgrimage_row_y)
        try:
            if not self.open_f1_domain():
                raise RuntimeError("没有打开副本入口")
            self.click_ratio(*PILGRIMAGE_TAB, after_sleep=1.5)
            self._travel(goto_y=row_y)
            if not self._approach_and_interact():
                raise RuntimeError("没有找到巡礼交互点")
            if self.find_confirm(box=PILGRIMAGE_CHALLENGE) is not None:
                self.click_confirm_box(PILGRIMAGE_CHALLENGE)
            if self.find_confirm(box=PILGRIMAGE_TEAM) is not None:
                self.click_confirm_box(PILGRIMAGE_TEAM)
            self.sleep(1.0)
            self._combat()
            return self._claim()
        finally:
            self._exit()

    def click_confirm_box(self, box) -> None:
        button = self.find_confirm(box=box)
        if button is not None:
            self.click(box=button, after_sleep=1.0)


class NteHunterTask(_DungeonTask):
    key = "nte_hunter"
    name = "异象追猎"
    group = "每日任务"

    def run_step(self) -> bool:
        from ..combat_runner import run_anomaly_task

        return run_anomaly_task(
            "hunter",
            self.settings,
            self.log_info,
            self.stopped,
        )

    def _legacy_run_step(self) -> bool:
        settings = self.settings
        target = getattr(settings, "hunter_target", "")
        index = HUNTER_TARGETS.index(target) if target in HUNTER_TARGETS else max(
            0, int(settings.hunter_index)
        )
        try:
            if not self.open_f1_domain():
                raise RuntimeError("没有打开副本入口")
            self.click_ratio(*HUNTER_TAB, after_sleep=0.8)
            if index >= 4:
                self.scroll_at(0.5, 0.5, -40)
                self.sleep(0.5)
                y = HUNTER_SECOND_Y + (index - 4) * HUNTER_Y_STEP
            else:
                y = HUNTER_FIRST_Y + index * HUNTER_Y_STEP
            self._travel(goto_y=y, goto_x=HUNTER_X)
            if not self._approach_and_interact():
                raise RuntimeError("没有找到追猎交互点")
            self.sleep(2.0)
            self._combat()
            claimed = self._claim()
            if not claimed and getattr(settings, "hunter_keep_dungeon", False):
                self.log_warning("领奖失败，按配置停留在副本，请手动确认")
            return claimed
        finally:
            self._exit()
