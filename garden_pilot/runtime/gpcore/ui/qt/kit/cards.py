from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout
from .labels import Label


class Card(QFrame):
    def __init__(self, parent=None, look="normal", **options):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setProperty("look", look)


class SettingRow(Card):
    def __init__(self, title, description="", control=None, parent=None, **options):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        text = QVBoxLayout()
        self.title = Label(title, "strong")
        self.description = Label(description, "secondary", word_wrap=True)
        text.addWidget(self.title)
        text.addWidget(self.description)
        layout.addLayout(text, 1)
        if control is not None:
            layout.addWidget(control)


class SettingGroup(Card):
    def __init__(self, parent=None):
        super().__init__(parent)
        QVBoxLayout(self)

    def add_row(self, row):
        self.layout().addWidget(row)
        return row
