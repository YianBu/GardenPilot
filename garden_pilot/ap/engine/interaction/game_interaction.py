"""本机游戏输入。发送前核对前台窗口，失焦后仍允许释放已按下的键和鼠标按钮。"""

import ctypes
import ctypes
import logging
import time
from contextlib import ExitStack
from functools import wraps
from threading import RLock

import pywintypes
import win32api
import win32con
import win32gui
from gpcore.device.interaction import BaseInteraction, PostMessageInteraction
from pynput.keyboard import Controller, Key, KeyCode

from garden_pilot.ap.engine.interaction.key import InputReleaseError, release_held_input, require_input
from garden_pilot.ap.engine.interaction.key_mapping import KEYS, key_mapping, normalize_key
from garden_pilot.ap.engine.interaction.mouse import require_foreground, require_pointer_target

# 真实鼠标事件标志（pywin32 未提供常量）
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040


def _serialized_input(method):
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.input_lock:
            return method(self, *args, **kwargs)

    return locked


_SPECIAL_KEYS = {
    "shift": Key.shift_l,
    "rshift": Key.shift_r,
    "ctrl": Key.ctrl_l,
    "rctrl": Key.ctrl_r,
    "alt": Key.alt_l,
    "ralt": Key.alt_r,
    "pageup": Key.page_up,
    "pagedown": Key.page_down,
    "capslock": Key.caps_lock,
    "numlock": Key.num_lock,
    "scrolllock": Key.scroll_lock,
    "printscreen": Key.print_screen,
}


def keyboard_key(name: str, *, use_vk: bool = True):
    """录入的键和冲刺切人按虚拟键发送。未映射的普通字符沿用 pynput 的布局转换。"""
    if len(name) == 1 and not use_vk:
        return name
    special = _SPECIAL_KEYS.get(name, getattr(Key, name, None))
    if special is not None:
        return special
    if name in KEYS:
        if name == "num/":
            return KeyCode.from_vk(KEYS[name][2], _flags=win32con.KEYEVENTF_EXTENDEDKEY)
        return KeyCode.from_vk(KEYS[name][2])
    return name


