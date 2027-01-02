"""Windows geometry and target discovery used by the embedded game engines."""

import ctypes
from ctypes import wintypes
from importlib.util import find_spec
import ntpath
import re
import sys

import psutil
import pywintypes
import win32con
import win32gui
import win32process

from garden_pilot.window import GameWindow, enumerate_top_level_windows


WINDOWS_BUILD_NUMBER = sys.getwindowsversion().build
WGC_MIN_BUILD = 19041
WGC_NO_BORDER_MIN_BUILD = 20348
user32 = ctypes.windll.user32


def windows_graphics_available():
    return WINDOWS_BUILD_NUMBER >= 19041 and find_spec("windows_capture") is not None


def is_blank(image):
    return image is None or not image.size or (image.mean() < 2 and image.std() < 2)


def is_window_minimized(hwnd):
    return not win32gui.IsWindow(hwnd) or bool(win32gui.IsIconic(hwnd))


def get_exe_by_hwnd(hwnd, *, read_command_line=True):
    try:
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        process = psutil.Process(pid)
        path = process.exe()
        if not path:
            return None, None, ()
        try:
            command_line = process.cmdline() if read_command_line else ()
        except psutil.AccessDenied:
            command_line = ()
        return ntpath.basename(path), path, command_line
    except (OSError, psutil.Error, pywintypes.error):
        return None, None, ()


def get_window_bounds(hwnd):
    try:
        obj = GameWindow(hwnd, 0, "", "")
        _, _, outer_w, outer_h = obj.window_rect()
        client_w, client_h = obj.client_rect()
        x, y = win32gui.ClientToScreen(hwnd, (0, 0))
        dpi = user32.GetDpiForWindow(hwnd) or 96
        return x, y, outer_w, outer_h, client_w, client_h, dpi / 96
    except (OSError, pywintypes.error):
        return 0, 0, 0, 0, 0, 0, 1.


def capture_bounds(hwnd, width, height):
    """Select the backing rectangle that matches the WGC texture dimensions."""
    raw = win32gui.GetWindowRect(hwnd)
    extended = wintypes.RECT()
    code = ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(extended), ctypes.sizeof(extended))
    options = [raw]
    if code == 0 and extended.right > extended.left and extended.bottom > extended.top:
        options.append((extended.left, extended.top, extended.right, extended.bottom))
    return min(options, key=lambda r: abs(r[2] - r[0] - width) + abs(r[3] - r[1] - height))


def is_foreground_window(hwnd):
    return bool(hwnd and win32gui.GetForegroundWindow() == hwnd and win32gui.IsWindowVisible(hwnd))


def show_title_bar(hwnd):
    return GameWindow(hwnd, 0, "", "")._show_title_bar()


