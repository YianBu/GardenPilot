"""希尔伯特旅馆独立实验入口。"""
from garden_pilot.sp.engine.daily_flow.reconnect import monotonic

from garden_pilot.sp.engine import task_settings
from garden_pilot.sp.engine.daily_flow import stop_outcome
from garden_pilot.sp.engine.tasks.CombatTask import TIMEOUT, CombatTask
from garden_pilot.sp.engine.daily_flow.modules import (
    combat, hotel_bail, hotel_difficulty, hotel_fight, hotel_reward_pick, hotel_roster, hotel_strategy, hotel_policy,
    hotel_special,
)
from garden_pilot.sp.engine.daily_flow.modules.hotel import (
    CFG_POLICY, CFG_RETURN_HOME, CFG_WEEKLY_TARGET, CFG_WEEK_ALREADY_REACHED, FALLBACK_HOME, FALLBACK_SAVED,
    GO_ON_NOTE, HAND_NOTE, POLICY_DAILY, POLICY_OFF, POLICY_WEEKLY, run_hotel,
)
from garden_pilot.sp.engine.daily_flow.modules.hotel_free import (
    CFG_FREE, INFO_PROGRESS, INFO_WEEKLY, WEEKLY_DONE_STATES, WEEKLY_MAX, parse_weekly_progress,
)
from garden_pilot.sp.engine.daily_flow.modules.hotel_perks import CFG_PERKS
from garden_pilot.sp.engine.daily_flow.modules.hotel_progress import HotelRound
from garden_pilot.sp.engine.daily_flow.modules.hotel_reward import BUTTONS, MIN_COST
from garden_pilot.sp.engine.daily_flow.reward_budget import shared_resource

CFG_RUN_COUNT = '刷取次数'
HOTEL_TIMEOUT = '旅馆任务达到总超时'


