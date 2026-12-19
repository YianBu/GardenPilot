"""Direction A palette and scoped page stylesheet shared by GardenPilot pages.

``page_qss(root)`` returns the whole direction-A widget stylesheet scoped to
``QWidget#<root>`` so a page can adopt the neutral look while the rest of the
application keeps its legacy stylesheet.  Inline colors used by pages (status
labels, result badges) come from the semantic helpers here.
"""

from __future__ import annotations

from .paths import ASSETS_DIR

WINDOW = "#F4F5F7"
SURFACE = "#FFFFFF"
SURFACE_ALT = "#FAFAFB"
BORDER = "#E4E6EB"
BORDER_STRONG = "#D4D6DC"
DIVIDER = "#ECEEF2"
TEXT = "#18181B"
TEXT_SECONDARY = "#52525B"
TEXT_MUTED = "#8B90A0"
TEXT_FAINT = "#A1A1AA"
ACCENT = "#4F46E5"
ACCENT_HOVER = "#4338CA"
ACCENT_TEXT = "#3730A3"
ACCENT_SOFT = "#EEF0FF"
ACCENT_LINE = "#C7D2FE"

# (text, background, border) triples for status pills and badges.
SUCCESS = ("#15803D", "#DCFCE7", "#BBF7D0")
FAILED = ("#B91C1C", "#FEE2E2", "#FECACA")
STOPPED = ("#B45309", "#FEF3C7", "#FDE68A")
NEUTRAL = ("#52525B", "#F4F4F5", "#E4E4E7")
RUNNING = ("#FFFFFF", "#4F46E5", "#4338CA")


def outcome_colors(outcome: str) -> tuple[str, str, str]:
    """``(text, background, border)`` for a run outcome badge."""
    return {
        "success": SUCCESS,
        "failed": FAILED,
        "stopped": STOPPED,
    }.get(str(outcome or ""), NEUTRAL)


def badge_style(colors: tuple[str, str, str], *, radius: int = 7, padding: str = "1px 7px") -> str:
    text, background, border = colors
    return (
        f"color: {text}; background: {background}; border: 1px solid {border};"
        f" border-radius: {radius}px; padding: {padding}; font-size: 11px;"
    )


def status_color(
    message: str,
    *,
    fallback: str = ACCENT,
    stopped: str = STOPPED[0],
) -> str:
    """Map one status message to a text color."""
    text = str(message)
    if "失败" in text or "错误" in text:
        return FAILED[0]
    if text == "已停止":
        return stopped
    if text == "已完成":
        return SUCCESS[0]
    if text == "空闲":
        return TEXT_MUTED
    return fallback


