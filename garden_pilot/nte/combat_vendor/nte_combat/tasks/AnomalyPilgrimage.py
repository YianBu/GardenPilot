import re
import unicodedata
from collections.abc import Callable
from datetime import datetime

from gpcore import (
    Box,
    CannotFindException,
    TaskDisabledException,
    WaitFailedException,
    og,
)

from nte_combat.combat.BaseCombatTask import BaseCombatTask, TeamSurvivalStatus
from nte_combat.tasks.BaseStaminaTask import BaseStaminaTask
from nte_combat.ui.icons import task_icon
from nte_combat.utils.game_templates import WEEKLYBOSS_ITEM


class AnomalyPilgrimage(BaseStaminaTask, BaseCombatTask):
    """Repeatedly challenge the one selected weekly dungeon within budget."""

    TASK_NAME = "异象巡礼"
    CONF_TARGET = "目标"
    CONF_DAILY_START_DAY = "每周开始运行日"
    WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
    STAMINA_COST = 60
    MAX_ENTRY_ATTEMPTS = 4
    MAX_COMBAT_RETRIES = 3
    MAX_LIST_SCROLLS = 20
    SCROLL_STEP = 12
    SCROLL_SETTLE_TIME = 0.3
    MATCH_THRESHOLD = 0.7
    REMAINING_ATTEMPTS_BOX = (0.409, 0.206, 0.668, 0.254)
    CHALLENGE_CONFIRM_BOX = (0.879, 0.860, 0.941, 0.953)
    TEAM_CONFIRM_BOX = (0.341, 0.883, 0.407, 0.973)
    REWARD_CLAIM_BOX = (0.438, 0.615, 0.595, 0.685)
    WIPE_RETRY_BOX = (0.591, 0.700, 0.685, 0.790)
    WIPE_EXIT_BOX = (0.415, 0.700, 0.503, 0.790)
    REWARD_RETRY_BOX = (0.620, 0.825, 0.750, 0.905)
    REWARD_EXIT_BOX = (0.380, 0.825, 0.499, 0.905)
    REMAINING_ATTEMPTS_RE = re.compile(r"(?<![\d.+-])([0-3])\s*/\s*3(?![\d.])")
    INFO_COMPLETED = "PilgrimageCompleted"
    CLAIM_SEARCH_TIMEOUT = 80
    CLAIM_WALK_TIMEOUT = 25
    CLAIM_ROTATE_STEPS = 8
    CLAIM_INTERACT_PANEL_TIMEOUT = 4
    CLAIM_CONFIRM_TIMEOUT = 20
    REENTER_TIMEOUT = 90
    REENTER_CONFIRM_WAIT = 6
    FIGHT_WALK_TIMEOUT = 60
    RECOVER_TIMEOUT = 40

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.TASK_NAME
        self.description = "固定挑战选定的异象巡礼副本"
        self.icon = task_icon("anomaly_pil")
        self.group_name = "体力本"
        self.group_icon = task_icon("stam")
        self.setup_config(self)

    @classmethod
    def setup_config(cls, instance: "BaseCombatTask", daily=False):
        instance.default_config.update({cls.CONF_TARGET: []})
        instance.config_type.update(
            {
                cls.CONF_TARGET: {
                    "options_available": list(WEEKLYBOSS_ITEM.list_names()),
                    "allow_duplication": True,
                },
            }
        )
        instance.config_description.update(
            {cls.CONF_TARGET: "固定挑战选定的巡礼副本（仅使用第一个目标）"}
        )
        if daily:
            instance.default_config.update({cls.CONF_DAILY_START_DAY: "周五"})
            instance.config_type.update(
                {cls.CONF_DAILY_START_DAY: {"type": "drop_down", "options": cls.WEEKDAYS}}
            )
            instance.config_description.update(
                {
                    cls.CONF_DAILY_START_DAY: "仅在所选星期至周日运行, 本周更早的日期会跳过。",
                }
            )

    def run(self):
        super().run()
        try:
            result = self.do_run()
        except TaskDisabledException:
            raise
        except Exception as error:
            # The outer runner only treats a task as failed when gpcore has an
            # Error recorded, so failures inside do_run must be logged as errors.
            self.info_set(self.INFO_COMPLETED, False)
            self.log_error("异象巡礼任务失败", error)
            self.recover_to_overworld()
            raise
        self.info_set(self.INFO_COMPLETED, result is not False)

    def do_run(self) -> bool | None:
        """Repeatedly challenge the one selected dungeon within the weekly/stamina budget."""
        today = datetime.now().astimezone().date()
        start_day = self.config.get(self.CONF_DAILY_START_DAY)
        if start_day is not None and today.weekday() < self.WEEKDAYS.index(start_day):
            return None
        try:
            target = self.resolve_target()
            self.info_set("目标", target)
            self.info_set("完成次数", 0)
            self.info_set("失败目标", [])
            completed_count = 0
            planned: int | None = None
            remaining = 0
            in_arena = False

            def enter_fixed_target() -> None:
                nonlocal planned, remaining
                self.open_target_list()
                if planned is None:
                    remaining, planned = self.plan_attempts()
                if planned:
                    self.enter_target_from_list(target)

            while True:
                if not in_arena:
                    if planned is not None and completed_count >= planned:
                        break
                    if not self.retry_full_entry(enter_fixed_target):
                        self.recover_to_overworld()
                        return False
                    if not planned:
                        self.log_info("巡礼剩余次数或体力不足, 停止任务")
                        return None
                in_arena = False
                if not self.run_target_combat(target):
                    self.log_error(f"巡礼目标挑战失败, 停止任务: {target}")
                    try:
                        self.exit_target()
                    except Exception as error:
                        self.log_warning(f"挑战失败后退出关卡异常: {error}")
                    self.recover_to_overworld()
                    return False
                if not self.claim_target_reward():
                    self.log_error("未能确认巡礼领奖成功, 停止任务")
                    self.recover_to_overworld()
                    return False
                completed_count += 1
                self.info_set("完成次数", completed_count)
                self.info_set("本周剩余次数", remaining - completed_count)
                self.info_set("消耗体力", completed_count * self.STAMINA_COST)
                if completed_count >= planned:
                    break
                # 还没打满计划次数：优先用奖励面板的“再次挑战”在副本内重开
                # 同一个副本，省去退出、地图传送和重新进入的寻路时间。
                if self.reenter_target():
                    in_arena = True
                    self.log_info(f"已在副本内再次挑战同一目标: {target}")
                    continue
                self.log_warning("再次挑战不可用, 退出后重新进入巡礼副本")
                if not self.exit_target():
                    self.log_error("未能退出巡礼关卡, 停止任务")
                    self.recover_to_overworld()
                    return False
            if not self.exit_target():
                self.log_error("未能退出巡礼关卡, 停止任务")
                self.recover_to_overworld()
                return False
            self.log_info(f"异象巡礼已完成 {completed_count} 次: {target}")
            return True
        finally:
            if og.my_app is not None:
                og.my_app.release_openvino_model("general")

    def recover_to_overworld(self) -> None:
        """Best-effort return to the overworld so later tasks start from a clean state."""
        try:
            self.ensure_main(esc=True, in_world=False, check_exit=True, time_out=self.RECOVER_TIMEOUT)
        except Exception as error:
            self.log_warning(f"未能确认返回大世界: {error}")

    def open_target_list(self) -> None:
        self.ensure_main(check_exit=True)
        self.open_f1_domain()
        self.operate_click(*self.pos.panels.f1.domain.pilgrimage, after_sleep=1.5)

    def plan_attempts(self) -> tuple[int, int]:
        """Return the weekly remaining claims and the affordable number of runs."""
        remaining = self.read_remaining_attempts()
        stamina = self.get_stamina()
        if stamina < 0:
            raise CannotFindException("无法识别巡礼可用体力")
        self.info_set("本周剩余次数", remaining)
        limit = min(remaining, stamina // self.STAMINA_COST)
        self.info_set("计划挑战次数", limit)
        self.info_set("消耗体力", 0)
        return remaining, limit

    def retry_full_entry(self, enter: Callable[[], None]) -> bool:
        for attempt in range(1, self.MAX_ENTRY_ATTEMPTS + 1):
            try:
                enter()
                return True
            except (CannotFindException, WaitFailedException) as error:
                self.log_warning(f"巡礼进入流程失败 ({attempt}/{self.MAX_ENTRY_ATTEMPTS}): {error}")
        self.log_error("未能进入巡礼关卡, 停止任务")
        return False

    def enter_target_from_list(self, target: str) -> None:
        """Travel to the selected target and confirm entry into the arena."""
        match = self.find_pilgrimage_target(target)
        _, y = match.center()
        x, _ = self.pos.panels.f1.domain.goto
        self.operate_click(x, y / self.height, after_sleep=0.5)
        self.click_traval_button(find_time_out=30)
        self.wait_in_team(time_out=300)
        self.open_anomaly_entrance()
        self.wait_click_confirm(range=self.CHALLENGE_CONFIRM_BOX)
        self.wait_click_confirm(range=self.TEAM_CONFIRM_BOX)
        self.wait_in_team(time_out=300)

    def run_target_combat(self, target: str) -> bool:
        """Retry team wipes in the arena with a fresh budget for each encounter."""
        for retry in range(self.MAX_COMBAT_RETRIES + 1):
            self.info_set("重新挑战次数", retry)
            if retry:
                self.log_info(f"重新挑战巡礼目标 {retry}/{self.MAX_COMBAT_RETRIES}: {target}")
                self.retry_target()
            status = self.fight_target_once()
            if status is not TeamSurvivalStatus.WIPED:
                return True
        return False

    def fight_target_once(self) -> TeamSurvivalStatus:
        """Walk to the encounter, verify combat began and let the combat helper take over."""
        # Loading back into the arena after “再次挑战” can take a while; keep
        # walking forward until the fight actually starts.
        self.walk_until_combat(
            direction="w", time_out=self.FIGHT_WALK_TIMEOUT, raise_if_not_found=True
        )
        return self.combat_once(wait_combat_time=60)

    def claim_target_reward(self) -> bool:
        """Open the reward panel, claim once and verify the result."""

        claim_box = self.box_of_screen(*self.REWARD_CLAIM_BOX, hcenter=True)
        if not self.open_reward_panel(claim_box):
            return False
        if not self.wait_click_confirm(
            range=self.REWARD_CLAIM_BOX, time_out=10, raise_if_not_found=False
        ):
            self.log_warning("点击领取奖励后按钮未消失")
            return False
        exit_box = self.box_of_screen(*self.REWARD_EXIT_BOX, hcenter=True)
        retry_box = self.box_of_screen(*self.REWARD_RETRY_BOX, hcenter=True)
        if not self.wait_until(
            lambda: self.find_confirm(box=exit_box) and self.find_confirm(box=retry_box),
            time_out=self.CLAIM_CONFIRM_TIMEOUT,
            settle_time=0.5,
            raise_if_not_found=False,
        ):
            self.log_warning("领取奖励后未出现退出/再次挑战按钮")
            return False
        return True

    def open_reward_panel(self, claim_box: Box) -> bool:
        """Find the boss chest, interact with it and wait for the reward panel.

        The chest can disappear from the detector while the character turns or
        walks, so keep rotating, walking and pressing F within one shared
        budget instead of abandoning the claim after a single short attempt.
        """
        timer = self.clock.timer(timeout=self.CLAIM_SEARCH_TIMEOUT)
        attempt = 0
        while not timer.expired():
            attempt += 1
            if self.find_confirm(box=claim_box):
                return True
            if self.find_interac():
                if self._interact_for_reward_panel(claim_box):
                    return True
                continue
            if self.find_boss_claim():
                self.log_info(f"发现巡礼宝箱, 前往领取 (第 {attempt} 次)")
                self.walk_to_box(
                    find_function=self.find_boss_claim,
                    time_out=self.CLAIM_WALK_TIMEOUT,
                    end_condition=self.find_interac,
                    x_threshold=0.1,
                )
                if self.find_interac() or self.find_confirm(box=claim_box):
                    if self._interact_for_reward_panel(claim_box):
                        return True
                continue
            self.log_info(f"未发现巡礼宝箱, 转身寻找 (第 {attempt} 次)")
            self.rotate_and_find(
                find=self.find_boss_claim,
                interrupt=self.find_interac,
                count=self.CLAIM_ROTATE_STEPS,
            )
            if self.find_interac() and self._interact_for_reward_panel(claim_box):
                return True
        self.log_warning("未能打开巡礼奖励面板")
        return False

    def _interact_for_reward_panel(self, claim_box: Box) -> bool:
        self.send_key("f", after_sleep=0.8)
        return bool(
            self.wait_until(
                lambda: self.find_confirm(box=claim_box),
                time_out=self.CLAIM_INTERACT_PANEL_TIMEOUT,
                settle_time=0.25,
                raise_if_not_found=False,
            )
        )

    def reenter_target(self) -> bool:
        """Restart the same target in place from the reward panel's “再次挑战” button."""
        retry_box = self.box_of_screen(*self.REWARD_RETRY_BOX, hcenter=True)
        if not self.wait_click_confirm(
            range=retry_box, time_out=10, settle_time=0.5, raise_if_not_found=False
        ):
            self.log_warning("未能点击再次挑战")
            return False
        self.log_info("已点击再次挑战, 等待重新进入巡礼关卡")
        challenge_box = self.box_of_screen(*self.CHALLENGE_CONFIRM_BOX, hcenter=True)
        team_box = self.box_of_screen(*self.TEAM_CONFIRM_BOX, hcenter=True)
        timer = self.clock.timer(timeout=self.REENTER_TIMEOUT)
        handled = 0
        quiet_since = None
        left_panel = False
        while not timer.expired():
            if self.in_combat():
                return True
            if self.find_confirm(box=challenge_box):
                handled += 1
                quiet_since = None
                self.log_info("再次挑战: 点击进入")
                self.wait_click_confirm(
                    range=self.CHALLENGE_CONFIRM_BOX,
                    time_out=8,
                    settle_time=0.5,
                    raise_if_not_found=False,
                )
                continue
            if self.find_confirm(box=team_box):
                handled += 1
                quiet_since = None
                self.log_info("再次挑战: 确认队伍")
                self.wait_click_confirm(
                    range=self.TEAM_CONFIRM_BOX,
                    time_out=8,
                    settle_time=0.5,
                    raise_if_not_found=False,
                )
                continue
            if self.is_in_team():
                if left_panel:
                    return True
                if quiet_since is None:
                    quiet_since = self.clock.now()
                elif self.clock.now() - quiet_since >= self.REENTER_CONFIRM_WAIT:
                    return True
            else:
                left_panel = True
                quiet_since = None
            self.sleep(0.3)
        self.log_warning("再次挑战后等待重新进入关卡超时")
        return handled > 0 or left_panel

    def retry_target(self) -> None:
        """Restart a wiped team in the same arena, without leaving the encounter."""
        self.wait_click_confirm(range=self.WIPE_RETRY_BOX, time_out=30)
        self.wait_in_team(time_out=300, settle_time=1)

    def exit_target(self) -> bool:
        """Exit the encounter and recover the team at the nearest map teleport."""
        wipe_box = self.box_of_screen(*self.WIPE_EXIT_BOX, hcenter=True)
        reward_box = self.box_of_screen(*self.REWARD_EXIT_BOX, hcenter=True)
        button = self.wait_until(
            lambda: self.find_confirm(box=wipe_box) or self.find_confirm(box=reward_box),
            time_out=30,
            settle_time=0.5,
        )
        if not button:
            return False
        self.wait_click_confirm(range=button)
        self.wait_in_team(time_out=300, settle_time=1)
        self.click_nearest_map_teleport()
        self.wait_in_team(time_out=300, settle_time=1)
        return True

    def read_remaining_attempts(self) -> int:
        """Wait for a readable counter in the current page."""
        box = self.box_of_screen(
            *self.REMAINING_ATTEMPTS_BOX, name="pilgrimage_remaining_attempts", hcenter=True
        )

        def find_counter():
            results = self.ocr(box=box, match=None) or []
            remaining = self.parse_remaining_attempts(" ".join(result.name for result in results))
            # A tuple keeps a valid zero truthy for wait_until.
            return (remaining,) if remaining is not None else None

        result = self.wait_until(find_counter, time_out=3, settle_time=0)
        if result is None:
            raise CannotFindException("无法识别巡礼剩余次数")
        return result[0]

    def find_pilgrimage_target(self, target: str) -> Box:
        """Match before scrolling and check the last view too."""
        prepared = WEEKLYBOSS_ITEM.get_template(target, self.height)
        if prepared is None:
            raise ValueError(f"无法读取巡礼素材: {target}")
        template, mask = prepared
        mask_function = (lambda _: mask) if mask is not None else None
        box = self.get_target_list_box()
        if template.shape[1] > box.width or template.shape[0] > box.height:
            raise ValueError(f"巡礼素材大于列表搜索区域, 请检查尺寸适配: {target}")
        self.reset_target_list(box)
        end_reached = False
        for step in range(self.MAX_LIST_SCROLLS + 1):
            match = self.find_one(
                target,
                template=template,
                box=box,
                threshold=self.MATCH_THRESHOLD,
                mask_function=mask_function,
            )
            if match is not None:
                return match
            if end_reached or step == self.MAX_LIST_SCROLLS:
                break
            end_reached = self.scroll_target_list(box, -self.SCROLL_STEP)
        raise CannotFindException(f"巡礼列表中未找到目标: {target}")

    def find_boss_claim(self):
        return self.openvino_detect(
            model="general",
            label="boss_claim",
            sync=True,
            box=self.pos.screen.main_viewport.to_box(),
            threshold=0.5,
            mask_regions=[(0.020, 0.017, 0.145, 0.240)],
        )

    def get_target_list_box(self) -> Box:
        """Keep icon matching within the authored material search region."""
        return self.pos.panels.f1.domain.search_area.to_box()

    def scroll_target_list(self, box: Box, count: int) -> bool:
        """Return whether the list stopped moving, using the existing UI helper."""
        x, y = self.pos.panels.f1.domain.scroll_area.to_box().center()
        return self.scroll_and_is_end(
            x,
            y,
            count,
            snap_box=box,
            check_box=box,
            after_sleep=self.SCROLL_SETTLE_TIME,
        )

    def reset_target_list(self, box: Box) -> None:
        """Start each search at the top, even after returning from another boss."""
        for _ in range(self.MAX_LIST_SCROLLS):
            if self.scroll_target_list(box, self.SCROLL_STEP):
                return
        raise CannotFindException("无法将巡礼列表滚动到顶部")

    def resolve_target(self) -> str:
        """Return the one selected dungeon; the old multi-target queue is no longer used."""
        names = WEEKLYBOSS_ITEM.list_names()
        if not names:
            raise ValueError("没有可用的巡礼素材, 请检查资源是否完整")
        configured = self.config.get(self.CONF_TARGET, [])
        if isinstance(configured, str):
            targets = [configured] if configured else []
        elif isinstance(configured, list):
            targets = list(configured)
        else:
            targets = []
        if not targets:
            raise ValueError("请先选择1项巡礼目标")
        if any(not isinstance(item, str) or item not in names for item in targets):
            raise ValueError("巡礼目标包含无效选项, 请重新选择")
        target = targets[0]
        if any(item != target for item in targets[1:]):
            self.log_warning(f"异象巡礼固定挑战选定的单个副本, 已忽略多余目标: {targets[1:]}")
        return target

    @staticmethod
    def parse_remaining_attempts(text: str) -> int | None:
        """Accept an unambiguous n/3 counter, including spacing and full-width text."""
        normalized = unicodedata.normalize("NFKC", text)
        counts = {
            int(match.group(1))
            for match in AnomalyPilgrimage.REMAINING_ATTEMPTS_RE.finditer(normalized)
        }
        return counts.pop() if len(counts) == 1 else None
