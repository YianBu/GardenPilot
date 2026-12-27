"""GardenPilot 兼容区：一键日常「按培养目标选副本」的全部消耗执行器。

上游 main 的一键日常历练只按消耗清单选副本，不再在读列表阶段选「培养目标」。GardenPilot 的
设置项「按培养目标选副本」在这里实现：先按上游 ``training_goal.choose`` 流程读游戏内
「培养目标」列表（可选仅显示当前危情等级所需材料），选出第一个能自动打的副本，再用
「全部消耗」（自动倍率：余额 ≥60 双倍、30–59 单倍、不足 30 停止，逐场按实读余额核对）
把它打完；本副本确认不能直达时换列表中的下一个，全部不可用时回退到设置里选择的分类与副本。
"""
from sp_engine.daily_flow import consumption_plan as consumption
from sp_engine.daily_flow.contracts import ModuleStatus
from sp_engine.daily_flow.modules import training_goal, training_nav, training_run
from sp_engine.daily_flow.modules.daily_training import DailyTrainingAll, TrainingResult

_DIRECT_ERROR = '没有副本直达按钮'
# GardenPilot：只勾了「培养目标」、没选回退分类与副本时，配置里放一个合法占位本并置此标记；
# 培养目标列表没有可打的副本时直接结束本步，不去打占位本。
NO_FALLBACK_KEY = '培养目标无回退'


class DailyTrainingGoalAll(DailyTrainingAll):
    """按培养目标挑选一个副本后，以全部消耗（自动倍率）执行；不能直达的目标跳过。"""

    def __init__(self, fallback_targets):
        super().__init__(fallback_targets)
        self.fallback_targets = tuple(fallback_targets)
        self.skipped = []

    def _simple_result(self, status, note):
        return TrainingResult(self.module_id, status, self.title, self.evidence_level, note=note)

    def run(self, task, lease, gateway, *, keep_menu=False):
        if task.config.get(training_goal.GOAL) is not True:
            return super().run(task, lease, gateway, keep_menu=keep_menu)
        lease.assert_valid()
        gateway.journal.assert_clear()
        if not training_run.authorized(task):
            return super().run(task, lease, gateway, keep_menu=keep_menu)
        native = task.executor.interaction.foreground_input()
        original_plan = task.config.get(consumption.TRAIN_ALL_PLAN_KEY)
        original_title = self.title
        try:
            for _attempt in range(12):
                try:
                    target = training_goal.choose(task, native, lease, gateway.journal,
                                                  training_nav.prepare, self.skipped)
                except training_goal.NoGoal as error:
                    if task.config.get(NO_FALLBACK_KEY) is True:
                        # 只勾了培养目标、没有回退分类与副本：不打占位本，直接回大世界结束本步。
                        task.info_set(training_goal.RESULT, f'{error}，未选分类与副本，不回退')
                        back = training_goal.leave(task, native, lease, gateway.journal,
                                                   training_goal.EXERCISE)
                        status = ModuleStatus.COMPLETED if back else ModuleStatus.NOT_RETURNED
                        return TrainingResult(
                            self.module_id, status, '历练 · 培养目标', self.evidence_level,
                            returned_home=back,
                            note=f'培养目标列表里没有可自动打的副本（{error}）；未选分类与副本，不回退')
                    task.info_set(training_goal.RESULT, f'{error}，改打所选分类与副本')
                    self.targets = self.fallback_targets
                    self.title = original_title
                    if original_plan is not None:
                        task.config[consumption.TRAIN_ALL_PLAN_KEY] = original_plan
                    self.receipts = []
                    return super().run(task, lease, gateway, keep_menu=keep_menu)
                except training_run.TrainingSkip as error:
                    task.info_set('历练停止', str(error))
                    return self._simple_result(ModuleStatus.SKIPPED_NO_WORK, f'已跳过历练，{error}')
                self.receipts = []
                self.targets = (target,)
                self.title = '历练 · 全部消耗 · ' + target
                task.config[consumption.TRAIN_ALL_PLAN_KEY] = consumption.training_all_to_config((target,))
                result = super().run(task, lease, gateway, keep_menu=keep_menu)
                note = getattr(result, 'note', '') or ''
                if (result.status is ModuleStatus.COMPLETED and '本次历练未执行：' in note
                        and (_DIRECT_ERROR in note or '未前往或追踪' in note)):
                    self.skipped.append(target)
                    continue
                return result
            return self._simple_result(ModuleStatus.PARTIAL, '培养目标列表里的副本都不能直达，已停止')
        finally:
            self.targets = self.fallback_targets
            self.title = original_title
            if original_plan is not None:
                task.config[consumption.TRAIN_ALL_PLAN_KEY] = original_plan
