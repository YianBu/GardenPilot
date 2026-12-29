"""GardenPilot 兼容区：重案回顾（每周）——每周最多 3 次、一次只打一种本。

在 WeeklyReviewModule 之上补齐 GardenPilot 的每日主任务规则：
- 可选优先看「培养目标」列表：列表里有重案回顾行就改打该行的副本，没有才用下拉所选副本；
- 每场开打前读大世界右上角精力，不足 60 不再进入（避免打完才发现付不起）；
- 详情页读到本周可收取次数 0/3，或本次核验领取满 3 场，即记为本周完成；
- 把 重案回顾本周完成 / 重案回顾进度 / 重案回顾本次副本 写进 task.info，供 GardenPilot 写本周完成标记。
阶段固定「最高已解锁」；识别、开战、领奖与核验全部沿用 WeeklyReviewModule。
"""
from __future__ import annotations

from garden_pilot.weekly import week_key
from sp_engine.daily_flow.reconnect import NetworkTimeout, monotonic
from sp_engine.daily_flow.frame_gate import read_frame

from sp_engine.daily_flow import consumption_plan as consumption, reward_budget
from sp_engine.daily_flow.contracts import EvidenceLevel, ModuleResult, ModuleStatus
from sp_engine.daily_flow.modules import training_goal, training_nav, weekly_review_runner
from sp_engine.daily_flow.modules.weekly_review import DUNGEONS, WeeklyLedger

DONE_KEY = '重案回顾本周完成'      # '是' / '否'
PROGRESS_KEY = '重案回顾进度'      # 一句话进度（GardenPilot 作为步骤证据）
DUNGEON_KEY = '重案回顾本次副本'
WEEKLY_COST = weekly_review_runner.CLAIM_COST   # 60 精力/场
WEEKLY_MAX = 3
_ENERGY_WAIT_SECONDS = 3.0


def _read_world_energy(task, native, gate, guard):
    """读大世界右上角当前精力；读不到返回 None（不拦）。"""
    try:
        frame = read_frame(gate, task, native, guard)
    except NetworkTimeout:
        raise
    except Exception:  # noqa: BLE001 - 取帧失败按未知处理
        return None
    if frame is None or getattr(frame, 'shape', None) is None or tuple(frame.shape[:2]) != (1080, 1920):
        return None
    from sp_engine.daily_flow.modules import training_vision

    try:
        value = training_vision._balance_span(task, frame)
    except Exception:  # noqa: BLE001
        value = None
    if value is None:
        try:
            value = weekly_review_runner._claim_world_energy(task, frame)
        except Exception:  # noqa: BLE001
            value = None
    return value.amount if value is not None else None


