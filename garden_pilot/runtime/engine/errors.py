"""Exceptions raised at the boundary between task logic and the engine host."""


class TaskDisabledException(Exception):
    """The user cancelled the active task."""


class CannotFindException(Exception):
    """The requested visual feature could not be identified."""


class FinishedException(Exception):
    """The engine session has exited."""


class WaitFailedException(Exception):
    """A condition was not met within its deadline."""


class CaptureException(Exception):
    """The capture method failed before it could return a usable frame."""


class HotkeyConfigException(Exception):
    """A game hotkey could not be mapped to a supported key."""

    def __init__(self, key):
        self.key = key
        super().__init__(f"无效的游戏热键 {key}，请检查按键配置。")


class ExecutorBusyException(RuntimeError):
    """The executor cannot accept a new callback or task."""


class CaptureBusyException(CaptureException):
    """Another request has exclusive access to the capture method."""
