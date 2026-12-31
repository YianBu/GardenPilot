from time import monotonic

from gpcore import BaseTask, og
from gpcore.task.exceptions import FinishedException, TaskDisabledException
from gpcore.ui.qt.kit import icon

from garden_pilot.sp.engine.inspection import INSPECTION, MODULES, PRIVATE_MAIL, DailyInspection
from garden_pilot.sp.engine.mail import read_mail_crops
from garden_pilot.sp.engine.read_daily import analyze


class DailyInspectionTask(BaseTask):
    """One OK one-time task; manual pages, never queue or click game actions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = INSPECTION
        self.icon = icon('scan')
        self.description = (
            '默认普通巡检：手动翻签到或历练等页面，请勿打开私密邮件。'
            '勾选「邮件（专用隐私模式）」本轮只检查邮件；其他勾选项须关闭邮件后另跑。'
            '不导航、不领取、不退出游戏。')
        self.default_config.update({'巡检时长（秒）': 60, '最低置信度（%）': 70,
                                    **dict.fromkeys(MODULES, False), '活动签到': True, '历练': True})
        self.config_type['巡检时长（秒）'] = {'min': 10, 'max': 180}
        self.config_type['最低置信度（%）'] = {'min': 1, 'max': 100}

    def _check_runtime(self, mail_only=None):
        if self.executor.exit_event.is_set():
            raise FinishedException()
        if self.exit_after_task or self.config.get('Exit After Task'):
            self.log_warning('本巡检不允许完成后退出游戏，请先关闭该设置。', screenshot=False)
            raise TaskDisabledException()
        if mail_only is not None and (self.config.get(PRIVATE_MAIL) is True) != mail_only:
            self.log_warning('邮件隐私模式已改变，请重新运行巡检。', screenshot=False)
            raise TaskDisabledException()

    def _read_frame(self, frame, mail_only, threshold):
        def read(image):
            self._check_runtime(mail_only)
            return self.ocr(frame=image, threshold=threshold, log=False, screenshot=False)

        if mail_only:
            height, width = frame.shape[:2]
            if height <= 0 or abs(width / height - 16 / 9) >= .045:
                return None
            return analyze(frame, self.executor.feature_set, lambda image: read_mail_crops(image, read))[0]
        return analyze(frame, self.executor.feature_set, read)[0]

    def run(self):
        self._check_runtime()
        session = DailyInspection(name for name in MODULES if self.config.get(name) is True)
        threshold = self.config['最低置信度（%）'] / 100
        deadline = monotonic() + max(10, min(180, self.config['巡检时长（秒）']))
        previous = None
        self.info_set('巡检模式', PRIVATE_MAIL if session.private_mail else '普通巡检（不检查邮件）')
        while session.active and not session.complete() and (remaining := deadline-monotonic()) > 0:
            self._check_runtime(session.private_mail)
            try:
                frame = self.executor.next_frame(time_out=min(4, remaining))
                available = frame is not None and frame.size and frame is not previous
                if available:
                    previous = frame
                result = self._read_frame(frame, session.private_mail, threshold) if available else None
            except (TaskDisabledException, FinishedException):
                raise
            except Exception as error:
                # Locked OK log_error always captures a screenshot on error.
                self.log_warning(f'一帧巡检未读取：{type(error).__name__}；继续本轮。', screenshot=False)
                result = None
            if result is None:
                session.miss()
            else:
                session.add(result)
                self.info_set('当前页', result.page if result.page in session.pages else '目标页未确认')
            self.info_set('已确认页', '、'.join(session.round.pages) or '请停留在目标页')
            remaining = deadline-monotonic()
            if remaining > 0 and not session.complete():
                self.sleep(min(1, remaining))
        self._check_runtime(session.private_mail)
        self.executor.check_enabled()
        og.my_app.ready.emit(None, session.summary())
