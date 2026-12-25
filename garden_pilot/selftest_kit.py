"""共享离线自检工具：整个进程复用一个 QApplication，退出前统一清理挂起事件。"""

from __future__ import annotations

_QT_APP = None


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
