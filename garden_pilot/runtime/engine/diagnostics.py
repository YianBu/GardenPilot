"""Local diagnostics for headless game engines."""

import faulthandler
from pathlib import Path


def dump_thread_state(destination):
    """Write the current Python thread stacks to a local diagnostic file."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as report:
        faulthandler.dump_traceback(file=report, all_threads=True)
    return path


def read_clipboard_text():
    """Read Windows clipboard text on demand without starting any external program."""
    import pywintypes
    import win32clipboard
    import win32con

    try:
        win32clipboard.OpenClipboard()
    except pywintypes.error:
        return ""
    try:
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
    except pywintypes.error:
        return ""
    finally:
        win32clipboard.CloseClipboard()
    return ""
