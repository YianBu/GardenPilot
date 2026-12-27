"""共享离线自检工具：整个进程复用一个 QApplication，退出前统一清理挂起事件。"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

_QT_APP = None


@contextlib.contextmanager
def isolated_daily_progress():
    """把每日执行流程进度指向临时文件，避免自检读写用户真实的当日进度。"""
    from .daily_progress import ENV_OVERRIDE

    old = os.environ.get(ENV_OVERRIDE)
    with tempfile.TemporaryDirectory(prefix="gp_daily_progress_") as temp:
        path = Path(temp) / "daily_progress.json"
        os.environ[ENV_OVERRIDE] = str(path)
        try:
            yield path
        finally:
            if old is None:
                os.environ.pop(ENV_OVERRIDE, None)
            else:
                os.environ[ENV_OVERRIDE] = old


def qt_app():
    """Return the process-wide offscreen QApplication (created on first use)."""
    global _QT_APP
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    _QT_APP = app
    return app


def shutdown_qt() -> None:
    """在 QApplication 仍存活时处理挂起的删除事件，避免退出阶段 Qt 析构崩溃。"""
    app = _QT_APP
    if app is None:
        return
    try:
        from PySide6.QtCore import QEvent

        for widget in list(app.topLevelWidgets()):
            try:
                widget.close()
                widget.deleteLater()
            except Exception:
                pass
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    except Exception:
        pass
