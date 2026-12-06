"""GardenPilot desktop launcher."""

from __future__ import annotations

import atexit
import faulthandler
import os
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QSignalBlocker, QSize, Qt, QThread, QTime, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QImage,
    QPalette,
    QPixmap,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

GARDEN_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(GARDEN_DIR))

import cv2

from garden_pilot.capture import WindowCapture, create_capture
from garden_pilot.daily_bridge import (
    FARM_CULTIVATION,
    FARM_FORGERY,
    FARM_SIMULATION,
    FARM_TACET,
    load_settings as load_daily_settings,
    run_engine,
    save_settings as save_daily_settings,
)
from garden_pilot.config_backup import (
    export_config as export_config_backup,
    restore_config as restore_config_backup,
)
from garden_pilot.diagnostics import (
    CheckResult,
    collect_diagnostics,
    export_report as export_diagnostics_report,
    format_report as format_diagnostics_report,
)
from garden_pilot.errors import StopRequested
from garden_pilot.features import TemplateSet
from garden_pilot.app_settings import (
    AppSettings,
    load_settings as load_app_settings,
    save_settings as save_app_settings,
)
from garden_pilot.games import GAMES, get_game
from garden_pilot.hotkeys import (
    ACTION_LABELS,
    ACTION_STOP,
    ACTION_TOGGLE,
    GlobalHotkeyManager,
    HotkeySettings,
    load_settings as load_hotkey_settings,
    parse_hotkey,
    save_settings as save_hotkey_settings,
)
from garden_pilot.input import GameInput
from garden_pilot.paths import ASSETS_DIR, ICON_PATH, LOG_DIR, TEMPLATE_DIR
from garden_pilot.plans import (
    PLANS_PATH,
    Plan,
    delete_plan,
    load_plans,
    new_plan_id,
    plan_from_windows_task,
    save_plans,
    unique_plan_name,
    upsert_plan,
)
from garden_pilot.scheduler import (
    AUTOSTART_TASK_NAME,
    SchedulerError,
    TaskScheduler,
    WEEKDAY_NAMES,
)
from garden_pilot.tasks import (
    DEFAULT_TASKS,
    SCHEDULE_MODULES,
    TASK_SPECS,
    build_task,
    get_spec,
    group_by_game,
    schedule_plan_name,
    schedule_modules_for,
    task_names,
)
from garden_pilot.nte import gifts as gift_profiles
from garden_pilot.nte.launcher import close_nte_session, launch_nte
from garden_pilot.runlock import AutoRunLock
from garden_pilot.run_reports import (
    REPORT_ROOT,
    RunReportRecorder,
    latest_plan_result,
    latest_task_result,
    load_history,
    open_report,
    open_report_folder,
    prune_reports,
)
from garden_pilot.session import close_game_session
from garden_pilot.nte.settings import (
    NteSettings,
    load_settings as load_nte_settings,
    save_settings as save_nte_settings,
)
from garden_pilot.window import enable_dpi_awareness, find_game_window

from run_garden import HCENTER_FEATURES, VCENTER_FEATURES

_RUNTIME_LOG_LOCK = threading.Lock()
_CRASH_STREAM = None


