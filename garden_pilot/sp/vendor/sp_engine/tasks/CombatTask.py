"""独立手动入口。仅在玩家进入限时战斗后运行。"""
from gpcore import BaseTask
from gpcore.task.exceptions import TaskDisabledException
from gpcore.ui.qt.kit import icon

from sp_engine.daily_flow.actions import acquire_window_lease
from sp_engine.daily_flow import battle_mode
from sp_engine.daily_flow.journal import ActionJournal
from sp_engine.daily_flow.modules.combat import ATTACK, DODGE_DESCRIPTION, LOCK_ONCE, OPTIONAL, SINGLE, run_combat


class CombatTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = icon('scan')
        self.name = '自动战斗（单场测试）'
        self.description = '自动检查简化模式。默认长按左键，Q/E 由游戏处理。可开启时缓格挡。按住 F10 停止。'
        self.default_config.update({ATTACK: True, LOCK_ONCE: False, SINGLE: False, '大招 Q': False, '技能 E': False,
                                    **dict.fromkeys(OPTIONAL.values(), False), '总超时（秒）': 300})
        self.config_type['总超时（秒）'] = {'min': 10, 'max': 900}
        if hasattr(self, 'config_description'):
            self.config_description[OPTIONAL['dodge']] = DODGE_DESCRIPTION

    def check_exit_policy(self):
        if (getattr(self, 'exit_after_task', False)
                or getattr(self.executor, 'exit_after_task', False)
                or self.config.get('Exit After Task')):
            self.log_warning('战斗任务不允许完成后退出游戏，请先关闭该设置。', screenshot=False)
            raise TaskDisabledException()

    def run(self):
        self.check_exit_policy()
        journal = ActionJournal()
        with acquire_window_lease() as lease:
            journal.assert_clear()
            native = self.executor.interaction.foreground_input()
            try:
                result = self.run_flow(native, lease, journal)
                self.check_exit_policy()
                self.info_set('结果', result)
            finally:
                monitors = native.hwnd_window.visible_monitors
                if native in monitors:
                    monitors.remove(native)

    def run_flow(self, native, lease, journal):
        if battle_mode.available():
            battle_mode.ensure_simple(self, native, lease, journal, combat=True)
        return run_combat(self, native, lease, journal)
