from gpcore import BaseTask, og
from gpcore.task.exceptions import FinishedException, TaskDisabledException
from gpcore.ui.qt.kit import icon

from garden_pilot.sp.engine.daily import Observation
from garden_pilot.sp.engine.mail import confirm_mail, read_mail_crops
from garden_pilot.sp.engine.read_daily import analyze


class MailReadTask(BaseTask):
    """Manual inspection only: the production task has no input or delete phase."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = icon('scan')
        self.name = '邮件附件检查（只读）'
        self.description = '请手动打开邮件界面。两次检查界面提示，不读取正文到结果、不领取、不删除。'
        self.default_config['最低置信度（%）'] = 70
        self.config_type['最低置信度（%）'] = {'min': 1, 'max': 100}

    def run(self):
        seen = []
        try:
            threshold = self.config['最低置信度（%）'] / 100
            for i in range(2):
                if i:
                    self.sleep(.35)
                frame = self.next_frame()
                if frame is None or not frame.size or any(frame is prior[0] for prior in seen):
                    break
                height, width = frame.shape[:2]
                if height <= 0 or abs(width / height - 16 / 9) >= .045:
                    break
                result, _, _ = analyze(frame, self.executor.feature_set,
                                       lambda image: read_mail_crops(
                                           image, lambda crop: self.ocr(frame=crop, threshold=threshold,
                                                                        log=False, screenshot=False)))
                seen.append((frame, result))
        except (TaskDisabledException, FinishedException):
            raise
        except Exception as error:
            # Uncaught task errors and OK log_error both capture the full frame.
            self.log_warning(f'邮件检查未完成：{type(error).__name__}。', screenshot=False)
            seen.clear()
        agreement = (confirm_mail(seen[0][1], seen[1][1]) if len(seen) == 2
                     else Observation(note='未取得两次独立截图，邮件状态未确认。'))
        self.info_set('识别页面', agreement.page)
        og.my_app.ready.emit(None, agreement)
