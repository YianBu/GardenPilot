"""Initialize and close one embedded game-engine session."""
import ctypes
from dataclasses import dataclass
import logging
from pathlib import Path
from threading import Lock, current_thread

from garden_pilot.runtime.engine.worker import ExitEvent, Handler
from .util.file import get_path_relative_to_exe
from .util.logger import Logger


_log = logging.getLogger(__name__)


class GpGlobals:
    def __init__(self):
        self.app = self.executor = self.device_manager = self.handler = self.exit_event = None
        self.core = self.config = self.task_manager = self.global_config = self.my_app = None
        self.main_window = None
        self.app_path = get_path_relative_to_exe()
        self.dpi_scaling = 1.
        self.use_dml = False

    def set_use_dml(self):
        self.use_dml = False

    def get_overlay_view(self):
        view = getattr(self.app, "get_overlay_view", None)
        return view() if view else None

    def set_dpi_scaling(self, window):
        handle = window.windowHandle()
        screen = handle.screen() if handle else None
        self.dpi_scaling = screen.devicePixelRatio() if screen else 1.


og = GpGlobals()


@dataclass
class Response:
    code: int = 0
    message: str = ""
    data: object = None


class BaseScene:
    def reset(self):
        pass


class HeadlessApp:
    def __init__(self, config, exit_event=None):
        from .core.events import communicate
        from .core.locale import cfg
        from .core.start_controller import StartController
        from .util.clazz import init_class_by_name

        self.config = config
        self.exit_event = exit_event if exit_event is not None else ExitEvent()
        self.debug = config.get("debug", False)
        self.headless = True
        self.icon = None
        self.global_config = og.global_config
        self.po_translation = self.to_translate = None
        self.locale = cfg.get(cfg.language).value
        self.start_controller = StartController(config, self.exit_event)
        og.app, og.exit_event = self, self.exit_event
        og.handler = Handler(self.exit_event, "EngineApp")
        og.my_app = None
        if config.get("my_app"):
            module, name = config["my_app"]
            og.my_app = init_class_by_name(module, name, self.exit_event)
            if not hasattr(og.my_app, "get_overlay_view"):
                og.my_app.get_overlay_view = self.get_overlay_view
        self._connected = True
        communicate.quit.connect(self.quit)

    def tr(self, key):
        if not key:
            return key
        if self.po_translation is None:
            from .core.translation import get_translations

            loader = self.config.get("translation_loader")
            self.po_translation = (loader() if loader else
                                   get_translations(self.locale.name(), self.config.get("i18n_dir")))
        return self.po_translation.gettext(key) if self.po_translation is not None else key

    def quit(self):
        from .core.events import communicate

        if self._connected:
            self._connected = False
            communicate.quit.disconnect(self.quit)
        self.exit_event.set()

    def get_overlay_view(self):
        return None


App = HeadlessApp