class HotelTask(CombatTask):
    evidence = (('旅馆停止前证据', '停止前证据'), ('旅馆重试', '旅馆重试'), *CombatTask.evidence)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '希尔伯特旅馆（实验）'
        self.description = '实验功能。从大世界任何地方开始，支持循环刷取、四层速刷与可选宝箱领奖。按住 F10 停止。'
        self.instructions = ('实验功能，宝箱领奖与四层速刷默认关闭。在大世界任何地方都能启动，停在别的页面会先退出来；请别停在选人页启动，避免登记到错误难度。'
                             '「旅馆自动选人」默认关闭，开启后所选难度还没配队时自动选：主控灰姑娘，再配击破、生存、辅助各一名，先看练度再看优先级；配过的队伍不改。'
                             '按设置选择层级和难度，优先走战斗门，并按主控与流派智能选择催化剂、'
                             '礼宾卡、随机事件和免费纪念品。补给房里先回血，再用本局的入住招待券买东西，认不准或买不起就直接去下一间。'
                             '识别到退房结算页后退出，不重新挑战。'
                             '开启宝箱领奖时按弹窗右上角的实时精力自动选倍率：≥120 双倍 120、60~119 单倍 60、<60 放弃；中途房放弃后退出本局（住宿中止），末房放弃后照常退房结算。'
                             '实在无法继续时按 Esc 点「保留进度」并退回大世界，由运行方改跑当日普通历练；保留进度和退回大世界都失败时判定失败。'
                             '走不进下一扇门时停手等 3 分钟，手动走进去再松开键盘鼠标，就自动接着打。'
                             '窗口失焦、遮挡、手动操作或按住 F10 时停止并松开按键。')
        for option in (combat.SINGLE, combat.FINISH, combat.OPTIONAL['dodge'], '大招 Q', '技能 E'):
            self.default_config.pop(option, None)
        hotel_difficulty.configure(self)
        hotel_reward_pick.configure(self)
        hotel_roster.configure(self)
        hotel_policy.configure(self)
        self.default_config[CFG_RUN_COUNT] = 1
        self.default_config[CFG_FREE] = True
        self.default_config[CFG_PERKS] = True
        self.config_type[CFG_RUN_COUNT] = {'min': 1, 'max': 99}
        self.default_config[hotel_special.CFG_CLAIM_REWARD] = False
        self.default_config[hotel_special.CFG_REWARD_MULT] = hotel_special.REWARD_MULT_SINGLE
        self.config_type[hotel_special.CFG_REWARD_MULT] = {
            'type': 'drop_down',
            'options': list(hotel_special.REWARD_MULT_OPTIONS),
        }
        self.default_config[hotel_special.CFG_FOUR_FLOOR] = False
        # GardenPilot：每日主任务替代策略与周常进度（关闭时保持原手动/循环刷取行为）。
        self.default_config[CFG_POLICY] = POLICY_OFF
        self.config_type[CFG_POLICY] = {'type': 'drop_down', 'options': [POLICY_OFF, POLICY_WEEKLY, POLICY_DAILY]}
        self.default_config[CFG_WEEKLY_TARGET] = WEEKLY_MAX
        self.config_type[CFG_WEEKLY_TARGET] = {'min': 0, 'max': WEEKLY_MAX}
        self.default_config[CFG_WEEK_ALREADY_REACHED] = False
        self.default_config[CFG_RETURN_HOME] = False
        # 旅馆沿用专用的闪避开关和识别适配；普攻、格挡、闪避默认开启，开场锁敌默认关闭。
        self.default_config[hotel_fight.DODGE] = True
        self.default_config[hotel_strategy.CFG_SMART_CARDS] = True
        self.default_config[combat.OPTIONAL['parry']] = True
        self.default_config['总超时（秒）'] = 1800
        self.config_type['总超时（秒）'] = {'min': 60, 'max': 5400}
        self._hotel_deadline = None
        self.arrange_settings()

    def arrange_settings(self):
        descriptions = getattr(self, 'config_description', {})
        moved = {key: descriptions[key] for key in (
            hotel_roster.CFG_LINEUP, hotel_roster.CFG_AUTO_REGISTER, hotel_policy.TRACK, hotel_policy.WISHLIST)
            if key in descriptions}
        task_settings.arrange(
            self, [hotel_difficulty.LEVEL, hotel_difficulty.MODE, hotel_roster.CFG_AUTO_ROSTER, hotel_policy.MODE,
                   CFG_POLICY],
            [CFG_RUN_COUNT, CFG_PERKS, CFG_FREE, hotel_special.CFG_CLAIM_REWARD, hotel_special.CFG_REWARD_MULT,
             hotel_special.CFG_FOUR_FLOOR, CFG_RETURN_HOME, CFG_WEEKLY_TARGET, CFG_WEEK_ALREADY_REACHED,
             hotel_roster.CFG_LINEUP, hotel_roster.CFG_ELEMENT, hotel_roster.CFG_STYLE,
             hotel_roster.CFG_AUTO_REGISTER, hotel_strategy.CFG_SMART_CARDS, hotel_policy.TRACK,
             hotel_policy.WISHLIST, combat.ATTACK, combat.LOCK_ONCE, combat.OPTIONAL['parry'],
             hotel_fight.DODGE, hotel_reward_pick.CFG_PICKS, TIMEOUT],
            descriptions={
                **combat.DESCRIPTIONS,
                hotel_roster.CFG_AUTO_ROSTER: '默认关闭。没配过队时自动选：主控灰姑娘，队友看练度和优先级。',
                hotel_policy.MODE: '牌名不全或不在现行表时选中间。',
                CFG_POLICY: '关闭＝手动刷取；周常＝达标（功绩 3000 且领完每周报酬）前替代每日历练；周常+日常＝达标后仍每天跑旅馆。',
                CFG_PERKS: '打完攒的会员印章自动加点，不花别的货币',
                CFG_FREE: '最后一轮退房后只领每周报酬和积分兑换，会员特权单独设置。',
                CFG_RUN_COUNT: '连续刷取次数（1~99），1 只刷一轮；中途停机则终止。',
                hotel_special.CFG_CLAIM_REWARD: '开启后按实时精力自动领取 5/12、12/12 宝箱（消耗精力）。',
                hotel_special.CFG_REWARD_MULT: '领奖倍率已改为按弹窗实时精力自动选择（≥120 双倍 120、60~119 单倍 60、<60 放弃），本项仅兼容旧配置。',
                hotel_special.CFG_FOUR_FLOOR: '开启后在第四层精英房（5/12）自动结束本局。',
                CFG_RETURN_HOME: '退房/中止后自动退回大世界，供后续任务从大世界开始。',
                CFG_WEEKLY_TARGET: '每周报酬功绩进度目标，默认 3000。',
                CFG_WEEK_ALREADY_REACHED: '本周已达标（由运行方按周状态写入）。',
                hotel_roster.CFG_LINEUP: '按 1~4 号位填写角色名，留空则自动选人。',
                hotel_roster.CFG_AUTO_REGISTER: '关闭后选完人停在「选择角色」页。',
                hotel_policy.TRACK: '输出优先时按此流派匹配。',
                hotel_policy.WISHLIST: '逗号分隔，优先于流派和通用策略。',
                hotel_fight.DODGE: '核对战斗中的中央 Shift 和闪避提示。',
                hotel_reward_pick.CFG_PICKS: '登记前在住宿激励里清空并选择这两个通关奖励；按层级分别配置，未配置或当前难度不到自选起始档时跳过。',
            },
            tips={
                **combat.TIPS, **moved,
                hotel_difficulty.LEVEL: '停在某个层级的登记页或房间里启动时，就打那个层级。',
                hotel_difficulty.MODE: '最高-X 最低降到难度 I。',
                CFG_POLICY: '周常模式下每周首次达标后记录达标日，次日（若配置了重案回顾）为不打旅馆的重案回顾日。',
                CFG_RUN_COUNT: '打赢、按设置处理完宝箱并确认退出后，才算一轮并开始下一局；否则停在本局。',
                hotel_special.CFG_CLAIM_REWARD: '开启后在 5/12 与 12/12 自动靠近紫色宝箱「住宿激励」按 F，按弹窗实时精力自动选单倍（60）或双倍（120）领取；中途房精力不足单倍时放弃领奖并退出本局（住宿中止），末房精力不足时放弃后照常退房结算。',
                hotel_special.CFG_REWARD_MULT: '自动领奖不再使用固定倍率：余额≥120 双倍（120），60~119 单倍（60），不足 60 放弃。',
                hotel_special.CFG_FOUR_FLOOR: '开启后在第四层打完精英房（5/12）自动结束：开了领奖则领完再退，没开直接退出。',
                CFG_RETURN_HOME: '周常/周常+日常接管模式固定开启；关闭时停在旅馆大厅或登记页。',
                hotel_fight.DODGE: combat.TIPS[combat.OPTIONAL['dodge']],
                hotel_reward_pick.CFG_PICKS: '格式：{"辉煌岁月": ["荒岛生存记", "莫戈街惨案"]}；辉煌岁月从难度 IV、窃语与秘辛/摩登时代从难度 III 起才会自选。',
            })

    def describe(self, outcome, info, run):
        return stop_outcome.hotel_result(self.name, outcome, info, run)

    def run(self):
        # WGC 可能在任务排队期间换过交互实例，首次输入前重新标记绑定。
        self.executor.interaction.on_run()
        return super().run()

    def check_exit_policy(self):
        super().check_exit_policy()
        if self._hotel_deadline is not None and monotonic() >= self._hotel_deadline:
            raise RuntimeError(HOTEL_TIMEOUT)

    def task_journal(self, journal):
        return journal.for_module('hotel') if self.config.get(hotel_special.CFG_CLAIM_REWARD) is True else journal

    def shared_short(self):
        """要领奖而共享精力额度已不够一箱（单倍 60）时的原因：不为领不了的奖励再开一轮。"""
        shared = shared_resource(self, 'energy') if self.config.get(hotel_special.CFG_CLAIM_REWARD) is True else None
        return shared.exhausted(MIN_COST) if shared is not None else ''

    def _reached(self, target, reached_before):
        """本次跑完后本周是否已达标：功绩进度达到目标且每周报酬已领完。"""
        if reached_before:
            return False
        value = parse_weekly_progress(str(self.info.get(INFO_PROGRESS) or ''))
        weekly = str(self.info.get(INFO_WEEKLY) or '')
        return value is not None and value >= target and weekly in WEEKLY_DONE_STATES

    def _recover_timeout(self, native, lease, journal, error):
        """总超时等异常停下后，仍尝试保留进度并退回大世界。"""
        self._hotel_deadline = monotonic() + 240
        reason = str(error)
        self.info_set('旅馆停止', reason)
        try:
            sample = hotel_bail.make_sample(self, native, lease, journal)
            how = hotel_bail.save_and_home(
                self, native, lease, journal, sample, in_run=True,
                note=lambda text: self.info_set('旅馆兜底步骤', text))
        except Exception as bail_error:  # noqa: BLE001
            self.info_set('旅馆兜底失败', str(bail_error))
            return f'旅馆未能继续：{reason}；保留进度和退回大世界都失败（{bail_error}）'
        self.info_set('旅馆兜底', FALLBACK_SAVED if how == 'saved' else FALLBACK_HOME)
        if how == 'saved':
            return f'旅馆未能继续：{reason}；已保留进度并退回大世界'
        return f'旅馆未能继续：{reason}；已退回大世界'

    def _return_home(self, native, lease, journal, message, *, skipped=False):
        """本任务结束后退回大世界（接管模式 / 设置要求时）；回不去标记兜底失败。"""
        self._hotel_deadline = monotonic() + 180
        try:
            sample = hotel_bail.make_sample(self, native, lease, journal)
            hotel_bail.go_home(self, native, lease, journal, sample)
        except Exception as error:  # noqa: BLE001
            self.info_set('旅馆兜底失败', str(error))
            if skipped:
                return f'旅馆已跳过，但未能退回大世界：{error}'
            return f'旅馆已完成，但未能退回大世界：{error}'
        return message + '已退回大世界。'

    def run_flow(self, native, lease, journal):
        policy = str(self.config.get(CFG_POLICY, POLICY_OFF) or POLICY_OFF)
        guide = policy in (POLICY_WEEKLY, POLICY_DAILY)
        total = 1 if guide else max(1, min(99, int(self.config.get(CFG_RUN_COUNT, 1) or 1)))
        timeout = int(self.config['总超时（秒）'])
        target = int(self.config.get(CFG_WEEKLY_TARGET, WEEKLY_MAX) or WEEKLY_MAX)
        reached_before = self.config.get(CFG_WEEK_ALREADY_REACHED, False) is True
        last_result = ''
        completed = 0
        perks_failed = False
        opened_extra = False   # 续上一次保留进度后，是否已经再开过一把新的
        try:
            while True:
                idx = completed + 1
                if not guide and idx > 1 and (why := self.shared_short()):
                    return f'已完成 {completed}/{total} 轮旅馆（末轮：{last_result}）；{why}，不再开下一轮。'
                self._hotel_deadline = monotonic() + timeout
                if not guide:
                    self.info_set('旅馆轮次', f'{idx}/{total}')
                receipt = HotelRound(collect_free=self.config.get(CFG_FREE, True) is True,
                                     between_rounds=idx > 1, perks_failed=perks_failed)
                try:
                    last_result = run_hotel(self, native, lease, journal, receipt)
                except RuntimeError as error:
                    if str(error) != HOTEL_TIMEOUT:
                        raise
                    return self._recover_timeout(native, lease, journal, error)
                if receipt.entry_short is not None:
                    if completed:
                        last_result = f'已完成 {completed}/{max(total, idx)} 轮旅馆，{last_result}'
                    else:
                        self.info_set('旅馆跳过', last_result)
                    return self._return_home(native, lease, journal, last_result, skipped=True)
                perks_failed = receipt.perks_failed
                if not receipt.complete:  # 没打赢、中途放弃或兜底退出，都不算完成一整轮
                    return last_result if completed == 0 else f'第 {idx} 轮中止：{last_result}'
                completed = idx
                if not guide:
                    if idx < total:
                        self.sleep(2.5)
                        continue
                    break
                # 接管模式（周常 / 周常+日常）：每日只跑一把；仅当这把是从保留进度续订的，才可能再开一把。
                if policy == POLICY_WEEKLY and self._reached(target, reached_before):
                    break  # 达标日：结束本任务，由运行方补跑今日普通历练
                if receipt.resumed and not opened_extra:
                    opened_extra = True
                    self.sleep(2.5)
                    continue
                break
            message = last_result
            if not guide and total > 1:
                message = f'已完成 {completed}/{total} 轮旅馆（末轮：{last_result}）。'
            if self.config.get(CFG_RETURN_HOME, False) is True:
                message = self._return_home(native, lease, journal, message)
            return message
        finally:
            self._hotel_deadline = None

    @staticmethod
    def show_hotel_handoff(*, waiting):
        """等待玩家过门时持续刷新大字提示，恢复自动操作时只提示一次。"""
        from garden_pilot.sp.engine import log_overlay
        if waiting:
            log_overlay.alert(((log_overlay.WARN, HAND_NOTE[0]), (log_overlay.INFO, HAND_NOTE[1])), 4.)
        else:
            log_overlay.alert([(log_overlay.GOOD, GO_ON_NOTE)], 5.)
