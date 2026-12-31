"""OK 原生手动任务：只读屏幕，不发送输入。"""
from gpcore import BaseTask, og
from gpcore.ui.qt.kit import icon

from garden_pilot.sp.engine.daily import Observation
from garden_pilot.sp.engine.read_daily import analyze
from garden_pilot.sp.engine.signin import SignInCheck


class SignInTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = icon('scan')
        self.name = '活动签到检查（只读）'
        self.description = '手动打开签到页；连续核对签到格两次，不操作游戏或领取奖励。'
        self.default_config['最低置信度（%）'] = 70
        self.config_type['最低置信度（%）'] = {'min': 1, 'max': 100}

    def run(self):
        check = SignInCheck()
        threshold = self.config['最低置信度（%）'] / 100
        previous_frame = None
        for i in range(2):
            if i:
                self.sleep(.35)
            frame = self.next_frame()
            if frame is None or not frame.size:
                self.log_error('没有收到画面，未确认签到状态。')
                return
            if frame is previous_frame:
                result = Observation(note='第二次仍收到同一个截图对象，未确认签到状态。')
                break
            previous_frame = frame
            observation, _, _ = analyze(frame, self.executor.feature_set,
                                        lambda image: self.ocr(frame=image, threshold=threshold))
            result = check.add(observation)
        self.info_set('识别页面', result.page)
        if result.items:
            self.info_set('识别状态', result.items[0].state)
        else:
            self.info_set('识别状态', '未知')
        og.my_app.ready.emit(None, result)
