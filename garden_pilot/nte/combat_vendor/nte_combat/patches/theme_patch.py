"""Project overrides for the GardenPilot theme and widgets."""


DARK_TOKEN_OVERRIDES: dict[str, str] = {
    "surface": "#1D1D26",
    "surface_alt": "#24242F",
    "control": "#30303D",
    "control_hover": "#3B3B4B",
    "control_pressed": "#282834",
    "border": "#393947",
    "border_strong": "#555568",
    "separator": "#30303D",
    "text_secondary": "#B9B9C7",
    "text_tertiary": "#A4A4B5",
    "switch_off": "#68687A",
}


def install_theme_patch():
    """Apply the combat tools' dark palette via Qt; let the native style paint controls."""
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    palette = app.palette()
    if palette.window().color().lightness() >= 128:
        return
    roles = QPalette.ColorRole
    for role, token in ((roles.Window, "surface"), (roles.AlternateBase, "surface_alt"),
                        (roles.Button, "control"), (roles.Base, "control_pressed"),
                        (roles.PlaceholderText, "text_secondary"), (roles.Mid, "border_strong")):
        palette.setColor(role, QColor(DARK_TOKEN_OVERRIDES[token]))
    palette.setColor(roles.HighlightedText, QColor(
        "#13131a" if palette.highlight().color().lightness() > 140 else "#ffffff"))
    app.setPalette(palette)
