"""Bound game window state, geometry, and optional background muting."""

from threading import Event, RLock, Thread
from time import monotonic
import logging

import pywintypes
import win32api
import win32con
import win32gui
import win32process

from garden_pilot.runtime.engine.win32 import find_hwnd, get_window_bounds, is_foreground_window
from garden_pilot.window import GameWindow
from garden_pilot.runtime.engine.window_frames import window_owner
from gpcore.core.events import communicate


_log = logging.getLogger("gpcore.window")


def get_monitors_bounds():
    return [win32api.GetMonitorInfo(row[0])["Monitor"] for row in win32api.EnumDisplayMonitors()]


def is_window_in_screen_bounds(left, top, width, height, monitors_bounds):
    return width > 0 and height > 0 and any(
        a - 20 <= left and b - 20 <= top and left + width <= c + 20 and top + height <= d + 20
        for a, b, c, d in monitors_bounds
    )


def check_pos(x, y, width, height, monitors_bounds):
    return is_window_in_screen_bounds(x, y, width, height, monitors_bounds)


def _volume(hwnd):
    from pycaw.api.audioclient import ISimpleAudioVolume
    from pycaw.utils import AudioUtilities
    owner = window_owner(hwnd)
    if owner:
        for session in AudioUtilities.GetAllSessions():
            if session.Process is not None and session.Process.pid == owner[1]:
                return session._ctl.QueryInterface(ISimpleAudioVolume)
    return None


def get_mute_state(hwnd):
    try:
        volume = _volume(hwnd)
        return volume.GetMute() if volume is not None else 0
    except Exception:
        return 0


def set_mute_state(hwnd, mute):
    try:
        volume = _volume(hwnd)
        if volume is not None:
            volume.SetMute(int(bool(mute)), None)
    except Exception:
        _log.debug("无法调整游戏音量", exc_info=True)


