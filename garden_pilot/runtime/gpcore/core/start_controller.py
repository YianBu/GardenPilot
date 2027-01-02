"""Connect startup requests to game launch, capture and readiness checks."""
from time import monotonic
import logging

from PySide6.QtCore import QObject

from garden_pilot.runtime.engine.start import EngineStart
from gpcore import og
from gpcore.core.events import communicate
from gpcore.core.notifications import alert_error, alert_info
from gpcore.device.capture import BaseWindowsCaptureMethod, BrowserCaptureMethod
from gpcore.util.process import WINDOWS_START_METHOD_START, execute, is_admin


_log = logging.getLogger(__name__)


class StartController(EngineStart, QObject):
    STARTED_WINDOW_MIN_SIZE = (100, 100)
    STARTED_WINDOW_STABLE_SECONDS = 2
    STARTED_WINDOW_POLL_INTERVAL = .2

    def __init__(self, app_config, exit_event):
        super().__init__()
        self.config = app_config
        self._init_start_requests(og, communicate, exit_event)
        settings = app_config.get("windows") or {}
        self.start_timeout = app_config.get("start_timeout", 60)
        self.start_exe = settings.get("start_exe", True)
        self.start_method = settings.get("start_method", WINDOWS_START_METHOD_START)
        self.window_stable_seconds = float(settings.get("window_stable_seconds", self.STARTED_WINDOW_STABLE_SECONDS))

    def tr(self, text):
        app = self._runtime.app
        return app.tr(text) if app else text

    @staticmethod
    def _mark_task_enabled(task):
        if not task.enabled:
            task.info_clear()
            task._enabled = True
            task.executor.enqueue_onetime_task(task)
        communicate.task.emit(task)

    def _fail(self, message):
        self._events.starting_emulator.emit(True, self.tr(message), 0)
        return False

    def _wait_until_device_ready(self, refresh_first=True):
        deadline = monotonic() + self.start_timeout
        refresh = refresh_first
        while not self._cancelled():
            if refresh:
                self._runtime.device_manager.do_refresh(True)
            refresh = True
            if self.check_device_error() is None:
                return not self._cancelled()
            remaining = deadline - monotonic()
            if remaining <= 0:
                return self._fail("Start game timeout!")
            self._events.starting_emulator.emit(False, None, int(remaining))
            self._cancel_requested.wait(min(remaining, 2))
        return False

    def _wait_until_started_window_stable(self):
        deadline = monotonic() + self.start_timeout
        previous = None
        since = 0
        while not self._cancelled():
            window = self._runtime.device_manager.hwnd_window
            identity = None
            if window is not None:
                window.do_update_window_size()
                min_w, min_h = self.STARTED_WINDOW_MIN_SIZE
                if window.hwnd and window.width >= min_w and window.height >= min_h:
                    identity = window.hwnd, window.width, window.height
            now = monotonic()
            if identity != previous:
                previous, since = identity, now
            if identity and now - since >= self.window_stable_seconds:
                return True
            if now >= deadline:
                return self._fail("Start game timeout!")
            self._cancel_requested.wait(min(self.STARTED_WINDOW_POLL_INTERVAL, deadline - now))
        return False

    def start_device(self, initial_refresh_done=False):
        manager = self._runtime.device_manager
        device = manager.get_preferred_device()
        if device and not device.get("connected"):
            local = device.get("device") == "windows"
            if local and not is_admin():
                self._fail("PC version requires admin privileges, Please restart this app with admin privileges!")
                self._events.restart_admin.emit()
                return False
            path = manager.get_exe_path(device)
            if not path:
                return self._fail("Game path does not exist, Please open game manually!")
            graphics = self._runtime.global_config.get_config("Launch with DX11") or {}
            args = "-dx11 -d3d11 -force-d3d11" if graphics.get("Launch with DX11") else None
            if self._cancelled():
                return False
            if not execute(path, arguments=args, start_method=self.start_method):
                return self._fail("Start game failed, please start game first")
            if local and not self._wait_until_started_window_stable():
                return False
            initial_refresh_done = False
        if not self._wait_until_device_ready(refresh_first=not initial_refresh_done):
            return False
        self._events.starting_emulator.emit(True, None, 0)
        return True

    def check_gpu_driver_post_processing(self):
        from gpcore.util.gpu_driver_settings import get_enabled_gpu_driver_post_processing

        window = getattr(self._runtime.device_manager, "hwnd_window", None)
        if window is None or not window.hwnd:
            return
        results = get_enabled_gpu_driver_post_processing(target_hwnd=window.hwnd)
        if results:
            message = "\n".join(self.tr("{vendor} {feature} is enabled and may cause malfunctions!").format(
                vendor=item.vendor, feature=item.feature) for item in results)
            _log.warning("%s", message)
            self._events.notification.emit(message, self.tr("GPU Driver Warning"), True, True, "start", None, None)

    def check_resolution(self, frame=None):
        settings = self.config.get("supported_resolution") or {}
        ratio, minimum = settings.get("ratio"), settings.get("min_size")
        capture = self._runtime.device_manager.capture_method
        windows = isinstance(capture, BaseWindowsCaptureMethod)
        basic = self._runtime.global_config.get_config("Basic Options") or {}
        resize = not windows or basic.get("Auto Resize Game Window", True)
        valid, dimensions = self._runtime.executor.check_frame_and_resolution(ratio, minimum, frame=frame)
        if valid or (windows and resize and settings.get("resize_to")
                     and capture.hwnd_window.try_resize_to(settings["resize_to"])):
            return None
        message = self.tr("Resolution {resolution} check failed, some tasks might not work correctly!").format(
            resolution=dimensions)
        if ratio:
            message += self.tr(", the supported ratio is {supported_ratio}").format(supported_ratio=ratio)
        if minimum:
            message += self.tr(", the supported min resolution is {min_size}").format(min_size=f"{minimum[0]}x{minimum[1]}")
        if not resize:
            alert_info(message)
        elif settings.get("force_ratio"):
            return message
        else:
            alert_error(message, tray=True)
        return None

    def check_device_error(self):
        manager = self._runtime.device_manager
        try:
            selected = manager.get_preferred_device()
            if selected is None:
                return self.tr("No game selected!")
            capture = manager.capture_method
            if capture is None:
                return self.tr("Selected capture method is not supported by the game or your system!")
            if isinstance(capture, BrowserCaptureMethod) and not capture.connected():
                capture.start_browser()
            if not capture.connected():
                return self.tr("{} is not connected, please select the game window.").format(selected["nick"])
            if isinstance(capture, BaseWindowsCaptureMethod):
                window = capture.hwnd_window
                if not window.pos_valid and window.hwnd and min(window.window_width, window.window_height) > 0:
                    from gpcore.util.window import resize_window

                    resize_window(window.hwnd, window.window_width, window.window_height)
                    window.do_update_window_size()
                if not window.pos_valid:
                    return self.tr("Window is minimized or out of screen, and don't use full-screen exclusive mode!")
            frame = self.try_capture_a_frame()
            if frame is None:
                return self.tr("Capture failed, please check game window")
            templates = self._runtime.executor.feature_set
            if templates is not None and not templates.check_size(frame):
                return self.tr("Image resource load failed, please try install again.(Don't put the app in Downloads folder)")
            return self.check_resolution(frame)
        except FileNotFoundError:
            raise
        except Exception as error:
            _log.exception("检查游戏连接时出错")
            return self.tr(str(error) or type(error).__name__)

    def try_capture_a_frame(self):
        deadline = monotonic() + min(5., self.start_timeout)
        while not self._cancelled():
            capture = self._runtime.device_manager.capture_method
            frame = capture.get_frame() if capture else None
            if frame is not None and frame.ndim >= 2 and frame.size:
                return frame
            left = deadline - monotonic()
            if left <= 0:
                break
            self._cancel_requested.wait(min(.1, left))
        return None
