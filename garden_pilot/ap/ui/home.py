"""蓝色星原（AP）· 家园大模块页（家园每日设置与一键家园订单设置）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import append_log_line, repolish
from ..settings import SEED_KEYS, load_settings, save_settings


class ApHomePage(QWidget):
    """蓝色星原（AP）· 家园模块页：保留自动买种子、自动添加种子与闪亮奇珍设置。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "ap"
        self.last_frame = None
        self.settings = load_settings()
        self._run_key = "ap_home_daily"
        self._loading = True

        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(False)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self.foreground_check.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("家园")
        title.setObjectName("sectionTitle")
        titles.addWidget(title)
        hint = QLabel(
            "家园每日先收取家园产出，再按开关执行买种子、添加种子与闪亮奇珍；"
            "一键家园订单会提交可交付订单并把缺料加入家园终端。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        titles.addWidget(hint)
        header.addLayout(titles, 1)

        self.start_button = QPushButton("运行家园每日")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(40)
        self.start_button.clicked.connect(self._run_home_daily)
        header.addWidget(self.start_button)
        self.order_button = QPushButton("运行一键家园订单")
        self.order_button.setObjectName("start")
        self.order_button.setMinimumHeight(40)
        self.order_button.clicked.connect(self._run_home_order)
        header.addWidget(self.order_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.stop_button)
        layout.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 4, 0)
        container_layout.setSpacing(12)

        daily_group = QGroupBox("家园每日")
        daily_layout = QVBoxLayout(daily_group)
        daily_layout.setContentsMargins(16, 20, 16, 14)
        daily_layout.setSpacing(8)
        self.auto_buy_seeds = QCheckBox("自动买种子")
        self.auto_buy_seeds.setChecked(bool(self.settings.home_auto_buy_seeds))
        daily_layout.addWidget(self.auto_buy_seeds)
        seed_hint = QLabel("每日限购种子（勾选后按当日限购各买到上限，未勾选时不会前往小铺）：")
        seed_hint.setObjectName("hint")
        seed_hint.setWordWrap(True)
        daily_layout.addWidget(seed_hint)
        seed_grid = QGridLayout()
        seed_grid.setContentsMargins(18, 0, 0, 0)
        seed_grid.setHorizontalSpacing(18)
        seed_grid.setVerticalSpacing(6)
        self.seed_checks: dict[str, QCheckBox] = {}
        for index, seed in enumerate(SEED_KEYS):
            check = QCheckBox(seed)
            check.setChecked(seed in self.settings.home_seeds)
            seed_grid.addWidget(check, index // 4, index % 4)
            self.seed_checks[seed] = check
        daily_layout.addLayout(seed_grid)
        self.auto_add_seeds = QCheckBox("自动添加种子")
        self.auto_add_seeds.setChecked(bool(self.settings.home_auto_add_seeds))
        daily_layout.addWidget(self.auto_add_seeds)
        self.shiny_treasure = QCheckBox("闪亮奇珍")
        self.shiny_treasure.setChecked(bool(self.settings.home_shiny_treasure))
        daily_layout.addWidget(self.shiny_treasure)
        shiny_hint = QLabel(
            "闪亮奇珍：按最大数量购买角色养成和奇波养成的折扣商品，星结卡只买幻彩。"
        )
        shiny_hint.setObjectName("hint")
        shiny_hint.setWordWrap(True)
        daily_layout.addWidget(shiny_hint)
        container_layout.addWidget(daily_group)

        order_group = QGroupBox("一键家园订单")
        order_layout = QVBoxLayout(order_group)
        order_layout.setContentsMargins(16, 20, 16, 14)
        order_layout.setSpacing(8)
        self.order_submit_normal = QCheckBox("提交普通订单")
        self.order_submit_normal.setChecked(bool(self.settings.order_submit_normal))
        order_layout.addWidget(self.order_submit_normal)
        self.order_use_kiln = QCheckBox("使用元素石炉转换")
        self.order_use_kiln.setChecked(bool(self.settings.order_use_kiln))
        order_layout.addWidget(self.order_use_kiln)
        self.order_auto_craft = QCheckBox("缺料时自动安排制作")
        self.order_auto_craft.setChecked(bool(self.settings.order_auto_craft))
        order_layout.addWidget(self.order_auto_craft)
        order_hint = QLabel(
            "先收取产物并交单，刷新无法制作的订单。能做的立即开工，不等待，下次收取后再交。"
            "关闭后不自动开工。特殊订单「烟花工坊大采购」缺料时按名称刷新，重读后有现货就交。"
        )
        order_hint.setObjectName("hint")
        order_hint.setWordWrap(True)
        order_layout.addWidget(order_hint)
        container_layout.addWidget(order_group)
        container_layout.addStretch(1)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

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

        self.auto_buy_seeds.toggled.connect(self._save)
        self.auto_add_seeds.toggled.connect(self._save)
        self.shiny_treasure.toggled.connect(self._save)
        self.order_submit_normal.toggled.connect(self._save)
        self.order_use_kiln.toggled.connect(self._save)
        self.order_auto_craft.toggled.connect(self._save)
        for check in self.seed_checks.values():
            check.toggled.connect(self._save)
        self._sync_seed_enabled()
        self._loading = False

    def _sync_seed_enabled(self) -> None:
        enabled = self.auto_buy_seeds.isChecked()
        for check in self.seed_checks.values():
            check.setEnabled(enabled)

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self._sync_seed_enabled()
        seeds = [seed for seed in SEED_KEYS if self.seed_checks[seed].isChecked()]
        self.settings = replace(
            load_settings(),
            home_auto_buy_seeds=self.auto_buy_seeds.isChecked(),
            home_seeds=seeds,
            home_auto_add_seeds=self.auto_add_seeds.isChecked(),
            home_shiny_treasure=self.shiny_treasure.isChecked(),
            order_submit_normal=self.order_submit_normal.isChecked(),
            order_use_kiln=self.order_use_kiln.isChecked(),
            order_auto_craft=self.order_auto_craft.isChecked(),
        )
        save_settings(self.settings)

    def _run_home_daily(self) -> None:
        self._run_key = "ap_home_daily"
        self.run_requested.emit(self)

    def _run_home_order(self) -> None:
        self._run_key = "ap_home_order"
        self.run_requested.emit(self)

    def selected_keys(self) -> list[str]:
        return [self._run_key]

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.order_button.setEnabled(not running)
        self.start_button.setProperty("running", running and self._run_key == "ap_home_daily")
        self.order_button.setProperty("running", running and self._run_key == "ap_home_order")
        repolish(self.start_button)
        repolish(self.order_button)
        self.stop_button.setEnabled(running)

    def refresh_task_statuses(self) -> None:
        return None