class GardenWeeklyReviewModule:
    module_id = weekly_review_runner.WeeklyReviewModule.module_id
    config_key = weekly_review_runner.INTERACTION_KEY
    order = weekly_review_runner.WeeklyReviewModule.order
    evidence_level = EvidenceLevel.PC_TEST
    supports_menu = True
    halt_on_failure = True

    def __init__(self, entries, ledger=None):
        self.entries = tuple((dungeon, count) for dungeon, count in entries if count > 0)
        self.ledger = ledger or WeeklyLedger()
        self.title = '重案回顾（每周）'

    def _result(self, status, note, *, home=True, actions=0, verified=0):
        return ModuleResult(self.module_id, status, self.title, self.evidence_level,
                            actions=actions, verified_actions=verified,
                            returned_home=home, returned_menu=False, note=note)

    def _current_plan(self, task):
        plan = consumption.weekly_plan(getattr(task, 'config', None) or {})
        if not plan.ok:
            return None, plan.error
        planned = tuple((dungeon, count) for dungeon, count in plan.allocations if count > 0)
        if planned != self.entries:
            return None, '周本次数设置在本轮运行中已变化，未再发送输入。'
        return plan, None

    def _claim_authorized(self, task):
        """领奖前/提交前动态复核：当前入口开关 + 本轮周本计划仍然有效。"""
        if self.run_week != week_key():
            return False, '已跨周，停止本轮重案回顾。下次进入详情页重新核对可收取次数。'
        if getattr(task, 'weekly_only', False) is not True:
            config = getattr(task, 'config', None) or {}
            if config.get('自动重案回顾') is not True:
                return False, '一键日常的「自动重案回顾」已关闭'
        plan, problem = self._current_plan(task)
        if plan is None:
            return False, problem or '当前周本计划无效'
        return True, ''

    def _use_dungeon(self, task, dungeon):
        """把本轮计划与配置切到培养目标列表推荐的重案回顾本；一次只打这一种本，最多 3 次。"""
        config = getattr(task, 'config', None)
        if isinstance(config, dict) or hasattr(config, '__setitem__'):
            try:
                config[consumption.WEEK_MODE_KEY] = consumption.MODE_COUNT
                for name in DUNGEONS:
                    config[f'{name}次数'] = WEEKLY_MAX if name == dungeon else 0
            except Exception:  # noqa: BLE001 - 配置容器不可写时仍按已选副本执行
                pass
        self.entries = ((dungeon, WEEKLY_MAX),)

    def _world_energy(self, task, native, lease):
        from sp_engine.daily_flow.frame_gate import FrameGate

        gate = FrameGate()
        deadline = monotonic() + _ENERGY_WAIT_SECONDS
        while True:
            try:
                lease.assert_valid()
                value = _read_world_energy(task, native, gate, lease.assert_valid)
            except NetworkTimeout:
                raise
            except Exception:  # noqa: BLE001
                value = None
            if value is not None or monotonic() >= deadline:
                return value
            task.sleep(.25)

    def run(self, task, lease, gateway, *, keep_menu=False):
        self.run_week = getattr(task, '_garden_review_week', None) or week_key()
        config = getattr(task, 'config', None) or {}
        if not self.entries:
            task.info_set(DONE_KEY, '否')
            task.info_set(PROGRESS_KEY, '没有可执行的重案回顾场次')
            return self._result(ModuleStatus.SKIPPED_NO_WORK, '周本计划没有可执行场次。')
        lease.assert_valid()
        gateway.journal.assert_clear()
        dungeon = self.entries[0][0]
        native = task.executor.interaction.foreground_input()

        # 优先看培养目标：列表里有重案回顾行就改打该行的副本；没有/读不到则用下拉所选副本。
        if config.get(training_goal.GOAL) is True and not gateway.expired():
            picked = None
            try:
                picked = training_goal.prefer_weekly(task, native, lease, gateway.journal,
                                                     training_nav.prepare)
            except NetworkTimeout:
                raise
            except Exception as error:  # noqa: BLE001 - 读不到列表时退回下拉副本
                task.info_set(training_goal.RESULT, f'读取培养目标列表失败（{error}），改打所选重案回顾副本')
                picked = None
            if picked and picked != dungeon:
                dungeon = picked
                self._use_dungeon(task, dungeon)
                task.info_set(training_goal.RESULT, f'重案回顾 · {dungeon}')
            elif picked:
                self._use_dungeon(task, dungeon)
        task.info_set(DUNGEON_KEY, dungeon)
        planned = sum(count for _, count in self.entries)

        actions = verified = completed = 0
        notes: list[str] = []
        exhausted = [False]
        stop_note = None

        def finish(status, note, *, home):
            weekly_done = bool(exhausted[0] or completed >= WEEKLY_MAX)
            if weekly_done and completed == 0:
                progress = f'重案回顾（每周）· {dungeon}：本周可收取次数已为 0/3，本周已完成'
            elif weekly_done:
                progress = f'重案回顾（每周）· {dungeon}：本周次数已打完（本次核验领取 {completed} 场）'
            elif completed:
                progress = f'重案回顾（每周）· {dungeon}：本次核验领取 {completed} 场，本周尚未打完'
            else:
                progress = f'重案回顾（每周）· {dungeon}：本次未领取，本周尚未打完'
            if stop_note and (not note or stop_note not in note):
                note = f'{note}\n{stop_note}' if note else stop_note
            task.info_set(DONE_KEY, '是' if weekly_done else '否')
            task.info_set(PROGRESS_KEY, progress)
            return self._result(status, note or progress, home=home,
                                actions=actions, verified=verified)

        for _index in range(planned):
            allowed, problem = self._claim_authorized(task)
            if not allowed:
                status = ModuleStatus.PARTIAL if completed else ModuleStatus.NOT_AUTHORIZED
                return finish(status, '\n'.join([*notes, problem]), home=bool(completed))
            energy = self._world_energy(task, native, lease)
            if isinstance(energy, int) and energy < WEEKLY_COST:
                stop_note = f'当前精力 {energy} 不足单次消耗 {WEEKLY_COST}，停止重案回顾。'
                break
            shared = reward_budget.shared_resource(task, 'energy')
            budget_stop = shared.cannot_start(WEEKLY_COST) if shared is not None else ''
            if budget_stop:
                stop_note = f'共享精力预算不允许再领一场（{budget_stop}），未进入下一场。'
                break
            single = weekly_review_runner.WeeklyReviewModule(
                self.ledger, dungeon=dungeon, claim_allowed=True)
            single.claim_authorizer = self._claim_authorized
            result = single.run(task, lease, gateway, keep_menu=keep_menu)
            actions += result.actions
            verified += result.verified_actions
            if result.status is ModuleStatus.SKIPPED_COOLDOWN:
                # 详情页读到「本周可收取次数为 0/3」：本周次数已用尽，属于正常边界。
                notes.append(result.note)
                exhausted[0] = True
                break
            if result.status is not ModuleStatus.COMPLETED:
                status = (ModuleStatus.PARTIAL
                          if completed and result.status is ModuleStatus.NOT_AUTHORIZED
                          else result.status)
                return finish(status, '\n'.join([*notes, result.note]),
                              home=bool(result.returned_home))
            completed += 1
            notes.append(f'第 {completed} 场 · {dungeon}：{result.note}')
            if completed >= WEEKLY_MAX:
                break
        if exhausted[0] or completed >= WEEKLY_MAX:
            return finish(ModuleStatus.COMPLETED, '\n'.join(notes), home=True)
        if completed == 0:
            # 精力不足等可预见的停止：本步正常结束（不写本周完成标记），不算失败。
            return finish(ModuleStatus.SKIPPED_NO_WORK, '\n'.join(notes), home=True)
        return finish(ModuleStatus.COMPLETED, '\n'.join(notes), home=True)
