"""蓝色星原 built-in runtime globals.

Upstream installs a list of monkey patches at startup.  GardenPilot only keeps
the patches that do not depend on the upstream launcher / child-session
plumbing; each one is optional and installed defensively.
"""

from __future__ import annotations

import logging

from gpcore import og
from PySide6.QtCore import QObject

_logger = logging.getLogger(__name__)
_PATCHES_INSTALLED = False


def _install_optional_patches() -> None:
    global _PATCHES_INSTALLED
    if _PATCHES_INSTALLED:
        return
    _PATCHES_INSTALLED = True
    for module_name, function_name in (
        ("garden_pilot.ap.engine.patches.ocr_text_fix_patch", "install_ocr_text_fix_patch"),
        ("garden_pilot.ap.engine.patches.no_frame_task_patch", "install_no_frame_task_patch"),
    ):
        try:
            import importlib

            module = importlib.import_module(module_name)
            getattr(module, function_name)()
        except Exception as exc:  # noqa: BLE001 - optional runtime patch
            _logger.warning("蓝色星原可选补丁 %s 未安装：%s", function_name, exc)


class Globals(QObject):
    def __init__(self, exit_event):
        super().__init__()
        try:
            app = og.app
            if app is not None:
                app.start_controller.STARTED_WINDOW_MIN_SIZE = app.config[
                    "supported_resolution"
                ]["min_size"]
        except Exception as exc:  # noqa: BLE001
            _logger.warning("初始化启动窗口尺寸失败：%s", exc)
        _install_optional_patches()
