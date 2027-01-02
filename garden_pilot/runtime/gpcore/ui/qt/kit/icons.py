from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle


def icon(name, color=None, size=16):
    if isinstance(name, QIcon):
        return name
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return QIcon()
    stock = {"search": "FileDialogContentsView", "timer": "BrowserReload", "scan": "ComputerIcon",
             "delete": "TrashIcon", "play": "MediaPlay", "stop": "MediaStop", "folder": "DirIcon"}
    standard = getattr(QStyle, "SP_" + stock.get(name, "FileIcon"))
    return QIcon.fromTheme(str(name), app.style().standardIcon(standard))