def _append_runtime_log(message: str) -> None:
    """Append a diagnostic line that survives pythonw without a console."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _RUNTIME_LOG_LOCK:
            with (LOG_DIR / "gardenpilot_runtime.log").open(
                "a", encoding="utf-8"
            ) as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
    except Exception:
        pass


def _unhandled_exception(exc_type, exc_value, exc_tb) -> None:
    _append_runtime_log(
        "UNHANDLED " + "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    )


def _thread_exception(args) -> None:
    if args.exc_type is SystemExit:
        name = args.thread.name if args.thread else "?"
        _append_runtime_log(f"thread exit {name}: SystemExit")
        return
    _append_runtime_log(
        f"UNHANDLED THREAD {args.thread.name if args.thread else '?'} "
        + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    )


def _qt_message_handler(mode, _context, message) -> None:
    kind = str(mode)
    if "Warning" in kind or "Critical" in kind or "Fatal" in kind:
        _append_runtime_log(f"QT {kind}: {message}")


def _setup_runtime_logging() -> None:
    global _CRASH_STREAM
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        if sys.stdout is None or sys.stderr is None:
            stream = (LOG_DIR / "gardenpilot_console.log").open(
                "a", encoding="utf-8", buffering=1
            )
            if sys.stdout is None:
                sys.stdout = stream
            if sys.stderr is None:
                sys.stderr = stream
        _CRASH_STREAM = (LOG_DIR / "gardenpilot_crash.log").open(
            "a", encoding="utf-8", buffering=1
        )
        faulthandler.enable(file=_CRASH_STREAM, all_threads=True)
        sys.excepthook = _unhandled_exception
        threading.excepthook = _thread_exception
        atexit.register(lambda: _append_runtime_log("process exit"))
        from PySide6.QtCore import qInstallMessageHandler

        qInstallMessageHandler(_qt_message_handler)
        _append_runtime_log(f"startup pid={os.getpid()} argv={sys.argv!r}")
    except Exception as error:
        try:
            with (LOG_DIR / "gardenpilot_runtime.log").open("a", encoding="utf-8") as handle:
                handle.write(f"logging setup failed: {error}\n")
        except Exception:
            pass


STYLE = """
QWidget {
    color: #1b3635;
    font-size: 13px;
}
QMainWindow, QWidget#root { background-color: #edf9f8; }
QFrame#rail {
    background-color: #e0f4f2;
    border-right: 1px solid #c2e6e3;
}
QLabel#brand { font-size: 23px; font-weight: 800; color: #123f43; }
QLabel#brandSub { color: #5d8583; font-size: 11px; }
QLabel#railFoot { color: #6f9592; font-size: 11px; }
QPushButton#nav {
    text-align: left; padding: 10px 16px; border-radius: 10px;
    border: 1px solid transparent; background: transparent;
    color: #3f6663; font-size: 13px;
}
QPushButton#nav:hover { background: #d5efec; color: #123f43; }
QPushButton#nav:checked {
    background: #b8e5de; border: 1px solid #7fbdbd; color: #0f4f58;
}
QLabel#pageTitle { font-size: 26px; font-weight: 700; color: #123f43; }
QLabel#pageSub { color: #5d8583; }
QFrame#panel {
    background: #fbfefe; border: 1px solid #c9e6e3; border-radius: 14px;
}
QFrame#previewFrame {
    background: #e3f4f2; border: 1px solid #bfe1df; border-radius: 14px;
}
QLabel#preview { background: #e3f4f2; color: #6f9592; font-size: 14px; }
QLabel#sectionTitle { font-weight: 600; font-size: 14px; color: #173f42; }
QLabel#hint { color: #6a8d8a; font-size: 12px; }
QLabel#status { color: #2b7785; font-weight: 600; }
QFrame#taskCard {
    background: #ffffff; border: 1px solid #d4ebe8; border-radius: 12px;
}
QFrame#taskCard:hover { background: #f4fcfb; border-color: #8fc9c8; }
QFrame#taskCard[selected="true"] {
    background: #d8f2ed; border: 2px solid #3a97ad;
}
QFrame#scheduleCard {
    background: #ffffff; border: 1px solid #d4ebe8; border-radius: 12px;
}
QFrame#scheduleCard:hover { background: #f4fcfb; border-color: #8fc9c8; }
QFrame#scheduleCard[selected="true"] {
    background: #d8f2ed; border: 2px solid #3a97ad;
}
QLabel#scheduleTime {
    font-size: 20px; font-weight: 800; color: #14545c;
}
QLabel#scheduleTimeSmall {
    font-size: 14px; font-weight: 800; color: #14545c;
}
QLabel#scheduleMeta { color: #5d8583; font-size: 12px; }
QLabel#scheduleSection {
    color: #2b6f78; font-size: 12px; font-weight: 700;
    padding: 2px 2px 0 2px;
}
QFrame#moduleCard {
    background: #f1fbf9; border: 1px solid #cfe9e6; border-radius: 9px;
}
QFrame#moduleCard:hover {
    background: #e2f7f3; border-color: #6fbfc4;
}
QPushButton#moduleRemove {
    background: transparent; border: none; color: #7ba6a3;
    font-size: 15px; font-weight: 700; padding: 0;
}
QPushButton#moduleRemove:hover {
    color: #b84a5a; background: #fdeef0; border-radius: 8px;
}
QLabel#moduleIndex {
    color: #3a97ad; font-size: 11px; font-weight: 800;
}
QLabel#moduleName {
    color: #23514f; font-size: 13px; font-weight: 600;
}
QFrame#settingRow {
    background: #ffffff; border: 1px solid #d4ebe8; border-radius: 12px;
}
QLabel#settingTitle { font-weight: 600; color: #173f42; }
QLabel#settingHint { color: #6a8d8a; font-size: 11px; }
QPushButton#play {
    background: #eef9f8; border: 1px solid #b9dbd8; border-radius: 15px;
    color: #2b6f78; font-size: 13px; padding: 0;
}
QPushButton#play:hover { background: #d9f0ed; border-color: #7fbdbd; }
QLabel#badge {
    color: #1f6b74; background: #dff4f1; border: 1px solid #a9dad5;
    border-radius: 7px; padding: 1px 8px; font-size: 11px;
}
QPushButton {
    background: #ffffff; border: 1px solid #b9dbd8; border-radius: 9px;
    padding: 8px 14px; color: #23514f;
}
QPushButton:hover { background: #eaf8f6; border-color: #7fbdbd; }
QPushButton:pressed { background: #d7efec; }
QPushButton:disabled { color: #9ab5b2; background: #f2f9f8; border-color: #dcebe9; }
QPushButton#start {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #59b9c4, stop:1 #3a97ad);
    border: 1px solid #2f8298; color: #ffffff; font-weight: 700; font-size: 14px;
}
QPushButton#start:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #6cc6d0, stop:1 #45a5ba);
}
QPushButton#stop {
    background: #fdeff2; border: 1px solid #e6b3bd; color: #a83e52;
    font-weight: 600;
}
QPushButton#stop:hover { background: #fbe3e8; }
QPushButton#stop:disabled {
    background: #fbf5f6; border-color: #ecd7db; color: #c8abb1;
}
QPushButton#danger { color: #b03e52; }
QPushButton#ghost { background: transparent; border-color: #b9dbd8; color: #2b6f78; }
QCheckBox { spacing: 8px; color: #2c5654; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid #a9cfcb; background: #ffffff;
}
QCheckBox::indicator:checked { background: #3a97ad; border-color: #2f8298; }
QPlainTextEdit#log {
    background: #f4fcfb; border: 1px solid #c9e6e3; border-radius: 10px;
    color: #234442; selection-background-color: #cdeee9;
}
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical {
    background: #a9d4d1; border-radius: 4px; min-height: 30px;
}
QScrollBar::handle:vertical:hover { background: #86c5c2; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTableWidget {
    background: #ffffff; border: 1px solid #c9e6e3; border-radius: 12px;
    gridline-color: #e3f1ef; selection-background-color: #c8ece6;
    selection-color: #0f4f58;
    alternate-background-color: #f7fcfb;
}
QHeaderView::section {
    background: #e8f7f5; color: #4e7572; border: none;
    border-bottom: 1px solid #c9e6e3; padding: 8px;
}
QTableWidget::item { padding: 6px; }
QTreeWidget {
    background: #ffffff; border: 1px solid #c9e6e3; border-radius: 12px;
    alternate-background-color: #f7fcfb;
}
QTreeWidget::item { padding: 6px; }
QTreeWidget::item:selected { background: #c8ece6; color: #0f4f58; }
QLineEdit, QTimeEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: #ffffff; border: 1px solid #b4d8d4; border-radius: 8px;
    padding: 6px 8px; color: #1b3635;
}
QLineEdit:focus, QTimeEdit:focus, QComboBox:focus, QSpinBox:focus,
QDoubleSpinBox:focus { border-color: #4aa3b5; }
QComboBox { padding-right: 30px; }
QComboBox::drop-down {
    subcontrol-origin: padding; subcontrol-position: top right;
    width: 26px; background: #eef9f8;
    border-left: 1px solid #c9e6e3;
    border-top-right-radius: 7px; border-bottom-right-radius: 7px;
}
QComboBox::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QComboBox::drop-down:hover { background: #d9f0ed; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QTimeEdit::up-button {
    subcontrol-origin: border; subcontrol-position: top right;
    width: 22px; background: #eef9f8;
    border-left: 1px solid #b4d8d4; border-top-right-radius: 7px;
}
QSpinBox::down-button, QDoubleSpinBox::down-button, QTimeEdit::down-button {
    subcontrol-origin: border; subcontrol-position: bottom right;
    width: 22px; background: #eef9f8;
    border-left: 1px solid #b4d8d4; border-top: 1px solid #c9e6e3;
    border-bottom-right-radius: 7px;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QTimeEdit::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::down-button:hover, QTimeEdit::down-button:hover {
    background: #d9f0ed;
}
QSpinBox, QDoubleSpinBox, QTimeEdit { padding-right: 28px; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QTimeEdit::up-arrow {
    image: url("@ASSETS@/chevron-up.svg"); width: 11px; height: 7px;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QTimeEdit::down-arrow {
    image: url("@ASSETS@/chevron-down.svg"); width: 11px; height: 7px;
}
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #b4d8d4;
    selection-background-color: #c8ece6; selection-color: #0f4f58;
}
QComboBox QAbstractItemView::item:selected {
    background: #c8ece6; color: #0f4f58;
}
QGroupBox {
    border: 1px solid #c9e6e3; border-radius: 12px; margin-top: 10px;
    padding-top: 8px; background: #fbfefe;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 12px; padding: 0 4px; color: #4e7572;
}
QDialog { background: #f0faf9; }
QToolTip {
    background: #ffffff; color: #1b3635; border: 1px solid #b4d8d4;
    padding: 4px 7px;
}
QMenu {
    background: #ffffff; color: #1b3635; border: 1px solid #c9e6e3;
    padding: 6px;
}
QMenu::item { background: transparent; padding: 7px 26px 7px 12px; }
QMenu::item:selected { background: #c8ece6; color: #0f4f58; }
QMenu::item:disabled { color: #9ab5b2; }
QMenu::separator { height: 1px; background: #d4ebe8; margin: 5px 8px; }
QLabel#error { color: #b03e52; }
QPushButton#game {
    background: #ffffff; border: 1px solid #d4ebe8; border-radius: 8px;
    padding: 6px 10px; color: #5d8583;
}
QPushButton#game:checked {
    background: #d9f0ed; color: #14545c; border-color: #4aa3b5;
}
QPushButton#segment {
    background: #ffffff; border: 1px solid #c9e6e3; border-radius: 9px;
    padding: 7px 18px; color: #5d8583; font-size: 12px;
}
QPushButton#segment:hover { background: #eaf8f6; color: #123f43; }
QPushButton#segment:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #59b9c4, stop:1 #3a97ad);
    border: 1px solid #2f8298; color: #ffffff; font-weight: 600;
}
QListWidget {
    background: #ffffff; color: #294a48;
    border: 1px solid #c9e6e3; border-radius: 8px; padding: 4px;
}
QListWidget::item { padding: 4px 6px; }
QListWidget::item:selected { background: #c8ece6; color: #0f4f58; }
"""
STYLE = STYLE.replace("@ASSETS@", ASSETS_DIR.as_posix())


def load_templates(game):
    """Templates are optional per module; missing folders just skip them."""
    if game.key == "wuthering":
        return TemplateSet(
            TEMPLATE_DIR,
            screen=game.screen,
            hcenter=HCENTER_FEATURES,
            vcenter=VCENTER_FEATURES,
        )
    folder = TEMPLATE_DIR / game.key
    if not folder.is_dir():
        return None
    try:
        return TemplateSet(folder, screen=game.screen)
    except Exception:  # noqa: BLE001 - a broken template folder must not block OCR tasks
        return None


def append_log_line(view: QPlainTextEdit, message: str) -> None:
    """Append one timestamped line, collapsing back-to-back repeats."""
    stamp = time.strftime("%H:%M:%S ")
    now = time.time()
    state = getattr(view, "_last_log_line", None)
    if state is not None and state[0] == message and now - state[1] <= 30:
        count = state[2] + 1
        view._last_log_line = (message, now, count)
        cursor = view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        cursor.removeSelectedText()
        cursor.insertText(f"{stamp}{message}（×{count}）")
        view.setTextCursor(cursor)
        return
    view._last_log_line = (message, now, 1)
    view.appendPlainText(stamp + message)


class Worker(QObject):
    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, task_keys, use_ocr: bool, foreground: bool) -> None:
        super().__init__()
        self.task_keys = list(task_keys)
        self.use_ocr = use_ocr
        self.foreground = foreground
        self.runner = None
        self.stop_requested = False

    def stop(self) -> None:
        self.stop_requested = True
        if self.runner is not None:
            self.runner.stop_requested = True

    @Slot()
    def run(self) -> None:
        captures = []
        try:
            specs = [get_spec(key) for key in self.task_keys]
            need_ocr = self.use_ocr or any(spec.requires_ocr for spec in specs)
            ocr = None
            if need_ocr:
                self.status.emit("初始化 OCR")
                from garden_pilot.ocr import TextRecognizer

                ocr = TextRecognizer()

            for game_key, keys in group_by_game(self.task_keys):
                if self.stop_requested:
                    raise StopRequested()
                game = get_game(game_key)
                window = find_game_window(game)
                if window is None:
                    raise RuntimeError(f"没有找到{game.name}窗口，请先启动游戏")
                templates = load_templates(game)
                capture, backend = create_capture(window, screen=game.screen)
                captures.append(capture)
                self.log.emit(f"{game.name}：截图方式 {backend}")
                if game_key == "nte" and backend != "WGC":
                    self.log.emit(
                        "警告：异环客户端以管理员权限运行，当前抓图回退到桌面捕获；"
                        "请以管理员身份重启 GardenPilot，否则自动登录和后台点击可能失效。"
                    )
                group_foreground = (
                    self.foreground
                    or game.foreground_default
                    or any(get_spec(key).requires_foreground for key in keys)
                )
                game_input = GameInput(
                    window.hwnd,
                    window.client_rect,
                    use_foreground=group_foreground,
                )
                for key in keys:
                    if self.stop_requested:
                        raise StopRequested()
                    spec = get_spec(key)
                    task_ocr = ocr if (self.use_ocr or spec.requires_ocr) else None
                    runner = build_task(
                        key,
                        templates=templates,
                        capture=capture,
                        game_input=game_input,
                        ocr=task_ocr,
                        on_log=self.log.emit,
                        on_status=self.status.emit,
                        on_frame=self.preview.emit,
                    )
                    self.runner = runner
                    self.log.emit(f"开始任务：{spec.name}")
                    runner.run()
                    self.log.emit(f"任务结束：{spec.name}")
        except StopRequested:
            self.log.emit("已停止")
            self.status.emit("已停止")
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            self.log.emit("错误：" + str(exc))
            traceback.print_exc()
            self.failed.emit(str(exc))
        finally:
            for capture in captures:
                capture.close()
            self.runner = None
            self.finished.emit()


class EngineWorker(QObject):
    """Runs the vendored daily engine in a worker thread."""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self, mode: str, settings: dict) -> None:
        super().__init__()
        self.mode = mode
        self.settings = dict(settings)
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    @Slot()
    def run(self) -> None:
        ok = run_engine(self.mode, self.settings, self.log.emit, self.stop_event)
        self.finished.emit(ok)


class DiagnosticsWorker(QObject):
    finished = Signal(object)

    @Slot()
    def run(self) -> None:
        try:
            checks = collect_diagnostics()
        except Exception as exc:  # noqa: BLE001 - surfaced in the viewer
            checks = [CheckResult("诊断", "error", f"检查失败：{exc}")]
        self.finished.emit(checks)


class NteLaunchWorker(QObject):
    """Launch the NTE launcher without blocking the UI."""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    def _emit(self, message: str) -> None:
        self.log.emit(message)
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with (LOG_DIR / "nte_launcher.log").open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
        except Exception:
            pass

    @Slot()
    def run(self) -> None:
        ok = launch_nte(self._emit, self.stop_event)
        self.finished.emit(ok)


class TaskCard(QFrame):
    """Selectable task card in the daily panel."""

    def __init__(self, spec, parent=None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.setObjectName("taskCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        name = QLabel(spec.name)
        name.setObjectName("sectionTitle")
        header.addWidget(name)
        header.addStretch(1)
        badge = QLabel(spec.badge)
        badge.setObjectName("badge")
        header.addWidget(badge)
        self.check = QCheckBox()
        self.check.setChecked(True)
        self.check.setCursor(Qt.PointingHandCursor)
        header.addWidget(self.check)
        layout.addLayout(header)

        description = QLabel(spec.description)
        description.setObjectName("hint")
        description.setWordWrap(True)
        layout.addWidget(description)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.result_badge = QLabel("")
        self.result_badge.setObjectName("taskResult")
        self.result_badge.setVisible(False)
        footer.addWidget(self.result_badge)
        footer.addStretch(1)
        self.report_button = QPushButton("查看报告")
        self.report_button.setObjectName("ghost")
        self.report_button.setFixedHeight(22)
        self.report_button.setStyleSheet(
            "QPushButton { padding: 1px 8px; font-size: 11px; }"
        )
        self.report_button.setVisible(False)
        self.report_button.clicked.connect(self._open_latest_report)
        footer.addWidget(self.report_button)
        layout.addLayout(footer)

        self.check.toggled.connect(self._sync_selection)
        self.refresh_result()

    def refresh_result(self) -> None:
        entry = latest_task_result(self.spec.key)
        if not entry:
            self.result_badge.setVisible(False)
            self.report_button.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        colours = {
            "success": ("#217a5c", "#e2f6ef", "#b7e3d4"),
            "failed": ("#b84a5a", "#fdeef0", "#efc2ca"),
            "stopped": ("#a86b1f", "#fdf3e2", "#ecd3a8"),
        }
        text = labels.get(outcome, "今日已运行")
        fg, bg, border = colours.get(outcome, ("#2b6f78", "#dff4f1", "#a9dad5"))
        self.result_badge.setText(text)
        self.result_badge.setStyleSheet(
            f"color: {fg}; background: {bg}; border: 1px solid {border};"
            " border-radius: 7px; padding: 1px 7px; font-size: 11px;"
        )
        self.result_badge.setToolTip(
            f"{entry.get('started_at', '')} · {text}"
        )
        self.result_badge.setVisible(True)
        self.report_button.setVisible(bool(entry.get("report_path")))
        self.report_button.setToolTip("打开最近一次运行报告")

    def _open_latest_report(self) -> None:
        entry = latest_task_result(self.spec.key)
        path = str((entry or {}).get("report_path") or "")
        if not path:
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - best effort
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def _sync_selection(self, checked: bool) -> None:
        self.setProperty("selected", bool(checked))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    @property
    def checked(self) -> bool:
        return self.check.isChecked()

    def set_checked(self, checked: bool) -> None:
        self.check.setChecked(bool(checked))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.LeftButton:
            self.check.toggle()
            event.accept()
            return
        super().mousePressEvent(event)


class TaskBoard(QWidget):
    """One game's task workspace: cards, live preview, controls and log."""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(
        self,
        game_key: str,
        title: str,
        subtitle: str,
        note: str,
        show_ocr: bool = True,
        parent=None,
        spec_filter=None,
        default_selected=None,
        extra_widget=None,
        order=None,
    ) -> None:
        super().__init__(parent)
        self.game_key = game_key
        self.cards: dict[str, TaskCard] = {}
        self.last_frame: np.ndarray | None = None

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(292)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel(subtitle)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 4, 0)
        container_layout.setSpacing(10)
        specs = [
            spec
            for spec in TASK_SPECS
            if spec.game == game_key and (spec_filter is None or spec_filter(spec))
        ]
        if order:
            specs.sort(key=lambda spec: order.index(spec.key) if spec.key in order else len(order))
        for spec in specs:
            card = TaskCard(spec)
            if default_selected is not None and spec.key not in default_selected:
                card.set_checked(False)
            card.check.toggled.connect(self._update_selection_summary)
            self.cards[spec.key] = card
            container_layout.addWidget(card)
        container_layout.addStretch(1)
        scroll.setWidget(container)
        left_layout.addWidget(scroll, 1)
        if extra_widget is not None:
            left_layout.addWidget(extra_widget)
        self.selection_label = QLabel()
        self.selection_label.setObjectName("hint")
        self.selection_label.setWordWrap(True)
        left_layout.addWidget(self.selection_label)
        self._update_selection_summary()
        layout.addWidget(left, 0, 0, 2, 1)

        center = QVBoxLayout()
        center.setSpacing(8)
        preview_frame = QFrame()
        preview_frame.setObjectName("previewFrame")
        preview_layout = QVBoxLayout(preview_frame)
        preview_layout.setContentsMargins(8, 8, 8, 8)
        self.preview = QLabel("等待画面…")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(QSize(260, 150))
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_layout.addWidget(self.preview)
        center.addWidget(preview_frame, 1)

        status_row = QHBoxLayout()
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #6a9b98;")
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        status_hint = QLabel("实时预览 · 请勿最小化游戏窗口")
        status_hint.setObjectName("hint")
        status_row.addWidget(status_hint)
        center.addLayout(status_row)
        layout.addLayout(center, 0, 1)

        right = QVBoxLayout()
        right.setSpacing(12)
        options = QGroupBox("运行设置")
        options_layout = QVBoxLayout(options)
        self.ocr_check = QCheckBox("启用 OCR 进度判断")
        self.ocr_check.setChecked(bool(show_ocr))
        self.ocr_check.setVisible(show_ocr)
        self.foreground_check = QCheckBox("前台点击（默认后台点击）")
        options_layout.addWidget(self.ocr_check)
        options_layout.addWidget(self.foreground_check)
        if note:
            note_label = QLabel(note)
            note_label.setObjectName("hint")
            note_label.setWordWrap(True)
            options_layout.addWidget(note_label)
        right.addWidget(options)

        controls = QGroupBox("控制")
        controls_layout = QVBoxLayout(controls)
        self.start_button = QPushButton("开始运行")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(44)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        self.snap_button = QPushButton("截图测试")
        self.snap_button.clicked.connect(lambda: self.snapshot_requested.emit(self))
        controls_layout.addWidget(self.start_button)
        controls_layout.addWidget(self.stop_button)
        controls_layout.addWidget(self.snap_button)
        if not is_admin():
            self.admin_button = QPushButton("以管理员身份重启")
            self.admin_button.clicked.connect(lambda: self.window().relaunch_as_admin())
            controls_layout.addWidget(self.admin_button)
        right.addWidget(controls)
        right.addStretch(1)
        right_widget = QWidget()
        right_widget.setLayout(right)
        right_widget.setFixedWidth(252)
        layout.addWidget(right_widget, 0, 2)

        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(110)
        self.log_view.setMaximumHeight(150)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group, 1, 1, 1, 2)

    # ------------------------------------------------------------- reporting
    def selected_keys(self) -> list[str]:
        return [
            spec.key
            for spec in TASK_SPECS
            if spec.game == self.game_key
            and spec.key in self.cards
            and self.cards[spec.key].checked
        ]

    def select_only(self, keys) -> None:
        wanted = set(keys)
        for key, card in self.cards.items():
            card.set_checked(key in wanted)

    def _update_selection_summary(self, *_args) -> None:
        selected = [
            spec
            for spec in TASK_SPECS
            if spec.game == self.game_key
            and spec.key in self.cards
            and self.cards[spec.key].checked
        ]
        if selected:
            names = "、".join(spec.name for spec in selected)
            self.selection_label.setText(f"已选择 {len(selected)} 项")
            self.selection_label.setToolTip(names)
        else:
            self.selection_label.setText("尚未选择任务")
            self.selection_label.setToolTip("")

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def refresh_task_statuses(self) -> None:
        for card in self.cards.values():
            card.refresh_result()

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        if message == "已停止":
            self.status_dot.setStyleSheet("color: #b07a22;")
        elif "失败" in message or "错误" in message:
            self.status_dot.setStyleSheet("color: #b84a5a;")
        elif message in ("空闲", "已完成", "已停止"):
            self.status_dot.setStyleSheet("color: #217a5c;")
        else:
            self.status_dot.setStyleSheet("color: #3a97ad;")

    def show_frame(self, frame: np.ndarray) -> None:
        self.last_frame = frame
        rgb = np.ascontiguousarray(frame[:, :, ::-1])
        height, width = rgb.shape[:2]
        image = QImage(rgb.data, width, height, 3 * width, QImage.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(image)
        target = self.preview.size()
        self.preview.setPixmap(
            pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.snap_button.setEnabled(not running)


class ScheduleDialog(QDialog):
    """Create or edit one local one-stop plan."""

    def __init__(self, parent=None, plan=None, repeat: str | None = None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.initial_repeat = (
            "每周" if plan is not None and plan.weekly else (repeat or "每天")
        )
        if plan is not None:
            window_title = "编辑启动时间"
        else:
            window_title = (
                "新建每周计划" if self.initial_repeat == "每周" else "新建每日计划"
            )
        self.setWindowTitle(window_title)
        self.setModal(True)
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)

        title = QLabel(window_title)
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            "设置一个启动时间，再把任务卡片挂在下面；执行顺序按卡片顺序，前一张执行完再执行下一张。"
        )
        subtitle.setObjectName("hint")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        form.setColumnStretch(1, 1)
        row = 0

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("留空自动生成，例如：鸣潮每日 → 异环每日 0700")
        form.addWidget(QLabel("计划名称"), row, 0)
        form.addWidget(self.name_edit, row, 1)
        row += 1

        sequence_box = QWidget()
        sequence_layout = QVBoxLayout(sequence_box)
        sequence_layout.setContentsMargins(0, 0, 0, 0)
        sequence_layout.setSpacing(6)
        add_row = QHBoxLayout()
        self.module_combo = QComboBox()
        self._module_labels: dict[str, str] = {
            key: label for key, label, _description in SCHEDULE_MODULES
        }
        self._module_descriptions: dict[str, str] = {
            key: description for key, _label, description in SCHEDULE_MODULES
        }
        self._refresh_module_options(self.initial_repeat)
        add_row.addWidget(self.module_combo, 1)
        self.add_module_button = QPushButton("添加任务")
        self.add_module_button.clicked.connect(self._add_module)
        add_row.addWidget(self.add_module_button)
        sequence_layout.addLayout(add_row)
        self.sequence_list = QListWidget()
        self.sequence_list.setMinimumHeight(110)
        self.sequence_list.setMaximumHeight(150)
        self.sequence_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.sequence_list.setDragDropMode(QAbstractItemView.InternalMove)
        sequence_layout.addWidget(self.sequence_list)
        move_row = QHBoxLayout()
        self.move_up_button = QPushButton("上移")
        self.move_up_button.clicked.connect(lambda: self._move_module(-1))
        self.move_down_button = QPushButton("下移")
        self.move_down_button.clicked.connect(lambda: self._move_module(1))
        self.remove_module_button = QPushButton("移除")
        self.remove_module_button.setObjectName("danger")
        self.remove_module_button.clicked.connect(self._remove_module)
        move_row.addWidget(self.move_up_button)
        move_row.addWidget(self.move_down_button)
        move_row.addWidget(self.remove_module_button)
        move_row.addStretch(1)
        sequence_layout.addLayout(move_row)
        form.addWidget(QLabel("任务卡片"), row, 0, Qt.AlignTop)
        form.addWidget(sequence_box, row, 1)
        row += 1

        sequence_hint = QLabel(
            "从上到下执行；可添加、移除、上移、下移。"
            "同一启动时间下，上一张任务卡片结束后再执行下一张。"
        )
        sequence_hint.setObjectName("hint")
        sequence_hint.setWordWrap(True)
        form.addWidget(sequence_hint, row, 0, 1, 2)
        row += 1

        self.trigger_combo = QComboBox()
        self.trigger_combo.addItems(["每天", "每周"])
        form.addWidget(QLabel("重复方式"), row, 0)
        form.addWidget(self.trigger_combo, row, 1)
        row += 1

        self.time_edit = QTimeEdit(QTime(9, 0))
        self.time_edit.setDisplayFormat("HH:mm")
        form.addWidget(QLabel("执行时间（开始运行）"), row, 0)
        form.addWidget(self.time_edit, row, 1)
        row += 1

        timeout_row = QHBoxLayout()
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(0, 24)
        self.timeout_spin.setValue(0)
        timeout_row.addWidget(self.timeout_spin)
        timeout_row.addWidget(QLabel("小时（0 = 无限制，每日任务建议 0）"))
        timeout_row.addStretch(1)
        form.addWidget(QLabel("超时时间"), row, 0)
        form.addLayout(timeout_row, row, 1)
        row += 1

        self.weekday_label = QLabel("星期")
        self.weekday_widget = QWidget()
        weekday_row = QHBoxLayout(self.weekday_widget)
        weekday_row.setContentsMargins(0, 0, 0, 0)
        weekday_row.setSpacing(4)
        self.weekday_checks: list[QCheckBox] = []
        for index, name in enumerate(WEEKDAY_NAMES):
            check = QCheckBox(name)
            check.setChecked(index == time.localtime().tm_wday)
            weekday_row.addWidget(check)
            self.weekday_checks.append(check)
        weekday_row.addStretch(1)
        self.weekday_label.setVisible(False)
        self.weekday_widget.setVisible(False)
        form.addWidget(self.weekday_label, row, 0)
        form.addWidget(self.weekday_widget, row, 1)
        row += 1

        self.exit_check = QCheckBox("任务完成后自动退出 (-e)")
        self.exit_check.setChecked(True)
        form.addWidget(QLabel("启动选项"), row, 0)
        form.addWidget(self.exit_check, row, 1)
        row += 1

        self.wait_check = QCheckBox("等待上一项 GardenPilot 任务完成后再启动")
        self.wait_check.setToolTip(
            "多个计划同时到点时排队执行；建议同时勾选任务完成后自动退出。"
        )
        form.addWidget(QLabel("排队执行"), row, 0)
        form.addWidget(self.wait_check, row, 1)
        row += 1

        layout.addLayout(form)

        wait_hint = QLabel(
            "勾选排队后，如果另一个 GardenPilot 自动任务仍在运行，本次会等待它结束。"
            "异环每日可勾选「完成后退出游戏并关闭启动器」，再启动下一个游戏。"
        )
        wait_hint.setObjectName("hint")
        wait_hint.setWordWrap(True)
        layout.addWidget(wait_hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setMinimumHeight(38)
        cancel.clicked.connect(self.reject)
        create = QPushButton("保存" if plan is not None else "创建")
        create.setObjectName("start")
        create.setMinimumHeight(38)
        create.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(create)
        layout.addLayout(buttons)

        self.trigger_combo.currentIndexChanged.connect(self._sync_repeat)
        if plan is not None:
            self.name_edit.setText(plan.name)
            self._set_time(self.time_edit, plan.time_text)
            self.trigger_combo.setCurrentIndex(1 if plan.weekly else 0)
            self._sync_repeat(self.trigger_combo.currentIndex())
            for key in plan.task_keys:
                self._add_module(key)
            if plan.weekly and plan.days:
                for index, check in enumerate(self.weekday_checks):
                    check.setChecked(index in set(plan.days))
            self.timeout_spin.setValue(int(plan.timeout_hours))
            self.exit_check.setChecked(bool(plan.exit_after))
            self.wait_check.setChecked(bool(plan.wait_previous))
        else:
            if self.initial_repeat == "每周":
                self.trigger_combo.setCurrentIndex(1)
                self._sync_repeat(1)
                self._add_module(schedule_modules_for("每周")[0][0])
            else:
                self._add_module("daily")

    def _add_module(self, key: str | None = None) -> None:
        module_key = key or self.module_combo.currentData()
        if not module_key:
            return
        for index in range(self.sequence_list.count()):
            if self.sequence_list.item(index).data(Qt.UserRole) == module_key:
                self.sequence_list.setCurrentRow(index)
                return
        label = self._module_labels.get(module_key, module_key)
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, module_key)
        self.sequence_list.addItem(item)
        self.sequence_list.setCurrentRow(self.sequence_list.count() - 1)

    def _move_module(self, delta: int) -> None:
        row = self.sequence_list.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= self.sequence_list.count():
            return
        item = self.sequence_list.takeItem(row)
        self.sequence_list.insertItem(target, item)
        self.sequence_list.setCurrentRow(target)

    def _remove_module(self) -> None:
        row = self.sequence_list.currentRow()
        if row >= 0:
            self.sequence_list.takeItem(row)

    def accept(self) -> None:  # noqa: N802 - Qt API
        if self.sequence_list.count() == 0:
            QMessageBox.warning(self, "计划任务", "请至少添加一个模块。")
            return
        repeat = "每周" if self.trigger_combo.currentIndex() == 1 else "每天"
        allowed = {key for key, _label, _desc in schedule_modules_for(repeat)}
        invalid = [
            self.sequence_list.item(index).text()
            for index in range(self.sequence_list.count())
            if self.sequence_list.item(index).data(Qt.UserRole) not in allowed
        ]
        if invalid:
            QMessageBox.warning(
                self,
                "计划任务",
                "以下任务不属于当前计划类型，请先移除：" + "、".join(invalid),
            )
            return
        if self.trigger_combo.currentIndex() == 1 and not any(
            check.isChecked() for check in self.weekday_checks
        ):
            QMessageBox.warning(self, "计划任务", "每周计划至少选择一个星期。")
            return
        super().accept()

    def _sync_weekday(self, index: int) -> None:
        weekly = index == 1
        self.weekday_label.setVisible(weekly)
        self.weekday_widget.setVisible(weekly)

    def _sync_repeat(self, index: int) -> None:
        self._sync_weekday(index)
        self._refresh_module_options("每周" if index == 1 else "每天")

    def _refresh_module_options(self, repeat: str) -> None:
        current = self.module_combo.currentData()
        self.module_combo.clear()
        for key, label, description in schedule_modules_for(repeat):
            self.module_combo.addItem(label, key)
            self.module_combo.setItemData(
                self.module_combo.count() - 1, description, Qt.ToolTipRole
            )
        if current:
            index = self.module_combo.findData(current)
            if index >= 0:
                self.module_combo.setCurrentIndex(index)

    @staticmethod
    def _set_time(editor: QTimeEdit, text: str) -> None:
        value = QTime.fromString(str(text or ""), "HH:mm")
        if value.isValid():
            editor.setTime(value)

    def values(self) -> dict:
        weekly = self.trigger_combo.currentIndex() == 1
        days = (
            [index for index, check in enumerate(self.weekday_checks) if check.isChecked()]
            if weekly
            else []
        )
        time_text = self.time_edit.time().toString("HH:mm")
        tasks: list[str] = []
        labels: list[str] = []
        for index in range(self.sequence_list.count()):
            item = self.sequence_list.item(index)
            key = item.data(Qt.UserRole)
            if key:
                tasks.append(key)
                labels.append(item.text())
        label = " → ".join(labels) if labels else "未选择模块"
        suffix = (
            " " + "、".join(WEEKDAY_NAMES[day] for day in days)
            if weekly and days
            else ""
        )
        name_time = time_text.replace(":", "")
        name = self.name_edit.text().strip() or f"{label} {name_time}{suffix}"
        return {
            "id": self.plan.id if self.plan is not None else "",
            "name": name,
            "time": time_text,
            "repeat": "每周" if weekly else "每天",
            "days": days,
            "tasks": tasks,
            "timeout_hours": self.timeout_spin.value(),
            "exit_after": self.exit_check.isChecked(),
            "wait_previous": self.wait_check.isChecked(),
        }


_gift_ocr = None


class GiftNameWorker(QObject):
    """Read the selected gift character's name without blocking the UI."""

    finished = Signal(str)

    def __init__(self, crop) -> None:
        super().__init__()
        self.crop = crop

    @Slot()
    def run(self) -> None:
        global _gift_ocr
        name = ""
        try:
            if _gift_ocr is None:
                from garden_pilot.ocr import TextRecognizer

                _gift_ocr = TextRecognizer()
            name = "".join(_gift_ocr.texts(self.crop)).strip()
        except Exception:
            name = ""
        self.finished.emit(name)


class GiftSlotDialog(QDialog):
    """Pick the captured gift slots that should be sent, in priority order."""

    def __init__(self, frame, name: str, selected_slots=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择赠礼")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setMinimumSize(780, 520)
        self._selected = list(selected_slots or [])
        self._buttons: list[QPushButton] = []
        self._crops = [self._crop(frame, index) for index in range(gift_profiles.MAX_GIFT_SLOTS)]

        layout = QVBoxLayout(self)
        title = QLabel(f"{name}：点击礼物卡片选择要赠送的礼物，数字顺序即优先级")
        title.setWordWrap(True)
        layout.addWidget(title)
        grid = QGridLayout()
        grid.setSpacing(8)
        for index, crop in enumerate(self._crops):
            button = QPushButton()
            button.setCheckable(True)
            button.setMinimumSize(130, 82)
            button.setIconSize(QSize(110, 52))
            if crop is not None and crop.size:
                rgb = np.ascontiguousarray(crop[:, :, ::-1])
                height, width = rgb.shape[:2]
                image = QImage(rgb.data, width, height, 3 * width, QImage.Format_RGB888).copy()
                button.setIcon(QIcon(QPixmap.fromImage(image)))
            button.clicked.connect(lambda _checked=False, slot=index: self._toggle(slot))
            self._buttons.append(button)
            grid.addWidget(button, index // gift_profiles.GIFT_COLUMNS, index % gift_profiles.GIFT_COLUMNS)
        layout.addLayout(grid)
        hint = QLabel("未选择时会尝试自动勾选前三个可见礼物；也可以全部取消后重新选择。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if not self._selected:
            self._selected = self._auto_slots()
        self._refresh_labels()

    @staticmethod
    def _crop(frame, index: int):
        if frame is None or getattr(frame, "size", 0) == 0:
            return None
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gift_profiles.GIFT_FIRST
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        row, column = divmod(index, gift_profiles.GIFT_COLUMNS)
        x1 = round((first_x + column * gift_profiles.GIFT_COLUMN_STEP) * width)
        y1 = round((first_y + row * gift_profiles.GIFT_ROW_STEP) * height)
        x2 = round(x1 + box_width * width)
        y2 = round(y1 + box_height * height)
        return frame[y1:y2, x1:x2]

    def _auto_slots(self) -> list[int]:
        visible = []
        for index, crop in enumerate(self._crops):
            if crop is None or crop.size == 0:
                continue
            if float(crop.std()) > 8 and float(crop.mean()) > 8:
                visible.append(index)
        return visible[:3]

    def _toggle(self, index: int) -> None:
        if index in self._selected:
            self._selected.remove(index)
        else:
            self._selected.append(index)
        self._refresh_labels()

    def _refresh_labels(self) -> None:
        for index, button in enumerate(self._buttons):
            button.setChecked(index in self._selected)
            button.setText(str(self._selected.index(index) + 1) if index in self._selected else "")

    def selected_slots(self) -> list[int]:
        return list(self._selected)


class GiftProfilesWidget(QGroupBox):
    """Small editor for local gift profiles (name, count, enabled)."""

    def __init__(self, parent=None) -> None:
        super().__init__("赠礼档案", parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 10)
        layout.setSpacing(8)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["角色", "礼物", "赠礼数"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setMinimumHeight(96)
        self.table.setMaximumHeight(150)
        layout.addWidget(self.table)

        row = QHBoxLayout()
        row.addWidget(QLabel("每次"))
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 3)
        self.count_spin.setValue(3)
        row.addWidget(self.count_spin)
        row.addStretch(1)
        self.capture_button = QPushButton("抓取当前角色")
        self.capture_button.setObjectName("start")
        self.capture_button.clicked.connect(self.capture_current)
        row.addWidget(self.capture_button)
        layout.addLayout(row)

        row2 = QHBoxLayout()
        self.toggle_button = QPushButton("启用/停用")
        self.toggle_button.clicked.connect(self.toggle_selected)
        row2.addWidget(self.toggle_button)
        self.delete_button = QPushButton("删除")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self.delete_selected)
        row2.addWidget(self.delete_button)
        layout.addLayout(row2)

        hint = QLabel("抓取前请把游戏切到羁遇赠礼页并选中角色；抓取后点击礼物卡片选择要赠送的礼物。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._name_thread: QThread | None = None
        self._name_worker: GiftNameWorker | None = None
        self._pending_frame = None
        self.refresh()

    def refresh(self) -> None:
        profiles = gift_profiles.load_profiles()
        self.table.setRowCount(len(profiles))
        for row, (profile_id, item) in enumerate(profiles.items()):
            name_item = QTableWidgetItem(item["display_name"])
            name_item.setData(Qt.UserRole, profile_id)
            if not item.get("enabled", True):
                name_item.setForeground(QColor("#6a8d8a"))
            self.table.setItem(row, 0, name_item)
            slots = len(item.get("selected_slots", []))
            self.table.setItem(row, 1, QTableWidgetItem(f"{slots} 件" if slots else "未配置"))
            self.table.setItem(row, 2, QTableWidgetItem(str(item.get("target_count", 3))))

    def _selected_profile(self) -> tuple[str, dict] | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        profile_id = item.data(Qt.UserRole)
        profiles = gift_profiles.load_profiles()
        if profile_id in profiles:
            return profile_id, profiles[profile_id]
        return None

    def capture_current(self) -> None:
        if getattr(self.window(), "worker", None) is not None:
            QMessageBox.information(self, "羁遇赠礼", "任务运行中，请先停止任务再抓取角色")
            return
        game = get_game("nte")
        window = find_game_window(game)
        if window is None:
            QMessageBox.warning(self, "羁遇赠礼", "没有找到异环窗口，请先启动游戏")
            return
        capture, _backend = create_capture(window, screen=game.screen)
        try:
            frame = capture.grab()
        finally:
            capture.close()
        if frame is None:
            QMessageBox.warning(self, "羁遇赠礼", "截图失败")
            return
        height, width = frame.shape[:2]
        crop = frame[
            round(0.148 * height) : round(0.222 * height),
            round(0.524 * width) : round(0.750 * width),
        ]
        self._pending_frame = frame
        if self._name_worker is not None:
            return
        self.capture_button.setEnabled(False)
        self.capture_button.setText("识别中…")
        self._name_thread = QThread(self)
        self._name_worker = GiftNameWorker(crop)
        self._name_worker.moveToThread(self._name_thread)
        self._name_thread.started.connect(self._name_worker.run)
        self._name_worker.finished.connect(self._on_name_read)
        self._name_worker.finished.connect(self._name_thread.quit)
        self._name_thread.finished.connect(self._on_name_thread_finished)
        self._name_thread.finished.connect(self._name_thread.deleteLater)
        self._name_thread.start()

    def _on_name_thread_finished(self) -> None:
        self._name_thread = None
        self._name_worker = None
        self.capture_button.setEnabled(True)
        self.capture_button.setText("抓取当前角色")

    def _on_name_read(self, name: str) -> None:
        name = (name or "").strip()
        if not name:
            dialog = QInputDialog(self)
            dialog.setWindowTitle("角色名称")
            dialog.setLabelText("没有识别到角色名，请手动输入：")
            dialog.setInputMode(QInputDialog.TextInput)
            dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            dialog.setWindowModality(Qt.ApplicationModal)
            dialog.resize(360, 140)
            ok = dialog.exec()
            name = dialog.textValue().strip()
            if not ok or not name:
                return
        frame = self._pending_frame
        if frame is None:
            return
        existing = gift_profiles.find_profile(name)
        previous_slots = existing[1].get("selected_slots", []) if existing else []
        slot_dialog = GiftSlotDialog(frame, name.strip(), previous_slots, self)
        slot_dialog.setWindowModality(Qt.ApplicationModal)
        if slot_dialog.exec() != QDialog.Accepted:
            return
        slots = slot_dialog.selected_slots()
        if not slots:
            QMessageBox.warning(self, "羁遇赠礼", "请至少选择一个礼物")
            return
        profile_id = gift_profiles.add_profile(
            name.strip(),
            self.count_spin.value(),
            frame=frame,
            selected_slots=slots,
        )
        self._pending_frame = None
        self.refresh()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == profile_id:
                self.table.selectRow(row)
                break

    def toggle_selected(self) -> None:
        selected = self._selected_profile()
        if selected is None:
            return
        profile_id, item = selected
        profiles = gift_profiles.load_profiles()
        profiles[profile_id]["enabled"] = not item.get("enabled", True)
        gift_profiles.save_profiles(profiles)
        self.refresh()

    def delete_selected(self) -> None:
        selected = self._selected_profile()
        if selected is None:
            return
        profile_id, item = selected
        if (
            QMessageBox.question(self, "删除档案", f"删除「{item['display_name']}」的赠礼档案？")
            != QMessageBox.Yes
        ):
            return
        gift_profiles.delete_profile(profile_id)
        self.refresh()


class GiftPriorityCard(QFrame):
    """One captured gift slot; clicking cycles its send priority."""

    clicked = Signal(int)

    def __init__(self, slot: int, image, parent=None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.blocked = False
        self.setObjectName("giftCard")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setMinimumSize(128, 132)
        self.setMaximumHeight(142)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 4)
        layout.setSpacing(4)
        self.image = QLabel()
        self.image.setFixedSize(108, 76)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setAttribute(Qt.WA_TransparentForMouseEvents)
        if image is not None and getattr(image, "size", 0):
            rgb = np.ascontiguousarray(image[:, :, ::-1])
            height, width = rgb.shape[:2]
            qimage = QImage(rgb.data, width, height, 3 * width, QImage.Format_RGB888).copy()
            self.image.setPixmap(
                QPixmap.fromImage(qimage).scaled(
                    104, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
        self.caption = QLabel()
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(self.image, 1)
        layout.addWidget(self.caption)
        self.set_priority(None)

    def _apply_style(self, selected: bool, blocked: bool) -> None:
        color = "#b84a5a" if blocked else "#3a97ad" if selected else "#c9e6e3"
        width = 2 if selected or blocked else 1
        self.setStyleSheet(
            "QFrame#giftCard {"
            " background: #ffffff;"
            f" border: {width}px solid {color};"
            " border-radius: 8px; }",
        )

    def set_priority(self, priority: int | None) -> None:
        if self.blocked:
            self.caption.setText("不可赠送")
            self._apply_style(True, True)
            return
        if priority is None:
            self.caption.setText("不赠送")
            self._apply_style(False, False)
        else:
            self.caption.setText(f"优先级 {priority}")
            self._apply_style(True, False)

    def set_blocked(self, blocked: bool) -> None:
        self.blocked = blocked
        self.setCursor(QCursor(Qt.ForbiddenCursor if blocked else Qt.PointingHandCursor))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (
            not self.blocked
            and event.button() == Qt.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self.slot)
        super().mouseReleaseEvent(event)


class GiftEditorWidget(QWidget):
    """Full gift manager: character list, settings and ten priority cards."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        self.current_profile_id = None
        self.gift_cards: list[GiftPriorityCard] = []
        self._name_thread: QThread | None = None
        self._name_worker: GiftNameWorker | None = None
        self._pending_frame = None
        self._pending_profile_id = None
        self._pending_name = ""
        self._task_running = False
        self._gift_templates = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 12)
        left_layout.setSpacing(8)
        heading = QLabel("角色列表")
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        self.capture_button = QPushButton("新增角色")
        self.capture_button.setObjectName("start")
        self.capture_button.clicked.connect(lambda: self._capture(None))
        left_layout.addWidget(self.capture_button)
        self.recapture_button = QPushButton("更新当前角色")
        self.recapture_button.clicked.connect(
            lambda: self._capture(self.current_profile_id)
        )
        left_layout.addWidget(self.recapture_button)
        self.delete_button = QPushButton("删除当前角色")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self._delete_current)
        left_layout.addWidget(self.delete_button)
        self.profile_list = QListWidget()
        self.profile_list.currentItemChanged.connect(self._on_profile_selected)
        left_layout.addWidget(self.profile_list, 1)
        root.addWidget(left)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)
        self.name_card = QFrame()
        self.name_card.setObjectName("panel")
        name_layout = QHBoxLayout(self.name_card)
        name_layout.setContentsMargins(14, 10, 14, 10)
        name_title = QLabel("角色名称")
        name_title.setObjectName("sectionTitle")
        name_layout.addWidget(name_title)
        self.name_preview = QLabel()
        self.name_preview.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.name_preview.setMinimumHeight(72)
        name_layout.addWidget(self.name_preview, 1)
        right.addWidget(self.name_card)

        settings = QGroupBox("设置")
        settings_grid = QGridLayout(settings)
        settings_grid.setHorizontalSpacing(12)
        settings_grid.setVerticalSpacing(8)
        self.enabled_check = QCheckBox("已启用")
        self.enabled_check.toggled.connect(self._save_options)
        settings_grid.addWidget(QLabel("赠礼状态"), 0, 0)
        settings_grid.addWidget(self.enabled_check, 0, 1)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("角色显示名称")
        self.name_edit.editingFinished.connect(self._save_options)
        settings_grid.addWidget(QLabel("名称"), 1, 0)
        settings_grid.addWidget(self.name_edit, 1, 1)
        self.count_combo = QComboBox()
        for count in range(1, 4):
            self.count_combo.addItem(str(count), count)
        self.count_combo.currentIndexChanged.connect(self._save_options)
        settings_grid.addWidget(QLabel("赠送次数"), 2, 0)
        settings_grid.addWidget(self.count_combo, 2, 1)
        right.addWidget(settings)

        gifts_group = QGroupBox("礼物优先级")
        gifts_layout = QVBoxLayout(gifts_group)
        hint = QLabel("点击礼物卡片设定优先级，再次点击取消。")
        hint.setObjectName("hint")
        gifts_layout.addWidget(hint)
        self.gift_grid_widget = QWidget()
        self.gift_grid = QGridLayout(self.gift_grid_widget)
        self.gift_grid.setContentsMargins(0, 0, 0, 0)
        self.gift_grid.setSpacing(10)
        self.gift_grid.setAlignment(Qt.AlignTop)
        gift_scroll = QScrollArea()
        gift_scroll.setWidgetResizable(True)
        gift_scroll.setFrameShape(QFrame.NoFrame)
        gift_scroll.setWidget(self.gift_grid_widget)
        gifts_layout.addWidget(gift_scroll, 1)
        right.addWidget(gifts_group, 1)
        root.addLayout(right, 1)
        self.refresh()

    # ------------------------------------------------------------- lifecycle
    def set_task_running(self, running: bool) -> None:
        self._task_running = running
        self.capture_button.setEnabled(not running)
        self.recapture_button.setEnabled(not running and self.current_profile_id is not None)
        self.delete_button.setEnabled(not running and self.current_profile_id is not None)
        self.name_edit.setEnabled(not running and self.current_profile_id is not None)
        self.enabled_check.setEnabled(not running and self.current_profile_id is not None)
        self.count_combo.setEnabled(not running and self.current_profile_id is not None)

    def refresh(self, selected_id=None) -> None:
        selected_id = selected_id or self.current_profile_id
        profiles = gift_profiles.load_profiles()
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for profile_id, profile in profiles.items():
            item = QListWidgetItem(profile["display_name"])
            item.setData(Qt.UserRole, profile_id)
            self.profile_list.addItem(item)
            if profile_id == selected_id:
                self.profile_list.setCurrentItem(item)
        if self.profile_list.currentItem() is None and self.profile_list.count():
            self.profile_list.setCurrentRow(0)
        self.profile_list.blockSignals(False)
        self._on_profile_selected(self.profile_list.currentItem(), None)

    def _on_profile_selected(self, current, _previous) -> None:
        self.current_profile_id = (
            current.data(Qt.UserRole) if current is not None else None
        )
        self._render_current()

    def _current_profile(self):
        if not self.current_profile_id:
            return None
        return gift_profiles.load_profiles().get(self.current_profile_id)

    def _clear_gift_grid(self) -> None:
        self.gift_cards = []
        while self.gift_grid.count():
            item = self.gift_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _render_current(self) -> None:
        profile = self._current_profile()
        has_profile = profile is not None
        self.recapture_button.setEnabled(has_profile and not self._task_running)
        self.delete_button.setEnabled(has_profile and not self._task_running)
        self.name_card.setVisible(has_profile)
        self.name_edit.setEnabled(has_profile and not self._task_running)
        self.enabled_check.setEnabled(has_profile and not self._task_running)
        self.count_combo.setEnabled(has_profile and not self._task_running)
        self._clear_gift_grid()
        self.name_preview.clear()
        if not has_profile:
            return
        with QSignalBlocker(self.enabled_check), QSignalBlocker(self.count_combo):
            self.enabled_check.setChecked(bool(profile.get("enabled", True)))
            index = self.count_combo.findData(int(profile.get("target_count", 3)))
            self.count_combo.setCurrentIndex(max(0, index))
        if self.name_edit.text() != profile["display_name"]:
            self.name_edit.setText(profile["display_name"])
        current = self.profile_list.currentItem()
        if current is not None:
            current.setText(profile["display_name"])
        frame = gift_profiles.load_frame(profile)
        if frame is None:
            self.name_preview.setText("请点「更新当前角色」重新抓取")
            return
        height, width = frame.shape[:2]
        name_crop = frame[
            round(0.148 * height) : round(0.222 * height),
            round(0.524 * width) : round(0.750 * width),
        ]
        if name_crop.size:
            rgb = np.ascontiguousarray(name_crop[:, :, ::-1])
            qimage = QImage(
                rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1], QImage.Format_RGB888
            ).copy()
            self.name_preview.setPixmap(
                QPixmap.fromImage(qimage).scaled(
                    300, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
        priorities = {
            slot: index + 1 for index, slot in enumerate(profile.get("selected_slots", []))
        }
        blocked = set(profile.get("blocked_slots", []))
        for index in range(gift_profiles.MAX_GIFT_SLOTS):
            card = GiftPriorityCard(index, self._slot_crop(frame, index), self.gift_grid_widget)
            card.set_blocked(index in blocked)
            card.set_priority(priorities.get(index))
            card.clicked.connect(self._toggle_slot)
            self.gift_cards.append(card)
            self.gift_grid.addWidget(
                card, index // gift_profiles.GIFT_COLUMNS, index % gift_profiles.GIFT_COLUMNS
            )

    @staticmethod
    def _slot_crop(frame, index: int):
        if frame is None:
            return None
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gift_profiles.GIFT_FIRST
        first_y -= 0.012
        first_to_y += 0.012
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        row, column = divmod(index, gift_profiles.GIFT_COLUMNS)
        x1 = round((first_x + column * gift_profiles.GIFT_COLUMN_STEP) * width)
        y1 = round((first_y + row * gift_profiles.GIFT_ROW_STEP) * height)
        x2 = round(x1 + box_width * width)
        y2 = round(y1 + box_height * height)
        return frame[max(0, y1) : min(height, y2), max(0, x1) : min(width, x2)]

    def _toggle_slot(self, slot: int) -> None:
        profile = self._current_profile()
        if profile is None or self._task_running:
            return
        if slot in profile.get("blocked_slots", []):
            return
        slots = list(profile.get("selected_slots", []))
        if slot in slots:
            slots.remove(slot)
        else:
            slots.append(slot)
        gift_profiles.update_profile(self.current_profile_id, selected_slots=slots)
        self._render_current()

    def _save_options(self, *_args) -> None:
        if not self.current_profile_id or self._task_running:
            return
        gift_profiles.update_profile(
            self.current_profile_id,
            enabled=self.enabled_check.isChecked(),
            target_count=self.count_combo.currentData(),
            display_name=self.name_edit.text(),
        )
        if self.current_profile_id:
            self.refresh(self.current_profile_id)

    # -------------------------------------------------------------- capture
    def _capture(self, profile_id) -> None:
        if self._name_worker is not None:
            return
        game = get_game("nte")
        window = find_game_window(game)
        if window is None:
            QMessageBox.warning(self, "羁遇赠礼", "没有找到异环窗口，请先启动游戏")
            return
        capture, _backend = create_capture(window, screen=game.screen)
        try:
            frame = capture.grab()
        finally:
            capture.close()
        if frame is None:
            QMessageBox.warning(self, "羁遇赠礼", "截图失败")
            return
        profile = None
        if profile_id:
            profile = gift_profiles.load_profiles().get(profile_id)
        self._pending_frame = frame
        self._pending_profile_id = profile_id
        self._pending_name = profile["display_name"] if profile else ""
        height, width = frame.shape[:2]
        crop = frame[
            round(0.148 * height) : round(0.222 * height),
            round(0.524 * width) : round(0.750 * width),
        ]
        self.capture_button.setEnabled(False)
        self.recapture_button.setEnabled(False)
        self.capture_button.setText("识别中…")
        self._name_thread = QThread(self)
        self._name_worker = GiftNameWorker(crop)
        self._name_worker.moveToThread(self._name_thread)
        self._name_thread.started.connect(self._name_worker.run)
        self._name_worker.finished.connect(self._on_name_read)
        self._name_worker.finished.connect(self._name_thread.quit)
        self._name_thread.finished.connect(self._on_name_thread_finished)
        self._name_thread.finished.connect(self._name_thread.deleteLater)
        self._name_thread.start()

    def _on_name_thread_finished(self) -> None:
        self._name_thread = None
        self._name_worker = None
        self.capture_button.setText("新增角色")
        self.capture_button.setEnabled(not self._task_running)
        self.recapture_button.setEnabled(not self._task_running and self.current_profile_id is not None)

    def _on_name_read(self, name: str) -> None:
        name = (name or "").strip() or self._pending_name
        if not name:
            dialog = QInputDialog(self)
            dialog.setWindowTitle("角色名称")
            dialog.setLabelText("没有识别到角色名，请手动输入：")
            dialog.setInputMode(QInputDialog.TextInput)
            dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            dialog.setWindowModality(Qt.ApplicationModal)
            ok = dialog.exec()
            name = dialog.textValue().strip()
            if not ok or not name:
                self._pending_frame = None
                return
        frame = self._pending_frame
        if frame is None:
            return
        blocked = self._blocked_slots(frame)
        profile_id = self._pending_profile_id
        try:
            if profile_id:
                gift_profiles.recapture_profile(
                    profile_id, frame, display_name=name, blocked_slots=blocked
                )
            else:
                profile_id = gift_profiles.add_profile(
                    name,
                    3,
                    frame=frame,
                    selected_slots=[],
                    blocked_slots=blocked,
                )
        except Exception as error:
            QMessageBox.warning(self, "羁遇赠礼", f"保存失败：{error}")
            return
        finally:
            self._pending_frame = None
            self._pending_profile_id = None
            self._pending_name = ""
        self.refresh(profile_id)

    def _blocked_slots(self, frame) -> list[int]:
        if frame is None or getattr(frame, "size", 0) == 0:
            return []
        if self._gift_templates is None:
            try:
                self._gift_templates = TemplateSet(TEMPLATE_DIR / "nte", screen=(1920, 1080))
            except Exception:
                self._gift_templates = False
        if not self._gift_templates or "unlimit_gift" not in self._gift_templates:
            return []
        template = self._gift_templates.get("unlimit_gift").image
        blocked = []
        for index in range(gift_profiles.MAX_GIFT_SLOTS):
            crop = self._slot_crop(frame, index)
            if crop is None or crop.size == 0:
                continue
            try:
                result = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
                if float(cv2.minMaxLoc(result)[1]) >= 0.8:
                    blocked.append(index)
            except cv2.error:
                continue
        return blocked

    def _delete_current(self) -> None:
        if not self.current_profile_id or self._task_running:
            return
        profile = self._current_profile()
        if profile is None:
            return
        if (
            QMessageBox.question(
                self, "删除角色", f"删除「{profile['display_name']}」的赠礼档案？"
            )
            != QMessageBox.Yes
        ):
            return
        gift_profiles.delete_profile(self.current_profile_id)
        self.current_profile_id = None
        self.refresh()


class NteGiftPanel(QWidget):
    """Gift manager page with its own task controls and log."""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(True)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(True)
        self.foreground_check.setVisible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("羁遇赠礼")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("新增/更新角色后，点击礼物卡片设置优先级；运行时会按截图匹配并核对赠送次数。")
        hint.setObjectName("hint")
        header.addWidget(hint)
        header.addStretch(1)
        self.start_button = QPushButton("开始赠礼")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(40)
        self.start_button.clicked.connect(self._start_run)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.start_button)
        header.addWidget(self.stop_button)
        layout.addLayout(header)
        self.profiles_widget = GiftEditorWidget()
        layout.addWidget(self.profiles_widget, 1)
        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        log_layout.addWidget(self.status_label)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setMaximumHeight(110)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group)

    def _start_run(self) -> None:
        profiles = gift_profiles.load_profiles()
        if not any(
            profile.get("enabled") and profile.get("selected_slots")
            for profile in profiles.values()
        ):
            QMessageBox.warning(
                self, "羁遇赠礼", "请先捕获角色、选择礼物并启用至少一个角色。"
            )
            return
        self.run_requested.emit(self)

    def selected_keys(self) -> list[str]:
        return ["nte_gift"]

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def show_frame(self, frame) -> None:
        return None

    def set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.profiles_widget.set_task_running(running)


NTE_DAILY_STEPS = {
    "nte_daily": "claim",
    "nte_coffee": "coffee",
    "nte_store": "store",
    "nte_cinema": "cinema",
    "nte_anomaly_domain": "domain",
    "nte_pilgrimage": "pilgrimage",
    "nte_hunter": "hunter",
    "nte_gift": "gift",
}

NTE_DAILY_ORDER = (
    "nte_anomaly_domain",
    "nte_pilgrimage",
    "nte_hunter",
    "nte_coffee",
    "nte_daily",
    "nte_cinema",
    "nte_gift",
    "nte_store",
)


NTE_EXTRA_TASKS = ("nte_volleyball", "nte_fishing")


class NteDailyOptions(QWidget):
    """Compact target and post-daily extra task selection."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        settings = load_nte_settings()
        self.target_checks: dict[str, QCheckBox] = {}
        self.extra_checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        targets = QGroupBox("日常目标")
        target_grid = QGridLayout(targets)
        target_grid.setHorizontalSpacing(8)
        target_grid.setVerticalSpacing(4)
        for index, key in enumerate(NTE_DAILY_ORDER):
            if key not in NTE_DAILY_STEPS:
                continue
            spec = get_spec(key)
            check = QCheckBox(spec.name)
            check.setChecked(NTE_DAILY_STEPS[key] in settings.routine_steps)
            check.toggled.connect(self._save)
            self.target_checks[key] = check
            target_grid.addWidget(check, index // 2, index % 2)
        layout.addWidget(targets)

        extras = QGroupBox("日常后附加任务")
        extra_grid = QGridLayout(extras)
        extra_grid.setHorizontalSpacing(8)
        extra_grid.setVerticalSpacing(4)
        for index, key in enumerate(NTE_EXTRA_TASKS):
            spec = get_spec(key)
            check = QCheckBox(spec.name)
            check.setChecked(key in settings.extra_tasks)
            check.toggled.connect(self._save)
            self.extra_checks[key] = check
            extra_grid.addWidget(check, index // 2, index % 2)
        layout.addWidget(extras)

    def target_keys(self) -> list[str]:
        return [
            NTE_DAILY_STEPS[key]
            for key in NTE_DAILY_ORDER
            if key in self.target_checks and self.target_checks[key].isChecked()
        ]

    def extra_keys(self) -> list[str]:
        return [key for key, check in self.extra_checks.items() if check.isChecked()]

    def _save(self, *_args) -> None:
        settings = load_nte_settings()
        settings.routine_steps = self.target_keys()
        settings.extra_tasks = self.extra_keys()
        save_nte_settings(settings)


class NteDailyPanel(TaskBoard):
    """Routine entry plus compact targets and post-daily extras."""

    def __init__(self, parent=None) -> None:
        self.options = NteDailyOptions()
        super().__init__(
            "nte",
            "异环每日任务",
            "勾选日常目标和日常后附加任务，点开始运行。",
            "目标按固定顺序执行，附加任务排在日常之后。",
            show_ocr=False,
            parent=parent,
            spec_filter=lambda spec: spec.key == "nte_routine",
            extra_widget=self.options,
        )

    def selected_keys(self) -> list[str]:
        return ["nte_routine", *self.options.extra_keys()]


class NteSettingsDialog(QDialog):
    """Editable subset of config/nte.json grouped by module."""

    DOMAIN_TABS = (
        ("经验与甲硬币", "exp"),
        ("异能升级材料", "skill"),
        ("弧盘突破材料", "arc"),
        ("空幕", "console"),
    )

    def __init__(self, parent=None, show_daily: bool = True) -> None:
        super().__init__(parent)
        self.show_daily = bool(show_daily)
        self.setWindowTitle("异环参数设置" if show_daily else "钓鱼/排球设置")
        self.setModal(True)
        self.setMinimumWidth(470)
        self.setStyleSheet(
            """
            QDialog { background: #f0faf9; }
            QLabel { color: #1b3635; }
            QGroupBox { color: #1b3635; }
            QGroupBox::title { color: #1b3635; }
            QSpinBox, QDoubleSpinBox, QComboBox {
                background: #ffffff; color: #1b3635;
                border: 1px solid #b4d8d4; border-radius: 6px; padding: 4px 6px;
            }
            QCheckBox { color: #2c5654; }
            QPushButton { color: #23514f; }
            """
        )
        settings = load_nte_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        daily = QGroupBox("每日任务")
        daily_form = QFormLayout(daily)
        self.domain_tab = QComboBox()
        for label, key in self.DOMAIN_TABS:
            self.domain_tab.addItem(label, key)
        index = self.domain_tab.findData(settings.anomaly_domain_type)
        self.domain_tab.setCurrentIndex(max(0, index))
        daily_form.addRow("异象界域类型", self.domain_tab)
        self.domain_exp_target = QComboBox()
        self.domain_exp_target.addItem("角色经验", "char")
        self.domain_exp_target.addItem("弧盘经验", "arc")
        self.domain_exp_target.addItem("甲硬币", "coin")
        self.domain_exp_target.setCurrentIndex(
            max(0, self.domain_exp_target.findData(settings.anomaly_domain_exp_target))
        )
        daily_form.addRow("经验类目标", self.domain_exp_target)
        self.ability_id = QSpinBox()
        self.ability_id.setRange(1, 5)
        self.ability_id.setValue(int(settings.anomaly_domain_ability_id))
        daily_form.addRow("异能材料序号", self.ability_id)
        self.arc_id = QSpinBox()
        self.arc_id.setRange(1, 5)
        self.arc_id.setValue(int(settings.anomaly_domain_arc_id))
        daily_form.addRow("弧盘材料序号", self.arc_id)
        self.console_id = QSpinBox()
        self.console_id.setRange(1, 6)
        self.console_id.setValue(int(settings.anomaly_domain_console_id))
        daily_form.addRow("空幕序号", self.console_id)
        self.domain_rounds = QSpinBox()
        self.domain_rounds.setRange(1, 10)
        self.domain_rounds.setValue(int(settings.anomaly_domain_rounds))
        daily_form.addRow("异象界域次数", self.domain_rounds)
        self.pilgrimage_y = QDoubleSpinBox()
        self.pilgrimage_y.setRange(0.05, 0.95)
        self.pilgrimage_y.setSingleStep(0.01)
        self.pilgrimage_y.setDecimals(2)
        self.pilgrimage_y.setValue(float(settings.pilgrimage_row_y))
        daily_form.addRow("巡礼目标行位置", self.pilgrimage_y)
        self.pilgrimage_targets = QLineEdit(", ".join(settings.pilgrimage_targets))
        self.pilgrimage_targets.setPlaceholderText("按挑战顺序填写目标名，逗号分隔；留空按目标行位置点击")
        daily_form.addRow("巡礼目标清单", self.pilgrimage_targets)
        self.pilgrimage_day = QComboBox()
        self.pilgrimage_day.addItems(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
        self.pilgrimage_day.setCurrentText(settings.pilgrimage_start_day)
        daily_form.addRow("巡礼开始日", self.pilgrimage_day)
        self.pilgrimage_date = QLineEdit(settings.pilgrimage_start_date)
        self.pilgrimage_date.setPlaceholderText("可留空，格式 YYYY-MM-DD")
        daily_form.addRow("巡礼轮换起始日期", self.pilgrimage_date)
        self.hunter_target = QComboBox()
        self.hunter_target.addItems(
            ["音霸魔王", "无首铁驭", "塞润尼缇", "黑之书", "海囚", "围巢鸟", "斑蝶"]
        )
        if self.hunter_target.findText(settings.hunter_target) < 0:
            self.hunter_target.addItem(settings.hunter_target)
        self.hunter_target.setCurrentText(settings.hunter_target)
        daily_form.addRow("追猎目标", self.hunter_target)
        self.hunter_keep = QCheckBox("领奖失败时留在副本")
        self.hunter_keep.setChecked(bool(settings.hunter_keep_dungeon))
        daily_form.addRow("", self.hunter_keep)
        if show_daily:
            layout.addWidget(daily)

        other = QGroupBox("其他任务")
        other_form = QFormLayout(other)
        self.fishing_casts = QSpinBox()
        self.fishing_casts.setRange(0, 999)
        self.fishing_casts.setValue(int(settings.fishing_casts))
        other_form.addRow("钓鱼轮数（0 持续）", self.fishing_casts)
        self.fishing_control = QComboBox()
        self.fishing_control.addItem("长按（平滑，易过冲）", "hold")
        self.fishing_control.addItem("点按（安全，防过冲）", "tap")
        self.fishing_control.setCurrentIndex(
            max(0, self.fishing_control.findData(settings.fishing_control_mode))
        )
        other_form.addRow("控条模式", self.fishing_control)
        self.fishing_tap_multiplier = QDoubleSpinBox()
        self.fishing_tap_multiplier.setRange(0.1, 3.0)
        self.fishing_tap_multiplier.setSingleStep(0.05)
        self.fishing_tap_multiplier.setDecimals(2)
        self.fishing_tap_multiplier.setValue(float(settings.fishing_tap_multiplier))
        other_form.addRow("点按时长倍率", self.fishing_tap_multiplier)
        self.fishing_auto_bait = QCheckBox("抛竿失败时卖鱼并补充默认鱼饵")
        self.fishing_auto_bait.setChecked(bool(settings.fishing_auto_bait))
        other_form.addRow("", self.fishing_auto_bait)
        self.volleyball_mode = QComboBox()
        self.volleyball_mode.addItem("自动周赛", "wc")
        self.volleyball_mode.setCurrentIndex(0)
        other_form.addRow("排球模式", self.volleyball_mode)
        self.volleyball_repeat = QCheckBox("周赛复读接球/传球")
        self.volleyball_repeat.setChecked(bool(settings.volleyball_repeat_pass))
        other_form.addRow("", self.volleyball_repeat)
        self.wc_p1x = QDoubleSpinBox()
        self.wc_p1x.setRange(0.0, 1.0)
        self.wc_p1x.setSingleStep(0.01)
        self.wc_p1x.setDecimals(2)
        self.wc_p1x.setValue(float(settings.volleyball_wc_p1[0]))
        self.wc_p1y = QDoubleSpinBox()
        self.wc_p1y.setRange(0.0, 1.0)
        self.wc_p1y.setSingleStep(0.01)
        self.wc_p1y.setDecimals(2)
        self.wc_p1y.setValue(float(settings.volleyball_wc_p1[1]))
        self.wc_p2x = QDoubleSpinBox()
        self.wc_p2x.setRange(0.0, 1.0)
        self.wc_p2x.setSingleStep(0.01)
        self.wc_p2x.setDecimals(2)
        self.wc_p2x.setValue(float(settings.volleyball_wc_p2[0]))
        self.wc_p2y = QDoubleSpinBox()
        self.wc_p2y.setRange(0.0, 1.0)
        self.wc_p2y.setSingleStep(0.01)
        self.wc_p2y.setDecimals(2)
        self.wc_p2y.setValue(float(settings.volleyball_wc_p2[1]))
        wc_row = QHBoxLayout()
        wc_row.addWidget(QLabel("球员1"))
        wc_row.addWidget(self.wc_p1x)
        wc_row.addWidget(self.wc_p1y)
        wc_row.addSpacing(10)
        wc_row.addWidget(QLabel("球员2"))
        wc_row.addWidget(self.wc_p2x)
        wc_row.addWidget(self.wc_p2y)
        other_form.addRow("周赛球员位置", wc_row)
        wc_hint = QLabel("自动周赛会依次点击球员1、球员2，再点击开始比赛。")
        wc_hint.setObjectName("hint")
        wc_hint.setWordWrap(True)
        other_form.addRow("", wc_hint)
        self.volleyball_minutes = QDoubleSpinBox()
        self.volleyball_minutes.setRange(1, 9999)
        self.volleyball_minutes.setValue(float(settings.volleyball_minutes))
        other_form.addRow("排球时长（分钟）", self.volleyball_minutes)
        layout.addWidget(other)

        hint = QLabel("其余字段仍可在 config/nte.json 中修改。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        confirm = QPushButton("保存")
        confirm.setObjectName("start")
        confirm.clicked.connect(self.accept)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

    def accept(self) -> None:
        settings = load_nte_settings()
        if self.show_daily:
            domain_type = self.domain_tab.currentData()
            settings.anomaly_domain_type = domain_type
            settings.anomaly_domain_tab = domain_type
            settings.anomaly_domain_exp_target = self.domain_exp_target.currentData()
            settings.anomaly_domain_ability_id = self.ability_id.value()
            settings.anomaly_domain_arc_id = self.arc_id.value()
            settings.anomaly_domain_console_id = self.console_id.value()
            settings.anomaly_domain_rounds = self.domain_rounds.value()
            settings.pilgrimage_row_y = self.pilgrimage_y.value()
            settings.pilgrimage_targets = [
                item.strip()
                for item in self.pilgrimage_targets.text().replace("，", ",").split(",")
                if item.strip()
            ]
            settings.pilgrimage_start_day = self.pilgrimage_day.currentText()
            settings.pilgrimage_start_date = self.pilgrimage_date.text().strip()
            settings.hunter_target = self.hunter_target.currentText()
            settings.hunter_keep_dungeon = self.hunter_keep.isChecked()
        settings.fishing_casts = self.fishing_casts.value()
        settings.fishing_control_mode = self.fishing_control.currentData()
        settings.fishing_tap_multiplier = self.fishing_tap_multiplier.value()
        settings.fishing_auto_bait = self.fishing_auto_bait.isChecked()
        settings.volleyball_mode = self.volleyball_mode.currentData()
        settings.volleyball_minutes = self.volleyball_minutes.value()
        settings.volleyball_repeat_pass = self.volleyball_repeat.isChecked()
        settings.volleyball_wc_p1 = (self.wc_p1x.value(), self.wc_p1y.value())
        settings.volleyball_wc_p2 = (self.wc_p2x.value(), self.wc_p2y.value())
        save_nte_settings(settings)
        super().accept()


class NteOtherTaskRow(QFrame):
    """Clickable row in the NTE other-tasks list."""

    activated = Signal(str)
    play_requested = Signal(str)

    def __init__(self, key: str, title: str, subtitle: str, parent=None) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("taskCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 10, 10)
        layout.setSpacing(8)

        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel(title)
        name.setObjectName("sectionTitle")
        text.addWidget(name)
        hint = QLabel(subtitle)
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        text.addWidget(hint)
        self.result_badge = QLabel("")
        self.result_badge.setVisible(False)
        text.addWidget(self.result_badge)
        layout.addLayout(text, 1)

        self.play = QPushButton("▶")
        self.play.setObjectName("play")
        self.play.setFixedSize(30, 30)
        self.play.setToolTip("运行这个任务")
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.clicked.connect(lambda: self.play_requested.emit(self.key))
        layout.addWidget(self.play)
        self.refresh_result()

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def refresh_result(self) -> None:
        entry = latest_task_result(self.key)
        if not entry:
            self.result_badge.setVisible(False)
            return
        outcome = str(entry.get("outcome") or "")
        labels = {"success": "今日成功", "failed": "今日失败", "stopped": "今日已停止"}
        colours = {
            "success": ("#217a5c", "#e2f6ef", "#b7e3d4"),
            "failed": ("#b84a5a", "#fdeef0", "#efc2ca"),
            "stopped": ("#a86b1f", "#fdf3e2", "#ecd3a8"),
        }
        label = labels.get(outcome, "今日已运行")
        fg, bg, border = colours.get(outcome, ("#2b6f78", "#dff4f1", "#a9dad5"))
        self.result_badge.setText(label)
        self.result_badge.setStyleSheet(
            f"color: {fg}; background: {bg}; border: 1px solid {border};"
            " border-radius: 7px; padding: 1px 7px; font-size: 11px;"
        )
        self.result_badge.setToolTip(f"{entry.get('started_at', '')} · {label}")
        self.result_badge.setVisible(True)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.key)
            event.accept()
            return
        super().mousePressEvent(event)


class NteOtherPage(QWidget):
    """Task list plus the selected task's settings, like the original client."""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    game_key = "nte"
    TASKS = (
        ("nte_fishing", "自动钓鱼", "自动传送到钓鱼区、跟随追踪图标到钓点并钓鱼"),
        ("nte_volleyball", "排球之星", "接发球、扣球与自动周赛"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.current_key = self.TASKS[0][0]
        self.last_frame = None
        self._never_exit = QCheckBox(self)
        self._never_exit.setChecked(False)

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(300)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(10)
        heading = QLabel("其他任务")
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel("点击任务查看并调整设置，点右侧 ▶ 直接运行。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)
        self.rows: dict[str, NteOtherTaskRow] = {}
        for key, title, subtitle in self.TASKS:
            row = NteOtherTaskRow(key, title, subtitle)
            row.activated.connect(self.select_task)
            row.play_requested.connect(self._run_task)
            self.rows[key] = row
            left_layout.addWidget(row)
        left_layout.addStretch(1)
        layout.addWidget(left, 0, 0)

        right = QFrame()
        right.setObjectName("panel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(20, 18, 20, 16)
        right_layout.setSpacing(12)
        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.task_title = QLabel("")
        self.task_title.setStyleSheet("font-size: 20px; font-weight: 700; color: #123f43;")
        titles.addWidget(self.task_title)
        self.task_subtitle = QLabel("")
        self.task_subtitle.setObjectName("hint")
        titles.addWidget(self.task_subtitle)
        header.addLayout(titles, 1)
        self.run_button = QPushButton("运行任务")
        self.run_button.setObjectName("start")
        self.run_button.setMinimumHeight(38)
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self))
        header.addWidget(self.run_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.stop_button)
        right_layout.addLayout(header)

        settings_bar = QHBoxLayout()
        settings_title = QLabel("设置")
        settings_title.setObjectName("sectionTitle")
        settings_bar.addWidget(settings_title)
        settings_bar.addStretch(1)
        self.reset_button = QPushButton("重置配置")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self._reset_current)
        settings_bar.addWidget(self.reset_button)
        right_layout.addLayout(settings_bar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_fishing_page())
        self.stack.addWidget(self._build_volleyball_page())
        right_layout.addWidget(self.stack, 1)

        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        right_layout.addWidget(self.status_label)
        layout.addWidget(right, 0, 1)

        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(100)
        self.log_view.setMaximumHeight(140)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group, 1, 0, 1, 2)

        # Hidden controls kept for the shared start() contract.
        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(False)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self.foreground_check.setVisible(False)

        self.select_task(self.current_key)

    # ------------------------------------------------------------ settings
    @staticmethod
    def _setting_row(title: str, hint: str, widget: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("settingRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(14, 9, 14, 9)
        row_layout.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(2)
        label = QLabel(title)
        label.setObjectName("settingTitle")
        text.addWidget(label)
        if hint:
            hint_label = QLabel(hint)
            hint_label.setObjectName("settingHint")
            hint_label.setWordWrap(True)
            text.addWidget(hint_label)
        row_layout.addLayout(text, 1)
        widget.setMinimumWidth(180)
        widget.setMaximumWidth(240)
        row_layout.addWidget(widget, 0, Qt.AlignVCenter)
        return row

    def _build_fishing_page(self) -> QWidget:
        settings = load_nte_settings()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.fishing_casts = QSpinBox()
        self.fishing_casts.setRange(0, 999)
        self.fishing_casts.setValue(int(settings.fishing_casts))
        layout.addWidget(
            self._setting_row("循环次数", "设置为 0 则一直运行", self.fishing_casts)
        )

        self.fishing_control = QComboBox()
        self.fishing_control.addItem("长按", "hold")
        self.fishing_control.addItem("点按", "tap")
        self.fishing_control.setCurrentIndex(
            max(0, self.fishing_control.findData(settings.fishing_control_mode))
        )
        layout.addWidget(
            self._setting_row(
                "控条模式",
                "长按：平滑流畅，易过冲\n点按：安全较慢，防过冲",
                self.fishing_control,
            )
        )

        self.fishing_auto_bait = QCheckBox()
        self.fishing_auto_bait.setChecked(bool(settings.fishing_auto_bait))
        layout.addWidget(
            self._setting_row(
                "自动补饵卖鱼",
                "抛竿失败时，补充默认鱼饵并出售鱼获后重试",
                self.fishing_auto_bait,
            )
        )

        self.fishing_exit = QCheckBox()
        self.fishing_exit.setChecked(bool(settings.fishing_exit_after))
        layout.addWidget(
            self._setting_row("完成后退出", "任务结束后关闭异环游戏", self.fishing_exit)
        )
        layout.addStretch(1)

        self.fishing_casts.valueChanged.connect(self._save)
        self.fishing_control.currentIndexChanged.connect(self._save)
        self.fishing_auto_bait.toggled.connect(self._save)
        self.fishing_exit.toggled.connect(self._save)
        return page

    def _build_volleyball_page(self) -> QWidget:
        settings = load_nte_settings()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.volleyball_mode = QComboBox()
        self.volleyball_mode.addItem("自动周赛", "wc")
        self.volleyball_mode.setCurrentIndex(0)
        if settings.volleyball_mode != "wc":
            # Only the weekly match mode is kept; migrate older configs once.
            settings.volleyball_mode = "wc"
            save_nte_settings(settings)
        layout.addWidget(self._setting_row("模式", "", self.volleyball_mode))
        layout.addStretch(1)
        self.volleyball_mode.currentIndexChanged.connect(self._save)
        return page

    def _save(self, *_args) -> None:
        settings = load_nte_settings()
        settings.fishing_casts = int(self.fishing_casts.value())
        settings.fishing_control_mode = self.fishing_control.currentData()
        settings.fishing_auto_bait = self.fishing_auto_bait.isChecked()
        settings.fishing_exit_after = self.fishing_exit.isChecked()
        settings.volleyball_mode = self.volleyball_mode.currentData()
        save_nte_settings(settings)

    def _reset_current(self) -> None:
        if self.current_key == "nte_fishing":
            defaults = NteSettings()
            self.fishing_casts.setValue(int(defaults.fishing_casts))
            self.fishing_control.setCurrentIndex(
                max(0, self.fishing_control.findData(defaults.fishing_control_mode))
            )
            self.fishing_auto_bait.setChecked(bool(defaults.fishing_auto_bait))
            self.fishing_exit.setChecked(False)
        else:
            defaults = NteSettings()
            self.volleyball_mode.setCurrentIndex(
                max(0, self.volleyball_mode.findData(defaults.volleyball_mode))
            )
        self._save()

    # ------------------------------------------------------------- actions
    def select_task(self, key: str) -> None:
        if key not in self.rows:
            return
        self.current_key = key
        for row_key, row in self.rows.items():
            row.set_selected(row_key == key)
        index = [item[0] for item in self.TASKS].index(key)
        self.stack.setCurrentIndex(index)
        _key, title, subtitle = self.TASKS[index]
        self.task_title.setText(title)
        self.task_subtitle.setText(subtitle)

    def _run_task(self, key: str) -> None:
        self.select_task(key)
        self.run_requested.emit(self)

    def selected_keys(self) -> list[str]:
        return [self.current_key]

    @property
    def exit_after_check(self):
        return self.fishing_exit if self.current_key == "nte_fishing" else self._never_exit

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        if message == "已停止":
            self.status_label.setStyleSheet("color: #b07a22;")
        elif "失败" in message or "错误" in message:
            self.status_label.setStyleSheet("color: #b84a5a;")
        elif message in ("空闲", "已完成", "已停止"):
            self.status_label.setStyleSheet("color: #217a5c;")
        else:
            self.status_label.setStyleSheet("color: #2b7785;")

    def show_frame(self, frame: np.ndarray) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        for row in self.rows.values():
            row.play.setEnabled(not running)

    def refresh_task_statuses(self) -> None:
        for row in self.rows.values():
            row.refresh_result()


class NteDailyPage(QWidget):
    """Routine builder with per-module settings, mirroring the daily board."""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    MODULES = (
        ("nte_anomaly_domain", "异象界域"),
        ("nte_pilgrimage", "异象巡礼"),
        ("nte_hunter", "异象追猎"),
        ("nte_coffee", "一咖舍"),
        ("nte_daily", "每日领取"),
        ("nte_cinema", "影院约会"),
        ("nte_gift", "羁遇赠礼"),
        ("nte_store", "商店购买"),
    )
    EXTRAS = ("nte_volleyball", "nte_fishing")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        settings = load_nte_settings()
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(14)
        layout.setVerticalSpacing(12)
        layout.setColumnStretch(1, 1)
        layout.setRowStretch(0, 1)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(330)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(16, 16, 16, 14)
        left_layout.setSpacing(8)
        heading = QLabel("异环每日任务")
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        hint = QLabel("勾选要执行的日常，点模块查看并修改它的参数。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left_layout.addWidget(hint)

        self.module_list = QListWidget()
        self.module_list.setMinimumHeight(170)
        self.module_list.setMaximumHeight(230)
        for key, name in self.MODULES:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(
                Qt.Checked
                if NTE_DAILY_STEPS.get(key) in settings.routine_steps
                else Qt.Unchecked
            )
            self.module_list.addItem(item)
        self.module_list.currentRowChanged.connect(self._show_module)
        self.module_list.itemChanged.connect(self._save)
        left_layout.addWidget(self.module_list)

        self.config_stack = QStackedWidget()
        for key, _name in self.MODULES:
            self.config_stack.addWidget(self._config_page(key))
        left_layout.addWidget(self.config_stack, 1)

        extras = QGroupBox("日常后附加任务")
        extra_layout = QGridLayout(extras)
        self.extra_checks: dict[str, QCheckBox] = {}
        for index, key in enumerate(self.EXTRAS):
            check = QCheckBox(get_spec(key).name)
            check.setChecked(key in settings.extra_tasks)
            check.toggled.connect(self._save)
            self.extra_checks[key] = check
            extra_layout.addWidget(check, index // 2, index % 2)
        left_layout.addWidget(extras)
        layout.addWidget(left, 0, 0, 2, 1)

        center = QVBoxLayout()
        center.setSpacing(8)
        preview_frame = QFrame()
        preview_frame.setObjectName("previewFrame")
        preview_layout = QVBoxLayout(preview_frame)
        preview_layout.setContentsMargins(8, 8, 8, 8)
        self.preview = QLabel("等待画面…")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(QSize(260, 150))
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        preview_layout.addWidget(self.preview)
        center.addWidget(preview_frame, 1)
        status_row = QHBoxLayout()
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color: #6a9b98;")
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        center.addLayout(status_row)
        layout.addLayout(center, 0, 1)

        right = QVBoxLayout()
        right.setSpacing(12)
        options = QGroupBox("运行设置")
        options_layout = QVBoxLayout(options)
        self.foreground_check = QCheckBox("前台点击（默认后台点击）")
        self.ocr_check = QCheckBox("启用 OCR")
        self.ocr_check.setChecked(True)
        self.ocr_check.setVisible(False)
        options_layout.addWidget(self.foreground_check)
        options_layout.addWidget(self.ocr_check)
        right.addWidget(options)
        controls = QGroupBox("控制")
        controls_layout = QVBoxLayout(controls)
        self.start_button = QPushButton("开始运行")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(44)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(38)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        self.snap_button = QPushButton("截图测试")
        self.snap_button.clicked.connect(lambda: self.snapshot_requested.emit(self))
        controls_layout.addWidget(self.start_button)
        controls_layout.addWidget(self.stop_button)
        controls_layout.addWidget(self.snap_button)
        if not is_admin():
            self.admin_button = QPushButton("以管理员身份重启")
            self.admin_button.clicked.connect(lambda: self.window().relaunch_as_admin())
            controls_layout.addWidget(self.admin_button)
        right.addWidget(controls)
        right.addStretch(1)
        right_widget = QWidget()
        right_widget.setLayout(right)
        right_widget.setFixedWidth(252)
        layout.addWidget(right_widget, 0, 2)

        log_group = QGroupBox("运行日志")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setMinimumHeight(110)
        self.log_view.setMaximumHeight(150)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group, 1, 1, 1, 2)
        self._show_module(0)

    # ------------------------------------------------------------ config UI
    def _hint_page(self, text: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        label = QLabel(text)
        label.setObjectName("hint")
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch(1)
        return page

    @staticmethod
    def _setting_row(title: str, hint: str, widget: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("settingRow")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(12, 9, 12, 9)
        row_layout.setSpacing(12)
        text = QVBoxLayout()
        text.setSpacing(2)
        label = QLabel(title)
        label.setObjectName("settingTitle")
        text.addWidget(label)
        if hint:
            hint_label = QLabel(hint)
            hint_label.setObjectName("settingHint")
            hint_label.setWordWrap(True)
            text.addWidget(hint_label)
        row_layout.addLayout(text, 1)
        widget.setMinimumWidth(220)
        widget.setMaximumWidth(310)
        row_layout.addWidget(widget, 0, Qt.AlignVCenter)
        return row

    def _config_page(self, key: str) -> QWidget:
        settings = load_nte_settings()
        if key == "nte_anomaly_domain":
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            self.domain_type = QComboBox()
            for label, value in (("经验与甲硬币", "exp"), ("异能升级材料", "skill"),
                                 ("弧盘突破材料", "arc"), ("空幕", "console")):
                self.domain_type.addItem(label, value)
            self.domain_type.setCurrentIndex(
                max(0, self.domain_type.findData(settings.anomaly_domain_type))
            )
            layout.addWidget(
                NteDailyPage._setting_row(
                    "任务类型",
                    "本次仅刷所选类型及其目标；成功结束后才按配置更新下次目标。",
                    self.domain_type,
                )
            )

            self.domain_exp = QComboBox()
            self.domain_exp.addItem("角色经验", "char")
            self.domain_exp.addItem("弧盘经验", "arc")
            self.domain_exp.addItem("甲硬币", "coin")
            self.domain_exp.setCurrentIndex(
                max(0, self.domain_exp.findData(settings.anomaly_domain_exp_target))
            )
            self.ability_id = QSpinBox()
            self.ability_id.setRange(1, 5)
            self.ability_id.setValue(int(settings.anomaly_domain_ability_id))
            self.arc_id = QSpinBox()
            self.arc_id.setRange(1, 5)
            self.arc_id.setValue(int(settings.anomaly_domain_arc_id))
            self.console_id = QSpinBox()
            self.console_id.setRange(1, 6)
            self.console_id.setValue(int(settings.anomaly_domain_console_id))

            self.domain_target_stack = QStackedWidget()
            self.domain_target_stack.addWidget(self.domain_exp)
            self.domain_target_stack.addWidget(self.ability_id)
            self.domain_target_stack.addWidget(self.arc_id)
            self.domain_target_stack.addWidget(self.console_id)
            self.domain_target_hint = QLabel()
            self.domain_target_hint.setObjectName("settingHint")
            self.domain_target_hint.setWordWrap(True)
            target_row = QFrame()
            target_row.setObjectName("settingRow")
            target_layout = QHBoxLayout(target_row)
            target_layout.setContentsMargins(12, 9, 12, 9)
            target_layout.setSpacing(12)
            target_text = QVBoxLayout()
            target_text.setSpacing(2)
            target_title = QLabel("具体奖励目标")
            target_title.setObjectName("settingTitle")
            target_text.addWidget(target_title)
            target_text.addWidget(self.domain_target_hint)
            target_layout.addLayout(target_text, 1)
            self.domain_target_stack.setMinimumWidth(220)
            self.domain_target_stack.setMaximumWidth(310)
            target_layout.addWidget(self.domain_target_stack, 0, Qt.AlignVCenter)
            layout.addWidget(target_row)

            self.domain_rounds = QSpinBox()
            self.domain_rounds.setRange(0, 10)
            self.domain_rounds.setValue(int(settings.anomaly_domain_claim_count))
            layout.addWidget(
                NteDailyPage._setting_row(
                    "领取奖励次数", "0 表示按当前体力自动计算", self.domain_rounds
                )
            )
            layout.addStretch(1)
            for widget in (self.domain_type, self.domain_exp):
                widget.currentIndexChanged.connect(self._save)
            for widget in (self.ability_id, self.arc_id, self.console_id, self.domain_rounds):
                widget.valueChanged.connect(self._save)
            self.domain_type.currentIndexChanged.connect(self._update_domain_target)
            self._update_domain_target()
            return page
        if key == "nte_pilgrimage":
            page = QWidget()
            form = QFormLayout(page)
            self.pil_targets = QLineEdit(", ".join(settings.pilgrimage_targets))
            self.pil_targets.setPlaceholderText("按顺序填写目标名，逗号分隔")
            form.addRow("目标清单", self.pil_targets)
            self.pil_day = QComboBox()
            self.pil_day.addItems(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
            self.pil_day.setCurrentText(settings.pilgrimage_start_day)
            form.addRow("每周开始日", self.pil_day)
            self.pil_date = QLineEdit(settings.pilgrimage_start_date)
            self.pil_date.setPlaceholderText("YYYY-MM-DD，可留空")
            form.addRow("轮换起始日期", self.pil_date)
            self.pil_targets.editingFinished.connect(self._save)
            self.pil_date.editingFinished.connect(self._save)
            self.pil_day.currentIndexChanged.connect(self._save)
            return page
        if key == "nte_hunter":
            page = QWidget()
            form = QFormLayout(page)
            self.hunter_target = QComboBox()
            self.hunter_target.addItems(
                ["音霸魔王", "无首铁驭", "塞润尼缇", "黑之书", "海囚", "围巢鸟", "斑蝶"]
            )
            self.hunter_target.setCurrentText(settings.hunter_target)
            form.addRow("追猎目标", self.hunter_target)
            self.hunter_keep = QCheckBox("领奖失败时留在副本")
            self.hunter_keep.setChecked(bool(settings.hunter_keep_dungeon))
            form.addRow("", self.hunter_keep)
            self.hunter_target.currentIndexChanged.connect(self._save)
            self.hunter_keep.toggled.connect(self._save)
            return page
        if key == "nte_gift":
            return self._hint_page("赠礼档案在「羁遇赠礼」页抓取、启用和删除。")
        return self._hint_page("该模块使用默认流程，无需额外参数。")

    def _update_domain_target(self, *_args) -> None:
        if not hasattr(self, "domain_target_stack"):
            return
        key = self.domain_type.currentData()
        index = {"exp": 0, "skill": 1, "arc": 2, "console": 3}.get(key, 0)
        self.domain_target_stack.setCurrentIndex(index)
        hints = {
            "exp": "选择经验与甲硬币任务的具体奖励目标",
            "skill": "选择要刷取的异能升级材料序号",
            "arc": "选择要刷取的弧盘突破材料序号",
            "console": "选择要刷取的空幕序号",
        }
        self.domain_target_hint.setText(hints.get(key, ""))

    def _show_module(self, row: int) -> None:
        if row >= 0:
            self.config_stack.setCurrentIndex(row)

    # ------------------------------------------------------------- settings
    def _save(self, *_args) -> None:
        settings = load_nte_settings()
        steps = []
        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            if item.checkState() == Qt.Checked:
                key = item.data(Qt.UserRole)
                step = NTE_DAILY_STEPS.get(key)
                if step:
                    steps.append(step)
        settings.routine_steps = steps
        settings.extra_tasks = [k for k, c in self.extra_checks.items() if c.isChecked()]
        if hasattr(self, "domain_type"):
            settings.anomaly_domain_type = self.domain_type.currentData()
            settings.anomaly_domain_tab = self.domain_type.currentData()
            settings.anomaly_domain_exp_target = self.domain_exp.currentData()
            settings.anomaly_domain_ability_id = self.ability_id.value()
            settings.anomaly_domain_arc_id = self.arc_id.value()
            settings.anomaly_domain_console_id = self.console_id.value()
            settings.anomaly_domain_claim_count = self.domain_rounds.value()
            settings.anomaly_domain_rounds = self.domain_rounds.value()
        if hasattr(self, "pil_targets"):
            settings.pilgrimage_targets = [
                item.strip()
                for item in self.pil_targets.text().replace("，", ",").split(",")
                if item.strip()
            ]
            settings.pilgrimage_start_day = self.pil_day.currentText()
            settings.pilgrimage_start_date = self.pil_date.text().strip()
        if hasattr(self, "hunter_target"):
            settings.hunter_target = self.hunter_target.currentText()
            settings.hunter_keep_dungeon = self.hunter_keep.isChecked()
        save_nte_settings(settings)

    def selected_keys(self) -> list[str]:
        self._save()
        steps = [
            NTE_DAILY_STEPS[item.data(Qt.UserRole)]
            for row in range(self.module_list.count())
            for item in [self.module_list.item(row)]
            if item.checkState() == Qt.Checked and item.data(Qt.UserRole) in NTE_DAILY_STEPS
        ]
        keys = ["nte_routine"] if steps else []
        keys.extend(k for k, c in self.extra_checks.items() if c.isChecked())
        return keys

    # ------------------------------------------------------------- reporting
    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        if "失败" in message or "错误" in message:
            self.status_dot.setStyleSheet("color: #b84a5a;")
        elif message == "已停止":
            self.status_dot.setStyleSheet("color: #b07a22;")
        elif message in ("空闲", "已完成"):
            self.status_dot.setStyleSheet("color: #217a5c;")
        else:
            self.status_dot.setStyleSheet("color: #3a97ad;")

    def show_frame(self, frame: np.ndarray) -> None:
        rgb = np.ascontiguousarray(frame[:, :, ::-1])
        height, width = rgb.shape[:2]
        image = QImage(rgb.data, width, height, 3 * width, QImage.Format_RGB888).copy()
        pixmap = QPixmap.fromImage(image)
        self.preview.setPixmap(
            pixmap.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.snap_button.setEnabled(not running)


class NteRoutinePage(QWidget):
    """Complete daily flow laid out like the Wuthering Waves daily page."""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    TARGETS = (
        ("nte_anomaly_domain", "异象界域"),
        ("nte_pilgrimage", "异象巡礼"),
        ("nte_hunter", "异象追猎"),
    )
    MODULES = TARGETS
    EXTRAS = (
        ("nte_coffee", "一咖舍"),
        ("nte_gift", "羁遇赠礼"),
        ("nte_daily", "每日领取"),
        ("nte_cinema", "影院约会"),
        ("nte_store", "商店购买"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        settings = load_nte_settings()
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        form_scroll = QScrollArea()
        form_scroll.setWidgetResizable(True)
        form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form = QWidget()
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(0, 0, 6, 0)
        form_layout.setSpacing(12)

        action = QHBoxLayout()
        action.setSpacing(8)
        title = QLabel("完整流程")
        title.setObjectName("sectionTitle")
        action.addWidget(title)
        hint = QLabel("领取、一咖舍、商店、影院、异象三项与赠礼")
        hint.setObjectName("hint")
        action.addWidget(hint)
        action.addStretch(1)
        self.start_button = QPushButton("运行任务")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(40)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        action.addWidget(self.start_button)
        action.addWidget(self.stop_button)
        form_layout.addLayout(action)

        targets = QGroupBox("日常目标（异象）")
        target_grid = QGridLayout(targets)
        target_grid.setHorizontalSpacing(12)
        target_grid.setVerticalSpacing(8)
        self.target_buttons: dict[str, QRadioButton] = {}
        self.target_group = QButtonGroup(self)
        self.target_group.setExclusive(True)
        for index, (key, name) in enumerate(self.TARGETS):
            button = QRadioButton(name)
            button.setChecked(NTE_DAILY_STEPS.get(key) in settings.routine_steps)
            self.target_group.addButton(button)
            self.target_buttons[key] = button
            target_grid.addWidget(button, index // 3, index % 3)
        for key, button in self.target_buttons.items():
            button.toggled.connect(
                lambda checked, k=key: self._on_target_toggled(checked, k)
            )
        target_hint = QLabel("三个异象任务互斥，只运行当前选中的一个。")
        target_hint.setObjectName("hint")
        target_grid.addWidget(target_hint, 1, 0, 1, 3)
        form_layout.addWidget(targets)

        detail = QGroupBox("细分")
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(12, 18, 12, 12)
        detail_layout.setSpacing(8)
        self.detail_title = QLabel("")
        self.detail_title.setObjectName("sectionTitle")
        detail_layout.addWidget(self.detail_title)
        self.config_stack = QStackedWidget()
        from types import SimpleNamespace

        self._cfg = SimpleNamespace()
        self._cfg._save = self._save
        self._cfg._hint_page = lambda text: NteDailyPage._hint_page(self._cfg, text)
        self._cfg._update_domain_target = lambda *_: NteDailyPage._update_domain_target(
            self._cfg
        )
        for key, _name in self.MODULES:
            self.config_stack.addWidget(NteDailyPage._config_page(self._cfg, key))
        detail_layout.addWidget(self.config_stack, 1)
        form_layout.addWidget(detail)

        extras = QGroupBox("每日任务后运行的附加任务")
        extra_layout = QGridLayout(extras)
        extra_layout.setHorizontalSpacing(12)
        extra_layout.setVerticalSpacing(8)
        self.extra_checks: dict[str, QCheckBox] = {}
        for index, (key, name) in enumerate(self.EXTRAS):
            check = QCheckBox(name)
            check.setChecked(key in settings.extra_tasks)
            check.toggled.connect(self._save)
            self.extra_checks[key] = check
            extra_layout.addWidget(check, index // 3, index % 3)
        self.exit_after_check = QCheckBox("完成后退出游戏并关闭启动器")
        self.exit_after_check.setChecked(bool(settings.exit_after_task))
        self.exit_after_check.setToolTip(
            "整个异环任务队列结束后关闭 HTGame.exe 和所有异环启动器进程。"
        )
        self.exit_after_check.toggled.connect(self._save)
        extra_layout.addWidget(self.exit_after_check, 3, 0, 1, 3)
        form_layout.addWidget(extras)
        form_layout.addStretch(1)
        form_scroll.setWidget(form)
        outer.addWidget(form_scroll, 3)

        log_panel = QFrame()
        log_panel.setObjectName("panel")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(14, 14, 14, 14)
        log_layout.setSpacing(8)
        status_row = QHBoxLayout()
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        status_row.addWidget(QLabel("流程日志"))
        log_layout.addLayout(status_row)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        log_layout.addWidget(self.log_view, 1)
        log_panel.setMinimumWidth(420)
        outer.addWidget(log_panel, 2)

        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(True)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox("前台点击")
        self.foreground_check.setVisible(False)
        self._sync_module_to_target()

    def _on_target_toggled(self, checked: bool, key: str) -> None:
        if checked:
            self._show_module_by_key(key)
        self._save()

    def _show_module_by_key(self, key: str) -> None:
        keys = [item[0] for item in self.MODULES]
        if key in keys:
            self._show_module(keys.index(key))

    def _sync_module_to_target(self) -> None:
        for key, button in self.target_buttons.items():
            if button.isChecked():
                self._show_module_by_key(key)
                return
        self._show_module(0)

    def _show_module(self, index: int) -> None:
        if not hasattr(self, "config_stack"):
            return
        index = max(0, min(index, len(self.MODULES) - 1))
        self.config_stack.setCurrentIndex(index)
        if hasattr(self, "detail_title"):
            self.detail_title.setText(self.MODULES[index][1])

    def _save(self, *_args) -> None:
        settings = load_nte_settings()
        selected_step = None
        for key, button in self.target_buttons.items():
            if button.isChecked() and key in NTE_DAILY_STEPS:
                selected_step = NTE_DAILY_STEPS[key]
                break
        settings.routine_steps = [selected_step] if selected_step else []
        settings.extra_tasks = [
            key for key, check in self.extra_checks.items() if check.isChecked()
        ]
        settings.exit_after_task = self.exit_after_check.isChecked()
        cfg = getattr(self, "_cfg", None)
        if cfg is not None and hasattr(cfg, "domain_type"):
            settings.anomaly_domain_type = cfg.domain_type.currentData()
            settings.anomaly_domain_tab = cfg.domain_type.currentData()
            settings.anomaly_domain_exp_target = cfg.domain_exp.currentData()
            settings.anomaly_domain_ability_id = cfg.ability_id.value()
            settings.anomaly_domain_arc_id = cfg.arc_id.value()
            settings.anomaly_domain_console_id = cfg.console_id.value()
            settings.anomaly_domain_claim_count = cfg.domain_rounds.value()
            settings.anomaly_domain_rounds = cfg.domain_rounds.value()
        if cfg is not None and hasattr(cfg, "pil_targets"):
            settings.pilgrimage_targets = [
                item.strip()
                for item in cfg.pil_targets.text().replace("，", ",").split(",")
                if item.strip()
            ]
            settings.pilgrimage_start_day = cfg.pil_day.currentText()
            settings.pilgrimage_start_date = cfg.pil_date.text().strip()
        if cfg is not None and hasattr(cfg, "hunter_target"):
            settings.hunter_target = cfg.hunter_target.currentText()
            settings.hunter_keep_dungeon = cfg.hunter_keep.isChecked()
        save_nte_settings(settings)

    def selected_keys(self) -> list[str]:
        self._save()
        keys = [k for k, c in self.extra_checks.items() if c.isChecked()]
        if any(button.isChecked() for button in self.target_buttons.values()):
            keys.insert(0, "nte_routine")
        return keys

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def show_frame(self, frame: np.ndarray) -> None:
        return None

    def set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)


def _qt_modifier_names(modifiers) -> list[str]:
    parts = []
    if modifiers & Qt.ControlModifier:
        parts.append("Ctrl")
    if modifiers & Qt.AltModifier:
        parts.append("Alt")
    if modifiers & Qt.ShiftModifier:
        parts.append("Shift")
    if modifiers & Qt.MetaModifier:
        parts.append("Win")
    return parts


_QT_KEY_NAMES = {
    Qt.Key_Space: "Space",
    Qt.Key_Tab: "Tab",
    Qt.Key_Escape: "Esc",
    Qt.Key_Insert: "Insert",
    Qt.Key_Delete: "Delete",
    Qt.Key_Home: "Home",
    Qt.Key_End: "End",
    Qt.Key_PageUp: "PageUp",
    Qt.Key_PageDown: "PageDown",
    Qt.Key_Up: "Up",
    Qt.Key_Down: "Down",
    Qt.Key_Left: "Left",
    Qt.Key_Right: "Right",
    Qt.Key_Pause: "Pause",
    Qt.Key_Print: "Print",
    Qt.Key_ScrollLock: "ScrollLock",
    Qt.Key_NumLock: "NumLock",
    Qt.Key_CapsLock: "CapsLock",
    Qt.Key_Backspace: "Backspace",
    Qt.Key_Return: "Enter",
    Qt.Key_Enter: "Enter",
}


def _qt_key_name(key: int) -> str | None:
    if Qt.Key_F1 <= key <= Qt.Key_F24:
        return f"F{key - Qt.Key_F1 + 1}"
    if Qt.Key_A <= key <= Qt.Key_Z:
        return chr(key)
    if Qt.Key_0 <= key <= Qt.Key_9:
        return chr(key)
    return _QT_KEY_NAMES.get(key)


class HotkeyEdit(QLineEdit):
    """Read-only field that records a key combination while focused."""

    recording_started = Signal()
    recording_finished = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumWidth(190)
        self.setPlaceholderText("点击后按下组合键")
        self._hotkey = ""

    def set_hotkey(self, text: str) -> None:
        self._hotkey = text or ""
        self.setText(self._hotkey)

    def hotkey(self) -> str:
        return self._hotkey

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusInEvent(event)
        self.recording_started.emit()
        self.selectAll()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().focusOutEvent(event)
        self.setText(self._hotkey)
        self.recording_finished.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt API
        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            parts = _qt_modifier_names(modifiers)
            if parts:
                self.setText("+".join(parts) + "+…")
            return
        token = _qt_key_name(key)
        if token is None:
            return
        parts = [*_qt_modifier_names(modifiers), token]
        self._hotkey = "+".join(parts)
        self.setText(self._hotkey)
        self.selectAll()
        event.accept()


class SettingsPage(QWidget):
    """Global settings, diagnostics and config backup."""

    apply_requested = Signal(object)
    recording_changed = Signal(bool)
    diagnostics_requested = Signal()
    copy_diagnostics_requested = Signal()
    export_diagnostics_requested = Signal()
    backup_config_requested = Signal()
    restore_config_requested = Signal()

    def __init__(
        self,
        settings: HotkeySettings,
        app_settings: AppSettings | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        app_settings = app_settings or AppSettings()
        self.setObjectName("settingsPage")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        panel = QFrame()
        panel.setObjectName("panel")
        panel.setMaximumWidth(820)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(12)

        title = QLabel("全局快捷键")
        title.setObjectName("sectionTitle")
        panel_layout.addWidget(title)
        hint = QLabel(
            "快捷键在 GardenPilot 运行期间生效，游戏全屏或窗口未激活时也能使用。"
            "设置保存在 config/hotkeys.json。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        panel_layout.addWidget(hint)

        self.enabled_check = QCheckBox("启用全局快捷键")
        self.enabled_check.setChecked(bool(settings.enabled))
        panel_layout.addWidget(self.enabled_check)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)

        self.toggle_edit = HotkeyEdit()
        self.toggle_edit.set_hotkey(settings.toggle)
        form.addWidget(QLabel("启动 / 停止"), 0, 0)
        form.addLayout(self._binding_row(self.toggle_edit), 0, 1)
        toggle_hint = QLabel("空闲时启动当前页面的任务；有脚本运行时停止全部任务。")
        toggle_hint.setObjectName("hint")
        toggle_hint.setWordWrap(True)
        form.addWidget(toggle_hint, 1, 1)

        self.stop_edit = HotkeyEdit()
        self.stop_edit.set_hotkey(settings.stop)
        form.addWidget(QLabel("仅停止"), 2, 0)
        form.addLayout(self._binding_row(self.stop_edit), 2, 1)
        stop_hint = QLabel("只停止正在运行的脚本，不会启动任务，适合作为紧急停止键。")
        stop_hint.setObjectName("hint")
        stop_hint.setWordWrap(True)
        form.addWidget(stop_hint, 3, 1)
        panel_layout.addLayout(form)

        self.status_label = QLabel("尚未应用")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        panel_layout.addWidget(self.status_label)

        buttons = QHBoxLayout()
        self.apply_button = QPushButton("保存并应用")
        self.apply_button.setObjectName("start")
        self.apply_button.clicked.connect(self._apply)
        self.reset_button = QPushButton("恢复默认")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self._reset)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.reset_button)
        buttons.addStretch(1)
        panel_layout.addLayout(buttons)

        note = QLabel(
            "提示：点击快捷键输入框后直接按下组合键。若提示快捷键被占用，"
            "请换一组组合键再点「保存并应用」。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        panel_layout.addWidget(note)

        background = QGroupBox("后台与启动")
        background_layout = QGridLayout(background)
        background_layout.setHorizontalSpacing(12)
        background_layout.setVerticalSpacing(8)
        background_layout.addWidget(QLabel("关闭窗口时"), 0, 0)
        self.close_action_combo = QComboBox()
        for label, value in (
            ("每次询问（退出或缩小到托盘）", "ask"),
            ("缩小到托盘继续运行", "tray"),
            ("直接退出 GardenPilot", "exit"),
        ):
            self.close_action_combo.addItem(label, value)
        close_index = self.close_action_combo.findData(app_settings.close_action)
        self.close_action_combo.setCurrentIndex(max(0, close_index))
        background_layout.addWidget(self.close_action_combo, 0, 1)
        self.autostart_check = QCheckBox("开机自动启动 GardenPilot（后台托盘）")
        self.autostart_check.setChecked(bool(app_settings.autostart_enabled))
        background_layout.addWidget(self.autostart_check, 1, 0, 1, 2)
        self.background_schedule_check = QCheckBox("应用运行时按计划任务时间自动执行（含托盘后台）")
        self.background_schedule_check.setChecked(bool(app_settings.background_schedule))
        background_layout.addWidget(self.background_schedule_check, 2, 0, 1, 2)
        background_layout.addWidget(QLabel("错过计划后补跑"), 3, 0)
        self.catch_up_spin = QSpinBox()
        self.catch_up_spin.setRange(0, 60)
        self.catch_up_spin.setValue(max(0, int(app_settings.catch_up_minutes)))
        self.catch_up_spin.setSuffix(" 分钟")
        background_layout.addWidget(self.catch_up_spin, 3, 1)
        background_layout.addWidget(QLabel("每日刷新时间"), 4, 0)
        self.reset_hour_spin = QSpinBox()
        self.reset_hour_spin.setRange(0, 23)
        self.reset_hour_spin.setValue(max(0, min(23, int(app_settings.daily_reset_hour))))
        self.reset_hour_spin.setSuffix(":00")
        background_layout.addWidget(self.reset_hour_spin, 4, 1)
        background_layout.setColumnStretch(1, 1)
        background_hint = QLabel(
            "开机自启会写入 Windows 任务计划程序的 GardenPilot 文件夹；"
            "启动计划默认由 GardenPilot 在窗口或托盘后台时自行触发。"
        )
        background_hint.setObjectName("hint")
        background_hint.setWordWrap(True)
        background_layout.addWidget(background_hint, 5, 0, 1, 2)
        panel_layout.addWidget(background)

        self.notify_check = QCheckBox("任务结束后显示托盘通知")
        self.notify_check.setChecked(bool(app_settings.notify_on_finish))
        background_layout.addWidget(self.notify_check, 6, 0, 1, 2)

        diagnostics = QGroupBox("运行环境")
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(12, 14, 12, 10)
        diagnostics_layout.setSpacing(8)
        diagnostics_hint = QLabel(
            "检查管理员权限、游戏窗口、WGC/PrintWindow 截图、OCR、模板、快捷键、启动计划、"
            "磁盘空间和日志目录。诊断只读，不会启动游戏或任务。"
        )
        diagnostics_hint.setObjectName("hint")
        diagnostics_hint.setWordWrap(True)
        diagnostics_layout.addWidget(diagnostics_hint)
        diagnostics_buttons = QHBoxLayout()
        self.diagnose_button = QPushButton("检查环境")
        self.diagnose_button.setObjectName("start")
        self.diagnose_button.clicked.connect(lambda: self.diagnostics_requested.emit())
        diagnostics_buttons.addWidget(self.diagnose_button)
        copy_diagnostics = QPushButton("复制诊断")
        copy_diagnostics.setObjectName("ghost")
        copy_diagnostics.clicked.connect(lambda: self.copy_diagnostics_requested.emit())
        diagnostics_buttons.addWidget(copy_diagnostics)
        export_diagnostics = QPushButton("导出诊断")
        export_diagnostics.setObjectName("ghost")
        export_diagnostics.clicked.connect(lambda: self.export_diagnostics_requested.emit())
        diagnostics_buttons.addWidget(export_diagnostics)
        diagnostics_buttons.addStretch(1)
        diagnostics_layout.addLayout(diagnostics_buttons)
        self.diagnostics_view = QPlainTextEdit()
        self.diagnostics_view.setObjectName("log")
        self.diagnostics_view.setReadOnly(True)
        self.diagnostics_view.setMinimumHeight(180)
        self.diagnostics_view.setPlaceholderText(
            "点击「检查环境」后，这里会列出通过项、警告项和错误项。"
        )
        diagnostics_layout.addWidget(self.diagnostics_view)
        panel_layout.addWidget(diagnostics)

        backup = QGroupBox("配置备份")
        backup_layout = QHBoxLayout(backup)
        backup_layout.setContentsMargins(12, 14, 12, 10)
        backup_layout.setSpacing(8)
        backup_hint = QLabel(
            "备份 config 目录里的每日、异环、快捷键、后台设置和启动计划。"
            "恢复前会自动生成一份当前配置备份。"
        )
        backup_hint.setObjectName("hint")
        backup_hint.setWordWrap(True)
        backup_layout.addWidget(backup_hint, 1)
        backup_button = QPushButton("备份配置")
        backup_button.clicked.connect(lambda: self.backup_config_requested.emit())
        backup_layout.addWidget(backup_button)
        restore_button = QPushButton("恢复配置")
        restore_button.setObjectName("ghost")
        restore_button.clicked.connect(lambda: self.restore_config_requested.emit())
        backup_layout.addWidget(restore_button)
        panel_layout.addWidget(backup)

        behavior = QGroupBox("快捷键会做什么")
        behavior_grid = QGridLayout(behavior)
        behavior_grid.setHorizontalSpacing(14)
        behavior_grid.setVerticalSpacing(6)
        behavior_rows = (
            ("鸣潮 · 每日任务", "启动登录、刷取、领奖的完整流程"),
            ("鸣潮 · 其他任务", "运行「其他任务」中勾选的项目"),
            ("异环", "按当前分段运行每日任务、羁遇赠礼或其他任务"),
            ("运行中", "再次切换或按「仅停止」会停止全部脚本"),
        )
        for row, (label, text) in enumerate(behavior_rows):
            name = QLabel(label)
            name.setObjectName("sectionTitle")
            behavior_grid.addWidget(name, row, 0)
            detail = QLabel(text)
            detail.setObjectName("hint")
            detail.setWordWrap(True)
            behavior_grid.addWidget(detail, row, 1)
        behavior_grid.setColumnStretch(1, 1)
        panel_layout.addWidget(behavior)

        scope = QLabel("在「设置」或「计划任务」页按快捷键时，会运行最近打开的鸣潮 / 异环页面。")
        scope.setObjectName("hint")
        scope.setWordWrap(True)
        panel_layout.addWidget(scope)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(panel)
        outer.addWidget(scroll, 1)

        for edit in (self.toggle_edit, self.stop_edit):
            edit.recording_started.connect(lambda: self.recording_changed.emit(True))
            edit.recording_finished.connect(lambda: self.recording_changed.emit(False))

    @staticmethod
    def _binding_row(edit: HotkeyEdit) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(edit, 1)
        clear = QPushButton("清除")
        clear.setObjectName("ghost")
        clear.clicked.connect(lambda: edit.set_hotkey(""))
        row.addWidget(clear)
        return row

    def values(self) -> dict:
        return {
            "enabled": self.enabled_check.isChecked(),
            "toggle": self.toggle_edit.hotkey(),
            "stop": self.stop_edit.hotkey(),
            "close_action": self.close_action_combo.currentData(),
            "autostart_enabled": self.autostart_check.isChecked(),
            "background_schedule": self.background_schedule_check.isChecked(),
            "catch_up_minutes": self.catch_up_spin.value(),
            "notify_on_finish": self.notify_check.isChecked(),
            "daily_reset_hour": self.reset_hour_spin.value(),
        }

    def diagnostics_text(self) -> str:
        return self.diagnostics_view.toPlainText()

    def set_diagnostics(self, text: str) -> None:
        self.diagnostics_view.setPlainText(text)

    def set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        self.status_label.setStyleSheet("color: #b03e52;" if error else "color: #6a8d8a;")

    def _apply(self) -> None:
        self.apply_requested.emit(self.values())

    def _reset(self) -> None:
        defaults = HotkeySettings()
        self.enabled_check.setChecked(defaults.enabled)
        self.toggle_edit.set_hotkey(defaults.toggle)
        self.stop_edit.set_hotkey(defaults.stop)
        self.apply_requested.emit(self.values())


class LogsPage(QWidget):
    """Central live log with source, level, search and export."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: list[dict] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("来源"))
        self.source_combo = QComboBox()
        for label, value in (
            ("全部", ""),
            ("计划任务", "计划任务"),
            ("鸣潮每日", "鸣潮每日"),
            ("鸣潮", "鸣潮"),
            ("异环", "异环"),
            ("任务", "任务"),
            ("其他", "其他"),
        ):
            self.source_combo.addItem(label, value)
        self.source_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.source_combo)
        bar.addWidget(QLabel("级别"))
        self.level_combo = QComboBox()
        for label, value in (
            ("全部", ""),
            ("信息", "info"),
            ("警告", "warn"),
            ("错误", "error"),
        ):
            self.level_combo.addItem(label, value)
        self.level_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.level_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索日志关键词…")
        self.search_edit.textChanged.connect(self._rebuild)
        bar.addWidget(self.search_edit, 1)
        self.auto_scroll_check = QCheckBox("自动滚动")
        self.auto_scroll_check.setChecked(True)
        bar.addWidget(self.auto_scroll_check)
        clear = QPushButton("清空")
        clear.setObjectName("ghost")
        clear.clicked.connect(self.clear_logs)
        bar.addWidget(clear)
        export = QPushButton("导出日志")
        export.clicked.connect(self.export_logs)
        bar.addWidget(export)
        layout.addLayout(bar)

        self.view = QPlainTextEdit()
        self.view.setObjectName("log")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(4000)
        layout.addWidget(self.view, 1)
        hint = QLabel(
            "集中显示任务、计划、环境自检和后台调度日志。"
            "导出会打包 logs 下的日志文件和报告正文，不包含报告截图。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def append(self, source: str, message: str) -> None:
        text = str(message or "")
        if not text:
            return
        if any(word in text for word in ("错误", "失败", "Traceback", "Exception", "ERROR", "FATAL")):
            level = "error"
        elif any(word in text for word in ("警告", "WARNING", "WARN")):
            level = "warn"
        else:
            level = "info"
        entry = {
            "time": time.strftime("%H:%M:%S"),
            "source": str(source or "其他"),
            "level": level,
            "message": text,
        }
        self.entries.append(entry)
        if len(self.entries) > 4000:
            del self.entries[: len(self.entries) - 4000]
        if self._visible(entry):
            self.view.appendPlainText(self._line(entry))
            if self.auto_scroll_check.isChecked():
                self.view.verticalScrollBar().setValue(
                    self.view.verticalScrollBar().maximum()
                )

    @staticmethod
    def _line(entry: dict) -> str:
        return f"{entry['time']} [{entry['source']}] {entry['message']}"

    def _visible(self, entry: dict) -> bool:
        source = self.source_combo.currentData()
        level = self.level_combo.currentData()
        query = self.search_edit.text().strip().lower()
        if source and entry["source"] != source:
            return False
        if level and entry["level"] != level:
            return False
        if query and query not in entry["message"].lower():
            return False
        return True

    def _rebuild(self, *_args) -> None:
        self.view.setPlainText(
            chr(10).join(
                self._line(entry) for entry in self.entries if self._visible(entry)
            )
        )
        if self.auto_scroll_check.isChecked():
            self.view.verticalScrollBar().setValue(
                self.view.verticalScrollBar().maximum()
            )

    def clear_logs(self) -> None:
        self.entries.clear()
        self.view.clear()

    def export_logs(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        target = LOG_DIR / f"gardenpilot-logs-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in LOG_DIR.glob("*.log"):
                    try:
                        archive.write(path, path.name)
                    except OSError:
                        continue
                reports = LOG_DIR / "reports"
                if reports.is_dir():
                    for path in reports.rglob("report.html"):
                        try:
                            archive.write(path, str(path.relative_to(LOG_DIR)))
                        except OSError:
                            continue
                    for path in reports.rglob("run.log"):
                        try:
                            archive.write(path, str(path.relative_to(LOG_DIR)))
                        except OSError:
                            continue
                archive.writestr("gardenpilot-live-log.txt", self.view.toPlainText())
        except OSError as exc:
            QMessageBox.warning(self, "GardenPilot", f"导出日志失败：{exc}")
            return
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except OSError:
            pass


class ModuleChip(QFrame):
    """A small task card attached to one start time."""

    remove_requested = Signal(str)

    def __init__(
        self, index: int, key: str, label: str, description: str = "", parent=None
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.setObjectName("moduleCard")
        self.setFixedHeight(42)
        self.setCursor(Qt.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 7, 4)
        layout.setSpacing(8)
        number = QLabel(f"{index + 1:02d}")
        number.setObjectName("moduleIndex")
        name = QLabel(label)
        name.setObjectName("moduleName")
        layout.addWidget(number)
        layout.addWidget(name, 1)
        self.remove_button = QPushButton("×")
        self.remove_button.setObjectName("moduleRemove")
        self.remove_button.setFixedSize(18, 18)
        self.remove_button.setCursor(Qt.PointingHandCursor)
        self.remove_button.setVisible(False)
        self.remove_button.setToolTip("从启动时间中移除")
        self.remove_button.clicked.connect(
            lambda: self.remove_requested.emit(self.key)
        )
        layout.addWidget(self.remove_button, 0, Qt.AlignTop)
        self.setToolTip(description)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.remove_button.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.remove_button.setVisible(False)
        super().leaveEvent(event)


class ScheduleCard(QFrame):
    """One local one-stop plan rendered as a project card."""

    run_requested = Signal(object)
    edit_requested = Signal(object)
    toggle_requested = Signal(object)
    delete_requested = Signal(object)
    report_requested = Signal(object)
    module_add_requested = Signal(object, str)
    module_remove_requested = Signal(object, str)
    selected = Signal(object)

    def __init__(
        self,
        row: Plan,
        today_entry=None,
        running: bool = False,
        done_today: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.row = row
        self.setObjectName("scheduleCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 11, 14, 10)
        layout.setSpacing(5)

        self.setToolTip(f"{row.name}\n{row.sequence_text}")
        header = QHBoxLayout()
        header.setSpacing(8)
        time_caption = QLabel("启动时间")
        time_caption.setObjectName("scheduleMeta")
        header.addWidget(time_caption)
        time_label = QLabel(row.time_text)
        time_label.setObjectName("scheduleTime")
        header.addWidget(time_label)
        repeat = QLabel(row.repeat_text)
        repeat.setObjectName("badge")
        header.addWidget(repeat)

        status = QLabel()
        status.setObjectName("badge")
        if running:
            text, fg, bg, border = "运行中", "#1f6b74", "#dff4f1", "#a9dad5"
        elif not row.enabled:
            text, fg, bg, border = "已停用", "#6a8d8a", "#f2f9f8", "#dcebe9"
        else:
            text, fg, bg, border = "已启用", "#217a5c", "#e2f6ef", "#b7e3d4"
        status.setText(text)
        status.setStyleSheet(
            f"color: {fg}; background: {bg}; border: 1px solid {border};"
            " border-radius: 7px; padding: 1px 8px; font-size: 11px;"
        )
        header.addWidget(status)

        if today_entry:
            outcome = str(today_entry.get("outcome") or "")
            meta = {
                "success": ("今日成功", "#217a5c", "#e2f6ef", "#b7e3d4"),
                "failed": ("今日失败", "#b84a5a", "#fdeef0", "#efc2ca"),
                "stopped": ("今日已停止", "#a86b1f", "#fdf3e2", "#ecd3a8"),
            }
            label, fg, bg, border = meta.get(
                outcome, ("今日已运行", "#2b6f78", "#dff4f1", "#a9dad5")
            )
            today = QLabel(label)
            today.setStyleSheet(
                f"color: {fg}; background: {bg}; border: 1px solid {border};"
                " border-radius: 7px; padding: 1px 8px; font-size: 11px;"
            )
            header.addWidget(today)
        elif done_today:
            done = QLabel("今日已完成")
            done.setStyleSheet(
                "color: #217a5c; background: #e2f6ef; border: 1px solid #b7e3d4;"
                " border-radius: 7px; padding: 1px 8px; font-size: 11px;"
            )
            header.addWidget(done)

        if row.wait_previous:
            wait = QLabel("等待上一项")
            wait.setObjectName("hint")
            header.addWidget(wait)
        header.addStretch(1)
        toggle = QPushButton("停用" if row.enabled else "启用")
        toggle.setObjectName("ghost")
        toggle.setFixedHeight(26)
        toggle.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        toggle.clicked.connect(lambda: self.toggle_requested.emit(self.row))
        header.addWidget(toggle)
        layout.addLayout(header)

        modules_row = QHBoxLayout()
        modules_row.setSpacing(8)
        module_labels = {key: label for key, label, _desc in SCHEDULE_MODULES}
        module_descriptions = {key: desc for key, _label, desc in SCHEDULE_MODULES}
        for index, key in enumerate(row.task_keys):
            chip = ModuleChip(
                index,
                key,
                module_labels.get(key, schedule_plan_name([key]) or key),
                module_descriptions.get(key, ""),
            )
            chip.remove_requested.connect(
                lambda module_key, plan=self.row: self.module_remove_requested.emit(
                    plan, module_key
                )
            )
            modules_row.addWidget(chip)
        if not row.task_keys:
            empty = QLabel("还没有任务卡片，点「编辑」添加")
            empty.setObjectName("hint")
            modules_row.addWidget(empty)
        add_module = QPushButton("+ 添加任务")
        add_module.setObjectName("ghost")
        add_module.setFixedHeight(42)
        add_module.setStyleSheet("QPushButton { padding: 4px 12px; font-size: 12px; }")
        add_module.clicked.connect(lambda: self._show_add_menu(add_module))
        modules_row.addWidget(add_module)
        modules_row.addStretch(1)
        layout.addLayout(modules_row)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        order_hint = QLabel("按卡片顺序执行")
        order_hint.setObjectName("hint")
        footer.addWidget(order_hint)
        next_run = QLabel(f"下次运行 {row.next_run_text()}")
        next_run.setObjectName("hint")
        footer.addWidget(next_run)
        if row.timeout_hours:
            timeout = QLabel(f"超时 {row.timeout_hours} 小时")
            timeout.setObjectName("hint")
            footer.addWidget(timeout)
        footer.addStretch(1)
        if today_entry and today_entry.get("report_path"):
            report = QPushButton("查看报告")
            report.setObjectName("ghost")
            report.setFixedHeight(26)
            report.setStyleSheet("QPushButton { padding: 2px 10px; font-size: 12px; }")
            report.clicked.connect(lambda: self.report_requested.emit(self.row))
            footer.addWidget(report)
        edit = QPushButton("编辑")
        edit.setObjectName("ghost")
        edit.setFixedHeight(26)
        edit.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        edit.clicked.connect(lambda: self.edit_requested.emit(self.row))
        footer.addWidget(edit)
        run = QPushButton("立即运行")
        run.setFixedHeight(26)
        run.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        run.clicked.connect(lambda: self.run_requested.emit(self.row))
        footer.addWidget(run)
        delete = QPushButton("删除")
        delete.setObjectName("danger")
        delete.setFixedHeight(26)
        delete.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        delete.clicked.connect(lambda: self.delete_requested.emit(self.row))
        footer.addWidget(delete)
        layout.addLayout(footer)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def _show_add_menu(self, anchor: QPushButton) -> None:
        menu = QMenu(self)
        existing = set(self.row.task_keys)
        options = [
            (key, label, description)
            for key, label, description in schedule_modules_for(self.row.repeat)
            if key not in existing
        ]
        if not options:
            action = menu.addAction("已添加全部任务")
            action.setEnabled(False)
        else:
            for key, label, description in options:
                action = menu.addAction(label)
                action.setToolTip(description)
                action.triggered.connect(
                    lambda _checked=False, module_key=key: self.module_add_requested.emit(
                        self.row, module_key
                    )
                )
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.row)
        super().mousePressEvent(event)


class ReportsPage(QWidget):
    """Run history grouped by day, with screenshots and HTML reports."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        self.summary = QLabel("正在读取运行记录…")
        self.summary.setObjectName("hint")
        bar.addWidget(self.summary, 1)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        bar.addWidget(refresh)
        open_folder = QPushButton("打开报告目录")
        open_folder.setObjectName("ghost")
        open_folder.clicked.connect(self._open_folder)
        bar.addWidget(open_folder)
        open_selected = QPushButton("打开选中报告")
        open_selected.setObjectName("ghost")
        open_selected.clicked.connect(self._open_selected)
        bar.addWidget(open_selected)
        export = QPushButton("导出报告")
        export.setObjectName("ghost")
        export.clicked.connect(self._export_reports)
        bar.addWidget(export)
        cleanup = QPushButton("清理旧报告")
        cleanup.setObjectName("ghost")
        cleanup.clicked.connect(self._cleanup_reports)
        bar.addWidget(cleanup)
        layout.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["时间", "任务", "结果", "问题", "时长", "报告"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.tree, 1)

        hint = QLabel(
            "保留最近 7 天的运行记录。每条记录包含定时截图、卡住判断、错误摘要和日志末尾；"
            "双击条目即可打开 HTML 报告。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.refresh()

    def refresh(self) -> None:
        try:
            prune_reports()
        except Exception:
            pass
        entries = []
        for entry in load_history():
            path = str(entry.get("report_path") or "")
            if path and Path(path).is_file():
                entries.append(entry)
        entries.sort(key=lambda item: str(item.get("started_at", "")), reverse=True)

        self.tree.clear()
        success = sum(1 for entry in entries if entry.get("outcome") == "success")
        failed = sum(1 for entry in entries if entry.get("outcome") == "failed")
        stopped = sum(1 for entry in entries if entry.get("outcome") == "stopped")
        if entries:
            total_seconds = 0
            for entry in entries:
                try:
                    begin = datetime.fromisoformat(str(entry.get("started_at", "")))
                    end = datetime.fromisoformat(str(entry.get("ended_at", "")))
                    total_seconds += max(0, int((end - begin).total_seconds()))
                except (TypeError, ValueError):
                    pass
            rate = success * 100 // max(1, len(entries))
            hours, remainder = divmod(total_seconds, 3600)
            minutes = remainder // 60
            self.summary.setText(
                f"最近 7 天 {len(entries)} 次 · 成功 {success} / 失败 {failed} / 已停止 {stopped}"
                f" · 成功率 {rate}% · 总耗时 {hours} 小时 {minutes} 分"
            )
        else:
            self.summary.setText("最近 7 天还没有运行记录")

        grouped: dict[str, list[dict]] = {}
        for entry in entries:
            day = str(entry.get("started_at", ""))[:10]
            grouped.setdefault(day, []).append(entry)

        outcome_meta = {
            "success": ("成功", QColor("#217a5c")),
            "failed": ("失败", QColor("#b84a5a")),
            "stopped": ("已停止", QColor("#a86b1f")),
        }
        weekdays = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
        today = datetime.now().date()

        if not grouped:
            empty = QTreeWidgetItem(["还没有运行记录"])
            empty.setFirstColumnSpanned(True)
            empty.setFlags(Qt.ItemIsEnabled)
            empty.setForeground(0, QColor("#6a8d8a"))
            self.tree.addTopLevelItem(empty)
            return

        for day, day_entries in grouped.items():
            try:
                date_value = datetime.strptime(day, "%Y-%m-%d").date()
                delta = (today - date_value).days
                if delta == 0:
                    day_label = f"{day} 今天"
                elif delta == 1:
                    day_label = f"{day} 昨天"
                else:
                    day_label = f"{day} {weekdays[date_value.weekday()]}"
            except ValueError:
                day_label = day
            day_success = sum(1 for item in day_entries if item.get("outcome") == "success")
            day_failed = sum(1 for item in day_entries if item.get("outcome") == "failed")
            day_stopped = sum(1 for item in day_entries if item.get("outcome") == "stopped")
            day_item = QTreeWidgetItem(
                [f"{day_label}    {len(day_entries)} 次 · {day_success} 成功 · "
                 f"{day_failed} 失败 · {day_stopped} 已停止"]
            )
            day_item.setFirstColumnSpanned(True)
            day_item.setFlags(Qt.ItemIsEnabled)
            font = day_item.font(0)
            font.setBold(True)
            day_item.setFont(0, font)
            self.tree.addTopLevelItem(day_item)
            day_item.setExpanded(True)

            for entry in day_entries:
                started = str(entry.get("started_at", ""))
                clock = started[11:16] if len(started) >= 16 else started
                outcome = str(entry.get("outcome") or "")
                label, colour = outcome_meta.get(outcome, ("已运行", QColor("#2b6f78")))
                issues = len(entry.get("issues") or [])
                duration = ""
                try:
                    begin = datetime.fromisoformat(started)
                    end = datetime.fromisoformat(str(entry.get("ended_at", "")))
                    seconds = max(0, int((end - begin).total_seconds()))
                    duration = (
                        f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
                        if seconds >= 3600
                        else f"{seconds // 60}:{seconds % 60:02d}"
                    )
                except (TypeError, ValueError):
                    pass
                child = QTreeWidgetItem(
                    [
                        clock,
                        str(entry.get("label") or "任务"),
                        label,
                        f"{issues} 个" if issues else "无",
                        duration,
                        "双击查看",
                    ]
                )
                child.setForeground(2, colour)
                if issues:
                    child.setForeground(3, QColor("#a86b1f"))
                child.setData(0, Qt.UserRole, str(entry.get("report_path") or ""))
                child.setToolTip(
                    1,
                    "、".join(str(key) for key in (entry.get("task_keys") or []))
                    or str(entry.get("label") or ""),
                )
                day_item.addChild(child)

    def _on_double_click(self, item: QTreeWidgetItem, _column: int) -> None:
        path = str(item.data(0, Qt.UserRole) or "")
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def _open_selected(self) -> None:
        item = self.tree.currentItem()
        if item is not None:
            self._on_double_click(item, 0)

    def _open_folder(self) -> None:
        try:
            open_report_folder()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开报告目录：{exc}")

    def _export_reports(self) -> None:
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
        target = REPORT_ROOT / f"gardenpilot-reports-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in REPORT_ROOT.rglob("*"):
                    if not path.is_file() or path == target:
                        continue
                    if path.suffix.lower() not in {".html", ".log", ".json", ".jpg", ".png"}:
                        continue
                    archive.write(path, str(path.relative_to(REPORT_ROOT)))
        except OSError as exc:
            QMessageBox.warning(self, "运行报告", f"导出失败：{exc}")
            return
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except OSError:
            pass

    def _cleanup_reports(self) -> None:
        before = len(load_history())
        prune_reports()
        after = len(load_history())
        self.refresh()
        QMessageBox.information(
            self, "运行报告", f"已清理旧报告：保留 {after} 条（清理前 {before} 条）。"
        )


class GardenWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("GardenPilot · 鸣潮 / 异环 自动化助手")
        self.resize(1280, 800)
        self.setMinimumSize(QSize(1120, 700))
        icon_path = ICON_PATH
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.app_settings = load_app_settings()
        self._force_quit = False
        self.tray: QSystemTrayIcon | None = None
        self._background_notice_shown = False
        self._background_run_active = False
        self._background_plan_name = ""
        self._auto_run_failed = False
        self._schedule_seen: set[str] = set()
        self._schedule_skip_logged_at = 0.0
        self.thread: QThread | None = None
        self.worker: Worker | None = None
        self._active_worker_target = None
        self.engine_thread: QThread | None = None
        self.engine_worker: EngineWorker | None = None
        self.diagnostics_thread: QThread | None = None
        self.diagnostics_worker: DiagnosticsWorker | None = None
        self._diagnostics_results: list[CheckResult] = []
        self.active_engine_status_label = None
        self.nte_launch_thread: QThread | None = None
        self.nte_launch_worker: NteLaunchWorker | None = None
        self._nte_launch_target = None
        self._nte_launch_keys: list[str] = []
        self.active_engine_log: QPlainTextEdit | None = None
        self.boards: dict[str, TaskBoard] = {}
        self.run_board: TaskBoard | None = None
        self.scheduler = TaskScheduler()
        self.schedule_rows: list[Plan] = []
        self.plans: list[Plan] = []
        self._background_marker = ""
        self.auto_mode = False
        self.auto_exit = False
        self.auto_keys: list[str] = []
        self.auto_wait_previous = False
        self._auto_started = False
        self._auto_waiting = False
        self._auto_wait_scheduled = False
        self._auto_wait_logged = 0.0
        self._auto_lock = AutoRunLock()
        self._auto_plans: list[tuple[str, list[str]]] = []
        self._auto_sequence_active = False
        self._run_exit_game = False
        self.report_recorder: RunReportRecorder | None = None
        self._run_failed = False
        self._last_report_path = ""
        self._last_run_summary: dict = {}
        self._last_game_page = 1
        self._hotkeys_ready = False
        self.hotkey_settings = load_hotkey_settings()
        self.hotkey_manager: GlobalHotkeyManager | None = None
        self._build_ui()
        self._setup_hotkeys()
        self._setup_tray()
        self._setup_schedule_timer()
        self.show_page(1)
        self.refresh_window_label()
        self.refresh_schedules()
        QTimer.singleShot(0, self._refresh_task_statuses)
        if not is_admin():
            self.append_log(
                "提示：当前未以管理员身份运行。若游戏以管理员权限启动，截图会失效并一直等待大世界。"
            )

    # ------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(212)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(18, 22, 18, 18)
        rail_layout.setSpacing(6)

        brand = QLabel("GardenPilot")
        brand.setObjectName("brand")
        rail_layout.addWidget(brand)
        brand_sub = QLabel("鸣潮 / 异环 · 自动化助手")
        brand_sub.setObjectName("brandSub")
        rail_layout.addWidget(brand_sub)
        rail_layout.addSpacing(24)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        for index, text in enumerate(("计划任务", "鸣潮", "异环", "运行报告", "日志", "设置")):
            button = QPushButton(f"  {text}")
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(button, index)
            rail_layout.addWidget(button)
            self.nav_buttons.append(button)
        self.nav_buttons[1].setChecked(True)
        self.nav_group.idClicked.connect(self.show_page)

        rail_layout.addStretch(1)
        foot = QLabel("本地运行 · 无遥测\n计划由 GardenPilot 触发")
        foot.setObjectName("railFoot")
        rail_layout.addWidget(foot)
        shell.addWidget(rail)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(26, 22, 26, 20)
        content_layout.setSpacing(14)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.page_title = QLabel("鸣潮")
        self.page_title.setObjectName("pageTitle")
        self.page_subtitle = QLabel("每日任务完整流程，以及周常乐园等鸣潮任务。")
        self.page_subtitle.setObjectName("pageSub")
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.window_label = QLabel("游戏窗口：检测中…")
        self.window_label.setObjectName("hint")
        header.addWidget(self.window_label)
        refresh = QPushButton("刷新窗口")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_window_label)
        header.addWidget(refresh)
        content_layout.addLayout(header)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_schedule_page())
        self.pages.addWidget(self._build_wuthering_page())
        self.pages.addWidget(self._build_nte_page())
        self.reports_page = ReportsPage()
        self.pages.addWidget(self.reports_page)
        self.logs_page = LogsPage()
        self.pages.addWidget(self.logs_page)
        self.pages.addWidget(self._build_settings_page())
        self.pages.setCurrentIndex(1)
        content_layout.addWidget(self.pages, 1)
        shell.addWidget(content, 1)

    def _build_engine_daily_page(self) -> QWidget:
        settings = load_daily_settings()
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)

        form_scroll = QScrollArea()
        form_scroll.setWidgetResizable(True)
        form_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        form = QWidget()
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(0, 0, 6, 0)
        form_layout.setSpacing(12)

        action = QHBoxLayout()
        action.setSpacing(8)
        action_title = QLabel("完整流程")
        action_title.setObjectName("sectionTitle")
        action.addWidget(action_title)
        action_hint = QLabel("启动游戏，登录，领月卡，刷声骸，领日常任务奖励，领邮件")
        action_hint.setObjectName("hint")
        action.addWidget(action_hint)
        action.addStretch(1)
        self.daily_run_button = QPushButton("运行任务")
        self.daily_run_button.setObjectName("start")
        self.daily_run_button.setMinimumHeight(40)
        self.daily_run_button.clicked.connect(self.start_daily)
        self.daily_stop_button = QPushButton("停止")
        self.daily_stop_button.setObjectName("stop")
        self.daily_stop_button.setEnabled(False)
        self.daily_stop_button.clicked.connect(self.stop_engine)
        action.addWidget(self.daily_run_button)
        action.addWidget(self.daily_stop_button)
        form_layout.addLayout(action)

        farm_group = QGroupBox("刷什么")
        farm_grid = QGridLayout(farm_group)
        farm_grid.setHorizontalSpacing(12)
        farm_grid.setVerticalSpacing(10)
        self.daily_farm_combo = QComboBox()
        self.daily_farm_combo.addItem("培养目标", FARM_CULTIVATION)
        self.daily_farm_combo.addItem("凝素领域（声骸）", FARM_TACET)
        self.daily_farm_combo.addItem("铸境研炼", FARM_FORGERY)
        self.daily_farm_combo.addItem("模拟领域", FARM_SIMULATION)
        farm_grid.addWidget(QLabel("目标"), 0, 0)
        farm_grid.addWidget(self.daily_farm_combo, 0, 1, 1, 3)

        self.daily_sub_stack = QStackedWidget()
        cultivation = QWidget()
        cultivation_layout = QVBoxLayout(cultivation)
        cultivation_layout.setContentsMargins(0, 0, 0, 0)
        cultivation_hint = QLabel("按索拉指南的「培养目标」自动刷取突破材料、技能材料与声骸套装。")
        cultivation_hint.setObjectName("hint")
        cultivation_hint.setWordWrap(True)
        cultivation_layout.addWidget(cultivation_hint)
        self.daily_sub_stack.addWidget(cultivation)

        tacet = QWidget()
        tacet_layout = QHBoxLayout(tacet)
        tacet_layout.setContentsMargins(0, 0, 0, 0)
        tacet_layout.addWidget(QLabel("凝素领域序号"))
        self.daily_tacet_spin = QSpinBox()
        self.daily_tacet_spin.setRange(1, 21)
        tacet_layout.addWidget(self.daily_tacet_spin)
        tacet_layout.addStretch(1)
        self.daily_sub_stack.addWidget(tacet)

        forgery = QWidget()
        forgery_layout = QHBoxLayout(forgery)
        forgery_layout.setContentsMargins(0, 0, 0, 0)
        forgery_layout.addWidget(QLabel("铸境研炼序号"))
        self.daily_forgery_spin = QSpinBox()
        self.daily_forgery_spin.setRange(1, 20)
        forgery_layout.addWidget(self.daily_forgery_spin)
        forgery_layout.addStretch(1)
        self.daily_sub_stack.addWidget(forgery)

        simulation = QWidget()
        simulation_layout = QHBoxLayout(simulation)
        simulation_layout.setContentsMargins(0, 0, 0, 0)
        simulation_layout.addWidget(QLabel("材料"))
        self.daily_material_combo = QComboBox()
        self.daily_material_combo.addItem("贝币", "Shell Credit")
        self.daily_material_combo.addItem("共鸣者经验", "Resonator EXP")
        self.daily_material_combo.addItem("武器经验", "Weapon EXP")
        simulation_layout.addWidget(self.daily_material_combo)
        simulation_layout.addStretch(1)
        self.daily_sub_stack.addWidget(simulation)

        farm_grid.addWidget(QLabel("细分"), 1, 0)
        farm_grid.addWidget(self.daily_sub_stack, 1, 1, 1, 3)
        form_layout.addWidget(farm_group)

        extra_group = QGroupBox("每日任务后运行的附加任务")
        extra_layout = QVBoxLayout(extra_group)
        self.daily_garden_check = QCheckBox("检查每周乐园")
        self.daily_merge_check = QCheckBox("已弃置声骸超过 1000 时融合")
        self.daily_fourc_check = QCheckBox("传送并刷取 4C 声骸")
        extra_layout.addWidget(self.daily_garden_check)
        extra_layout.addWidget(self.daily_merge_check)
        extra_layout.addWidget(self.daily_fourc_check)
        self.daily_exit_check = QCheckBox("完成后退出游戏")
        extra_layout.addWidget(self.daily_exit_check)
        form_layout.addWidget(extra_group)

        form_layout.addStretch(1)
        form_scroll.setWidget(form)
        outer.addWidget(form_scroll, 3)

        log_panel = QFrame()
        log_panel.setObjectName("panel")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(14, 14, 14, 14)
        log_layout.setSpacing(8)
        status_row = QHBoxLayout()
        self.daily_status_label = QLabel("空闲")
        self.daily_status_label.setObjectName("status")
        status_row.addWidget(self.daily_status_label)
        status_row.addStretch(1)
        status_row.addWidget(QLabel("流程日志"))
        log_layout.addLayout(status_row)
        self.daily_log = QPlainTextEdit()
        self.daily_log.setObjectName("log")
        self.daily_log.setReadOnly(True)
        self.daily_log.setMaximumBlockCount(4000)
        log_layout.addWidget(self.daily_log, 1)
        log_panel.setMinimumWidth(420)
        outer.addWidget(log_panel, 2)

        index = self.daily_farm_combo.findData(settings.get("farm", FARM_CULTIVATION))
        if index >= 0:
            self.daily_farm_combo.setCurrentIndex(index)
        self.daily_tacet_spin.setValue(int(settings.get("tacet_index", 1)))
        self.daily_forgery_spin.setValue(int(settings.get("forgery_index", 1)))
        material_index = self.daily_material_combo.findData(settings.get("material", "Shell Credit"))
        if material_index >= 0:
            self.daily_material_combo.setCurrentIndex(material_index)
        self.daily_garden_check.setChecked(bool(settings.get("check_garden", True)))
        self.daily_merge_check.setChecked(bool(settings.get("merge_echo", False)))
        self.daily_fourc_check.setChecked(bool(settings.get("farm_4c", False)))
        self.daily_exit_check.setChecked(bool(settings.get("exit_after", False)))
        self.daily_farm_combo.currentIndexChanged.connect(self._update_daily_subpage)
        self._update_daily_subpage(self.daily_farm_combo.currentIndex())
        return page

    def _update_daily_subpage(self, index: int) -> None:
        mapping = {0: 0, 1: 1, 2: 2, 3: 3}
        if hasattr(self, "daily_sub_stack"):
            self.daily_sub_stack.setCurrentIndex(mapping.get(index, 0))

    def _daily_settings_from_ui(self) -> dict:
        settings = load_daily_settings()
        settings.update(
            {
                "farm": self.daily_farm_combo.currentData(),
                "tacet_index": self.daily_tacet_spin.value(),
                "forgery_index": self.daily_forgery_spin.value(),
                "material": self.daily_material_combo.currentData(),
                "check_garden": self.daily_garden_check.isChecked(),
                "merge_echo": self.daily_merge_check.isChecked(),
                "farm_4c": self.daily_fourc_check.isChecked(),
                "exit_after": self.daily_exit_check.isChecked(),
            }
        )
        return settings

    def _build_wuthering_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.wuthering_tabs = QButtonGroup(self)
        self.wuthering_tabs.setExclusive(True)
        self.wuthering_tab_buttons: list[QPushButton] = []
        for index, label in enumerate(("每日任务", "其他任务")):
            button = QPushButton(label)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.wuthering_tabs.addButton(button, index)
            self.wuthering_tab_buttons.append(button)
            bar.addWidget(button)
        self.wuthering_tab_buttons[0].setChecked(True)
        self.wuthering_tabs.idClicked.connect(self._show_wuthering_tab)
        bar.addSpacing(8)
        hint = QLabel("每日任务完整流程；其他任务按需勾选后运行。")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        bar.addStretch(1)
        layout.addLayout(bar)

        self.wuthering_stack = QStackedWidget()
        self.wuthering_stack.addWidget(self._build_engine_daily_page())
        board = TaskBoard(
            "wuthering",
            "鸣潮任务",
            "勾选要执行的鸣潮任务，与每日任务分开发送。",
            "部分任务需要游戏窗口保持前台。",
            show_ocr=True,
        )
        board.run_requested.connect(self.start)
        board.stop_requested.connect(self.stop)
        board.snapshot_requested.connect(self.snapshot)
        self.boards["wuthering"] = board
        self.wuthering_stack.addWidget(board)
        layout.addWidget(self.wuthering_stack, 1)
        return page

    def _show_wuthering_tab(self, index: int) -> None:
        if not hasattr(self, "wuthering_stack"):
            return
        self.wuthering_stack.setCurrentIndex(index)
        if 0 <= index < len(self.wuthering_tab_buttons):
            self.wuthering_tab_buttons[index].setChecked(True)

    def _build_nte_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.nte_tabs = QButtonGroup(self)
        self.nte_tabs.setExclusive(True)
        self.nte_tab_buttons: list[QPushButton] = []
        for index, label in enumerate(("每日任务", "羁遇赠礼", "其他任务")):
            button = QPushButton(label)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.nte_tabs.addButton(button, index)
            self.nte_tab_buttons.append(button)
            bar.addWidget(button)
        self.nte_tab_buttons[0].setChecked(True)
        self.nte_tabs.idClicked.connect(self._show_nte_tab)
        bar.addSpacing(8)
        hint = QLabel("每日任务按勾选项执行完整流程；羁遇赠礼先抓取档案；其他任务点选后直接调设置。")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        bar.addStretch(1)
        layout.addLayout(bar)

        self.nte_stack = QStackedWidget()
        daily = NteRoutinePage()
        gift = NteGiftPanel()
        other = NteOtherPage()
        for board in (daily, gift, other):
            board.run_requested.connect(self.start)
            board.stop_requested.connect(self.stop)
            board.snapshot_requested.connect(self.snapshot)
            self.nte_stack.addWidget(board)
        self.nte_panels = [daily, gift, other]
        self.nte_current_board = daily
        self.boards["nte"] = other
        layout.addWidget(self.nte_stack, 1)
        return page

    def _show_nte_tab(self, index: int) -> None:
        if not hasattr(self, "nte_stack"):
            return
        self.nte_stack.setCurrentIndex(index)
        if 0 <= index < len(self.nte_tab_buttons):
            self.nte_tab_buttons[index].setChecked(True)
        if hasattr(self, "nte_panels"):
            self.nte_current_board = self.nte_panels[index]
            if index == 1:
                self.nte_panels[1].profiles_widget.refresh()

    def _build_schedule_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        bar = QHBoxLayout()
        self.schedule_hint = QLabel(
            "计划按启动时间由 GardenPilot 触发。"
        )
        self.schedule_hint.setObjectName("hint")
        bar.addWidget(self.schedule_hint)
        bar.addStretch(1)
        self.new_daily_button = QPushButton("+ 新建每日计划")
        self.new_daily_button.setObjectName("start")
        self.new_daily_button.clicked.connect(lambda: self.create_schedule("每天"))
        bar.addWidget(self.new_daily_button)
        self.new_weekly_button = QPushButton("+ 新建每周计划")
        self.new_weekly_button.setObjectName("ghost")
        self.new_weekly_button.clicked.connect(lambda: self.create_schedule("每周"))
        bar.addWidget(self.new_weekly_button)
        refresh = QPushButton("刷新")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_schedules)
        bar.addWidget(refresh)
        layout.addLayout(bar)

        self.schedule_scroll = QScrollArea()
        self.schedule_scroll.setWidgetResizable(True)
        self.schedule_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.schedule_cards_host = QWidget()
        self.schedule_cards_layout = QVBoxLayout(self.schedule_cards_host)
        self.schedule_cards_layout.setContentsMargins(0, 0, 6, 0)
        self.schedule_cards_layout.setSpacing(10)
        self.schedule_scroll.setWidget(self.schedule_cards_host)
        self._schedule_cards: list[ScheduleCard] = []
        self._selected_schedule_id = ""
        layout.addWidget(self.schedule_scroll, 1)

        time_group = QGroupBox("执行时间")
        time_layout = QVBoxLayout(time_group)
        time_layout.setContentsMargins(12, 14, 12, 10)
        time_layout.setSpacing(6)
        self.schedule_time_hint = QLabel(
            "按计划任务里设置的触发时间排序，显示计划名称和重复方式。"
        )
        self.schedule_time_hint.setObjectName("hint")
        time_layout.addWidget(self.schedule_time_hint)
        self.schedule_time_scroll = QScrollArea()
        self.schedule_time_scroll.setWidgetResizable(True)
        self.schedule_time_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.schedule_time_scroll.setMaximumHeight(120)
        self.schedule_time_host = QWidget()
        self.schedule_time_layout = QVBoxLayout(self.schedule_time_host)
        self.schedule_time_layout.setContentsMargins(0, 0, 6, 0)
        self.schedule_time_layout.setSpacing(5)
        self.schedule_time_scroll.setWidget(self.schedule_time_host)
        time_layout.addWidget(self.schedule_time_scroll)
        time_group.setMaximumHeight(210)

        progress = QGroupBox("运行进度")
        progress_layout = QVBoxLayout(progress)
        progress_layout.setContentsMargins(12, 14, 12, 10)
        progress_layout.setSpacing(6)
        status_row = QHBoxLayout()
        self.schedule_status = QLabel("当前步骤：空闲")
        self.schedule_status.setObjectName("status")
        status_row.addWidget(self.schedule_status)
        status_row.addStretch(1)
        clear_log = QPushButton("清空日志")
        clear_log.setObjectName("ghost")
        status_row.addWidget(clear_log)
        progress_layout.addLayout(status_row)
        self.schedule_log = QPlainTextEdit()
        self.schedule_log.setObjectName("log")
        self.schedule_log.setReadOnly(True)
        self.schedule_log.setMaximumBlockCount(800)
        self.schedule_log.setMinimumHeight(80)
        self.schedule_log.setMaximumHeight(110)
        self.schedule_log.setPlaceholderText(
            "任务开始后，这里会显示计划模块、登录等待、当前步骤和关闭进度。"
        )
        clear_log.clicked.connect(self._clear_schedule_log)
        progress_layout.addWidget(self.schedule_log)
        progress.setMaximumHeight(210)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.addWidget(time_group, 2)
        bottom.addWidget(progress, 3)
        layout.addLayout(bottom, 0)
        try:
            history = LOG_DIR / "schedule_progress.log"
            if history.is_file():
                lines = history.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines:
                    self.schedule_log.setPlainText("\n".join(lines[-60:]))
        except Exception:
            pass
        return page

    def _build_settings_page(self) -> QWidget:
        page = SettingsPage(self.hotkey_settings, self.app_settings)
        page.apply_requested.connect(self._apply_hotkey_settings_from_ui)
        page.recording_changed.connect(self._on_hotkey_recording)
        page.diagnostics_requested.connect(self.run_diagnostics)
        page.copy_diagnostics_requested.connect(self.copy_diagnostics)
        page.export_diagnostics_requested.connect(self.export_diagnostics)
        page.backup_config_requested.connect(self.backup_config)
        page.restore_config_requested.connect(self.restore_config)
        self.settings_page = page
        return page

    # --------------------------------------------------------------- helpers
    def show_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        if 0 <= index < len(self.nav_buttons):
            self.nav_buttons[index].setChecked(True)
        if index in (1, 2):
            self._last_game_page = index
        if index == 0:
            self.page_title.setText("计划任务")
            self.page_subtitle.setText(
                "把每日或每周任务挂到启动时间下面，按卡片顺序执行。"
            )
            self.refresh_schedules()
        elif index == 1:
            self.page_title.setText("鸣潮")
            self.page_subtitle.setText("每日任务完整流程，以及周常乐园等鸣潮任务。")
        elif index == 2:
            self.page_title.setText("异环")
            self.page_subtitle.setText("每日任务完整流程、羁遇赠礼档案，以及排球和钓鱼任务。")
        elif index == 3:
            self.page_title.setText("运行报告")
            self.page_subtitle.setText("按天查看每次运行的结果、截图时间线、卡住判断和日志末尾。")
            self.reports_page.refresh()
        elif index == 4:
            self.page_title.setText("日志")
            self.page_subtitle.setText("集中查看任务、计划和后台调度日志，支持筛选、搜索和导出。")
        else:
            self.page_title.setText("设置")
            self.page_subtitle.setText("配置全局快捷键，在游戏内也能快速启动和停止脚本。")

    def _nav_index(self, label: str) -> int:
        for index, button in enumerate(self.nav_buttons):
            if button.text().strip() == label:
                return index
        return -1

    def _show_nav(self, label: str) -> None:
        index = self._nav_index(label)
        if index < 0:
            return
        self.nav_buttons[index].setChecked(True)
        self.show_page(index)

    # ----------------------------------------------------------- run reports
    def _begin_report(self, label: str, task_keys, game_keys) -> None:
        if self.report_recorder is not None:
            self.report_recorder.finish("stopped")
        self.report_recorder = RunReportRecorder(label, list(task_keys), list(game_keys))
        self.report_recorder.start()
        self._run_failed = False

    def _finish_report(self, outcome: str, error: str = "") -> None:
        recorder = self.report_recorder
        self.report_recorder = None
        self._run_failed = False
        if recorder is None:
            return
        summary = {
            "label": recorder.label,
            "outcome": outcome,
            "issues": recorder.issue_count,
            "frames": recorder.frame_count,
            "seconds": recorder.duration_seconds,
        }
        try:
            path = recorder.finish(outcome, error)
            self._last_report_path = str(path or "")
        except Exception:
            pass
        self._last_run_summary = summary
        if hasattr(self, "reports_page"):
            self.reports_page.refresh()
        self._refresh_task_statuses()
        self._notify_run_finished(summary)

    def _notify_run_finished(self, summary: dict) -> None:
        if not getattr(self.app_settings, "notify_on_finish", True):
            return
        if getattr(self, "tray", None) is None:
            return
        outcome = str(summary.get("outcome") or "")
        labels = {"success": "已完成", "failed": "失败", "stopped": "已停止"}
        label = labels.get(outcome, "已结束")
        seconds = int(summary.get("seconds", 0) or 0)
        duration = (
            f"{seconds // 60} 分 {seconds % 60} 秒"
            if seconds >= 60
            else f"{seconds} 秒"
        )
        message = (
            f"{summary.get('label', '任务')}：{label}\n"
            f"问题 {summary.get('issues', 0)} 个 · 用时 {duration}"
        )
        icon = QSystemTrayIcon.Warning if outcome == "failed" else QSystemTrayIcon.Information
        self.tray.showMessage("GardenPilot", message, icon, 7000)

    def _refresh_task_statuses(self) -> None:
        boards = list(self.boards.values())
        boards.extend(getattr(self, "nte_panels", []) or [])
        seen: set[int] = set()
        for board in boards:
            if board is None or id(board) in seen:
                continue
            seen.add(id(board))
            refresh = getattr(board, "refresh_task_statuses", None)
            if callable(refresh):
                refresh()

    def _current_board(self) -> TaskBoard | None:
        if self.run_board is not None:
            return self.run_board
        index = self.pages.currentIndex()
        if index == 2 or (index in (0, 3, 4, 5) and self._last_game_page == 2):
            return getattr(self, "nte_current_board", None) or self.boards.get("nte")
        return self.boards.get("wuthering")

    # --------------------------------------------------------------- hotkeys
    def _setup_hotkeys(self) -> None:
        self.hotkey_manager = GlobalHotkeyManager(self)
        self.hotkey_manager.triggered.connect(self._on_global_hotkey)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.append_log("系统托盘不可用，后台运行将保持普通窗口。")
            return
        icon = self.windowIcon()
        tray = QSystemTrayIcon(icon, self)
        tray.setToolTip("GardenPilot · 鸣潮 / 异环 自动化助手")
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: #ffffff;
                color: #111111;
                border: 1px solid #c9e6e3;
                padding: 6px;
            }
            QMenu::item {
                background-color: transparent;
                color: #111111;
                padding: 7px 28px 7px 12px;
            }
            QMenu::item:selected {
                background-color: #d9f0ed;
                color: #111111;
            }
            QMenu::item:disabled {
                color: #9ab5b2;
            }
            QMenu::separator {
                height: 1px;
                background-color: #d4ebe8;
                margin: 5px 8px;
            }
            """
        )
        palette = menu.palette()
        palette.setColor(QPalette.Window, QColor("#ffffff"))
        palette.setColor(QPalette.WindowText, QColor("#111111"))
        palette.setColor(QPalette.Text, QColor("#111111"))
        palette.setColor(QPalette.ButtonText, QColor("#111111"))
        menu.setPalette(palette)
        show_action = QAction("显示主界面", menu)
        show_action.triggered.connect(self.show_main_window)
        menu.addAction(show_action)
        menu.addSeparator()
        daily_action = QAction("运行鸣潮每日", menu)
        daily_action.triggered.connect(self._tray_run_daily)
        menu.addAction(daily_action)
        nte_action = QAction("运行异环每日", menu)
        nte_action.triggered.connect(self._tray_run_nte)
        menu.addAction(nte_action)
        stop_action = QAction("停止当前任务", menu)
        stop_action.triggered.connect(self._tray_stop)
        menu.addAction(stop_action)
        menu.addSeparator()
        exit_action = QAction("退出 GardenPilot", menu)
        exit_action.triggered.connect(self._request_quit)
        menu.addAction(exit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.messageClicked.connect(self._on_tray_message)
        tray.show()
        self.tray = tray

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_main_window()

    def _on_tray_message(self) -> None:
        self.show_main_window()
        path = str(getattr(self, "_last_report_path", "") or "")
        if path and Path(path).is_file():
            try:
                open_report(path)
                return
            except Exception:
                pass
        self._show_nav("运行报告")

    def show_main_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_run_daily(self) -> None:
        if self.worker is not None or self.engine_worker is not None or self.nte_launch_worker is not None:
            self.append_log("托盘：已有任务在运行。")
            return
        self.show_main_window()
        self._show_nav("鸣潮")
        self._show_wuthering_tab(0)
        self.start_daily()

    def _tray_run_nte(self) -> None:
        if self.worker is not None or self.engine_worker is not None or self.nte_launch_worker is not None:
            self.append_log("托盘：已有任务在运行。")
            return
        panels = getattr(self, "nte_panels", None)
        if not panels:
            return
        panel = panels[0]
        keys = panel.selected_keys()
        if not keys:
            self.append_log("托盘：异环每日没有选中模块。")
            return
        self.show_main_window()
        self._show_nav("异环")
        self._show_nte_tab(0)
        self.start(panel, keys=keys)

    def _tray_stop(self) -> None:
        self.stop()
        self.stop_engine()

    def _setup_schedule_timer(self) -> None:
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(30_000)
        self._schedule_timer.timeout.connect(self._check_schedule_times)
        self._schedule_timer.start()
        self._cleanup_plan_markers()
        if self.app_settings.autostart_enabled:
            try:
                if not self.scheduler.has_task(AUTOSTART_TASK_NAME):
                    self.scheduler.create_logon_task()
            except Exception as exc:
                self.append_log(f"开机自启任务检查失败：{exc}")

    def _plan_marker_path(self, keys) -> Path:
        if isinstance(keys, (list, tuple, set)):
            raw = "_".join(str(key) for key in keys if key)
        else:
            raw = str(keys or "")
        token = raw
        token = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in token)[:140]
        now = datetime.now()
        reset_hour = max(0, min(23, int(getattr(self.app_settings, "daily_reset_hour", 5))))
        logical = now - timedelta(days=1) if now.hour < reset_hour else now
        return LOG_DIR / f"plan_{logical.strftime('%Y%m%d')}_{token}.done"

    def _plan_done_today(self, keys) -> bool:
        try:
            return self._plan_marker_path(keys).is_file()
        except Exception:
            return False

    def _plan_done_recently(self, keys, seconds: float = 300.0) -> bool:
        try:
            path = self._plan_marker_path(keys)
            return path.is_file() and time.time() - path.stat().st_mtime <= seconds
        except Exception:
            return False

    def _mark_plan_done(self, keys) -> None:
        markers: list[str] = []
        background_marker = getattr(self, "_background_marker", "")
        if background_marker:
            markers.append(str(background_marker))
        if isinstance(keys, (list, tuple, set)):
            key_token = "_".join(str(key) for key in keys if key)
        else:
            key_token = str(keys or "")
        if key_token and key_token not in markers:
            markers.append(key_token)
        for marker in markers:
            try:
                path = self._plan_marker_path(marker)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
            except Exception:
                pass

    def _cleanup_plan_markers(self) -> None:
        try:
            cutoff = time.time() - 8 * 86400
            for path in LOG_DIR.glob("plan_*.done"):
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                except OSError:
                    continue
        except Exception:
            pass

    def _check_schedule_times(self) -> None:
        if not self.app_settings.background_schedule:
            return
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self.worker is not None
            or self.engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            return
        now = datetime.now()
        try:
            plans = self._load_plans_or_migrate()
        except Exception as exc:  # noqa: BLE001 - best effort timer
            if time.time() - self._schedule_skip_logged_at >= 300.0:
                self._schedule_skip_logged_at = time.time()
                self.append_log(f"后台计划读取失败：{exc}")
            return
        self.plans = plans
        catch_up = max(1, int(self.app_settings.catch_up_minutes))
        for plan in plans:
            if not plan.enabled or not plan.task_keys:
                continue
            if not plan.due(now, catch_up):
                continue
            key = f"{now.date()}|{plan.id}|{plan.time_text}"
            if key in self._schedule_seen:
                continue
            if self._plan_done_today(plan.id) or self._plan_done_today(plan.task_keys):
                self._schedule_seen.add(key)
                continue
            if self._start_background_plan(
                plan.task_keys,
                plan.name,
                marker=plan.id,
            ):
                self._schedule_seen.add(key)
            return

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if not self._hotkeys_ready:
            self._hotkeys_ready = True
            QTimer.singleShot(0, self._apply_saved_hotkeys)

    def _apply_saved_hotkeys(self) -> None:
        self._apply_hotkey_settings(self.hotkey_settings, notify=True)

    def _apply_hotkey_settings_from_ui(self, values: dict) -> None:
        try:
            toggle_spec = parse_hotkey(str(values.get("toggle", "")))
            stop_spec = parse_hotkey(str(values.get("stop", "")))
        except ValueError as exc:
            self.settings_page.set_status("快捷键格式有误：" + str(exc), error=True)
            return
        if (
            toggle_spec is not None
            and stop_spec is not None
            and (toggle_spec.modifiers, toggle_spec.vk) == (stop_spec.modifiers, stop_spec.vk)
        ):
            self.settings_page.set_status(
                "「启动 / 停止」和「仅停止」不能使用同一个快捷键。", error=True
            )
            return
        settings = HotkeySettings(
            enabled=bool(values.get("enabled", True)),
            toggle=toggle_spec.text if toggle_spec is not None else "",
            stop=stop_spec.text if stop_spec is not None else "",
        )
        try:
            save_hotkey_settings(settings)
        except OSError as exc:
            self.settings_page.set_status("保存失败：" + str(exc), error=True)
            return
        self.hotkey_settings = settings
        app_ok, app_message = self._apply_app_settings(
            AppSettings(
                close_action=str(values.get("close_action", "ask")),
                autostart_enabled=bool(values.get("autostart_enabled", False)),
                background_schedule=bool(values.get("background_schedule", True)),
                catch_up_minutes=int(values.get("catch_up_minutes", 10)),
                notify_on_finish=bool(values.get("notify_on_finish", True)),
                daily_reset_hour=int(values.get("daily_reset_hour", 5)),
            )
        )
        hotkey_message, hotkey_error = self._apply_hotkey_settings(settings)
        if app_ok:
            if hotkey_error:
                self.settings_page.set_status(hotkey_message, error=True)
            else:
                self.settings_page.set_status("已保存：快捷键与后台设置。")
        else:
            self.settings_page.set_status(app_message, error=True)

    def run_diagnostics(self) -> None:
        if self.diagnostics_thread is not None and self.diagnostics_thread.isRunning():
            return
        if self.is_busy():
            QMessageBox.information(
                self, "运行环境", "任务运行中，请先停止任务再执行环境自检。"
            )
            return
        self.settings_page.set_diagnostics("正在检查运行环境…")
        self.settings_page.diagnose_button.setEnabled(False)
        thread = QThread(self)
        worker = DiagnosticsWorker()
        self.diagnostics_thread = thread
        self.diagnostics_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_diagnostics_finished, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda: self._clear_diagnostics_thread(thread))
        thread.finished.connect(thread.deleteLater)
        thread.start()

    def _clear_diagnostics_thread(self, thread) -> None:
        if self.diagnostics_thread is thread:
            self.diagnostics_thread = None
            self.diagnostics_worker = None
        if hasattr(self, "settings_page"):
            self.settings_page.diagnose_button.setEnabled(True)

    @Slot(object)
    def _on_diagnostics_finished(self, checks) -> None:
        self._diagnostics_results = list(checks or [])
        text = format_diagnostics_report(self._diagnostics_results)
        if hasattr(self, "settings_page"):
            self.settings_page.set_diagnostics(text)
        errors = sum(1 for item in self._diagnostics_results if item.status == "error")
        warnings = sum(1 for item in self._diagnostics_results if item.status == "warn")
        self.append_log(f"环境自检完成：{errors} 个错误，{warnings} 个警告。")

    def copy_diagnostics(self) -> None:
        text = self.settings_page.diagnostics_text() if hasattr(self, "settings_page") else ""
        if not text:
            QMessageBox.information(self, "运行环境", "请先点「检查环境」。")
            return
        QApplication.clipboard().setText(text)
        self.append_log("诊断结果已复制到剪贴板。")

    def export_diagnostics(self) -> None:
        if not self._diagnostics_results:
            QMessageBox.information(self, "运行环境", "请先点「检查环境」。")
            return
        try:
            path = export_diagnostics_report(self._diagnostics_results)
        except OSError as exc:
            QMessageBox.warning(self, "运行环境", f"导出诊断失败：{exc}")
            return
        self.append_log(f"诊断已导出：{path}")
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError:
            pass

    def backup_config(self) -> None:
        try:
            path = export_config_backup()
        except OSError as exc:
            QMessageBox.warning(self, "配置备份", f"备份失败：{exc}")
            return
        self.append_log(f"配置已备份：{path}")
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError:
            pass

    def restore_config(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self, "选择配置备份", str(LOG_DIR), "配置备份 (*.zip)"
        )
        if not path:
            return
        confirm = QMessageBox.question(
            self,
            "恢复配置",
            "恢复会覆盖当前 config 目录中的同名文件，并先自动备份当前配置。是否继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        try:
            backup = restore_config_backup(path)
        except (OSError, zipfile.BadZipFile) as exc:
            QMessageBox.warning(self, "配置恢复", f"恢复失败：{exc}")
            return
        self.append_log(f"配置已恢复；恢复前备份：{backup}")
        QMessageBox.information(
            self,
            "配置恢复",
            "配置已恢复。快捷键、后台设置和启动计划会在重启 GardenPilot 后完全生效。",
        )

    def _apply_app_settings(self, settings: AppSettings) -> tuple[bool, str]:
        if settings.autostart_enabled and not is_admin():
            return False, "开机自启需要管理员权限，请以管理员身份重启 GardenPilot 后再保存。"
        try:
            if settings.autostart_enabled:
                self.scheduler.create_logon_task()
            elif self.app_settings.autostart_enabled:
                self.scheduler.remove_logon_task()
        except SchedulerError as exc:
            try:
                settings.autostart_enabled = self.scheduler.has_task(AUTOSTART_TASK_NAME)
            except Exception:
                settings.autostart_enabled = False
            try:
                save_app_settings(settings)
            except OSError:
                pass
            self.app_settings = settings
            if hasattr(self, "settings_page"):
                self.settings_page.autostart_check.setChecked(settings.autostart_enabled)
            return False, str(exc)
        try:
            save_app_settings(settings)
        except OSError as exc:
            return False, "保存后台设置失败：" + str(exc)
        self.app_settings = settings
        close_labels = {
            "ask": "关闭时询问",
            "tray": "关闭窗口到托盘",
            "exit": "关闭窗口退出",
        }
        self.append_log(
            "后台设置："
            + close_labels.get(settings.close_action, close_labels["ask"])
            + "；开机自启"
            + ("已启用" if settings.autostart_enabled else "已关闭")
        )
        return True, "后台设置已保存。"

    def _apply_hotkey_settings(
        self, settings: HotkeySettings, notify: bool = False
    ) -> tuple[str, bool]:
        if self.hotkey_manager is None:
            return "", False
        errors = self.hotkey_manager.apply(
            int(self.winId()),
            {ACTION_TOGGLE: settings.toggle, ACTION_STOP: settings.stop},
            enabled=settings.enabled,
        )
        if not settings.enabled:
            message = "全局快捷键已关闭。"
            is_error = False
        elif errors:
            detail = "；".join(
                f"{ACTION_LABELS.get(action, action)}：{reason}"
                for action, reason in errors.items()
            )
            message = "部分快捷键未生效：" + detail
            is_error = True
        elif not settings.toggle and not settings.stop:
            message = "尚未设置快捷键。"
            is_error = True
        else:
            active = []
            if settings.toggle:
                active.append(f"{settings.toggle} 启动 / 停止")
            if settings.stop:
                active.append(f"{settings.stop} 仅停止")
            message = "已启用：" + "，".join(active)
            is_error = False
        if hasattr(self, "settings_page"):
            self.settings_page.set_status(message, error=is_error)
        if notify and is_error:
            self.append_log("全局快捷键：" + message)
        return message, is_error

    def _on_hotkey_recording(self, active: bool) -> None:
        if self.hotkey_manager is None:
            return
        if active:
            self.hotkey_manager.clear()
            if hasattr(self, "settings_page"):
                self.settings_page.set_status("正在录制快捷键…")
        else:
            self._apply_hotkey_settings(self.hotkey_settings)

    def _on_global_hotkey(self, action: str) -> None:
        QTimer.singleShot(0, lambda name=action: self._perform_hotkey(name))

    def _perform_hotkey(self, action: str) -> None:
        if action == ACTION_STOP:
            self._hotkey_stop()
        elif action == ACTION_TOGGLE:
            self._hotkey_toggle()

    def is_busy(self) -> bool:
        return any(
            item is not None
            for item in (self.worker, self.engine_worker, self.nte_launch_worker)
        )

    def _hotkey_log(self, message: str) -> None:
        if self.engine_worker is not None and self.active_engine_log is not None:
            self._append_engine_log(message, self.active_engine_log)
            return
        self.append_log(message, self.run_board)

    def _hotkey_stop(self) -> None:
        if not self.is_busy():
            self._hotkey_log("快捷键：当前没有正在运行的脚本。")
            return
        self._hotkey_log("快捷键：正在停止脚本…")
        if self.engine_worker is not None:
            self.stop_engine()
        if self.worker is not None or self.nte_launch_worker is not None:
            self.stop(self.run_board)

    def _hotkey_toggle(self) -> None:
        if self.is_busy():
            self._hotkey_stop()
            return
        page = self.pages.currentIndex()
        if page in (0, 3, 4, 5):
            page = self._last_game_page
            self.show_page(page)
        if page == 1:
            if self.wuthering_stack.currentIndex() == 0:
                self._append_engine_log("快捷键：启动每日任务完整流程", self.daily_log)
                self.start_daily()
            else:
                self._hotkey_start_board(self.boards.get("wuthering"))
            return
        if page == 2:
            index = self.nte_stack.currentIndex()
            if 0 <= index < len(self.nte_panels):
                panel = self.nte_panels[index]
                if index == 1 and not self._gift_ready(panel):
                    return
                self._hotkey_start_board(panel)

    def _gift_ready(self, panel) -> bool:
        profiles = gift_profiles.load_profiles()
        if any(
            profile.get("enabled") and profile.get("selected_slots")
            for profile in profiles.values()
        ):
            return True
        panel.append_log("快捷键：请先在羁遇赠礼页启用至少一个角色。")
        panel.set_status("未启用角色")
        return False

    def _hotkey_start_board(self, target) -> None:
        if target is None:
            return
        keys = target.selected_keys()
        if not keys:
            target.append_log("快捷键：请先勾选至少一个任务。")
            target.set_status("未选择任务")
            return
        if getattr(target, "game_key", "") != "nte":
            game = get_game(target.game_key)
            if find_game_window(game) is None:
                target.append_log(f"快捷键：没有找到{game.name}窗口，请先启动游戏。")
                target.set_status("等待游戏窗口")
                return
        self.start(target, keys=keys)

    def refresh_window_label(self) -> None:
        parts = []
        for game in GAMES:
            window = find_game_window(game)
            if window is None:
                parts.append(f"{game.name} 未运行")
                continue
            width, height = window.client_rect()
            parts.append(f"{game.name} {width}x{height}")
        self.window_label.setText("游戏窗口：" + " · ".join(parts))

    def _write_auto_log(self, message: str) -> None:
        if not self.auto_mode:
            return
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            log_path = LOG_DIR / f"auto_{time.strftime('%Y%m%d')}.log"
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
        except Exception:  # noqa: BLE001 - logging must never break the UI
            pass

    def _append_schedule_log(self, message: str, central: bool = True) -> None:
        """Show high-level progress in the schedule page without engine spam."""
        if not message:
            return
        line = time.strftime("%H:%M:%S ") + str(message)
        if hasattr(self, "schedule_log"):
            append_log_line(self.schedule_log, str(message))
        if central and hasattr(self, "logs_page"):
            self.logs_page.append("计划任务", str(message))
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            path = LOG_DIR / "schedule_progress.log"
            if path.is_file() and path.stat().st_size > 2_000_000:
                path.write_text("", encoding="utf-8")
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except Exception:
            pass

    def _clear_schedule_log(self) -> None:
        self.schedule_log.clear()
        self.schedule_log._last_log_line = None
        try:
            (LOG_DIR / "schedule_progress.log").write_text("", encoding="utf-8")
        except Exception:
            pass

    def append_log(self, message: str, board: TaskBoard | None = None) -> None:
        target = board or self._current_board()
        if target is not None:
            target.append_log(message)
        if hasattr(self, "logs_page"):
            game_key = getattr(target, "game_key", "") if target is not None else ""
            source = {"wuthering": "鸣潮", "nte": "异环"}.get(game_key, "任务")
            self.logs_page.append(source, message)
        self._write_auto_log(message)
        if message.startswith(("开始任务：", "任务结束：", "错误：", "已停止")) or (
            "登录" in message or "进入大世界" in message or "月卡" in message
        ):
            self._append_schedule_log(message, central=False)

    def set_status(self, message: str, board: TaskBoard | None = None) -> None:
        target = board or self.run_board or self._current_board()
        if target is not None:
            target.set_status(message)
        if message and message != getattr(self, "_last_schedule_status", ""):
            self._last_schedule_status = message
            if hasattr(self, "schedule_status"):
                self.schedule_status.setText("当前步骤：" + message)
            tray = getattr(self, "tray", None)
            if tray is not None:
                tray.setToolTip("GardenPilot · " + message)
            self._append_schedule_log("步骤：" + message)

    def show_frame(self, frame: np.ndarray, board: TaskBoard | None = None) -> None:
        target = board or self.run_board or self._current_board()
        if target is not None:
            target.show_frame(frame)

    # --------------------------------------------------------------- actions
    def snapshot(self, board: TaskBoard | None = None) -> None:
        target = board or self._current_board()
        if target is None:
            return
        game = get_game(target.game_key)
        window = find_game_window(game)
        if window is None:
            QMessageBox.warning(self, "GardenPilot", f"没有找到{game.name}窗口，请先启动游戏")
            return
        capture, backend = create_capture(window, screen=game.screen)
        try:
            frame = capture.grab()
        finally:
            capture.close()
        if frame is None:
            QMessageBox.warning(self, "GardenPilot", "截图失败")
            return
        target.show_frame(frame)
        output = LOG_DIR / "garden_frame.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(output), frame)
        self.append_log(f"已保存截图 {output}（{backend}）", target)

    def start(self, board: TaskBoard | None = None, keys=None, allow_launch: bool = True) -> None:
        target = board or self._current_board()
        self._run_exit_game = False
        if keys is None:
            keys = target.selected_keys() if target is not None else []
        if not keys:
            message = "请先勾选至少一个任务。"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
                if self._auto_sequence_active:
                    self._auto_run_failed = True
                    self._auto_plan_step_finished()
                else:
                    self._release_auto_lock()
                    if self.auto_exit:
                        QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.information(self, "GardenPilot", message)
            return
        if target is None:
            target = self.boards.get(get_spec(keys[0]).game)
        missing = []
        missing_keys = []
        for game_key in dict.fromkeys(get_spec(key).game for key in keys):
            game = get_game(game_key)
            if find_game_window(game) is None:
                missing.append(game.name)
                missing_keys.append(game_key)
        if missing:
            if allow_launch and "nte" in missing_keys and self.nte_launch_worker is None:
                self._start_nte_launch(target, keys)
                return
            message = f"没有找到{'、'.join(missing)}窗口，请先启动游戏并进入大世界"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
                if self._auto_sequence_active:
                    self._auto_run_failed = True
                    self._auto_plan_step_finished()
                else:
                    self._release_auto_lock()
                    if self.auto_exit:
                        QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.warning(self, "GardenPilot", message)
            return
        exit_check = getattr(target, "exit_after_check", None)
        self._run_exit_game = bool(exit_check is not None and exit_check.isChecked())
        self.run_board = target
        use_ocr = bool(target.ocr_check.isChecked()) if target is not None else True
        foreground = bool(target.foreground_check.isChecked()) if target is not None else False
        game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
        self._begin_report(task_names(keys), keys, game_keys)
        thread = QThread(self)
        worker = Worker(keys, use_ocr, foreground)
        self.thread = thread
        self.worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        self._active_worker_target = target
        worker.log.connect(self._on_worker_log, Qt.QueuedConnection)
        worker.status.connect(self._on_worker_status, Qt.QueuedConnection)
        worker.preview.connect(self._on_worker_preview, Qt.QueuedConnection)
        worker.failed.connect(self._on_worker_failed, Qt.QueuedConnection)
        worker.finished.connect(self._on_worker_finished, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda: self._clear_worker_thread(thread))
        thread.finished.connect(thread.deleteLater)
        thread.start()
        if target is not None:
            target.set_running(True)
        for button in self.nav_buttons:
            button.setEnabled(False)
        self.append_log("开始运行：" + task_names(keys), target)
        self._active_run_label = task_names(keys)
        self._append_schedule_log("开始运行：" + self._active_run_label)
        _append_runtime_log(f"worker start keys={keys} game={getattr(target, 'game_key', '?')}")

    def _start_nte_launch(self, target, keys) -> None:
        if self.nte_launch_worker is not None:
            return
        self.append_log("未找到异环窗口，正在启动游戏…", target)
        if not is_admin():
            self.append_log("提示：自动启动异环需要管理员权限，请以管理员身份运行 GardenPilot。", target)
        if target is not None:
            target.set_running(True)
            target.set_status("正在启动异环…")
        for button in self.nav_buttons:
            button.setEnabled(False)
        self.nte_launch_thread = QThread(self)
        self.nte_launch_worker = NteLaunchWorker()
        self.nte_launch_worker.moveToThread(self.nte_launch_thread)
        self.nte_launch_thread.started.connect(self.nte_launch_worker.run)
        self._nte_launch_target = target
        self._nte_launch_keys = list(keys)
        self.nte_launch_worker.log.connect(self._on_nte_launch_log, Qt.QueuedConnection)
        self.nte_launch_worker.finished.connect(
            self._on_nte_launch_finished_queued, Qt.QueuedConnection
        )
        self.nte_launch_worker.finished.connect(self.nte_launch_thread.quit)
        self.nte_launch_thread.finished.connect(self.nte_launch_worker.deleteLater)
        self.nte_launch_thread.finished.connect(self._clear_nte_launch_thread)
        self.nte_launch_thread.finished.connect(self.nte_launch_thread.deleteLater)
        self.nte_launch_thread.start()

    def _clear_nte_launch_thread(self) -> None:
        self.nte_launch_thread = None
        self.nte_launch_worker = None
        self._nte_launch_target = None
        self._nte_launch_keys = []

    @Slot(str)
    def _on_nte_launch_log(self, message: str) -> None:
        self.append_log(message, self._nte_launch_target)
        if not message.startswith("正在等待异环启动器"):
            self._append_schedule_log(message)

    @Slot(bool)
    def _on_nte_launch_finished_queued(self, ok: bool) -> None:
        self._on_nte_launch_finished(ok, self._nte_launch_target, self._nte_launch_keys)

    def _on_nte_launch_finished(self, ok: bool, target, keys) -> None:
        cancelled = self.nte_launch_worker is not None and self.nte_launch_worker.stop_event.is_set()
        if not ok and not cancelled:
            self._auto_run_failed = True
        _append_runtime_log(f"nte launch finished ok={ok} cancelled={cancelled} keys={keys}")
        self._append_schedule_log(
            "异环启动完成，开始执行任务。" if ok else
            ("异环启动已停止。" if cancelled else "异环启动失败。")
        )
        if target is not None:
            target.set_running(False)
        for button in self.nav_buttons:
            button.setEnabled(True)
        if ok:
            if target is not None:
                target.set_status("启动完成")
            self.start(target, keys=keys, allow_launch=False)
        elif cancelled:
            if target is not None:
                target.set_status("已停止")
            if self.auto_mode and self._auto_sequence_active:
                self._abort_auto_sequence()
            elif self.auto_mode:
                self._release_auto_lock()
        else:
            if target is not None:
                target.set_status("启动失败")
            if self.auto_mode and self._auto_sequence_active:
                self.append_log("自动模式：未能启动异环，跳过本项。", target)
                self._auto_plan_step_finished()
                return
            if self.auto_mode:
                self._release_auto_lock()
                self.append_log("自动模式：未能启动异环", target)
                if self.auto_exit:
                    QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.warning(self, "GardenPilot", "未能自动启动异环，请手动打开游戏后重试。")

    def stop(self, board: TaskBoard | None = None) -> None:
        if (
            self._auto_sequence_active
            and self.worker is None
            and self.engine_worker is None
            and self.nte_launch_worker is None
        ):
            self._abort_auto_sequence()
        if self.nte_launch_worker is not None:
            target = board or self.run_board
            if target is not None:
                target.stop_button.setEnabled(False)
                target.set_status("正在停止…")
            self.nte_launch_worker.stop()
        if self.worker is not None:
            target = board or self.run_board
            if target is not None:
                target.stop_button.setEnabled(False)
                target.set_status("正在停止…")
            self.worker.stop()

    # ---------------------------------------------------------- daily engine
    def start_daily(self, auto: bool = False) -> None:
        launching = find_game_window("wuthering") is None
        if launching:
            self._append_engine_log("未找到鸣潮窗口，正在启动游戏…", self.daily_log)
            if not is_admin():
                self._append_engine_log(
                    "提示：自动启动游戏需要管理员权限，请以管理员身份运行 GardenPilot。",
                    self.daily_log,
                )
        settings = self._daily_settings_from_ui()
        save_daily_settings(settings)
        self._start_engine(
            "daily",
            settings,
            self.daily_log,
            self.daily_status_label,
            start_status="正在启动游戏…" if launching else None,
        )

    def _start_engine(
        self, mode: str, settings: dict, log_view, status_label, start_status: str | None = None
    ) -> None:
        if self.engine_thread is not None and self.engine_thread.isRunning():
            return
        report_label = "鸣潮每日" if mode == "daily" else "角色循环"
        report_keys = ["daily"] if mode == "daily" else ["character"]
        self._begin_report(report_label, report_keys, ["wuthering"])
        self.active_engine_log = log_view
        self.active_engine_status_label = status_label
        status_label.setText(start_status or "启动每日任务…")
        thread = QThread(self)
        worker = EngineWorker(mode, settings)
        self.engine_thread = thread
        self.engine_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self._on_engine_log, Qt.QueuedConnection)
        worker.finished.connect(
            self._on_engine_finished_queued, Qt.QueuedConnection
        )
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(lambda: self._clear_engine_thread(thread))
        thread.finished.connect(thread.deleteLater)
        thread.start()
        self._set_engine_running(True)

    @Slot(str)
    def _on_engine_log(self, message: str) -> None:
        log_view = self.active_engine_log
        if log_view is not None:
            self._append_engine_log(message, log_view)
        if self.report_recorder is not None:
            self.report_recorder.log(message)

    @Slot(bool)
    def _on_engine_finished_queued(self, ok: bool) -> None:
        self._on_engine_finished(ok, self.active_engine_status_label)

    def stop_engine(self) -> None:
        if self.engine_worker is not None:
            self.daily_stop_button.setEnabled(False)
            self.engine_worker.stop()

    def _set_engine_running(self, running: bool) -> None:
        self.daily_run_button.setEnabled(not running)
        self.daily_stop_button.setEnabled(running)
        for board in self.boards.values():
            board.start_button.setEnabled(not running)

    def _append_engine_log(self, message: str, log_view) -> None:
        append_log_line(log_view, message)
        if hasattr(self, "logs_page") and not message.startswith("每日任务："):
            self.logs_page.append("鸣潮每日", message)
        self._write_auto_log(message)
        if message.startswith("每日任务：") and "剩余约" not in message:
            self._append_schedule_log(message)

    def _on_engine_finished(self, ok: bool, status_label) -> None:
        stopped = bool(
            self.engine_worker is not None and self.engine_worker.stop_event.is_set()
        )
        self._finish_report("stopped" if stopped else ("success" if ok else "failed"))
        _append_runtime_log(f"daily engine finished ok={ok} stopped={stopped}")
        if not ok and not stopped:
            self._auto_run_failed = True
        self._set_engine_running(False)
        if status_label is not None:
            status_label.setText("已完成" if ok else "运行失败")
        engine_state = "已停止" if stopped else ("已完成" if ok else "运行失败")
        self.set_status(engine_state, self.boards.get("wuthering"))
        self._append_schedule_log("鸣潮每日：" + engine_state)
        self.active_engine_log = None
        self.active_engine_status_label = None
        if self.auto_mode and self._auto_sequence_active:
            if stopped:
                self._abort_auto_sequence()
            else:
                if self._auto_plans:
                    try:
                        next_game = get_spec(self._auto_plans[0][1][0]).game
                    except Exception:
                        next_game = ""
                    if next_game == "nte":
                        self.append_log("自动模式：关闭鸣潮游戏后继续下一个计划…")
                        try:
                            close_game_session(
                                "wuthering",
                                lambda message: (
                                    self.append_log(message),
                                    self._append_schedule_log(message),
                                ),
                                grace_seconds=4.0,
                            )
                        except Exception as exc:  # noqa: BLE001 - best effort
                            self.append_log(f"关闭鸣潮游戏失败：{exc}")
                self._auto_plan_step_finished()
            return
        if self.auto_mode:
            self._release_auto_lock()
        if self.auto_mode and self.auto_exit:
            QTimer.singleShot(600, self._request_quit)
        elif self.auto_mode:
            self.append_log("自动任务完成，GardenPilot 保持运行。")

    def on_failed(self, message: str, board: TaskBoard | None = None) -> None:
        if self.auto_mode and self._auto_sequence_active:
            self._auto_run_failed = True
        self.set_status("运行失败", board)
        self._append_schedule_log("失败：" + str(message))
        if not self.auto_mode:
            box = QMessageBox(
                QMessageBox.Critical,
                "GardenPilot",
                "运行失败：" + message,
                QMessageBox.Ok,
                self,
            )
            box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            box.setWindowModality(Qt.NonModal)
            box.setAttribute(Qt.WA_DeleteOnClose)
            box.show()
            box.raise_()
            box.activateWindow()

    @Slot(str)
    def _on_worker_log(self, message: str) -> None:
        self.append_log(message, self._active_worker_target)
        if self.report_recorder is not None:
            self.report_recorder.log(message)

    @Slot(str)
    def _on_worker_status(self, message: str) -> None:
        self.set_status(message, self._active_worker_target)

    @Slot(object)
    def _on_worker_preview(self, frame) -> None:
        if self.report_recorder is not None:
            self.report_recorder.frame(frame)
        self.show_frame(frame, self._active_worker_target)

    @Slot(str)
    def _on_worker_failed(self, message: str) -> None:
        self._run_failed = True
        if self.report_recorder is not None:
            self.report_recorder.add_issue("运行失败", message)
        self.on_failed(message, self._active_worker_target)

    @Slot()
    def _on_worker_finished(self) -> None:
        target = self._active_worker_target
        worker = self.worker
        stopped = bool(worker is not None and worker.stop_requested)
        self._active_worker_target = None
        self.on_finished(target, stopped=stopped)

    def _clear_worker_thread(self, thread) -> None:
        if self.thread is thread:
            self.thread = None
            self.worker = None

    def _clear_engine_thread(self, thread) -> None:
        if self.engine_thread is thread:
            self.engine_thread = None
            self.engine_worker = None

    def on_finished(self, board: TaskBoard | None = None, stopped: bool = False) -> None:
        target = board or self.run_board
        outcome = "stopped" if stopped else ("failed" if self._run_failed else "success")
        self._finish_report(outcome)
        _append_runtime_log(
            f"worker finished target={type(target).__name__ if target else '?'} stopped={stopped}"
        )
        if target is not None:
            target.set_running(False)
        for button in self.nav_buttons:
            button.setEnabled(True)
        self.run_board = None
        label = getattr(self, "_active_run_label", "任务")
        self._active_run_label = None
        self.set_status("已停止" if stopped else "已完成", target)
        self._append_schedule_log(f"运行结束：{label}")
        exit_game = self._run_exit_game
        self._run_exit_game = False
        if exit_game and not stopped:
            self.append_log("任务结束，正在关闭异环游戏和启动器…", target)
            def log_close(message: str) -> None:
                self.append_log(message, target)
                self._append_schedule_log(message)

            try:
                close_nte_session(log_close)
            except Exception as exc:  # noqa: BLE001 - closing is best effort
                self.append_log(f"关闭异环游戏/启动器失败：{exc}", target)
        if self.auto_mode and self._auto_sequence_active:
            if stopped:
                self._abort_auto_sequence()
            else:
                self._auto_plan_step_finished()
            return
        if self.auto_mode:
            self._release_auto_lock()
        if self.auto_mode and self.auto_exit:
            self.append_log("自动模式结束，准备退出。")
            QTimer.singleShot(600, self._request_quit)
        elif self.auto_mode:
            self.append_log("自动任务完成，GardenPilot 保持运行。")

    def _try_auto_lock(self) -> bool:
        """Acquire the cross-process lock or schedule a retry when waiting."""
        try:
            acquired = self._auto_lock.try_acquire()
        except Exception as exc:  # noqa: BLE001 - do not block a scheduled run
            self._auto_lock.release()
            self.append_log(f"自动模式：运行锁初始化失败，继续执行：{exc}")
            return True
        if acquired:
            if self._auto_waiting:
                self._auto_waiting = False
                self.append_log("自动模式：上一个任务已结束，开始本次任务。")
                self._append_schedule_log("上一个任务已结束，开始本次计划。")
            return True
        self._auto_lock.release()
        if not self.auto_wait_previous:
            self.append_log(
                "自动模式：另一个 GardenPilot 自动任务正在运行，本次跳过。"
                "如需排队执行，请新建计划并勾选「等待上一项任务完成」。"
            )
            self._append_schedule_log("另一个自动任务正在运行，本次计划跳过。")
            if self.auto_exit:
                QTimer.singleShot(600, self._request_quit)
            return False
        now = time.time()
        if now - self._auto_wait_logged >= 30.0:
            self.append_log("自动模式：等待上一个 GardenPilot 任务执行完毕…")
            self._append_schedule_log("等待上一个 GardenPilot 任务执行完毕…")
            self._auto_wait_logged = now
            self._auto_waiting = True
        if not self._auto_wait_scheduled:
            self._auto_wait_scheduled = True
            QTimer.singleShot(2000, self._auto_lock_retry)
        return False

    def _auto_lock_retry(self) -> None:
        self._auto_wait_scheduled = False
        self.start_auto()

    def _release_auto_lock(self) -> None:
        try:
            self._auto_lock.release()
        except Exception:
            pass

    def _build_auto_plans(self, keys: list[str]) -> list[tuple[str, list[str]]]:
        """Turn the ordered schedule keys into executable plan groups."""
        plans: list[tuple[str, list[str]]] = []
        pending = set(keys)
        seen: set[str] = set()
        try:
            extras = list(load_nte_settings().extra_tasks)
        except Exception:
            extras = []
        for key in keys:
            if not key or key in seen:
                continue
            if key == "daily":
                plans.append(("engine", ["daily"]))
                seen.add(key)
                continue
            if key == "nte_routine":
                group = ["nte_routine"]
                seen.add(key)
                for extra in extras:
                    if not extra or extra in seen or extra in pending:
                        continue
                    try:
                        if get_spec(extra).game != "nte":
                            continue
                    except KeyError:
                        continue
                    group.append(extra)
                    seen.add(extra)
                plans.append(("worker", group))
                continue
            plans.append(("worker", [key]))
            seen.add(key)
        return plans

    def _run_next_auto_plan(self) -> None:
        if not self._auto_sequence_active:
            return
        if not self._auto_plans:
            self._finish_auto_sequence()
            return
        kind, keys = self._auto_plans.pop(0)
        label = schedule_plan_name([keys[0]])
        self._active_auto_label = label
        if kind == "engine":
            if not self._background_run_active:
                self._show_nav("鸣潮")
                self._show_wuthering_tab(0)
            self.append_log("自动模式启动：" + label, self.boards.get("wuthering"))
            self._append_schedule_log(f"开始模块：{label}")
            QTimer.singleShot(300, self.start_daily)
            return
        for board in self.boards.values():
            board.select_only(keys)
        first_game = get_spec(keys[0]).game
        if not self._background_run_active:
            self._show_nav(get_game(first_game).name)
        if first_game == "wuthering":
            if not self._background_run_active:
                self._show_wuthering_tab(1)
            board = self.boards.get(first_game)
        else:
            board = self._nte_board_for_keys(keys)
            if not self._background_run_active and board in getattr(self, "nte_panels", ()):
                self._show_nte_tab(self.nte_panels.index(board))
        self.append_log("自动模式启动：" + label, board)
        self._append_schedule_log(f"开始模块：{label}")
        self.start(board, keys=keys)

    def _auto_plan_step_finished(self) -> None:
        if not self._auto_sequence_active:
            return
        label = getattr(self, "_active_auto_label", "当前模块")
        self._active_auto_label = None
        if self._auto_plans:
            self.append_log("自动模式：本项完成，1.2 秒后继续下一个计划。")
            self._append_schedule_log(f"完成模块：{label}，继续下一项。")
            QTimer.singleShot(1200, self._run_next_auto_plan)
            return
        self._append_schedule_log(f"完成模块：{label}")
        self._finish_auto_sequence()

    def _finish_auto_sequence(self) -> None:
        background = self._background_run_active
        if self.auto_keys and not self._auto_run_failed:
            self._mark_plan_done(self.auto_keys)
        elif self._auto_run_failed:
            self.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        self._auto_sequence_active = False
        self._auto_plans = []
        self._active_auto_label = None
        self._release_auto_lock()
        self._append_schedule_log("全部计划模块已完成。")
        if background:
            self._background_run_active = False
            self._background_plan_name = ""
            self._background_marker = ""
            self._auto_started = False
            self.auto_mode = False
            self.auto_exit = False
            if hasattr(self, "schedule_hint"):
                self.refresh_schedules()
            self.append_log("后台计划完成，GardenPilot 继续在托盘运行。")
            self._append_schedule_log("后台计划完成，继续在托盘运行。")
            return
        if self.auto_exit:
            self.append_log("自动模式结束，准备退出。")
            QTimer.singleShot(600, self._request_quit)
        else:
            self.append_log("自动任务完成，GardenPilot 保持运行。")

    def _abort_auto_sequence(self) -> None:
        if not self._auto_sequence_active:
            return
        background = self._background_run_active
        if self.auto_keys:
            # A user stop also counts as today's attempt so the background
            # dispatcher does not immediately restart the same plan.
            self._mark_plan_done(self.auto_keys)
        self._auto_sequence_active = False
        self._auto_plans = []
        self._active_auto_label = None
        self._background_run_active = False
        self._background_plan_name = ""
        self._background_marker = ""
        self._release_auto_lock()
        if hasattr(self, "schedule_hint"):
            self.refresh_schedules()
        self.append_log("自动模式已停止。")
        self._append_schedule_log("自动计划已停止，GardenPilot 保持运行。")
        if hasattr(self, "schedule_status"):
            self.schedule_status.setText("当前步骤：已停止")
        # A user stop must not inherit the schedule's -e exit flag.  Leaving
        # auto_exit set would close the app after the next manual run too.
        self.auto_mode = False
        self.auto_exit = False
        self._auto_started = False
        if background:
            self.append_log("后台计划已停止，继续在托盘运行。")

    def _begin_auto_sequence(self, keys: list[str], exit_after: bool) -> None:
        self.auto_keys = list(keys)
        self.auto_exit = bool(exit_after)
        self.auto_mode = True
        self._auto_run_failed = False
        self._auto_plans = self._build_auto_plans(list(self.auto_keys))
        if not self._auto_plans:
            self.append_log("自动模式：没有可执行的每日任务，跳过。")
            self._append_schedule_log("没有可执行的计划模块，跳过。")
            self._finish_auto_sequence()
            return
        self._auto_sequence_active = True
        sequence_text = " → ".join(
            schedule_plan_name([keys[0]]) for _kind, keys in self._auto_plans
        )
        self.append_log("自动模式顺序：" + sequence_text)
        self._append_schedule_log("计划模块：" + sequence_text)
        self._run_next_auto_plan()

    def start_auto(self) -> None:
        if self._auto_started:
            return
        if self.auto_keys and self._plan_done_recently(self.auto_keys):
            self.append_log("该计划刚执行过，跳过重复启动。")
            self._append_schedule_log("该计划刚执行过，跳过重复启动。")
            if self.auto_exit:
                QTimer.singleShot(600, self._request_quit)
            return
        if not self._try_auto_lock():
            return
        self._auto_started = True
        if not self.auto_keys:
            self.auto_keys = list(DEFAULT_TASKS)
        self._begin_auto_sequence(self.auto_keys, self.auto_exit)

    def _start_background_plan(
        self,
        keys: list[str],
        name: str,
        marker: str | None = None,
    ) -> bool:
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self.worker is not None
            or self.engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            return False
        if not self._try_auto_lock():
            now = time.time()
            if now - self._schedule_skip_logged_at >= 60.0:
                self._schedule_skip_logged_at = now
                self.append_log("后台计划：另一个 GardenPilot 任务正在运行，稍后重试。")
            return False
        self._background_run_active = True
        self._background_plan_name = name
        self._background_marker = marker or "_".join(str(key) for key in keys)
        self._auto_started = True
        self.auto_wait_previous = False
        self.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
        self._append_schedule_log(f"后台计划触发：{name}")
        self._begin_auto_sequence(keys, exit_after=False)
        return True

    def _nte_board_for_keys(self, keys) -> QWidget | None:
        panels = getattr(self, "nte_panels", None)
        if not panels:
            return self.boards.get("nte")
        if "nte_routine" in keys or any(
            key in NTE_DAILY_STEPS for key in keys if key != "nte_gift"
        ):
            return panels[0]
        if "nte_gift" in keys:
            return panels[1]
        return panels[2]

    def relaunch_as_admin(self) -> None:
        import ctypes

        executable = sys.executable
        if getattr(sys, "frozen", False):
            params = ""
            workdir = str(Path(executable).resolve().parent)
        else:
            params = f'"{Path(__file__).resolve()}"'
            workdir = str(GARDEN_DIR)
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, workdir, 1)
        if result > 32:
            self._force_quit = True
            self.close()

    def _request_quit(self) -> None:
        """Close the window and wait for workers before the process exits."""
        _append_runtime_log("quit requested")
        self._finish_report("stopped")
        self._force_quit = True
        self.close()

    def _ask_close_action(self) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("关闭 GardenPilot")
        box.setIcon(QMessageBox.Question)
        box.setText("要关闭 GardenPilot，还是缩小到系统托盘？")
        box.setInformativeText(
            "缩小到托盘后，正在运行的任务和计划任务会继续；"
            "右键托盘图标可以再次退出。"
        )
        tray_button = box.addButton("缩小到托盘", QMessageBox.AcceptRole)
        exit_button = box.addButton("退出 GardenPilot", QMessageBox.DestructiveRole)
        box.setDefaultButton(tray_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is tray_button:
            return "tray"
        if clicked is exit_button:
            return "exit"
        return "cancel"

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        _append_runtime_log("window close requested")
        app_instance = QApplication.instance()
        session_ending = bool(
            getattr(app_instance, "isSavingSession", lambda: False)()
        )
        action = "exit"
        if not self._force_quit and not session_ending:
            preferred = self.app_settings.close_action
            if self.tray is None:
                action = "exit"
            elif preferred == "tray":
                action = "tray"
            elif preferred == "ask" and not self.auto_mode:
                action = self._ask_close_action()
        if action == "cancel":
            event.ignore()
            return
        if action == "tray":
            event.ignore()
            self.hide()
            if not self._background_notice_shown:
                self._background_notice_shown = True
                self.tray.showMessage(
                    "GardenPilot",
                    "已最小化到托盘，后台运行继续；右键托盘图标可以退出。",
                    QSystemTrayIcon.Information,
                    3000,
                )
            return
        self._release_auto_lock()
        self._finish_report("stopped")
        if self.worker is not None:
            self.worker.stop()
        if self.thread is not None:
            self.thread.quit()
            if not self.thread.wait(15000):
                _append_runtime_log("worker thread did not stop within 15s")
                event.ignore()
                return
        if self.engine_worker is not None:
            self.engine_worker.stop()
        if self.engine_thread is not None:
            self.engine_thread.quit()
            if not self.engine_thread.wait(15000):
                _append_runtime_log("engine thread did not stop within 15s")
                event.ignore()
                return
        if self.nte_launch_worker is not None:
            self.nte_launch_worker.stop()
        if self.nte_launch_thread is not None:
            self.nte_launch_thread.quit()
            if not self.nte_launch_thread.wait(15000):
                _append_runtime_log("launcher thread did not stop within 15s")
                event.ignore()
                return
        if self.diagnostics_thread is not None:
            self.diagnostics_thread.quit()
            self.diagnostics_thread.wait(3000)
        if self.hotkey_manager is not None:
            self.hotkey_manager.dispose()
            self.hotkey_manager = None
        if self.tray is not None:
            self.tray.hide()
        event.accept()
        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.quit()
        super().closeEvent(event)

    # ------------------------------------------------------------- schedules
    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _load_plans_or_migrate(self) -> list[Plan]:
        if not PLANS_PATH.exists():
            try:
                rows = self.scheduler.list()
            except SchedulerError:
                rows = None
            if rows is not None:
                migrated = [
                    plan_from_windows_task(row) for row in rows if row.task_keys
                ]
                save_plans(migrated)
        plans = load_plans()
        changed = False
        for plan in plans:
            if not plan.windows_trigger and not plan.windows_task_name:
                continue
            if plan.windows_task_name:
                try:
                    self.scheduler.set_enabled(plan.windows_task_name, False)
                except SchedulerError:
                    pass
            plan.windows_trigger = False
            plan.windows_time = ""
            plan.windows_task_name = ""
            changed = True
        if changed:
            save_plans(plans)
        return plans

    def refresh_schedules(self) -> None:
        error_text = ""
        try:
            plans = self._load_plans_or_migrate()
        except Exception as exc:  # noqa: BLE001 - surfaced in the hint
            plans = []
            error_text = str(exc)
        self.plans = plans
        self.schedule_rows = plans
        self._rebuild_schedule_cards(plans)
        self._rebuild_schedule_times(plans)
        daily = sum(1 for plan in plans if not plan.weekly)
        weekly = sum(1 for plan in plans if plan.weekly)
        if error_text:
            self.schedule_hint.setText(error_text)
        elif not plans:
            self.schedule_hint.setText(
                "暂无启动时间。点击右上角「新建每日计划」或「新建每周计划」。"
            )
        else:
            self.schedule_hint.setText(
                f"每日 {daily} 个 · 每周 {weekly} 个计划。"
            )

    @staticmethod
    def _plan_groups(plans: list[Plan]):
        return (
            sorted(
                [plan for plan in plans if not plan.weekly],
                key=lambda plan: (plan.time_text, plan.name),
            ),
            sorted(
                [plan for plan in plans if plan.weekly],
                key=lambda plan: (plan.time_text, plan.name),
            ),
        )

    def _rebuild_schedule_cards(self, plans: list[Plan]) -> None:
        self._clear_layout(self.schedule_cards_layout)
        self._schedule_cards = []
        selected = getattr(self, "_selected_schedule_id", "")
        if not plans:
            empty = QFrame()
            empty.setObjectName("panel")
            empty_layout = QVBoxLayout(empty)
            empty_layout.setContentsMargins(18, 22, 18, 22)
            empty_layout.setSpacing(6)
            title = QLabel("还没有计划")
            title.setObjectName("sectionTitle")
            empty_layout.addWidget(title)
            hint = QLabel("点击右上角「新建每日计划」或「新建每周计划」，再把任务卡片挂到下面。")
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            empty_layout.addWidget(hint)
            self.schedule_cards_layout.addWidget(empty)
        else:
            for label, group in zip(("每日计划", "每周计划"), self._plan_groups(plans)):
                header = QLabel(f"{label} · {len(group)}")
                header.setObjectName("scheduleSection")
                self.schedule_cards_layout.addWidget(header)
                if not group:
                    empty = QLabel("暂无")
                    empty.setObjectName("hint")
                    empty.setContentsMargins(4, 0, 0, 2)
                    self.schedule_cards_layout.addWidget(empty)
                    continue
                for plan in group:
                    running = bool(
                        self._background_run_active
                        and getattr(self, "_background_marker", "") == plan.id
                    )
                    done_today = self._plan_done_today(
                        plan.id
                    ) or self._plan_done_today(plan.task_keys)
                    card = ScheduleCard(
                        plan,
                        latest_plan_result(plan.task_keys),
                        running=running,
                        done_today=done_today,
                    )
                    card.run_requested.connect(self.run_schedule)
                    card.edit_requested.connect(self.edit_schedule)
                    card.toggle_requested.connect(self.toggle_schedule)
                    card.delete_requested.connect(self.delete_schedule)
                    card.report_requested.connect(self._open_schedule_report)
                    card.module_add_requested.connect(self._add_schedule_module)
                    card.module_remove_requested.connect(self._remove_schedule_module)
                    card.selected.connect(self._select_schedule_card)
                    card.set_selected(plan.id == selected)
                    self.schedule_cards_layout.addWidget(card)
                    self._schedule_cards.append(card)
        self.schedule_cards_layout.addStretch(1)

    def _rebuild_schedule_times(self, plans: list[Plan]) -> None:
        self._clear_layout(self.schedule_time_layout)
        if not plans:
            empty = QLabel("暂无计划执行时间。")
            empty.setObjectName("hint")
            self.schedule_time_layout.addWidget(empty)
            self.schedule_time_layout.addStretch(1)
            return
        for label, group in zip(("每日", "每周"), self._plan_groups(plans)):
            header = QLabel(label)
            header.setObjectName("scheduleSection")
            self.schedule_time_layout.addWidget(header)
            if not group:
                empty = QLabel("暂无")
                empty.setObjectName("hint")
                self.schedule_time_layout.addWidget(empty)
                continue
            for plan in group:
                line = QWidget()
                line_layout = QHBoxLayout(line)
                line_layout.setContentsMargins(0, 2, 0, 2)
                line_layout.setSpacing(10)
                time_label = QLabel(plan.time_text)
                time_label.setObjectName("scheduleTimeSmall")
                time_label.setFixedWidth(58)
                line_layout.addWidget(time_label)
                repeat = QLabel(plan.repeat_text)
                repeat.setObjectName("scheduleMeta")
                repeat.setMinimumWidth(112)
                line_layout.addWidget(repeat)
                name = QLabel(plan.name)
                name.setObjectName("scheduleMeta")
                name.setToolTip(plan.sequence_text)
                line_layout.addWidget(name, 1)
                if not plan.enabled:
                    state = QLabel("已停用")
                    state.setObjectName("hint")
                    line_layout.addWidget(state)
                self.schedule_time_layout.addWidget(line)
        self.schedule_time_layout.addStretch(1)

    def _select_schedule_card(self, plan: Plan) -> None:
        self._selected_schedule_id = plan.id
        for card in self._schedule_cards:
            card.set_selected(card.row.id == plan.id)

    def _add_schedule_module(self, plan: Plan, key: str) -> None:
        allowed = {item[0] for item in schedule_modules_for(plan.repeat)}
        if key not in allowed or key in plan.task_keys:
            return
        plan.task_keys.append(key)
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」添加任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()

    def _remove_schedule_module(self, plan: Plan, key: str) -> None:
        if key not in plan.task_keys:
            return
        plan.task_keys.remove(key)
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」移除任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()

    def _open_schedule_report(self, plan: Plan) -> None:
        entry = latest_plan_result(plan.task_keys)
        path = str((entry or {}).get("report_path") or "")
        if not path:
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def selected_schedule(self) -> Plan | None:
        for plan in self.plans:
            if plan.id == getattr(self, "_selected_schedule_id", ""):
                return plan
        return None

    def create_schedule(self, repeat: str | None = None) -> None:
        dialog = ScheduleDialog(self, repeat=repeat)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if "daily" in values["tasks"]:
            save_daily_settings(self._daily_settings_from_ui())
        if "nte_routine" in values["tasks"]:
            routine_page = getattr(self, "nte_panels", [None])[0]
            try:
                routine_page._save()
            except Exception:
                pass
        plans = load_plans()
        values["name"] = unique_plan_name(plans, values["name"])
        plan = Plan(
            id=new_plan_id(),
            name=values["name"],
            time_text=values["time"],
            repeat=values["repeat"],
            days=list(values["days"]),
            task_keys=list(values["tasks"]),
            enabled=True,
            timeout_hours=int(values["timeout_hours"]),
            exit_after=bool(values["exit_after"]),
            wait_previous=bool(values["wait_previous"]),
        )
        upsert_plan(plan)
        self.append_log(
            f"已创建计划「{plan.name}」{plan.repeat_text} {plan.time_text}"
        )
        self.refresh_schedules()

    def edit_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        dialog = ScheduleDialog(self, plan=plan)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        plans = load_plans()
        if values["name"] != plan.name:
            values["name"] = unique_plan_name(
                [item for item in plans if item.id != plan.id], values["name"]
            )
        plan.name = values["name"]
        plan.time_text = values["time"]
        plan.repeat = values["repeat"]
        plan.days = list(values["days"])
        plan.task_keys = list(values["tasks"])
        plan.timeout_hours = int(values["timeout_hours"])
        plan.exit_after = bool(values["exit_after"])
        plan.wait_previous = bool(values["wait_previous"])
        if plan.windows_task_name:
            try:
                self.scheduler.set_enabled(plan.windows_task_name, False)
            except SchedulerError:
                pass
        plan.windows_trigger = False
        plan.windows_time = ""
        plan.windows_task_name = ""
        upsert_plan(plan)
        self.append_log(f"已更新计划「{plan.name}」{plan.repeat_text} {plan.time_text}")
        self.refresh_schedules()

    def delete_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        message = f"确定删除「{plan.name}」？"
        if plan.windows_task_name:
            message += " 同时会删除对应的 Windows 计划任务。"
        confirm = QMessageBox.question(
            self, "删除计划", message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return
        if plan.windows_task_name:
            try:
                self.scheduler.delete(plan.windows_task_name)
            except SchedulerError as exc:
                self.append_log(f"Windows 计划任务删除失败：{exc}")
        delete_plan(plan.id)
        self.append_log(f"已删除计划「{plan.name}」")
        self.refresh_schedules()

    def toggle_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        plan.enabled = not plan.enabled
        upsert_plan(plan)
        if plan.windows_task_name:
            try:
                self.scheduler.set_enabled(plan.windows_task_name, plan.enabled)
            except SchedulerError as exc:
                self.append_log(f"Windows 触发器状态更新失败：{exc}")
        self.append_log(f"已{'启用' if plan.enabled else '停用'}计划「{plan.name}」")
        self.refresh_schedules()

    def run_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        if not plan.task_keys:
            QMessageBox.warning(self, "计划", "这个计划还没有模块。")
            return
        if self._start_background_plan(
            plan.task_keys,
            plan.name,
            marker=plan.id,
        ):
            self.append_log(f"立即运行计划「{plan.name}」（{plan.sequence_text}）")
            QTimer.singleShot(300, self.refresh_schedules)
        else:
            QMessageBox.information(
                self, "计划", "已有任务在运行，请等当前任务结束后再运行。"
            )


def is_admin() -> bool:
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _launch_options() -> tuple[bool, list[str], bool, bool]:
    auto = "--auto" in sys.argv
    exit_after = "-e" in sys.argv or "--exit" in sys.argv
    wait_previous = "--wait-prev" in sys.argv
    keys = list(DEFAULT_TASKS)
    if "--tasks" in sys.argv:
        index = sys.argv.index("--tasks")
        if index + 1 < len(sys.argv):
            keys = [key for key in sys.argv[index + 1].split(",") if key]
    return auto, keys, exit_after, wait_previous


class _NullStream:
    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


def main() -> int:
    if "--selftest" in sys.argv:
        return run_environment_check()
    _setup_runtime_logging()
    if sys.stdout is None:
        sys.stdout = _NullStream()
    if sys.stderr is None:
        sys.stderr = _NullStream()
    enable_dpi_awareness()
    app = QApplication(sys.argv)
    try:
        from garden_pilot.nte.combat_runner import (
            prime_combat_runtime,
            shutdown_combat_runtime,
        )

        prime_combat_runtime()
        app.aboutToQuit.connect(shutdown_combat_runtime)
    except Exception:
        traceback.print_exc()
    app.setApplicationName("GardenPilot")
    font = QFont("Microsoft YaHei UI", 10)
    app.setFont(font)
    app.setStyleSheet(STYLE)
    window = GardenWindow()
    auto, keys, exit_after, wait_previous = _launch_options()
    background = "--background" in sys.argv or "--tray" in sys.argv
    window.auto_mode = auto
    window.auto_exit = exit_after
    window.auto_wait_previous = wait_previous
    window.auto_keys = keys
    if background and window.tray is not None:
        window._hotkeys_ready = True
        QTimer.singleShot(0, window._apply_saved_hotkeys)
        _append_runtime_log("startup in background/tray mode")
    else:
        window.show()
    if auto:
        QTimer.singleShot(1200, window.start_auto)
    return app.exec()


def run_environment_check() -> int:
    """Write a small readiness report next to the exe and exit."""
    lines: list[str] = []
    try:
        templates = TemplateSet(TEMPLATE_DIR)
        lines.append(f"templates={len(templates.names())}")
        lines.append(f"garden_templates={sum(1 for n in templates.names() if n.startswith('garden_'))}")
        lines.append(f"tasks={','.join(spec.key for spec in TASK_SPECS)}")
        from garden_pilot.ocr import TextRecognizer

        recognizer = TextRecognizer()
        sample = np.full((120, 320, 3), 240, dtype=np.uint8)
        result = recognizer.texts(sample)
        lines.append(f"ocr_ok=True ocr_texts={result}")
        status = 0
    except Exception as exc:  # noqa: BLE001 - reported in the file
        lines.append("error=" + str(exc))
        lines.append(traceback.format_exc())
        status = 1
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / "selftest.txt").write_text("\n".join(lines), encoding="utf-8")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
