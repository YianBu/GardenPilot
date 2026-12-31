from time import monotonic

from gpcore import BaseTask, og
from gpcore.ui.qt.kit import icon
from garden_pilot.sp.engine.read_daily import analyze
from garden_pilot.sp.engine.rounds import DailyRound


class DailyRoundTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = '日常巡检（手动翻页）'
        self.description = '保持同一账号，手动切换页面，每页停留至识别稳定。结束后显示汇总。'
        self.icon = icon('scan')
        self.default_config.update({'巡检时长（秒）': 60, '最低置信度（%）': 70})
        self.config_type['巡检时长（秒）'] = {'min': 10, 'max': 180}
        self.config_type['最低置信度（%）'] = {'min': 1, 'max': 100}

    def run(self):
        session = DailyRound()
        deadline = monotonic() + max(10, min(180, self.config['巡检时长（秒）']))
        threshold = self.config['最低置信度（%）'] / 100
        while monotonic() < deadline:
            frame = self.next_frame()
            if frame is None or not frame.size:
                self.log_error('截图中断，提前结束本轮。')
                break
            result, _, _ = analyze(frame, self.executor.feature_set,
                                   lambda image: self.ocr(frame=image, threshold=threshold))
            session.add(result)
            self.info_set('当前页', result.page)
            self.info_set('已确认', '、'.join(session.pages) or '请停留在目标页面')
            remaining = deadline - monotonic()
            if remaining > 0:
                self.info_set('剩余秒数', round(remaining))
                self.sleep(min(1, remaining))
        og.my_app.ready.emit(None, session.summary())