def resize_window(hwnd, width, height):
    if width <= 0 or height <= 0 or not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
        return False
    win32gui.SetWindowPos(hwnd, 0, 0, 0, int(width), int(height),
                          win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
    return True


def ratio_text_to_number(value):
    if isinstance(value, str) and ":" in value:
        left, right = value.split(":", 1)
        return float(left) / float(right)
    return float(value)


def compare_path_safe(left, right):
    return bool(left and right and ntpath.normcase(ntpath.normpath(left)) == ntpath.normcase(ntpath.normpath(right)))


def get_player_id_from_cmdline(cmdline):
    match = re.search(r"(?:^|\s)(?:-index|--index|-player|--instance)(?:=|\s+)(\d+)", " ".join(cmdline or ()))
    return int(match[1]) if match else -1


def _accepted_class(name, classes):
    if classes is None:
        return True
    if isinstance(classes, (str, re.Pattern)):
        classes = (classes,)
    return any(name == item if isinstance(item, str) else item.search(name) for item in classes)


def _windows(parent=0):
    handles = []
    def visit(hwnd, _):
        handles.append(hwnd)
        return True
    if parent:
        try:
            win32gui.EnumChildWindows(parent, visit, None)
        except (OSError, pywintypes.error):
            pass
    else:
        enumerate_top_level_windows(visit)
    return handles


def _describe(hwnd, path):
    x, y, _, _, w, h, dpi = get_window_bounds(hwnd)
    return (hwnd, path, w, h, x, y, win32gui.GetWindowText(hwnd), win32gui.GetClassName(hwnd), dpi)


def _overlap(left, right):
    return (max(left[4], right[4]) < min(left[4] + left[2], right[4] + right[2])
            and max(left[5], right[5]) < min(left[5] + left[3], right[5] + right[3]))


def find_all_visible_windows():
    result = []
    for hwnd in _windows():
        if not win32gui.IsWindowVisible(hwnd):
            continue
        title = win32gui.GetWindowText(hwnd)
        if title:
            name, path, _ = get_exe_by_hwnd(hwnd, read_command_line=False)
            if name:
                result.append((hwnd, title, name, path))
    return result


def find_hwnd(title, exe_names, frame_width, frame_height, player_id=-1, class_name=None,
              selected_hwnd=0, top_hwnd_class=None, last_hwnd=0):
    empty = (None, 0, None, 0, 0, 0, 0, [])
    if isinstance(exe_names, str):
        exe_names = (exe_names,)
    explicit_filter = bool(title or exe_names or class_name)
    if not explicit_filter and not selected_hwnd:
        return empty
    main, overlays = [], []
    handles = _windows()
    if selected_hwnd and selected_hwnd not in handles:
        handles.insert(0, selected_hwnd)
    for hwnd in handles:
        try:
            if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
                continue
            caption, kind = win32gui.GetWindowText(hwnd), win32gui.GetClassName(hwnd)
            is_main = (explicit_filter or hwnd == selected_hwnd) and _accepted_class(kind, class_name)
            if title:
                is_main &= caption == title if isinstance(title, str) else bool(title.search(caption))
            is_overlay = top_hwnd_class is not None and _accepted_class(kind, top_hwnd_class)
            if not (is_main or is_overlay):
                continue
            name, path, cmdline = get_exe_by_hwnd(hwnd, read_command_line=player_id >= 0)
            if not name:
                continue
            if exe_names:
                is_main &= any(compare_path_safe(item, name) or compare_path_safe(item, path)
                               for item in exe_names)
            if player_id >= 0:
                is_main &= get_player_id_from_cmdline(cmdline) == player_id
            entry = _describe(hwnd, path)
            if min(entry[2:4]) < 10:
                continue
            if is_main:
                main.append(entry)
            if is_overlay:
                overlays.append(entry)
        except (OSError, pywintypes.error):
            continue
    if not main:
        return empty
    chosen = max(main, key=lambda entry: (entry[0] == selected_hwnd, entry[0] == last_hwnd, entry[2] * entry[3]))
    hwnd, path, width, height, x, y, caption, _, _ = chosen
    real = 0, 0, width, height
    if class_name is None and frame_width > 0 and frame_height > 0:
        ratio = frame_width / frame_height
        children = [_describe(child, path) for child in _windows(hwnd) if win32gui.IsWindowVisible(child)]
        suitable = [img for img in children if img[3] > 0 and img[2] > width / 2 and
                    abs(img[2] / img[3] - ratio) < 0.03 and _overlap(img, chosen)]
        if suitable:
            target = max(suitable, key=lambda img: img[2] * img[3])
            real = target[4] - x, target[5] - y, target[2], target[3]
    directory = ntpath.dirname(path or "")
    layers = [entry for entry in overlays if entry[0] != hwnd and directory and entry[1]
              and compare_path_safe(ntpath.dirname(entry[1]), directory) and _overlap(chosen, entry)]
    if top_hwnd_class is not None:
        for child in _windows(hwnd):
            if win32gui.IsWindowVisible(child) and _accepted_class(win32gui.GetClassName(child), top_hwnd_class):
                entry = _describe(child, path)
                if _overlap(entry, chosen):
                    layers.append(entry)
    return caption, hwnd, path, *real, [*layers, chosen]


def find_display(handle, displays):
    for index, row in enumerate(displays):
        if row[0] == handle:
            return index
    return None