_PAGE_QSS = """
QWidget#__ROOT__ { background: #F4F5F7; border-radius: 12px; }
QWidget#__ROOT__ QWidget#daLeft { background: transparent; }
QWidget#__ROOT__ QScrollArea { background: transparent; border: none; }
QWidget#__ROOT__ QLabel { color: #3F3F46; font-size: 12.5px; }
QWidget#__ROOT__ QFrame#daCard, QWidget#__ROOT__ QFrame#daActionBar {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 12px;
}
QWidget#__ROOT__ QLabel#daCardTitle { color: #18181B; font-size: 13px; font-weight: 600; }
QWidget#__ROOT__ QLabel#daMuted { color: #8B90A0; font-size: 11.5px; }
QWidget#__ROOT__ QLabel#daCaption { color: #8B90A0; font-size: 11px; }
QWidget#__ROOT__ QLabel#daChip {
    background: #F4F4F5; border: 1px solid #E4E4E7; border-radius: 6px;
    padding: 3px 9px; color: #3F3F46; font-size: 11.5px;
}
QWidget#__ROOT__ QLabel#daSummaryExtra { color: #52525B; font-size: 12px; }
QWidget#__ROOT__ QFrame#daSep {
    background: #ECEEF2; border: none; min-height: 1px; max-height: 1px;
}
QWidget#__ROOT__ QFrame#daStep { background: transparent; border: none; }
QWidget#__ROOT__ QFrame#daStep[state="running"] { background: #EEF0F4; border-radius: 8px; }
QWidget#__ROOT__ QFrame#daStep[state="failed"] { background: #FEF2F2; border-radius: 8px; }
QWidget#__ROOT__ QFrame#daStep[state="stopped"] { background: #F5F5F4; border-radius: 8px; }
QWidget#__ROOT__ QLabel#daStepTitle { color: #18181B; font-size: 13px; font-weight: 500; }
QWidget#__ROOT__ QLabel#daStepTitle[state="pending"] { color: #8B8B96; }
QWidget#__ROOT__ QLabel#daStepTitle[state="done"] { color: #52525B; }
QWidget#__ROOT__ QLabel#daStepTitle[state="running"] { color: #18181B; font-weight: 600; }
QWidget#__ROOT__ QLabel#daStepTitle[state="failed"] { color: #B91C1C; font-weight: 600; }
QWidget#__ROOT__ QLabel#daStepTitle[state="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daStepDetail { color: #52525B; font-size: 11.5px; }
QWidget#__ROOT__ QLabel#daStepDetail[state="pending"] { color: #A1A1AA; }
QWidget#__ROOT__ QLabel#daStepDetail[state="failed"] { color: #B91C1C; }
QWidget#__ROOT__ QLabel#status { font-size: 13px; font-weight: 600; color: #18181B; }
QWidget#__ROOT__ QLabel#status[tone="done"] { color: #15803D; }
QWidget#__ROOT__ QLabel#status[tone="failed"] { color: #B91C1C; }
QWidget#__ROOT__ QLabel#status[tone="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daElapsed {
    color: #8B90A0; font-size: 11px; font-family: "Cascadia Mono", Consolas, monospace;
}
QWidget#__ROOT__ QLabel#sectionTitle { color: #18181B; font-size: 13px; font-weight: 600; }
QWidget#__ROOT__ QLabel#hint { color: #8B90A0; font-size: 12px; }
QWidget#__ROOT__ QLabel#badge {
    color: #3F3F46; background: #F4F4F5; border: 1px solid #E4E4E7;
    border-radius: 6px; padding: 1px 8px; font-size: 11px;
}
QWidget#__ROOT__ QLabel#error { color: #B91C1C; }
QWidget#__ROOT__ QLabel#settingTitle { font-weight: 600; color: #18181B; font-size: 13px; }
QWidget#__ROOT__ QLabel#settingHint { color: #8B90A0; font-size: 11px; }
QWidget#__ROOT__ QLabel#preview { background: #0F1318; color: #6B7280; font-size: 13px; }
QWidget#__ROOT__ QFrame#previewFrame {
    background: #0F1318; border: 1px solid #1E222B; border-radius: 12px;
}
QWidget#__ROOT__ QFrame#panel, QWidget#__ROOT__ QGroupBox {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 12px;
}
QWidget#__ROOT__ QGroupBox { margin-top: 10px; padding-top: 10px; font-weight: 600; }
QWidget#__ROOT__ QGroupBox::title {
    subcontrol-origin: margin; left: 14px; padding: 0 4px; color: #18181B;
    font-weight: 600; background-color: #FFFFFF;
}
QWidget#__ROOT__ QFrame#settingRow {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 10px;
}
QWidget#__ROOT__ QFrame#taskCard {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 12px;
}
QWidget#__ROOT__ QFrame#taskCard:hover { background: #FAFAFB; border-color: #C4C7D0; }
QWidget#__ROOT__ QFrame#taskCard[selected="true"] {
    background: #EEF0FF; border: 2px solid #4F46E5;
}
QWidget#__ROOT__ QPushButton {
    background: #FFFFFF; border: 1px solid #D4D6DC; border-radius: 8px;
    padding: 7px 14px; color: #3F3F46; font-size: 13px;
}
QWidget#__ROOT__ QPushButton:hover { background: #F4F4F5; border-color: #C4C7D0; }
QWidget#__ROOT__ QPushButton:pressed { background: #ECEEF2; }
QWidget#__ROOT__ QPushButton:disabled {
    background: #FAFAFA; border-color: #ECEEF2; color: #C4C4CC;
}
QWidget#__ROOT__ QPushButton#start {
    background: #18181B; border: 1px solid #18181B; border-radius: 8px;
    padding: 8px 20px; color: #FFFFFF; font-size: 13px; font-weight: 600;
}
QWidget#__ROOT__ QPushButton#start:hover { background: #27272A; border-color: #27272A; }
QWidget#__ROOT__ QPushButton#start:pressed { background: #09090B; }
QWidget#__ROOT__ QPushButton#start:disabled {
    background: #E4E4E7; border-color: #E4E4E7; color: #A1A1AA;
}
QWidget#__ROOT__ QPushButton#start[running="true"] {
    background: #4F46E5; border-color: #4F46E5; color: #FFFFFF;
}
QWidget#__ROOT__ QPushButton#stop {
    background: #FFFFFF; border: 1px solid #D4D6DC; border-radius: 8px;
    padding: 8px 16px; color: #52525B; font-size: 13px; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#stop:hover { background: #F4F4F5; color: #18181B; }
QWidget#__ROOT__ QPushButton#stop:disabled {
    background: #FAFAFA; border-color: #ECEEF2; color: #C4C4CC;
}
QWidget#__ROOT__ QPushButton#ghost {
    background: transparent; border-color: #D4D6DC; color: #52525B;
}
QWidget#__ROOT__ QPushButton#ghost:hover { background: #F4F4F5; color: #18181B; }
QWidget#__ROOT__ QPushButton#danger { color: #B91C1C; }
QWidget#__ROOT__ QPushButton#danger:hover { background: #FEF2F2; border-color: #FECACA; }
QWidget#__ROOT__ QPushButton#runSmall { padding: 2px 12px; font-size: 12px; }
QWidget#__ROOT__ QPushButton#runSmall:disabled {
    background: #FAFAFA; border-color: #ECEEF2; color: #C4C4CC;
}
QWidget#__ROOT__ QPushButton#runSmall[running="true"] {
    background: #4F46E5; border: 1px solid #4F46E5; color: #FFFFFF; font-weight: 600;
}
QWidget#__ROOT__ QPushButton#play {
    background: #EEF0FF; border: 1px solid #C7D2FE; border-radius: 15px;
    color: #4F46E5; font-size: 12px; padding: 0;
}
QWidget#__ROOT__ QPushButton#play:hover { background: #E0E7FF; border-color: #A5B4FC; }
QWidget#__ROOT__ QPushButton#play:disabled {
    background: #F4F4F5; border-color: #E4E4E7; color: #C4C4CC;
}
QWidget#__ROOT__ QPushButton#play[running="true"] {
    background: #4F46E5; border-color: #4338CA; color: #FFFFFF;
    font-size: 11px; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#segment {
    background: transparent; border: 1px solid transparent; border-radius: 8px;
    padding: 7px 16px; font-size: 12.5px; color: #6B7280; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#segment:hover {
    background: #ECEEF2; color: #18181B; border-color: transparent;
}
QWidget#__ROOT__ QPushButton#segment:checked {
    background: #18181B; border: 1px solid #18181B; color: #FFFFFF; font-weight: 600;
}
QWidget#__ROOT__ QPushButton#daLink {
    background: transparent; border: none; padding: 2px 2px;
    color: #4F46E5; font-size: 12px; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#daLink:hover { color: #4338CA; background: transparent; }
QWidget#__ROOT__ QFrame#daEditor {
    background: transparent; border: 0; border-top: 1px solid #ECEEF2;
}
QWidget#__ROOT__ QRadioButton, QWidget#__ROOT__ QCheckBox {
    color: #3F3F46; font-size: 12.5px; spacing: 8px; background: transparent;
}
QWidget#__ROOT__ QRadioButton::indicator {
    width: 16px; height: 16px; border-radius: 8px;
    border: 1px solid #C4C4CC; background: #FFFFFF;
}
QWidget#__ROOT__ QRadioButton::indicator:hover { border-color: #8B8B96; }
QWidget#__ROOT__ QRadioButton::indicator:checked {
    border: 1px solid #4F46E5; background: #4F46E5;
    image: url("@ASSETS@/radio-on.svg");
}
QWidget#__ROOT__ QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #C4C4CC; background: #FFFFFF;
}
QWidget#__ROOT__ QCheckBox::indicator:hover { border-color: #8B8B96; }
QWidget#__ROOT__ QCheckBox::indicator:checked {
    background: #4F46E5; border-color: #4F46E5;
    image: url("@ASSETS@/check-on.svg");
}
QWidget#__ROOT__ QSpinBox, QWidget#__ROOT__ QDoubleSpinBox, QWidget#__ROOT__ QTimeEdit,
QWidget#__ROOT__ QComboBox, QWidget#__ROOT__ QLineEdit {
    background: #FFFFFF; border: 1px solid #D4D6DC; border-radius: 7px;
    padding: 5px 8px; color: #18181B; font-size: 12.5px;
    selection-background-color: #E0E7FF; selection-color: #1E1B4B;
}
QWidget#__ROOT__ QSpinBox:focus, QWidget#__ROOT__ QDoubleSpinBox:focus,
QWidget#__ROOT__ QTimeEdit:focus, QWidget#__ROOT__ QComboBox:focus,
QWidget#__ROOT__ QLineEdit:focus { border-color: #4F46E5; }
QWidget#__ROOT__ QSpinBox, QWidget#__ROOT__ QDoubleSpinBox, QWidget#__ROOT__ QTimeEdit {
    padding-right: 24px; min-width: 56px;
}
QWidget#__ROOT__ QSpinBox::up-button, QWidget#__ROOT__ QDoubleSpinBox::up-button,
QWidget#__ROOT__ QTimeEdit::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    background: #F4F4F5; border-left: 1px solid #E4E4E7; border-top-right-radius: 6px;
}
QWidget#__ROOT__ QSpinBox::down-button, QWidget#__ROOT__ QDoubleSpinBox::down-button,
QWidget#__ROOT__ QTimeEdit::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 20px;
    background: #F4F4F5; border-left: 1px solid #E4E4E7; border-top: 1px solid #E4E4E7;
    border-bottom-right-radius: 6px;
}
QWidget#__ROOT__ QSpinBox::up-button:hover, QWidget#__ROOT__ QDoubleSpinBox::up-button:hover,
QWidget#__ROOT__ QTimeEdit::up-button:hover, QWidget#__ROOT__ QSpinBox::down-button:hover,
QWidget#__ROOT__ QDoubleSpinBox::down-button:hover, QWidget#__ROOT__ QTimeEdit::down-button:hover {
    background: #ECEEF2;
}
QWidget#__ROOT__ QSpinBox::up-arrow, QWidget#__ROOT__ QDoubleSpinBox::up-arrow,
QWidget#__ROOT__ QTimeEdit::up-arrow {
    image: url("@ASSETS@/chevron-up.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QSpinBox::down-arrow, QWidget#__ROOT__ QDoubleSpinBox::down-arrow,
QWidget#__ROOT__ QTimeEdit::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QComboBox { padding-right: 28px; }
QWidget#__ROOT__ QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
    background: #F4F4F5; border-left: 1px solid #E4E4E7;
    border-top-right-radius: 7px; border-bottom-right-radius: 7px;
}
QWidget#__ROOT__ QComboBox::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QComboBox::drop-down:hover { background: #ECEEF2; }
QWidget#__ROOT__ QComboBox QAbstractItemView {
    background: #FFFFFF; border: 1px solid #D4D6DC;
    selection-background-color: #EEF0F4; selection-color: #18181B; outline: 0;
}
QWidget#__ROOT__ QPlainTextEdit#log {
    background: #FFFFFF; border: 1px solid #ECEEF2; border-radius: 8px; padding: 4px;
    color: #52525B; font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px;
    selection-background-color: #E0E7FF; selection-color: #1E1B4B;
}
QWidget#__ROOT__ QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QWidget#__ROOT__ QScrollBar::handle:vertical {
    background: #D4D6DC; border-radius: 4px; min-height: 24px;
}
QWidget#__ROOT__ QScrollBar::handle:vertical:hover { background: #B8BCC6; }
QWidget#__ROOT__ QScrollBar::add-line:vertical,
QWidget#__ROOT__ QScrollBar::sub-line:vertical { height: 0; }
QWidget#__ROOT__ QTableWidget {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 12px;
    gridline-color: #F0F1F4; selection-background-color: #EEF0FF;
    selection-color: #1E1B4B; alternate-background-color: #FAFAFB;
}
QWidget#__ROOT__ QHeaderView::section {
    background: #F7F7F8; color: #6B7280; border: none;
    border-bottom: 1px solid #E4E6EB; padding: 8px; font-weight: 600;
}
QWidget#__ROOT__ QTreeWidget {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 8px;
    alternate-background-color: #FAFAFB;
}
QWidget#__ROOT__ QTreeWidget::item { padding: 5px; }
QWidget#__ROOT__ QTreeWidget::item:selected { background: #EEF0FF; color: #1E1B4B; }
QWidget#__ROOT__ QListWidget {
    background: #FFFFFF; color: #18181B;
    border: 1px solid #E4E6EB; border-radius: 8px; padding: 4px;
}
QWidget#__ROOT__ QListWidget::item { padding: 4px 6px; }
QWidget#__ROOT__ QListWidget::item:selected { background: #EEF0FF; color: #1E1B4B; }
QWidget#__ROOT__ QTabWidget::pane { border: none; background: transparent; }
QWidget#__ROOT__ QTabBar::tab {
    background: transparent; color: #6B7280; padding: 7px 14px; border: none;
    border-bottom: 2px solid transparent; font-size: 12.5px; font-weight: 500;
}
QWidget#__ROOT__ QTabBar::tab:hover { color: #18181B; }
QWidget#__ROOT__ QTabBar::tab:selected {
    color: #18181B; font-weight: 600; border-bottom: 2px solid #4F46E5;
}
QWidget#__ROOT__ QDialog { background: #F4F5F7; }
"""


