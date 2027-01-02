"""Paper-garden theme shared by GardenPilot pages and the application shell.

``page_qss(root)`` returns the whole page stylesheet scoped to ``QWidget#<root>``
so a page can adopt the warm-paper look while the rest of the application keeps
its shell stylesheet.  Inline colors used by pages (status labels, result
badges) come from the semantic helpers here.
"""

from __future__ import annotations

from .themes import DEFAULT_THEME, Theme, stylesheet, swatches, theme_for
from .games import GAMES
from .paths import ASSETS_DIR

# 纸面画布与卡片
WINDOW = "#F4F2EB"
SURFACE = "#FFFDF8"
SURFACE_ALT = "#FAF7F0"
RAIL = "#FBF9F3"
BORDER = "#CFC5AE"
BORDER_STRONG = "#AFA48A"
CONTROL_BORDER = "#C4B99F"
DIVIDER = "#E1D9C7"
TEXT = "#1F2A24"
TEXT_SECONDARY = "#57534E"
TEXT_MUTED = "#8A8474"
TEXT_FAINT = "#A8A293"

# 墨绿品牌色与苔绿交互色
BRAND = "#1B4332"
BRAND_HOVER = "#16382A"
ACCENT = "#2F7D5B"
ACCENT_HOVER = "#276A4D"
ACCENT_TEXT = "#1F5C40"
ACCENT_SOFT = "#E7EFE3"
ACCENT_LINE = "#B7CFAF"

# 含苞琥珀色（进行中）
AMBER = "#D97706"
AMBER_TEXT = "#B45309"
AMBER_SOFT = "#FBF1DC"
AMBER_LINE = "#E8C48D"

# (text, background, border) triples for status pills and badges.
SUCCESS = ("#1F5C40", "#E4F0E1", "#9EC49A")
FAILED = ("#9F1C1C", "#FBEAE8", "#DE9C95")
STOPPED = ("#92400E", "#FBF0DA", "#DCB273")
NEUTRAL = ("#57534E", "#F1EEE5", "#C6BDA8")
RUNNING = ("#FFFFFF", "#B45309", "#92400E")

# 各游戏的信号色（来自 GameProfile.signal_color），用于侧栏圆点与收获印章。
GAME_SIGNAL = {
    game.key: game.signal_color for game in GAMES if game.signal_color
}

SERIF_FONT = "Noto Serif SC"
MONO_FONT = "Cascadia Mono"


