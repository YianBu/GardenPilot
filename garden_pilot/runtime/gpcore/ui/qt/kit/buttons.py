from PySide6.QtWidgets import QPushButton
from .icons import icon as make_icon


class Button(QPushButton):
    def __init__(self, text="", icon=None, variant="secondary", size="medium", parent=None, **options):
        super().__init__(text, parent)
        if icon:
            self.setIcon(make_icon(icon))
        self.setFlat(variant == "subtle")
        self.setDefault(variant == "primary")
        self.setProperty("size", size)
        for key, value in options.items():
            self.setProperty(key, value)