class HwndWindow:
    def __init__(self, exit_event, title, exe_name=None, frame_width=0, frame_height=0, player_id=-1,
                 hwnd_class=None, global_config=None, device_manager=None, top_hwnd_class=None):
        self.app_exit_event = exit_event or Event()
        self.stop_event = Event()
        self.device_manager = device_manager
        self.global_config = global_config
        self.mute_option = global_config.get_config("Basic Options") if global_config else {}
        self.to_handle_mute = True
        self.visible_monitors = []
        self.hwnds = []
        self.hwnd = self.top_hwnd = 0
        self.top_offset_x = self.top_offset_y = 0
        self.real_x_offset = self.real_y_offset = 0
        self.real_width = self.real_height = 0
        self.x = self.y = self.width = self.height = 0
        self.window_width = self.window_height = self.client_width = self.client_height = 0
        self.exists = self.visible = self.pos_valid = False
        self.scaling = 1.
        self.exe_full_path = None
        self._hwnd_title = ""
        self.monitors_bounds = get_monitors_bounds()
        self._identity = None
        self._muted = None
        self._settings = RLock()
        self._last_mute_check = 0.
        self.update_window(title, exe_name, frame_width, frame_height, player_id, hwnd_class, top_hwnd_class)
        self.thread = Thread(target=self.update_window_size, name="GameWindowWatch", daemon=True)
        self.thread.start()

    def update_window(self, title, exe_name, frame_width, frame_height, player_id=-1, hwnd_class=None,
                      top_hwnd_class=None):
        with self._settings:
            self.title = title
            self.exe_names = [exe_name] if isinstance(exe_name, str) else exe_name
            self.player_id = player_id
            self.hwnd_class, self.top_hwnd_class = hwnd_class, top_hwnd_class
            self.frame_width, self.frame_height = frame_width, frame_height
            self.frame_aspect_ratio = frame_width / frame_height if frame_height else 0
        self.do_update_window_size()

    def update_frame_size(self, width, height):
        self.update_window(self.title, self.exe_names, width, height, self.player_id, self.hwnd_class,
                           self.top_hwnd_class)

    def _snapshot(self):
        manager = self.device_manager
        config = getattr(manager, "config", {})
        capture = getattr(manager, "capture_method", None)
        if getattr(capture, "is_browser_capture", False):
            return
        before = self.capture_target_signature, self.visible, self.pos_valid
        previous_hwnd = self.hwnd
        title, hwnd, path, ox, oy, rw, rh, layers = find_hwnd(
            self.title, self.exe_names or config.get("selected_exe"), self.frame_width, self.frame_height,
            player_id=self.player_id, class_name=self.hwnd_class, selected_hwnd=config.get("selected_hwnd", 0),
            top_hwnd_class=self.top_hwnd_class, last_hwnd=self.hwnd)
        identity = window_owner(hwnd)
        if identity is None:
            title, hwnd, path, ox, oy, rw, rh, layers = "", 0, None, 0, 0, 0, 0, []
        if identity != self._identity:
            self._restore_mute()
        self._identity = identity
        self.hwnd, self.hwnds, self.exe_full_path = hwnd, layers, path
        self._hwnd_title = title or ""
        self.real_x_offset, self.real_y_offset, self.real_width, self.real_height = ox, oy, rw, rh
        self.x, self.y, self.window_width, self.window_height, self.client_width, self.client_height, self.scaling = (
            get_window_bounds(hwnd) if hwnd else (0, 0, 0, 0, 0, 0, 1.))
        self.width, self.height = rw or self.client_width, rh or self.client_height
        top = next((row for row in layers if row[0] != hwnd), None)
        self.top_hwnd = top[0] if top else hwnd
        self.top_offset_x, self.top_offset_y = (top[4] - self.x, top[5] - self.y) if top else (0, 0)
        visible = self.is_foreground()
        self.exists = bool(hwnd)
        self.pos_valid = bool(hwnd and not win32gui.IsIconic(hwnd) and check_pos(
            self.x, self.y, self.client_width, self.client_height, self.monitors_bounds))
        if visible != self.visible:
            self.visible = visible
            for observer in tuple(self.visible_monitors):
                try:
                    observer.on_visible(visible)
                except Exception:
                    _log.exception("窗口状态通知失败")
        if before != (self.capture_target_signature, self.visible, self.pos_valid):
            executor = getattr(manager, "executor", None)
            if previous_hwnd and not hwnd:
                communicate.notification.emit("Game Exited", None, True, True, None, None, None)
                if self.mute_option.get("Exit App when Game Exits"):
                    communicate.quit.emit()
            elif before[-1] and not self.pos_valid and executor and not getattr(manager, "in_child_session", False):
                if executor.pause():
                    communicate.notification.emit("Paused because game window is minimized or out of screen!",
                                                  None, True, True, "start", None, None)
            if manager:
                device = manager.get_preferred_device()
                if device and device.get("device") == "windows":
                    device.update(connected=self.exists, width=self.width, height=self.height,
                                  resolution=f"{self.width}x{self.height}")
                    communicate.adb_devices.emit(True)
            sx, sy = self.get_capture_origin()
            communicate.window.emit(self.visible, sx, sy, self.window_width, self.window_height,
                                    self.width, self.height, self.scaling)
        if monotonic() - self._last_mute_check > 2:
            self._last_mute_check = monotonic()
            self.handle_mute()

    def do_update_window_size(self):
        if self.stop_event.is_set() or self.app_exit_event.is_set():
            return
        with self._settings:
            try:
                self._snapshot()
            except (OSError, pywintypes.error):
                _log.debug("目标窗口状态已变化，将重查", exc_info=True)

    def update_window_size(self):
        try:
            while not self.app_exit_event.is_set() and not self.stop_event.is_set():
                self.do_update_window_size()
                self.stop_event.wait(.2)
        finally:
            self._restore_mute()

    def stop(self):
        self.stop_event.set()

    def _front_hwnd_candidates(self):
        return tuple(dict.fromkeys(handle for handle in (self.top_hwnd, self.hwnd) if handle))

    def bring_to_front(self):
        if not self.hwnd or window_owner(self.hwnd) != self._identity:
            self.do_update_window_size()
        if not self.hwnd or window_owner(self.hwnd) != self._identity:
            return False
        for hwnd in self._front_hwnd_candidates():
            try:
                if not win32gui.IsWindow(hwnd):
                    continue
                if win32gui.IsIconic(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(hwnd)
                if is_foreground_window(hwnd):
                    return True
            except (OSError, pywintypes.error):
                continue
        return False

    def try_resize_to(self, resize_to):
        hwnd = self.hwnd
        if not self.mute_option.get("Auto Resize Game Window", True) or not hwnd or window_owner(hwnd) != self._identity:
            return False
        window = GameWindow(hwnd, self._identity[1], self._hwnd_title, self.hwnd_class or "")
        bounds = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 2))["Work"]
        for width, height in resize_to:
            if width <= bounds[2] - bounds[0] and height <= bounds[3] - bounds[1]:
                result = window.resize_client(width, height)
                self.do_update_window_size()
                return result
        return False

    def get_abs_cords(self, x, y):
        left, top = self.get_capture_origin()
        return left + x, top + y

    def get_capture_origin(self):
        return self.x + self.real_x_offset, self.y + self.real_y_offset

    def get_top_window_cords(self, x, y):
        return x + self.real_x_offset - self.top_offset_x, y + self.real_y_offset - self.top_offset_y

    @property
    def capture_target_signature(self):
        return (self.hwnd, self.top_hwnd, self.width, self.height, self.client_width, self.client_height,
                self.real_x_offset, self.real_y_offset, self.real_width, self.real_height,
                tuple(layer[0] for layer in self.hwnds))

    def is_foreground(self):
        return any(is_foreground_window(hwnd) for hwnd in self._front_hwnd_candidates())

    def validate_mute_config(self, key, value):
        if key == "Mute Game while in Background":
            self.handle_mute(value)
        return True, None

    def _restore_mute(self):
        if self._muted is not None:
            hwnd, identity, mute = self._muted
            self._muted = None
            if window_owner(hwnd) == identity:
                set_mute_state(hwnd, mute)

    def handle_mute(self, mute=None):
        with self._settings:
            enabled = self.mute_option.get("Mute Game while in Background") if mute is None else mute
            if not enabled or self.visible or not self.hwnd or not self.to_handle_mute:
                self._restore_mute()
            elif self._muted is None and self._identity is not None and window_owner(self.hwnd) == self._identity:
                self._muted = self.hwnd, self._identity, get_mute_state(self.hwnd)
                set_mute_state(self.hwnd, 1)

    def frame_ratio(self, size):
        return int(size * self.width / self.frame_width) if self.frame_width and self.width else size

    @property
    def hwnd_title(self):
        return self._hwnd_title

    def __str__(self):
        return f"{self._hwnd_title} [{self.hwnd}] {self.width}×{self.height}"
