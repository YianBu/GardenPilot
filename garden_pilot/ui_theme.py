"""Paper-garden theme shared by GardenPilot pages and the application shell.

``page_qss(root)`` returns the whole page stylesheet scoped to ``QWidget#<root>``
so a page can adopt the warm-paper look while the rest of the application keeps
its shell stylesheet.  Inline colors used by pages (status labels, result
badges) come from the semantic helpers here.
"""

from __future__ import annotations

from .paths import ASSETS_DIR

# 纸面画布与卡片
WINDOW = "#F4F2EB"
SURFACE = "#FFFDF8"
SURFACE_ALT = "#FAF7F0"
RAIL = "#FBF9F3"
BORDER = "#E3DDCD"
BORDER_STRONG = "#CFC7B3"
DIVIDER = "#EAE4D6"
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
SUCCESS = ("#1F5C40", "#E4F0E1", "#B9D2B1")
FAILED = ("#9F1C1C", "#FBEAE8", "#E7B7B1")
STOPPED = ("#92400E", "#FBF0DA", "#E6CDA2")
NEUTRAL = ("#57534E", "#F1EEE5", "#DED8C8")
RUNNING = ("#FFFFFF", "#B45309", "#92400E")

# 三个游戏的信号色，用于侧栏圆点与收获印章。
GAME_SIGNAL = {
    "wuthering": "#1D4ED8",  # 鸣潮：深蓝（图标）
    "nte": "#17B0BE",  # 异环：青绿（图标）
    "dna": "#D99A2B",  # 二重螺旋：金色（图标）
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
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 14px;
}
QWidget#__ROOT__ QLabel#daCardTitle {
    color: #1B4332; font-size: 14px; font-weight: 700; font-family: "Noto Serif SC";
}
QWidget#__ROOT__ QLabel#daMuted { color: #8A8474; font-size: 11.5px; }
QWidget#__ROOT__ QLabel#daCaption { color: #8A8474; font-size: 11px; }
QWidget#__ROOT__ QLabel#daChip {
    background: #F3EFE4; border: 1px solid #DED8C8; border-radius: 7px;
    padding: 3px 9px; color: #57534E; font-size: 11.5px;
}
QWidget#__ROOT__ QLabel#daSummaryExtra { color: #57534E; font-size: 12px; }
QWidget#__ROOT__ QFrame#daSep {
    background: #EAE4D6; border: none; min-height: 1px; max-height: 1px;
}
QWidget#__ROOT__ QFrame#daStep { background: transparent; border: none; }
QWidget#__ROOT__ QFrame#daStep[state="running"] { background: #FBF1DC; border-radius: 9px; }
QWidget#__ROOT__ QFrame#daStep[state="failed"] { background: #FBEAE8; border-radius: 9px; }
QWidget#__ROOT__ QFrame#daStep[state="stopped"] { background: #F1EEE5; border-radius: 9px; }
QWidget#__ROOT__ QLabel#daStepTitle { color: #1F2A24; font-size: 13px; font-weight: 500; }
QWidget#__ROOT__ QLabel#daStepTitle[state="pending"] { color: #9B9585; }
QWidget#__ROOT__ QLabel#daStepTitle[state="done"] { color: #57534E; }
QWidget#__ROOT__ QLabel#daStepTitle[state="running"] { color: #1F2A24; font-weight: 700; }
QWidget#__ROOT__ QLabel#daStepTitle[state="failed"] { color: #9F1C1C; font-weight: 700; }
QWidget#__ROOT__ QLabel#daStepTitle[state="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daStepDetail { color: #57534E; font-size: 11.5px; }
QWidget#__ROOT__ QLabel#daStepDetail[state="pending"] { color: #A8A293; }
QWidget#__ROOT__ QLabel#daStepDetail[state="running"] { color: #B45309; }
QWidget#__ROOT__ QLabel#daStepDetail[state="failed"] { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#status { font-size: 13px; font-weight: 700; color: #1F2A24; }
QWidget#__ROOT__ QLabel#status[tone="done"] { color: #1F5C40; }
QWidget#__ROOT__ QLabel#status[tone="failed"] { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#status[tone="stopped"] { color: #78716C; }
QWidget#__ROOT__ QLabel#daElapsed {
    color: #8A8474; font-size: 11px; font-family: "Cascadia Mono", Consolas, monospace;
}
QWidget#__ROOT__ QLabel#sectionTitle {
    color: #1B4332; font-size: 14px; font-weight: 700; font-family: "Noto Serif SC";
}
QWidget#__ROOT__ QLabel#hint { color: #8A8474; font-size: 12px; }
QWidget#__ROOT__ QLabel#badge {
    color: #57534E; background: #F3EFE4; border: 1px solid #DED8C8;
    border-radius: 6px; padding: 1px 8px; font-size: 11px;
}
QWidget#__ROOT__ QLabel#error { color: #9F1C1C; }
QWidget#__ROOT__ QLabel#settingTitle { font-weight: 700; color: #1F2A24; font-size: 13px; }
QWidget#__ROOT__ QLabel#settingHint { color: #8A8474; font-size: 11px; }
QWidget#__ROOT__ QLabel#preview { background: #12211B; color: #9DB5A8; font-size: 13px; }
QWidget#__ROOT__ QFrame#previewFrame {
    background: #12211B; border: 1px solid #1F352C; border-radius: 12px;
}
QWidget#__ROOT__ QFrame#panel, QWidget#__ROOT__ QGroupBox {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 14px;
}
QWidget#__ROOT__ QGroupBox { margin-top: 0; padding-top: 38px; font-weight: 700; }
QWidget#__ROOT__ QGroupBox::title {
    subcontrol-origin: padding; subcontrol-position: top left; left: 16px; top: 12px;
    padding: 0; color: #1B4332; font-weight: 700; font-family: "Noto Serif SC";
    background-color: transparent;
}
QWidget#__ROOT__ QFrame#settingRow {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 12px;
}
QWidget#__ROOT__ QFrame#taskCard {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 14px;
}
QWidget#__ROOT__ QFrame#taskCard:hover { background: #FAF7EF; border-color: #CFC7B3; }
QWidget#__ROOT__ QFrame#taskCard[selected="true"] {
    background: #EEF4EA; border: 2px solid #2F7D5B;
}
QWidget#__ROOT__ QPushButton {
    background: #FFFDF8; border: 1px solid #D5CDBB; border-radius: 8px;
    padding: 7px 14px; color: #44403C; font-size: 13px;
}
QWidget#__ROOT__ QPushButton:hover { background: #F3EFE4; border-color: #BDB49F; }
QWidget#__ROOT__ QPushButton:pressed { background: #EBE6D8; }
QWidget#__ROOT__ QPushButton:disabled {
    background: #F6F3EA; border-color: #EAE4D6; color: #B5AF9F;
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
QWidget#__ROOT__ QPushButton#stop {
    background: #FFFDF8; border: 1px solid #D5CDBB; border-radius: 8px;
    padding: 8px 16px; color: #57534E; font-size: 13px; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#stop:hover { background: #F3EFE4; color: #1B4332; }