def game_signal(game_key: str) -> str:
    """Signal color for one game key (falls back to the moss accent)."""
    return GAME_SIGNAL.get(str(game_key or ""), ACCENT)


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
QWidget#__ROOT__ { background: #F4F2EB; border-radius: 12px; }
QWidget#__ROOT__ QWidget#daLeft { background: transparent; }
QWidget#__ROOT__ QScrollArea { background: transparent; border: none; }
QWidget#__ROOT__ QScrollArea > QWidget > QWidget { background: transparent; }
QWidget#__ROOT__ QLabel { color: #57534E; font-size: 12.5px; }
QWidget#__ROOT__ QFrame#daCard, QWidget#__ROOT__ QFrame#daActionBar {
    background: #FFFDF8; border: 1px solid #E2E0D4; border-radius: 15px;
}
QWidget#__ROOT__ QLabel#daCardTitle {
    color: #1B4332; font-size: 14px; font-weight: 700; font-family: "Noto Serif SC";
}
QWidget#__ROOT__ QLabel#daMuted { color: #8A8474; font-size: 11.5px; }
QWidget#__ROOT__ QLabel#daCaption { color: #8A8474; font-size: 11px; }
QWidget#__ROOT__ QLabel#daChip {
    background: #F3EFE4; border: 1px solid #CDC3AB; border-radius: 7px;
    padding: 3px 9px; color: #57534E; font-size: 11.5px;
}
QWidget#__ROOT__ QLabel#daSummaryExtra { color: #57534E; font-size: 12px; }
QWidget#__ROOT__ QFrame#daSep {
    background: #E1D9C7; border: none; min-height: 1px; max-height: 1px;
}
QWidget#__ROOT__ QFrame#daStep { background: transparent; border: none; }
QWidget#__ROOT__ QFrame#daStep[state="running"] { background: #FBF1DC; border-radius: 9px; }
QWidget#__ROOT__ QFrame#daStep[state="failed"] { background: #FBEAE8; border-radius: 9px; }
QWidget#__ROOT__ QFrame#daStep[state="stopped"] { background: #F1EEE5; border-radius: 9px; }
QWidget#__ROOT__ QLabel#daStepTitle { color: #1F2A24; font-size: 14px; font-weight: 500; }
QWidget#__ROOT__ QLabel#daStepTitle[state="pending"] { color: #9B9585; }
QWidget#__ROOT__ QLabel#daStepTitle[state="done"] { color: #57534E; }
QWidget#__ROOT__ QLabel#daStepTitle[state="running"] { color: #1F2A24; font-weight: 700; }
QWidget#__ROOT__ QLabel#daStepTitle[state="failed"] { color: #9F1C1C; font-weight: 700; }
QWidget#__ROOT__ QLabel#daStepTitle[state="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daStepTitle[state="skipped"] { color: #9B9585; }
QWidget#__ROOT__ QLabel#daStepDetail { color: #57534E; font-size: 12px; }
QWidget#__ROOT__ QLabel#daStepDetail[state="pending"] { color: #A8A293; }
QWidget#__ROOT__ QLabel#daStepDetail[state="running"] { color: #B45309; }
QWidget#__ROOT__ QLabel#daStepDetail[state="failed"] { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#daStepDetail[state="skipped"] { color: #A8A293; }
QWidget#__ROOT__ QLabel#status { font-size: 13px; font-weight: 700; color: #1F2A24; }
QWidget#__ROOT__ QLabel#status[tone="done"] { color: #1F5C40; }
QWidget#__ROOT__ QLabel#status[tone="failed"] { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#status[tone="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daElapsed {
    color: #62695E; font-size: 12px; font-family: "Cascadia Mono", Consolas, monospace;
}
QWidget#__ROOT__ QLabel#sectionTitle {
    color: #1B4332; font-size: 14px; font-weight: 700; font-family: "Noto Serif SC";
}
QWidget#__ROOT__ QLabel#hint { color: #62695E; font-size: 12px; }
QWidget#__ROOT__ QLabel#badge {
    color: #57534E; background: #F3EFE4; border: 1px solid #CDC3AB;
    border-radius: 6px; padding: 1px 8px; font-size: 11px;
}
QWidget#__ROOT__ QLabel#error { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#settingTitle { font-weight: 700; color: #1F2A24; font-size: 13px; }
QWidget#__ROOT__ QLabel#settingHint { color: #62695E; font-size: 12px; }
QWidget#__ROOT__ QLabel#preview { background: #12211B; color: #B2CFC3; font-size: 13px; border-radius: 8px; }
QWidget#__ROOT__ QFrame#previewFrame {
    background: #12211B; border: 1px solid #1F352C; border-radius: 12px;
}
QWidget#__ROOT__ QFrame#panel, QWidget#__ROOT__ QGroupBox {
    background: #FFFDF8; border: 1px solid #E2E0D4; border-radius: 15px;
}
QWidget#__ROOT__ QGroupBox { margin-top: 0; padding-top: 38px; font-weight: 700; }
QWidget#__ROOT__ QGroupBox::title {
    subcontrol-origin: padding; subcontrol-position: top left; left: 16px; top: 12px;
    padding: 0; color: #1B4332; font-weight: 700; font-family: "Noto Serif SC";
    background-color: transparent;
}
QWidget#__ROOT__ QFrame#settingRow {
    background: transparent; border: none; border-bottom: 1px solid #E2E0D4;
}
QWidget#__ROOT__ QFrame#settingRow:hover { background: #FAF9F3; }
QWidget#__ROOT__ QFrame#taskCard:focus { border-color: #276A4D; }
QWidget#__ROOT__ QFrame#testRow {
    background: #FFFDF8; border: 1px solid #E2E0D4; border-radius: 12px;
}
QWidget#__ROOT__ QLabel#resourceNote { color: #276A4D; font-size: 12px; font-weight: 600; }
QWidget#__ROOT__ QLabel#testEvidence { color: #1F5C40; font-size: 12px; }
QWidget#__ROOT__ QLabel#testEvidence[tone="failed"] { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#status[tone="running"] { color: #B45309; }
QWidget#__ROOT__ QFrame#taskCard {
    background: transparent; border: 1px solid #E2E0D4; border-radius: 10px;
}
QWidget#__ROOT__ QFrame#taskCard:hover { background: #FAF7EF; border-color: #AFA48A; }
QWidget#__ROOT__ QFrame#taskCard[selected="true"] {
    background: #EEF4EA; border: 1px solid #B7CFAF;
}
QWidget#__ROOT__ QPushButton {
    background: #FFFDF8; border: 1px solid #C4B99F; border-radius: 8px;
    padding: 7px 14px; color: #44403C; font-size: 13px;
}
QWidget#__ROOT__ QPushButton:hover { background: #F3EFE4; border-color: #A99D82; }
QWidget#__ROOT__ QPushButton:pressed { background: #EBE6D8; }
QWidget#__ROOT__ QPushButton:disabled {
    background: #F6F3EA; border-color: #E1D9C7; color: #B5AF9F;
}
QWidget#__ROOT__ QPushButton#start {
    background: #1B4332; border: 1px solid #1B4332; border-radius: 8px;
    padding: 8px 20px; color: #FFFFFF; font-size: 13px; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#start:hover { background: #16382A; border-color: #16382A; }
QWidget#__ROOT__ QPushButton#start:pressed { background: #112C21; }
QWidget#__ROOT__ QPushButton#start:disabled {
    background: #E6E1D5; border-color: #E6E1D5; color: #A8A293;
}
QWidget#__ROOT__ QPushButton#start[running="true"] {
    background: #B45309; border-color: #B45309; color: #FFFFFF;
}
QWidget#__ROOT__ QPushButton#start[stopAll="true"] { background: #A33632; border-color: #A33632; }
QWidget#__ROOT__ QPushButton#start[stopAll="true"]:hover { background: #8F2A27; border-color: #8F2A27; }
QWidget#__ROOT__ QPushButton#start[stopAll="true"]:pressed { background: #79221F; border-color: #79221F; }
QWidget#__ROOT__ QPushButton#stop {
    background: #FFFDF8; border: 1px solid #C4B99F; border-radius: 8px;
    padding: 8px 16px; color: #57534E; font-size: 13px; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#stop:hover { background: #F3EFE4; color: #1B4332; }
