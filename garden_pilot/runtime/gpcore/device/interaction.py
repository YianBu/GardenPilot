"""Compatibility import for the Windows and browser input adapters."""
from . import interaction_methods as _input

__all__ = _input.__all__


def __getattr__(name):
    if name in __all__:
        return getattr(_input, name)
    raise AttributeError(name)
