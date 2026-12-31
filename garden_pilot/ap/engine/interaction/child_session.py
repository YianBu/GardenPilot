"""Disabled child-session interaction stub.

GardenPilot manages child sessions outside the game engine. The
upstream modules import these helpers at module import time and check them
during interaction setup; every helper reports "not a child session" so the
normal desktop window path is always used.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from typing import Any

from gpcore import Logger
from gpcore.device.interaction import BaseInteraction

logger = Logger.get_logger(__name__)

# Kept so ``garden_pilot.ap.engine.config`` can build the documented launch arguments.
BASE_WINDOWS_LAUNCH_ARGUMENTS = "-start=azurpromilia_launcher"


def child_session_launch_arguments(
    app_config: Mapping[str, Any] | None = None, *, include_dx11: bool = False
) -> str:
    """Return the launch arguments normally used inside a child session."""

    cfg = app_config or {}
    resolution = (cfg.get("child_session") or {}).get("resolution", (1920, 1080))
    width, height = int(resolution[0]), int(resolution[1])
    parts = [
        BASE_WINDOWS_LAUNCH_ARGUMENTS,
        f"-popupwindow -screen-fullscreen 0 -screen-width {width} -screen-height {height}",
    ]
    return " ".join(parts)


def is_child_session_window(window) -> bool:
    return False


def child_session_window_id(window) -> int:
    return 0


def is_child_session_interaction(interaction) -> bool:
    return isinstance(interaction, GameChildSessionInteraction)


def device_uses_child_session(device_manager, device=None) -> bool:
    return False


@contextmanager
def track_child_session_launch(device_manager, on_launch: Callable[[], None]):
    yield


class GameChildSessionInteraction(BaseInteraction):
    """Placeholder type: the child-session interaction is never constructed."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)

    @property
    def is_child_session(self) -> bool:
        return True


class ChildSessionLogonGuard:
    """Placeholder logon guard type for import compatibility."""


def recover_stale_logon_guard(*_args, **_kwargs) -> None:
    return None
