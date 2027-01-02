"""Open a folder or reveal a local file in Windows Explorer."""
import logging
from pathlib import Path
import subprocess


_log = logging.getLogger(__name__)


def _open(arguments):
    try:
        subprocess.Popen(["explorer.exe", *arguments])
        return True
    except OSError:
        _log.warning("无法打开文件资源管理器", exc_info=True)
        return False


def open_explorer_folder(folder):
    path = Path(folder).absolute()
    return path.is_dir() and _open([str(path)])


def reveal_in_explorer(path):
    item = Path(path).absolute()
    if not item.exists():
        return False
    return _open([f"/select,{item}"])
