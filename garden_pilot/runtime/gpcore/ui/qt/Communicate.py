"""Compatibility export for the framework-neutral application event bus."""

from gpcore.core.events import EventBus as Communicate
from gpcore.core.events import communicate

__all__ = ["Communicate", "communicate"]