QWidget#__ROOT__ QPushButton#stop:disabled {
    background: #F6F3EA; border-color: #EAE4D6; color: #B5AF9F;
}
QWidget#__ROOT__ QPushButton#ghost {
    background: transparent; border-color: #D5CDBB; color: #57534E;
}
QWidget#__ROOT__ QPushButton#ghost:hover { background: #F3EFE4; color: #1B4332; }
QWidget#__ROOT__ QPushButton#danger { color: #9F1C1C; }
QWidget#__ROOT__ QPushButton#danger:hover { background: #FBEAE8; border-color: #E7B7B1; }
QWidget#__ROOT__ QPushButton#runSmall { padding: 2px 12px; font-size: 12px; }
QWidget#__ROOT__ QPushButton#runSmall:disabled {
    background: #F6F3EA; border-color: #EAE4D6; color: #B5AF9F;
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
    background: #F1EEE5; border-color: #E3DDCD; color: #C2BCAC;
}
QWidget#__ROOT__ QPushButton#play[running="true"] {
    background: #2F7D5B; border-color: #276A4D; color: #FFFFFF;
    font-size: 11px; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#segment {
    background: #F3EFE4; border: 1px solid #DED8C8; border-radius: 8px;
    padding: 7px 16px; font-size: 12.5px; color: #57534E; font-weight: 500;
}
QWidget#__ROOT__ QPushButton#segment:hover {
    background: #EBE6D8; color: #1B4332; border-color: #CFC7B3;
}
QWidget#__ROOT__ QPushButton#segment:checked {
    background: #1B4332; border: 1px solid #1B4332; color: #FFFFFF; font-weight: 700;
}
QWidget#__ROOT__ QPushButton#daLink {
    background: transparent; border: none; padding: 2px 2px;
    color: #2F7D5B; font-size: 12px; font-weight: 600;
}
QWidget#__ROOT__ QPushButton#daLink:hover { color: #276A4D; background: transparent; }
QWidget#__ROOT__ QFrame#daEditor {
    background: transparent; border: 0; border-top: 1px solid #EAE4D6;
}
QWidget#__ROOT__ QRadioButton, QWidget#__ROOT__ QCheckBox {
    color: #44403C; font-size: 12.5px; spacing: 8px; background: transparent;
}
QWidget#__ROOT__ QRadioButton::indicator {
    width: 16px; height: 16px; border-radius: 8px;
    border: 1px solid #BDB49F; background: #FFFDF8;
}
QWidget#__ROOT__ QRadioButton::indicator:hover { border-color: #8A8474; }
QWidget#__ROOT__ QRadioButton::indicator:checked {
    border: 1px solid #2F7D5B; background: #2F7D5B;
    image: url("@ASSETS@/radio-on.svg");
}
QWidget#__ROOT__ QCheckBox::indicator {
    width: 15px; height: 15px; border-radius: 4px;
    border: 1px solid #BDB49F; background: #FFFDF8;
}
QWidget#__ROOT__ QCheckBox::indicator:hover { border-color: #8A8474; }
QWidget#__ROOT__ QCheckBox::indicator:checked {
    background: #2F7D5B; border-color: #2F7D5B;
    image: url("@ASSETS@/check-on.svg");
}
QWidget#__ROOT__ QSpinBox, QWidget#__ROOT__ QDoubleSpinBox, QWidget#__ROOT__ QTimeEdit,
QWidget#__ROOT__ QDateEdit, QWidget#__ROOT__ QComboBox, QWidget#__ROOT__ QLineEdit {
    background: #FFFFFF; border: 1px solid #D5CDBB; border-radius: 7px;
    padding: 5px 8px; color: #1F2A24; font-size: 12.5px;
    selection-background-color: #DCE9D6; selection-color: #12261C;
}
QWidget#__ROOT__ QSpinBox:focus, QWidget#__ROOT__ QDoubleSpinBox:focus,
QWidget#__ROOT__ QTimeEdit:focus, QWidget#__ROOT__ QDateEdit:focus,
QWidget#__ROOT__ QComboBox:focus, QWidget#__ROOT__ QLineEdit:focus { border-color: #2F7D5B; }
QWidget#__ROOT__ QDateEdit { padding-right: 26px; padding-top: 6px; padding-bottom: 6px; }
QWidget#__ROOT__ QDateEdit::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right; width: 24px;
    background: #F3EFE4; border-left: 1px solid #EAE4D6;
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
QWidget#__ROOT__ QSpinBox::up-button, QWidget#__ROOT__ QDoubleSpinBox::up-button,
QWidget#__ROOT__ QTimeEdit::up-button {
    subcontrol-origin: border; subcontrol-position: top right; width: 20px;
    background: #F3EFE4; border-left: 1px solid #EAE4D6; border-top-right-radius: 6px;
}
QWidget#__ROOT__ QSpinBox::down-button, QWidget#__ROOT__ QDoubleSpinBox::down-button,
QWidget#__ROOT__ QTimeEdit::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right; width: 20px;
    background: #F3EFE4; border-left: 1px solid #EAE4D6; border-top: 1px solid #EAE4D6;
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
    background: #F3EFE4; border-left: 1px solid #EAE4D6;
    border-top-right-radius: 7px; border-bottom-right-radius: 7px;
}
QWidget#__ROOT__ QComboBox::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QWidget#__ROOT__ QComboBox::drop-down:hover { background: #EBE6D8; }
QWidget#__ROOT__ QComboBox QAbstractItemView {
    background: #FFFDF8; border: 1px solid #D5CDBB;
    selection-background-color: #E7EFE3; selection-color: #1B4332; outline: 0;
}
QWidget#__ROOT__ QPlainTextEdit#log {
    background: #FFFDF8; border: 1px solid #EAE4D6; border-radius: 10px; padding: 5px;
    color: #57534E; font-family: "Cascadia Mono", Consolas, monospace; font-size: 11px;
    selection-background-color: #DCE9D6; selection-color: #12261C;
}
QWidget#__ROOT__ QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QWidget#__ROOT__ QScrollBar::handle:vertical {
    background: #CFC7B3; border-radius: 4px; min-height: 24px;
}
QWidget#__ROOT__ QScrollBar::handle:vertical:hover { background: #B5AC96; }
QWidget#__ROOT__ QScrollBar::add-line:vertical,
QWidget#__ROOT__ QScrollBar::sub-line:vertical { height: 0; }
QWidget#__ROOT__ QTableWidget {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 12px;
    gridline-color: #F0EBDF; selection-background-color: #E7EFE3;
    selection-color: #1B4332; alternate-background-color: #FAF7F0;
}
QWidget#__ROOT__ QHeaderView::section {
    background: #F6F3EA; color: #7A7465; border: none;
    border-bottom: 1px solid #E3DDCD; padding: 8px; font-weight: 700;
}
QWidget#__ROOT__ QTreeWidget {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 10px;
    alternate-background-color: #FAF7F0;
}
QWidget#__ROOT__ QTreeWidget::item { padding: 5px; }
QWidget#__ROOT__ QTreeWidget::item:selected { background: #E7EFE3; color: #1B4332; }
QWidget#__ROOT__ QListWidget {
    background: #FFFDF8; color: #1F2A24;
    border: 1px solid #E3DDCD; border-radius: 10px; padding: 4px;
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
    """Paper-garden stylesheet scoped to the widget named *root*."""
    return (
        _PAGE_QSS.replace("__ROOT__", root)
        .replace("@ASSETS@", ASSETS_DIR.as_posix())
    )


