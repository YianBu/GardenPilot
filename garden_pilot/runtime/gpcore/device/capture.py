"""Compatibility exports for project capture adapters."""
from . import capture_methods as _methods
from .capture_methods import bitblt as _gdi

CAPTURE_BUSY_WAIT = 0.06
__all__ = [*_methods.__all__, "CAPTURE_BUSY_WAIT"]


def __getattr__(name):
    if name == "render_full":
        return _gdi.render_full
    if name in _methods.__all__:
        return getattr(_methods, name)
    raise AttributeError(name)
