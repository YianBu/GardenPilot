"""独立回放窗口。只处理本窗口收到的输入，不向任务提供页面或识别结果。"""
import os
from pathlib import Path
import sys
from time import monotonic

PAGES = ('home', 'opening', 'menu', 'board', 'city', 'fade', 'estate',
         'bonus', 'ordinary', 'flying', 'cooldown', 'back', 'menu_back', 'home_back')


def run(title):
    import psutil
    import win32con as wc
    import win32gui as gui
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor, QPixmap, QPainter
    from PySide6.QtWidgets import QApplication, QLabel

    parent = psutil.Process(os.getppid())
    app = QApplication([])
    window = QLabel()
    window.setWindowTitle(title)
    window.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
    window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    window.setScaledContents(True)
    frames = {}
    for key in PAGES:
        picture = QPixmap(str(Path('estate-replay') / (key + '.png')))
        if picture.size().toTuple() != (1920, 1080):
            raise ValueError('回放图片尺寸错误 ' + key)
        frames[key] = picture
    window.resize(round(1920/window.devicePixelRatioF()), round(1080/window.devicePixelRatioF()))
    window.show()
    hwnd = int(window.winId())
    gui.SetWindowPos(hwnd, wc.HWND_BOTTOM, 8, 8, 1920, 1080, wc.SWP_NOACTIVATE)
    state = 'home'
    estate = 'estate'
    transition = None
    until = 0
    from garden_pilot.sp.engine._paths import LOGS_DIR as _SP_LOGS_DIR
    log = _SP_LOGS_DIR / 'estate-window.log'
    log.parent.mkdir(exist_ok=True)
    log.write_text('', encoding='utf8')

    def receive(h, msg, wp, lp):
        nonlocal state, estate, transition, until
        if msg == wc.WM_LBUTTONUP or (msg == wc.WM_KEYUP and wp == wc.VK_ESCAPE):
            key = msg == wc.WM_KEYUP
            x, y = lp & 65535, lp >> 16
            old_state = state
            if monotonic() >= until:
                if key:
                    state, transition = {
                        'home': ('menu', 'opening'), 'menu': ('home_back', 'opening'),
                        'home_back': ('menu', 'opening'), 'city': ('menu_back', 'opening'),
                        'back': ('menu_back', 'opening'), 'menu_back': ('home_back', 'opening')
                    }.get(state, ('back', 'fade'))
                elif state in ('menu', 'menu_back') and 273 < x < 501 and 505 < y < 627:
                    state, transition = 'city', 'board'
                elif state in ('city', 'back') and 384 < x < 646 and 550 < y < 620:
                    state, transition = estate, 'fade'
                elif state == 'estate' and 45 < x < 252 and 346 < y < 399:
                    state = estate = 'ordinary'
                    transition = 'bonus'
                elif state in ('ordinary', 'estate') and 276 < x < 444 and 92 < y < 137:
                    state = estate = 'cooldown'
                    transition = 'flying'
                if state != old_state:
                    until = monotonic() + .8
            with log.open('a', encoding='utf8') as f:
                print(old_state, 'Esc' if key else (x, y), '→', state, file=f)
        return gui.CallWindowProc(original, h, msg, wp, lp)

    original = gui.SetWindowLong(hwnd, wc.GWL_WNDPROC, receive)

    def draw():
        if not parent.is_running():
            app.quit()
            return
        now = monotonic()
        pic = frames[transition if now < until else state].copy()
        painter = QPainter(pic)
        painter.fillRect(0, 1030, 1920, 50, QColor('#102535'))
        painter.setPen(QColor('#ffffff'))
        painter.drawText(48, 1062, 'GardenPilot   |   独立回放窗口   ·   非游戏客户端     %.1f' % now)
        painter.end()
        window.setPixmap(pic)

    timer = QTimer()
    timer.timeout.connect(draw)
    timer.start(100)
    draw()
    app.exec()


if __name__ == '__main__':
    run(sys.argv[1])