_ROOT_RULE = "QWidget#__ROOT__ { background: #F4F2EB; border-radius: 12px; }"

_SHELL_QSS = """
QFrame#rail { background-color: #FBF9F3; border-right: 1px solid #E5E0D3; }
QLabel#brand {
    font-family: "Noto Serif SC"; font-size: 21px; font-weight: 700; color: #1B4332;
}
QLabel#brandSub { color: #8A8474; font-size: 11px; }
QLabel#railFoot { color: #A8A293; font-size: 11px; }
QPushButton#nav {
    text-align: left; padding: 9px 13px; border-radius: 9px;
    border: 1px solid transparent; background: transparent;
    color: #57534E; font-size: 13px; font-weight: 500;
    qproperty-iconSize: 8px 8px;
}
QPushButton#nav:hover { background: #F1EDE1; color: #1F2A24; }
QPushButton#nav:checked {
    background: #E7EFE3; border: 1px solid #D5E2CF; color: #1B4332; font-weight: 700;
}
QLabel#pageTitle {
    font-family: "Noto Serif SC"; font-size: 24px; font-weight: 700; color: #1B4332;
}
QLabel#pageSub { color: #6B6455; }
QFrame#scheduleCard { background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 14px; }
QFrame#scheduleCard:hover { background: #FAF7EF; border-color: #CFC7B3; }
QFrame#scheduleCard[selected="true"] { background: #EEF4EA; border: 2px solid #2F7D5B; }
QFrame#scheduleCard[running="true"] { background: #FBF5E8; border: 2px solid #D97706; }
QLabel#scheduleTime {
    font-family: "Noto Serif SC"; font-size: 21px; font-weight: 700; color: #1B4332;
}
QLabel#scheduleTimeSmall {
    font-family: "Noto Serif SC"; font-size: 14px; font-weight: 700; color: #1B4332;
}
QLabel#scheduleMeta { color: #8A8474; font-size: 12px; }
QLabel#scheduleSection {
    color: #6B6455; font-size: 12.5px; font-weight: 700; padding: 2px 2px 0 2px;
    font-family: "Noto Serif SC";
}
QFrame#moduleCard { background: #F8F5EC; border: 1px solid #DED8C8; border-radius: 9px; }
QFrame#moduleCard:hover { background: #F1EDE1; border-color: #CFC7B3; }
QFrame#moduleCard[dragOver="true"] { background: #E7EFE3; border: 2px dashed #2F7D5B; }
QFrame#moduleCard[taskEnabled="false"] { background: #F1EEE5; border-color: #E3DDCD; }
QFrame#moduleCard[taskEnabled="false"]:hover { background: #EBE7DA; border-color: #D5CDBB; }
QFrame#moduleCard[taskEnabled="false"][dragOver="true"] {
    background: #E7EFE3; border: 2px dashed #2F7D5B;
}
QPushButton#moduleRemove {
    background: transparent; border: none; color: #A8A293;
    font-size: 15px; font-weight: 700; padding: 0;
}
QPushButton#moduleRemove:hover { color: #9F1C1C; background: #FBEAE8; border-radius: 8px; }
QLabel#moduleIndex { color: #2F7D5B; font-size: 11px; font-weight: 700; }
QLabel#moduleName { color: #1F2A24; font-size: 13px; font-weight: 700; }
QLabel#moduleName[taskEnabled="false"] { color: #A8A293; }
QLabel#moduleIndex[taskEnabled="false"] { color: #C2BCAC; }
QLabel#moduleState { color: #8A8474; font-size: 11px; }
QFrame#harvestCard {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 14px;
}
QFrame#oneOffRow { background: #F8F5EC; border: 1px solid #E6E0D0; border-radius: 9px; }
QFrame#oneOffRow:hover { background: #F1EDE1; border-color: #CFC7B3; }
QLabel#oneOffGame { color: #1F2A24; font-size: 12.5px; font-weight: 700; }
QLabel#oneOffDate { color: #6B6455; font-size: 12px; font-family: "Noto Serif SC"; }
QLabel#oneOffTime {
    color: #1B4332; font-size: 14px; font-weight: 700; font-family: "Noto Serif SC";
}
QLabel#oneOffDot { font-size: 11px; }
QLabel#harvestTitle {
    font-family: "Noto Serif SC"; font-size: 15px; font-weight: 700; color: #1B4332;
}
QLabel#harvestHint { color: #8A8474; font-size: 11.5px; }
QLabel#harvestMeta { color: #6B6455; font-size: 11.5px; }
QLabel#harvestExtra {
    color: #57534E; background: #F3EFE4; border: 1px solid #DED8C8;
    border-radius: 7px; padding: 2px 8px; font-size: 11.5px;
}
QPushButton#game {
    background: #FFFDF8; border: 1px solid #E3DDCD; border-radius: 8px;
    padding: 6px 10px; color: #57534E;
}
QPushButton#game:checked { background: #E7EFE3; color: #1B4332; border-color: #2F7D5B; }
QToolTip {
    background: #1B4332; color: #F8F5EC; border: 1px solid #1B4332; padding: 4px 7px;
}
QMenu { background: #FFFDF8; color: #1F2A24; border: 1px solid #E3DDCD; padding: 6px; }
QMenu::item { background: transparent; padding: 7px 26px 7px 12px; }
QMenu::item:selected { background: #F1EDE1; color: #1B4332; }
QMenu::item:disabled { color: #A8A293; }
QMenu::separator { height: 1px; background: #EAE4D6; margin: 5px 8px; }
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
