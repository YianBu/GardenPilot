"""Compatibility imports for game window services."""
from garden_pilot.runtime.engine.win32 import (
    WINDOWS_BUILD_NUMBER, WGC_MIN_BUILD, WGC_NO_BORDER_MIN_BUILD, compare_path_safe, find_all_visible_windows,
    find_display, find_hwnd, get_exe_by_hwnd, get_player_id_from_cmdline, get_window_bounds, is_blank,
    is_foreground_window, is_window_minimized, ratio_text_to_number, resize_window, show_title_bar,
    windows_graphics_available,
)
from gpcore.util.logger import Logger
logger = Logger.get_logger(__name__)
