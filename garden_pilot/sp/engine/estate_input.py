"""地产专用：目标按钮解析、旧提交记录和回执。"""
import os
import time

import win32gui

from garden_pilot.sp.engine.estate_live import LiveInput
from garden_pilot.sp.engine.daily_flow.journal import estate_lock_path
from garden_pilot.sp.engine.estate_run import BONUS, ESC, INCOME, button


class EstateInput(LiveInput):
    journal = None

    def send(self, action, boxes):
        self.check()
        self.point = None
        if action == ESC:
            # GardenPilot 后台键鼠：Esc 投递到游戏窗口即可，不要求前台。
            self.send_reward_esc(lambda: None)
            return
        point = button(action, boxes)
        if point is None:
            raise RuntimeError('缺少唯一的目标按钮，未点击。')
        if action in (BONUS, INCOME) and self.journal:
            self.token = self.journal.begin_estate(action)
            self.pending = action
        elif action in (BONUS, INCOME):
            # 必须先取得独占记录。中断、超时、输入失败或异常退出均保留待核验状态。
            lock = estate_lock_path()
            lock.parent.mkdir(exist_ok=True)
            with lock.open('x', encoding='utf8') as f:
                self.pending = action
                f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + action)
                f.flush()
                os.fsync(f.fileno())
        self.click_client(action, point, lambda: None)

    def confirmed(self, action):
        if self.pending != action:
            raise RuntimeError('提交与回执不匹配。')
        if self.journal:
            self.journal.confirm(self.token, action)
        else:
            estate_lock_path().unlink()
        self.pending = None
