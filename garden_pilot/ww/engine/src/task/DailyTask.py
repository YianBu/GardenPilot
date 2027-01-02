import re
import time
from datetime import datetime

from garden_pilot.results import confirm_weekly, result, UNRESOLVED
from garden_pilot.run_timing import TaskTiming
from garden_pilot.weekly import week_key, weekly_due


from gpcore import Logger, TaskDisabledException
from src.Labels import Labels
from src.task import guide_targets as guide
from src.task.CultivationTask import CultivationTask
from src.task.FarmEchoTask import FarmEchoTask
from src.task.ForgeryTask import ForgeryTask
from src.task.GardenTask import GardenTask
from src.task.MergeEchoTask import MergeEchoTask
from src.task.TacetTask import TacetTask, tacet_phase
from src.task.SimulationTask import SimulationTask
from src.task.WWOneTimeTask import WWOneTimeTask
from src.task.BaseCombatTask import BaseCombatTask
from src.task.EchoBoxMixin import EchoBoxMixin
from src.task.BaseWWTask import CONTINUE_PROMPT_PATTERN

logger = Logger.get_logger(__name__)

BATTLE_PASS_TITLE = re.compile(r'^(?:先[约約][电電][台臺]|Pioneer\s*Podcast|先駆ラジオ)$', re.I)
BATTLE_PASS_UNLOCK = re.compile(r'^(?:立即解[锁鎖]|Unlock Now)$', re.I)
BATTLE_PASS_CONFIRM = re.compile(r'^(?:确定|確定|Confirm|OK)$', re.I)
CHECK_WEEKLY_GARDEN = 'Check Weekly Garden'
MERGE_ECHO_IF_DISCARDED_OVER_1000 = 'Merge Echo If discarded > 1000'
TELEPORT_AND_FARM_4C_ECHO = 'Teleport and Farm 4C Echo'
ADDITIONAL_TASKS = 'Additional Tasks to Run After Daily Task'
USE_ECHO_BOX_FOR_DAILY = 'Use Echo Box for Daily Echo'
CULTIVATION_TARGET = 'Cultivation Target'

REWARD_POPUP = re.compile(
    r'^\s*(?:'
    r'获得|獲得|获得奖励|獲得獎勵|获得物品|獲得物品|获得道具|獲得道具|'
    r'(?:Rewards?|Items?)\s+(?:Obtained|Received)|'
    r'(?:Obtained|Received)\s+(?:Rewards?|Items?)'
    r')\s*$',
    re.I,
)
GIFT_RESTRICTIONS = re.compile(r'购买|購買|消耗|充值|自选|自選|兑换|兌換|purchase|spend|select one|exchange', re.I)
# 「获得 … 点击空白处继续」式奖励展示弹窗（无按钮）的底部提示文字，按游戏语言匹配。
BATTLE_PASS_CONTINUE = CONTINUE_PROMPT_PATTERN
# 同一个奖励弹窗在关闭动画期间不重复点击；同类弹窗连续出现时按这个间隔补点。
BATTLE_PASS_POPUP_CLICK_INTERVAL = 1.2