def page_qss(root: str) -> str:
    """Direction-A stylesheet scoped to the widget named *root*."""
    return (
        _PAGE_QSS.replace("__ROOT__", root)
        .replace("@ASSETS@", ASSETS_DIR.as_posix())
    )


_ROOT_RULE = "QWidget#__ROOT__ { background: #F4F5F7; border-radius: 12px; }"

_SHELL_QSS = """
QFrame#rail { background-color: #FFFFFF; border-right: 1px solid #E4E6EB; }
QLabel#brand { font-size: 21px; font-weight: 700; color: #18181B; }
QLabel#brandSub { color: #8B90A0; font-size: 11px; }
QLabel#railFoot { color: #A1A1AA; font-size: 11px; }
QPushButton#nav {
    text-align: left; padding: 9px 14px; border-radius: 8px;
    border: 1px solid transparent; background: transparent;
    color: #52525B; font-size: 13px; font-weight: 500;
}
QPushButton#nav:hover { background: #F4F4F5; color: #18181B; }
QPushButton#nav:checked {
    background: #EEF0F4; border: 1px solid transparent; color: #18181B; font-weight: 600;
}
QLabel#pageTitle { font-size: 22px; font-weight: 700; color: #18181B; }
QLabel#pageSub { color: #52525B; }
QFrame#scheduleCard { background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 12px; }
QFrame#scheduleCard:hover { background: #FAFAFB; border-color: #C4C7D0; }
QFrame#scheduleCard[selected="true"] { background: #EEF0FF; border: 2px solid #4F46E5; }
QFrame#scheduleCard[running="true"] { background: #F5F5FF; border: 2px solid #4F46E5; }
QLabel#scheduleTime { font-size: 20px; font-weight: 700; color: #18181B; }
QLabel#scheduleTimeSmall { font-size: 14px; font-weight: 700; color: #18181B; }
QLabel#scheduleMeta { color: #8B90A0; font-size: 12px; }
QLabel#scheduleSection {
    color: #6B7280; font-size: 11.5px; font-weight: 600; padding: 2px 2px 0 2px;
}
QFrame#moduleCard { background: #FAFAFB; border: 1px solid #E4E6EB; border-radius: 8px; }
QFrame#moduleCard:hover { background: #F4F4F5; border-color: #C4C7D0; }
QFrame#moduleCard[dragOver="true"] { background: #EEF0FF; border: 2px dashed #4F46E5; }
QFrame#moduleCard[taskEnabled="false"] { background: #F4F4F5; border-color: #E4E4E7; }
QFrame#moduleCard[taskEnabled="false"]:hover { background: #ECEEF2; border-color: #D4D4DB; }
QFrame#moduleCard[taskEnabled="false"][dragOver="true"] {
    background: #EEF0FF; border: 2px dashed #4F46E5;
}
QPushButton#moduleRemove {
    background: transparent; border: none; color: #A1A1AA;
    font-size: 15px; font-weight: 700; padding: 0;
}
QPushButton#moduleRemove:hover { color: #B91C1C; background: #FEE2E2; border-radius: 8px; }
QLabel#moduleIndex { color: #4F46E5; font-size: 11px; font-weight: 700; }
QLabel#moduleName { color: #18181B; font-size: 13px; font-weight: 600; }
QLabel#moduleName[taskEnabled="false"] { color: #A1A1AA; }
QLabel#moduleIndex[taskEnabled="false"] { color: #C4C4CC; }
QLabel#moduleState { color: #8B90A0; font-size: 11px; }
QPushButton#game {
    background: #FFFFFF; border: 1px solid #E4E6EB; border-radius: 8px;
    padding: 6px 10px; color: #52525B;
}
QPushButton#game:checked { background: #EEF0FF; color: #3730A3; border-color: #4F46E5; }
QToolTip {
    background: #18181B; color: #FAFAFA; border: 1px solid #18181B; padding: 4px 7px;
}
QMenu { background: #FFFFFF; color: #18181B; border: 1px solid #E4E6EB; padding: 6px; }
QMenu::item { background: transparent; padding: 7px 26px 7px 12px; }
QMenu::item:selected { background: #EEF0F4; color: #18181B; }
QMenu::item:disabled { color: #A1A1AA; }
QMenu::separator { height: 1px; background: #ECEEF2; margin: 5px 8px; }
"""


def app_qss() -> str:
    """Direction-A stylesheet for the whole application (no root scope)."""
    body = _PAGE_QSS.replace(
        _ROOT_RULE,
        "QWidget { color: #18181B; font-size: 13px; }\n"
        "QMainWindow, QWidget#root { background-color: #F4F5F7; }",
    )
    body = body.replace("QWidget#__ROOT__ ", "").replace("QWidget#__ROOT__", "")
    return (
        body + _SHELL_QSS
    ).replace("@ASSETS@", ASSETS_DIR.as_posix())
