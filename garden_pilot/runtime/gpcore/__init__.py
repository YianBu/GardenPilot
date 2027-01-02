"""Compatibility package for GardenPilot's embedded engines."""
from importlib import import_module

from garden_pilot.runtime.engine.worker import ExitEvent, Handler
from .core.icons import Icon
from .util.file import get_path_relative_to_exe
from .util.logger import Logger


def _exports():
    table = {
        "core.events": "communicate",
        "task.TaskExecutor": "TaskExecutor",
        "task.task": "BaseTask TriggerTask FindFeature OCR",
        "task.exceptions": "CannotFindException TaskDisabledException FinishedException WaitFailedException CaptureException",
        "device.DeviceManager": "DeviceManager",
        "device.interaction": ("DoNothingInteraction BaseInteraction BrowserInteraction PostMessageInteraction "
                               "GenshinInteraction ForegroundPostMessageInteraction PyDirectInteraction"),
        "device.capture": ("ImageCaptureMethod BaseCaptureMethod BrowserCaptureMethod WindowsGraphicsCaptureMethod "
                           "BitBltCaptureMethod DesktopDuplicationCaptureMethod ForegroundBitBltCaptureMethod"),
        "feature.Feature": "Feature",
        "feature.FeatureSet": "FeatureSet",
        "feature.Box": ("Box find_boxes_by_name relative_box crop_image average_width find_boxes_within_boundary "
                        "get_bounding_box find_box_by_name find_highest_confidence_box sort_boxes"),
        "util.GlobalConfig": "GlobalConfig register_app_launcher_options register_basic_options",
        "util.config": "Config ConfigOption",
        "util.clazz": "init_class_by_name",
        "util.logger": "config_logger",
        "util.process": "check_mutex get_first_gpu_free_memory_mib parse_arguments_to_map WINDOWS_START_METHOD_START",
        "util.file": "install_path_isascii",
        "util.window": "windows_graphics_available",
        "util.collection": "safe_get",
        "util.color": ("find_color_rectangles mask_white color_range_to_bound calculate_color_percentage "
                       "get_mask_in_color_range is_pure_black"),
        "_session": "GPCore HeadlessApp App BaseScene GpGlobals Response og run_task",
    }
    return {name: module for module, group in table.items() for name in group.split()}


_MODULES = _exports()
__all__ = ["ExitEvent", "Handler", "Icon", "Logger", "get_path_relative_to_exe", *_MODULES]


def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module("." + _MODULES[name], __name__), name)
    globals()[name] = value
    return value
