"""Load an engine service from its declared module and class names."""
from importlib import import_module


def init_class_by_name(module_name, class_name, *args, **kwargs):
    factory = getattr(import_module(module_name), class_name)
    if not callable(factory):
        raise TypeError(f"引擎服务不可调用：{module_name}.{class_name}")
    return factory(*args, **kwargs)
