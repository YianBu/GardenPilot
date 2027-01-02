from __future__ import annotations

from typing import TYPE_CHECKING

from garden_pilot.ap.engine.char.base_char import SwitchPriority
from garden_pilot.ap.engine.combat.base_scheduler import BaseScheduler
from garden_pilot.ap.engine.combat.combat_events import FlashDefensePreempted
from garden_pilot.ap.engine.combat.combat_policy import CombatPolicy

if TYPE_CHECKING:
    from garden_pilot.ap.engine.char.base_char import BaseChar
    from garden_pilot.ap.engine.combat.combat import Combat


class DefaultScheduler(BaseScheduler):
    """逐帧执行角色动作与轮换，优先响应首领破盾提示。"""

    policy = CombatPolicy(auto_break_shield=True)
    # 每剩 1 秒切人冷却扣除的优先级分数（处于 [40, 100] 平坦最优区间，既避免白等冷却又保留高优破防抢占）。
    SWITCH_COOLDOWN_PENALTY = 60.0
    # 连续切人超时达到上限后，本场不再尝试切人，由当前在场角色继续输出。
    MAX_CONSECUTIVE_SWITCH_FAILURES = 2

    def __init__(self, combat: Combat) -> None:
        super().__init__(combat)
        self._opening = True
        self._switch_failures = 0
        self._switching_blocked = False

    def run(self) -> None:
        previous = self.combat.frame_action
        if self.combat.scheduler is not self and self.policy.auto_break_shield:
            self.combat.frame_action = self.try_break_shield
        try:
            for _ in self.combat.frames():
                self.step()
        finally:
            self.combat.frame_action = previous

    def step(self) -> None:
        combat = self.combat
        current = combat.get_current_char()
        if current is None:
            combat.raise_not_in_combat("cannot find current char")
        if self._opening:
            self._opening = False
            opener = self.choose_opener(current)
            if opener is not current and self._try_switch(opener):
                return
            # 开局切人失败：不再中断整场战斗，回退为当前在场角色直接行动。
        if combat.flash_monitor is None or not current.preempt_on_parry:
            current.perform()
        else:
            try:
                with combat.preempt_perform_on_flash(dodge=False, parry=True):
                    current.perform()
            except FlashDefensePreempted:
                return
        if not combat.state.active or combat.get_current_char() is not current:
            return
        target = self.choose_switch_target(current)
        if target is None:
            if not current.should_stay_on_field():
                combat.sleep(0.1)
        else:
            self._try_switch(target)

    def _try_switch(self, target: BaseChar) -> bool:
        """切人超时（HUD 始终未确认目标）时保留当前在场角色继续输出，不结束整场战斗。

        连续失败达到 ``MAX_CONSECUTIVE_SWITCH_FAILURES`` 后本场不再尝试切人，
        避免每回合都等一个切人超时；成功一次即清零计数。
        """
        from garden_pilot.ap.engine.combat.combat import SwitchTimeoutException

        if self._switching_blocked:
            return False
        try:
            self.combat.switch_to(target)
        except SwitchTimeoutException as exc:
            self._switch_failures += 1
            logger = getattr(self.combat.task, "logger", None)
            if logger is not None:
                logger.warning(
                    f"切人未确认（{self._switch_failures}/{self.MAX_CONSECUTIVE_SWITCH_FAILURES}）：{exc}；"
                    "由当前在场角色继续战斗。"
                )
            if self._switch_failures >= self.MAX_CONSECUTIVE_SWITCH_FAILURES:
                self._switching_blocked = True
                if logger is not None:
                    logger.warning("连续切人失败，本场不再切换角色，由当前在场角色继续输出。")
            return False
        self._switch_failures = 0
        return True

    def choose_opener(self, current: BaseChar) -> BaseChar:
        """只在本场第一次行动前选首发；固定配队可直接返回 require_char() 的结果。"""
        if current.defer_opening:
            target = self._pick_switch_target(current, skip_deferred=True)
            if target is not None:
                return target
        return current

    def choose_switch_target(self, current: BaseChar) -> BaseChar | None:
        """优先级最高的一组中优先选冷却已结束、最久未上场的角色，平局按槽位。"""
        if current.should_stay_on_field():
            return None
        return self._pick_switch_target(current, skip_deferred=False)

    def _cooldown_remaining(self, char: BaseChar) -> float:
        return self.combat.switch_cooldown_remaining(char)

    def _pick_switch_target(self, current: BaseChar, *, skip_deferred: bool) -> BaseChar | None:
        candidates = []
        for char in self.combat.chars:
            if char is current or (skip_deferred and char.defer_opening):
                continue
            priority = char.get_switch_priority(current_char=current)
            if priority > SwitchPriority.NO:
                on_cd = self.combat.on_switch_cooldown(char)
                remaining = self._cooldown_remaining(char) if on_cd else 0.0
                score = priority - self.SWITCH_COOLDOWN_PENALTY * remaining
                rank = (-score, on_cd, char.last_switch_in_time, char.index)
                candidates.append((rank, char))
        return min(candidates, key=lambda candidate: candidate[0])[1] if candidates else None