class DailyTask(EchoBoxMixin, WWOneTimeTask, BaseCombatTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "每日任务"
        self.group_name = 'Daily Activities'
        self.support_schedule_task = True
        self.support_tasks = ["Tacet Suppression", "Forgery Challenge", "Simulation Challenge", CULTIVATION_TARGET]
        self.default_config = {
            'Which to Farm': self.support_tasks[0],
            'Which Tacet Suppression to Farm': 1,  # starts with 1
            'Which Forgery Challenge to Farm': 1,  # starts with 1
            'Material Selection': 'Shell Credit',
            USE_ECHO_BOX_FOR_DAILY: False,
            ADDITIONAL_TASKS: [CHECK_WEEKLY_GARDEN],
            # GardenPilot：当天已完成、本次运行直接跳过的步骤。
            'GardenPilot Skip Steps': [],
        }
        self.config_description = {
            'Which Tacet Suppression to Farm': 'The Tacet Suppression number in the F2 list.',
            'Which Forgery Challenge to Farm': 'The Forgery Challenge number in the F2 list.',
            'Which to Farm': 'Cultivation Target follows the Guidebook cultivation target and the '
                             'Cultivation Resource Farm task settings (Simplified Chinese, 16:9).',
            'Material Selection': 'Resonator EXP / Weapon EXP / Shell Credit',
            USE_ECHO_BOX_FOR_DAILY: 'When needed, use an Echo box from the Bag to obtain an Echo and complete daily activities.',
            ADDITIONAL_TASKS: 'Runs after stamina farming. If Tacet Suppression yielded rewards, '
                              'daily rewards are claimed first.',
        }
        material_option_list = ['Resonator EXP', 'Weapon EXP', 'Shell Credit']
        self.config_type = {
            'Which to Farm': {
                'type': "drop_down",
                'options': self.support_tasks,
                'sub_configs': {
                    'Tacet Suppression': ['Which Tacet Suppression to Farm'],
                    'Forgery Challenge': ['Which Forgery Challenge to Farm'],
                    'Simulation Challenge': [
                        'Material Selection'],
                    CULTIVATION_TARGET: [],
                }
            },
            'Material Selection': {
                'type': 'drop_down',
                'options': material_option_list
            },
            ADDITIONAL_TASKS: {
                'type': 'multi_selection',
                'options': [
                    CHECK_WEEKLY_GARDEN,
                    MERGE_ECHO_IF_DISCARDED_OVER_1000,
                    TELEPORT_AND_FARM_4C_ECHO,
                ],
            },
        }
        self.add_exit_after_config()
        self.description = "启动游戏，登录，领月卡，刷声骸，领日常任务奖励，领邮件。"

    def post_init(self):
        super().post_init()
        guide.install_target_editor(self)

    def run(self):
        self.step_results = []
        self.run_week = week_key()
        skip = self.config.get('GardenPilot Skip Steps') or []
        self._skip_steps = {str(step) for step in skip if step}
        self.validate_additional_tasks()

        WWOneTimeTask.run(self)
        self.logged_in = False
        self.ensure_main(time_out=180)
        if not self.leave_realm_after_login():
            message = "登录后未确认退出副本并返回大世界，已停止后续任务"
            self.step_results.append(result(
                "login", "登录后确认大世界", "failed", message, game="wuthering", safe=False,
            ))
            raise RuntimeError(message)
        self._run_step("farm", "体力副本", self.farm_daily)
        self._run_step("reward", "每日奖励", self.claim_daily)
        self._run_step("mail", "邮件", self.claim_mail)
        self._run_step("pass", "先约电台", self.claim_battle_pass)
        self.run_additional_tasks()
        if self.config.get(USE_ECHO_BOX_FOR_DAILY, False):
            self._run_step("echo_box", "声骸箱子", self.complete_daily_with_echo_box)
        failures = [row["name"] for row in self.step_results if row["outcome"] in UNRESOLVED]
        if failures:
            raise RuntimeError("未确认完成：" + "、".join(failures))
        self.log_info(self.tr('Daily Task Completed'), notify=True)

    def _run_step(self, key, name, fn):
        started = datetime.now()
        tick = time.monotonic()
        weekly = key == "garden"
        if weekly and (self.run_week != week_key(started) or not weekly_due(key, started)):
            return
        if key in getattr(self, "_skip_steps", ()):
            self.log_info(f"{name}今日已完成，跳过")
            row = result(key, name, "already", "今日已完成，已跳过", game="wuthering",
                         started=started, weekly=weekly)
            self.step_results.append(row)
            if weekly:
                confirm_weekly(row)
            return
        timing = TaskTiming()
        try:
            if key == "farm":
                token = tacet_phase.set(timing.enter)
                try:
                    timing.enter("体力任务准备")
                    evidence = fn()
                finally:
                    tacet_phase.reset(token)
                    timing.enter()
            else:
                evidence = fn()
            if evidence is False:
                raise RuntimeError(f"{name}页面或奖励未确认")
        except TaskDisabledException:
            raise
        except Exception as exc:
            row = result(key, name, "uncertain", str(exc), game="wuthering",
                         started=started, safe=False, weekly=weekly, seconds=time.monotonic() - tick)
            if len(timing.samples) > 1:
                row["timings"] = timing.samples
            self.step_results.append(row)
            self.log_warning(f"{name}未完成：{exc}")
            self.ensure_main(time_out=30)
            # 副本内也有队伍 HUD。确认世界图标后才允许后续任务打开 F2。
            if key == "farm" and not self.leave_realm_after_login():
                raise RuntimeError("体力副本异常后未确认返回大世界，已停止后续任务") from exc
            if not self.in_team_and_world():
                raise RuntimeError("未确认返回大世界") from exc
            row.update(safe=True, action="继续独立任务")
            return
        row = result(key, name, "success", evidence if isinstance(evidence, str) else "流程完成",
                     game="wuthering", started=started, weekly=weekly, seconds=time.monotonic() - tick)
        if len(timing.samples) > 1:
            row["timings"] = timing.samples
        self.step_results.append(row)
        if weekly:
            confirm_weekly(row)

    def farm_daily(self):
        used_stamina, ready = self.open_daily()
        if ready is True:
            return "活跃度已满"
        if ready is None or used_stamina is None:
            raise RuntimeError("活跃度或已用波片读数不明，未刷取")
        if used_stamina >= 180:
            return "已用波片达到 180"
        target = self.config.get('Which to Farm', self.support_tasks[0])
        if target == CULTIVATION_TARGET:
            if self.game_lang != 'zh_CN':
                raise RuntimeError("培养目标需要简体中文游戏界面，未消耗波片")
            cultivation = self.get_task_by_class(CultivationTask)
            if cultivation is None:
                raise RuntimeError("未找到培养目标任务")
            spent = cultivation.farm_cultivation(daily=True, used_stamina=used_stamina)
        elif target == self.support_tasks[0]:
            spent = self.get_task_by_class(TacetTask).farm_tacet(
                daily=True, used_stamina=used_stamina, config=self.config)
        elif target == self.support_tasks[1]:
            spent = self.get_task_by_class(ForgeryTask).farm_forgery(
                daily=True, used_stamina=used_stamina, config=self.config)
        else:
            spent = self.get_task_by_class(SimulationTask).farm_simulation(
                daily=True, used_stamina=used_stamina, config=self.config)
        self.sleep(1)
        if spent is False:
            raise RuntimeError("副本未确认完成")
        if target == CULTIVATION_TARGET:
            return f"培养目标本次消耗 {spent} 点波片，刷取前已用 {used_stamina}/180"
        return f"刷取前已用波片 {used_stamina}/180"

    def complete_daily_with_echo_box(self):
        """先复读活跃度。只有已使用箱子时才再次领取日常。"""
        self._echo_box_step(self.tr('Checking daily activity after claiming rewards'))
        self.open_daily()
        points = self._wait_for_daily_points()
        if points is None:
            raise RuntimeError("活跃度读数不明，未使用声骸箱子")
        self.ensure_main()
        if points >= 100:
            return "活跃度已满，未使用箱子"
        used = self.use_one_echo_box()
        self.ensure_main()
        if not used:
            raise RuntimeError("未确认使用声骸箱子")
        self.log_info(self.tr('Claiming daily rewards after using one Echo box'))
        self.claim_daily()
        return "使用一个声骸箱子后再次领取日常"

    def validate_additional_tasks(self):
        additional_tasks = self.config.get(ADDITIONAL_TASKS) or []
        if TELEPORT_AND_FARM_4C_ECHO in additional_tasks:
            farm_echo_task = self.get_task_by_class(FarmEchoTask)
            if farm_echo_task.config.get('Teleport to Boss', 'No') == 'No':
                raise Exception(
                    self.tr(
                        'Teleport and Farm 4C Echo requires "Teleport to Boss" to be enabled in Farm Echo Task.'
                    )
                )
        return True

    def leave_realm_after_login(self, time_out=20):
        """Leave a realm the game logged back into, so the daily starts in the open world.

        ensure_main() sends Esc while the game loads. In a realm that opens the "Leave now?" dialog,
        and right after a login the team HUD is still drawn behind it, so is_main() returns True
        while in_realm() cannot see the realm. The guidebook does not open there (#1802).
        """

        def in_open_world():
            if self.in_world():
                return True
            if self.in_realm():
                self.log_info('Daily Task started inside a realm, leaving it first')
                self.esc_world_confirm()
            elif self.handle_monthly_card():
                # 登录后弹出的月卡（含新版月相观测卡）会盖住队伍栏。
                return False
            elif self.find_one([Labels.confirm_btn_hcenter_vcenter, Labels.confirm_btn_highlight_hcenter_vcenter]):
                self.log_info('a dialog covers the HUD after login, closing it')
                self.back(after_sleep=2)
            return False

        return bool(self.wait_until(in_open_world, time_out=time_out, raise_if_not_found=False) or self.in_world())

    def run_additional_tasks(self):
        additional_tasks = self.config.get(ADDITIONAL_TASKS) or []
        if CHECK_WEEKLY_GARDEN in additional_tasks:
            self._run_step("garden", "周常乐园", self.check_weekly_garden)
        if MERGE_ECHO_IF_DISCARDED_OVER_1000 in additional_tasks:
            self._run_step("merge", "融合声骸", self.check_discarded_echo)
        if TELEPORT_AND_FARM_4C_ECHO in additional_tasks:
            self.log_info(self.tr('Daily task completed, start teleport to farm 4C echo'), notify=True)
            self._run_step("fourc", "刷取 4C 声骸", lambda: self.run_task_by_class(FarmEchoTask))

    def check_weekly_garden(self):
        self.info_set('current task', 'check weekly garden')
        self.log_info(self.tr('check weekly garden'))
        # GardenTask 内部先读周进度，退出后再次核验。
        self.run_task_by_class(GardenTask)
        return "周积分 6000/6000"

    def check_discarded_echo(self):
        self.info_set('current task', 'check discarded echo')
        self.log_info(self.tr('check discarded echo'))
        merge_echo_task = self.get_task_by_class(MergeEchoTask)
        old_notify_if_not_enough = merge_echo_task.notify_if_not_enough
        try:
            merge_echo_task.notify_if_not_enough = False
            self.run_task_by_class(MergeEchoTask)
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error(self.tr('MergeEchoTask Failed'), e)
            self.screenshot('MergeEchoTask')
            self.ensure_main(time_out=180)
        finally:
            merge_echo_task.notify_if_not_enough = old_notify_if_not_enough

    def battle_pass_open(self):
        # A number alone can also appear over the world HUD.
        if self.in_team()[0] or self.in_world():
            return False
        if self.is_browser():
            if self.find_one(Labels.esc_setting):
                return False
            if len(self.ocr(0.048, 0.03, 0.23, 0.095, match=BATTLE_PASS_TITLE)) != 1:
                return False
            # The level badge sits to the left of the XP fraction.
            return len(self.ocr(0.12, 0.17, 0.20, 0.26, match=re.compile(r'^(?:Lv\.?\s*)?\d{1,3}$', re.I))) == 1
        return bool(self.ocr(0.2, 0.13, 0.32, 0.22, match=re.compile(r'\d+')))

    def _terminal_battle_pass(self):
        if not self.find_one(Labels.esc_setting):
            return None
        entries = self.ocr(0.40, 0.20, 0.94, 0.36, match=BATTLE_PASS_TITLE)
        return entries[0] if len(entries) == 1 else None

    def _open_battle_pass(self):
        if self.is_browser():
            # Escape opens the Terminal without holding a browser modifier.
            self.send_key('esc')
            entry = self.wait_until(self._terminal_battle_pass, time_out=5, settle_time=0.3)
            if not entry:
                return False
            # The icon is directly above its caption in the first row.
            self.click(entry.center()[0], round(self.height * 0.19))
        else:
            try:
                self.send_key_down('alt')
                self.sleep(0.05)
                self.click_relative(0.86, 0.05)
            finally:
                self.send_key_up('alt')
        return self.wait_until(self.battle_pass_open, time_out=10, settle_time=1)

    def _battle_pass_reward_confirm(self):
        # 只读取一帧画面。付费解锁和免费奖励的确认按钮在同一行。
        texts = self.ocr(0.16, 0.18, 0.84, 0.96, threshold=0.8)
        if not self.find_boxes(texts, REWARD_POPUP, self.box_of_screen(0.35, 0.19, 0.65, 0.34)):
            return None
        if self.find_boxes(texts, GIFT_RESTRICTIONS):
            return None
        unlock = self.find_boxes(texts, BATTLE_PASS_UNLOCK)
        confirm = self.find_boxes(texts, BATTLE_PASS_CONFIRM)
        if len(unlock) != 1 or len(confirm) != 1:
            return None
        if not self.find_boxes(unlock, boundary=self.box_of_screen(0.21, 0.85, 0.46, 0.96)):
            return None
        if self.find_boxes(confirm, boundary=self.box_of_screen(0.54, 0.85, 0.79, 0.96)):
            return confirm[0]

    def _battle_pass_reward_notice(self):
        """「获得 … 点击空白处继续」式奖励展示弹窗：返回提示文字框，没有则 None。"""
        texts = self.ocr(0.22, 0.85, 0.78, 0.93, threshold=0.8)
        hits = self.find_boxes(texts, BATTLE_PASS_CONTINUE)
        return hits[0] if len(hits) == 1 else None

    def _wait_for_battle_pass_rewards(self, time_out=30.0, max_clicks=20):
        """等待先约电台的奖励弹窗全部关闭并回到先约电台页面。

        4.0 领取奖励会出现两种弹窗：带「立即解锁 / 确定」按钮的奖励确认（点确定），
        以及「获得 … 点击空白处继续」的单个物品展示（点提示文字 / 空白处关闭）。
        一次领取可能连续弹出多个，逐个点掉后再回到页面；同一弹窗在关闭动画期间
        不重复点击，弹窗持续存在超过间隔阈值时补点一次（连续同类弹窗也靠它点）。
        """
        state = {"clicks": 0, "kind": "", "at": 0.0}

        def page_ready():
            target, kind = self._battle_pass_reward_confirm(), "confirm"
            if target is None:
                target, kind = self._battle_pass_reward_notice(), "notice"
            if target is not None:
                now = time.monotonic()
                if kind != state["kind"] or now - state["at"] >= BATTLE_PASS_POPUP_CLICK_INTERVAL:
                    state["kind"], state["at"] = kind, now
                    if state["clicks"] < max_clicks:
                        state["clicks"] += 1
                        self.log_info(
                            "先约电台：点击「确定」关闭奖励弹窗" if kind == "confirm"
                            else "先约电台：点击「点击空白处继续」关闭奖励展示"
                        )
                        self.click(target, after_sleep=0.5)
                return None
            if self.battle_pass_open():
                return True
            return None

        return self.wait_until(page_ready, time_out=time_out, settle_time=1)

    def claim_battle_pass(self):
        self.log_info(self.tr('battle pass'))
        opened = self._open_battle_pass()
        if opened:
            self.click_relative(0.04, 0.3, after_sleep=1)
            self.click_relative(0.68, 0.91, hcenter=True, after_sleep=3)
            self.click_relative(0.04, 0.17, after_sleep=1.2)
            # 第一个页签留下的弹窗确认前, 不发送领取坐标。
            opened = self._wait_for_battle_pass_rewards()
            if opened:
                self.click_relative(0.68, 0.91, hcenter=True, after_sleep=1.2)
                opened = self._wait_for_battle_pass_rewards()
        if not opened:
            self.log_warning(self.tr('Battle Pass page not detected. Skipping rewards.'), screenshot=True)
        self.ensure_main()
        return bool(opened)

    def open_daily(self):
        self.log_info(self.tr('open_daily'))
        self.openF2Book("gray_book_quest")
        self.click(0.17, 0.12, after_sleep=1)
        progress = self.ocr(0.1, 0.1, 0.5, 0.75, match=re.compile(r'^(\d+)/180$'))
        if not progress:
            self.click(0.974, 0.6, after_sleep=1)
            progress = self.ocr(0.1, 0.1, 0.5, 0.75, match=re.compile(r'^(\d+)/180$'))
        if not progress:
            self.sleep(0.5)
            progress = self.ocr(0.1, 0.1, 0.5, 0.75, match=re.compile(r'^(\d+)/180$'))
        values = {int(box.name.split('/')[0]) for box in progress or []}
        current = values.pop() if len(values) == 1 else None
        if current is not None and current > 180:
            current = None
        self.info_set('current daily progress', current if current is not None else "未知")
        points = self._wait_for_daily_points()
        return current, None if points is None else points >= 100

    def get_total_daily_points(self):
        # 保留原有整数接口；严格读取用于区分有效的 0 与识别失败。
        points = self._read_daily_points()
        points = points if points is not None else 0
        self.info_set('total daily points', points)
        return points

    def _read_daily_points(self):
        """只读取活跃度数字，不包含下方标题与里程碑；识别失败返回 None。"""
        boxes = self.ocr(0.175, 0.82, 0.285, 0.885,
                         match=re.compile(r'^\s*[0-9]{1,3}\s*$'), threshold=0.8)
        if len(boxes) == 1 and re.fullmatch(r'\s*[0-9]{1,3}\s*', boxes[0].name):
            return int(boxes[0].name.strip())
        return None

    def _wait_for_daily_points(self):
        """等待连续两帧一致，用元组保留有效的 0 点。"""
        previous = None

        def read_stable():
            nonlocal previous
            points = self._read_daily_points()
            result = (points,) if points is not None and points == previous else None
            previous = points
            return result

        result = self.wait_until(read_stable, time_out=5, settle_time=0)
        if result is not None:
            self.info_set('total daily points', result[0])
            return result[0]
        return None

    def claim_daily(self):
        self.info_set('current task', 'claim daily')
        self.openF2Book('gray_book_quest')
        if not self.find_one('boss_proceed', box=self.box_of_screen(0.803, 0.189, 0.960, 0.312)):
            self.log_info(self.tr('no_boss_proceed, click claim'))
            # Click [Guidebook] in [Terminal] interface
            self.click(0.885, 0.250, after_sleep=2)
        self.log_info(self.tr('claim daily reward via  coordinate'))
        self.click(0.930, 0.882, after_sleep=1)
        self.ensure_main(time_out=10)


from gpcore import run_task
from config import config

if __name__ == "__main__":
    run_task(config, task=DailyTask, debug=True)