QWidget#__ROOT__ QPushButton#stop:disabled {
    background: #F6F3EA; border-color: #E1D9C7; color: #B5AF9F;
}
QWidget#__ROOT__ QPushButton#ghost {
    background: #FBF9F2; border-color: #C4B99F; color: #57534E;
}
QWidget#__ROOT__ QPushButton#ghost:hover {
    background: #F1ECE0; border-color: #A99D82; color: #1B4332;
}
QWidget#__ROOT__ QPushButton#danger { color: #9F1C1C; }
QWidget#__ROOT__ QPushButton#danger:hover {
    background: #FBEAE8; border-color: #DE9C95; color: #9F1C1C;
}
QWidget#__ROOT__ QPushButton#danger:disabled, QWidget#__ROOT__ QPushButton#ghost:disabled {
    background: #F6F3EA; border-color: #E1D9C7; color: #B5AF9F;
}
QWidget#__ROOT__ QPushButton#runSmall {
    background: #E7EFE3; border: 1px solid #9DBF93; color: #1F5C40;
    padding: 2px 12px; font-size: 12px; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#runSmall:hover {
    background: #DCE9D6; border-color: #7FA976; color: #1B4332;
}
QWidget#__ROOT__ QPushButton#runSmall:pressed { background: #CDE0C5; }
QWidget#__ROOT__ QPushButton#runSmall[tinted="true"] {
    background: #2F7D5B; border-color: #276A4D; color: #FFFFFF;
}
QWidget#__ROOT__ QPushButton#runSmall[tinted="true"]:hover {
    background: #276A4D; border-color: #1F5C40; color: #FFFFFF;
}
QWidget#__ROOT__ QPushButton#runSmall:disabled {
    background: #F6F3EA; border-color: #E1D9C7; color: #B5AF9F;
}
QWidget#__ROOT__ QPushButton#runSmall[running="true"] {
    background: #B45309; border: 1px solid #B45309; color: #FFFFFF; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#play {
    background: #E7EFE3; border: 1px solid #B7CFAF; border-radius: 15px;
    color: #1F5C40; font-size: 12px; padding: 0;
}
QWidget#__ROOT__ QPushButton#play:hover { background: #DCE9D6; border-color: #9DBF93; }
QWidget#__ROOT__ QPushButton#play:disabled {
    background: #F1EEE5; border-color: #CFC5AE; color: #C2BCAC;
}
QWidget#__ROOT__ QPushButton#play[running="true"] {
    background: #2F7D5B; border-color: #276A4D; color: #FFFFFF;
    font-size: 11px; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#segment {
    background: transparent; border: none; border-bottom: 3px solid transparent;
    border-radius: 0; padding: 5px 12px 8px; font-size: 14px; color: #62695E;
}
QWidget#__ROOT__ QPushButton#segment:hover {
    color: #1B4332; border-bottom-color: #B7CFAF;
}
QWidget#__ROOT__ QPushButton#segment:focus { background: #F3EFE4; }
QWidget#__ROOT__ QPushButton#segment:checked {
    color: #1B4332; border-bottom-color: #2F7D5B; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#daLink {
    background: #E7EFE3; border: 1px solid transparent; padding: 5px 10px;
    color: #276A4D; font-size: 12px; font-weight: 600;
}
QWidget#__ROOT__ QPushButton#daLink:hover { color: #1B4332; border-color: #B7CFAF; }
QWidget#__ROOT__ QFrame#daEditor {
    background: transparent; border: 0; border-top: 1px solid #E1D9C7;
}
QWidget#__ROOT__ QRadioButton, QWidget#__ROOT__ QCheckBox {
    color: #44403C; font-size: 12.5px; spacing: 8px; background: transparent;
}
QWidget#__ROOT__ QRadioButton::indicator {
    width: 16px; height: 16px; border-radius: 8px;
    border: 1px solid #A99D82; background: #FFFDF8;
}
QWidget#__ROOT__ QRadioButton::indicator:hover { border-color: #8A8474; }
QWidget#__ROOT__ QRadioButton::indicator:checked {
    border: 1px solid #2F7D5B; background: #2F7D5B;
    image: url("@ASSETS@/radio-on.svg");
}
QWidget#__ROOT__ QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #A99D82; background: #FFFDF8;
}
QWidget#__ROOT__ QCheckBox::indicator:hover { border-color: #8A8474; }
QWidget#__ROOT__ QCheckBox::indicator:checked {
    background: #2F7D5B; border-color: #2F7D5B;
    image: url("@ASSETS@/check-on.svg");
}
QWidget#__ROOT__ QSpinBox, QWidget#__ROOT__ QDoubleSpinBox, QWidget#__ROOT__ QTimeEdit,
QWidget#__ROOT__ QDateEdit, QWidget#__ROOT__ QComboBox, QWidget#__ROOT__ QLineEdit {
    background: #FFFFFF; border: 1px solid #C4B99F; border-radius: 7px;
    padding: 5px 8px; color: #1F2A24; font-size: 12.5px;
    selection-background-color: #DCE9D6; selection-color: #12261C;
}
QWidget#__ROOT__ QSpinBox:focus, QWidget#__ROOT__ QDoubleSpinBox:focus,
QWidget#__ROOT__ QTimeEdit:focus, QWidget#__ROOT__ QDateEdit:focus,
QWidget#__ROOT__ QComboBox:focus, QWidget#__ROOT__ QLineEdit:focus { border-color: #2F7D5B; }
QWidget#__ROOT__ QDateEdit { padding-right: 26px; padding-top: 6px; padding-bottom: 6px; }
QWidget#__ROOT__ QDateEdit::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
    background: #F3EFE4; border-left: 1px solid #E1D9C7;
    border-top-right-radius: 7px; border-bottom-right-radius: 7px;
}
QWidget#__ROOT__ QDateEdit::drop-down:hover { background: #EBE6D8; }
QWidget#__ROOT__ QDateEdit::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QCalendarWidget QWidget { background-color: #FFFDF8; color: #1F2A24; }
QWidget#__ROOT__ QCalendarWidget QWidget#qt_calendar_navigationbar {
    background-color: #1B4332; border-top-left-radius: 8px; border-top-right-radius: 8px;
}
QWidget#__ROOT__ QCalendarWidget QToolButton {
    color: #F8F5EC; background: transparent; border: none;
    font-weight: 700; padding: 4px 8px;
}
QWidget#__ROOT__ QCalendarWidget QToolButton:hover {
    background: #2F5B46; border-radius: 6px;
}
QWidget#__ROOT__ QCalendarWidget QAbstractItemView {
    background: #FFFDF8; color: #1F2A24; selection-background-color: #2F7D5B;
    selection-color: #FFFFFF; outline: 0;
}
QWidget#__ROOT__ QCalendarWidget QAbstractItemView:disabled { color: #C2BCAC; }
QWidget#__ROOT__ QSpinBox, QWidget#__ROOT__ QDoubleSpinBox, QWidget#__ROOT__ QTimeEdit {
    padding-right: 24px; min-width: 56px;
}
QWidget#__ROOT__ QFrame#settingRow QSpinBox, QWidget#__ROOT__ QFrame#settingRow QDoubleSpinBox {
    min-width: 146px;
}
QWidget#__ROOT__ QSpinBox::up-button, QWidget#__ROOT__ QDoubleSpinBox::up-button,
QWidget#__ROOT__ QTimeEdit::up-button {
    subcontrol-origin: padding; subcontrol-position: top right; width: 20px;
    background: #F3EFE4; border-left: 1px solid #E1D9C7; border-top-right-radius: 6px;
}
QWidget#__ROOT__ QSpinBox::down-button, QWidget#__ROOT__ QDoubleSpinBox::down-button,
QWidget#__ROOT__ QTimeEdit::down-button {
    subcontrol-origin: padding; subcontrol-position: bottom right; width: 20px;
    background: #F3EFE4; border-left: 1px solid #E1D9C7; border-top: 1px solid #E1D9C7;
    border-bottom-right-radius: 6px;
}
QWidget#__ROOT__ QSpinBox::up-button:hover, QWidget#__ROOT__ QDoubleSpinBox::up-button:hover,
QWidget#__ROOT__ QTimeEdit::up-button:hover, QWidget#__ROOT__ QSpinBox::down-button:hover,
QWidget#__ROOT__ QDoubleSpinBox::down-button:hover, QWidget#__ROOT__ QTimeEdit::down-button:hover {
    background: #EBE6D8;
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
    background: transparent; border: none;
    border-top-right-radius: 7px; border-bottom-right-radius: 7px;
}
QWidget#__ROOT__ QComboBox::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QComboBox::drop-down:hover { background: #EBE6D8; }
QWidget#__ROOT__ QComboBox QAbstractItemView {
    background: #FFFDF8; border: 1px solid #C4B99F;
    selection-background-color: #E7EFE3; selection-color: #1B4332; outline: 0;
}
QWidget#__ROOT__ QPlainTextEdit#log {
    background: #FFFDF8; border: 1px solid #E1D9C7; border-radius: 10px; padding: 5px;
    color: #21372C; font-family: "Cascadia Mono", Consolas, "Microsoft YaHei UI"; font-size: 13px;
    selection-background-color: #DCE9D6; selection-color: #12261C;
}
QWidget#__ROOT__ QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QWidget#__ROOT__ QScrollBar::handle:vertical {
    background: #AFA48A; border-radius: 4px; min-height: 24px;
}
QWidget#__ROOT__ QScrollBar::handle:vertical:hover { background: #9C917A; }
QWidget#__ROOT__ QScrollBar::add-line:vertical,
QWidget#__ROOT__ QScrollBar::sub-line:vertical { height: 0; }
QWidget#__ROOT__ QTableWidget {
    background: #FFFDF8; border: 1px solid #CFC5AE; border-radius: 12px;
    gridline-color: #EAE3D3; selection-background-color: #E7EFE3;
    selection-color: #1B4332; alternate-background-color: #FAF7F0;
}
QWidget#__ROOT__ QHeaderView::section {
    background: #F6F3EA; color: #7A7465; border: none;
    border-bottom: 1px solid #CFC5AE; padding: 8px; font-weight: 700;
}
QWidget#__ROOT__ QTreeWidget {
    background: #FFFDF8; border: 1px solid #CFC5AE; border-radius: 10px;
    alternate-background-color: #FAF7F0;
}
QWidget#__ROOT__ QTreeWidget::item { padding: 5px; }
QWidget#__ROOT__ QTreeWidget::item:selected { background: #E7EFE3; color: #1B4332; }
QWidget#__ROOT__ QListWidget {
    background: #FFFDF8; color: #1F2A24;
    border: 1px solid #CFC5AE; border-radius: 10px; padding: 4px;
}
QWidget#__ROOT__ QListWidget::item { padding: 4px 6px; }
QWidget#__ROOT__ QListWidget::item:selected { background: #E7EFE3; color: #1B4332; }
QWidget#__ROOT__ QTabWidget::pane { border: none; background: transparent; }
QWidget#__ROOT__ QTabBar::tab {
    background: transparent; color: #7A7465; padding: 7px 14px; border: none;
    border-bottom: 2px solid transparent; font-size: 12.5px; font-weight: 500;
}
QWidget#__ROOT__ QTabBar::tab:hover { color: #1B4332; }
QWidget#__ROOT__ QTabBar::tab:selected {
    color: #1B4332; font-weight: 700; border-bottom: 2px solid #2F7D5B;
}
QWidget#__ROOT__ QDialog { background: #F4F2EB; }
"""


def page_qss(root: str) -> str:
    """Only standalone boards need a local copy of the application rules."""
    from PySide6.QtWidgets import QApplication

    if getattr(QApplication.instance(), "_gp_theme", None):
        return ""
    return (
        _PAGE_QSS.replace("__ROOT__", root)
        .replace("@ASSETS@", ASSETS_DIR.as_posix())
    )


_ROOT_RULE = "QWidget#__ROOT__ { background: #F4F2EB; border-radius: 12px; }"

_SHELL_QSS = """
QLabel#editorTitle {
    color: #1B4332; font-family: "Noto Serif SC"; font-size: 23px; font-weight: 700;
}
QPushButton#gameChoice, QPushButton#dateChoice {
    padding: 5px 8px; border: 1px solid #CDC3AB; color: #57534E;
    background: #FFFDF8; border-radius: 8px; font-size: 13px;
}
QPushButton#gameChoice:hover, QPushButton#dateChoice:hover { background: #F3EFE4; }
QPushButton#gameChoice:checked, QPushButton#dateChoice:checked {
    background: #E1ECDF; border-color: #2F7D5B; color: #1B4332; font-weight: 700;
}
QPushButton#gameChoice:focus, QPushButton#dateChoice:focus { border-color: #276A4D; }
QPushButton#paperLink:disabled { color: #B5AF9F; }
QListWidget#editorLane {
    border: 1px solid #E2E0D4; border-radius: 8px; background: #FAF9F3;
    padding: 2px; outline: none;
}
QListWidget#editorLane::item {
    padding: 5px 10px; border: 1px solid #E2E0D4; border-radius: 6px;
    background: #FFFDF8; color: #21372C;
}
QListWidget#editorLane::item:hover { border-color: #A8BDA8; }
QListWidget#editorLane::item:selected {
    background: #E1ECDF; color: #1B4332; border-color: #2F7D5B;
}
QFrame#daActionBar { background: transparent; border: none; }
QFrame#daEditor { border: none; }
QFrame#daEditor QGroupBox {
    background: transparent; border: none; border-top: 1px solid #E2E0D4;
    border-radius: 0; padding-top: 26px;
}
QFrame#daEditor QGroupBox::title { left: 0; top: 9px; }
QWidget#settingsPage QGroupBox { padding-top: 36px; border-color: #E2E0D4; }
QWidget#settingsPage QGroupBox::title { font-size: 16px; top: 14px; }
QWidget#settingsPage QLabel#hint { font-size: 13px; }
QWidget#settingsPage QSpinBox { max-width: 160px; }
QWidget#settingsPage QComboBox { max-width: 340px; }
QWidget#settingsPage QLineEdit { min-height: 20px; }
QLabel#daProgressCaption { color: #1B4332; font-size: 14px; font-weight: 600; }
QLabel#daSummaryExtra { color: #57534E; font-size: 13px; padding-top: 2px; }
QLabel#daCardTitle, QLabel#sectionTitle { font-size: 16px; }
QLabel#daShortcut, QLabel#daMuted, QLabel#daCaption { color: #62695E; font-size: 12px; }
QLabel#daStepTitle[state="pending"] { color: #21372C; }
QLabel#daStepDetail[state="pending"] { color: #62695E; }
QFrame#daCard QPlainTextEdit#log {
    border: none; background: #FAF9F3; color: #21372C; border-radius: 8px; padding: 9px;
}
QLabel#flowCount {
    padding: 3px 9px; color: #276A4D; background: #E7EFE3;
    border-radius: 7px; font-size: 12px; font-weight: 600;
}
QFrame#rail { background: #FBF9F3; border-right: 1px solid #E4E2D7; }
QLabel#brand { font-family: "Georgia"; font-size: 19px; font-weight: 700; color: #1B4332; }
QLabel#railTheme { font-size: 12px; color: #62695E; letter-spacing: 2px; }
QPushButton#nav { border: none; background: transparent; padding: 0; font-size: 15px; }
QLabel#pageTitle {
    font-family: "Noto Serif SC"; font-size: 29px; font-weight: 700; color: #1B4332;
}
QLabel#pageMeta { color: #62695E; border: none; border-left: 1px solid #CFCEC2; padding-left: 16px; font-size: 13px; }
QLabel#pageSub { color: #62695E; font-size: 13px; }
QFrame#paperPanel, QFrame#libraryCard {
    background: #FFFDF8; border: 1px solid #E2E0D4; border-radius: 15px;
}
QLabel#reportValue { color: #1B4332; font-size: 22px; font-weight: 700; }
QTreeWidget#reportHistory { border-radius: 12px; border: 1px solid #E2E0D4; }
QTreeWidget#reportHistory::item { padding: 11px 6px; }
QTreeWidget#reportHistory QHeaderView::section { color: #62695E; padding: 10px 7px; }
QWidget#logsPage QPlainTextEdit#log { padding: 12px; border: 1px solid #E2E0D4; border-radius: 14px; }
QWidget#testPage QPlainTextEdit#log { background: #FAF9F3; border: none; padding: 10px; }
QWidget#testPage QLabel#preview { background: #FAF9F3; color: #62695E; }
QTreeWidget#reportHistory::item:hover { background: #FAF9F3; }
QTreeWidget#reportHistory::item:selected { background: #E7EFE3; color: #1B4332; }
QFrame#paperRule { background: #E4E2D7; border: none; }
QLabel#paperHint, QLabel#libraryCaption, QLabel#laneTag { color: #62695E; font-size: 13px; }
QFrame#libraryCard:hover { border-color: #A8BDA8; }
QFrame#libraryCard:focus { border-color: #2F7D5B; }
QPushButton#librarySection {
    padding: 3px 0; background: transparent; color: #276A4D;
    border: 1px solid transparent; text-align: left; font-size: 13px; font-weight: 600;
}
QPushButton#librarySection:hover { text-decoration: underline; color: #1B4332; }
QPushButton#librarySection:disabled { color: #62695E; }
QPushButton#librarySection:focus, QPushButton#daLink:focus { border-color: #276A4D; }
QFrame#testRow[single="true"] QLabel#settingTitle {
    font-size: 17px; font-weight: 700; color: #1B4332;
}
QFrame#testRow[single="true"] QLabel#hint, QFrame#testRow[single="true"] QLabel#settingHint {
    font-size: 13px;
}
QLabel#giftEmpty {
    background: #FFFDF8; color: #62695E; font-size: 14px; padding: 20px;
    border: 1px solid #E2E0D4; border-radius: 14px;
}
QPlainTextEdit#commandText {
    background: #FAF9F3; border: 1px solid #E2E0D4; border-radius: 8px; padding: 8px;
    color: #21372C; font-family: "Cascadia Mono", Consolas, "Microsoft YaHei UI"; font-size: 13px;
    selection-background-color: #DCE9D6; selection-color: #12261C;
}
QPlainTextEdit#commandText:focus { border-color: #2F7D5B; }
QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled, QLineEdit:disabled {
    background: #F6F3EA; color: #756F63; border-color: #E2E0D4;
}
QCheckBox:disabled, QRadioButton:disabled { color: #756F63; }
QCheckBox::indicator:unchecked:disabled, QRadioButton::indicator:unchecked:disabled {
    border-color: #CFC5AE; background: #F6F3EA;
}
QLabel#libraryName {
    font-family: "Noto Serif SC"; color: #1B4332; font-size: 21px; font-weight: 700;
}
QLabel#librarySub, QLabel#moduleName { color: #21372C; font-size: 14px; }
QLabel#libraryEnter { color: #276A4D; font-size: 14px; font-weight: 700; }
QLabel#libraryState { font-size: 13px; font-weight: 600; color: #62695E; }
QLabel#libraryState[state="done"] { color: #276A4D; }
QLabel#libraryState[state="running"] { color: #B45309; }
QLabel#libraryState[state="failed"] { color: #9F1C1C; }
QFrame#scheduleCard { background: transparent; border: 1px solid transparent; border-radius: 9px; }
QFrame#scheduleCard:hover { background: #FAF9F3; }
QFrame#scheduleCard[selected="true"] { background: #EEF4EA; border-color: #B7CFAF; }
QFrame#scheduleCard[running="true"] { background: #FFFAEF; border-color: #E8C48D; }
QFrame#scheduleCard[large="true"],
QFrame#scheduleCard[large="true"]:hover,
QFrame#scheduleCard[large="true"][selected="true"],
QFrame#scheduleCard[large="true"][running="true"] {
    background: transparent; border: none; border-radius: 0;
}
QPushButton#scheduleTimeButton {
    background: transparent; border: none; padding: 0px; margin: 0px;
    color: #1B4332; font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 32px; font-weight: 700; text-align: left;
}
QPushButton#scheduleTimeButton:hover { color: #276A4D; background: transparent; }
QPushButton#scheduleTimeButton:focus { color: #276A4D; border: none; }
QFrame#scheduleTimeRule { background: #E1D9C7; border: none; }
QFrame#scheduleDivider { background: #E1D9C7; border: none; min-height: 1px; max-height: 1px; }
QLabel#scheduleGroupTitle { color: #1B4332; font-size: 15px; font-weight: 700; }
QLabel#scheduleGroupHint { color: #62695E; font-size: 13px; }
QLabel#scheduleAutoLabel { color: #57534E; font-size: 14px; }
QLabel#scheduleMeta { color: #62695E; font-size: 12px; }
QLabel#scheduleTime {
    font-family: "Cascadia Mono", "Consolas"; font-size: 26px; font-weight: 700; color: #1B4332;
}
QLabel#scheduleSection {
    font-family: "Noto Serif SC"; font-size: 19px; font-weight: 700; color: #1B4332;
}
QLabel#planTitle { color: #1B4332; font-size: 16px; font-weight: 700; }
QFrame#moduleCard { background: transparent; border: 1px solid transparent; border-radius: 6px; }
QFrame#moduleCard:hover { background: #E7EFE3; }
QFrame#moduleCard[dragOver="true"] { background: #E7EFE3; border: 1px dashed #2F7D5B; }
QLabel#moduleName[taskEnabled="false"] { color: #756F63; }
QFrame#moduleCard[large="true"] {
    background: #FAF9F3; border: 1px solid #E2E0D4; border-radius: 9px;
}
QFrame#moduleCard[large="true"]:hover { background: #F3EFE4; border-color: #C4B99F; }
QFrame#moduleCard[large="true"][dragOver="true"] {
    background: #E7EFE3; border: 1px dashed #2F7D5B;
}
QFrame#moduleCard[large="true"][taskState="running"] {
    background: #FBF1DC; border-color: #B45309;
}
QFrame#moduleCard[large="true"][taskState="done"] { border-color: #9EC49A; }
QFrame#moduleCard[large="true"][taskState="failed"] {
    background: #FBEAE8; border-color: #DE9C95;
}
QFrame#moduleCard[large="true"][taskState="stopped"] {
    background: #F1EEE5; border-color: #E1D9C7;
}
QFrame#moduleCard[large="true"][taskEnabled="false"] {
    background: #FFFDF8; border: 1px dashed #8A8474;
}
QFrame#moduleCard[large="true"][taskEnabled="false"]:hover {
    background: #FFFDF8; border: 1px dashed #8A8474;
}
QFrame#moduleCard[large="true"] QLabel#moduleName { font-size: 14px; font-weight: 600; }
QFrame#moduleCard[large="true"] QLabel#moduleName[taskEnabled="false"] { color: #756F63; }
QFrame#harvestCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0.2, stop:0 #E1ECDC, stop:0.66 #F1F5E9, stop:1 #E4EEDD);
    border: none; border-radius: 16px;
}
QPushButton#paperLink, QPushButton#planMore, QPushButton#planRun {
    border: 1px solid transparent; border-radius: 7px; background: transparent;
    font-size: 13px; font-weight: 600; padding: 6px 5px; color: #276A4D;
}
QPushButton#planRun { font-size: 14px; }
QPushButton#planMore { color: #62695E; font-size: 14px; }
QPushButton#planMore::menu-indicator { image: none; width: 0; }
QPushButton#planRunLarge {
    background: #1B4332; border: 1px solid #1B4332; border-radius: 8px;
    padding: 8px 16px; color: #FFFFFF; font-size: 14px; font-weight: 700;
}
QPushButton#planRunLarge:hover { background: #16382A; border-color: #16382A; }
QPushButton#planRunLarge:pressed { background: #112C21; }
QPushButton#planRunLarge:disabled {
    background: #E6E1D5; border-color: #E6E1D5; color: #A8A293;
}
QPushButton#planRunLarge:focus { border-color: #276A4D; }
QPushButton#paperLink:hover, QPushButton#planRun:hover, QPushButton#planMore:hover {
    background: #E7EFE3; color: #1B4332;
}
QPushButton#paperLink:focus, QPushButton#planRun:focus,
QPushButton#planMore:focus, QPushButton#planRunLarge:focus,
QFrame#moduleCard:focus { border-color: #2F7D5B; }
QPushButton#planStop { background: #FFFDF8; color: #9F1C1C; border-color: #D7B7AE; padding: 6px 11px; }
QPushButton#planStop:hover { background: #FBEAE8; }
QPushButton#planRunLarge[stopAll="true"] { background: #A33632; border-color: #A33632; color: #FFFFFF; }
QPushButton#planRunLarge[stopAll="true"]:hover { background: #8F2A27; border-color: #8F2A27; }
QPushButton#planRunLarge[stopAll="true"]:pressed { background: #79221F; border-color: #79221F; }
QPushButton#planRun[stopAll="true"] { color: #9F1C1C; }
QPushButton#planRun[stopAll="true"]:hover { background: #FBEAE8; }
QPlainTextEdit#progressLog { background: transparent; color: #21372C; border: none; font-size: 13px; }
QFrame#oneOffRow { background: #FAF9F3; border: 1px solid #E2E0D4; border-radius: 9px; }
QFrame#oneOffRow:hover { background: #F1EDE1; border-color: #AFA48A; }
QLabel#oneOffGame { color: #1F2A24; font-size: 14px; font-weight: 700; }
QLabel#oneOffDate { color: #62695E; font-size: 13px; }
QLabel#oneOffTime {
    color: #276A4D; font-size: 16px; font-weight: 700; font-family: "Consolas";
}
QLabel#oneOffDot { font-size: 11px; }
QLabel#harvestTitle {
    font-family: "Noto Serif SC"; font-size: 15px; font-weight: 700; color: #1B4332;
}
QLabel#harvestMeta { font-family: "Georgia"; font-size: 42px; color: #1B4332; }
QPushButton#game {
    background: #FFFDF8; border: 1px solid #CFC5AE; border-radius: 8px;
    padding: 6px 10px; color: #57534E;
}
QPushButton#game:checked { background: #E7EFE3; color: #1B4332; border-color: #2F7D5B; }
QToolTip {
    background: #1B4332; color: #F8F5EC; border: 1px solid #1B4332; padding: 4px 7px;
}
QMenu { background: #FFFDF8; color: #1F2A24; border: 1px solid #CFC5AE; padding: 6px; }
QMenu::item { background: transparent; padding: 7px 26px 7px 12px; }
QMenu::item:selected { background: #F1EDE1; color: #1B4332; }
QMenu::item:disabled { color: #A8A293; }
QMenu::separator { height: 1px; background: #E1D9C7; margin: 5px 8px; }
"""


def app_qss() -> str:
    """Paper-garden stylesheet for the whole application (no root scope)."""
    body = _PAGE_QSS.replace(
        _ROOT_RULE,
        "QWidget { color: #1F2A24; font-size: 13px; }\n"
        "QMainWindow, QWidget#root { background-color: #F4F2EB; }",
    )
    body = body.replace("QWidget#__ROOT__ ", "").replace("QWidget#__ROOT__", "")
    return (
        body + _SHELL_QSS
    ).replace("@ASSETS@", ASSETS_DIR.as_posix())


_active_theme = theme_for(DEFAULT_THEME)


def motion_enabled() -> bool:
    """Respect system motion preferences, including on older Qt versions."""
    from PySide6.QtWidgets import QApplication, QStyle

    if not getattr(QApplication.instance(), "_gp_motion", True):
        return False
    hints = QApplication.styleHints()
    if hasattr(hints, "accessibility"):
        accessibility = hints.accessibility()
        if hasattr(accessibility, "motionPreference"):
            return accessibility.motionPreference().name != "ReducedMotion"
    return QApplication.style().styleHint(QStyle.SH_Widget_Animation_Duration) > 0


def current_theme() -> Theme:
    return _active_theme


def ink(original: str) -> str:
    """Colour for custom painting, with a fallback for module-specific accents."""
    return swatches(_active_theme).get(original.upper(), original)


def set_themed_style(widget, source: str) -> None:
    """Retain the untinted style, including later status changes."""
    widget._gp_style = source
    widget.setStyleSheet(stylesheet(source, _active_theme))


def apply_theme(key: str) -> None:
    """Restyle the existing widgets without rebuilding boards or losing edits."""
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication

    from .ui_art import set_symbol

    global _active_theme
    app = QApplication.instance()
    theme = theme_for(key)
    _active_theme = theme
    app._gp_theme = theme.key
    if not hasattr(app, "_gp_original_palette"):
        app._gp_original_palette = QPalette(app.palette())
    palette = QPalette(app._gp_original_palette)
    if theme.key != DEFAULT_THEME:
        for role, color in (
            (QPalette.Window, theme.window), (QPalette.WindowText, theme.text),
            (QPalette.Base, theme.card), (QPalette.AlternateBase, theme.layer),
            (QPalette.Button, theme.card), (QPalette.ButtonText, theme.text),
            (QPalette.Text, theme.text), (QPalette.PlaceholderText, theme.muted),
            (QPalette.Highlight, theme.soft), (QPalette.HighlightedText, theme.heading),
            (QPalette.Link, theme.accent), (QPalette.ToolTipBase, theme.card),
            (QPalette.ToolTipText, theme.text),
        ):
            palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(stylesheet(app_qss(), theme))
    for widget in app.allWidgets():
        if widget.objectName() == "railTheme":
            widget.setText(theme.name)
        if hasattr(widget, "_gp_style"):
            widget.setStyleSheet(stylesheet(widget._gp_style, theme))
        if hasattr(widget, "_gp_symbol"):
            set_symbol(widget, *widget._gp_symbol)
    for window in app.topLevelWidgets():
        window.update()
