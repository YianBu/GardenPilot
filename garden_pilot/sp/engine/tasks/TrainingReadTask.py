from gpcore import BaseTask, og
from gpcore.ui.qt.kit import icon

from garden_pilot.sp.engine.daily import Observation
from garden_pilot.sp.engine.read_daily import analyze
from garden_pilot.sp.engine.training import confirm_training


class TrainingReadTask(BaseTask):
    """Manual page observation only; never navigate, start, retry or collect."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = icon('scan')
        self.name = '历练检查（只读）'
        self.description = '手动打开历练或结算页。检查精力、标价和领奖次数，不操作游戏。'
        self.default_config['最低置信度（%）'] = 70
        self.config_type['最低置信度（%）'] = {'min': 1, 'max': 100}

    def run(self):
        frames = []
        readings = []
        threshold = self.config['最低置信度（%）']/100
        for i in range(2):
            if i:
                self.sleep(.35)
            frame = self.next_frame()
            if frame is None or not frame.size or any(frame is prior for prior in frames):
                break
            frames.append(frame)
            result, _, _ = analyze(frame, self.executor.feature_set,
                                   lambda image: self.ocr(frame=image, threshold=threshold))
            readings.append(result)
        result = (confirm_training(*readings) if len(readings) == 2
                  else Observation(note='未取得两次独立画面，历练状态未确认。'))
        self.info_set('识别页面', result.page)
        og.my_app.ready.emit(None, result)
