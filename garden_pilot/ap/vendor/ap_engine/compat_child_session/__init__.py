"""Disabled child-session compatibility layer for the vendored runtime.

GardenPilot intentionally does not implement Windows child sessions.  The
vendor code still imports the upstream child-session modules at import time;
these stubs keep those imports harmless and always report "not a child
session".
"""

from __future__ import annotations

__all__ = [
    "AgentClient",
    "AgentError",
    "host",
    "protocol",
    "win_api",
]

from . import host, protocol, win_api  # noqa: F401
from .client import AgentClient, AgentError  # noqa: F401
