"""GardenPilot desktop launcher."""

from __future__ import annotations

import atexit
from ctypes import wintypes
import faulthandler
import json
import os
import sys
import threading
import time
import traceback
import zipfile
from dataclasses import replace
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
    GenericGamePage,
    HarvestCard,
    TaskBoard,
    WeeklyTasksPage,
    append_log_line,
    is_admin,
    repolish as _repolish,
)
from garden_pilot.ui_rail import RailGardenArt
from garden_pilot.ui_art import set_symbol
from garden_pilot.ui_theme import apply_theme
from garden_pilot.ui_progress import ProgressPanel, next_plan_hint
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
from garden_pilot.features import TemplateSet
from garden_pilot.app_settings import (
    AppSettings,
    load_settings as load_app_settings,
    save_settings as save_app_settings,
)
from garden_pilot.games import get_game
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
from garden_pilot.ui_theme import BRAND, game_signal, app_qss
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
    strip_one_off_games,
    task_lane,
    unique_plan_name,
    upsert_one_off_plan,
    upsert_plan,
)
from garden_pilot.background_task import BackgroundTask
from garden_pilot.orchestration import hud as orch_hud
from garden_pilot.orchestration import plan as orch_plan
from garden_pilot.orchestration import summary as orch_summary
from garden_pilot.orchestration.executor import Worker, load_templates
from garden_pilot.orchestration.lanes import ParallelLanes
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.state import AutoLaneState, ParallelAutoRun
from garden_pilot.orchestration.steps import StepExecutor, WorkerStepExecutor
from garden_pilot.runtime_log import append_runtime_log as _append_runtime_log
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
    get_spec,
    report_task_label,
    schedule_plan_name,
    task_names,
)
from garden_pilot.nte import gifts as gift_profiles
from garden_pilot.nte.ui import (
    GiftEditorWidget,
    GiftNameWorker,
    GiftPriorityCard,
    GiftSlotDialog,
    NTE_DAILY_ORDER,
    NTE_EXTRA_TASKS,
    NteDailyPage,
    NteGiftPanel,
    NteWeeklyPage,
)
from garden_pilot.dna.ui import (
    DnaDailyOptions,
    DnaDailyRunPage,
    DnaTaskPage,
    DnaWeeklyPage,
)
from garden_pilot.runlock import AutoRunLock, MAIN_WINDOW_TITLE, SHOW_MAIN_WINDOW, SingleInstance
from garden_pilot.results import task_result
from garden_pilot.weekly import prune_weekly_markers, week_key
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

from garden_pilot.ui_library import GameLibraryPage
from garden_pilot.ui_logs import LOG_SOURCES, LogsPage
from garden_pilot.ui_reports import ReportsPage
from garden_pilot import evidence as evidence_mod
from garden_pilot import test_center
from garden_pilot.ui_test import TestPage
from garden_pilot.ui_schedule import (
    ModuleChip,
    ModuleLink,
    OneOffDialog,
    ScheduleCard,
    ScheduleDialog,
)
from garden_pilot.ui_settings import HotkeyEdit, SettingsPage

_CRASH_STREAM = None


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


