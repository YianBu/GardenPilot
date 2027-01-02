"""Game-frame and OCR services for the serial engine dispatcher."""
import logging
import time

from garden_pilot.runtime.engine.dispatch import EngineDispatch
from garden_pilot.runtime.engine.ocr import OcrError, OcrModels, create_backend
from garden_pilot.runtime.engine.worker import ExitEvent
from gpcore.core.events import communicate
from gpcore.task.exceptions import CaptureException, WaitFailedException
from gpcore.util.GlobalConfig import basic_options
from gpcore.util.process import is_cuda_12_or_above, prevent_sleeping
from gpcore.util.window import ratio_text_to_number


_log = logging.getLogger(__name__)


class TaskExecutor(EngineDispatch):
    def __init__(self, device_manager, wait_until_timeout=10, wait_until_settle_time=-1,
                 exit_event=None, feature_set=None, ocr_lib=None, config_folder=None, debug=False,
                 global_config=None, ocr_target_height=0, config=None):
        from gpcore.core.locale import cfg

        self.device_manager = device_manager
        device_manager.executor = self
        self.exit_event = exit_event if exit_event is not None else ExitEvent()
        self.config = {} if config is None else config
        self.config_folder = config_folder or "config"
        self.global_config = global_config
        self.basic_options = (global_config.get_config(basic_options) or {}) if global_config else {}
        self.feature_set = feature_set
        self.scene = None
        self.debug, self.debug_mode = bool(debug), False
        self.wait_scene_timeout = wait_until_timeout
        self.wait_until_settle_time = wait_until_settle_time
        self.wait_until_check_delay = self.config.get("wait_until_check_delay", .05)
        self._frame = self._preview = None
        self._last_frame_time = 0
        self.locale = cfg.get(cfg.language).value
        self.text_fix = {}
        self.ocr_target_height = ocr_target_height
        self.load_tr()
        self._ocr_models = OcrModels(self.config.get("ocr"))
        self._ocr_lib = self._ocr_models.models
        if self._ocr_models.options:
            self.config["ocr"] = self._ocr_models.options
        if ocr_lib is not None:
            self._ocr_lib["default"] = ocr_lib
        self._init_dispatch(communicate, lambda active: prevent_sleeping(active))
        self.blur_overlay_processor = self._open_overlay()
        self.init_default_ocr()

    def _open_overlay(self):
        area = self.config.get("blur_area")
        if not callable(area):
            return None
        from gpcore.util.blur import BlurOverlayProcessor, get_blur_algorithm

        overlay = BlurOverlayProcessor(
            area, lambda: bool(self.basic_options.get("Enable Blur", False)),
            communicate.blur_overlay.emit, communicate.clear_blur_overlay.emit, self.exit_event,
            algorithm=lambda: get_blur_algorithm(self.global_config),
            interval=lambda: self.basic_options.get("Blur Interval", 1))
        communicate.window.connect(overlay.set_visible)
        return overlay

    def load_tr(self):
        from gpcore.core.translation import get_ocr_translations

        try:
            self.ocr_po_translation = get_ocr_translations(self.locale.name())
        except Exception:
            self.ocr_po_translation = None
            _log.debug("未加载 OCR 翻译", exc_info=True)

    @property
    def interaction(self):
        return self.device_manager.interaction

    @property
    def method(self):
        return self.device_manager.capture_method

    def ocr_lib(self, name="default"):
        return self._ocr_models.get(name, self._create_ocr_lib)

    def init_default_ocr(self):
        self._ocr_init_thread = self._ocr_models.warm(self.ocr_lib, self.exit_event.is_set)

    def _create_ocr_lib(self, name):
        if self.exit_event.is_set():
            raise OcrError("引擎已停止")
        profile = self._ocr_models.options[name]
        if profile.get("download_models"):
            raise OcrError("旧 OCR 模型自动下载已停用，请使用随程序提供的本地模型")
        kind = self._ocr_models.backend_name(name)
        device = "gpu" if kind == "paddleocr" and is_cuda_12_or_above() else "cpu"
        try:
            return create_backend(kind, profile.get("params"), logger=_log, paddle_device=device)
        except OcrError:
            raise
        except Exception as error:
            raise OcrError(f"无法初始化 OCR 后端 {kind}") from error

    @staticmethod
    def _valid_frame(frame):
        return frame is not None and frame.ndim >= 2 and bool(frame.size)

    def check_frame_and_resolution(self, supported_ratio, min_size, time_out=8., frame=None):
        if supported_ratio is None and min_size is None:
            return True, "0x0"
        deadline = time.monotonic() + time_out
        while not self._valid_frame(frame) and not self.exit_event.is_set() and time.monotonic() < deadline:
            capture = self.method
            frame = capture.get_frame() if capture is not None else None
            if not self._valid_frame(frame):
                self.exit_event.wait(min(.1, max(0, deadline - time.monotonic())))
        if not self._valid_frame(frame):
            return False, "0x0"
        height, width = frame.shape[:2]
        if supported_ratio is not None:
            ratio = ratio_text_to_number(supported_ratio)
            if abs(width / height - ratio) > ratio * .01:
                communicate.screenshot.emit(frame, "resolution_error", False, None)
                return False, f"{width}x{height}"
        sufficient = min_size is None or (width >= min_size[0] and height >= min_size[1])
        return sufficient, f"{width}x{height}"

    def connected(self):
        capture = self.method
        return capture is not None and capture.connected()

    def can_capture(self):
        return (self.device_manager.get_preferred_device() is not None and self.connected()
                and self.interaction is not None and self.interaction.should_capture())

    def next_frame(self, time_out=6):
        self.reset_scene(check_enabled=False)
        deadline = float("inf") if time_out is None else time.monotonic() + max(0, time_out)
        while True:
            self.check_enabled(check_pause=False)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            stamp = self._get_wake_version()
            paused = self.blocked_by_pause() and not self.debug_mode
            if not paused and self.can_capture():
                capture = self.method
                frame = capture.get_frame() if capture is not None else None
                self.check_enabled(check_pause=False)
                if self._valid_frame(frame):
                    self._frame = frame
                    self._last_frame_time = time.time()
                    self._preview = (time.monotonic(), frame)
                    overlay = self.blur_overlay_processor
                    if overlay is not None:
                        overlay.next_frame(frame)
                    return frame
            self._wait_for_activity(min(.15, remaining), stamp)

    def nullable_frame(self):
        return self._frame

    def recent_preview(self, max_age=5):
        preview = getattr(self, "_preview", None)
        if preview is not None and time.monotonic() - preview[0] <= max_age:
            return preview[1].copy()
        return None

    @property
    def frame(self):
        self.check_enabled()
        ttl = self.config.get("frame_reuse_ttl", 0)
        if self._frame is None or (ttl > 0 and time.time() - self._last_frame_time > ttl):
            return self.next_frame()
        return self._frame

    def wait_condition(self, condition, time_out=0, pre_action=None, post_action=None, settle_time=-1,
                       raise_if_not_found=False):
        if self.exit_event.is_set():
            if raise_if_not_found:
                raise WaitFailedException()
            return None
        self.reset_scene(check_enabled=False)
        deadline = time.monotonic() + (time_out or self.wait_scene_timeout)
        hold = max(0, getattr(self, "wait_until_settle_time", 0) if settle_time < 0 else settle_time)
        since = None
        while not self.exit_event.is_set() and time.monotonic() < deadline:
            if pre_action is not None:
                pre_action()
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.exit_event.is_set():
                break
            frame = self.next_frame(time_out=remaining)
            if time.monotonic() >= deadline or self.exit_event.is_set():
                break
            result = condition() if frame is not None else None
            now = time.monotonic()
            if result and now < deadline and not self.exit_event.is_set():
                since = now if since is None else since
                if now - since >= hold:
                    return result
            else:
                since = None
                if frame is not None and post_action is not None and now < deadline and not self.exit_event.is_set():
                    post_action()
            self._wait_for_activity(min(self.wait_until_check_delay, max(0, deadline - time.monotonic())))
        if raise_if_not_found:
            raise WaitFailedException()
        return None

    def reset_scene(self, check_enabled=True):
        if check_enabled:
            self.check_enabled()
        self._frame = None
        if self.scene is not None:
            self.scene.reset()

    def _prepare_task_for_run(self, is_trigger_task):
        if getattr(self.current_task, "needs_frame", True) and self._frame is None:
            if self.next_frame(time_out=4) is None and not is_trigger_task:
                raise CaptureException("任务开始前未获得有效游戏画面")

    def _release_executor_media(self):
        overlay = self.blur_overlay_processor
        if overlay is not None:
            communicate.window.disconnect(overlay.set_visible)
            overlay.close()
            self.blur_overlay_processor = None
        self._frame = self._preview = None


def error_screenshot_name(task, error=None):
    return f"error_{getattr(task, 'name', task)}"
