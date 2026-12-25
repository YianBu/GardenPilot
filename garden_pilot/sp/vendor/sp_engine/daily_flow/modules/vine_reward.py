"""红藤整局结算。失败也可能有奖励，桌边回合胜利不能作为整局结算。"""
from dataclasses import dataclass
import re

from sp_engine.daily_flow.contracts import ActionPlan
from sp_engine.daily_flow.reward_budget import claim_allowed
from sp_engine.daily_flow.modules.riding_reward import _energy

NEEDS = ('vine_reward_claim', 'vine_reward_preview', 'vine_reward_coin')
COST = 5
AMOUNT = 5000


@dataclass(frozen=True)
class Reward:
    state: str
    outcome: str
    energy: int
    point: tuple[int, int] | None = None


def read_reward(frame, task, hit):
    from sp_engine.daily_flow.ocr import read_region_words as _read
    if frame is None or frame.shape[:2] != (1080, 1920):
        return None
    if not hit('vine_items', 837, 353, 1082, 465, threshold=.84):
        return None
    title = _read(frame, task, 880, 164, 1048, 234)
    if title not in (('竞秘失败',), ('竞秘胜利',), ('竞秘成功',)):
        return None
    failed = hit('vine_failed', 806, 140, 1114, 251, threshold=.85)
    if bool(failed) != (title[0] == '竞秘失败'):
        return None
    energy = _energy(frame, task)
    if energy is None:
        return None
    claim = hit('vine_reward_claim', 1225, 941, 1387, 1024, threshold=.86)
    cost = hit('vine_cost', 1200, 891, 1410, 967)
    preview = hit('vine_reward_preview', 886, 651, 1034, 757, threshold=.88)
    coin = hit('vine_reward_coin', 856, 436, 1071, 603, threshold=.88)
    if claim and cost and preview and not coin:
        if (energy >= COST and hit('vine_exit', 536, 946, 714, 1031)
                and hit('vine_again', 848, 948, 1090, 1025, threshold=.84)
                and frame[977:1005, 1194:1242, :3].mean() >= 175
                and ''.join(_read(frame, task, 1235, 906, 1380, 953)) == '消耗:5'
                and _read(frame, task, 1210, 957, 1402, 1020) == ('领取奖励',)
                and _read(frame, task, 908, 716, 1012, 770) == (str(AMOUNT),)):
            return Reward('ready', title[0], energy, claim)
    # 新版两按钮的胜利预览：只允许当前确选一份，价格和余额均核实。
    if not coin and not failed and energy >= COST:
        from sp_engine.daily_flow.modules.vine_skip import result_action
        quantity = ''.join(_read(frame,task,899,574,1026,628))
        if (re.fullmatch(r'1/[1-9][0-9]{0,2}',quantity) and result_action(frame,task)=='skip'):
            return Reward('ready',title[0],energy,(1330,989))
    # 到账后只剩退出和重新挑战。鼠标可能遮住重试文字，不把它当成必须点击的操作。
    if coin and not (claim or cost or preview) and hit('vine_exit_free', 595, 948, 811, 1020):
        if (_read(frame, task, 883, 371, 1040, 456) == ('获得道具',)
                and _read(frame, task, 894, 578, 1032, 633) == (str(AMOUNT),)):
            return Reward('paid', title[0], energy)
    return None


def claim_once(task, native, lease, journal, read, guard, budget) -> int:
    def enabled():
        return claim_allowed(task.config, budget, COST)

    def check():
        lease.assert_valid()
        guard()

    def observe():
        check()
        value = read()
        check()
        return value

    if not enabled():
        return 0
    journal.assert_clear()
    before = observe()
    if (not before or before.state != 'ready' or not before.point
            or before.outcome not in ('竞秘失败', '竞秘胜利', '竞秘成功')
            or type(before.energy) is not int or not COST <= before.energy <= 300):
        return 0
    x, y = before.point
    if not (1280 <= x <= 1332 and 968 <= y <= 1010):
        return 0
    task.sleep(.12)
    if observe() != before or observe() != before or not enabled():
        return 0
    expected = Reward('paid', before.outcome, before.energy-COST)
    plan = ActionPlan('vine', 'vine_reward', 'result', 'vine_claim',
                      f'{before.outcome}，空闲行程 {before.energy} → {expected.energy}，获得道具 {AMOUNT}',
                      mutating=True)
    token = journal.begin(plan)
    if not token:
        raise RuntimeError('红藤领奖记录缺失，未提交')

    def input_guard():
        check()
        if not enabled():
            raise RuntimeError('已关闭红藤领奖或预算变化')
        if isinstance(getattr(native, 'point', None), tuple) and observe() != before:
            raise RuntimeError('领奖页、价格或行程在点击前变化，未提交')

    try:
        check()
        if not enabled():
            raise RuntimeError('已关闭红藤领奖或预算变化')
        native.click_client('vine_claim', before.point, input_guard)
        prior = None
        for _ in range(20):
            task.sleep(.10)
            after = observe()
            if after and (after.outcome != before.outcome or
                          (after.state == 'paid' and after.energy != expected.energy)):
                raise RuntimeError('整局结算或行程扣减不一致')
            if after == expected and prior == after:
                journal.confirm(token, plan.expected_effect)
                return COST
            prior = after
        raise RuntimeError('未确认连续两帧的道具与行程回执')
    except Exception as error:
        journal.mark_uncertain(token, '红藤领奖未核验：' + type(error).__name__)
        raise RuntimeError('红藤领奖结果不明，保留记录，不重试') from error
