"""只允许对助手自己创建的独立回放窗口发送键鼠消息。"""
import atexit
from pathlib import Path
import secrets
import subprocess
import sys

import win32gui
import win32process
from gpcore.device.interaction_methods.post_message import PostMessageInteraction

from garden_pilot.sp.engine.config import build_config
from garden_pilot.sp.engine.estate_run import ESC, INCOME, BONUS, button
from garden_pilot.sp.engine.estate_window import PAGES

_child = None
_title = ''
_pending = None


def launch():
    global _child, _title
    if not all((Path('estate-replay') / (k+'.png')).is_file() for k in PAGES):
        raise ValueError('请把本地专用 estate-replay 文件夹放在 main.py 旁边。')
    _title = 'GardenPilot 独立地产验收 ' + secrets.token_hex(8)
    exe = Path(sys.executable)
    config = build_config(exe.name, title=_title)
    config['gui_title'] = 'GardenPilot · 独立窗口验收'
    config['windows']['capture_method'] = ['WGC']
    config['onetime_tasks'] = [['garden_pilot.sp.engine.tasks.AutoEstateTask', 'AutoEstateTask'],
                               ['garden_pilot.sp.engine.tasks.EstateTask', 'EstateTask']]
    _child = subprocess.Popen([str(exe), '-B', '-X', 'utf8', 'src/estate_window.py', _title])
    atexit.register(close)
    return config


def close():
    if _child and _child.poll() is None:
        _child.terminate()


def guard(hwnd):
    if (not hwnd or not _child or _child.poll() is not None or not win32gui.IsWindow(hwnd)
            or win32process.GetWindowThreadProcessId(hwnd)[1] != _child.pid
            or win32gui.GetWindowText(hwnd) != _title
            or win32gui.GetClientRect(hwnd) != (0, 0, 1920, 1080)):
        raise RuntimeError('独立回放窗口不匹配，停止操作。')


class LocalInput(PostMessageInteraction):
    def __init__(self, capture):
        self.target = capture.hwnd_window.hwnd
        guard(self.target)
        if _pending:
            raise RuntimeError(_pending + '上次回执不明，本窗口禁止重新提交。')
        super().__init__(capture, capture.hwnd_window)

    def post(self, message, wParam=0, lParam=0, hwnd=None):
        guard(self.target)
        if (hwnd or self.hwnd) != self.target or self.hwnd_window.hwnd != self.target:
            raise RuntimeError('窗口发生变化，中止输入。')
        super().post(message, wParam, lParam, self.target)

    def send(self, action, boxes):
        global _pending
        guard(self.target)
        if action == ESC:
            self.send_key('esc')
            return
        point = button(action, boxes)
        if not point:
            raise RuntimeError('未确认唯一按钮，停止操作。')
        if action in (BONUS, INCOME):
            if _pending:
                raise RuntimeError('上一笔结果不明，禁止重复提交。')
            _pending = action
        self.click(*point, move=False, name=action)

    def confirmed(self, action):
        global _pending
        if _pending == action:
            _pending = None
