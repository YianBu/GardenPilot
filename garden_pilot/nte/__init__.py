"""异环（NTE）· 内置任务模块。
"""

from .settings import NteSettings, load_settings, save_settings

__all__ = ["NteTask", "NteSettings", "load_settings", "save_settings"]


def __getattr__(name):
    # 计划预览只读取设置。真正构建任务时才需要图像与窗口依赖。
    if name == "NteTask":
        from .base import NteTask

        return NteTask
    raise AttributeError(name)
