from contextvars import ContextVar

from gpcore import Logger
from gpcore.task.exceptions import WaitFailedException
from src.task import guide_targets as guide
from src.task.BaseCombatTask import BaseCombatTask, CharRevivedException
from src.task.WWOneTimeTask import WWOneTimeTask

logger = Logger.get_logger(__name__)
# 培养目标会复用同一执行器中的无音区任务，计时只跟随当前调用链。
tacet_phase = ContextVar("tacet_phase", default=lambda name: None)


class TacetTask(WWOneTimeTask, BaseCombatTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.description = "自动刷取凝素领域，直到结晶波片用尽。"
        self.name = "凝素领域"
        self.group_name = 'Daily Activities'
        self.support_schedule_task = True
        default_config = {
            'Which Tacet Suppression to Farm': 1,  # starts with 1
        }
        self.structure = [1, 4, 5, 5, 7]
        self.total_number = sum(self.structure)
        # 敌人被击杀后锁定图标消失，重锁失败超过该秒数即判定战斗结束；
        # 10 秒会在每场战斗结束后空等约 6 秒。
        self.target_enemy_time_out = 4
        default_config.update(self.default_config)
        self.config_description = {
            'Which Tacet Suppression to Farm': 'The Tacet Suppression number in the F2 list.',
        }
        self.default_config = default_config
        self.door_walk_method = {  # starts with 0
            0: [],
            1: [],
            2: [],
            3: [],
            4: [],
            5: [],
            6: [],
            7: [],
            8: [],
            9: [],
            10: [["a", 0.3]],
            11: [["d", 0.6]],
            12: [["a", 1.5], ["w", 3], ["a", 2.5]],
        }
        self.stamina_once = 60

    def post_init(self):
        super().post_init()
        guide.install_target_editor(self)

    def run(self):
        super().run()
        self.ensure_main(time_out=180)
        self.wait_in_team_and_world(esc=True)
        self.farm_tacet()

    def farm_tacet(self, daily=False, used_stamina=0, config=None, max_recovery_retries=3,
                   open_entry=None, enter_tacet=None, entry_page_open=False):
        """Farm Tacet Suppression until stamina runs out.

        open_entry/enter_tacet let other tasks reuse this loop from another page:
        open_entry() must show the stamina bar, enter_tacet() must open the team screen.
        Both default to the F2 Tacet list selected by config.
        entry_page_open means the caller already left open_entry's page on screen for
        the first check (CultivationTask just located the row there); recovery
        re-entries still call open_entry().
        """
        if config is None:
            config = self.config
        if daily:
            must_use = 180 - used_stamina
        else:
            must_use = 0
        stamina_spent = 0
        self.info_incr('used stamina', 0)
        recovery_retries = 0
        phase = tacet_phase.get()
        self.realm_entry_at_heal_point = False
        entry_page_ready = bool(entry_page_open and open_entry is not None)
        while True:
            phase("副本入口与波片核对")
            self.sleep(1)
            if open_entry is None:
                self.openF2Book("gray_book_boss")
                current, back_up, total = self.get_stamina()
                if current == -1:
                    self.click_relative(0.04, 0.4, after_sleep=1)
                    current, back_up, total = self.get_stamina()
            elif entry_page_ready:
                # 培养目标页刚定位到无音区行，页面已显示波片栏，不必关书重开。
                entry_page_ready = False
                current, back_up, total = self.get_stamina()
                if current == -1:
                    open_entry()
                    current, back_up, total = self.get_stamina()
            else:
                open_entry()
                current, back_up, total = self.get_stamina()
            if total < self.stamina_once:
                self.not_enough_stamina()
                return stamina_spent

            if enter_tacet is None:
                self.open_boss_book('wuyin')
                number = config.get(guide.TACET, 1)
                if self.game_lang == 'zh_CN' and abs(self.width / max(1, self.height) - 16/9) <= .02:
                    if not self._enter_guide_target(number):
                        return stamina_spent
                else:
                    self.teleport_to_tacet(number - 1)
            else:
                enter_tacet()
            self.click_team_challenge()
            while True:
                phase("等待副本加载")
                self.wait_in_team_and_world(time_out=120)
                try:
                    self.clear_tacet_and_reach_reward()
                except CharRevivedException:
                    recovery_retries += 1
                    if recovery_retries >= max_recovery_retries:
                        self.log_info(self.tr('farm_tacet: exceeded recovery retries ({max_recovery_retries}), stop farming').format(max_recovery_retries=max_recovery_retries),
                                      notify=True)
                        return stamina_spent
                    self.log_info(self.tr('farm_tacet: death recovered, re-enter from F2 book'))
                    self.realm_entry_at_heal_point = True  # 恢复后站在信标上, 从 F2 直接进本
                    break
                phase("确认领奖面板")
                self.pick_f(handle_claim=False)
                # 连续新帧确认领奖面板，加载或短暂误识别时不按 Esc、不消耗波片。
                self.wait_until(self.has_claim_stamina, time_out=5, settle_time=0.3, raise_if_not_found=True)
                phase("消耗波片与结算")
                can_continue, used = self.use_stamina(once=self.stamina_once, must_use=must_use)
                stamina_spent += used
                self.info_incr('used stamina', used)
                if not can_continue:
                    phase("返回大世界")
                    self.sleep(2)
                    self.click_relative(0.365, 0.853, hcenter=True)
                    self.wait_in_team_and_world(time_out=120)
                    return stamina_spent
                phase("重新挑战")
                self.rechallenge_tacet()
                must_use -= used

    def retarget_end_marker(self):
        """失锁本身不是胜利。只在副本 HUD 上确认无敌方血条、无复活弹窗的宝箱。"""
        if not self.in_realm() or self.check_health_bar() or self.find_one('revive_confirm_hcenter_vcenter', threshold=.8):
            return None
        return self.find_treasure_icon()

    def clear_tacet_and_reach_reward(self):
        phase = tacet_phase.get()
        phase("副本战斗")
        self.combat_once(target=True)
        try:
            phase("接近并核对奖励")
            self.walk_to_treasure()
        except WaitFailedException:
            phase("复核战斗状态")
            if not self.in_realm() or not self.wait_combat(target=True, time_out=5, raise_if_not_found=False):
                raise
            logger.info("Tacet reward is unavailable and combat is still active. Resuming in the same arena.")
            phase("副本续战")
            self.combat_once(target=True, wait_combat_time=5)
            phase("接近并核对奖励")
            self.walk_to_treasure()

    def rechallenge_tacet(self):
        # 把原先 2 秒结算等待计入识别窗口，避免刚消耗波片就点到过渡页。
        button = self.wait_rechallenge_button((0.54, 0.81, 0.72, 0.90), time_out=5)
        self.click(button, after_sleep=0.2)
        self.wait_click_skip_dialog_confirm()

    def not_enough_stamina(self, back=True):
        self.log_info(self.tr('used all stamina'))
        if back:
            self.back(after_sleep=1)

    def _enter_guide_target(self, number):
        if type(number) is not int or not 1 <= number <= self.total_number:
            self.log_warning(f'无音区序号无效（{number}），跳过本次无音区')
            self.back(after_sleep=1)
            return False
        self.info_set('Teleport to Tacet Suppression', number)
        for attempt in range(2):
            if attempt:
                self.openF2Book('gray_book_boss')
                self.open_boss_book('wuyin')
            try:
                guide.GuideRows.select(self, number)
            except guide.TargetNotFound:
                state = 'not_found'
            except WaitFailedException:
                # A locked map may have no travel feature, inspect its message.
                state = guide.tacet_destination(self)
            else:
                state = guide.tacet_destination(self)
            if state == 'team':
                return True
            self.screenshot(f'Tacet_{number}_{state}')
            guide.return_to_world(self, f'无音区 {number} 未能确认编队')
            if state == 'locked':
                break
        return False

    def teleport_to_tacet(self, index):
        self.info_set('Teleport to Tacet Suppression', index)
        if not 0 <= index < self.total_number:
            raise IndexError(self.tr('Index out of range, max is {total_number}').format(total_number=self.total_number))
        return self.click_on_book_target(index + 1, self.total_number, self.structure)
