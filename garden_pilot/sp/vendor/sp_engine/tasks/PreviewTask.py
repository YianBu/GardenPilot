from gpcore import BaseTask, og
from gpcore.ui.qt.kit import icon


class PreviewTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = icon('camera')
        self.name = '截图预览'
        self.description = '获取当前窗口的一帧画面，核对绑定与分辨率。'
        self.default_config['保存到截图目录'] = False

    def run(self):
        frame = self.next_frame()
        if frame is None or not frame.size:
            self.log_error('没有收到画面，请检查绑定、窗口状态和截图方式。')
            return
        h, w = frame.shape[:2]
        self.info_set('分辨率', f'{w} × {h}')
        if self.config['保存到截图目录']:
            self.screenshot('preview', frame=frame)
        og.my_app.ready.emit(frame.copy(), '')
        self.log_info(f'截图完成，尺寸为 {w} × {h}')