class AutoLaneCallbacks(QObject):
    """Forward signals from one parallel-lane step executor to the GUI thread."""

    def __init__(self, window, lane_id: str) -> None:
        super().__init__(window)
        self._window = window
        self._lane_id = lane_id

    @Slot(str)
    def step_log(self, message: str) -> None:
        self._window._on_lane_step_log(self._lane_id, message)

    @Slot(str)
    def step_status(self, message: str) -> None:
        self._window._on_lane_step_status(self._lane_id, message)

    @Slot(object)
    def step_preview(self, frame) -> None:
        self._window._on_lane_step_preview(self._lane_id, frame)

    @Slot(str)
    def step_failed(self, message: str) -> None:
        self._window._on_lane_step_failed(self._lane_id, message)

    @Slot()
    def step_finished(self) -> None:
        self._window._on_lane_step_finished(self._lane_id)

    @Slot(object)
    def step_closed(self, executor) -> None:
        self._window._on_lane_step_closed(self._lane_id, executor)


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
        self.sequence = AutoSequence(self)
        self.lanes = ParallelLanes(self)
        self.setWindowTitle(MAIN_WINDOW_TITLE)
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
        icon_path = ICON_PATH.with_suffix(".ico")
        if not icon_path.exists():
            icon_path = ICON_PATH
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.app_settings = load_app_settings()
        apply_theme(self.app_settings.theme)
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
        # 统一执行器：单次运行 / 自动序列 / 启动器链共用一个当前步骤
        self._step: StepExecutor | None = None
        self._active_step_target = None
        # 测试页：单项测试线程、当前测试声明与取证帧源。
        self._test_spec = None
        self._test_worker = None
        self._test_thread: QThread | None = None
        self._test_evidence_source = None
        self._test_finalizing = False
        self._active_engine_keys: list[str] = []
        self.diagnostics_thread: QThread | None = None
        self.diagnostics_worker: DiagnosticsWorker | None = None
        self._diagnostics_results: list[CheckResult] = []
        self.active_ww_engine_status_label = None
        self._nte_launch_keys: list[str] = []
        self.boards: dict[str, TaskBoard] = {}
        self.game_pages: dict[str, QWidget] = {}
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
        self._active_auto_label: str | None = None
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
        step = self._step
        return getattr(step, "worker", None) if getattr(step, "kind", "") == "engine" else None

    @property
    def ww_engine_thread(self):
        step = self._step
        return getattr(step, "thread", None) if getattr(step, "kind", "") == "engine" else None

    @property
    def worker(self):
        step = self._step
        return getattr(step, "worker", None) if getattr(step, "kind", "") == "worker" else None

    @property
    def thread(self):
        step = self._step
        return getattr(step, "thread", None) if getattr(step, "kind", "") == "worker" else None

    @property
    def nte_launch_worker(self):
        step = self._step
        return getattr(step, "worker", None) if getattr(step, "kind", "") == "launcher" else None

    @property
    def nte_launch_thread(self):
        step = self._step
        return getattr(step, "thread", None) if getattr(step, "kind", "") == "launcher" else None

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
        rail.setFixedWidth(198)
        rail_outer = QVBoxLayout(rail)
        rail_outer.setContentsMargins(0, 0, 0, 0)
        rail_outer.setSpacing(0)
        rail_top = QWidget()
        rail_top.setObjectName("railTop")
        rail_layout = QVBoxLayout(rail_top)
        rail_layout.setContentsMargins(16, 32, 16, 0)
        rail_layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(9)
        emblem = QLabel()
        emblem.setObjectName("brandEmblem")
        emblem.setFixedSize(34, 34)
        emblem.setPixmap(_emblem_pixmap(34))
        brand_row.addWidget(emblem)
        brand = QLabel("GardenPilot")
        brand.setObjectName("brand")
        brand_row.addWidget(brand, 1)
        rail_layout.addLayout(brand_row)
        rail_layout.addSpacing(34)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons = []
        self.nav_entries = [
            ("schedule", "计划任务"),
            ("library", "游戏库"),
            ("reports", "运行报告"),
            ("logs", "日志"),
            ("test", "测试页"),
            ("settings", "设置"),
        ]
        self._nav_buttons_by_key = {}
        self.game_modules = {module.key: module for module in REGISTRY.modules}
        self.page_entries = [("schedule", "计划任务"), ("library", "游戏库"), ("test", "测试页")]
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
        symbols = {"schedule": "calendar", "library": "grid", "reports": "report",
                   "logs": "log", "test": "test", "settings": "settings"}
        for index, (key, text) in enumerate(self.nav_entries):
            if key == "test":
                rail_layout.addSpacing(10)
                rule = QFrame()
                rule.setFixedHeight(1)
                rule.setObjectName("paperRule")
                rail_layout.addWidget(rule)
                rail_layout.addSpacing(10)
            button = QPushButton(text)
            set_symbol(button, symbols[key])
            button.setFixedHeight(44)
            button.setObjectName("nav")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.nav_group.addButton(button, index)
            rail_layout.addWidget(button)
            self.nav_buttons.append(button)
            self._nav_buttons_by_key[key] = button
        self.nav_group.idClicked.connect(self._on_nav_clicked)

        rail_layout.addStretch(1)
        # 底部装饰铺满整个侧栏宽度并贴底，和纸色侧栏连成一体。
        rail_outer.addWidget(rail_top, 1)
        self.rail_art = RailGardenArt()
        rail_outer.addWidget(self.rail_art)
        shell.addWidget(rail)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(32, 24, 32, 28)
        content_layout.setSpacing(18)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.page_title = QLabel("游戏库")
        self.page_title.setObjectName("pageTitle")
        self.page_subtitle = QLabel("选择游戏进入每日任务、周常任务与模块设置。")
        self.page_subtitle.setObjectName("pageSub")
        self.page_subtitle.setWordWrap(True)
        self.page_subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.page_subtitle.hide()
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_subtitle)
        self.header_titles = titles
        self.header_row = header
        header.addLayout(titles)
        self.page_meta = QLabel()
        self.page_meta.setObjectName("pageMeta")
        header.addSpacing(12)
        header.addWidget(self.page_meta)
        header.addStretch(0)
        self.back_to_library = QPushButton("← 游戏库")
        self.back_to_library.setObjectName("ghost")
        self.back_to_library.setToolTip("返回游戏库，选择其他游戏。")
        self.back_to_library.clicked.connect(lambda: self._show_nav("游戏库"))
        self.back_to_library.hide()
        header.addWidget(self.back_to_library)
        self.window_label = QLabel("游戏窗口：检测中…")
        self.window_label.setObjectName("paperHint")
        header.addWidget(self.window_label)
        refresh = QPushButton()
        set_symbol(refresh, "refresh")
        refresh.setObjectName("paperLink")
        refresh.setAccessibleName("刷新窗口")
        refresh.setToolTip("刷新窗口")
        refresh.setFixedWidth(36)
        refresh.clicked.connect(self.refresh_window_label)
        header.addWidget(refresh)
        self.new_plan_button = QPushButton("新建计划")
        set_symbol(self.new_plan_button, "plus", color="#FFFFFF")
        self.new_plan_button.setObjectName("start")
        self.new_plan_button.setFixedHeight(41)
        self.new_plan_button.clicked.connect(self.create_schedule)
        header.addWidget(self.new_plan_button)
        content_layout.addLayout(header)

        self.pages = QStackedWidget()
        for key in self.page_keys:
            if key == "library":
                page = self._build_library_page()
            elif key == "schedule":
                page = self._build_schedule_page()
            elif key == "test":
                page = self._build_test_page()
            elif key in self.game_modules:
                # A tall game tab must not force every other page to grow.
                page = QScrollArea()
                page.setWidgetResizable(True)
                page.setWidget(self._build_game_page(key))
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
        start_index = self._page_index.get("schedule", 0)
        self.pages.setCurrentIndex(start_index)
        content_layout.addWidget(self.pages, 1)
        shell.addWidget(content, 1)

    def _build_library_page(self) -> QWidget:
        games = [
            (
                module.key,
                module.profile.name,
                module.profile.subtitle,
                module.daily_entry() or "",
                module.profile.library_summary,
            )
            for module in REGISTRY.modules
        ]
        page = GameLibraryPage(games)
        page.game_selected.connect(self._show_game_page)
        self.library_page = page
        return page

    def _build_game_page(self, key: str) -> QWidget:
        """Ask the game module for its page; fall back to the generic grouped page."""
        module = self.game_modules[key]
        page = module.build_page(self)
        if page is None:
            page = GenericGamePage(module)
            page.run_requested.connect(self.start)
            page.stop_requested.connect(self.stop)
            page.snapshot_requested.connect(self.snapshot)
        self.game_pages[key] = page
        self.boards[key] = module.primary_board(page)
        return page

    @property
    def ww_page(self):
        return self.game_pages.get("wuthering")

    @property
    def nte_page(self):
        return self.game_pages.get("nte")

    @property
    def dna_page(self):
        return self.game_pages.get("dna")

    def _build_schedule_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self.harvest_card = HarvestCard()
        self.harvest_card.game_clicked.connect(self._show_game_page)
        layout.addWidget(self.harvest_card)

        self.schedule_hint = QLabel()
        self.schedule_hint.setObjectName("hint")
        self.schedule_hint.setWordWrap(True)
        self.schedule_hint.hide()
        layout.addWidget(self.schedule_hint)

        columns = QHBoxLayout()
        columns.setSpacing(22)
        layout.addLayout(columns, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        for column, stretch in ((left, 2), (right, 1)):
            column.setSpacing(12)
            columns.addLayout(column, stretch)

        def heading(column, text):
            row = QHBoxLayout()
            title = QLabel(text)
            title.setFixedHeight(36)
            title.setObjectName("scheduleSection")
            row.addWidget(title)
            column.addLayout(row)
            return row

        bar = heading(left, "每日计划")
        self.plan_count = QLabel()
        self.plan_count.setObjectName("paperHint")
        bar.addWidget(self.plan_count)
        bar.addStretch()
        self.stop_all_button = QPushButton("全部停止")
        self.stop_all_button.setObjectName("planStop")
        self.stop_all_button.setToolTip("停止所有正在运行的任务和计划队列")
        self.stop_all_button.setEnabled(False)
        self.stop_all_button.hide()
        self.stop_all_button.clicked.connect(self.stop_all)
        bar.addWidget(self.stop_all_button)
        refresh = QPushButton("刷新计划")
        set_symbol(refresh, "refresh")
        refresh.setObjectName("paperLink")
        refresh.clicked.connect(self.refresh_schedules)
        bar.addWidget(refresh)

        panel = QFrame()
        panel.setObjectName("paperPanel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(8, 5, 8, 5)
        self.schedule_scroll = QScrollArea()
        self.schedule_scroll.setWidgetResizable(True)
        self.schedule_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.schedule_cards_host = QWidget()
        self.schedule_cards_layout = QVBoxLayout(self.schedule_cards_host)
        self.schedule_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.schedule_cards_layout.setSpacing(0)
        self.schedule_scroll.setWidget(self.schedule_cards_host)
        self._schedule_cards: list[ScheduleCard] = []
        self._selected_schedule_id = ""
        box.addWidget(self.schedule_scroll)
        left.addWidget(panel, 1)

        self.one_off_panel = once = QFrame()
        once.setObjectName("paperPanel")
        once.setFixedHeight(112)
        box = QVBoxLayout(once)
        box.setContentsMargins(20, 11, 20, 12)
        box.setSpacing(6)
        row = QHBoxLayout()
        calendar = QLabel()
        set_symbol(calendar, "calendar", 18)
        row.addWidget(calendar)
        title = QLabel("一次性计划")
        title.setObjectName("planTitle")
        row.addWidget(title)
        row.addStretch()
        self.new_one_off_button = QPushButton("新建")
        set_symbol(self.new_one_off_button, "plus")
        self.new_one_off_button.setObjectName("paperLink")
        self.new_one_off_button.clicked.connect(self.create_one_off)
        row.addWidget(self.new_one_off_button)
        box.addLayout(row)
        self.one_off_hint = QLabel("暂无一次性计划。添加后，当天的常规计划将跳过对应游戏。")
        self.one_off_hint.setObjectName("paperHint")
        self.one_off_hint.setWordWrap(True)
        box.addWidget(self.one_off_hint, 1)
        self.one_off_scroll = QScrollArea()
        self.one_off_scroll.setWidgetResizable(True)
        self.one_off_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.one_off_host = QWidget()
        self.one_off_rows_layout = QVBoxLayout(self.one_off_host)
        self.one_off_rows_layout.setContentsMargins(0, 0, 6, 0)
        self.one_off_rows_layout.setSpacing(5)
        self.one_off_scroll.setWidget(self.one_off_host)
        self.one_off_scroll.hide()
        box.addWidget(self.one_off_scroll, 1)
        left.addWidget(once)

        bar = heading(right, "运行进度")
        bar.addStretch()
        self.progress_panel = ProgressPanel()
        self.schedule_status = self.progress_panel.status
        self.schedule_log = self.progress_panel.log
        self.progress_panel.clear_button.clicked.connect(self._clear_schedule_log)
        self.log_toggle = QPushButton("查看日志  →")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setObjectName("paperLink")
        self.log_toggle.toggled.connect(self.progress_panel.show_log)
        self.log_toggle.toggled.connect(
            lambda checked: self.log_toggle.setText("返回进度" if checked else "查看日志  →")
        )
        bar.addWidget(self.log_toggle)
        right.addWidget(self.progress_panel, 1)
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
        page.theme_requested.connect(self._change_theme)
        page.recording_changed.connect(self._on_hotkey_recording)
        page.serverchan_test_requested.connect(self._test_serverchan)
        page.diagnostics_requested.connect(self.run_diagnostics)
        page.copy_diagnostics_requested.connect(self.copy_diagnostics)
        page.export_diagnostics_requested.connect(self.export_diagnostics)
        page.backup_config_requested.connect(self.backup_config)
        page.restore_config_requested.connect(self.restore_config)
        self.settings_page = page
        return page

    def _change_theme(self, key: str) -> None:
        panel = self.settings_page.theme_panel
        updated = replace(self.app_settings, theme=key)
        if updated.theme != self.app_settings.theme:
            try:
                save_app_settings(updated)
            except OSError as exc:
                panel.set_current(self.app_settings.theme, error=f"保存主题失败：{exc}")
                return
            self.app_settings = updated
            apply_theme(updated.theme)
            if self._run_hud is not None:
                self._run_hud._apply_palette()
        panel.set_current(updated.theme)

    # --------------------------------------------------------------- helpers
    def _on_nav_clicked(self, button_id: int) -> None:
        if 0 <= button_id < len(self.nav_entries):
            index = self._page_index.get(self.nav_entries[button_id][0])
            if index is not None:
                self.show_page(index)

    def _check_nav_for_page(self, key: str) -> None:
        """Check the rail item that owns *key*; game pages belong to the library."""
        nav_key = "library" if key in self.game_modules else key
        button = self._nav_buttons_by_key.get(nav_key)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def show_page(self, index: int) -> None:
        if not (0 <= index < len(self.page_keys)):
            return
        key = self.page_keys[index]
        self.pages.setCurrentIndex(index)
        self._check_nav_for_page(key)
        self.new_plan_button.setVisible(key == "schedule")
        self.page_meta.setVisible(key in ("schedule", "library"))
        compact = key in ("schedule", "library")
        self.header_row.setStretchFactor(self.header_titles, 0 if compact else 1)
        self.page_subtitle.setVisible(not compact)
        back = getattr(self, "back_to_library", None)
        if back is not None:
            back.setVisible(key in self.game_modules)
        if key in self.game_modules:
            module = self.game_modules[key]
            self._last_game_key = key
            self.page_title.setText(module.profile.name)
            self.page_subtitle.setText(module.profile.subtitle or "自动化任务。")
            return
        if key == "library":
            self.page_title.setText("游戏库")
            self.page_subtitle.setText("选择游戏进入每日任务、周常任务与模块设置。")
            self._refresh_harvest()
        elif key == "schedule":
            self.page_title.setText("计划任务")
            self.page_subtitle.setText(
                "把任务挂到启动时间下面，按卡片顺序执行。"
            )
            self.refresh_schedules()
        elif key == "test":
            self.page_title.setText("测试页")
            self.page_subtitle.setText(
                "只跑单个模块的测试入口；涉及体力/精力/行程/活力的项目默认不消耗资源。"
            )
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
                "管理快捷键、后台与启动、通知、运行维护和界面主题。"
            )

    def _show_game_page(self, key: str) -> None:
        if key not in self.game_modules:
            return
        index = self._page_index.get(key)
        if index is not None:
            self.show_page(index)

    def _nav_key(self, label: str) -> str:
        """Resolve a rail label or game name to its page key."""
        text = str(label or "").strip()
        for key, nav_label in self.nav_entries:
            if nav_label == text:
                return key
        for key, module in self.game_modules.items():
            if module.profile.name == text:
                return key
        return ""

    def _show_nav(self, label: str) -> None:
        key = self._nav_key(label)
        index = self._page_index.get(key) if key else None
        if index is not None:
            self.show_page(index)

    def _build_test_page(self):
        page = TestPage(test_center.specs_by_game())
        page.test_requested.connect(self.start_test)
        page.stop_requested.connect(self.stop_test)
        self.test_page = page
        return page

    def start_test(self, test_key: str) -> None:
        """测试页：单项测试（不写周常/计划标记、不触发通知）。"""
        page = getattr(self, "test_page", None)
        if self._any_run_active() or self._step is not None or self._parallel_run is not None:
            self.append_log("当前已有任务、计划或测试正在运行，请等待结束或先停止。", page)
            return
        if getattr(self, "_test_finalizing", False):
            self.append_log("上一项测试的报告仍在保存，请稍候再运行。", page)
            return
        try:
            spec = test_center.get_test_spec(str(test_key))
        except KeyError:
            self.append_log(f"未知测试项：{test_key}", page)
            return
        self._test_spec = spec
        self._begin_test_report(spec)
        worker = test_center.TestRunWorker(spec)
        thread = QThread(self)
        worker.moveToThread(thread)
        self._test_worker = worker
        self._test_thread = thread
        thread.started.connect(worker.run)
        worker.log.connect(self._on_test_log)
        worker.status.connect(self._on_test_status)
        worker.preview.connect(self._on_test_preview)
        worker.finished.connect(self._on_test_finished, Qt.QueuedConnection)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._on_test_thread_finished)
        thread.finished.connect(thread.deleteLater)
        if page is not None:
            page.set_running(spec.key)
        for button in self.nav_buttons:
            button.setEnabled(False)
        self.append_log(f"开始测试：{spec.name}（{spec.resource or '常规'}）", page)
        _append_runtime_log(f"test start key={spec.key} game={spec.game}")
        self._refresh_run_indicators()
        thread.start()

    def stop_test(self) -> None:
        worker = self._test_worker
        page = getattr(self, "test_page", None)
        if worker is None:
            return
        self.append_log("正在停止测试…", page)
        if page is not None:
            page.set_status("正在停止…")
        try:
            worker.stop()
        except Exception:
            pass

    def _begin_test_report(self, spec) -> None:
        old = self.report_recorder
        if old is not None:
            BackgroundTask(self).start(lambda _log: old.finish("stopped"))
        label = f"测试：{spec.name}"
        recorder = RunReportRecorder(label, [], [spec.game], kind="test")
        recorder.start()
        page = getattr(self, "test_page", None)
        self._test_evidence_source = None
        if spec.record_clips and (page is None or page.record_clips_checked()):
            try:
                source = evidence_mod.WindowFrameSource(spec.game)
                evidence = evidence_mod.EvidenceRecorder(
                    recorder.folder / "evidence",
                    label=label,
                    game_key=spec.game,
                    frame_source=source,
                )
                recorder.attach_evidence(evidence)
                evidence.start()
                self._test_evidence_source = source
            except Exception as exc:  # noqa: BLE001 - 取证失败不能挡住测试
                self.append_log(f"取证录制未启用：{exc}", page)
        self.report_recorder = recorder
        self._run_failed = False
        self._last_run_error = ""

    @Slot(str)
    def _on_test_log(self, message: str) -> None:
        page = getattr(self, "test_page", None)
        self.append_log(message, page)
        if self.report_recorder is not None:
            self.report_recorder.log(message)

    @Slot(str)
    def _on_test_status(self, message: str) -> None:
        page = getattr(self, "test_page", None)
        if page is not None:
            page.set_status(message)
        if self.report_recorder is not None:
            self.report_recorder.stage(message)

    @Slot(object)
    def _on_test_preview(self, frame) -> None:
        if self.report_recorder is not None:
            self.report_recorder.frame(frame)
        page = getattr(self, "test_page", None)
        if page is not None:
            page.show_frame(frame)

    @Slot(dict)
    def _on_test_finished(self, outcome: dict) -> None:
        page = getattr(self, "test_page", None)
        spec = self._test_spec
        row = dict(outcome.get("row") or {})
        stopped = bool(outcome.get("stopped")) or outcome.get("outcome") == "stopped"
        ok = bool(outcome.get("ok")) and not stopped
        error = str(outcome.get("error") or "")
        recorder = self.report_recorder
        self.report_recorder = None
        if recorder is not None:
            if row:
                recorder.results = [row]
            if stopped:
                recorder.add_issue("已停止", "用户停止")
            elif not ok:
                recorder.add_issue("运行失败", error or "测试未通过")
        if page is not None:
            page.apply_result(spec.key if spec is not None else str(outcome.get("spec") or ""), outcome)
        outcome_label = "已停止" if stopped else ("已完成" if ok else "失败")
        self.append_log(f"测试结束：{getattr(spec, 'name', '测试')} · {outcome_label}", page)
        _append_runtime_log(
            f"test finished key={getattr(spec, 'key', '')} ok={ok} stopped={stopped}"
        )

        def done(summary) -> None:
            self._test_finalizing = False
            if page is not None and summary is not None:
                report_path = str(summary.get("report_path") or "")
                if report_path:
                    page.status_label.setToolTip(report_path)
                self.append_log(f"测试报告已保存：{report_path or '（无）'}", page)

        outcome_name = "stopped" if stopped else ("success" if ok else "failed")
        self._test_finalizing = recorder is not None
        self._finish_report_recorder(recorder, outcome_name, error, on_done=done)

    @Slot()
    def _on_test_thread_finished(self) -> None:
        self._test_worker = None
        self._test_thread = None
        self._test_spec = None
        # 取证帧源由 EvidenceRecorder.stop() 在采样线程退出后关闭，这里只清引用。
        self._test_evidence_source = None
        for button in self.nav_buttons:
            button.setEnabled(True)
        page = getattr(self, "test_page", None)
        if page is not None:
            page.set_running(None)
        self._refresh_run_indicators()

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

    def _attach_report_evidence(self, recorder, game_keys) -> None:
        """给运行报告挂上事件取证（低帧率环形缓冲，只在出错/警告/停止时落盘）。"""
        game_key = next((str(key) for key in game_keys if key), "")
        if not game_key:
            return
        try:
            source = evidence_mod.WindowFrameSource(game_key)
            evidence = evidence_mod.EvidenceRecorder(
                recorder.folder / "evidence",
                label=recorder.label,
                game_key=game_key,
                frame_source=source,
            )
            recorder.attach_evidence(evidence)
            evidence.start()
        except Exception as exc:  # noqa: BLE001 - 取证失败不能挡住运行
            self.append_log(f"取证录制未启用：{exc}")

    def _begin_report(self, label: str, task_keys, game_keys) -> None:
        old = self.report_recorder
        if old is not None:
            BackgroundTask(self).start(lambda _log: old.finish("stopped"))
        self.report_recorder = RunReportRecorder(label, list(task_keys), list(game_keys))
        self.report_recorder.start()
        self._attach_report_evidence(self.report_recorder, game_keys)
        self._run_failed = False
        self._last_run_error = ""

    def _unstarted_report(self, keys, message, *, scheduled=False):
        games = list(dict.fromkeys(get_spec(key).game for key in keys))
        recorder = RunReportRecorder(report_task_label(keys) or task_names(keys), keys, games)
        recorder.start(capture=False)
        recorder.add_issue("未启动", message)
        for key in keys:
            recorder.results.append(task_result(key, "unstarted", message, attempts=0))
            if scheduled:
                REGISTRY.get(get_spec(key).game).defer_blocked(key, week_key(), launch_failed=True)
        return recorder

    def _report_start_failure(self, keys, message):
        auto = self._auto_sequence_active
        self.report_recorder = self._unstarted_report(keys, message, scheduled=auto)
        self._finish_report("failed", message, blocking=True)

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
        summary = orch_summary.recorder_summary(recorder, outcome, error)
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
        for page in self.game_pages.values():
            boards.extend(getattr(page, "panels", None) or [])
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
        page = self.game_pages.get(self._last_game_key)
        current = getattr(page, "current_board", None)
        if current is not None:
            return current or self.boards.get(self._last_game_key)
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
        for module in REGISTRY.modules:
            if not getattr(module, "tray_enabled", False):
                continue
            action = QAction(f"运行{module.daily_label()}", menu)
            action.triggered.connect(
                lambda _checked=False, target=module: self._tray_run_module_daily(target)
            )
            menu.addAction(action)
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

    def nativeEvent(self, event_type, message):  # noqa: N802 - Qt API
        if (message and bytes(event_type) == b"windows_generic_MSG"
                and wintypes.MSG.from_address(int(message)).message == SHOW_MAIN_WINDOW):
            self.show_main_window()
            return True, 1
        return False, 0  # 其他原生消息由 Qt 正常处理。

    def show_main_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _tray_run_module_daily(self, module) -> None:
        if self.is_busy():
            self.append_log("托盘：已有任务在运行。")
            return
        try:
            module.start_daily(self)
        except Exception as exc:  # noqa: BLE001 - tray action must never crash
            self.append_log(f"托盘：启动{module.daily_label()}失败：{exc}")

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
                self.scheduler.ensure_logon_task()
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
        wake_to_run = bool(getattr(self.app_settings, "wake_for_plans", True))
        signature = (enabled, wake_to_run, tuple(entries))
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
            synced = self.scheduler.sync_wake_task(
                entries, enabled=enabled, wake_to_run=wake_to_run
            )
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
                wake_note = "（到点自动唤醒睡眠/休眠）" if wake_to_run else ""
                self._append_schedule_log(
                    "计划唤醒已同步" + wake_note + "：" + "、".join(dict.fromkeys(synced_times))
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

    def _plan_marker_path(self, keys, *, started_at="") -> Path:
        if isinstance(keys, (list, tuple, set)):
            raw = "_".join(str(key) for key in keys if key)
        else:
            raw = str(keys or "")
        token = raw
        token = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in token)[:140]
        now = datetime.fromisoformat(started_at) if started_at else datetime.now()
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
                started = self._auto_started_at if self._auto_sequence_active else ""
                path = self._plan_marker_path(marker, started_at=started)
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
        try:
            prune_weekly_markers()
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
                bool(getattr(self.app_settings, "wake_for_plans", True)),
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
        if not self.app_settings.background_schedule:
            return
        if (
            self._background_run_active
            or self._auto_sequence_active
            or self._parallel_run is not None
            or self._step is not None
        ):
            return
        if not self._schedule_queue:
            pending = orch_plan.pending_group()
            if pending:
                keys = pending[0][1]
                self._start_background_plan(keys, "延后执行 " + task_names(keys))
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
            replace(
                self.app_settings,
                close_action=str(values.get("close_action", "ask")),
                autostart_enabled=bool(values.get("autostart_enabled", False)),
                background_schedule=bool(values.get("background_schedule", True)),
                wake_for_plans=bool(values.get("wake_for_plans", True)),
                catch_up_minutes=int(values.get("catch_up_minutes", 10)),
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
        updated = replace(
            self.app_settings, notify_on_finish=bool(values.get("notify_on_finish", True))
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
        step = self._step
        if step is not None and getattr(step, "kind", "") == "engine":
            step.write_notice(message)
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
        if getattr(self, "_test_thread", None) is not None:
            self.stop_test()
            return
        if self._step is not None:
            self.stop(self.run_board)

    def _hotkey_toggle(self) -> None:
        if self.is_busy():
            self._hotkey_stop()
            return
        page = self.pages.currentIndex()
        key = self.page_keys[page] if 0 <= page < len(self.page_keys) else ""
        if key == "test":
            self.append_log("快捷键：测试页请在页面中点击具体测试项的「运行测试」。")
            return
        if key not in self.game_modules:
            key = self._last_game_key
            if key in self._page_index:
                self.show_page(self._page_index[key])
        module = self.game_modules.get(key)
        page_widget = self.game_pages.get(key)
        if module is not None and page_widget is not None:
            module.start_hotkey(self, page_widget)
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
            not getattr(module, "owns_game_session", False)
            and not getattr(module, "launchable_without_window", False)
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
            self.window_label.setText(parts[0] if len(parts) == 1 else f"已检测到 {len(parts)} 个游戏窗口")
            self.window_label.setToolTip("\n".join(parts))
        else:
            self.window_label.setText("未检测到游戏窗口")
            self.window_label.setToolTip("")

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
            module = self.game_modules.get(game_key) if game_key else None
            profile = getattr(module, "profile", None)
            source = str(getattr(profile, "name", "") or "任务")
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
        auto_run = bool(self._auto_sequence_active or self._background_run_active)
        missing = []
        missing_keys = []
        precheck_keys = []
        for game_key in dict.fromkeys(get_spec(key).game for key in keys):
            module = REGISTRY.get(game_key)
            module.prepare_run(keys, auto=auto_run)
            if getattr(module, "owns_game_session", False):
                continue
            game = get_game(game_key)
            window = find_game_window(game)
            if window is None:
                missing.append(game.name)
                missing_keys.append(game_key)
                continue
            if (
                allow_launch
                and self._step is None
                and getattr(module, "launch_checks_existing_window", False)
            ):
                precheck_keys.append(game_key)
            if getattr(module, "keeps_window_size", False):
                ensure_game_window_size(game, lambda message, t=target: self.append_log(message, t))
        launch_keys = [*missing_keys, *precheck_keys]
        if launch_keys and allow_launch and self._step is None:
            for game_key in launch_keys:
                if self._start_launch_step(target, keys, game_key):
                    return
        if missing:
            message = f"没有找到{'、'.join(missing)}窗口，请先启动游戏并进入大世界"
            self._report_start_failure(keys, message)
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
        self._run_exit_game = bool(
            exit_check is not None and exit_check.isChecked()
            and not (auto_run and orch_plan.continues_same_game(keys, self._auto_plans))
        )
        self._last_schedule_status = ""
        self.run_board = target
        use_ocr = bool(target.ocr_check.isChecked()) if target is not None else True
        foreground = bool(target.foreground_check.isChecked()) if target is not None else False
        game_keys = list(dict.fromkeys(get_spec(key).game for key in keys))
        recorded_keys = orch_plan.report_keys(keys, self.auto_keys if auto_run else (), target)
        run_label = report_task_label(recorded_keys) or task_names(keys)
        self._begin_report(run_label, recorded_keys, game_keys)
        executor = WorkerStepExecutor(self, keys, use_ocr, foreground)
        executor.scheduled = auto_run
        executor.following_client = auto_run and orch_plan.has_following_client(keys, self._auto_plans)
        self.report_recorder.results = getattr(executor, "results", [])
        self._step = executor
        self._active_step_target = target
        executor.log.connect(self._on_worker_log)
        executor.status.connect(self._on_worker_status)
        executor.preview.connect(self._on_worker_preview)
        executor.failed.connect(self._on_worker_failed)
        executor.finished.connect(self._on_worker_finished)
        executor.closed.connect(self._on_step_closed)
        executor.start()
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

    # --------------------------------------------------- unified step runners
    def _start_launch_step(self, target, keys, game_key: str) -> bool:
        """Ask the game module for its launcher executor and start the pre-step."""
        if self._step is not None:
            return False
        try:
            module = REGISTRY.get(game_key)
            executor = module.launch_executor(self, keys)
        except Exception:  # noqa: BLE001 - fall back to the missing-window warning
            return False
        if executor is None:
            return False
        self._step = executor
        self._active_step_target = target
        self._nte_launch_keys = list(keys)
        for notice in executor.launch_notices:
            self.append_log(notice, target)
        if target is not None:
            target.set_running(True)
            target.set_status(executor.start_status or "正在启动…")
        for button in self.nav_buttons:
            button.setEnabled(False)
        executor.log.connect(self._on_launch_step_log)
        executor.finished.connect(self._on_launch_step_finished)
        executor.closed.connect(self._on_step_closed)
        executor.start()
        self._refresh_run_indicators()
        return True

    @Slot(str)
    def _on_launch_step_log(self, message: str) -> None:
        executor = self._step
        target = self._active_step_target
        self.append_log(message, target)
        if executor is None or not executor.is_chatter(message):
            self._append_schedule_log(message)

    @Slot()
    def _on_launch_step_finished(self) -> None:
        executor = self._step
        if executor is None:
            return
        target = self._active_step_target
        keys = list(executor.task_keys)
        game_key = executor.game_key
        try:
            game_name = get_game(game_key).name
        except KeyError:
            game_name = game_key
        cancelled = bool(executor.cancelled or executor.stop_requested)
        ok = bool(executor.ok) and not cancelled
        if not ok and not cancelled:
            self._auto_error = f"{game_name}启动失败。"
            self._auto_run_failed = True
            self._report_start_failure(keys, self._auto_error)
        _append_runtime_log(
            f"launch finished game={game_key} ok={ok} cancelled={cancelled} keys={keys}"
        )
        self._append_schedule_log(
            f"{game_name}启动完成，开始执行任务。" if ok else
            (f"{game_name}启动已停止。" if cancelled else f"{game_name}启动失败。")
        )
        if target is not None:
            target.set_running(False)
        for button in self.nav_buttons:
            button.setEnabled(True)
        self._refresh_run_indicators()
        if ok:
            if target is not None:
                target.set_status("启动完成")
            if self._auto_sequence_active:
                keys = orch_plan.current_actions(keys, self._auto_started_at)
                if not keys:
                    self._append_schedule_log("启动期间任务过期或关闭，跳过执行。")
                    self._auto_plan_step_finished()
                    return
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
                self.append_log(f"自动模式：未能启动{game_name}，跳过本项。", target)
                self._auto_plan_step_finished()
                return
            if self.auto_mode:
                self._release_auto_lock()
                self.append_log(f"自动模式：未能启动{game_name}", target)
                if self.auto_exit:
                    QTimer.singleShot(600, self._request_quit)
            else:
                QMessageBox.warning(
                    self,
                    "GardenPilot",
                    f"未能自动启动{game_name}，请手动打开游戏后重试。",
                )

    @Slot(object)
    def _on_step_closed(self, executor) -> None:
        if self._step is not executor:
            return
        self._step = None
        self._active_step_target = None
        self._nte_launch_keys = []
        self._refresh_run_indicators()

    def _cancel_pending(self) -> None:
        for module in REGISTRY.modules:
            try:
                module.cancel_pending()
            except OSError as exc:
                self.append_log(f"撤销{module.profile.name}待办失败：{exc}")

    def stop(self, board: TaskBoard | None = None) -> None:
        self._cancel_pending()
        self._run_hud_stop_requested = True
        if getattr(self, "_test_thread", None) is not None:
            self.stop_test()
            return
        if self._parallel_run is not None:
            self._abort_parallel_run()
            return
        if self._auto_sequence_active and self._step is None:
            self._abort_auto_sequence()
        step = self._step
        if step is not None:
            target = board or self.run_board or self._active_step_target
            if target is None:
                target = self.boards.get(getattr(step, "game_key", ""))
            try:
                step.mark_stopping(target)
            except Exception:  # noqa: BLE001 - stop must never fail
                pass
            step.stop()

    def _any_run_active(self) -> bool:
        return bool(
            self._step is not None
            or self._parallel_run is not None
            or self._auto_sequence_active
            or self._background_run_active
            or getattr(self, "_test_thread", None) is not None
        )

    def _refresh_run_indicators(self) -> None:
        """Keep the stop-all button and running plan cards in sync."""
        active = self._any_run_active()
        button = getattr(self, "stop_all_button", None)
        if button is not None and button.isEnabled() != active:
            button.setEnabled(active)
            button.setVisible(active)
        marker = self._background_marker if self._background_run_active else ""
        for card in getattr(self, "_schedule_cards", []):
            try:
                card.set_running(bool(active and marker and card.row.id == marker))
            except Exception:
                pass
        self._sync_run_hud()
        if hasattr(self, "progress_panel"):
            self._update_progress_panel(active)
            running = self._running_daily_keys() if active else set()
            if running != getattr(self, "_harvest_running", set()):
                self._refresh_harvest()

    def _running_daily_keys(self) -> set[str]:
        keys = set(getattr(self._step, "task_keys", ()))
        if self._parallel_run is not None:
            for lane in self._parallel_run.lanes.values():
                if not lane.done:
                    keys.update(lane.current_keys)
        return keys.intersection(entry for _, entry in REGISTRY.daily_entries())

    def _update_progress_panel(self, active: bool) -> None:
        now = datetime.now()
        if self.pages.currentIndex() == self._page_index["schedule"]:
            day = "一二三四五六日"[now.weekday()]
            self.page_meta.setText(f"{now.month} 月 {now.day} 日　星期{day}")
        if active:
            title = self._background_plan_name if self._background_run_active else "任务"
            detail = getattr(self, "_last_schedule_status", "")
            if not detail:
                rows = (getattr(self, "_run_hud_last_snapshot", None) or {}).get("rows", ())
                detail = " · ".join(r.detail or r.title for r in rows if r.state == "running")
            detail = detail or "正在准备任务。"
            if self.schedule_status.text().endswith("正在停止…"):
                detail = "正在停止…"
            self.progress_panel.set_summary("running", f"{title or '计划'}运行中", detail)
        elif (
            (getattr(self, "_run_hud_final", None) or {}).get("caption") == "failed"
            and time.monotonic() < self._run_hud_linger_until
        ):
            name = self._run_hud_final["title"]
            self.progress_panel.set_summary("failed", f"{name}失败", "请查看日志中的失败原因。")
        else:
            hint = "后台计划已关闭，仍可手动运行。"
            if self.app_settings.background_schedule:
                hint = next_plan_hint(self.plans, getattr(self, "one_off_plans", ()), now)
            self.progress_panel.set_summary("pending", "当前空闲", hint)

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
        return orch_hud.hud_short(text, limit)

    @staticmethod
    def _hud_worker_keys(keys) -> list[str]:
        return orch_hud.worker_keys(keys)

    def _hud_queued_rows(self):
        return orch_hud.queued_rows(getattr(self, "_schedule_queue", []) or [])

    def _hud_parallel_snapshot(self, run) -> dict:
        return orch_hud.parallel_snapshot(
            run,
            background_plan_name=str(getattr(self, "_background_plan_name", "") or ""),
            release_pending=getattr(self, "_lane_release_pending", set()),
            schedule_queue=getattr(self, "_schedule_queue", []) or [],
        )

    def _hud_running_snapshot(self) -> dict:
        return orch_hud.running_snapshot(self)

    def _hud_final_snapshot(self, snapshot: dict) -> dict:
        return orch_hud.final_snapshot(
            snapshot,
            last_status=str(getattr(self, "_last_schedule_status", "") or ""),
            stop_requested=bool(getattr(self, "_run_hud_stop_requested", False)),
        )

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
        self._cancel_pending()
        if not self._any_run_active():
            self.append_log("全部停止：当前没有正在运行的任务。")
            self._append_schedule_log("全部停止：当前没有正在运行的任务。")
            self._refresh_run_indicators()
            return
        self.append_log("全部停止：正在停止所有任务…")
        self._run_hud_stop_requested = True
        self._append_schedule_log("全部停止：正在停止所有任务…")
        self._schedule_queue.clear()
        if getattr(self, "_test_thread", None) is not None:
            self.stop_test()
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
        step = self._step
        if step is not None:
            target = (
                self.run_board
                or self._active_step_target
                or self.boards.get(getattr(step, "game_key", ""))
            )
            try:
                step.mark_stopping(target)
            except Exception:  # noqa: BLE001 - stop must never fail
                pass
            step.stop()
        if hasattr(self, "schedule_status") and (
            not parallel_was_active or self._parallel_run is not None
        ):
            self.schedule_status.setText("当前步骤：正在停止…")
        self._refresh_run_indicators()

    # --------------------------------------------------- unified step runners
    def start_ww_daily(self, auto: bool = False) -> None:
        """兼容入口：启动鸣潮每日引擎步骤（每日页 / 托盘 / 快捷键使用）。"""
        self.start_engine(["daily"])

    def start_engine(self, keys: list[str]) -> None:
        """用模块声明的引擎执行器运行一个 engine 步骤（每日 / 角色循环共用）。"""
        game_key = orch_plan.plan_target_game(orch_plan.ENGINE_STEP, keys)
        try:
            module = REGISTRY.get(game_key)
        except KeyError:
            return
        executor = module.engine_executor(self, keys)
        if executor is None:
            return
        if self._parallel_run is not None:
            executor.write_notice("当前有并行计划正在运行，请等待结束或先停止并行计划。")
            return
        if self._step is not None:
            return
        for notice in executor.launch_notices:
            executor.write_notice(notice)
        self._step = executor
        self._active_engine_keys = list(executor.task_keys or keys)
        self._last_schedule_status = ""
        self._active_ww_engine_label = executor.report_label
        self.active_ww_engine_status_label = executor.status_label
        self._begin_report(
            executor.report_label, executor.report_keys or keys, [executor.game_key]
        )
        self.report_recorder.results = getattr(executor, "results", [])
        executor.log.connect(self._on_engine_step_log)
        executor.finished.connect(self._on_engine_step_finished)
        executor.closed.connect(self._on_step_closed)
        executor.start()
        self._refresh_run_indicators()

    def _auto_start_engine(self, keys: list[str]) -> None:
        if self._auto_sequence_active:
            self.start_engine(list(keys))

    @Slot(str)
    def _on_engine_step_log(self, message: str) -> None:
        if self.report_recorder is not None:
            self.report_recorder.log(message)

    @Slot()
    def _on_engine_step_finished(self) -> None:
        executor = self._step
        if executor is None:
            return
        stopped = executor.stop_requested
        ok = bool(executor.ok)
        outcome = "stopped" if stopped else ("success" if ok else "failed")
        error = "" if ok or stopped else "每日任务引擎返回失败"
        label = executor.report_label or "每日任务"
        board = self.boards.get(executor.game_key)
        _append_runtime_log(
            f"engine step finished label={label} ok={ok} stopped={stopped}"
        )
        if not ok and not stopped:
            self._auto_run_failed = True
        state_text = "已停止" if stopped else ("已完成" if ok else "运行失败")
        try:
            executor.set_ui_running(False)
            executor.set_status_text("已完成" if ok else "运行失败")
            self.set_status(state_text, board)
            executor.show_results(board)
            self._append_schedule_log(f"{label}：" + state_text)
        except Exception as exc:  # noqa: BLE001 - UI refresh must not block the next plan
            self.append_log(f"刷新每日任务状态失败：{exc}")
        finally:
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

    def stop_ww_engine(self) -> None:
        step = self._step
        if step is not None and getattr(step, "kind", "") == "engine":
            step.stop()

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
        self.append_log(message, self._active_step_target)
        if self.report_recorder is not None:
            self.report_recorder.log(message)
        if str(message).startswith("开始任务："):
            self._sync_run_hud(update_passthrough=False)

    @Slot(str)
    def _on_worker_status(self, message: str) -> None:
        self.set_status(message, self._active_step_target)
        if self.report_recorder is not None:
            self.report_recorder.stage(message)

    @Slot(object)
    def _on_worker_preview(self, frame) -> None:
        if self.report_recorder is not None:
            self.report_recorder.frame(frame)
        self.show_frame(frame, self._active_step_target)

    @Slot(str)
    def _on_worker_failed(self, message: str) -> None:
        self._run_failed = True
        self._last_run_error = str(message)
        if self.report_recorder is not None:
            self.report_recorder.add_issue("运行失败", message)
        self.on_failed(message, self._active_step_target)

    @Slot()
    def _on_worker_finished(self) -> None:
        target = self._active_step_target
        step = self._step
        stopped = bool(step is not None and step.stop_requested)
        self._active_step_target = None
        self.on_finished(target, stopped=stopped)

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
            if self._step is not None:
                self._step.show_results(target)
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
                    module = REGISTRY.get(game_key)
                except KeyError:
                    module = None
                if module is not None:
                    game_name = module.profile.name
                    launcher_note = module.close_note()
                else:
                    game_name = game_key
                    launcher_note = ""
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
                    if module is None:
                        return bool(close_game_session(game_key, emit))
                    return bool(module.close_after_run(emit))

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
        self.sequence.continue_after_worker(stopped, outcome)

    def _try_auto_lock(self, quiet: bool = False) -> bool:
        return self.sequence.try_auto_lock(quiet)

    def _auto_lock_retry(self) -> None:
        self.sequence.auto_lock_retry()

    def _release_auto_lock(self) -> None:
        self.sequence.release_auto_lock()

    @staticmethod
    def _plan_target_game(kind: str, keys: list[str]) -> str:
        return orch_plan.plan_target_game(kind, keys)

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
            module = self.game_modules.get(first_game)
            page = self.game_pages.get(first_game)
            if module is not None and page is not None:
                module.show_tab_for_board(page, board)
        return board

    def _build_auto_plans(self, keys: list[str]) -> list[tuple[str, list[str]]]:
        return orch_plan.build_plan_groups(keys)

    def _run_next_auto_plan(self) -> None:
        self.sequence.run_next()

    def _run_next_auto_plan_inner(self) -> None:
        self.sequence.run_next_inner()

    def _on_auto_release(self, ok: bool, kind: str, keys: list[str], label: str) -> None:
        self.sequence.on_release(ok, kind, keys, label)

    def _launch_auto_plan(self, kind: str, keys: list[str], label: str) -> None:
        self.sequence.launch_plan(kind, keys, label)

    def _release_auto_game_for_next(self, next_game: str, on_result=None) -> bool:
        return self.sequence.release_game_for_next(next_game, on_result=on_result)

    def _auto_start_ww_daily(self) -> None:
        self._auto_start_engine(["daily"])

    def _auto_plan_step_finished(self) -> None:
        self.sequence.step_finished()

    def _schedule_auto_advance(self) -> None:
        self.sequence.schedule_advance()

    def _auto_advance_when_idle(self) -> None:
        self.sequence.advance_when_idle()

    def _finish_auto_sequence(self) -> None:
        self.sequence.finish_sequence()

    def _abort_auto_sequence(self, mark_done: bool = True) -> None:
        self.sequence.abort_sequence(mark_done=mark_done)

    @staticmethod
    def _resolve_run_outcome(outcome: str | None, summaries: list[dict], failed: bool) -> str:
        return orch_summary.resolve_run_outcome(outcome, summaries, failed)

    @staticmethod
    def _latest_summary_path(summaries: list[dict], key: str) -> str:
        return orch_summary.latest_summary_path(summaries, key)

    @staticmethod
    def _summary_failures(summaries: list[dict]) -> list[dict]:
        return orch_summary.summary_failures(summaries)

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
        return orch_summary.build_run_summary(
            label=label,
            outcome=outcome,
            summaries=summaries,
            tasks=tasks,
            started_at=started_at,
            seconds=seconds,
            errors=errors,
            failures=failures,
            task_results=task_results,
        )

    def _aggregate_auto_summary(self, outcome: str | None = None) -> dict:
        return self.sequence.aggregate_summary(outcome)

    def _begin_auto_sequence(self, keys: list[str], exit_after: bool) -> None:
        self.sequence.begin_sequence(keys, exit_after)

    def start_auto(self) -> None:
        self.sequence.start_auto()

    def _start_background_plan(
        self,
        keys: list[str],
        name: str,
        marker: str | None = None,
    ) -> bool:
        return self.sequence.start_background_plan(keys, name, marker=marker)

    # ------------------------------------------------ parallel plan lanes
    def _start_parallel_background_plan(
        self,
        keys: list[str],
        name: str,
        cloud_keys: list[str],
        client_keys: list[str],
        marker: str | None = None,
    ) -> bool:
        return self.lanes.start_background_plan(
            keys,
            name,
            cloud_keys=cloud_keys,
            client_keys=client_keys,
            marker=marker,
        )

    def _lane_callbacks(self, lane: AutoLaneState) -> AutoLaneCallbacks:
        if lane.callbacks is None:
            lane.callbacks = AutoLaneCallbacks(self, lane.lane_id)
        return lane.callbacks

    def _lane_board_for_keys(self, keys) -> TaskBoard | None:
        try:
            first_game = get_spec(keys[0]).game
        except Exception:
            return None
        module = self.game_modules.get(first_game)
        page = self.game_pages.get(first_game)
        if module is not None and page is not None:
            original = self.auto_keys if self._auto_sequence_active else ()
            board = module.board_for_keys(page, orch_plan.report_keys(keys, original))
            if board is not None:
                return board
        return self.boards.get(first_game)

    def _format_parallel_status(self) -> str:
        return self.lanes.format_status()

    def _set_lane_status(
        self, lane: AutoLaneState, message: str, board: TaskBoard | None = None
    ) -> None:
        self.lanes.set_lane_status(lane, message, board)

    def _begin_lane_report(
        self, lane: AutoLaneState, label: str, task_keys, game_keys
    ) -> None:
        self.lanes.begin_lane_report(lane, label, task_keys, game_keys)

    def _finish_lane_report(
        self,
        lane: AutoLaneState,
        outcome: str,
        error: str = "",
        on_done=None,
        blocking: bool = False,
    ) -> None:
        self.lanes.finish_lane_report(
            lane, outcome, error, on_done=on_done, blocking=blocking
        )

    def _advance_parallel_lane(self, lane_id: str) -> None:
        self.lanes.advance_lane(lane_id)

    def _resume_parallel_lane_release(self, lane_id: str, ok: bool) -> None:
        self.lanes.resume_lane_release(lane_id, ok)

    def _start_parallel_lane_step(
        self, lane_id: str, lane: AutoLaneState, kind: str, keys: list[str]
    ) -> None:
        self.lanes.start_lane_step(lane_id, lane, kind, keys)

    def _on_lane_step_log(self, lane_id: str, message: str) -> None:
        self.lanes.on_executor_log(lane_id, message)

    def _on_lane_step_status(self, lane_id: str, message: str) -> None:
        self.lanes.on_executor_status(lane_id, message)

    def _on_lane_step_preview(self, lane_id: str, frame) -> None:
        self.lanes.on_executor_preview(lane_id, frame)

    def _on_lane_step_failed(self, lane_id: str, message: str) -> None:
        self.lanes.on_executor_failed(lane_id, message)

    def _on_lane_step_finished(self, lane_id: str) -> None:
        self.lanes.on_executor_finished(lane_id)

    def _on_lane_step_closed(self, lane_id: str, executor) -> None:
        self.lanes.on_executor_closed(lane_id, executor)

    def _schedule_parallel_lane_advance(self, lane_id: str, delay: int = 600) -> None:
        self.lanes.schedule_lane_advance(lane_id, delay)

    def _wait_and_advance_parallel_lane(
        self, lane_id: str, attempts: int = 0
    ) -> None:
        self.lanes.wait_and_advance_lane(lane_id, attempts)

    def _release_lane_game_for_next(
        self, lane: AutoLaneState, next_game: str, on_result=None
    ) -> bool:
        return self.lanes.release_lane_game(lane, next_game, on_result=on_result)

    def _close_lane_target_game(
        self, lane: AutoLaneState, target, on_done=None
    ) -> None:
        self.lanes.close_lane_target_game(lane, target, on_done=on_done)

    def _finish_parallel_lane(self, lane_id: str) -> None:
        self.lanes.finish_lane(lane_id)

    def _aggregate_parallel_summary(self, run, outcome: str | None = None) -> dict:
        return orch_summary.aggregate_parallel_summary(run, outcome)

    def _maybe_finish_parallel_run(self) -> None:
        self.lanes.maybe_finish_run()

    def _abort_parallel_run(self, mark_done: bool = True) -> None:
        self.lanes.abort_run(mark_done=mark_done)

    def _maybe_finalize_aborted_parallel_run(self) -> None:
        self.lanes.maybe_finalize_aborted_run()

    def _finalize_parallel_abort(self) -> None:
        self.lanes.finalize_abort()

    def _shutdown_parallel_run_for_exit(self) -> bool:
        return self.lanes.shutdown_for_exit()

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
        step = self._step
        if step is not None:
            if not step.shutdown(15000):
                _append_runtime_log(
                    f"step thread did not stop within 15s kind={getattr(step, 'kind', '?')}"
                )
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
        self.plan_count.setText(f"共 {len(plans)} 项")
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
            for index, plan in enumerate(ordered):
                if index:
                    rule = QFrame()
                    rule.setObjectName("paperRule")
                    rule.setFixedHeight(1)
                    self.schedule_cards_layout.addWidget(rule)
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
                self.schedule_cards_layout.addWidget(card, 1)
                self._schedule_cards.append(card)
        if len(plans) < 2:
            self.schedule_cards_layout.addStretch(1)

    def _rebuild_one_off_list(self, one_offs: list[OneOffPlan]) -> None:
        self._clear_layout(self.one_off_rows_layout)
        self._one_off_rows = []
        self.one_off_panel.setFixedHeight(142 if len(one_offs) > 1 else 112)
        self.one_off_hint.setVisible(not one_offs)
        self.one_off_scroll.setVisible(bool(one_offs))
        if not one_offs:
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
        library = getattr(self, "library_page", None)
        if card is None and library is None:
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
        daily_keys = [entry for _game, entry in REGISTRY.daily_entries()]
        for task_key in daily_keys:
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

        self._harvest_running = self._running_daily_keys()
        for task_key in self._harvest_running:
            if states[task_key][0] != "done":
                states[task_key] = ("running", "每日任务正在执行。")
        done_count = sum(1 for state, _detail in states.values() if state == "done")
        summary = (
            f"今日已领 {done_count} / {len(daily_keys)} 项每日任务。"
            if done_count
            else "今日尚未盖章。"
        )
        if card is not None:
            card.set_harvest(states, summary)
        if library is not None:
            library.set_states(states)
            if self.pages.currentWidget() is library:
                self.page_meta.setText(f"{len(library.cards)} 款游戏 · 今日已领 {done_count} 款")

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
        tasks = list(values["tasks"])
        for module in REGISTRY.modules:
            entry = module.daily_entry()
            if entry and entry in tasks:
                try:
                    module.sync_page_settings(self)
                except Exception:  # noqa: BLE001 - saving page settings must not block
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
    args = [arg for arg in sys.argv[1:] if arg not in {"--wait-instance", "--background", "--tray"}]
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
            if not auto and not background and not instance.show_existing_window():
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
    window = GardenWindow()
    if auto:
        keys = _reconcile_plan_keys(keys)
    window.auto_mode = auto
    window.auto_exit = exit_after
    window.auto_wait_previous = wait_previous
    window.auto_keys = keys
    if background and window.tray is not None:
        window.winId()  # 即使未显示也让桌面快捷方式能找到并唤出主窗口。
        window._hotkeys_ready = True
        QTimer.singleShot(0, window._apply_saved_hotkeys)
        _append_runtime_log("startup in background/tray mode")
    else:
        window.show_main_window()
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
