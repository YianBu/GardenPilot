"""Foreground input using Win32 scan-code SendInput packets."""
import ctypes
from ctypes import wintypes

import win32api
import win32con

from .genshin import INPUT, SendInput
from .keys import get_mouse_button, normalize_pydirect_key, vk_key_dict
from .pynput import PynputInteraction


class _Keyboard(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _ScanPacket(ctypes.Union):
    _fields_ = [("mouse", INPUT), ("keyboard", _Keyboard)]


class _Device:
    """Provide the same press and release contract as a pynput controller."""

    @staticmethod
    def _send(code, up):
        scan = win32api.MapVirtualKey(code, 4)
        flags = 0x0008 | (win32con.KEYEVENTF_KEYUP if up else 0)
        if scan >> 8 == 0xE0:
            flags |= win32con.KEYEVENTF_EXTENDEDKEY
        packet = INPUT()
        packet.type = 1
        data = _ScanPacket.from_address(ctypes.addressof(packet) + INPUT.mi.offset)
        data.keyboard = _Keyboard(0, scan & 0xFF, flags, 0, 0)
        if SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) != 1:
            raise OSError("未能发送前台按键")

    def press(self, code):
        self._send(code, False)

    def release(self, code):
        self._send(code, True)


class PyDirectInteraction(PynputInteraction):
    def _key_target(self, key):
        if get_mouse_button(key):
            return super()._key_target(key)
        normalized = normalize_pydirect_key(key).upper()
        code = vk_key_dict.get(key.upper(), vk_key_dict.get(normalized))
        if code is None and len(key) == 1:
            number = win32api.VkKeyScan(key)
            code = number & 0xFF if number != -1 else None
        if code is None:
            raise ValueError(f"无法识别游戏键 {key}")
        return _Device(), code
