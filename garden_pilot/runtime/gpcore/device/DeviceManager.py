"""Select and bind the desktop or cloud capture/input pair for a game engine."""

import logging
from os import environ
from pathlib import Path
from threading import RLock

from garden_pilot.runtime.engine.errors import CaptureException
from garden_pilot.runtime.engine.win32 import find_all_visible_windows, find_hwnd, get_window_bounds, ratio_text_to_number
from garden_pilot.runtime.engine.worker import ExitEvent, Handler
from garden_pilot.runtime.engine.window_frames import window_owner
from gpcore.core.events import communicate
from gpcore.device.capture_methods import BrowserCaptureMethod, HwndWindow, update_capture_method
from gpcore.device.interaction_methods import (
    BrowserInteraction, ForegroundPostMessageInteraction, GenshinInteraction,
    PostMessageInteraction, PyDirectInteraction, PynputInteraction,
)
from gpcore.util.config import Config
from gpcore.util.process import kill_exe


_log = logging.getLogger("gpcore.device")
_INPUTS = {
    "ForegroundPostMessage": ForegroundPostMessageInteraction,
    "Genshin": GenshinInteraction,
    "PostMessage": PostMessageInteraction,
    "PyDirect": PyDirectInteraction,
    "Pynput": PynputInteraction,
}
_FILTERS = ("title", "hwnd_class", "top_hwnd_class")
_RETIRED_ROUTES = {"adb", "ipc", "emulator", "android", "nemu"}


def _names(values):
    return [values] if isinstance(values, str) else list(values or ())


def _input_name(value):
    return value if isinstance(value, str) else value.__name__