class GameInteraction(PostMessageInteraction):
    # 后台鼠标：全程不调用 SetForegroundWindow、不抢前台。键盘仍用 pynput 真实按键，
    # 只有真正发键时才把游戏窗口切到前台。
    # use_cursor_placement=True 时走异环 NTEInteraction.click 的「先移动、再点击」流程：
    # 先把系统光标移到落点稍等，再投递 WM_MOUSEMOVE / 按键消息，结束后恢复光标原位。
    # 蓝色星原的 Unity 界面只在系统光标真正位于窗口内时才响应投递的鼠标消息：
    # 2026-12-24 19:54 实测纯窗口消息（use_cursor_placement=False）点击活动列表
    # 「祖灵战歌」18 次全部无效，因此默认必须移动光标。
    background_mouse = True
    use_cursor_placement = True
    # 与 NTEInteraction.click 的 time.sleep(0.035) 对齐：光标移到落点后停留片刻再投递。
    CLICK_SETTLE = 0.035
    # 抬起按键后等这么久再恢复光标（沿用原 GameInteraction 的 0.1 秒）：确保游戏先处理完
    # 抬起消息、系统光标再离开落点，避免可滑动界面把点击判成拖动。
    CLICK_RESTORE_DELAY = 0.1

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.input_lock = RLock()
        self._pressed_keys: dict[str, tuple[str, int]] = {}  # 逻辑键 -> (按下时的实际键, 持有次数)
        self._pending_key_releases: set[str] = set()
        self._held_outputs = {}  # 同一实际键可能被多个逻辑键共用，松开时复用首次发送的对象。
        self.keyboard = Controller()
        self._held_buttons = {}
        self._restore_position = None

    def try_activate(self, force=False):
        if self.background_mouse:
            # 只投递窗口激活消息，不抢占系统前台。
            super().try_activate(force)
            return
        require_foreground(self.hwnd_window.hwnd, activate=not self._held_buttons)

    @property
    def has_held_inputs(self):
        with self.input_lock:
            return bool(self._held_buttons or self._pressed_keys)

    @_serialized_input
    def release_inputs(self):
        """成员已退出后补松该设备仍持有的输入。某个释放失败时也尝试其余释放。"""
        try:
            with ExitStack() as releases:
                for key, (_, count) in self._pressed_keys.items():
                    for _ in range(count):
                        releases.callback(release_held_input, self, key)
                for button in self._held_buttons:
                    releases.callback(release_held_input, self, button, mouse=True)
        except Exception as exc:
            raise InputReleaseError("Could not release game inputs after focus loss") from exc

    def post(self, message, wParam, lParam, hwnd=None):
        # 同时覆盖框架继承的滚轮、移动和逐字符输入。抬起必须发回按下时的窗口。
        if not self.background_mouse and message not in (
            win32con.WM_LBUTTONUP,
            win32con.WM_RBUTTONUP,
        ):
            require_foreground(self.hwnd_window.hwnd)
        win32gui.PostMessage(hwnd or self.hwnd, message, wParam, lParam)

    @_serialized_input
    def move(self, x, y, down_btn=0):
        self.try_activate()
        # Unity 拖拽会读取系统光标，单独投递 WM_MOUSEMOVE 无法移动地图。
        win32api.SetCursorPos(win32gui.ClientToScreen(self.hwnd_window.hwnd, (x, y)))
        return super().move(x, y, down_btn)

    @_serialized_input
    def swipe(self, x1, y1, x2, y2, duration=500, settle_time=0):
        require_input("drag")
        return super().swipe(x1, y1, x2, y2, duration, settle_time)

    @_serialized_input
    def scroll(self, x, y, scroll_amount):
        require_input("scroll")
        if not self.background_mouse or not self.use_cursor_placement:
            return super().scroll(x, y, scroll_amount)
        # 后台滚轮：同点击流程，先把系统光标移到落点，投递后恢复原位。
        self.try_activate()
        try:
            self._move_cursor_to(x, y)
            time.sleep(self.CLICK_SETTLE)
            return super().scroll(x, y, scroll_amount)
        finally:
            self._restore_cursor()

    @_serialized_input
    def input_text(self, text, activate=True):
        require_input("text")
        if self.background_mouse:
            return super().input_text(text, activate=True)
        require_foreground(self.hwnd_window.hwnd, activate=activate)
        return super().input_text(text, activate=False)

    def right_click(self, x=-1, y=-1, move_back=False, name=None):
        return self.click(x, y, move_back=move_back, name=name, key="right")

    @_serialized_input
    def click(
        self, x=-1, y=-1, move_back=False, name=None, down_time=0.001, move=True, key="left", *, keep_cursor=False
    ):
        if self.background_mouse and not self.use_cursor_placement and key != "middle":
            # 鸣潮同款（gpcore PostMessageInteraction.click）：只投递窗口消息——
            # WM_MOUSEMOVE → WM_LBUTTONDOWN → WM_LBUTTONUP，坐标相同，不移动系统光标。
            if x < 0 or y < 0:
                _, _, width, height = win32gui.GetClientRect(self.hwnd_window.hwnd)
                x, y = width // 2, height // 2
            pos = self.update_mouse_pos(x, y, activate=True)
            target = self.hwnd
            if move:
                self.post(win32con.WM_MOUSEMOVE, 0, pos, target)
                time.sleep(down_time)
            if key == "left":
                btn_down, btn_mk, btn_up = win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, win32con.WM_LBUTTONUP
            else:
                btn_down, btn_mk, btn_up = win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, win32con.WM_RBUTTONUP
            self.post(btn_down, btn_mk, pos, target)
            time.sleep(down_time)
            self.post(btn_up, 0, pos, target)
            return True
        self.mouse_down(x, y, name=name, key=key, keep_cursor=keep_cursor)
        try:
            time.sleep(max(down_time, 0.02) if key == "middle" else down_time)
        finally:
            self.mouse_up(key=key)
        return True

    _REAL_MOUSE_EVENTS = {
        "left": (0x0002, 0x0004),
        "right": (0x0008, 0x0010),
        "middle": (0x0020, 0x0040),
    }

    def tap_gameplay_button(self, key="right", down_time=0.08, wait=None):
        """战斗内按时按键（闪光防御弹反等）：用真实鼠标事件按下再抬起。

        不移动系统光标、不走后台窗口消息；调用方已确认游戏窗口在前台。
        闪光防御需要在红黄提示出现的瞬间尽快发出按键，真实事件比窗口消息更可靠。
        """
        button = str(key).lower()
        events = self._REAL_MOUSE_EVENTS.get(button)
        if events is None:
            raise ValueError(f"不支持的鼠标按键 {key}")
        require_foreground(self.hwnd_window.hwnd)
        down, up = events
        ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
        try:
            (wait or time.sleep)(down_time)
        finally:
            ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)
        return True

    @_serialized_input
    def mouse_down(self, x=-1, y=-1, name=None, key="left", *, activate=True, keep_cursor=False):
        require_input(f"mouse:{key}")
        if key not in ("left", "right", "middle"):
            raise ValueError(f"不支持的鼠标按键 {key}")
        if key in self._held_buttons:
            raise RuntimeError(f"鼠标按键已按下 {key}")
        hwnd = self.hwnd_window.hwnd
        position = x >= 0 and y >= 0
        if not position:
            _, _, width, height = win32gui.GetClientRect(hwnd)
            x, y = width // 2, height // 2
        if self.background_mouse and key != "middle":
            # 后台点击：投递 WM_ACTIVATE → 在落点补一条 WM_MOUSEMOVE → 投递按键按下消息。
            # use_cursor_placement=True 时先把系统光标移到落点稍等、结束后恢复（防拖拽：按下与
            # 抬起之间不动光标、坐标不变）。这只针对带坐标的界面点击（position=True）；
            # 没有坐标的屏幕中央按键（战斗普攻 / 格挡弹反 / 闪避等，position=False）不移动
            # 系统光标也不等待停靠，直接按游戏窗口消息发送，缩短输入锁占用和闪光防御响应延迟。
            self.try_activate()
            try:
                if position and self.use_cursor_placement:
                    self._move_cursor_to(x, y, keep_cursor=keep_cursor)
                    time.sleep(self.CLICK_SETTLE)
                pos = self.update_mouse_pos(x, y, activate=False)
                target = self.hwnd
                self.post(win32con.WM_MOUSEMOVE, 0, pos, target)
                if key == "left":
                    self.post(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, pos, target)
                else:
                    self.post(win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, pos, target)
                self._held_buttons[key] = target
                return True
            finally:
                self._restore_cursor()
        if not self.background_mouse:
            if activate:
                self.try_activate()
            else:
                require_foreground(hwnd)
        else:
            # 中键使用真实鼠标事件，需要游戏在前台。
            require_foreground(hwnd, activate=True)
        try:
            if position or key == "middle":
                if position and not keep_cursor and self._restore_position is None:
                    self._restore_position = win32api.GetCursorPos()
                point = win32gui.ClientToScreen(hwnd, (x, y))
                win32api.SetCursorPos(point)
                time.sleep(0.001)
            if key == "middle":
                require_pointer_target(hwnd, point)
                ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEDOWN, 0, 0, 0, 0)
                target = hwnd
            else:
                pos = self.update_mouse_pos(x, y, activate=False)
                target = self.hwnd
                if key == "left":
                    self.post(win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, pos, target)
                else:
                    self.post(win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON, pos, target)
            self._held_buttons[key] = target
            return True
        finally:
            self._restore_cursor()

    def _move_cursor_to(self, x, y, keep_cursor=False):
        """把系统光标移到游戏坐标 (x, y) 的屏幕位置。

        对应 NTEInteraction.click 的 ``GetCursorPos`` 保存 + ``SetCursorPos`` 移动：
        Unity 只在系统光标位于窗口内时才响应投递的鼠标按键消息。
        """
        if not keep_cursor and self._restore_position is None:
            self._restore_position = win32api.GetCursorPos()
        window = self.hwnd_window
        tx, ty = window.get_top_window_cords(x, y)
        win32api.SetCursorPos(win32gui.ClientToScreen(window.top_hwnd or window.hwnd, (int(tx), int(ty))))

    def _restore_cursor(self):
        """松开按键后恢复点击前的光标位置（同 NTEInteraction._restore_cursor，等待更久再移回）。"""
        if self._held_buttons or self._restore_position is None:
            return
        original, self._restore_position = self._restore_position, None
        time.sleep(self.CLICK_RESTORE_DELAY)
        try:
            win32api.SetCursorPos(original)
        except pywintypes.error:
            logging.getLogger(__name__).debug("Failed to restore cursor to %s", original, exc_info=True)

    @_serialized_input
    def mouse_up(self, key="left", name=None):
        target = self._held_buttons.get(key)
        if target is None:
            return
        if key == "middle":
            ctypes.windll.user32.mouse_event(MOUSEEVENTF_MIDDLEUP, 0, 0, 0, 0)
        else:
            msg = win32con.WM_LBUTTONUP if key == "left" else win32con.WM_RBUTTONUP
            self.post(msg, 0, win32api.MAKELONG(*self.mouse_pos), target)
        del self._held_buttons[key]
        self._restore_cursor()

    def send_key(self, key, down_time=0.01):
        BaseInteraction.send_key(self, key, down_time)
        if not self.send_key_down(key):
            return False
        try:
            time.sleep(down_time)
        finally:
            self.send_key_up(key)
        return True

    @_serialized_input
    def send_key_down(self, key, activate=True):
        """发送按键按下。按键统一走 pynput，只在发键时把游戏窗口切到前台。"""
        source = normalize_key(key)
        require_input(source)
        hwnd = self.hwnd_window.hwnd
        if activate:
            require_foreground(hwnd, activate=True)
        if source in self._pending_key_releases:
            self.send_key_up(source)
        target, count = self._pressed_keys.get(source) or (key_mapping.resolve(source), 0)
        output = self._held_outputs.get(target) or keyboard_key(target, use_vk=target != source)
        if activate:
            require_foreground(hwnd)
        elif not hwnd or win32gui.GetForegroundWindow() != hwnd:
            return False
        self.keyboard.press(output)
        self._held_outputs[target] = output
        self._pressed_keys[source] = target, count + 1
        return True

    @_serialized_input
    def send_key_up(self, key):
        # 按住期间修改映射也要松开原键。多个逻辑键共用实际键时由最后一个释放。
        source = normalize_key(key)
        if source not in self._pressed_keys:
            return
        target, count = self._pressed_keys[source]
        if count > 1:
            self._pressed_keys[source] = target, count - 1
            return
        if not any(k != source and held == target for k, (held, _) in self._pressed_keys.items()):
            try:
                self.keyboard.release(self._held_outputs[target])
            except Exception:
                self._pending_key_releases.add(source)
                raise
            del self._held_outputs[target]
        del self._pressed_keys[source]
        self._pending_key_releases.discard(source)
