"""GardenPilot desktop launcher."""

from __future__ import annotations

import atexit
import faulthandler
import json
import os
import sys
import threading
import time
import traceback
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PySide6.QtCore import (
    QMimeData,
    QObject,
    QProcess,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QThread,
    QTime,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QDrag,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPalette,
    QPen,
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
from garden_pilot.run_hud import HudRow, RunHud, hud_group_rows
from garden_pilot.ui_common import (
    HarvestCard,
    TaskBoard,
    WeeklyTasksPage,
    append_log_line,
    is_admin,
    repolish as _repolish,
)
from garden_pilot.ui_rail import RailGardenArt
from garden_pilot.ww import save_settings as save_daily_settings
from garden_pilot.ww.runtime import WwEngineController, launch_ww_engine
from garden_pilot.ww.ui import WwPage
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
from garden_pilot.games import WW, get_game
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
from garden_pilot.modules import REGISTRY
from garden_pilot.notifications import (
    ServerChanSettings,
    load_settings as load_serverchan_settings,
    save_settings as save_serverchan_settings,
    send_serverchan,
    send_test as send_serverchan_test,
    should_notify as should_send_serverchan,
    validate_api_url as validate_serverchan_url,
)
from garden_pilot.paths import ASSETS_DIR, CONFIG_DIR, ICON_PATH, LOG_DIR, TEMPLATE_DIR
from garden_pilot.ui_theme import BRAND, GAME_SIGNAL, game_signal, app_qss
from garden_pilot.plans import (
    PLANS_PATH,
    OneOffPlan,
    Plan,
    delete_one_off_plan,
    delete_plan,
    load_one_off_plans,
    load_plans,
    new_one_off_id,
    new_plan_id,
    normalize_plan_keys,
    one_off_games_on,
    plan_from_windows_task,
    save_plans,
    split_plan_lanes,
    strip_one_off_games,
    task_lane,
    unique_plan_name,
    upsert_one_off_plan,
    upsert_plan,
)
from garden_pilot.scheduler import (
    AUTOSTART_TASK_NAME,
    SchedulerError,
    TaskScheduler,
    WAKE_TASK_NAME,
)
from garden_pilot.tasks import (
    DEFAULT_TASKS,
    SCHEDULE_MODULES,
    TASK_SPECS,
    build_task,
    get_spec,
    group_by_game,
    group_task_keys,
    notification_task_label,
    report_task_label,
    schedule_plan_name,
    task_names,
)
from garden_pilot.nte import gifts as gift_profiles
from garden_pilot.nte.launcher import close_nte_session
from garden_pilot.nte.runtime import NteLaunchWorker, launch_nte_thread
from garden_pilot.nte.ui import (
    GiftEditorWidget,
    GiftNameWorker,
    GiftPriorityCard,
    GiftSlotDialog,
    NTE_DAILY_ORDER,
    NTE_DAILY_STEPS,
    NTE_EXTRA_TASKS,
    NteDailyPage,
    NteGiftPanel,
    NtePage,
    NteWeeklyPage,
)
from garden_pilot.dna.ui import (
    DnaDailyOptions,
    DnaDailyRunPage,
    DnaPage,
    DnaTaskPage,
    DnaWeeklyPage,
)
from garden_pilot.runlock import AutoRunLock, SingleInstance
from garden_pilot.run_reports import (
    DAILY_TASK_KEYS,
    REPORT_ROOT,
    RunReportRecorder,
    build_daily_report,
    entry_display_label,
    latest_plan_result,
    latest_task_result,
    load_history,
    logical_day,
    open_daily_report,
    open_report,
    open_report_folder,
    prune_logs,
    prune_reports,
)
from garden_pilot.session import close_game_session
from garden_pilot.nte.settings import (
    NteSettings,
    active_nte_extras,
    load_settings as load_nte_settings,
    pilgrimage_target_options,
    save_settings as save_nte_settings,
)
from garden_pilot.window import (
    enable_dpi_awareness,
    ensure_game_window_size,
    find_game_window,
)

from run_garden import HCENTER_FEATURES, VCENTER_FEATURES
from garden_pilot.ui_logs import LOG_SOURCES, LogsPage
from garden_pilot.ui_reports import ReportsPage
from garden_pilot.ui_schedule import (
    ModuleChip,
    ModuleLink,
    OneOffDialog,
    ScheduleCard,
    ScheduleDialog,
)
from garden_pilot.ui_settings import HotkeyEdit, SettingsPage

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


STYLE = app_qss()


_TEMPLATE_CACHE: dict = {}
_TEMPLATE_CACHE_LOCK = threading.Lock()


def load_templates(game):
    """Templates are optional per module; missing folders just skip them.

    The TemplateSet is a static resource, so each (game, screen) is built once
    per process and shared by later runs.
    """
    cache_key = (str(game.key), tuple(game.screen))
    with _TEMPLATE_CACHE_LOCK:
        if cache_key in _TEMPLATE_CACHE:
            return _TEMPLATE_CACHE[cache_key]
        if game.key == "wuthering":
            templates = TemplateSet(
                TEMPLATE_DIR,
                screen=game.screen,
                hcenter=HCENTER_FEATURES,
                vcenter=VCENTER_FEATURES,
            )
        else:
            folder = TEMPLATE_DIR / game.key
            if not folder.is_dir():
                templates = None
            else:
                try:
                    templates = TemplateSet(folder, screen=game.screen)
                except Exception:  # noqa: BLE001 - a broken template folder must not block OCR tasks
                    templates = None
        _TEMPLATE_CACHE[cache_key] = templates
        return templates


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
        self.current_key = ""
        self.stop_requested = False

    def stop(self) -> None:
        self.stop_requested = True
        if self.runner is not None:
            self.runner.stop_requested = True

    @Slot()
    def run(self) -> None:
        captures = []
        failures: list[str] = []
        fatal_error = False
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
                module = REGISTRY.get(game_key)
                if getattr(module, "owns_game_session", False):
                    for key in keys:
                        if self.stop_requested:
                            raise StopRequested()
                        spec = get_spec(key)
                        runner = build_task(
                            key,
                            templates=None,
                            capture=None,
                            game_input=None,
                            ocr=None,
                            on_log=self.log.emit,
                            on_status=self.status.emit,
                            on_frame=self.preview.emit,
                        )
                        self.runner = runner
                        self.current_key = key
                        self.log.emit(f"开始任务：{spec.name}")
                        try:
                            runner.run()
                        except StopRequested:
                            raise
                        except Exception as exc:  # noqa: BLE001 - keep the queue moving
                            message = f"{spec.name}失败：{exc}"
                            self.log.emit("错误：" + message)
                            traceback.print_exc()
                            failures.append(message)
                        else:
                            self.log.emit(f"任务结束：{spec.name}")
                        finally:
                            self.runner = None
                    continue
                game = get_game(game_key)
                window = find_game_window(game)
                if window is None:
                    raise RuntimeError(f"没有找到{game.name}窗口，请先启动游戏")
                if game_key in ("nte", "wuthering"):
                    ensure_game_window_size(game, self.log.emit)
                    window = find_game_window(game) or window
                templates = load_templates(game)
                capture, backend = create_capture(window, screen=game.screen)
                captures.append(capture)
                self.log.emit(f"{game.name}：截图方式 {backend}")
                if game_key == "nte" and backend != "WGC":
                    self.log.emit(
                        "警告：异环客户端以管理员权限运行，当前抓图回退到桌面捕获；"
                        "请以管理员身份重启 GardenPilot，否则自动登录和后台点击可能失效。"
                    )
                background_input = GameInput(
                    window.hwnd,
                    window.client_rect,
                    use_foreground=False,
                )
                foreground_input = None
                for key in keys:
                    if self.stop_requested:
                        raise StopRequested()
                    spec = get_spec(key)
                    task_foreground = bool(
                        self.foreground
                        or game.foreground_default
                        or spec.requires_foreground
                    )
                    if task_foreground:
                        if foreground_input is None:
                            foreground_input = GameInput(
                                window.hwnd,
                                window.client_rect,
                                use_foreground=True,
                            )
                        task_input = foreground_input
                    else:
                        task_input = background_input
                    task_ocr = ocr if (self.use_ocr or spec.requires_ocr) else None
                    runner = build_task(
                        key,
                        templates=templates,
                        capture=capture,
                        game_input=task_input,
                        ocr=task_ocr,
                        on_log=self.log.emit,
                        on_status=self.status.emit,
                        on_frame=self.preview.emit,
                    )
                    self.runner = runner
                    self.current_key = key
                    self.log.emit(f"开始任务：{spec.name}")
                    try:
                        runner.run()
                    except StopRequested:
                        raise
                    except Exception as exc:  # noqa: BLE001 - keep the queue moving
                        message = f"{spec.name}失败：{exc}"
                        self.log.emit("错误：" + message)
                        traceback.print_exc()
                        failures.append(message)
                    else:
                        self.log.emit(f"任务结束：{spec.name}")
                    finally:
                        self.runner = None
        except StopRequested:
            self.log.emit("已停止")
            self.status.emit("已停止")
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            fatal_error = True
            self.log.emit("错误：" + str(exc))
            traceback.print_exc()
            self.failed.emit(str(exc))
        finally:
            for capture in captures:
                capture.close()
            self.runner = None
            self.current_key = ""
            if failures and not self.stop_requested and not fatal_error:
                self.failed.emit("；".join(failures))
            self.finished.emit()


class DiagnosticsWorker(QObject):
    finished = Signal(object)

    @Slot()
    def run(self) -> None:
        try:
            checks = collect_diagnostics()
        except Exception as exc:  # noqa: BLE001 - surfaced in the viewer
            checks = [CheckResult("诊断", "error", f"检查失败：{exc}")]
        self.finished.emit(checks)


class NotificationBridge(QObject):
    """Marshal notification results from a daemon thread to the GUI thread."""

    result = Signal(str, bool, str)


class BackgroundTask(QObject):
    """在后台线程执行阻塞操作；日志、结果与异常排队回到 GUI 线程再分发。"""

    log = Signal(str)
    result = Signal(object)
    error = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._on_log = None
        self._on_result = None
        self._on_error = None
        self._finished = False
        self.log.connect(self._deliver_log, Qt.QueuedConnection)
        self.result.connect(self._deliver_result, Qt.QueuedConnection)
        self.error.connect(self._deliver_error, Qt.QueuedConnection)

    def start(self, work, on_log=None, on_result=None, on_error=None) -> "BackgroundTask":
        """Run ``work(log_cb)`` in a daemon thread and report back on the GUI thread."""
        self._on_log = on_log
        self._on_result = on_result
        self._on_error = on_error

        def runner() -> None:
            try:
                value = work(self.log.emit)
            except Exception as exc:  # noqa: BLE001 - surfaced on the GUI thread
                self.error.emit(str(exc))
                return
            self.result.emit(value)

        threading.Thread(target=runner, name="garden-background", daemon=True).start()
        return self

    @Slot(str)
    def _deliver_log(self, message: str) -> None:
        if self._on_log is not None:
            self._on_log(message)

    @Slot(object)
    def _deliver_result(self, value) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self._on_result is not None:
                self._on_result(value)
        finally:
            self.deleteLater()

    @Slot(str)
    def _deliver_error(self, message: str) -> None:
        if self._finished:
            return
        self._finished = True
        try:
            if self._on_error is not None:
                self._on_error(message)
        finally:
            self.deleteLater()


class AutoLaneCallbacks(QObject):
    """Forward signals from one parallel-lane worker to the GUI thread."""

    def __init__(self, window, lane_id: str) -> None:
        super().__init__(window)
        self._window = window
        self._lane_id = lane_id

    @Slot(str)
    def worker_log(self, message: str) -> None:
        self._window._on_lane_worker_log(self._lane_id, message)

    @Slot(str)
    def worker_status(self, message: str) -> None:
        self._window._on_lane_worker_status(self._lane_id, message)

    @Slot(object)
    def worker_preview(self, frame) -> None:
        self._window._on_lane_worker_preview(self._lane_id, frame)

    @Slot(str)
    def worker_failed(self, message: str) -> None:
        self._window._on_lane_worker_failed(self._lane_id, message)

    @Slot()
    def worker_finished(self) -> None:
        self._window._on_lane_worker_finished(self._lane_id)

    @Slot(str)
    def ww_log(self, message: str) -> None:
        self._window._on_lane_ww_log(self._lane_id, message)

    @Slot(bool)
    def ww_finished(self, ok: bool) -> None:
        self._window._on_lane_ww_finished(self._lane_id, ok)

    @Slot(str)
    def launch_log(self, message: str) -> None:
        self._window._on_lane_launch_log(self._lane_id, message)

    @Slot(bool)
    def launch_finished(self, ok: bool) -> None:
        self._window._on_lane_launch_finished(self._lane_id, ok)


class AutoLaneState:
    """Mutable state for one lane inside a parallel plan run."""

    def __init__(
        self,
        lane_id: str,
        label: str,
        task_keys: list[str],
        groups: list[tuple[str, list[str]]],
    ) -> None:
        self.lane_id = lane_id
        self.label = label
        self.task_keys = list(task_keys)
        self.groups = list(groups)
        self.current_kind = ""
        self.current_keys: list[str] = []
        self.active_label = ""
        self.active_game = ""
        self.active_kind = ""  # worker_starting/worker/nte_launch/ww_starting/ww_engine
        self.thread = None
        self.worker = None
        self.callbacks: AutoLaneCallbacks | None = None
        self.target = None
        self.recorder: RunReportRecorder | None = None
        self.run_exit_game = False
        self.summaries: list[dict] = []
        self.error = ""
        self.failed = False
        self.step_failed = False
        self.step_error = ""
        self.last_status = ""
        self.stopping = False
        self.done = False
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")


class ParallelAutoRun:
    """Coordinator state for one cloud + client parallel plan."""

    def __init__(
        self,
        plan_name: str,
        marker: str,
        auto_keys: list[str],
        lanes: list[AutoLaneState],
    ) -> None:
        self.plan_name = plan_name
        self.marker = marker
        self.auto_keys = list(auto_keys)
        self.lanes = {lane.lane_id: lane for lane in lanes}
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self.started_dt = datetime.now()
        self.aborted = False
        self.finished = False
        self.finalized = False


def _notification_failure_flow(error: str, fallback: str = "") -> str:
    """Extract the failed flow from a worker error message."""
    text = str(error or "").strip()
    if not text:
        return fallback
    for marker in ("失败：", "未完成："):
        if marker in text:
            text = text.rsplit(marker, 1)[1]
            break
    for separator in ("，", "；", "。", "\n"):
        text = text.split(separator, 1)[0]
    for suffix in ("任务未完成", "未完成", "运行超时", "失败"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
            break
    text = text.strip()
    if not text or "引擎返回" in text:
        return fallback
    return text


def _notification_failure_flows(error: str, fallback: str = "") -> str:
    """Extract all failed flows from one or more ``；``-joined messages."""
    flows: list[str] = []
    for part in str(error or "").replace(";", "；").split("；"):
        flow = _notification_failure_flow(part, "")
        if flow and flow not in flows:
            flows.append(flow)
    return "、".join(flows) or fallback


def _task_result_entry(item: dict) -> dict | None:
    """Per-plan-step result used by notification task lines."""
    tasks = item.get("tasks")
    name = ""
    if isinstance(tasks, (list, tuple)):
        name = "、".join(str(part) for part in tasks if part)
    elif tasks:
        name = str(tasks)
    if not name.strip():
        name = str(item.get("module") or item.get("label") or "").strip()
    name = name.strip()
    if not name:
        return None
    return {
        "name": name,
        "outcome": str(item.get("outcome") or "").strip(),
        "flow": str(item.get("flow") or "").strip(),
        "error": str(item.get("error") or "").strip(),
    }


def _signal_dot_icon(color: str, diameter: int = 8) -> QIcon:
    """Antialiased round game signal dot for the rail navigation."""
    scale = 2
    pixmap = QPixmap(diameter * scale, diameter * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(scale)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(0.0, 0.0, float(diameter), float(diameter))
    painter.end()
    return QIcon(pixmap)


def _emblem_pixmap(size: int = 30) -> QPixmap:
    """Garden sprout emblem shown at the top of the rail."""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(scale)
    try:
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(str(ASSETS_DIR / "emblem.svg"))
        if renderer.isValid():
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            renderer.render(painter, QRect(0, 0, size, size))
            painter.end()
            return pixmap
    except Exception:
        pass
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(BRAND))
    painter.drawRoundedRect(QRect(0, 0, size, size), 9, 9)
    painter.end()
    return pixmap


class GardenWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("GardenPilot · 二游自动化小助手")
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            default_width = min(1240, max(1180, available.width() - 120))
            default_height = min(760, max(720, available.height() - 100))
            self.resize(
                min(default_width, available.width()),
                min(default_height, available.height()),
            )
        else:
            self.resize(1240, 760)
        self.setMinimumSize(QSize(1180, 720))
        icon_path = ICON_PATH
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.app_settings = load_app_settings()
        self.serverchan_settings = load_serverchan_settings()
        self._notification_bridge = NotificationBridge(self)
        self._notification_bridge.result.connect(self._on_notification_result)
        self._auto_summaries: list[dict] = []
        self._auto_started_at = ""
        self._auto_error = ""
        self._serverchan_pending = 0
        self._quit_after_notifications = False
        self._force_quit = False
        self._restart_pending = False
        self._restart_requested = False
        self.tray: QSystemTrayIcon | None = None
        self._background_notice_shown = False
        self._background_run_active = False
        self._background_plan_name = ""
        self._auto_run_failed = False
        self._schedule_seen: set[str] = set()
        self._schedule_queue: list[Plan] = []
        self._parallel_run: ParallelAutoRun | None = None
        self._parallel_statuses: dict[str, str] = {}
        self._schedule_skip_logged_at = 0.0
        self._wake_signature = None
        self._wake_sync_failed_at = 0.0
        self._legacy_tasks_checked = False
        self._wake_sync_running = False
        self._wake_sync_dirty = False
        self._wake_sync_timer: QTimer | None = None
        self.thread: QThread | None = None
        self.worker: Worker | None = None
        self._active_worker_target = None
        self.ww_engine_controller = WwEngineController(self)
        self.diagnostics_thread: QThread | None = None
        self.diagnostics_worker: DiagnosticsWorker | None = None
        self._diagnostics_results: list[CheckResult] = []
        self.active_ww_engine_status_label = None
        self.nte_launch_thread: QThread | None = None
        self.nte_launch_worker: NteLaunchWorker | None = None
        self._nte_launch_target = None
        self._nte_launch_keys: list[str] = []
        self.active_ww_engine_log: QPlainTextEdit | None = None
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
        self._active_auto_step: tuple[str, list[str]] | None = None
        self._auto_sequence_active = False
        self._active_auto_game = ""
        self._auto_advance_pending = False
        self._auto_advance_attempts = 0
        self._auto_advance_logged = False
        self._auto_release_pending = False
        self._lane_release_pending: set[str] = set()
        self._pending_closes = 0
        self._after_close_callbacks: list = []
        self._reports_refresh_pending = False
        self.reports_page = None
        self._run_exit_game = False
        self.report_recorder: RunReportRecorder | None = None
        self._run_failed = False
        self._last_run_error = ""
        self._last_report_path = ""
        self._last_run_summary: dict = {}
        self._last_game_key = "wuthering"
        self._run_hud: RunHud | None = None
        self._run_hud_was_active = False
        self._run_hud_snoozed = False
        self._run_hud_stop_requested = False
        self._run_hud_linger_until = 0.0
        self._run_hud_final: dict | None = None
        self._run_hud_last_snapshot: dict | None = None
        self._run_hud_passthrough = False
        self._active_ww_engine_label = ""
        self._hotkeys_ready = False
        self.hotkey_settings = load_hotkey_settings()
        self.hotkey_manager: GlobalHotkeyManager | None = None
        self._build_ui()
        self._setup_hotkeys()
        self._setup_tray()
        self._setup_schedule_timer()
        self._run_indicator_timer = QTimer(self)
        self._run_indicator_timer.setInterval(600)
        self._run_indicator_timer.timeout.connect(self._refresh_run_indicators)
        self._run_indicator_timer.start()
        self.show_page(self._page_index.get("schedule", 0))
        self.refresh_window_label()
        self.refresh_schedules()
        QTimer.singleShot(0, self._refresh_task_statuses)
        QTimer.singleShot(0, self._refresh_run_indicators)
        QTimer.singleShot(2000, self._prune_logs_async)
        if not is_admin():
            self.append_log(
                "提示：当前未以管理员身份运行。若游戏以管理员权限启动，截图会失效并一直等待大世界。"
            )

    @property
    def ww_engine_worker(self):
        return self.ww_engine_controller.worker

    @property
    def ww_engine_thread(self):
        return self.ww_engine_controller.thread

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
        rail_outer = QVBoxLayout(rail)
        rail_outer.setContentsMargins(0, 0, 0, 0)
        rail_outer.setSpacing(0)
        rail_top = QWidget()
        rail_top.setObjectName("railTop")
        rail_layout = QVBoxLayout(rail_top)
        rail_layout.setContentsMargins(16, 20, 16, 0)
        rail_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        emblem = QLabel()
        emblem.setObjectName("brandEmblem")
        emblem.setFixedSize(30, 30)
        emblem.setPixmap(_emblem_pixmap(30))
        brand_row.addWidget(emblem)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand = QLabel("GardenPilot")
        brand.setObjectName("brand")
        brand_text.addWidget(brand)
        brand_sub = QLabel("二游自动化小助手")
        brand_sub.setObjectName("brandSub")
        brand_text.addWidget(brand_sub)
        brand_row.addLayout(brand_text, 1)
        rail_layout.addLayout(brand_row)
        rail_layout.addSpacing(22)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        self.game_modules = {module.key: module for module in REGISTRY.modules}
        self.page_entries = [("schedule", "计划任务")]
        self.page_entries.extend(
            (module.key, module.profile.name) for module in REGISTRY.modules
        )
        self.page_entries.extend(
            [("reports", "运行报告"), ("logs", "日志"), ("settings", "设置")]
        )
        self.page_keys = [key for key, _label in self.page_entries]
        self._page_index = {
            key: index for index, (key, _label) in enumerate(self.page_entries)
        }
        for index, (key, text) in enumerate(self.page_entries):
            button = QPushButton(text)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            if key in GAME_SIGNAL:
                button.setIcon(_signal_dot_icon(game_signal(key)))
                button.setIconSize(QSize(8, 8))
            self.nav_group.addButton(button, index)
            rail_layout.addWidget(button)
            self.nav_buttons.append(button)
        self.nav_group.idClicked.connect(self.show_page)

        rail_layout.addStretch(1)
        # 底部装饰铺满整个侧栏宽度并贴底，和纸色侧栏连成一体。
        rail_outer.addWidget(rail_top, 1)
        self.rail_art = RailGardenArt()
        rail_outer.addWidget(self.rail_art)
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
        self.page_subtitle = QLabel(WW.subtitle)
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
        for key in self.page_keys:
            if key == "schedule":
                page = self._build_schedule_page()
            elif key == "wuthering":
                page = self._build_ww_page()
            elif key == "nte":
                page = self._build_nte_page()
            elif key == "dna":
                page = self._build_dna_page()
            elif key == "reports":
                # 首次切到运行报告页时再构造，避免启动时读历史与建树。
                self._reports_placeholder = QWidget()
                page = self._reports_placeholder
            elif key == "logs":
                self.logs_page = LogsPage()
                page = self.logs_page
            elif key == "settings":
                page = self._build_settings_page()
            else:
                page = QWidget()
            self.pages.addWidget(page)
        start_key = "schedule" if "schedule" in self.page_keys else self.page_keys[0]
        start_index = self._page_index.get(start_key, 0)
        self.pages.setCurrentIndex(start_index)
        self.nav_buttons[start_index].setChecked(True)
        content_layout.addWidget(self.pages, 1)
        shell.addWidget(content, 1)

    def _build_ww_page(self) -> QWidget:
        page = WwPage()
        page.daily.run_requested.connect(lambda: self.start_ww_daily())
        page.daily.stop_requested.connect(self.stop_ww_engine)
        page.weekly.run_requested.connect(self.start)
        page.weekly.stop_requested.connect(self.stop)
        page.weekly.snapshot_requested.connect(self.snapshot)
        self.ww_page = page
        self.boards["wuthering"] = page.weekly
        return page

    def _build_nte_page(self) -> QWidget:
        page = NtePage()
        page.run_requested.connect(self.start)
        page.stop_requested.connect(self.stop)
        page.snapshot_requested.connect(self.snapshot)
        self.nte_page = page
        self.boards["nte"] = page.weekly
        return page

    def _build_dna_page(self) -> QWidget:
        page = DnaPage()
        page.run_requested.connect(self.start)
        page.stop_requested.connect(self.stop)
        page.snapshot_requested.connect(self.snapshot)
        self.dna_page = page
        self.boards["dna"] = page.daily
        return page

    def _dna_board_for_keys(self, keys):
        dna_page = getattr(self, "dna_page", None)
        panels = dna_page.panels if dna_page is not None else None
        if not panels:
            return self.boards.get("dna")
        return panels[1] if "dna_mijin" in keys else panels[0]

    def _build_schedule_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        bar = QHBoxLayout()
        self.new_plan_button = QPushButton("+ 新建计划")
        self.new_plan_button.setObjectName("start")
        self.new_plan_button.clicked.connect(self.create_schedule)
        bar.addWidget(self.new_plan_button)
        refresh = QPushButton("刷新")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_schedules)
        bar.addWidget(refresh)
        self.stop_all_button = QPushButton("全部停止")
        self.stop_all_button.setObjectName("stop")
        self.stop_all_button.setMinimumHeight(32)
        self.stop_all_button.setToolTip("停止所有正在运行的任务和计划队列")
        self.stop_all_button.setEnabled(False)
        self.stop_all_button.clicked.connect(self.stop_all)
        bar.addWidget(self.stop_all_button)
        # 仅在读取计划失败时显示错误，正常状态不占位。
        self.schedule_hint = QLabel("")
        self.schedule_hint.setObjectName("hint")
        self.schedule_hint.setWordWrap(True)
        self.schedule_hint.hide()
        bar.addWidget(self.schedule_hint)
        bar.addStretch(1)
        layout.addLayout(bar)

        self.harvest_card = HarvestCard()
        layout.addWidget(self.harvest_card)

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

        one_off_group = QGroupBox("一次性计划")
        one_off_box = QVBoxLayout(one_off_group)
        one_off_box.setContentsMargins(14, 6, 14, 10)
        one_off_box.setSpacing(6)
        one_off_head = QHBoxLayout()
        one_off_head.setSpacing(8)
        self.one_off_hint = QLabel(
            "到点执行该游戏每日任务；当天主计划会跳过它。"
        )
        self.one_off_hint.setObjectName("hint")
        self.one_off_hint.setWordWrap(True)
        one_off_head.addWidget(self.one_off_hint, 1)
        self.new_one_off_button = QPushButton("+ 新建")
        self.new_one_off_button.setObjectName("ghost")
        self.new_one_off_button.setFixedHeight(26)
        self.new_one_off_button.setStyleSheet(
            "QPushButton { padding: 2px 10px; font-size: 12px; }"
        )
        self.new_one_off_button.clicked.connect(self.create_one_off)
        one_off_head.addWidget(self.new_one_off_button, 0, Qt.AlignTop)
        one_off_box.addLayout(one_off_head)
        self.one_off_scroll = QScrollArea()
        self.one_off_scroll.setWidgetResizable(True)
        self.one_off_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.one_off_scroll.setMaximumHeight(110)
        self.one_off_host = QWidget()
        self.one_off_rows_layout = QVBoxLayout(self.one_off_host)
        self.one_off_rows_layout.setContentsMargins(0, 0, 6, 0)
        self.one_off_rows_layout.setSpacing(5)
        self.one_off_scroll.setWidget(self.one_off_host)
        one_off_box.addWidget(self.one_off_scroll)
        one_off_group.setMaximumHeight(220)
        self._one_off_rows: list[QWidget] = []

        progress = QGroupBox("运行进度")
        progress_layout = QVBoxLayout(progress)
        progress_layout.setContentsMargins(14, 6, 14, 10)
        progress_layout.setSpacing(6)
        status_row = QHBoxLayout()
        self.schedule_status = QLabel("当前步骤：空闲")
        self.schedule_status.setObjectName("status")
        status_row.addWidget(self.schedule_status)
        status_row.addStretch(1)
        clear_log = QPushButton("清空日志")
        clear_log.setObjectName("ghost")
        clear_log.setFixedHeight(26)
        clear_log.setStyleSheet("QPushButton { padding: 2px 10px; font-size: 12px; }")
        status_row.addWidget(clear_log)
        progress_layout.addLayout(status_row)
        self.schedule_log = QPlainTextEdit()
        self.schedule_log.setObjectName("log")
        self.schedule_log.setReadOnly(True)
        self.schedule_log.setMaximumBlockCount(800)
        self.schedule_log.setMinimumHeight(80)
        self.schedule_log.setMaximumHeight(110)
        # 运行进度内置自动滚动，不提供配置项。
        self.schedule_log._auto_scroll = True
        self.schedule_log.setPlaceholderText(
            "任务开始后，这里会显示计划模块、登录等待、当前步骤和关闭进度。"
        )
        clear_log.clicked.connect(self._clear_schedule_log)
        progress_layout.addWidget(self.schedule_log)
        progress.setMaximumHeight(220)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        bottom.addWidget(one_off_group, 2)
        bottom.addWidget(progress, 3)
        layout.addLayout(bottom, 0)
        try:
            history = LOG_DIR / "schedule_progress.log"
            if history.is_file():
                lines = history.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines:
                    self.schedule_log.setPlainText("\n".join(lines[-60:]))
                    scrollbar = self.schedule_log.verticalScrollBar()
                    scrollbar.setValue(scrollbar.maximum())
        except Exception:
            pass
        return page

    def _build_settings_page(self) -> QWidget:
        page = SettingsPage(
            self.hotkey_settings, self.app_settings, self.serverchan_settings
        )
        page.apply_requested.connect(self._apply_hotkey_settings_from_ui)
        page.recording_changed.connect(self._on_hotkey_recording)
        page.serverchan_test_requested.connect(self._test_serverchan)
        page.diagnostics_requested.connect(self.run_diagnostics)
        page.copy_diagnostics_requested.connect(self.copy_diagnostics)
        page.export_diagnostics_requested.connect(self.export_diagnostics)
        page.backup_config_requested.connect(self.backup_config)
        page.restore_config_requested.connect(self.restore_config)
        self.settings_page = page
        return page

    # --------------------------------------------------------------- helpers
    def show_page(self, index: int) -> None:
        if not (0 <= index < len(self.page_keys)):
            return
        key = self.page_keys[index]
        self.pages.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if key in self.game_modules:
            module = self.game_modules[key]
            self._last_game_key = key
            self.page_title.setText(module.profile.name)
            self.page_subtitle.setText(module.profile.subtitle or "自动化任务。")
            return
        if key == "schedule":
            self.page_title.setText("计划任务")
            self.page_subtitle.setText(
                "把任务挂到启动时间下面，按卡片顺序执行。"
            )
            self.refresh_schedules()
        elif key == "reports":
            self.page_title.setText("运行报告")
            self.page_subtitle.setText("按天查看每次运行的结果、截图时间线、卡住判断和日志末尾。")
            self._ensure_reports_page().refresh()
        elif key == "logs":
            self.page_title.setText("日志")
            self.page_subtitle.setText("集中查看任务、计划和后台调度日志，支持筛选、搜索和导出。")
        elif key == "settings":
            self.page_title.setText("设置")
            self.page_subtitle.setText(
                "按功能分为快捷键、后台与启动、通知、运行维护四个分段。"
            )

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
    def _ensure_reports_page(self):
        page = self.reports_page
        if page is not None:
            return page
        placeholder = getattr(self, "_reports_placeholder", None)
        page = ReportsPage()
        self.reports_page = page
        if placeholder is not None and self.pages.indexOf(placeholder) >= 0:
            index = self.pages.indexOf(placeholder)
            self.pages.insertWidget(index, page)
            self.pages.removeWidget(placeholder)
            placeholder.deleteLater()
            self._reports_placeholder = None
            self.pages.setCurrentIndex(self.pages.indexOf(page))
        return page

    def _schedule_reports_refresh(self) -> None:
        """运行报告页可见时防抖刷新，避免每次收尾都同步重建树。"""
        if self.reports_page is None or self._reports_refresh_pending:
            return
        self._reports_refresh_pending = True

        def run() -> None:
            self._reports_refresh_pending = False
            page = self.reports_page
            if page is not None and self.pages.currentWidget() is page:
                page.refresh()

        QTimer.singleShot(500, run)

    def _prune_logs_async(self) -> None:
        """启动后后台清理过期轮转日志与旧截图，不阻塞界面。"""
        def work(_log):
            return prune_logs()

        def done(result):
            try:
                removed = int((result or {}).get("files", 0))
            except Exception:
                removed = 0
            if removed > 0:
                self.append_log(f"已清理过期日志/截图：{removed} 个文件")

        BackgroundTask(self).start(work, on_result=done)

    def _begin_report(self, label: str, task_keys, game_keys) -> None:
        old = self.report_recorder
        if old is not None:
            BackgroundTask(self).start(lambda _log: old.finish("stopped"))
        self.report_recorder = RunReportRecorder(label, list(task_keys), list(game_keys))
        self.report_recorder.start()
        self._run_failed = False
        self._last_run_error = ""

    def _finish_report_recorder(
        self,
        recorder: RunReportRecorder | None,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        """Finalize one recorder off the GUI thread and report the summary via on_done."""
        if recorder is None:
            if on_done is not None:
                on_done(None)
            return
        summary = {
            "label": recorder.label,
            "outcome": outcome,
            "issues": recorder.issue_count,
            "frames": recorder.frame_count,
            "seconds": recorder.duration_seconds,
            "started_at": recorder.started.strftime("%Y-%m-%d %H:%M:%S"),
            "tasks": [notification_task_label(recorder.task_keys) or recorder.label],
            "error": str(error or ""),
            "report_path": "",
        }
        game_names: list[str] = []
        for game_key in recorder.game_keys:
            try:
                game_name = get_game(str(game_key)).name
            except Exception:
                continue
            if game_name and game_name not in game_names:
                game_names.append(game_name)
        module_label = notification_task_label(recorder.task_keys) or recorder.label
        summary["game"] = "、".join(game_names)
        summary["module"] = module_label
        if outcome == "failed":
            summary["flow"] = _notification_failure_flows(summary["error"], module_label)
        summary["task_results"] = [
            {
                "name": module_label,
                "outcome": outcome,
                "flow": str(summary.get("flow") or ""),
                "error": str(summary.get("error") or "").strip(),
            }
        ]
        reset_hour = int(getattr(self.app_settings, "daily_reset_hour", 5))
        is_daily = outcome == "success" and bool(
            set(str(key) for key in recorder.task_keys) & DAILY_TASK_KEYS
        )

        def work(_log):
            path = ""
            try:
                path = str(recorder.finish(outcome, error) or "")
            except Exception:
                path = ""
            daily_path = ""
            if is_daily:
                try:
                    daily_path = str(build_daily_report(reset_hour=reset_hour) or "")
                except Exception:
                    daily_path = ""
            try:
                prune_logs()
            except Exception:
                pass
            return path, daily_path

        def complete(value) -> None:
            path, daily_path = value if value else ("", "")
            if path:
                self._last_report_path = path
                summary["report_path"] = path
            if daily_path:
                summary["daily_report_path"] = daily_path
            self._last_run_summary = summary
            self._schedule_reports_refresh()
            self._refresh_task_statuses()
            if on_done is not None:
                on_done(summary)

        def handle_error(message: str) -> None:
            self.append_log(f"保存运行报告失败：{message}")
            complete(("", ""))

        if blocking:
            try:
                complete(work(None))
            except Exception as exc:  # noqa: BLE001 - shutdown must continue
                self.append_log(f"保存运行报告失败：{exc}")
                complete(("", ""))
            return
        BackgroundTask(self).start(work, on_result=complete, on_error=handle_error)

    def _finish_report(
        self,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        recorder = self.report_recorder
        self.report_recorder = None
        self._run_failed = False

        def complete(summary) -> None:
            if summary is not None:
                if self._auto_sequence_active and self._parallel_run is None:
                    self._auto_summaries.append(summary)
                elif self._parallel_run is None:
                    self._notify_run_finished(summary, is_auto=False)
            if on_done is not None:
                on_done()

        self._finish_report_recorder(recorder, outcome, error, on_done=complete, blocking=blocking)

    # ---------------------------------------------------- async session close
    def _close_session_async(self, closer, log_cb, on_done=None, on_error=None) -> None:
        """在后台线程执行阻塞的关闭流程，回调和日志都在 GUI 线程执行。"""
        self._pending_closes += 1

        def finish(ok: bool) -> None:
            self._pending_closes = max(0, self._pending_closes - 1)
            try:
                if on_done is not None:
                    on_done(bool(ok))
            finally:
                self._flush_after_close()

        def handle_result(value) -> None:
            finish(bool(value))

        def handle_error(message: str) -> None:
            try:
                if on_error is not None:
                    on_error(message)
            finally:
                finish(False)

        BackgroundTask(self).start(closer, on_log=log_cb, on_result=handle_result, on_error=handle_error)

    def _when_closes_done(self, callback) -> None:
        if self._pending_closes <= 0:
            callback()
            return
        self._after_close_callbacks.append(callback)

    def _flush_after_close(self) -> None:
        if self._pending_closes > 0:
            return
        while self._after_close_callbacks:
            callback = self._after_close_callbacks.pop(0)
            try:
                callback()
            except Exception as exc:  # noqa: BLE001 - never stall the queue
                self.append_log(f"关闭游戏后的后续处理失败：{exc}")

    def _notify_run_finished(self, summary: dict, is_auto: bool = False) -> None:
        if getattr(self, "_force_quit", False):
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
        if getattr(self.app_settings, "notify_on_finish", True) and getattr(
            self, "tray", None
        ) is not None:
            icon = (
                QSystemTrayIcon.Warning
                if outcome == "failed"
                else QSystemTrayIcon.Information
            )
            self.tray.showMessage("GardenPilot", message, icon, 7000)
        if should_send_serverchan(self.serverchan_settings, summary, is_auto):
            self._start_serverchan_send(self.serverchan_settings, summary, test=False)

    def _refresh_task_statuses(self) -> None:
        boards = list(self.boards.values())
        nte_page = getattr(self, "nte_page", None)
        if nte_page is not None:
            boards.extend(nte_page.panels)
        dna_page = getattr(self, "dna_page", None)
        if dna_page is not None:
            boards.extend(dna_page.panels)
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
        if self._last_game_key == "nte":
            nte_page = getattr(self, "nte_page", None)
            return (
                nte_page.current_board if nte_page is not None else None
            ) or self.boards.get("nte")
        if self._last_game_key == "dna":
            dna_page = getattr(self, "dna_page", None)
            return (
                dna_page.current_board if dna_page is not None else None
            ) or self.boards.get("dna")
        return self.boards.get(self._last_game_key)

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
        tray.setToolTip("GardenPilot · 二游自动化小助手")
        menu = QMenu(self)
        show_action = QAction("显示主界面", menu)
        show_action.triggered.connect(self.show_main_window)
        menu.addAction(show_action)
        menu.addSeparator()
        daily_action = QAction("运行鸣潮每日", menu)
        daily_action.triggered.connect(self._tray_run_ww_daily)
        menu.addAction(daily_action)
        nte_action = QAction("运行异环每日", menu)
        nte_action.triggered.connect(self._tray_run_nte)
        menu.addAction(nte_action)
        stop_action = QAction("停止当前任务", menu)
        stop_action.triggered.connect(self._tray_stop)
        menu.addAction(stop_action)
        menu.addSeparator()
        restart_action = QAction("重新启动 GardenPilot", menu)
        restart_action.triggered.connect(self._request_restart)
        menu.addAction(restart_action)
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

    def _tray_run_ww_daily(self) -> None:
        if self.is_busy():
            self.append_log("托盘：已有任务在运行。")
            return
        self.show_main_window()
        self._show_nav("鸣潮")
        self.ww_page.show_tab(0)
        self.start_ww_daily()

    def _tray_run_nte(self) -> None:
        if self.is_busy():
            self.append_log("托盘：已有任务在运行。")
            return
        nte_page = getattr(self, "nte_page", None)
        panels = nte_page.panels if nte_page is not None else None
        if not panels:
            return
        panel = panels[0]
        keys = panel.selected_keys()
        if not keys:
            self.append_log("托盘：异环每日没有选中模块。")
            return
        self.show_main_window()
        self._show_nav("异环")
        nte_page.show_tab(0)
        self.start(panel, keys=keys)

    def _tray_stop(self) -> None:
        self.stop()
        self.stop_ww_engine()

    def _setup_schedule_timer(self) -> None:
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(30_000)
        self._schedule_timer.timeout.connect(self._check_schedule_times)
        self._schedule_timer.start()
        self._cleanup_plan_markers()
        # A wake task may have just started this tray instance.  Check due
        # plans soon instead of waiting for the first 30-second tick.
        QTimer.singleShot(2000, self._check_schedule_times)
        QTimer.singleShot(1200, self._sync_schedule_bootstrap)
        if self.app_settings.autostart_enabled:
            def check_logon(_log):
                if not self.scheduler.has_task(AUTOSTART_TASK_NAME):
                    self.scheduler.create_logon_task()
                return True

            def logon_failed(message: str) -> None:
                self.append_log(f"开机自启任务检查失败：{message}")

            BackgroundTask(self).start(check_logon, on_error=logon_failed)

    @staticmethod
    def _wake_entries(
        plans: list[Plan],
        one_offs: list[OneOffPlan] | None = None,
        today_text: str | None = None,
    ) -> list[str]:
        entries = [
            plan.time_text
            for plan in plans
            if plan.enabled and plan.active_task_keys
        ]
        today = today_text or datetime.now().date().isoformat()
        # 当天及之后的一次性计划也要唤起托盘实例，过期后随签名变化自动清理。
        entries.extend(
            item.time_text
            for item in (one_offs or [])
            if str(item.date_text) >= today
        )
        return entries

    def _sync_schedule_bootstrap(self, debounce_ms: int = 150) -> None:
        """Keep one hidden wake task in sync with the local plans.

        The wake task starts GardenPilot in the tray only.  It never carries a
        task list, so adding, removing or reordering plan cards is picked up
        from config/schedule_plans.json on the next dispatch.  Legacy per-plan
        Windows triggers are disabled after the wake task is in place.
        COM calls run in a background thread with a short debounce so rapid
        schedule edits never block the GUI thread.
        """
        timer = getattr(self, "_wake_sync_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._start_schedule_bootstrap_job)
            self._wake_sync_timer = timer
        if timer.isActive():
            return
        timer.start(max(0, int(debounce_ms)))

    def _start_schedule_bootstrap_job(self) -> None:
        if self._wake_sync_running:
            self._wake_sync_dirty = True
            return
        try:
            plans = load_plans()
        except Exception:
            return
        try:
            one_offs = load_one_off_plans()
        except Exception:
            one_offs = []
        today_text = datetime.now().date().isoformat()
        entries = self._wake_entries(plans, one_offs, today_text)
        enabled = bool(self.app_settings.background_schedule)
        signature = (enabled, tuple(entries))
        if signature == self._wake_signature:
            return
        need_legacy = not self._legacy_tasks_checked
        synced_times = [
            plan.time_text for plan in plans if plan.enabled and plan.task_keys
        ]
        synced_times.extend(
            item.time_text
            for item in one_offs
            if str(item.date_text) >= today_text
        )

        def work(_log):
            synced = self.scheduler.sync_wake_task(entries, enabled=enabled)
            if not synced:
                raise SchedulerError("计划唤醒任务未能更新")
            cleaned: list[str] = []
            cleanup_error = ""
            if need_legacy:
                try:
                    cleaned = self.scheduler.cleanup_legacy_plan_tasks()
                except Exception as exc:  # noqa: BLE001 - reported in the log
                    cleanup_error = str(exc)
            return cleaned, cleanup_error

        def done(result) -> None:
            self._wake_sync_running = False
            cleaned, cleanup_error = result if result else ([], "")
            self._wake_signature = signature
            if need_legacy and not cleanup_error:
                self._legacy_tasks_checked = True
            if cleanup_error:
                self.append_log(f"检查旧 Windows 计划任务失败：{cleanup_error}")
            if cleaned:
                self.append_log(
                    "已清理旧 Windows 计划任务，改由程序内计划执行："
                    + "、".join(cleaned)
                )
            if entries and enabled:
                self._append_schedule_log(
                    "计划唤醒已同步：" + "、".join(dict.fromkeys(synced_times))
                )
            if self._wake_sync_dirty:
                self._wake_sync_dirty = False
                self._sync_schedule_bootstrap(0)

        def fail(message: str) -> None:
            self._wake_sync_running = False
            self._wake_sync_dirty = False
            self._wake_signature = None
            now = time.time()
            if now - self._wake_sync_failed_at >= 300.0:
                self._wake_sync_failed_at = now
                self.append_log(
                    "计划唤醒任务同步失败（需要管理员权限时，旧触发器会保留）："
                    + str(message)
                )

        self._wake_sync_running = True
        BackgroundTask(self).start(work, on_result=done, on_error=fail)

    def _run_scheduler_call(self, action, fail_label: str) -> None:
        """在后台线程执行计划任务 COM 操作，失败信息写入日志页。"""
        def work(_log):
            return action()

        BackgroundTask(self).start(
            work,
            on_error=lambda message: self.append_log(f"{fail_label}：{message}"),
        )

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
        queued_ids = {plan.id for plan in self._schedule_queue}
        for plan in self._sorted_plans(plans):
            if not plan.enabled or not plan.active_task_keys:
                continue
            if not plan.due(now, catch_up):
                continue
            key = f"{now.date()}|{plan.id}|{plan.time_text}"
            if key in self._schedule_seen:
                continue
            if self._plan_done_today(plan.id) or self._plan_done_today(plan.task_keys):
                self._schedule_seen.add(key)
                continue
            if self._background_run_active and self._background_marker == plan.id:
                self._schedule_seen.add(key)
                continue
            self._schedule_seen.add(key)
            if plan.id in queued_ids:
                continue
            self._schedule_queue.append(plan)
            queued_ids.add(plan.id)
        try:
            one_offs = load_one_off_plans()
        except Exception:
            one_offs = []
        for item in one_offs:
            if not item.due(now, catch_up):
                continue
            key = f"{now.date()}|oneoff|{item.id}|{item.time_text}"
            if key in self._schedule_seen:
                continue
            if self._plan_done_today(item.id):
                self._schedule_seen.add(key)
                continue
            if self._background_run_active and self._background_marker == item.id:
                self._schedule_seen.add(key)
                continue
            if self.is_busy():
                if not item.wait_previous:
                    self._schedule_seen.add(key)
                    message = (
                        f"一次性计划「{item.name}」到点时另一个 GardenPilot 任务正在运行，本次跳过。"
                    )
                    self.append_log(message)
                    self._append_schedule_log(message)
                    continue
                if key not in self._schedule_seen:
                    self._schedule_seen.add(key)
                    message = f"一次性计划「{item.name}」等待当前任务完成后执行。"
                    self.append_log(message)
                    self._append_schedule_log(message)
                if item.id in queued_ids:
                    continue
                self._schedule_queue.append(self._one_off_as_plan(item))
                queued_ids.add(item.id)
                continue
            self._schedule_seen.add(key)
            if item.id in queued_ids:
                continue
            self._schedule_queue.append(self._one_off_as_plan(item))
            queued_ids.add(item.id)
        self._pump_schedule_queue()
        if self._wake_signature is None and time.time() - self._wake_sync_failed_at >= 300.0:
            self._sync_schedule_bootstrap()
        else:
            signature = (
                bool(self.app_settings.background_schedule),
                tuple(
                    self._wake_entries(plans, one_offs, now.date().isoformat())
                ),
            )
            if signature != self._wake_signature:
                self._sync_schedule_bootstrap()

    @staticmethod
    def _one_off_as_plan(item: OneOffPlan) -> Plan:
        """Wrap a one-off plan so the background queue can execute it."""
        return Plan(
            id=item.id,
            name=item.name,
            time_text=item.time_text,
            task_keys=[item.module_key],
            enabled=True,
            wait_previous=bool(item.wait_previous),
        )

    def _apply_one_off_skips(self, task_keys, plan_name: str = "") -> list[str]:
        """Drop tasks of games taken over by a one-off plan today."""
        today_text = datetime.now().date().isoformat()
        try:
            games = one_off_games_on(today_text, load_one_off_plans())
        except Exception:
            return list(task_keys)
        kept, skipped = strip_one_off_games(task_keys, games)
        if skipped:
            label = schedule_plan_name(skipped) or task_names(skipped)
            prefix = f"主计划「{plan_name}」" if plan_name else "主计划"
            message = f"一次性计划接管：{prefix}今日跳过{label}，直接执行下一个游戏。"
            self.append_log(message)
            self._append_schedule_log(message)
        return kept

    def _pump_schedule_queue(self) -> None:
        """Start queued due plans one at a time after the current run ends."""
        if not self.app_settings.background_schedule or not self._schedule_queue:
            return
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self._parallel_run is not None
            or self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            return
        try:
            current = {plan.id: plan for plan in load_plans()}
        except Exception:
            current = {}
        try:
            one_off_ids = {item.id for item in load_one_off_plans()}
        except Exception:
            one_off_ids = set()
        while self._schedule_queue:
            plan = self._schedule_queue.pop(0)
            plan = current.get(plan.id, plan)
            if not plan.enabled or not plan.active_task_keys:
                continue
            is_one_off = plan.id in one_off_ids or str(plan.id).startswith("oneoff-")
            if self._plan_done_today(plan.id):
                continue
            if is_one_off:
                run_keys = plan.active_task_keys
            else:
                if self._plan_done_today(plan.task_keys):
                    continue
                run_keys = self._apply_one_off_skips(plan.active_task_keys, plan.name)
                if not run_keys:
                    self._mark_plan_done(plan.id)
                    message = (
                        f"一次性计划接管：主计划「{plan.name}」今日由一次性计划执行，跳过本次运行。"
                    )
                    self.append_log(message)
                    self._append_schedule_log(message)
                    continue
            if self._start_background_plan(
                run_keys,
                plan.name,
                marker=plan.id,
            ):
                return
            # Another process still owns the run lock.  Put the plan back and
            # retry from the next timer tick instead of skipping it.
            self._schedule_queue.insert(0, plan)
            return

    def showEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().showEvent(event)
        if not self._hotkeys_ready:
            self._hotkeys_ready = True
            QTimer.singleShot(0, self._apply_saved_hotkeys)

    def _apply_saved_hotkeys(self) -> None:
        self._apply_hotkey_settings(self.hotkey_settings, notify=True)

    def _apply_hotkey_settings_from_ui(self, values: dict) -> None:
        source = self.settings_page.apply_source
        if source == "background":
            self._apply_background_settings_from_ui(values, source)
        elif source == "notifications":
            self._apply_notification_settings_from_ui(values, source)
        else:
            self._apply_hotkeys_from_ui(values, source)

    def _apply_hotkeys_from_ui(self, values: dict, source: str) -> None:
        try:
            toggle_spec = parse_hotkey(str(values.get("toggle", "")))
            stop_spec = parse_hotkey(str(values.get("stop", "")))
        except ValueError as exc:
            self.settings_page.set_status(
                "快捷键格式有误：" + str(exc), error=True, source=source
            )
            return
        if (
            toggle_spec is not None
            and stop_spec is not None
            and (toggle_spec.modifiers, toggle_spec.vk) == (stop_spec.modifiers, stop_spec.vk)
        ):
            self.settings_page.set_status(
                "「启动 / 停止」和「仅停止」不能使用同一个快捷键。",
                error=True,
                source=source,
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
            self.settings_page.set_status(
                "保存快捷键设置失败：" + str(exc), error=True, source=source
            )
            return
        self.hotkey_settings = settings
        hotkey_message, hotkey_error = self._apply_hotkey_settings(settings)
        if hotkey_error:
            self.settings_page.set_status(hotkey_message, error=True, source=source)
        else:
            self.settings_page.set_status("已保存快捷键设置。", source=source)

    def _apply_background_settings_from_ui(self, values: dict, source: str) -> None:
        # 通知开关属于「通知」分段，这里保留已保存的值，不顺手改动。
        ok, message = self._apply_app_settings(
            AppSettings(
                close_action=str(values.get("close_action", "ask")),
                autostart_enabled=bool(values.get("autostart_enabled", False)),
                background_schedule=bool(values.get("background_schedule", True)),
                catch_up_minutes=int(values.get("catch_up_minutes", 10)),
                notify_on_finish=bool(self.app_settings.notify_on_finish),
                daily_reset_hour=int(values.get("daily_reset_hour", 5)),
            )
        )
        if ok:
            self.settings_page.set_status("已保存后台与启动设置。", source=source)
        else:
            self.settings_page.set_status(message, error=True, source=source)

    def _apply_notification_settings_from_ui(self, values: dict, source: str) -> None:
        try:
            serverchan_settings = self._serverchan_from_values(values)
            if serverchan_settings.enabled or serverchan_settings.api_url:
                validate_serverchan_url(serverchan_settings.api_url)
        except ValueError as exc:
            self.settings_page.set_status(
                "Server酱设置有误：" + str(exc), error=True, source=source
            )
            return
        try:
            save_serverchan_settings(serverchan_settings)
        except OSError as exc:
            self.settings_page.set_status(
                "保存 Server酱设置失败：" + str(exc), error=True, source=source
            )
            return
        self.serverchan_settings = serverchan_settings
        # 托盘通知属于 AppSettings，只更新 notify_on_finish，不动后台与启动字段。
        current = self.app_settings
        updated = AppSettings(
            close_action=current.close_action,
            autostart_enabled=current.autostart_enabled,
            background_schedule=current.background_schedule,
            catch_up_minutes=current.catch_up_minutes,
            notify_on_finish=bool(values.get("notify_on_finish", True)),
            daily_reset_hour=current.daily_reset_hour,
        )
        try:
            save_app_settings(updated)
        except OSError as exc:
            self.settings_page.set_status(
                "保存通知设置失败：" + str(exc), error=True, source=source
            )
            return
        self.app_settings = updated
        self.settings_page.set_status("已保存通知设置。", source=source)

    @staticmethod
    def _serverchan_from_values(values: dict) -> ServerChanSettings:
        return ServerChanSettings(
            enabled=bool(values.get("serverchan_enabled", False)),
            api_url=str(values.get("serverchan_api_url", "")).strip(),
            bypass_proxy=bool(values.get("serverchan_bypass_proxy", True)),
            notify_on=str(values.get("serverchan_notify_on", "auto")),
        )

    def _test_serverchan(self, values: dict) -> None:
        settings = self._serverchan_from_values(values)
        try:
            validate_serverchan_url(settings.api_url)
        except ValueError as exc:
            self.settings_page.set_serverchan_status(str(exc), error=True)
            return
        self.settings_page.set_serverchan_status("正在发送测试消息…")
        self._start_serverchan_send(settings, None, test=True)

    def _start_serverchan_send(
        self,
        settings: ServerChanSettings,
        summary: dict | None,
        test: bool = False,
    ) -> None:
        if not test:
            self._serverchan_pending += 1

        def work() -> None:
            try:
                if test:
                    ok, message = send_serverchan_test(settings)
                else:
                    ok, message = send_serverchan(settings, summary or {})
            except Exception as exc:  # noqa: BLE001 - never crash the sender thread
                ok, message = False, str(exc)
            self._notification_bridge.result.emit(
                "test" if test else "serverchan", ok, message
            )

        threading.Thread(
            target=work, name="garden-serverchan", daemon=True
        ).start()

    @Slot(str, bool, str)
    def _on_notification_result(self, channel: str, ok: bool, message: str) -> None:
        if channel == "test":
            if hasattr(self, "settings_page"):
                self.settings_page.set_serverchan_status(
                    "测试消息已发送" if ok else "测试失败：" + message,
                    error=not ok,
                )
            self.append_log(
                "Server酱测试消息已发送。" if ok else f"Server酱测试失败：{message}"
            )
            return
        if channel == "serverchan":
            self._serverchan_pending = max(0, self._serverchan_pending - 1)
            self.append_log(
                "Server酱通知已发送。" if ok else f"Server酱通知发送失败：{message}"
            )
            if self._quit_after_notifications and self._serverchan_pending == 0:
                self._quit_after_notifications = False
                QTimer.singleShot(0, self._request_quit)

    def _launch_worker(
        self,
        thread: QThread,
        worker,
        connections=(),
        on_thread_finished=None,
    ) -> None:
        """Wire a worker/thread pair the same way everywhere, then start it."""
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        for signal, slot in connections:
            signal.connect(slot, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        if on_thread_finished is not None:
            thread.finished.connect(on_thread_finished)
        thread.finished.connect(thread.deleteLater)
        thread.start()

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
        self._launch_worker(
            thread,
            worker,
            connections=((worker.finished, self._on_diagnostics_finished),),
            on_thread_finished=lambda th=thread: self._clear_diagnostics_thread(th),
        )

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
        self._sync_schedule_bootstrap()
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
        return self._any_run_active()

    def _hotkey_log(self, message: str) -> None:
        if self.ww_engine_worker is not None and self.active_ww_engine_log is not None:
            self._append_ww_engine_log(message, self.active_ww_engine_log)
            return
        self.append_log(message, self.run_board)

    def _hotkey_stop(self) -> None:
        if not self.is_busy():
            self._hotkey_log("快捷键：当前没有正在运行的脚本。")
            return
        self._hotkey_log("快捷键：正在停止脚本…")
        self._run_hud_stop_requested = True
        if (
            self._parallel_run is not None
            or self._auto_sequence_active
            or self._background_run_active
        ):
            self.stop_all()
            return
        if self.ww_engine_worker is not None:
            self.stop_ww_engine()
        if self.worker is not None or self.nte_launch_worker is not None:
            self.stop(self.run_board)

    def _hotkey_toggle(self) -> None:
        if self.is_busy():
            self._hotkey_stop()
            return
        page = self.pages.currentIndex()
        key = self.page_keys[page] if 0 <= page < len(self.page_keys) else ""
        if key not in self.game_modules:
            key = self._last_game_key
            if key in self._page_index:
                self.show_page(self._page_index[key])
        if key == "wuthering":
            if self.ww_page.current_index() == 0:
                self._append_ww_engine_log("快捷键：启动鸣潮每日流程", self.ww_page.daily.log_view)
                self.start_ww_daily()
            else:
                self._hotkey_start_board(self.boards.get("wuthering"))
            return
        if key == "nte":
            nte_page = self.nte_page
            index = nte_page.current_index()
            panels = nte_page.panels
            if 0 <= index < len(panels):
                panel = panels[index]
                if index == 2 and not self._gift_ready(panel):
                    return
                self._hotkey_start_board(panel)
            elif index == 3:
                panel = nte_page.current_board or panels[0]
                if panel is panels[2] and not self._gift_ready(panel):
                    return
                self._hotkey_start_board(panel)
            return
        if key == "dna":
            self._hotkey_start_board(self._current_board())
            return
        board = self.boards.get(key)
        if board is not None:
            self._hotkey_start_board(board)

    def _gift_ready(self, panel) -> bool:
        profiles = gift_profiles.load_profiles()
        if any(
            profile.get("enabled") and profile.get("selected_slots")
            for profile in profiles.values()
        ):
            return True
        self.append_log("快捷键：请先在羁遇赠礼页启用至少一个角色。", panel)
        panel.set_status("未启用角色")
        return False

    def _hotkey_start_board(self, target) -> None:
        if target is None:
            return
        keys = target.selected_keys()
        if not keys:
            self.append_log("快捷键：请先勾选至少一个任务。", target)
            target.set_status("未选择任务")
            return
        module = self.game_modules.get(getattr(target, "game_key", ""))
        if (
            getattr(target, "game_key", "") != "nte"
            and not getattr(module, "owns_game_session", False)
        ):
            game = get_game(target.game_key)
            if find_game_window(game) is None:
                self.append_log(f"快捷键：没有找到{game.name}窗口，请先启动游戏。", target)
                target.set_status("等待游戏窗口")
                return
        self.start(target, keys=keys)

    def refresh_window_label(self) -> None:
        parts = []
        for module in self.game_modules.values():
            game = module.profile
            window = find_game_window(game)
            if window is None:
                continue
            width, height = window.client_rect()
            parts.append(f"{game.name} {width}x{height}")
        if parts:
            self.window_label.setText("游戏窗口：" + " · ".join(parts))
        else:
            self.window_label.setText("游戏窗口：未运行")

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
            source = {
                "wuthering": "鸣潮",
                "nte": "异环",
                "dna": "二重螺旋",
            }.get(game_key, "任务")
            known = {value for _label, value in LOG_SOURCES}
            if source not in known:
                source = "任务"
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
        self._sync_run_hud(update_passthrough=False)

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

    def start(
        self,
        board: TaskBoard | None = None,
        keys=None,
        allow_launch: bool = True,
        internal: bool = False,
    ) -> None:
        target = board or self._current_board()
        if self._parallel_run is not None:
            self.append_log("当前有并行计划正在运行，请等待结束或先停止并行计划。", target)
            return
        if not internal and self._any_run_active():
            message = "当前已有任务或计划正在运行，请等待结束或先停止。"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
            else:
                self.append_log(message, target)
                if target is not None:
                    target.set_status("已有任务在运行")
            return
        self._run_exit_game = False
        if keys is None:
            keys = target.selected_keys() if target is not None else []
        if not keys:
            message = "请先勾选至少一个任务。"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
                if self._auto_sequence_active:
                    self._auto_error = message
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
        if any(get_spec(key).game == "dna" for key in keys):
            from garden_pilot.dna.tasks import set_close_on_finish

            set_close_on_finish(
                bool(self._auto_sequence_active or self._background_run_active)
            )
        missing = []
        missing_keys = []
        for game_key in dict.fromkeys(get_spec(key).game for key in keys):
            module = REGISTRY.get(game_key)
            if getattr(module, "owns_game_session", False):
                continue
            game = get_game(game_key)
            window = find_game_window(game)
            if window is None:
                missing.append(game.name)
                missing_keys.append(game_key)
                continue
            if game_key in ("nte", "wuthering"):
                ensure_game_window_size(game, lambda message, t=target: self.append_log(message, t))
        if missing:
            if allow_launch and "nte" in missing_keys and self.nte_launch_worker is None:
                self._start_nte_launch(target, keys)
                return
            message = f"没有找到{'、'.join(missing)}窗口，请先启动游戏并进入大世界"
            if self.auto_mode:
                self.append_log("自动模式：" + message, target)
                if self._auto_sequence_active:
                    self._auto_error = message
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
        self._last_schedule_status = ""
        self.run_board = target
        use_ocr = bool(target.ocr_check.isChecked()) if target is not None else True
        foreground = bool(target.foreground_check.isChecked()) if target is not None else False
        game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
        run_label = report_task_label(keys) or task_names(keys)
        self._begin_report(run_label, keys, game_keys)
        thread = QThread(self)
        worker = Worker(keys, use_ocr, foreground)
        self.thread = thread
        self.worker = worker
        self._active_worker_target = target
        self._launch_worker(
            thread,
            worker,
            connections=(
                (worker.log, self._on_worker_log),
                (worker.status, self._on_worker_status),
                (worker.preview, self._on_worker_preview),
                (worker.failed, self._on_worker_failed),
                (worker.finished, self._on_worker_finished),
            ),
            on_thread_finished=lambda th=thread: self._clear_worker_thread(th),
        )
        if target is not None:
            target.set_running(True)
            self.set_status("运行中", target)
        for button in self.nav_buttons:
            button.setEnabled(False)
        self.append_log("开始运行：" + run_label, target)
        self._active_run_label = run_label
        self._append_schedule_log("开始运行：" + self._active_run_label)
        self._refresh_run_indicators()
        _append_runtime_log(f"worker start keys={keys} game={getattr(target, 'game_key', '?')}")

    def _start_nte_launch(self, target, keys) -> None:
        if self._parallel_run is not None or self.nte_launch_worker is not None:
            return
        self.append_log("未找到异环窗口，正在启动游戏…", target)
        if not is_admin():
            self.append_log("提示：自动启动异环需要管理员权限，请以管理员身份运行 GardenPilot。", target)
        if target is not None:
            target.set_running(True)
            target.set_status("正在启动异环…")
        for button in self.nav_buttons:
            button.setEnabled(False)

        def bind(thread: QThread, worker: NteLaunchWorker) -> None:
            self.nte_launch_thread = thread
            self.nte_launch_worker = worker
            self._nte_launch_target = target
            self._nte_launch_keys = list(keys)
            self._refresh_run_indicators()

        launch_nte_thread(
            self,
            log_targets=(self._on_nte_launch_log,),
            finished_targets=(self._on_nte_launch_finished_queued,),
            thread_finished=self._clear_nte_launch_thread,
            bind=bind,
        )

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
            self._auto_error = "异环启动失败。"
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
        self._refresh_run_indicators()
        if ok:
            if target is not None:
                target.set_status("启动完成")
            self.start(target, keys=keys, allow_launch=False, internal=True)
        elif cancelled:
            if target is not None:
                target.set_status("已停止")
            if hasattr(self, "schedule_status"):
                self.schedule_status.setText("当前步骤：已停止")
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
        self._run_hud_stop_requested = True
        if self._parallel_run is not None:
            self._abort_parallel_run()
            return
        if (
            self._auto_sequence_active
            and self.worker is None
            and self.ww_engine_worker is None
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

    def _any_run_active(self) -> bool:
        return bool(
            self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
            or self._parallel_run is not None
            or self._auto_sequence_active
            or self._background_run_active
        )

    def _refresh_run_indicators(self) -> None:
        """Keep the stop-all button and running plan cards in sync."""
        active = self._any_run_active()
        button = getattr(self, "stop_all_button", None)
        if button is not None and button.isEnabled() != active:
            button.setEnabled(active)
        marker = self._background_marker if self._background_run_active else ""
        for card in getattr(self, "_schedule_cards", []):
            try:
                card.set_running(bool(active and marker and card.row.id == marker))
            except Exception:
                pass
        self._sync_run_hud()

    # ------------------------------------------------------------- run HUD
    _HUD_LINGER_SECONDS = 8.0

    def _ensure_run_hud(self) -> RunHud:
        hud = self._run_hud
        if hud is None:
            hud = RunHud(self)
            hud.run_requested.connect(self._on_hud_run)
            hud.stop_requested.connect(self._on_hud_stop)
            hud.dismissed.connect(self._on_hud_dismissed)
            self._run_hud = hud
        return hud

    def _on_hud_run(self) -> None:
        if self._any_run_active():
            return
        self._hotkey_toggle()

    def _on_hud_stop(self) -> None:
        if self._any_run_active():
            self._hotkey_stop()

    def _on_hud_dismissed(self) -> None:
        self._run_hud_snoozed = True

    @staticmethod
    def _hud_short(text: str, limit: int = 64) -> str:
        text = " ".join(str(text or "").split())
        return text if len(text) <= limit else text[: limit - 1] + "…"

    @staticmethod
    def _hud_worker_keys(keys) -> list[str]:
        """Worker execution order, matching the game grouping inside Worker.run()."""
        ordered: list[str] = []
        for _game_key, group in group_by_game(list(keys or [])):
            ordered.extend(group)
        return ordered

    def _hud_queued_rows(self) -> list[HudRow]:
        rows: list[HudRow] = []
        for plan in list(getattr(self, "_schedule_queue", []) or []):
            label = str(getattr(plan, "name", "") or "").strip()
            if not label:
                label = (
                    schedule_plan_name(getattr(plan, "active_task_keys", []) or [])
                    or "计划任务"
                )
            rows.append(HudRow(label, "", "pending", ""))
        return rows

    def _hud_parallel_snapshot(self, run) -> dict:
        title = str(run.plan_name or self._background_plan_name or "")
        rows: list[HudRow] = []
        order = {key: index for index, key in enumerate(run.auto_keys)}

        def lane_rank(lane) -> int:
            positions = [order[key] for key in lane.task_keys if key in order]
            return min(positions) if positions else len(order)

        release_pending = getattr(self, "_lane_release_pending", set())
        for lane in sorted(run.lanes.values(), key=lane_rank):
            if lane.done:
                continue
            detail = str(lane.last_status or "")
            if lane.stopping:
                detail = "正在停止…"
            elif lane.active_kind == "nte_launch":
                detail = "正在启动游戏…"
            elif lane.lane_id in release_pending:
                detail = "等待游戏退出…"
            if lane.active_kind or lane.current_kind or lane.current_keys:
                kind = lane.current_kind or "worker"
                current_key = str(getattr(lane.worker, "current_key", "") or "")
                rows.extend(
                    hud_group_rows(
                        kind,
                        list(lane.current_keys),
                        state="running",
                        current_key=current_key,
                        detail=detail,
                    )
                )
            if lane.stopping:
                continue
            for group_kind, group_keys in lane.groups:
                rows.extend(hud_group_rows(group_kind, group_keys, state="pending"))
        rows.extend(self._hud_queued_rows())
        final_title = title or schedule_plan_name(run.auto_keys) or "计划任务"
        return {
            "caption": "running",
            "title": title,
            "final_title": final_title,
            "rows": rows,
            "failed": any(lane.failed for lane in run.lanes.values()),
        }

    def _hud_running_snapshot(self) -> dict:
        run = self._parallel_run
        if run is not None:
            return self._hud_parallel_snapshot(run)
        title = str(self._background_plan_name or "")
        rows: list[HudRow] = []
        run_label = ""
        if self.ww_engine_worker is not None:
            label = self._active_ww_engine_label or "鸣潮每日"
            run_label = label
            status_label = self.active_ww_engine_status_label
            detail = status_label.text() if status_label is not None else ""
            if label == "鸣潮每日":
                rows.extend(
                    hud_group_rows("engine", ["daily"], state="running", detail=detail)
                )
            else:
                rows.append(HudRow(label, "", "running", "stop"))
        elif self.nte_launch_worker is not None:
            keys = self._hud_worker_keys(self._nte_launch_keys)
            run_label = schedule_plan_name(keys) or task_names(keys)
            rows.extend(
                hud_group_rows(
                    "worker", keys, state="running", detail="正在启动游戏…"
                )
            )
        elif self.worker is not None:
            keys = self._hud_worker_keys(self.worker.task_keys)
            run_label = str(getattr(self, "_active_run_label", "") or "") or (
                schedule_plan_name(keys) or task_names(keys)
            )
            rows.extend(
                hud_group_rows(
                    "worker",
                    keys,
                    state="running",
                    current_key=str(getattr(self.worker, "current_key", "") or ""),
                    detail=str(getattr(self, "_last_schedule_status", "") or ""),
                )
            )
        elif self._auto_sequence_active and self._active_auto_step is not None:
            kind, keys = self._active_auto_step
            run_label = schedule_plan_name(keys) or task_names(keys)
            detail = "等待游戏退出…" if self._auto_release_pending else ""
            rows.extend(hud_group_rows(kind, keys, state="running", detail=detail))
        if self._auto_sequence_active:
            for kind, keys in self._auto_plans:
                rows.extend(hud_group_rows(kind, keys, state="pending"))
        rows.extend(self._hud_queued_rows())
        final_title = title or run_label or "任务"
        failed = bool(getattr(self, "_run_failed", False)) or (
            bool(self._auto_sequence_active) and bool(getattr(self, "_auto_run_failed", False))
        )
        return {
            "caption": "running",
            "title": title,
            "final_title": final_title,
            "rows": rows,
            "failed": failed,
        }

    def _hud_final_snapshot(self, snapshot: dict) -> dict:
        title = str(
            snapshot.get("final_title") or snapshot.get("title") or "任务"
        )
        rows = snapshot.get("rows") or []
        status = str(self._last_schedule_status or "")
        snapshot_failed = bool(snapshot.get("failed"))
        lanes_failed = any(getattr(row, "state", "") == "failed" for row in rows)
        if self._run_hud_stop_requested or "停止" in status:
            caption, detail = "stopped", "已停止"
        elif snapshot_failed or lanes_failed or "失败" in status:
            caption, detail = "failed", self._hud_short(
                status if "失败" in status else "运行失败", 32
            )
        else:
            caption, detail = "done", "已完成"
        rows = [HudRow("本次运行", detail, caption, "run")]
        return {"caption": caption, "title": title, "rows": rows}

    def _hud_overlaps_game(self, hud: RunHud) -> bool:
        """True when the card sits on top of any game window of this desktop."""
        try:
            card = hud.card_global_rect()
        except Exception:  # noqa: BLE001 - be safe and stay click-through
            return True
        for key in getattr(self, "game_modules", {}):
            try:
                window = find_game_window(key)
                if window is None or not window.valid:
                    continue
                left, top, width, height = window.window_rect()
            except Exception:  # noqa: BLE001
                continue
            if width <= 0 or height <= 0:
                continue
            if card.intersects(QRect(int(left), int(top), int(width), int(height))):
                return True
        return False

    @staticmethod
    def _hud_hint(passthrough: bool, running: bool) -> str:
        if passthrough:
            return "鼠标穿透中 · F10 停止"
        if running:
            return "F9 / F10 停止"
        return "F9 重新运行 · 按 × 隐藏"

    def _sync_run_hud(self, update_passthrough: bool = True) -> None:
        try:
            self._sync_run_hud_inner(update_passthrough)
        except Exception as exc:  # noqa: BLE001 - the HUD must never break a run
            _append_runtime_log(f"run hud: {exc}")

    def _sync_run_hud_inner(self, update_passthrough: bool) -> None:
        if self._any_run_active():
            snapshot = self._hud_running_snapshot()
            self._run_hud_last_snapshot = snapshot
            if not self._run_hud_was_active:
                self._run_hud_was_active = True
                self._run_hud_snoozed = False
                self._run_hud_stop_requested = False
                self._run_hud_final = None
                self._run_hud_linger_until = 0.0
                update_passthrough = True
            if self._run_hud_snoozed:
                return
            hud = self._ensure_run_hud()
            hud.present(
                running=True,
                caption="running",
                title=snapshot["title"],
                rows=snapshot["rows"],
                hint=self._hud_hint(bool(self._run_hud_passthrough), True),
                passthrough=bool(self._run_hud_passthrough),
            )
            hud.reveal()
            if update_passthrough:
                self._run_hud_passthrough = self._hud_overlaps_game(hud)
            passive = bool(self._run_hud_passthrough)
            hud.present(
                running=True,
                caption="running",
                title=snapshot["title"],
                rows=snapshot["rows"],
                hint=self._hud_hint(passive, True),
                passthrough=passive,
            )
            return
        if self._run_hud_was_active:
            self._run_hud_was_active = False
            snapshot = self._run_hud_last_snapshot or {"title": "任务", "rows": []}
            final = self._hud_final_snapshot(snapshot)
            self._run_hud_final = final
            self._run_hud_linger_until = time.monotonic() + self._HUD_LINGER_SECONDS
            self._run_hud_passthrough = False
            if not self._run_hud_snoozed and self._run_hud is not None:
                hud = self._run_hud
                hud.present(
                    running=False,
                    caption=final["caption"],
                    title=final["title"],
                    rows=final["rows"],
                    hint=self._hud_hint(False, False),
                    passthrough=False,
                )
                hud.reveal()
            return
        hud = self._run_hud
        if hud is None or self._run_hud_snoozed or self._run_hud_final is None:
            return
        if time.monotonic() >= self._run_hud_linger_until:
            self._run_hud_final = None
            hud.hide()

    def stop_all(self) -> None:
        """Stop every running task, engine run and queued plan step."""
        if not self._any_run_active():
            self.append_log("全部停止：当前没有正在运行的任务。")
            self._append_schedule_log("全部停止：当前没有正在运行的任务。")
            self._refresh_run_indicators()
            return
        self.append_log("全部停止：正在停止所有任务…")
        self._run_hud_stop_requested = True
        self._append_schedule_log("全部停止：正在停止所有任务…")
        self._schedule_queue.clear()
        parallel_was_active = self._parallel_run is not None
        if self._parallel_run is not None:
            self._abort_parallel_run()
        elif self._auto_sequence_active:
            self._abort_auto_sequence()
        elif self._background_run_active:
            self._background_run_active = False
            self._background_plan_name = ""
            self._background_marker = ""
            if hasattr(self, "schedule_hint"):
                self.refresh_schedules()
        if self.nte_launch_worker is not None:
            self.nte_launch_worker.stop()
        if self.ww_engine_worker is not None:
            self.ww_page.daily.stop_button.setEnabled(False)
            board = self.boards.get("wuthering")
            if board is not None:
                board.set_status("正在停止…")
            self.ww_engine_controller.stop()
        if self.worker is not None:
            target = self.run_board or self._active_worker_target
            if target is not None:
                stop_button = getattr(target, "stop_button", None)
                if stop_button is not None:
                    stop_button.setEnabled(False)
                target.set_status("正在停止…")
            self.worker.stop()
        if hasattr(self, "schedule_status") and (
            not parallel_was_active or self._parallel_run is not None
        ):
            self.schedule_status.setText("当前步骤：正在停止…")
        self._refresh_run_indicators()

    # ---------------------------------------------------------- daily engine
    def start_ww_daily(self, auto: bool = False) -> None:
        if self._parallel_run is not None:
            self._append_ww_engine_log(
                "当前有并行计划正在运行，请等待结束或先停止并行计划。",
                self.ww_page.daily.log_view,
            )
            return
        launching = find_game_window("wuthering") is None
        if launching:
            self._append_ww_engine_log("未找到鸣潮窗口，正在启动游戏…", self.ww_page.daily.log_view)
            if not is_admin():
                self._append_ww_engine_log(
                    "提示：自动启动游戏需要管理员权限，请以管理员身份运行 GardenPilot。",
                    self.ww_page.daily.log_view,
                )
        settings = self.ww_page.daily.settings()
        save_daily_settings(settings)
        self._start_ww_engine(
            "daily",
            settings,
            self.ww_page.daily.log_view,
            self.ww_page.daily.status_label,
            start_status="正在启动游戏…" if launching else None,
        )

    def _start_ww_engine(
        self, mode: str, settings: dict, log_view, status_label, start_status: str | None = None
    ) -> None:
        if self._parallel_run is not None:
            return
        if self.ww_engine_thread is not None and self.ww_engine_thread.isRunning():
            return
        report_label = "鸣潮每日" if mode == "daily" else "角色循环"
        report_keys = ["daily"] if mode == "daily" else ["character"]
        self._last_schedule_status = ""
        self._active_ww_engine_label = report_label
        self._begin_report(report_label, report_keys, ["wuthering"])
        self.active_ww_engine_log = log_view
        self.active_ww_engine_status_label = status_label
        status_label.setText(start_status or "启动鸣潮每日流程…")
        self.ww_engine_controller.start(
            mode,
            settings,
            on_log=self._on_ww_engine_log,
            on_finished=self._on_ww_engine_finished_queued,
        )
        self._set_ww_engine_running(True)

    @Slot(str)
    def _on_ww_engine_log(self, message: str) -> None:
        log_view = self.active_ww_engine_log
        if log_view is not None:
            self._append_ww_engine_log(message, log_view)
        if self.report_recorder is not None:
            self.report_recorder.log(message)

    @Slot(bool)
    def _on_ww_engine_finished_queued(self, ok: bool) -> None:
        self._on_ww_engine_finished(ok, self.active_ww_engine_status_label)

    def stop_ww_engine(self) -> None:
        if self.ww_engine_worker is not None:
            self.ww_page.daily.stop_button.setEnabled(False)
            self.ww_engine_controller.stop()

    def _set_ww_engine_running(self, running: bool) -> None:
        running = bool(running)
        self.ww_page.daily.run_button.setEnabled(not running)
        self.ww_page.daily.run_button.setText("运行中…" if running else "运行任务")
        self.ww_page.daily.run_button.setProperty("running", running)
        _repolish(self.ww_page.daily.run_button)
        self.ww_page.daily.stop_button.setEnabled(running)
        try:
            self.ww_page.daily.set_running(running)
        except Exception as exc:  # noqa: BLE001 - the flow view must never stall a run
            _append_runtime_log(f"ww daily flow view: {exc}")
        for board in self.boards.values():
            button = getattr(board, "start_button", None)
            if button is None:
                button = getattr(board, "run_button", None)
            if button is not None:
                button.setEnabled(not running)
        self._refresh_run_indicators()

    def _append_ww_engine_log(self, message: str, log_view) -> None:
        append_log_line(log_view, message)
        if hasattr(self, "logs_page") and not message.startswith("每日任务："):
            self.logs_page.append("鸣潮每日", message)
        self._write_auto_log(message)
        if message.startswith("每日任务：") and "剩余约" not in message:
            self._append_schedule_log(message)

    def _on_ww_engine_finished(self, ok: bool, status_label) -> None:
        stopped = bool(
            self.ww_engine_worker is not None and self.ww_engine_worker.stop_event.is_set()
        )
        outcome = "stopped" if stopped else ("success" if ok else "failed")
        error = "" if ok or stopped else "每日任务引擎返回失败"
        _append_runtime_log(f"daily engine finished ok={ok} stopped={stopped}")
        if not ok and not stopped:
            self._auto_run_failed = True
        ww_engine_state = "已停止" if stopped else ("已完成" if ok else "运行失败")
        try:
            self._set_ww_engine_running(False)
            if status_label is not None:
                status_label.setText("已完成" if ok else "运行失败")
            self.set_status(ww_engine_state, self.boards.get("wuthering"))
            self._append_schedule_log("鸣潮每日：" + ww_engine_state)
        except Exception as exc:  # noqa: BLE001 - UI refresh must not block the next plan
            self.append_log(f"刷新每日任务状态失败：{exc}")
        finally:
            self.active_ww_engine_log = None
            self.active_ww_engine_status_label = None

        def after_report() -> None:
            if self.auto_mode and self._auto_sequence_active:
                if stopped:
                    self._abort_auto_sequence()
                else:
                    try:
                        self._auto_plan_step_finished()
                    except Exception as exc:  # noqa: BLE001 - never leak the run lock
                        self.append_log(f"自动计划衔接失败：{exc}")
                        self._abort_auto_sequence()
                return
            if self.auto_mode:
                self._release_auto_lock()
            if self.auto_mode and self.auto_exit:
                QTimer.singleShot(600, self._request_quit)
            elif self.auto_mode:
                self.append_log("自动任务完成，GardenPilot 保持运行。")

        try:
            self._finish_report(outcome, error, on_done=after_report)
        except Exception as exc:  # noqa: BLE001 - reporting must not stall the queue
            self.append_log(f"保存每日任务报告失败：{exc}")
            after_report()

    def on_failed(self, message: str, board: TaskBoard | None = None) -> None:
        if self.auto_mode and self._auto_sequence_active:
            self._auto_error = str(message)
            self._auto_run_failed = True
        self.set_status("运行失败", board)
        self.append_log("失败：" + str(message), board)
        self._append_schedule_log("失败：" + str(message), central=False)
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
        if str(message).startswith("开始任务："):
            self._sync_run_hud(update_passthrough=False)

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
        self._last_run_error = str(message)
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

    def on_finished(self, board: TaskBoard | None = None, stopped: bool = False) -> None:
        target = board or self.run_board
        outcome = "stopped" if stopped else ("failed" if self._run_failed else "success")
        label = getattr(self, "_active_run_label", "任务")
        error = self._last_run_error
        self._last_run_error = ""
        _append_runtime_log(
            f"worker finished target={type(target).__name__ if target else '?'} stopped={stopped}"
        )
        try:
            if target is not None:
                target.set_running(False)
            for button in self.nav_buttons:
                button.setEnabled(True)
            self.set_status(
                "已停止" if stopped else ("运行失败" if outcome == "failed" else "已完成"),
                target,
            )
            self._append_schedule_log(
                f"运行结束：{label}" + ("（有失败项）" if outcome == "failed" else "")
            )
        except Exception as exc:  # noqa: BLE001 - UI refresh must not block the queue
            self.append_log(f"刷新任务状态失败：{exc}")
        finally:
            self.run_board = None
            self._active_run_label = None
            exit_game = self._run_exit_game
            self._run_exit_game = False

        def after_report() -> None:
            if exit_game and not stopped and outcome == "success":
                game_key = str(getattr(target, "game_key", "") or "nte")
                try:
                    game_name = get_game(game_key).name
                except KeyError:
                    game_name = game_key
                launcher_note = "和启动器" if game_key == "nte" else ""
                self.append_log(
                    f"任务结束，正在关闭{game_name}游戏{launcher_note}…", target
                )

                def log_close(message: str) -> None:
                    self.append_log(message, target)
                    self._append_schedule_log(message)

                def done(close_ok: bool) -> None:
                    if close_ok and self._active_auto_game == game_key:
                        self._active_auto_game = ""

                def fail(message: str) -> None:
                    self.append_log(f"关闭{game_name}游戏失败：{message}", target)
                    done(False)

                def closer(emit) -> bool:
                    if game_key == "nte":
                        return bool(close_nte_session(emit))
                    return bool(close_game_session(game_key, emit))

                self._close_session_async(closer, log_close, done, on_error=fail)
            self._when_closes_done(
                lambda: self._continue_after_worker_finished(stopped, outcome)
            )

        try:
            self._finish_report(outcome, error, on_done=after_report)
        except Exception as exc:  # noqa: BLE001 - reporting must not stall the queue
            self.append_log(f"保存运行报告失败：{exc}")
            after_report()

    def _continue_after_worker_finished(self, stopped: bool, outcome: str) -> None:
        if self.auto_mode and self._auto_sequence_active:
            if stopped:
                self._abort_auto_sequence()
            else:
                try:
                    self._auto_plan_step_finished()
                except Exception as exc:  # noqa: BLE001 - never leak the run lock
                    self.append_log(f"自动计划衔接失败：{exc}")
                    self._abort_auto_sequence()
            return
        if self.auto_mode:
            self._release_auto_lock()
        if self.auto_mode and self.auto_exit:
            self.append_log("自动模式结束，准备退出。")
            QTimer.singleShot(600, self._request_quit)
        elif self.auto_mode:
            self.append_log("自动任务完成，GardenPilot 保持运行。")

    def _try_auto_lock(self, quiet: bool = False) -> bool:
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
            if not quiet:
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

    @staticmethod
    def _plan_target_game(kind: str, keys: list[str]) -> str:
        try:
            return "wuthering" if kind == "engine" else get_spec(keys[0]).game
        except Exception:
            return ""

    def _select_plan_board(self, keys: list[str], *, switch_ui: bool) -> TaskBoard | None:
        """Select the board and optional visible tab for one worker plan step."""
        for board in self.boards.values():
            select = getattr(board, "select_only", None)
            if callable(select):
                select(keys)
        first_game = get_spec(keys[0]).game
        if switch_ui:
            self._show_nav(get_game(first_game).name)
        board = self._lane_board_for_keys(keys)
        if switch_ui:
            if first_game == "wuthering":
                self.ww_page.show_tab(1)
            elif first_game == "dna":
                dna_page = getattr(self, "dna_page", None)
                if dna_page is not None and board in dna_page.panels:
                    dna_page.show_tab(dna_page.panels.index(board))
            elif first_game == "nte":
                nte_page = getattr(self, "nte_page", None)
                if nte_page is not None and board in nte_page.panels:
                    nte_page.show_tab(nte_page.panels.index(board))
        return board

    def _build_auto_plans(self, keys: list[str]) -> list[tuple[str, list[str]]]:
        """Turn the ordered schedule keys into executable plan groups."""
        plans: list[tuple[str, list[str]]] = []
        keys = group_task_keys(keys)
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
                for extra in active_nte_extras(extras):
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
            game = get_spec(key).game
            previous = plans[-1] if plans else None
            if (
                previous is not None
                and previous[0] == "worker"
                and get_spec(previous[1][0]).game == game
            ):
                previous[1].append(key)
            else:
                plans.append(("worker", [key]))
            seen.add(key)
        return plans

    def _run_next_auto_plan(self) -> None:
        try:
            self._run_next_auto_plan_inner()
        except Exception as exc:  # noqa: BLE001 - release the run lock on any setup error
            self.append_log(f"自动计划启动失败：{exc}")
            self._abort_auto_sequence(mark_done=False)

    def _run_next_auto_plan_inner(self) -> None:
        if not self._auto_sequence_active:
            return
        if self._auto_release_pending:
            return
        if (
            self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            self._schedule_auto_advance()
            return
        if not self._auto_plans:
            self._finish_auto_sequence()
            return
        kind, keys = self._auto_plans.pop(0)
        label = schedule_plan_name(keys)
        self._active_auto_label = label
        self._active_auto_step = (kind, list(keys))
        target_game = self._plan_target_game(kind, keys)
        if target_game and not self._release_auto_game_for_next(
            target_game,
            on_result=lambda ok, k=kind, ks=list(keys), lb=label: self._on_auto_release(
                ok, k, ks, lb
            ),
        ):
            return
        self._launch_auto_plan(kind, list(keys), label)

    def _on_auto_release(self, ok: bool, kind: str, keys: list[str], label: str) -> None:
        if not self._auto_sequence_active:
            return
        if not ok:
            self._auto_plans.insert(0, (kind, list(keys)))
            self._active_auto_label = None
            self._active_auto_step = None
            QTimer.singleShot(3000, self._run_next_auto_plan)
            return
        self._launch_auto_plan(kind, list(keys), label)

    def _launch_auto_plan(self, kind: str, keys: list[str], label: str) -> None:
        if kind == "engine":
            self._active_auto_game = "wuthering"
            if not self._background_run_active:
                self._show_nav("鸣潮")
                self.ww_page.show_tab(0)
            self.append_log("自动模式启动：" + label, self.boards.get("wuthering"))
            self._append_schedule_log(f"开始模块：{label}")
            QTimer.singleShot(300, self._auto_start_ww_daily)
            return
        first_game = get_spec(keys[0]).game
        self._active_auto_game = first_game
        board = self._select_plan_board(
            keys, switch_ui=not self._background_run_active
        )
        self.append_log("自动模式启动：" + label, board)
        self._append_schedule_log(f"开始模块：{label}")
        self.start(board, keys=keys, internal=True)

    def _release_auto_game_for_next(self, next_game: str, on_result=None) -> bool:
        """Close the previous game before the next module.

        Returns True when the caller may continue immediately; returns False
        after starting a background close which reports through on_result.
        """
        previous = self._active_auto_game
        if not previous or previous == next_game:
            return True
        try:
            game_name = get_game(previous).name
        except KeyError:
            self._active_auto_game = ""
            return True
        module = REGISTRY.get(previous)
        if module is None:
            self._active_auto_game = ""
            return True
        if self._auto_release_pending:
            return False
        self.append_log(f"自动模式：关闭{game_name}后再继续下一个模块…")
        self._append_schedule_log(f"等待{game_name}完全退出…")
        self._auto_release_pending = True

        def log(message: str) -> None:
            self.append_log(message)
            self._append_schedule_log(message)

        def done(closed: bool) -> None:
            self._auto_release_pending = False
            if closed:
                self._active_auto_game = ""
                self._append_schedule_log(f"{game_name}已完全退出，继续下一个模块。")
            else:
                self._append_schedule_log(f"{game_name}仍在退出，暂不启动下一个模块。")
                self.append_log(
                    f"自动模式：{game_name}仍有进程未退出，3 秒后重试，避免前后模块同时操作。"
                )
            if on_result is not None:
                on_result(bool(closed))

        def fail(message: str) -> None:
            log(f"关闭{game_name}失败：{message}")
            done(False)

        self._close_session_async(
            lambda log_cb: bool(module.close_session(log_cb)),
            log,
            done,
            on_error=fail,
        )
        return False

    def _auto_start_ww_daily(self) -> None:
        if not self._auto_sequence_active:
            return
        self.start_ww_daily()

    def _auto_plan_step_finished(self) -> None:
        if not self._auto_sequence_active:
            return
        label = getattr(self, "_active_auto_label", "当前模块")
        self._active_auto_label = None
        self._active_auto_step = None
        if self._auto_plans:
            self.append_log("自动模式：本项完成，等待上一模块完全退出后继续。")
            self._append_schedule_log(f"完成模块：{label}，准备下一项。")
        else:
            self._append_schedule_log(f"完成模块：{label}")
        self._schedule_auto_advance()

    def _schedule_auto_advance(self) -> None:
        if not self._auto_sequence_active or self._auto_advance_pending:
            return
        self._auto_advance_pending = True
        self._auto_advance_attempts = 0
        self._auto_advance_logged = False
        QTimer.singleShot(1200, self._auto_advance_when_idle)

    def _auto_advance_when_idle(self) -> None:
        if not self._auto_sequence_active:
            self._auto_advance_pending = False
            return
        busy = bool(
            self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
            or self._auto_release_pending
        )
        if busy:
            self._auto_advance_attempts += 1
            if not self._auto_advance_logged and self._auto_advance_attempts >= 3:
                self._auto_advance_logged = True
                self.append_log("自动模式：等待上一模块的工作线程和游戏进程完全退出…")
                self._append_schedule_log("等待上一模块完全退出…")
            if self._auto_advance_attempts > 300:
                self._auto_advance_pending = False
                self.append_log("自动模式：上一模块超过 2 分钟仍未退出，停止后续模块。")
                self._append_schedule_log("上一模块未退出，停止后续模块。")
                self._abort_auto_sequence(mark_done=False)
                return
            QTimer.singleShot(400, self._auto_advance_when_idle)
            return
        self._auto_advance_pending = False
        self._auto_advance_attempts = 0
        self._auto_advance_logged = False
        if not self._auto_plans:
            self._finish_auto_sequence()
            return
        self._run_next_auto_plan()

    def _finish_auto_sequence(self) -> None:
        notification = self._aggregate_auto_summary()
        background = self._background_run_active
        if self.auto_keys and not self._auto_run_failed:
            self._mark_plan_done(self.auto_keys)
        elif self._auto_run_failed:
            self.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        self._auto_sequence_active = False
        self._auto_plans = []
        self._active_auto_label = None
        self._active_auto_step = None
        self._active_auto_game = ""
        self._auto_advance_pending = False
        self._auto_advance_attempts = 0
        self._release_auto_lock()
        self._append_schedule_log("全部计划模块已完成。")
        if notification and (self._auto_summaries or self._auto_run_failed):
            self._notify_run_finished(notification, is_auto=True)
        self._auto_summaries = []
        self._auto_started_at = ""
        self._auto_error = ""

        def finish_tail() -> None:
            if background:
                self._background_run_active = False
                self._background_plan_name = ""
                self._background_marker = ""
                self._auto_started = False
                self.auto_mode = False
                self.auto_exit = False
                self._refresh_run_indicators()
                if hasattr(self, "schedule_hint"):
                    self.refresh_schedules()
                self.append_log("后台计划完成，GardenPilot 继续在托盘运行。")
                self._append_schedule_log("后台计划完成，继续在托盘运行。")
                QTimer.singleShot(1500, self._pump_schedule_queue)
                return
            if self.auto_exit:
                if self._serverchan_pending:
                    self._quit_after_notifications = True
                    self.append_log("自动模式结束，等待 Server酱通知发送后退出。")
                else:
                    self.append_log("自动模式结束，准备退出。")
                    QTimer.singleShot(600, self._request_quit)
            else:
                self.append_log("自动任务完成，GardenPilot 保持运行。")
                QTimer.singleShot(1500, self._pump_schedule_queue)

        self._when_closes_done(finish_tail)

    def _abort_auto_sequence(self, mark_done: bool = True) -> None:
        if not self._auto_sequence_active:
            return
        notification = self._aggregate_auto_summary(
            "failed" if self._auto_run_failed else "stopped"
        )
        background = self._background_run_active
        if self.auto_keys and mark_done:
            # A user stop also counts as today's attempt so the background
            # dispatcher does not immediately restart the same plan.
            self._mark_plan_done(self.auto_keys)
        self._auto_sequence_active = False
        self._auto_plans = []
        self._active_auto_label = None
        self._active_auto_step = None
        self._active_auto_game = ""
        self._auto_advance_pending = False
        self._auto_advance_attempts = 0
        self._schedule_queue.clear()
        self._background_run_active = False
        self._background_plan_name = ""
        self._background_marker = ""
        self._release_auto_lock()
        self._refresh_run_indicators()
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
        if notification and (self._auto_summaries or self._auto_run_failed):
            self._notify_run_finished(notification, is_auto=True)
        self._auto_summaries = []
        self._auto_started_at = ""
        self._auto_error = ""
        if background:
            self.append_log("后台计划已停止，继续在托盘运行。")

    @staticmethod
    def _resolve_run_outcome(outcome: str | None, summaries: list[dict], failed: bool) -> str:
        if outcome is not None:
            return outcome
        if failed or any(item.get("outcome") == "failed" for item in summaries):
            return "failed"
        if any(item.get("outcome") == "stopped" for item in summaries):
            return "stopped"
        return "success"

    @staticmethod
    def _latest_summary_path(summaries: list[dict], key: str) -> str:
        return next(
            (
                str(item.get(key) or "")
                for item in reversed(summaries)
                if item.get(key)
            ),
            "",
        )

    @staticmethod
    def _summary_failures(summaries: list[dict]) -> list[dict]:
        failures: list[dict] = []
        for item in summaries:
            if item.get("outcome") != "failed":
                continue
            module_label = str(item.get("module") or "").strip()
            failures.append(
                {
                    "game": str(item.get("game") or "").strip(),
                    "module": module_label,
                    "flow": str(item.get("flow") or "").strip() or module_label,
                    "error": str(item.get("error") or "").strip(),
                }
            )
        return failures

    def _build_run_summary(
        self,
        *,
        label: str,
        outcome: str,
        summaries: list[dict],
        tasks: list[str],
        started_at: str,
        seconds: int,
        errors: list[str],
        failures: list[dict],
        task_results: list[dict] | None = None,
    ) -> dict:
        return {
            "label": label,
            "outcome": outcome,
            "issues": sum(int(item.get("issues") or 0) for item in summaries),
            "seconds": seconds,
            "tasks": tasks,
            "task_results": list(task_results or []),
            "started_at": started_at,
            "error": "；".join(errors),
            "failures": failures,
            "report_path": self._latest_summary_path(summaries, "report_path"),
            "daily_report_path": self._latest_summary_path(summaries, "daily_report_path"),
        }

    def _aggregate_auto_summary(self, outcome: str | None = None) -> dict:
        summaries = list(self._auto_summaries)
        label = self._background_plan_name or schedule_plan_name(self.auto_keys) or "计划任务"
        outcome = self._resolve_run_outcome(outcome, summaries, self._auto_run_failed)
        tasks: list[str] = []
        for item in summaries:
            for task in item.get("tasks") or []:
                if task and task not in tasks:
                    tasks.append(str(task))
        compact = notification_task_label(self.auto_keys)
        if compact:
            tasks = [compact]
        if not tasks:
            tasks = [label]
        errors: list[str] = [self._auto_error] if self._auto_error else []
        for item in summaries:
            error = str(item.get("error") or "").strip()
            if error and error not in errors:
                errors.append(error)
        failures = self._summary_failures(summaries)
        if not failures and self._auto_error:
            failures.append(
                {
                    "game": "",
                    "module": label,
                    "flow": label,
                    "error": str(self._auto_error).strip(),
                }
            )
        task_results = [
            entry
            for entry in (_task_result_entry(item) for item in summaries)
            if entry is not None
        ]
        if not task_results:
            task_results.append(
                {
                    "name": label,
                    "outcome": outcome,
                    "flow": "",
                    "error": str(self._auto_error).strip(),
                }
            )
        elif outcome == "failed" and not any(
            row["outcome"] == "failed" for row in task_results
        ):
            task_results.append(
                {
                    "name": self._active_auto_label or label,
                    "outcome": "failed",
                    "flow": label,
                    "error": str(self._auto_error).strip(),
                }
            )
        return self._build_run_summary(
            label=label,
            outcome=outcome,
            summaries=summaries,
            tasks=tasks,
            started_at=self._auto_started_at,
            seconds=sum(int(item.get("seconds") or 0) for item in summaries),
            errors=errors,
            failures=failures,
            task_results=task_results,
        )

    def _begin_auto_sequence(
        self,
        keys: list[str],
        exit_after: bool,
    ) -> None:
        self.auto_keys = list(keys)
        self.auto_exit = bool(exit_after)
        self.auto_mode = True
        self._active_auto_game = ""
        self._active_auto_step = None
        self._last_schedule_status = ""
        self._auto_advance_pending = False
        self._auto_advance_attempts = 0
        self._auto_advance_logged = False
        self._auto_run_failed = False
        self._auto_summaries = []
        self._auto_started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._auto_error = ""
        self._auto_plans = self._build_auto_plans(list(self.auto_keys))
        if not self._auto_plans:
            self.append_log("自动模式：没有可执行的每日任务，跳过。")
            self._append_schedule_log("没有可执行的计划模块，跳过。")
            self._finish_auto_sequence()
            return
        self._auto_sequence_active = True
        sequence_text = " → ".join(
            schedule_plan_name(keys) for _kind, keys in self._auto_plans
        )
        self.append_log("自动模式顺序：" + sequence_text)
        self._append_schedule_log("计划顺序（按卡片依次执行）：" + sequence_text)
        self._run_next_auto_plan()

    def start_auto(self) -> None:
        if self._auto_started:
            return
        if self.auto_keys:
            filtered = self._apply_one_off_skips(self.auto_keys)
            if not filtered:
                message = "一次性计划接管：今天的任务由一次性计划执行，主计划跳过。"
                self.append_log(message)
                self._append_schedule_log(message)
                if self.auto_exit:
                    QTimer.singleShot(600, self._request_quit)
                return
            self.auto_keys = filtered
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
        cloud_keys, client_keys = split_plan_lanes(keys)
        if cloud_keys and client_keys:
            return self._start_parallel_background_plan(
                keys,
                name,
                cloud_keys=cloud_keys,
                client_keys=client_keys,
                marker=marker,
            )
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self._parallel_run is not None
            or self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            return False
        if not self._try_auto_lock(quiet=True):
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
        self._refresh_run_indicators()
        try:
            self._begin_auto_sequence(
                keys,
                exit_after=False,
            )
        except Exception as exc:  # noqa: BLE001 - never leave the background run stuck
            self.append_log(f"后台计划启动失败：{exc}")
            self._abort_auto_sequence(mark_done=False)
            return False
        return True

    # ------------------------------------------------ parallel plan lanes
    def _start_parallel_background_plan(
        self,
        keys: list[str],
        name: str,
        cloud_keys: list[str],
        client_keys: list[str],
        marker: str | None = None,
    ) -> bool:
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self._parallel_run is not None
            or self.worker is not None
            or self.ww_engine_worker is not None
            or self.nte_launch_worker is not None
        ):
            return False
        if not self._try_auto_lock(quiet=True):
            now = time.time()
            if now - self._schedule_skip_logged_at >= 60.0:
                self._schedule_skip_logged_at = now
                self.append_log("后台计划：另一个 GardenPilot 任务正在运行，稍后重试。")
            return False
        lanes: list[AutoLaneState] = []
        for lane_id, label, lane_keys in (
            ("cloud", "云游戏轨", list(cloud_keys)),
            ("client", "客户端轨", list(client_keys)),
        ):
            groups = self._build_auto_plans(lane_keys)
            if not groups:
                continue
            lanes.append(
                AutoLaneState(
                    lane_id,
                    label,
                    lane_keys,
                    groups,
                )
            )
        if not lanes:
            self._release_auto_lock()
            return False
        self._background_run_active = True
        self._background_plan_name = name
        self._background_marker = marker or "_".join(str(key) for key in keys)
        self._auto_started = True
        self.auto_wait_previous = False
        self.auto_mode = True
        self.auto_exit = False
        self.auto_keys = list(keys)
        self._auto_sequence_active = True
        self._auto_error = ""
        self._auto_run_failed = False
        self._auto_summaries = []
        self._auto_started_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self._parallel_statuses = {}
        self._last_schedule_status = ""
        run = ParallelAutoRun(name, self._background_marker, list(keys), lanes)
        self._parallel_run = run
        self.append_log(f"后台计划触发：{name}（{task_names(keys)}）")
        self._append_schedule_log(f"后台计划触发：{name}")
        lane_text = "；".join(
            f"{lane.label}：{schedule_plan_name(lane.task_keys)}" for lane in lanes
        )
        self.append_log("并行计划轨道：" + lane_text)
        self._append_schedule_log("并行计划轨道：" + lane_text)
        self._refresh_run_indicators()
        for lane in lanes:
            QTimer.singleShot(
                0, lambda lane_id=lane.lane_id: self._advance_parallel_lane(lane_id)
            )
        return True

    def _lane_callbacks(self, lane: AutoLaneState) -> AutoLaneCallbacks:
        if lane.callbacks is None:
            lane.callbacks = AutoLaneCallbacks(self, lane.lane_id)
        return lane.callbacks

    def _lane_board_for_keys(self, keys) -> TaskBoard | None:
        try:
            first_game = get_spec(keys[0]).game
        except Exception:
            return None
        if first_game == "nte":
            return self._nte_board_for_keys(keys)
        if first_game == "dna":
            return self._dna_board_for_keys(keys)
        return self.boards.get(first_game)

    def _format_parallel_status(self) -> str:
        parts: list[str] = []
        order: list[str] = []
        run = self._parallel_run
        if run is not None:
            order = list(run.lanes.keys())
        for lane_id in order or list(self._parallel_statuses.keys()):
            text = self._parallel_statuses.get(lane_id, "")
            if text:
                parts.append(text)
        return " ｜ ".join(parts)

    def _set_lane_status(
        self, lane: AutoLaneState, message: str, board: TaskBoard | None = None
    ) -> None:
        if board is not None:
            board.set_status(message)
        text_value = str(message or "").strip()
        if not text_value:
            return
        if lane.last_status == text_value:
            return
        lane.last_status = text_value
        self._parallel_statuses[lane.lane_id] = f"{lane.label}：{text_value}"
        combined = self._format_parallel_status()
        if combined:
            self._last_schedule_status = combined
            if hasattr(self, "schedule_status"):
                self.schedule_status.setText("当前步骤：" + combined)
            tray = getattr(self, "tray", None)
            if tray is not None:
                tray.setToolTip("GardenPilot · " + combined)
        self._append_schedule_log(f"{lane.label}：{text_value}")
        self._sync_run_hud(update_passthrough=False)

    def _begin_lane_report(
        self, lane: AutoLaneState, label: str, task_keys, game_keys
    ) -> None:
        old = lane.recorder
        if old is not None:
            BackgroundTask(self).start(lambda _log: old.finish("stopped"))
        lane.recorder = RunReportRecorder(label, list(task_keys), list(game_keys))
        lane.recorder.start()

    def _finish_lane_report(
        self,
        lane: AutoLaneState,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        recorder = lane.recorder
        lane.recorder = None
        if recorder is None:
            if on_done is not None:
                on_done()
            return
        if blocking:
            # 停止/退出路径需要同步拿到摘要，避免聚合时缺项。
            def record(summary) -> None:
                if summary is not None:
                    lane.summaries.append(summary)

            self._finish_report_recorder(
                recorder, outcome, error, on_done=record, blocking=True
            )
            if on_done is not None:
                on_done()
            return

        def complete(summary) -> None:
            if summary is not None:
                lane.summaries.append(summary)
            if on_done is not None:
                on_done()

        try:
            self._finish_report_recorder(recorder, outcome, error, on_done=complete)
        except Exception as exc:  # noqa: BLE001 - reporting must not stall a lane
            self.append_log(f"保存运行报告失败：{exc}")
            if on_done is not None:
                on_done()

    def _advance_parallel_lane(self, lane_id: str) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        if lane_id in self._lane_release_pending:
            return
        if lane.active_kind or lane.thread is not None or lane.worker is not None:
            return
        if not lane.groups:
            self._finish_parallel_lane(lane_id)
            return
        kind, keys = lane.groups.pop(0)
        keys = list(keys)
        lane.current_kind = kind
        lane.current_keys = list(keys)
        lane.step_failed = False
        lane.step_error = ""
        target_game = self._plan_target_game(kind, keys)
        if target_game and not self._release_lane_game_for_next(
            lane,
            target_game,
            on_result=lambda ok, lid=lane_id: self._resume_parallel_lane_release(lid, ok),
        ):
            return
        self._start_parallel_lane_step(lane_id, lane, kind, keys)

    def _resume_parallel_lane_release(self, lane_id: str, ok: bool) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        kind = lane.current_kind
        keys = list(lane.current_keys)
        if not ok:
            if kind and keys:
                lane.groups.insert(0, (kind, keys))
            lane.current_kind = ""
            lane.current_keys = []
            QTimer.singleShot(
                3000, lambda lid=lane_id: self._advance_parallel_lane(lid)
            )
            return
        self._start_parallel_lane_step(lane_id, lane, kind, keys)

    def _start_parallel_lane_step(
        self, lane_id: str, lane: AutoLaneState, kind: str, keys: list[str]
    ) -> None:
        if kind == "engine":
            lane.active_game = "wuthering"
            lane.active_label = schedule_plan_name(keys) or "鸣潮每日"
            lane.active_kind = "ww_starting"
            board = self.boards.get("wuthering")
            self.append_log(
                "自动模式启动：" + lane.active_label + f"（{lane.label}）", board
            )
            self._append_schedule_log(
                f"开始模块（{lane.label}）：{lane.active_label}"
            )
            QTimer.singleShot(
                300, lambda lid=lane_id, group=keys: self._start_lane_ww_engine(lid, group)
            )
            return
        lane.active_game = self._plan_target_game(kind, keys)
        lane.active_label = schedule_plan_name(keys) or task_names(keys)
        lane.active_kind = "worker_starting"
        board = self._select_plan_board(keys, switch_ui=False)
        self.append_log(
            "自动模式启动：" + lane.active_label + f"（{lane.label}）", board
        )
        self._append_schedule_log(f"开始模块（{lane.label}）：{lane.active_label}")
        QTimer.singleShot(
            0,
            lambda lid=lane_id, group=keys: self._start_lane_worker_group(
                lid, group, True
            ),
        )

    def _start_lane_ww_engine(self, lane_id: str, keys: list[str]) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.active_kind != "ww_starting":
            return
        launching = find_game_window("wuthering") is None
        if launching:
            self._append_ww_engine_log("未找到鸣潮窗口，正在启动游戏…", self.ww_page.daily.log_view)
            if not is_admin():
                self._append_ww_engine_log(
                    "提示：自动启动游戏需要管理员权限，请以管理员身份运行 GardenPilot。",
                    self.ww_page.daily.log_view,
                )
        settings = self.ww_page.daily.settings()
        save_daily_settings(settings)
        self._begin_lane_report(lane, "鸣潮每日", ["daily"], ["wuthering"])
        status_label = self.ww_page.daily.status_label
        if status_label is not None:
            status_label.setText(
                "正在启动游戏…" if launching else "启动鸣潮每日流程…"
            )
        callbacks = self._lane_callbacks(lane)

        def bind(thread: QThread, worker) -> None:
            lane.thread = thread
            lane.worker = worker
            lane.active_kind = "ww_engine"
            lane.target = self.boards.get("wuthering")

        launch_ww_engine(
            self,
            "daily",
            settings,
            log_targets=(callbacks.ww_log,),
            finished_targets=(callbacks.ww_finished,),
            thread_finished=lambda th, lid=lane_id: self._clear_lane_thread(lid, th),
            bind=bind,
        )
        self._set_ww_engine_running(True)

    def _on_lane_ww_log(self, lane_id: str, message: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        if self.ww_page.daily.log_view is not None:
            self._append_ww_engine_log(message, self.ww_page.daily.log_view)
        if lane.recorder is not None:
            lane.recorder.log(message)

    def _on_lane_ww_finished(self, lane_id: str, ok: bool) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        worker = lane.worker
        stopped = bool(
            run.aborted
            or lane.stopping
            or (
                worker is not None
                and getattr(worker, "stop_event", None) is not None
                and worker.stop_event.is_set()
            )
        )
        outcome = "stopped" if stopped else ("success" if ok else "failed")
        error = "" if ok or stopped else "每日任务引擎返回失败"
        _append_runtime_log(
            f"parallel ww finished lane={lane_id} ok={ok} stopped={stopped}"
        )
        if not ok and not stopped:
            lane.failed = True
            lane.error = error
        state_text = "已停止" if stopped else ("已完成" if ok else "运行失败")
        try:
            self._set_ww_engine_running(False)
            if self.ww_page.daily.status_label is not None:
                self.ww_page.daily.status_label.setText(state_text)
            self._set_lane_status(
                lane, state_text, self.boards.get("wuthering")
            )
            self._append_schedule_log(f"鸣潮每日（{lane.label}）：" + state_text)
        except Exception as exc:  # noqa: BLE001 - UI refresh must not stall the lane
            self.append_log(f"刷新每日任务状态失败：{exc}")

        def after_report() -> None:
            lane.active_kind = ""
            lane.current_kind = ""
            lane.current_keys = []
            if run.aborted or stopped:
                lane.done = True
                self._maybe_finalize_aborted_parallel_run()
                return
            self._schedule_parallel_lane_advance(lane_id, 500)

        self._finish_lane_report(lane, outcome, error, on_done=after_report)

    def _start_lane_worker_group(
        self, lane_id: str, keys: list[str], allow_launch: bool = True
    ) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done or lane.active_kind != "worker_starting":
            return
        try:
            first_game = get_spec(keys[0]).game
        except Exception as exc:  # noqa: BLE001 - surfaced on the lane
            lane.failed = True
            lane.error = str(exc)
            lane.active_kind = ""
            self._append_schedule_log(f"{lane.label}启动失败：{exc}")
            self._schedule_parallel_lane_advance(lane_id, 0)
            return
        if (
            first_game == "nte"
            and allow_launch
            and find_game_window(get_game("nte")) is None
        ):
            self._start_lane_nte_launch(lane_id, keys)
            return
        module = REGISTRY.get(first_game)
        if not getattr(module, "owns_game_session", False):
            game = get_game(first_game)
            if find_game_window(game) is None:
                message = f"没有找到{game.name}窗口，请先启动游戏并进入大世界"
                self.append_log("自动模式：" + message, lane.target)
                lane.failed = True
                lane.step_failed = True
                lane.error = message
                lane.step_error = message
                lane.active_kind = ""
                lane.current_kind = ""
                lane.current_keys = []
                self._set_lane_status(lane, "运行失败", lane.target)
                self._append_schedule_log(f"{lane.label}失败：{message}")
                self._schedule_parallel_lane_advance(lane_id, 0)
                return
        target = self._lane_board_for_keys(keys)
        if first_game in ("nte", "wuthering"):
            ensure_game_window_size(
                get_game(first_game),
                lambda message, t=target: self.append_log(message, t),
            )
        if not getattr(lane, "active_game", ""):
            lane.active_game = first_game
        game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
        run_label = report_task_label(keys) or task_names(keys)
        self._begin_lane_report(lane, run_label, keys, game_keys)
        if "dna" in game_keys:
            from garden_pilot.dna.tasks import set_close_on_finish

            set_close_on_finish(True)
        use_ocr = bool(target.ocr_check.isChecked()) if target is not None else True
        foreground = (
            bool(target.foreground_check.isChecked()) if target is not None else False
        )
        thread = QThread(self)
        worker = Worker(keys, use_ocr, foreground)
        callbacks = self._lane_callbacks(lane)
        lane.thread = thread
        lane.worker = worker
        lane.active_kind = "worker"
        lane.target = target
        lane.run_exit_game = bool(
            target is not None
            and getattr(target, "exit_after_check", None) is not None
            and target.exit_after_check.isChecked()
        )
        self._launch_worker(
            thread,
            worker,
            connections=(
                (worker.log, callbacks.worker_log),
                (worker.status, callbacks.worker_status),
                (worker.preview, callbacks.worker_preview),
                (worker.failed, callbacks.worker_failed),
                (worker.finished, callbacks.worker_finished),
            ),
            on_thread_finished=lambda th=thread, lid=lane_id: self._clear_lane_thread(lid, th),
        )
        if target is not None:
            target.set_running(True)
            self._set_lane_status(lane, "运行中", target)
        self.append_log(f"开始运行：{run_label}（{lane.label}）", target)
        self._append_schedule_log(f"开始运行（{lane.label}）：{run_label}")
        self._refresh_run_indicators()
        _append_runtime_log(
            f"parallel worker start lane={lane_id} keys={keys} game={first_game}"
        )

    def _start_lane_nte_launch(self, lane_id: str, keys: list[str]) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.active_kind != "worker_starting":
            return
        target = self._lane_board_for_keys(keys)
        lane.target = target
        self.append_log("未找到异环窗口，正在启动游戏…", target)
        if not is_admin():
            self.append_log(
                "提示：自动启动异环需要管理员权限，请以管理员身份运行 GardenPilot。",
                target,
            )
        if target is not None:
            target.set_running(True)
            target.set_status("正在启动异环…")
        callbacks = self._lane_callbacks(lane)
        launched: dict[str, QThread] = {}

        def bind(thread: QThread, worker: NteLaunchWorker) -> None:
            launched["thread"] = thread
            lane.thread = thread
            lane.worker = worker
            lane.active_kind = "nte_launch"

        def on_thread_finished() -> None:
            self._clear_lane_thread(lane_id, launched["thread"])

        launch_nte_thread(
            self,
            log_targets=(callbacks.launch_log,),
            finished_targets=(callbacks.launch_finished,),
            thread_finished=on_thread_finished,
            bind=bind,
        )

    def _on_lane_launch_log(self, lane_id: str, message: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        self.append_log(message, lane.target)
        if not message.startswith("正在等待异环启动器"):
            self._append_schedule_log(f"{lane.label}：{message}")

    def _on_lane_launch_finished(self, lane_id: str, ok: bool) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        worker = lane.worker
        cancelled = bool(
            run.aborted
            or lane.stopping
            or (
                worker is not None
                and getattr(worker, "stop_event", None) is not None
                and worker.stop_event.is_set()
            )
        )
        if not ok and not cancelled:
            lane.failed = True
            lane.error = "异环启动失败。"
        _append_runtime_log(
            f"parallel nte launch finished lane={lane_id} ok={ok} cancelled={cancelled}"
        )
        self._append_schedule_log(
            "异环启动完成，开始执行任务。"
            if ok
            else ("异环启动已停止。" if cancelled else "异环启动失败。")
        )
        if lane.target is not None:
            lane.target.set_running(False)
        if run.aborted or cancelled:
            lane.active_kind = ""
            lane.current_kind = ""
            lane.current_keys = []
            lane.done = True
            self._maybe_finalize_aborted_parallel_run()
            return
        if ok:
            if lane.target is not None:
                lane.target.set_status("启动完成")
            QTimer.singleShot(
                0, lambda lid=lane_id: self._wait_lane_launch_then_worker(lid, 0)
            )
            return
        if lane.target is not None:
            lane.target.set_status("启动失败")
        self.append_log("自动模式：未能启动异环，跳过本项。", lane.target)
        lane.active_kind = ""
        lane.current_kind = ""
        lane.current_keys = []
        self._schedule_parallel_lane_advance(lane_id, 0)

    def _wait_lane_launch_then_worker(self, lane_id: str, attempts: int = 0) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done or lane.active_kind != "nte_launch":
            return
        if lane.thread is not None or lane.worker is not None:
            if attempts > 300:
                lane.failed = True
                lane.error = "异环启动线程未及时退出。"
                self._abort_parallel_run(mark_done=False)
                return
            QTimer.singleShot(
                200, lambda: self._wait_lane_launch_then_worker(lane_id, attempts + 1)
            )
            return
        lane.active_kind = "worker_starting"
        self._start_lane_worker_group(lane_id, list(lane.current_keys), False)

    def _on_lane_worker_log(self, lane_id: str, message: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        self.append_log(message, lane.target)
        if lane.recorder is not None:
            lane.recorder.log(message)
        if str(message).startswith("开始任务："):
            self._sync_run_hud(update_passthrough=False)

    def _on_lane_worker_status(self, lane_id: str, message: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        self._set_lane_status(lane, message, lane.target)

    def _on_lane_worker_preview(self, lane_id: str, frame) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        if lane.recorder is not None:
            lane.recorder.frame(frame)
        self.show_frame(frame, lane.target)

    def _on_lane_worker_failed(self, lane_id: str, message: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        text_value = str(message)
        lane.step_failed = True
        lane.step_error = text_value
        lane.failed = True
        lane.error = text_value
        if lane.recorder is not None:
            lane.recorder.add_issue("运行失败", text_value)
        self._set_lane_status(lane, "运行失败", lane.target)
        self._append_schedule_log(f"失败（{lane.label}）：" + text_value)

    def _on_lane_worker_finished(self, lane_id: str) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        worker = lane.worker
        stopped = bool(
            run.aborted
            or lane.stopping
            or (worker is not None and getattr(worker, "stop_requested", False))
        )
        outcome = "stopped" if stopped else (
            "failed" if lane.step_failed else "success"
        )
        label = lane.active_label or schedule_plan_name(lane.current_keys) or "任务"
        error = lane.step_error if outcome == "failed" else ""
        _append_runtime_log(
            f"parallel worker finished lane={lane_id} outcome={outcome} "
            f"target={type(lane.target).__name__ if lane.target else '?'}"
        )
        target = lane.target
        try:
            if target is not None:
                target.set_running(False)
            state_text = {
                "stopped": "已停止",
                "failed": "运行失败",
            }.get(outcome, "已完成")
            self._set_lane_status(lane, state_text, target)
            self._append_schedule_log(
                f"运行结束（{lane.label}）：{label}"
                + ("（有失败项）" if outcome == "failed" else "")
            )
        except Exception as exc:  # noqa: BLE001 - UI refresh must not stall a lane
            self.append_log(f"刷新任务状态失败：{exc}")
        exit_game = lane.run_exit_game
        lane.run_exit_game = False

        def advance() -> None:
            if run.aborted or stopped:
                lane.done = True
                self._maybe_finalize_aborted_parallel_run()
                return
            self._schedule_parallel_lane_advance(lane_id, 600)

        def after_report() -> None:
            lane.step_failed = False
            lane.step_error = ""
            lane.active_kind = ""
            lane.current_kind = ""
            lane.current_keys = []
            if exit_game and not stopped and outcome == "success":
                self._close_lane_target_game(lane, target, on_done=lambda _ok: advance())
                return
            advance()

        self._finish_lane_report(lane, outcome, error, on_done=after_report)

    def _clear_lane_thread(self, lane_id: str, thread) -> None:
        run = self._parallel_run
        if run is None:
            return
        lane = run.lanes.get(lane_id)
        if lane is None:
            return
        if lane.thread is thread:
            lane.thread = None
            lane.worker = None
        if run.aborted:
            self._maybe_finalize_aborted_parallel_run()

    def _schedule_parallel_lane_advance(self, lane_id: str, delay: int = 600) -> None:
        QTimer.singleShot(
            int(delay), lambda lid=lane_id: self._wait_and_advance_parallel_lane(lid, 0)
        )

    def _wait_and_advance_parallel_lane(
        self, lane_id: str, attempts: int = 0
    ) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return
        if lane.thread is not None or lane.worker is not None or lane.active_kind:
            if attempts > 300:
                lane.failed = True
                lane.error = "上一模块超过 60 秒仍未退出，已停止并行计划。"
                self.append_log(
                    f"{lane.label}：上一模块超过 60 秒仍未退出，停止后续模块。"
                )
                self._append_schedule_log(
                    f"{lane.label}：上一模块未退出，停止后续模块。"
                )
                self._abort_parallel_run(mark_done=False)
                return
            QTimer.singleShot(
                200,
                lambda: self._wait_and_advance_parallel_lane(lane_id, attempts + 1),
            )
            return
        self._advance_parallel_lane(lane_id)

    def _release_lane_game_for_next(
        self, lane: AutoLaneState, next_game: str, on_result=None
    ) -> bool:
        previous = lane.active_game
        if not previous or previous == next_game:
            return True
        try:
            game_name = get_game(previous).name
        except KeyError:
            lane.active_game = ""
            return True
        module = REGISTRY.get(previous)
        if module is None:
            lane.active_game = ""
            return True
        if lane.lane_id in self._lane_release_pending:
            return False
        self._lane_release_pending.add(lane.lane_id)
        self.append_log(
            f"自动模式（{lane.label}）：关闭{game_name}后再继续下一个模块…"
        )
        self._append_schedule_log(f"{lane.label}：等待{game_name}完全退出…")

        def log(message: str) -> None:
            self.append_log(message)
            self._append_schedule_log(message)

        def done(closed: bool) -> None:
            self._lane_release_pending.discard(lane.lane_id)
            if closed:
                lane.active_game = ""
                self._append_schedule_log(
                    f"{lane.label}：{game_name}已完全退出，继续下一个模块。"
                )
            else:
                self._append_schedule_log(
                    f"{lane.label}：{game_name}仍在退出，暂不启动下一个模块。"
                )
                self.append_log(
                    f"自动模式（{lane.label}）：{game_name}仍有进程未退出，3 秒后重试，"
                    "避免前后模块同时操作。"
                )
            if on_result is not None:
                on_result(bool(closed))

        def fail(message: str) -> None:
            log(f"关闭{game_name}失败：{message}")
            done(False)

        self._close_session_async(
            lambda log_cb: bool(module.close_session(log_cb)),
            log,
            done,
            on_error=fail,
        )
        return False

    def _close_lane_target_game(self, lane: AutoLaneState, target, on_done=None) -> None:
        if target is None:
            if on_done is not None:
                on_done(False)
            return
        game_key = str(getattr(target, "game_key", "") or "")
        if not game_key:
            if on_done is not None:
                on_done(False)
            return
        try:
            game_name = get_game(game_key).name
        except KeyError:
            if on_done is not None:
                on_done(False)
            return
        launcher_note = "和启动器" if game_key == "nte" else ""
        self.append_log(
            f"任务结束，正在关闭{game_name}游戏{launcher_note}…", target
        )

        def log_close(message: str) -> None:
            self.append_log(message, target)
            self._append_schedule_log(message)

        def done(close_ok: bool) -> None:
            if close_ok and lane.active_game == game_key:
                lane.active_game = ""
            if on_done is not None:
                on_done(bool(close_ok))

        def fail(message: str) -> None:
            self.append_log(f"关闭{game_name}游戏失败：{message}", target)
            done(False)

        def closer(emit) -> bool:
            if game_key == "nte":
                return bool(close_nte_session(emit))
            return bool(close_game_session(game_key, emit))

        self._close_session_async(closer, log_close, done, on_error=fail)

    def _finish_parallel_lane(self, lane_id: str) -> None:
        run = self._parallel_run
        if run is None or run.aborted or run.finished:
            return
        lane = run.lanes.get(lane_id)
        if lane is None or lane.done:
            return

        def complete() -> None:
            if lane.recorder is not None:
                self._finish_lane_report(lane, "stopped", "任务未开始", blocking=True)
            lane.done = True
            lane.active_kind = ""
            lane.current_kind = ""
            lane.current_keys = []
            state_text = "运行失败" if lane.failed else "已完成"
            self._set_lane_status(lane, state_text, lane.target)
            self._append_schedule_log(f"{lane.label}完成（{state_text}）。")
            self._maybe_finish_parallel_run()

        complete()

    def _aggregate_parallel_summary(
        self, run: ParallelAutoRun, outcome: str | None = None
    ) -> dict:
        summaries: list[dict] = []
        for lane in run.lanes.values():
            summaries.extend(lane.summaries)
        outcome = self._resolve_run_outcome(
            outcome, summaries, any(lane.failed for lane in run.lanes.values())
        )
        lane_parts: list[str] = []
        for lane in run.lanes.values():
            lane_label = schedule_plan_name(lane.task_keys) or lane.label
            lane_parts.append(f"{lane.label}：{lane_label}")
        errors: list[str] = []
        for summary in summaries:
            error_text = str(summary.get("error") or "").strip()
            if error_text and error_text not in errors:
                errors.append(error_text)
        for lane in run.lanes.values():
            error_text = str(lane.error or "").strip()
            if error_text and error_text not in errors:
                errors.append(error_text)
        failures = self._summary_failures(summaries)
        failed_games = {item.get("game") for item in failures}
        for lane in run.lanes.values():
            if not lane.failed or not lane.error:
                continue
            game_name = ""
            try:
                game_name = get_game(get_spec(lane.task_keys[0]).game).name
            except Exception:
                pass
            if game_name and game_name in failed_games:
                continue
            failures.append(
                {
                    "game": game_name,
                    "module": lane.label,
                    "flow": lane.label,
                    "error": str(lane.error),
                }
            )
            failed_games.add(game_name)
        label = run.plan_name or schedule_plan_name(run.auto_keys) or "计划任务"
        task_results: list[dict] = []
        for lane in run.lanes.values():
            lane_entries = [
                entry
                for entry in (_task_result_entry(item) for item in lane.summaries)
                if entry is not None
            ]
            if lane.failed and not any(
                row["outcome"] == "failed" for row in lane_entries
            ):
                lane_entries.append(
                    {
                        "name": schedule_plan_name(lane.task_keys) or lane.label,
                        "outcome": "failed",
                        "flow": lane.label,
                        "error": str(lane.error or "").strip(),
                    }
                )
            task_results.extend(lane_entries)
        if not task_results:
            task_results.append(
                {
                    "name": label,
                    "outcome": outcome,
                    "flow": "",
                    "error": "",
                }
            )
        return self._build_run_summary(
            label=label,
            outcome=outcome,
            summaries=summaries,
            tasks=["；".join(lane_parts)],
            started_at=run.started_at,
            seconds=max(0, int((datetime.now() - run.started_dt).total_seconds())),
            errors=errors,
            failures=failures,
            task_results=task_results,
        )

    def _maybe_finish_parallel_run(self) -> None:
        run = self._parallel_run
        if run is None or run.finished or run.aborted:
            return
        if not all(
            lane.done and lane.thread is None and lane.worker is None
            for lane in run.lanes.values()
        ):
            return
        run.finished = True
        outcome = (
            "failed" if any(lane.failed for lane in run.lanes.values()) else "success"
        )
        if outcome == "success" and self.auto_keys:
            self._mark_plan_done(self.auto_keys)
        elif outcome == "failed":
            self.append_log("计划存在失败项，不写当日完成标记，便于补跑。")
        notification = self._aggregate_parallel_summary(run, outcome)
        self._parallel_run = None
        self._parallel_statuses = {}
        self._auto_sequence_active = False
        self._background_run_active = False
        self._background_plan_name = ""
        self._background_marker = ""
        self._auto_started = False
        self.auto_mode = False
        self.auto_exit = False
        self._release_auto_lock()
        self._append_schedule_log(
            "全部计划模块已完成。" if outcome == "success" else "并行计划结束（有失败项）。"
        )
        self._last_schedule_status = "已完成" if outcome == "success" else "有失败项"
        if hasattr(self, "schedule_status"):
            self.schedule_status.setText("当前步骤：" + self._last_schedule_status)
        self._refresh_run_indicators()
        if notification and (notification.get("tasks") or outcome == "failed"):
            self._notify_run_finished(notification, is_auto=True)
        self._auto_summaries = []
        self._auto_started_at = ""
        self._auto_error = ""
        self._auto_run_failed = outcome == "failed"
        if hasattr(self, "refresh_schedules"):
            self.refresh_schedules()
        self.append_log(
            "并行计划完成，GardenPilot 继续在托盘运行。"
            if outcome == "success"
            else "并行计划结束，存在失败项，GardenPilot 继续在托盘运行。"
        )
        QTimer.singleShot(1500, self._pump_schedule_queue)

    def _abort_parallel_run(self, mark_done: bool = True) -> None:
        run = self._parallel_run
        if run is None or run.finalized:
            return
        if not run.aborted:
            run.aborted = True
            if mark_done and self.auto_keys:
                self._mark_plan_done(self.auto_keys)
            self._schedule_queue.clear()
            for lane in run.lanes.values():
                lane.stopping = True
                worker = lane.worker
                if worker is not None:
                    try:
                        worker.stop()
                    except Exception:
                        pass
                elif lane.thread is None:
                    lane.active_kind = ""
                    lane.done = True
                if lane.target is not None:
                    try:
                        stop_button = getattr(lane.target, "stop_button", None)
                        if stop_button is not None:
                            stop_button.setEnabled(False)
                        self._set_lane_status(lane, "正在停止…", lane.target)
                    except Exception:
                        pass
            self._append_schedule_log("并行计划正在停止…")
            if hasattr(self, "schedule_status"):
                self.schedule_status.setText("当前步骤：正在停止…")
            self._refresh_run_indicators()
        self._maybe_finalize_aborted_parallel_run()

    def _maybe_finalize_aborted_parallel_run(self) -> None:
        run = self._parallel_run
        if run is None or not run.aborted or run.finalized:
            return
        for lane in run.lanes.values():
            if lane.thread is not None or lane.worker is not None:
                return
        for lane in run.lanes.values():
            if lane.recorder is not None:
                self._finish_lane_report(lane, "stopped", "", blocking=True)
            lane.active_kind = ""
            lane.done = True
        self._finalize_parallel_abort()

    def _finalize_parallel_abort(self) -> None:
        run = self._parallel_run
        if run is None or run.finalized:
            return
        run.finalized = True
        notification = self._aggregate_parallel_summary(run, "stopped")
        self._parallel_run = None
        self._parallel_statuses = {}
        self._auto_sequence_active = False
        self._background_run_active = False
        self._background_plan_name = ""
        self._background_marker = ""
        self._auto_started = False
        self.auto_mode = False
        self.auto_exit = False
        self._release_auto_lock()
        self._schedule_queue.clear()
        self._refresh_run_indicators()
        self._last_schedule_status = "已停止"
        if hasattr(self, "schedule_status"):
            self.schedule_status.setText("当前步骤：已停止")
        self._append_schedule_log("并行计划已停止，GardenPilot 保持运行。")
        if notification and (notification.get("tasks") or notification.get("error")):
            self._notify_run_finished(notification, is_auto=True)
        self._auto_summaries = []
        self._auto_started_at = ""
        self._auto_error = ""
        self._auto_run_failed = False
        if hasattr(self, "refresh_schedules"):
            self.refresh_schedules()

    def _shutdown_parallel_run_for_exit(self) -> bool:
        run = self._parallel_run
        if run is None:
            return True
        run.aborted = True
        for lane in run.lanes.values():
            lane.stopping = True
            worker = lane.worker
            if worker is not None:
                try:
                    worker.stop()
                except Exception:
                    pass
            if lane.recorder is not None:
                self._finish_lane_report(lane, "stopped", "GardenPilot 已退出", blocking=True)
        for lane in run.lanes.values():
            thread = lane.thread
            if thread is None:
                continue
            try:
                thread.quit()
            except Exception:
                pass
            if not thread.wait(15000):
                _append_runtime_log(
                    f"parallel lane thread did not stop within 15s lane={lane.lane_id}"
                )
                return False
        run.finalized = True
        self._parallel_run = None
        self._parallel_statuses = {}
        self._auto_sequence_active = False
        self._background_run_active = False
        self._background_plan_name = ""
        self._background_marker = ""
        self._auto_started = False
        self.auto_mode = False
        self.auto_exit = False
        self._release_auto_lock()
        self._refresh_run_indicators()
        return True

    def _nte_board_for_keys(self, keys) -> QWidget | None:
        nte_page = getattr(self, "nte_page", None)
        panels = nte_page.panels if nte_page is not None else None
        if not panels:
            return self.boards.get("nte")
        if "nte_routine" in keys or any(
            key in NTE_DAILY_STEPS for key in keys if key != "nte_gift"
        ):
            return panels[0]
        if "nte_gift" in keys:
            return panels[2]
        return panels[1]

    def relaunch_as_admin(self) -> None:
        import ctypes

        executable = sys.executable
        if getattr(sys, "frozen", False):
            params = "--wait-instance"
            workdir = str(Path(executable).resolve().parent)
        else:
            params = f'"{Path(__file__).resolve()}" --wait-instance'
            workdir = str(GARDEN_DIR)
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, workdir, 1)
        if result > 32:
            self._force_quit = True
            self.close()

    def _request_quit(self) -> None:
        """Close the window and wait for workers before the process exits."""
        _append_runtime_log("quit requested")
        self._finish_report("stopped", blocking=True)
        self._force_quit = True
        self.close()

    def _request_restart(self) -> None:
        """Shut down cleanly, then let main() start a fresh instance."""
        _append_runtime_log("restart requested")
        self._restart_pending = True
        try:
            self._request_quit()
        finally:
            self._restart_pending = False

    def _ask_close_action(self) -> str:
        box = QMessageBox(self)
        box.setWindowTitle("关闭 GardenPilot")
        box.setIcon(QMessageBox.Question)
        box.setText("要关闭 GardenPilot、重新启动，还是缩小到系统托盘？")
        box.setInformativeText(
            "缩小到托盘后，正在运行的任务和计划任务会继续；"
            "重新启动会先安全退出，再自动打开新的窗口；"
            "右键托盘图标可以再次退出。"
        )
        tray_button = box.addButton("缩小到托盘", QMessageBox.AcceptRole)
        restart_button = box.addButton("重新启动", QMessageBox.ActionRole)
        exit_button = box.addButton("退出 GardenPilot", QMessageBox.DestructiveRole)
        box.setDefaultButton(tray_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is tray_button:
            return "tray"
        if clicked is restart_button:
            return "restart"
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
        restart_after_exit = action == "restart" or self._restart_pending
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
        if self._parallel_run is not None:
            if not self._shutdown_parallel_run_for_exit():
                event.ignore()
                return
        self._release_auto_lock()
        self._finish_report("stopped", blocking=True)
        if self.worker is not None:
            self.worker.stop()
        if self.thread is not None:
            self.thread.quit()
            if not self.thread.wait(15000):
                _append_runtime_log("worker thread did not stop within 15s")
                event.ignore()
                return
        if self.ww_engine_worker is not None or self.ww_engine_thread is not None:
            if not self.ww_engine_controller.shutdown(15000):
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
        self._restart_requested = bool(restart_after_exit)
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
        try:
            one_offs = load_one_off_plans()
        except Exception:
            one_offs = []
        self.one_off_plans = one_offs
        self._rebuild_one_off_list(one_offs)
        self._refresh_harvest()
        if error_text:
            self.schedule_hint.setText(error_text)
            self.schedule_hint.show()
        else:
            self.schedule_hint.clear()
            self.schedule_hint.hide()
        self._refresh_run_indicators()

    @staticmethod
    def _sorted_plans(plans: list[Plan]) -> list[Plan]:
        return sorted(plans, key=lambda plan: (plan.time_text, plan.name))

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
            hint = QLabel("点击右上角「新建计划」，再把任务卡片挂到下面。")
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            empty_layout.addWidget(hint)
            self.schedule_cards_layout.addWidget(empty)
        else:
            ordered = self._sorted_plans(plans)
            header = QLabel(f"计划 · {len(ordered)}")
            header.setObjectName("scheduleSection")
            self.schedule_cards_layout.addWidget(header)
            for plan in ordered:
                running = bool(
                    self._background_run_active
                    and getattr(self, "_background_marker", "") == plan.id
                )
                done_today = self._plan_done_today(
                    plan.id
                ) or self._plan_done_today(plan.task_keys)
                card = ScheduleCard(
                    plan,
                    latest_plan_result(
                        plan.task_keys,
                        reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5)),
                    ),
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
                card.module_reorder_requested.connect(
                    self._reorder_schedule_modules
                )
                card.module_toggle_requested.connect(
                    self._toggle_schedule_module
                )
                card.selected.connect(self._select_schedule_card)
                card.set_selected(plan.id == selected)
                self.schedule_cards_layout.addWidget(card)
                self._schedule_cards.append(card)
        self.schedule_cards_layout.addStretch(1)

    def _rebuild_one_off_list(self, one_offs: list[OneOffPlan]) -> None:
        self._clear_layout(self.one_off_rows_layout)
        self._one_off_rows = []
        if not one_offs:
            empty = QLabel("暂无一次性计划。")
            empty.setObjectName("hint")
            self.one_off_rows_layout.addWidget(empty)
            self.one_off_rows_layout.addStretch(1)
            return
        today_text = datetime.now().date().isoformat()
        for item in one_offs:
            row = QFrame()
            row.setObjectName("oneOffRow")
            row.setToolTip(
                f"{schedule_plan_name([item.module_key]) or item.game_label}"
                f" · {item.date_text} {item.time_text}"
                + (" · 等待上一项完成后执行" if item.wait_previous else "")
            )
            line = QHBoxLayout(row)
            line.setContentsMargins(9, 5, 6, 5)
            line.setSpacing(7)
            dot = QLabel("●")
            dot.setObjectName("oneOffDot")
            dot.setStyleSheet(f"color: {game_signal(item.game)};")
            line.addWidget(dot)
            game_label = QLabel(item.game_label)
            game_label.setObjectName("oneOffGame")
            line.addWidget(game_label)
            date_label = QLabel(f"{item.date_text[5:]} {item.weekday_text}".strip())
            date_label.setObjectName("oneOffDate")
            line.addWidget(date_label)
            time_label = QLabel(item.time_text)
            time_label.setObjectName("oneOffTime")
            line.addWidget(time_label)
            if item.wait_previous:
                wait = QLabel("等待上一项")
                wait.setObjectName("hint")
                wait.setToolTip("到点时有任务在运行会等它完成后执行")
                line.addWidget(wait)
            if item.date_text < today_text:
                expired = QLabel("已过期")
                expired.setObjectName("hint")
                line.addWidget(expired)
            line.addStretch(1)
            edit = QPushButton("编辑")
            edit.setObjectName("ghost")
            edit.setFixedHeight(24)
            edit.setStyleSheet("QPushButton { padding: 1px 9px; font-size: 12px; }")
            edit.clicked.connect(
                lambda _checked=False, target=item: self.edit_one_off(target)
            )
            line.addWidget(edit)
            remove = QPushButton("删除")
            remove.setObjectName("danger")
            remove.setFixedHeight(24)
            remove.setStyleSheet("QPushButton { padding: 1px 9px; font-size: 12px; }")
            remove.clicked.connect(
                lambda _checked=False, target=item: self.delete_one_off(target)
            )
            line.addWidget(remove)
            self.one_off_rows_layout.addWidget(row)
            self._one_off_rows.append(row)
        self.one_off_rows_layout.addStretch(1)

    def create_one_off(self) -> None:
        try:
            existing = load_one_off_plans()
        except Exception:
            existing = []
        dialog = OneOffDialog(self, existing=existing)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            item = OneOffPlan(
                id=new_one_off_id(),
                game=values["game"],
                date_text=values["date"],
                time_text=values["time"],
                wait_previous=bool(values.get("wait_previous", False)),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "一次性计划", str(exc))
            return
        upsert_one_off_plan(item)
        self.append_log(f"已创建一次性计划「{item.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def edit_one_off(self, item: OneOffPlan) -> None:
        try:
            existing = load_one_off_plans()
        except Exception:
            existing = []
        dialog = OneOffDialog(self, one_off=item, existing=existing)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            updated = OneOffPlan(
                id=item.id,
                game=values["game"],
                date_text=values["date"],
                time_text=values["time"],
                wait_previous=bool(values.get("wait_previous", False)),
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "一次性计划", str(exc))
            return
        upsert_one_off_plan(updated)
        self.append_log(f"已更新一次性计划「{updated.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def delete_one_off(self, item: OneOffPlan) -> None:
        confirm = QMessageBox.question(
            self,
            "删除一次性计划",
            f"确定删除「{item.name}」？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        delete_one_off_plan(item.id)
        self.append_log(f"已删除一次性计划「{item.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _refresh_harvest(self) -> None:
        """按逻辑日汇总今日每日任务的完成状态与其他已完成任务。"""
        card = getattr(self, "harvest_card", None)
        if card is None:
            return
        reset_hour = int(getattr(self.app_settings, "daily_reset_hour", 5))
        today = logical_day(reset_hour)
        today_entries: list[dict] = []
        for entry in load_history():
            try:
                started = datetime.fromisoformat(str(entry.get("started_at") or ""))
            except (TypeError, ValueError):
                continue
            if logical_day(reset_hour, started) == today:
                today_entries.append(entry)

        def stamp_time(entry: dict, suffix: str) -> str:
            ended = str(entry.get("ended_at") or entry.get("started_at") or "")
            clock = ended[11:16] if len(ended) >= 16 else ""
            return f"{clock} {suffix}".strip()

        states: dict[str, tuple[str, str]] = {}
        for task_key in ("daily", "nte_routine", "dna_daily"):
            matches = [
                entry
                for entry in today_entries
                if task_key in (entry.get("task_keys") or [])
            ]
            success = next(
                (
                    entry
                    for entry in reversed(matches)
                    if str(entry.get("outcome") or "") == "success"
                ),
                None,
            )
            if success is not None:
                states[task_key] = ("done", stamp_time(success, "完成"))
                continue
            if not matches:
                states[task_key] = ("pending", "")
                continue
            entry = matches[-1]
            outcome = str(entry.get("outcome") or "")
            if outcome == "failed":
                states[task_key] = ("failed", stamp_time(entry, "运行失败"))
            elif outcome == "stopped":
                states[task_key] = ("stopped", stamp_time(entry, "已停止"))
            else:
                states[task_key] = ("running", stamp_time(entry, "运行中"))

        done_count = sum(1 for state, _detail in states.values() if state == "done")
        summary = (
            f"今日已领 {done_count} / 3 项每日任务。"
            if done_count
            else "今日尚未盖章。"
        )
        card.set_harvest(states, summary)

    def _select_schedule_card(self, plan: Plan) -> None:
        self._selected_schedule_id = plan.id
        for card in self._schedule_cards:
            card.set_selected(card.row.id == plan.id)

    @staticmethod
    def _auto_plan_title(keys, time_text: str) -> str:
        label = schedule_plan_name(keys) or "未选择模块"
        return f"{label} {str(time_text).replace(':', '')}"

    def _add_schedule_module(self, plan: Plan, key: str) -> None:
        allowed = {item[0] for item in SCHEDULE_MODULES}
        if key not in allowed or key in plan.task_keys:
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        plan.task_keys = normalize_plan_keys([*plan.task_keys, key])
        if key in plan.disabled_task_keys:
            plan.disabled_task_keys.remove(key)
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans() if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」添加任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _remove_schedule_module(self, plan: Plan, key: str) -> None:
        if key not in plan.task_keys:
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        plan.task_keys.remove(key)
        plan.task_keys = normalize_plan_keys(plan.task_keys)
        if key in plan.disabled_task_keys:
            plan.disabled_task_keys.remove(key)
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans() if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」移除任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _toggle_schedule_module(self, plan: Plan, key: str) -> None:
        if key not in plan.task_keys:
            return
        disabled = set(plan.disabled_task_keys or [])
        if key in disabled:
            disabled.discard(key)
            state = "启用"
        else:
            disabled.add(key)
            state = "停用"
        plan.disabled_task_keys = [
            item for item in plan.task_keys if item in disabled
        ]
        try:
            upsert_plan(plan)
        except Exception as exc:  # noqa: BLE001 - surfaced in the log
            self.append_log(f"更新任务状态失败：{exc}")
            return
        self._selected_schedule_id = plan.id
        self.append_log(
            f"已{state}计划「{plan.name}」任务："
            f"{schedule_plan_name([key]) or key}"
        )
        if not plan.active_task_keys:
            self.append_log(f"计划「{plan.name}」没有启用的任务，调度时会跳过。")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _reorder_schedule_modules(
        self, plan: Plan, dragged_key: str, target_key: str, before: bool
    ) -> None:
        if dragged_key == target_key:
            return
        if dragged_key not in plan.task_keys or target_key not in plan.task_keys:
            return
        if task_lane(dragged_key) != task_lane(target_key):
            self.append_log(
                "客户端行与云游戏行分别执行，不能跨行拖动任务卡片。"
            )
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        keys = list(plan.task_keys)
        keys.remove(dragged_key)
        index = keys.index(target_key)
        if not before:
            index += 1
        keys.insert(index, dragged_key)
        requested = list(keys)
        keys = normalize_plan_keys(keys)
        if keys == plan.task_keys:
            if requested != keys:
                self.append_log("同一游戏的卡片必须连在一起，已保持原有分组。")
            return
        plan.task_keys = keys
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans() if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self._selected_schedule_id = plan.id
        self.append_log(
            f"计划「{plan.name}」调整任务顺序：{schedule_plan_name(keys)}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _open_schedule_report(self, plan: Plan) -> None:
        report_keys = plan.active_task_keys or plan.task_keys
        if set(report_keys) & DAILY_TASK_KEYS:
            try:
                path = build_daily_report(
                    reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5))
                )
                open_report(path)
                return
            except Exception:
                pass
        entry = latest_plan_result(
            report_keys,
            reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5)),
        )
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

    def create_schedule(self) -> None:
        dialog = ScheduleDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        if "daily" in values["tasks"]:
            save_daily_settings(self.ww_page.daily.settings())
        if "nte_routine" in values["tasks"]:
            nte_page = getattr(self, "nte_page", None)
            routine_page = nte_page.panels[0] if nte_page is not None else None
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
            task_keys=list(values["tasks"]),
            enabled=True,
            timeout_hours=int(values["timeout_hours"]),
            exit_after=bool(values["exit_after"]),
            wait_previous=bool(values["wait_previous"]),
        )
        upsert_plan(plan)
        self.append_log(
            f"已创建计划「{plan.name}」{plan.time_text}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def edit_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        dialog = ScheduleDialog(self, plan=plan)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        plans = load_plans()
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        new_auto = self._auto_plan_title(values["tasks"], values["time"])
        if values["name"] == old_auto:
            values["name"] = new_auto
        if values["name"] != plan.name:
            values["name"] = unique_plan_name(
                [item for item in plans if item.id != plan.id], values["name"]
            )
        plan.name = values["name"]
        plan.time_text = values["time"]
        plan.task_keys = normalize_plan_keys(values["tasks"])
        plan.disabled_task_keys = [
            key for key in plan.disabled_task_keys if key in plan.task_keys
        ]
        plan.timeout_hours = int(values["timeout_hours"])
        plan.exit_after = bool(values["exit_after"])
        plan.wait_previous = bool(values["wait_previous"])
        if plan.windows_task_name:
            task_name = plan.windows_task_name
            self._run_scheduler_call(
                lambda: self.scheduler.set_enabled(task_name, False),
                "Windows 计划任务更新失败",
            )
        plan.windows_trigger = False
        plan.windows_time = ""
        plan.windows_task_name = ""
        upsert_plan(plan)
        self.append_log(f"已更新计划「{plan.name}」{plan.time_text}")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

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
            task_name = plan.windows_task_name
            self._run_scheduler_call(
                lambda: self.scheduler.delete(task_name),
                "Windows 计划任务删除失败",
            )
        delete_plan(plan.id)
        self.append_log(f"已删除计划「{plan.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def toggle_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        plan.enabled = not plan.enabled
        upsert_plan(plan)
        if plan.windows_task_name:
            task_name = plan.windows_task_name
            enabled = plan.enabled
            self._run_scheduler_call(
                lambda: self.scheduler.set_enabled(task_name, enabled),
                "Windows 触发器状态更新失败",
            )
        self.append_log(f"已{'启用' if plan.enabled else '停用'}计划「{plan.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def run_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        active_keys = plan.active_task_keys
        if not active_keys:
            QMessageBox.warning(self, "计划", "这个计划没有启用的模块。")
            return
        active_keys = self._apply_one_off_skips(active_keys, plan.name)
        if not active_keys:
            QMessageBox.information(
                self,
                "计划",
                "今天的游戏已由一次性计划接管，主计划无需立即运行。",
            )
            self.refresh_schedules()
            return
        if self._start_background_plan(
            active_keys,
            plan.name,
            marker=plan.id,
        ):
            self.append_log(
                f"立即运行计划「{plan.name}」（{schedule_plan_name(active_keys)}）"
            )
            self._refresh_run_indicators()
            QTimer.singleShot(300, self.refresh_schedules)
        else:
            QMessageBox.information(
                self, "计划", "已有任务在运行，请等当前任务结束后再运行。"
            )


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


def _reconcile_plan_keys(keys: list[str]) -> list[str]:
    """旧 Windows 触发器可能只带旧 key；以内部计划的完整顺序为准。"""
    try:
        plans = load_plans()
    except Exception:
        return keys
    best_prefix = None
    best_superset = None
    best_extra = None
    wanted = set(keys)
    for plan in plans:
        active = plan.active_task_keys
        if not plan.enabled or not active:
            continue
        if active[: len(keys)] == list(keys):
            if best_prefix is None or len(active) > len(best_prefix):
                best_prefix = list(active)
            continue
        # Also accept a plan that contains all old keys in another order; a
        # card inserted before the old first module must not make the legacy
        # trigger fall back to its stale list.
        if wanted.issubset(set(active)):
            extra = len(active) - len(wanted)
            if best_extra is None or extra < best_extra:
                best_extra = extra
                best_superset = list(active)
    return best_prefix or best_superset or keys


class _NullStream:
    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


# Windows 通知的应用身份：不设置时 pythonw 会落进系统自动生成的 "Python" 通知项，
# Shell 把旧图标缓存在 Temp 里的 PNG，之后换图标通知仍显示旧图标。
APP_USER_MODEL_ID = "GardenPilot.GardenPilot"
NOTIFICATION_DISPLAY_NAME = "GardenPilot"


def _register_notification_identity() -> None:
    """设置进程 AppUserModelID，并把显示名与当前图标写入 HKCU 注册表。"""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID
        )
    except Exception:
        pass
    try:
        import winreg

        icon = ICON_PATH.with_suffix(".ico")
        if not icon.exists():
            icon = ICON_PATH
        key_path = rf"Software\Classes\AppUserModelId\{APP_USER_MODEL_ID}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(
                key, "DisplayName", 0, winreg.REG_SZ, NOTIFICATION_DISPLAY_NAME
            )
            if icon.exists():
                winreg.SetValueEx(
                    key, "IconUri", 0, winreg.REG_SZ, str(icon.resolve())
                )
    except Exception:
        pass


def _launch_restarted_instance() -> bool:
    executable = sys.executable
    args = [arg for arg in sys.argv[1:] if arg != "--wait-instance"]
    if getattr(sys, "frozen", False):
        workdir = str(Path(executable).resolve().parent)
    else:
        args = [str(Path(__file__).resolve()), *args]
        workdir = str(GARDEN_DIR)
    started, _pid = QProcess.startDetached(executable, args, workdir)
    return bool(started)


def main() -> int:
    if "--selftest" in sys.argv:
        return run_environment_check()
    _setup_runtime_logging()
    if sys.stdout is None:
        sys.stdout = _NullStream()
    if sys.stderr is None:
        sys.stderr = _NullStream()
    auto, keys, exit_after, wait_previous = _launch_options()
    background = "--background" in sys.argv or "--tray" in sys.argv
    instance = SingleInstance()
    try:
        wait_ms = 30000 if "--wait-instance" in sys.argv else 0
        if not instance.acquire(wait_ms=wait_ms):
            _append_runtime_log("another GardenPilot instance is already running")
            if not auto and not background:
                import ctypes

                ctypes.windll.user32.MessageBoxW(
                    None,
                    "GardenPilot 已在运行，请在托盘或任务栏打开现有窗口。",
                    "GardenPilot",
                    0x40,
                )
            return 0
    except OSError as exc:
        _append_runtime_log(f"single-instance guard failed: {exc}")
        instance = None
    enable_dpi_awareness()
    _register_notification_identity()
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
    if auto:
        keys = _reconcile_plan_keys(keys)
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
    try:
        exit_code = app.exec()
    finally:
        if instance is not None:
            instance.release()
    if getattr(window, "_restart_requested", False):
        _append_runtime_log("relaunching GardenPilot")
        if not _launch_restarted_instance():
            _append_runtime_log("failed to launch restarted GardenPilot")
    return exit_code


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
