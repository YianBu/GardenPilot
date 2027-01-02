from enum import Enum
from PySide6.QtWidgets import QApplication

class Theme(Enum):
    AUTO = "auto"
    LIGHT = "light"
    DARK = "dark"

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor


def set_style_property(widget, key, value):
    widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class ThemeManager(QObject):
    changed = Signal()

    def color(self, tone):
        colors = {"danger": "#d55650", "success": "#359c68", "warning": "#cc9022"}
        return QColor(colors.get(tone, "#4288ce"))

    def install(self, widget):
        widget.ensurePolished()
        app = QApplication.instance()
        if app and not getattr(self, "_watching", False):
            app.paletteChanged.connect(lambda *_: self.changed.emit())
            self._watching = True

    def is_dark(self):
        app = QApplication.instance()
        return bool(app and hasattr(app, "palette") and app.palette().window().color().lightness() < 128)

theme = ThemeManager()