class DeviceManager:
    def __init__(self, app_config, exit_event=None, global_config=None):
        self.exit_event = exit_event if exit_event is not None else ExitEvent()
        self.global_config = global_config
        self.executor = None
        self.debug = app_config.get("debug", False)
        self.windows_capture_config = self._options(app_config.get("windows"))
        self.browser_config = self._options(app_config.get("browser"))
        self.capture_method = self.interaction = self.hwnd_window = None
        self.device_dict = {}
        self._route = None
        self._refresh_lock = RLock()
        self._closed = False
        self._active_capture = self._active_interaction = None
        self.in_child_session = environ.get("GARDENPILOT_CHILD_RUNNER") == "1"
        ratio = (app_config.get("supported_resolution") or {}).get("ratio")
        self.supported_ratio = ratio_text_to_number(ratio) if ratio else None
        # Desktop capture stays the default whenever a game window profile
        # exists; an optional cloud-browser section alone must not turn a
        # desktop engine into cloud capture.
        default = "windows" if self.windows_capture_config is not None else (
            "browser" if self.browser_config is not None else "windows")
        self.config = Config("devices", {
            "preferred": "", "pc_full_path": "", "capture": default,
            "selected_exe": "", "selected_hwnd": 0, "interaction": "",
            "chosen": default,
        })
        previous = self.config.get("capture")
        preferred = self.config.get("preferred")
        chosen = self.config.get("chosen")
        retired = isinstance(previous, str) and previous.casefold() in _RETIRED_ROUTES
        # Files written before an explicit choice was recorded may hold the old
        # automatic cloud default; restore the game-window route for them.
        stale_cloud = (previous == "browser" and self.windows_capture_config is not None
                       and chosen != "browser")
        changes = {}
        if (not isinstance(previous, str) or retired or previous == "browser" and self.browser_config is None
                or stale_cloud or default == "browser" and previous != "browser"):
            changes.update(capture=default, preferred="browser" if default == "browser" else "",
                           chosen=default)
        elif preferred and preferred != "pc" and preferred != "browser" and not str(preferred).startswith("pc_"):
            changes["preferred"] = ""
        elif chosen not in ("windows", "browser"):
            changes["chosen"] = previous if previous in ("windows", "browser") else default
        if retired:
            changes.update(selected_hwnd=0, selected_exe="", pc_full_path="")
        else:
            handle = self.config.get("selected_hwnd")
            if type(handle) is not int or handle < 0:
                changes["selected_hwnd"] = 0
        if changes:
            self.config.update(changes)
        self.win_interaction_class = self._input_class(self.config.get("interaction"))
        self.handler = Handler(self.exit_event, "RefreshGameDevice")
        if self.windows_capture_config is not None and self.get_preferred_capture() != "browser":
            self._configure_window(self.windows_capture_config)

    @staticmethod
    def _options(options):
        return None if options is None else dict(options)

    def _input_class(self, wanted):
        choices = (self.windows_capture_config or {}).get("interaction")
        if not isinstance(choices, (list, tuple)):
            choices = [choices] if choices is not None else []
        choices = [item for item in choices if isinstance(item, (str, type))]
        active = next((item for item in choices if _input_name(item) == wanted), choices[0] if choices else "Pynput")
        return _INPUTS.get(active, PynputInteraction) if isinstance(active, str) else active

    def _configure_window(self, options, exe=None):
        args = (options.get("title"), _names(options.get("exe") or exe), 0, 0, -1, options.get("hwnd_class"))
        top_class = options.get("top_hwnd_class")
        if self.hwnd_window is None:
            self.hwnd_window = HwndWindow(self.exit_event, *args, top_hwnd_class=top_class,
                                          global_config=self.global_config, device_manager=self)
        else:
            self.hwnd_window.update_window(*args, top_hwnd_class=top_class)
        return self.hwnd_window

    @staticmethod
    def _window_record(handle, title, path, width, height, exe):
        return {"imei": f"pc_{handle}" if handle else "pc", "device": "windows", "address": "",
                "nick": title, "hwnd": title, "real_hwnd": handle, "exe": exe, "full_path": path,
                "width": width, "height": height, "connected": bool(handle), "capture": "windows",
                "resolution": f"{width}x{height}"}

    def _windows(self, options, selected, *, keep_saved_path):
        if options is None:
            return []
        title, kind = options.get("title"), options.get("hwnd_class")
        exe = _names(options.get("exe") or (self.config.get("selected_exe") if keep_saved_path else None))
        if not (exe or title or kind or selected):
            windows = []
            for handle, caption, executable, path in find_all_visible_windows():
                _, _, _, _, width, height, _ = get_window_bounds(handle)
                if width > 0 and height > 0:
                    windows.append(self._window_record(handle, caption, path, width, height, executable))
            return windows
        caption, handle, path, _, _, width, height, _ = find_hwnd(
            title, exe, 0, 0, class_name=kind, selected_hwnd=selected, top_hwnd_class=options.get("top_hwnd_class"))
        if keep_saved_path and not path:
            path = self.config.get("pc_full_path")
        return [self._window_record(handle, caption or (exe[0] if exe else "游戏窗口"), path, width, height, exe)]

    def _store_windows(self, entries):
        self.device_dict = {**{key: entry for key, entry in self.device_dict.items() if entry["device"] != "windows"},
                            **{entry["imei"]: entry for entry in entries}}

    def update_pc_device(self):
        entries = self._windows(self.windows_capture_config, self.config.get("selected_hwnd", 0), keep_saved_path=True)
        self._store_windows(entries)
        if entries and entries[0]["connected"] and entries[0]["full_path"]:
            path = entries[0]["full_path"]
            if path != self.config.get("pc_full_path"):
                self.config["pc_full_path"] = path
        return entries[0]["imei"] if entries else None

    def update_browser_device(self):
        if not self.browser_config:
            return
        width, height = self.browser_config.get("resolution", (1280, 720))
        capture = self.capture_method
        self.device_dict["browser"] = {
            "address": self.browser_config.get("url"), "imei": "browser", "device": "browser",
            "nick": self.browser_config.get("nick", "云游戏浏览器"), "width": width, "height": height,
            "resolution": f"{width}x{height}", "connected": isinstance(capture, BrowserCaptureMethod) and capture.connected(),
        }

    def get_devices(self):
        return list(self.device_dict.values())

    def get_preferred_device(self):
        devices = self.device_dict
        if self.config.get("capture") == "browser":
            return devices.get("browser")
        saved = devices.get(self.config.get("preferred"))
        if saved and saved["device"] == "windows":
            return saved
        windows = [entry for entry in devices.values() if entry["device"] == "windows"]
        return next((entry for entry in windows if entry["connected"]), windows[0] if windows else None)

    def get_preferred_capture(self):
        return self.config.get("capture")

    def set_capture(self, value):
        if not isinstance(value, str) or value.casefold() in _RETIRED_ROUTES:
            raise CaptureException("仅支持 Windows 窗口和云浏览器")
        with self._refresh_lock:
            if self.config.get("capture") != value:
                self.config["capture"] = value
                self.config["chosen"] = "browser" if value == "browser" else "windows"
                self.refresh()

    def set_interaction(self, value):
        if not isinstance(value, (str, type)):
            raise CaptureException("输入方式无效")
        with self._refresh_lock:
            name = _input_name(value)
            selected = _INPUTS.get(name, self._input_class(name)) if isinstance(value, str) else value
            self.config["interaction"] = name
            self.win_interaction_class = selected
            self.start()

    def refresh(self):
        return self.handler.post(self.do_refresh, remove_existing=True, skip_if_running=True)

    def do_refresh(self, current=False):
        with self._refresh_lock:
            if self._closed or self.exit_event.is_set():
                return False
            if self.get_preferred_capture() != "browser":
                self.update_pc_device()
            self.update_browser_device()
            return self.do_start()

    def start(self):
        return self.handler.post(self.do_start, remove_existing=True, skip_if_running=True)

    def _release(self):
        interaction, self.interaction = self.interaction, None
        capture, self.capture_method = self.capture_method, None
        self._route = self._active_capture = self._active_interaction = None
        try:
            if interaction is not None:
                interaction.on_destroy()
        finally:
            if capture is not None:
                capture.close()

    def _bind_window(self, entry):
        options = self.windows_capture_config or {}
        choice = self.get_preferred_capture()
        old_window = self.hwnd_window
        if old_window is not None:
            # Refresh the bound window without changing selection before releasing held input.
            current = ("windows", old_window.hwnd, old_window._identity, choice, self.win_interaction_class)
            if (self._route == current and entry["real_hwnd"] == old_window.hwnd
                    and self.capture_method is not None and self.capture_method.connected()):
                return
        self._release()
        window = self._configure_window(options, entry.get("exe"))
        if not window.exists or window.hwnd != entry["real_hwnd"]:
            entry["connected"] = False
            return
        method = update_capture_method(options, None, window, exit_event=self.exit_event, selected_method=choice)
        if method is None:
            entry["connected"] = False
            return
        try:
            interaction = self.win_interaction_class(method, window)
        except BaseException:
            method.close()
            raise
        self.capture_method, self.interaction = method, interaction
        self._route = ("windows", window.hwnd, window._identity, choice, self.win_interaction_class)
        self._active_capture, self._active_interaction = choice, self.win_interaction_class

    def _bind_browser(self, entry):
        if not isinstance(self.capture_method, BrowserCaptureMethod):
            self._release()
            self.capture_method = BrowserCaptureMethod(self.browser_config, self.exit_event)
            self.interaction = BrowserInteraction(self.capture_method)
        if not self.capture_method.connected():
            self.capture_method.start_browser()
        entry["connected"] = self.capture_method.connected()
        self._active_capture = self._active_interaction = "browser"

    def do_start(self):
        with self._refresh_lock:
            if self._closed or self.exit_event.is_set():
                return False
            entry = self.get_preferred_device()
            if entry is None:
                self._release()
                return False
            if entry["device"] == "windows":
                self._bind_window(entry)
            elif entry["device"] == "browser":
                self._bind_browser(entry)
            communicate.adb_devices.emit(True)
            return self.device_connected()

    def device_connected(self):
        return bool(self.capture_method is not None and self.capture_method.connected())

    def get_exe_path(self, device):
        if not device or device.get("device") != "windows":
            return None
        path = device.get("full_path") or self.config.get("pc_full_path")
        calculate = (self.windows_capture_config or {}).get("calculate_pc_exe_path")
        if calculate:
            try:
                path = calculate(path if path != "none" else None) if callable(calculate) else calculate
            except Exception:
                _log.warning("无法确定游戏启动路径", exc_info=True)
                return None
        return str(path) if path and ("://" in str(path) or Path(path).is_file()) else None

    def stop_hwnd(self):
        window = self.hwnd_window
        if window and window.exe_full_path and window._identity and window_owner(window.hwnd) == window._identity:
            kill_exe(abs_path=window.exe_full_path)

    def ensure_capture(self, config):
        return self._switch(config, exact_profile=True)

    def update_capture(self, config):
        return self._switch(config, exact_profile=False)

    def _switch(self, config, *, exact_profile):
        with self._refresh_lock:
            if self._closed or self.exit_event.is_set():
                raise CaptureException("引擎已停止")
            if "windows" in config:
                self._switch_window(dict(config["windows"]), exact_profile)
            elif "browser" in config:
                options = (self.browser_config or {}) | config["browser"]
                if options != self.browser_config:
                    self._release()
                    self.browser_config = options
                self.update_browser_device()
                self.config.update(preferred="browser", capture="browser", chosen="browser")
                if not self.do_start():
                    raise CaptureException("云游戏窗口尚未连接")
            else:
                raise CaptureException("仅支持 Windows 窗口和云浏览器")

    def _switch_window(self, settings, exact_profile):
        options = dict(self.windows_capture_config or {})
        if exact_profile:
            for field in _FILTERS:
                options.pop(field, None)
        if "selected_hwnd" in settings or exact_profile or any(key in settings for key in (*_FILTERS, "exe")):
            selected = settings.get("selected_hwnd", 0)
        else:
            selected = self.config.get("selected_hwnd", 0)
        options.update({key: settings[key] for key in (*_FILTERS, "exe") if key in settings})
        windows = self._windows(options, selected, keep_saved_path=False)
        entry = next((row for row in windows if row["connected"] and (not selected or row["real_hwnd"] == selected)), None)
        if entry is None:
            raise CaptureException("无法找到要切换的游戏窗口")
        current = self.get_preferred_capture()
        default = "windows" if exact_profile or current == "browser" else current
        value = settings.get("capture_method", settings.get("capture", default))
        methods = _names(value)
        if any(not isinstance(item, str) or item.casefold() in _RETIRED_ROUTES or item == "browser" for item in methods):
            raise CaptureException("仅支持 Windows 窗口截图")
        choice = methods[0] if methods else "windows"
        if choice == "browser":
            choice = "windows"
        if "capture_method" in settings and methods and choice != "windows":
            original = _names(options.get("capture_method"))
            options["capture_method"] = list(dict.fromkeys(methods + original))
        interaction = settings.get("interaction")
        if interaction is not None and not isinstance(interaction, (str, type)):
            raise CaptureException("输入方式无效")
        values = dict(preferred=entry["imei"], capture=choice, chosen="windows",
                      selected_hwnd=entry["real_hwnd"],
                      selected_exe=entry["exe"] or "", pc_full_path=entry["full_path"] or "")
        if interaction is not None:
            values["interaction"] = _input_name(interaction)
        self._release()
        self.config.update(values)
        self.windows_capture_config = options
        self._store_windows(windows)
        if interaction is not None:
            self.win_interaction_class = _INPUTS.get(interaction, self._input_class(interaction)) if isinstance(interaction, str) else interaction
        if not self.do_start():
            raise CaptureException("游戏窗口尚未连接")
        resolution = settings.get("resolution")
        if resolution and not self.hwnd_window.try_resize_to([resolution]):
            raise CaptureException("无法调整游戏窗口尺寸")

    def close(self):
        with self._refresh_lock:
            if self._closed:
                return
            self._closed = True
            if self.hwnd_window is not None:
                self.hwnd_window.stop()
            self._release()
