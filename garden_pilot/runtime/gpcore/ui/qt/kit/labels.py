from PySide6.QtWidgets import QLabel


class Label(QLabel):
    def __init__(self, text="", role="body", parent=None, word_wrap=False, **options):
        super().__init__(str(text), parent)
        self.setWordWrap(word_wrap)
        font = self.font()
        if role in ("title", "subtitle", "strong", "display"):
            font.setBold(True)
        if role in ("title", "display"):
            font.setPointSize(15)
        self.setFont(font)
        self.setProperty("role", role)
        for key, value in options.items():
            self.setProperty(key, value)


class Pill(Label):
    def __init__(self, text="", tone="neutral", parent=None):
        super().__init__(text, "caption", parent, tone=tone)
        self.setMargin(4)