class GPCore:
    def __init__(self, config):
        import pyappify
        from .util.config import Config
        from .util.GlobalConfig import GlobalConfig, register_app_launcher_options, register_basic_options
        from .util.logger import config_logger
        from .util.process import WINDOWS_START_METHOD_START, check_mutex, parse_arguments_to_map

        self.config = config
        self._close_lock = Lock()
        self._closing = False
        self._console_registered = False
        self.exit_event = ExitEvent()
        self._headless_app = None
        self.device_manager = self.task_executor = self.feature_set = self.screenshot = None
        self.hwnd = self.ocr = self.overlay_window = self.init_error = None
        if config.get("check_mutex", True) and not check_mutex():
            raise RuntimeError("此目录已有运行中的引擎")
        config["config_folder"] = config.get("config_folder") or "configs"
        Config.config_folder = config["config_folder"]
        self.debug = config.setdefault("debug", False)
        for name, value in (("version", pyappify.app_version), ("profile", pyappify.app_profile)):
            if value:
                config[name] = value
        settings = config.get("windows")
        if settings:
            settings.setdefault("start_exe", True)
            settings.setdefault("start_method", WINDOWS_START_METHOD_START)
        self.args = parse_arguments_to_map()
        pyappify.logger = Logger.get_logger("pyappify")
        og.config, og.core = config, self
        try:
            config_logger(config)
            self.global_config = GlobalConfig(config.get("global_configs"))
            register_basic_options(self.global_config, enable_blur=callable(config.get("blur_area")))
            register_app_launcher_options(self.global_config, pyappify)
            og.global_config = self.global_config
            og.set_use_dml()
            self._configure_windows()
            self.do_init()
        except BaseException:
            self.quit()
            raise

    def _configure_windows(self):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            if self.debug:
                import win32api

                win32api.SetConsoleCtrlHandler(self.console_handler, True)
                self._console_registered = True
        except Exception:
            _log.debug("无法设置 Windows 控制台或 DPI", exc_info=True)

    @property
    def app(self):
        return self.headless_app

    @property
    def headless_app(self):
        if self._headless_app is None:
            self._headless_app = HeadlessApp(self.config, self.exit_event)
        return self._headless_app

    def should_init_task_manager_headless(self):
        return True

    def init_device_manager(self):
        from .device.DeviceManager import DeviceManager

        if self.device_manager is None:
            self.device_manager = DeviceManager(self.config, self.exit_event, self.global_config)
            og.device_manager = self.device_manager

    def do_init(self):
        from .core.screenshot import Screenshot
        from .core.tasks import TaskManager
        from .feature.FeatureSet import FeatureSet
        from .task.TaskExecutor import TaskExecutor

        self.init_device_manager()
        self.screenshot = Screenshot(self.exit_event, self.debug)
        templates = self.config.get("template_matching")
        if templates is not None:
            forwarded = ("template_folder", "default_horizontal_variance", "default_vertical_variance",
                         "default_threshold", "feature_processor", "hcenter_features", "vcenter_features")
            settings = {name: templates[name] for name in forwarded if name in templates}
            self.feature_set = FeatureSet(self.debug, templates.get("coco_feature_json"), **settings)
        self.task_executor = TaskExecutor(
            self.device_manager, wait_until_settle_time=self.config.get("wait_until_settle_time", 1),
            exit_event=self.exit_event, feature_set=self.feature_set, config_folder=self.config["config_folder"],
            debug=self.debug, global_config=self.global_config,
            ocr_target_height=(self.config.get("ocr") or {}).get("target_height", 0), config=self.config)
        og.executor = self.task_executor
        og.task_manager = TaskManager(
            self.task_executor, self.headless_app, onetime_tasks=self.config.get("onetime_tasks", ()),
            trigger_tasks=self.config.get("trigger_tasks", ()), scene=self.config.get("scene"))
        return True

    def start_runtime(self):
        if self.exit_event.is_set():
            raise RuntimeError("引擎已关闭")
        self.device_manager.refresh()

    def start(self):
        self.start_runtime()
        self.task_executor.start()

    @staticmethod
    def find_task_by_name(tasks, task):
        label = task.casefold()
        named = [(entry, (entry.name.casefold(), type(entry).__name__.casefold())) for entry in tasks]
        exact = [entry for entry, names in named if label in names]
        matches = exact or [entry for entry, names in named if any(label in value for value in names)]
        if len(matches) > 1:
            names = ", ".join(type(entry).__name__ for entry in matches)
            raise ValueError(f'Multiple tasks matched "{task}": {names}')
        return matches[0] if matches else None

    def _register_task(self, task, tasks):
        task._executor = self.task_executor
        task._app = self.headless_app
        task.after_init(executor=self.task_executor, scene=self.task_executor.scene)
        task.post_init()
        tasks.append(task)
        return task

    @staticmethod
    def _class_match(tasks, cls):
        exact = next((entry for entry in tasks if type(entry) is cls), None)
        return exact if exact is not None else next((entry for entry in tasks if isinstance(entry, cls)), None)

    def get_onetime_task(self, task):
        from .task.task import BaseTask, TriggerTask

        tasks = self.task_executor.onetime_tasks
        if isinstance(task, int):
            if 1 <= task <= len(tasks):
                return tasks[task - 1]
            raise IndexError(f"Task index {task} is out of range. Available range is 1-{len(tasks)}")
        if isinstance(task, str):
            match = self.find_task_by_name(tasks, task)
            if match is not None:
                return match
            raise ValueError(f"Task not found: {task}")
        if isinstance(task, type):
            if not issubclass(task, BaseTask) or issubclass(task, TriggerTask):
                raise ValueError(f"Expected a one-time task class: {task}")
            match = self._class_match(tasks, task)
            if match is not None:
                return match
            return self._register_task(task(executor=self.task_executor, app=self.headless_app), tasks)
        if task in tasks:
            return task
        raise ValueError(f"Unsupported one-time task selector: {task}")

    def get_trigger_task(self, task):
        from .task.task import TriggerTask

        tasks = self.task_executor.trigger_tasks
        if isinstance(task, str):
            match = self.find_task_by_name(tasks, task)
            if match is not None:
                return match
        elif isinstance(task, type) and issubclass(task, TriggerTask):
            match = self._class_match(tasks, task)
            if match is not None:
                return match
            return self._register_task(task(executor=self.task_executor, app=self.headless_app), tasks)
        elif isinstance(task, TriggerTask):
            return task if task in tasks else self._register_task(task, tasks)
        raise ValueError(f"Unsupported trigger task selector: {task}")

    def get_task(self, task):
        from .task.task import TriggerTask

        if isinstance(task, str):
            for trigger, choices in ((False, self.task_executor.onetime_tasks),
                                     (True, self.task_executor.trigger_tasks)):
                match = self.find_task_by_name(choices, task)
                if match is not None:
                    return match, trigger
            raise ValueError(f"Task not found: {task}")
        if isinstance(task, TriggerTask) or (isinstance(task, type) and issubclass(task, TriggerTask)):
            return self.get_trigger_task(task), True
        return self.get_onetime_task(task), False

    def run_task(self, task=1, exit_after=False):
        chosen, trigger = self.get_task(task)
        return self.run_trigger_task(chosen) if trigger else self.run_onetime_task(chosen, exit_after)

    def run_onetime_task(self, task, exit_after=False):
        if not self.headless_app.start_controller.do_start(task, exit_after=exit_after):
            raise RuntimeError(f"Start task failed: {task.name}")
        self.wait_task(task)
        return True

    def run_trigger_task(self, task):
        self.config["trigger_tasks"] = [[type(task).__module__, type(task).__name__]]
        for entry in self.task_executor.trigger_tasks:
            if entry is not task:
                entry.disable()
        self.task_executor.trigger_tasks = [task]
        if not self.headless_app.start_controller.do_start(task):
            raise RuntimeError(f"Start trigger task failed: {task.name}")
        self.wait_task()
        return True

    def wait_task(self, task=None):
        try:
            while not self.exit_event.is_set():
                if task is not None and not task.enabled and self.task_executor.current_task is not task:
                    break
                self.exit_event.wait(.2)
        except KeyboardInterrupt:
            self.exit_event.set()
        finally:
            if task is not None:
                self.exit_event.set()
            thread = self.task_executor.thread
            if self.exit_event.is_set() and thread and thread is not current_thread():
                thread.join(timeout=10)

    def console_handler(self, event):
        import win32con

        if event == win32con.CTRL_C_EVENT:
            from garden_pilot.runtime.engine.diagnostics import dump_thread_state

            path = Path(self.config.get("log_file") or "logs/engine.log").with_name("thread_dumps.txt")
            try:
                dump_thread_state(path)
            except (OSError, RuntimeError):
                _log.warning("无法保存引擎线程诊断", exc_info=True)
        if event in (win32con.CTRL_C_EVENT, win32con.CTRL_CLOSE_EVENT, win32con.CTRL_LOGOFF_EVENT,
                     win32con.CTRL_SHUTDOWN_EVENT):
            self.quit()
        return True

    def quit(self):
        with self._close_lock:
            if self._closing:
                return
            self._closing = True

        def clean(operation):
            try:
                operation()
            except Exception:
                _log.exception("关闭引擎组件失败")

        self.exit_event.set()
        if self._headless_app is not None:
            clean(self._headless_app.quit)
        if self.screenshot is not None:
            clean(self.screenshot.disconnect)
        executor = self.task_executor
        if executor is not None:
            if executor.thread is None:
                clean(executor.destroy)
            elif executor.thread is not current_thread():
                # The host may hand keyboard and capture to another game as soon
                # as we return. A running task still owns those resources.
                clean(executor.thread.join)
        if self.device_manager is not None:
            clean(self.device_manager.close)
        for worker in tuple(self.exit_event.to_stops):
            if isinstance(worker, Handler) and worker.thread is not current_thread():
                clean(lambda: worker.join(timeout=1))
        if self._console_registered:
            import win32api

            clean(lambda: win32api.SetConsoleCtrlHandler(self.console_handler, False))
        if og.core is self:
            from .util.logger import close_logger

            clean(close_logger)


def run_task(config, task=1, debug=False, exit_after=False):
    from .task.task import TriggerTask

    options = dict(config, use_gui=False, debug=debug)
    cls = task if isinstance(task, type) else type(task)
    if issubclass(cls, TriggerTask):
        options["trigger_tasks"] = [[cls.__module__, cls.__name__]]
    core = GPCore(options)
    try:
        return core.run_task(task, exit_after=exit_after)
    finally:
        core.quit()
