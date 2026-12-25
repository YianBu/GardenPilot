"""Full-width illustration at the foot of the navigation rail."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from .ui_art import illustration


class RailGardenArt(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("railArt")
        self.setFixedHeight(236)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:
        with QPainter(self) as painter:
            illustration("rail").render(painter)
