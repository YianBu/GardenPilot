"""异环（NTE）· 每日任务页面与配置子页。

每日页采用方向 A「运行台」布局：执行流程由异环任务的 status 回调
（`set_status("异象界域")` 等）驱动，配置折叠为「本次配置」摘要，
右侧是运行控制、进度与流程日志。
"""

from __future__ import annotations

import time

import numpy as np

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...ui_art import LogView
from ...ui_common import (
    SummaryLabel,
    append_log_line,
    repolish,
    setting_row,
)
from ...ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, status_tone
from ...ui_theme import page_qss
from ..settings import (
    SelectionError,
    active_nte_extras,
    hunter_target_options,
    load_settings as load_nte_settings,
    pilgrimage_target_options,
    save_settings as save_nte_settings,
)
from .catalog import NTE_DAILY_STEPS

_TONE_COLORS = {
    "idle": "#C9C2B0",
    "running": "#D97706",
    "done": "#2F7D5B",
    "failed": "#9F1C1C",
    "stopped": "#A8A293",
}
_TARGET_STEP_KEYS = {
    "nte_pilgrimage": "pilgrimage",
    "nte_anomaly_domain": "domain",
    "nte_hunter": "hunter",
}
_EXTRA_STEP_KEYS = {
    "nte_gift": "gift",
    "nte_cinema": "cinema",
    "nte_store": "store",
    "nte_city_delivery": "city_delivery",
    "nte_volleyball": "volleyball",
    "nte_volleyball_energy": "volleyball_energy",
}
_STEP_ORDER = (
    "launch",
    "login",
    "monthly",
    "pilgrimage",
    "domain",
    "hunter",
    "coffee",
    "claim",
    "gift",
    "cinema",
    "store",
    "city_delivery",
    "volleyball",
    "volleyball_energy",
)
_STEP_LABELS = {
    "launch": "游戏启动",
    "login": "大世界",
    "monthly": "月卡",
    "pilgrimage": "异象巡礼",
    "domain": "异象界域",
    "hunter": "异象追猎",
    "coffee": "一咖舍",
    "claim": "每日奖励",
    "gift": "羁遇赠礼",
    "cinema": "影院约会",
    "store": "活动商店",
    "city_delivery": "运通全城",
    "volleyball": "排球之星",
    "volleyball_energy": "排球清活力",
}
_STEP_DETAILS = {
    "launch": "正在启动游戏并等待登录…",
    "login": "等待进入大世界",
    "monthly": "发现月卡提示时自动领取",
    "pilgrimage": "优先完成本周固定巡礼副本",
    "domain": "按所选类型刷取异象界域",
    "hunter": "挑战所选追猎目标",
    "coffee": "领取一咖舍累计收益",
    "claim": "领取邮件、活跃度与环期任务奖励",
    "gift": "按角色优先级赠送礼物",
    "cinema": "影院约会互动",
    "store": "按配置购买商店物品",
    "city_delivery": "派出运通全城订单",
    "volleyball": "自动完成周常排球联赛",
    "volleyball_energy": "新秀赛事「热身时间 01」清空活力",
}
# 任务 status 文案 → 流程步骤（子串匹配，长的名字放前面）。
_STATUS_STEP_NAMES = (
    ("异象巡礼", "pilgrimage"),
    ("异象界域", "domain"),
    ("异象追猎", "hunter"),
    ("一咖舍", "coffee"),
    ("每日领取", "claim"),
    ("羁遇赠礼", "gift"),
    ("影院约会", "cinema"),
    ("商店购买", "store"),
    ("运通全城", "city_delivery"),
    ("排球之星", "volleyball"),
    ("排球清活力", "volleyball_energy"),
)


class NteConfigPageMixin:
    """NTE config sub-page factory shared by the standalone and daily pages."""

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
        return setting_row(
            title,
            hint,
            widget,
            margins=(12, 9, 12, 9),
            min_width=220,
            max_width=310,
        )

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
                self._setting_row(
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
                self._setting_row(
                    "领取奖励次数", "0 表示按当前体力自动计算。", self.domain_rounds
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
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            self.pil_target = QComboBox()
            for label, value in pilgrimage_target_options():
                self.pil_target.addItem(label, value)
            self.pil_target.setCurrentIndex(
                max(0, self.pil_target.findData(settings.pilgrimage_target))
            )
            layout.addWidget(
                self._setting_row(
                    "巡礼目标",
                    "选择固定挑战的巡礼副本，本周剩余次数内会重复挑战这一个副本。",
                    self.pil_target,
                )
            )
            self.pil_day = QComboBox()
            self.pil_day.addItems(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
            self.pil_day.setCurrentText(settings.pilgrimage_start_day)
            layout.addWidget(
                self._setting_row(
                    "每周开始日",
                    "从所选星期起优先执行巡礼，本周更早的日期会跳过。",
                    self.pil_day,
                )
            )
            layout.addStretch(1)
            self.pil_target.currentIndexChanged.connect(self._save)
            self.pil_day.currentIndexChanged.connect(self._save)
            return page
        if key == "nte_hunter":
            page = QWidget()
            form = QFormLayout(page)
            self.hunter_target = QComboBox()
            for label, value in hunter_target_options():
                self.hunter_target.addItem(label, value)
            self.hunter_target.setCurrentIndex(
                max(0, self.hunter_target.findData(settings.hunter_target))
            )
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
            "exp": "选择经验与甲硬币任务的具体奖励目标。",
            "skill": "选择要刷取的异能升级材料序号。",
            "arc": "选择要刷取的弧盘突破材料序号。",
            "console": "选择要刷取的空幕序号。",
        }
        self.domain_target_hint.setText(hints.get(key, ""))

    def _show_module(self, row: int) -> None:
        if row >= 0:
            self.config_stack.setCurrentIndex(row)


class NteDailyPage(DailyFlowMixin, NteConfigPageMixin, QWidget):
    """异环（NTE）· 每日完整流程页（方向 A 运行台布局）。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)
    daily_live_steps = ("launch", "login", "monthly")
    _TARGET_STEPS = ("pilgrimage", "domain", "hunter")
    _MONTHLY_LOG_MARKERS = ("检测到月卡弹窗",)

    TARGETS = (
        ("nte_pilgrimage", "异象巡礼"),
        ("nte_anomaly_domain", "异象界域"),
        ("nte_hunter", "异象追猎"),
    )
    MODULES = TARGETS
    EXTRAS = (
        ("nte_gift", "羁遇赠礼"),
        ("nte_cinema", "影院约会"),
        ("nte_store", "商店购买"),
        ("nte_city_delivery", "运通全城"),
        ("nte_volleyball", "排球之星"),
        ("nte_volleyball_energy", "排球清活力"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("nteDaily")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("nteDaily"))
        self.game_key = "nte"
        self.progress_game = "nte"
        settings = load_nte_settings()

        self._running = False
        self._editing = False
        self._started_at: float | None = None
        self._flow_started = False
        self._flow_finished = False
        self._run_step_keys: list[str] = []
        self._step_states: dict[str, str] = {}
        self._current_step: str | None = None
        self._tone = ""
        self._step_widgets: dict[str, StepRow] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(12)

        # ------------------------------------------------------ 运行控制
        action_bar = QFrame()
        action_bar.setObjectName("daActionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 0, 0, 6)
        action_layout.setSpacing(8)
        self.start_button = QPushButton("运行任务")
        self.start_button.setObjectName("start")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(lambda: self.run_requested.emit(self))
        action_layout.addWidget(self.start_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        action_layout.addWidget(self.stop_button)

        body = QHBoxLayout()
        body.setSpacing(14)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_container = QWidget()
        left_container.setObjectName("daLeft")
        left_col = QVBoxLayout(left_container)
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(12)
        left_scroll.setWidget(left_container)
        self._left_scroll = left_scroll
        body.addWidget(left_scroll, 3)

        # ------------------------------------------------------ 执行流程卡片
        flow_card = QFrame()
        flow_card.setObjectName("daCard")
        flow_layout = QVBoxLayout(flow_card)
        flow_layout.setContentsMargins(18, 14, 18, 12)
        flow_layout.setSpacing(0)
        flow_head = QHBoxLayout()
        flow_head.setSpacing(8)
        flow_titles = QVBoxLayout()
        flow_titles.setSpacing(2)
        flow_title = QLabel("执行流程")
        flow_title.setObjectName("daCardTitle")
        flow_titles.addWidget(flow_title)
        flow_hint = QLabel("巡礼可单独开启，在指定日期优先执行。下方流程只列出本次要执行的任务。")
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("flowCount")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(12)
        for key in _STEP_ORDER:
            row = StepRow()
            flow_layout.addWidget(row)
            self._step_widgets[key] = row
        flow_layout.addStretch(1)
        left_col.addWidget(flow_card, 1)

        # ------------------------------------------------------ 本次配置卡片
        config_card = QFrame()
        config_card.setObjectName("daCard")
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(18, 14, 18, 14)
        config_layout.setSpacing(10)
        config_head = QHBoxLayout()
        config_head.setSpacing(8)
        config_title = QLabel("本次配置")
        config_title.setObjectName("daCardTitle")
        config_head.addWidget(config_title)
        config_head.addStretch(1)
        self.edit_button = QPushButton("编辑配置")
        self.edit_button.setObjectName("daLink")
        self.edit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_button.setFlat(True)
        config_head.addWidget(self.edit_button)
        config_layout.addLayout(config_head)

        self.summary = QWidget()
        summary_layout = QVBoxLayout(self.summary)
        summary_layout.setContentsMargins(0, 0, 0, 0)
        summary_layout.setSpacing(6)
        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        target_caption = QLabel("目标")
        target_caption.setObjectName("daCaption")
        target_row.addWidget(target_caption)
        self.summary_target = QLabel("")
        self.summary_target.setObjectName("daChip")
        target_row.addWidget(self.summary_target)
        target_row.addStretch(1)
        summary_layout.addLayout(target_row)
        extra_row = QHBoxLayout()
        extra_row.setSpacing(8)
        extra_caption = QLabel("已配置")
        extra_caption.setObjectName("daCaption")
        extra_row.addWidget(extra_caption)
        self.summary_extras = SummaryLabel()
        self.summary_extras.setObjectName("daSummaryExtra")
        extra_row.addWidget(self.summary_extras, 1)
        summary_layout.addLayout(extra_row)
        config_layout.addWidget(self.summary)

        self.editor = QFrame()
        self.editor.setObjectName("daEditor")
        editor_layout = QVBoxLayout(self.editor)
        editor_layout.setContentsMargins(0, 12, 0, 0)
        editor_layout.setSpacing(8)

        target_caption_edit = QLabel("日常目标")
        target_caption_edit.setObjectName("daCaption")
        editor_layout.addWidget(target_caption_edit)
        target_grid = QGridLayout()
        target_grid.setHorizontalSpacing(12)
        target_grid.setVerticalSpacing(8)
        self.target_buttons: dict[str, QCheckBox] = {}
        for index, (key, name) in enumerate(self.TARGETS):
            button = QCheckBox(name)
            self.target_buttons[key] = button
            target_grid.addWidget(button, index // 3, index % 3)
        editor_layout.addLayout(target_grid)
        target_hint = QLabel(
            "巡礼开启后从每周开始日优先执行；界域与追猎互斥，可各自与巡礼同时启用。"
        )
        target_hint.setObjectName("daMuted")
        target_hint.setWordWrap(True)
        editor_layout.addWidget(target_hint)

        self.detail_title = QLabel("")
        self.detail_title.setObjectName("daCaption")
        editor_layout.addWidget(self.detail_title)
        self.config_stack = QStackedWidget()
        for key, _name in self.MODULES:
            self.config_stack.addWidget(self._config_page(key))
        editor_layout.addWidget(self.config_stack)

        extra_caption = QLabel("每日任务后运行的附加任务")
        extra_caption.setObjectName("daCaption")
        editor_layout.addWidget(extra_caption)
        extra_grid = QGridLayout()
        extra_grid.setHorizontalSpacing(12)
        extra_grid.setVerticalSpacing(8)
        self.extra_checks: dict[str, QCheckBox] = {}
        extra_tooltips = {
            "nte_volleyball": "周一起随每日检查，本周完成后跳过。",
            "nte_volleyball_energy": "运通达到本周活力上限的次日，在运通的位置按实测余额清活力。周一 05:00 重置。",
        }
        for index, (key, name) in enumerate(self.EXTRAS):
            check = QCheckBox(name)
            tooltip = extra_tooltips.get(key)
            if tooltip:
                check.setToolTip(tooltip)
            self.extra_checks[key] = check
            extra_grid.addWidget(check, index // 3, index % 3)
        editor_layout.addLayout(extra_grid)
        extra_schedule_hint = QLabel("运通全城每天收单派车，达到活力上限的当天照常派车。次日起改打排球清活力，清完本周跳过。排球之星单独计算。")
        extra_schedule_hint.setObjectName("daMuted")
        extra_schedule_hint.setWordWrap(True)
        editor_layout.addWidget(extra_schedule_hint)
        city_limit_row = QHBoxLayout()
        city_limit_row.setSpacing(8)
        city_limit_label = QLabel("运通全城同时派遣数量")
        city_limit_label.setObjectName("daMuted")
        self.city_limit_spin = QSpinBox()
        self.city_limit_spin.setRange(1, 20)
        self.city_limit_spin.setToolTip(
            "每天最多派几单（默认 3，范围 1～20）；实际派出量仍受当天订单数与刷新结果限制。"
        )
        city_limit_row.addWidget(city_limit_label)
        city_limit_row.addWidget(self.city_limit_spin)
        city_limit_row.addStretch(1)
        editor_layout.addLayout(city_limit_row)
        self.exit_after_check = QCheckBox("完成后退出游戏并关闭启动器")
        self.exit_after_check.setToolTip(
            "整个异环任务队列结束后关闭 HTGame.exe 和所有异环启动器进程。"
        )
        editor_layout.addWidget(self.exit_after_check)
        editor_layout.addStretch(1)
        self.editor.setVisible(False)
        config_layout.addWidget(self.editor)
        left_col.insertWidget(0, config_card, 0)

        # ------------------------------------------------------ 状态与日志
        log_card = QFrame()
        log_card.setObjectName("daCard")
        log_layout = QVBoxLayout(log_card)
        log_layout.setContentsMargins(16, 14, 16, 14)
        log_layout.setSpacing(8)
        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_dot = StatusDot(_TONE_COLORS["idle"])
        status_row.addWidget(self.status_dot)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label, 1)
        self.elapsed_label = QLabel("")
        self.elapsed_label.setObjectName("daElapsed")
        self.elapsed_label.setVisible(False)
        status_row.addWidget(self.elapsed_label)
        log_layout.addLayout(status_row)
        self.log_view = LogView()
        self.log_view.setObjectName("log")
        self.log_view.setPlaceholderText("任务启动后，这里会显示每一步的运行记录。")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        log_layout.addWidget(self.log_view, 1)
        body.addWidget(log_card, 2)
        self._setup_run_panel(log_layout, action_bar)
        outer.addLayout(body, 1)

        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(True)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox("前台点击")
        self.foreground_check.setVisible(False)

        # 恢复保存的选择（此时尚未连接页面的汇总信号）
        for key, button in self.target_buttons.items():
            step = NTE_DAILY_STEPS.get(key)
            if key == "nte_hunter" and "domain" in settings.routine_steps:
                button.setChecked(False)
            else:
                button.setChecked(step in settings.routine_steps)
        for key, check in self.extra_checks.items():
            check.setChecked(key in settings.extra_tasks)
        self.city_limit_spin.setValue(max(1, min(20, int(settings.city_delivery_limit))))
        self.exit_after_check.setChecked(bool(settings.exit_after_task))

        for key, button in self.target_buttons.items():
            button.toggled.connect(
                lambda checked, k=key: self._on_target_toggled(checked, k)
            )
        for check in self.extra_checks.values():
            check.toggled.connect(self._on_config_changed)
        self.city_limit_spin.valueChanged.connect(self._on_config_changed)
        self.exit_after_check.toggled.connect(self._on_config_changed)
        self.edit_button.clicked.connect(self._toggle_editor)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh_elapsed)

        self._sync_module_to_target()
        self._apply_tone("idle")
        self._refresh_config_summary()

    # ------------------------------------------------------------ 配置面板
    def _on_target_toggled(self, checked: bool, key: str) -> None:
        if checked and key in ("nte_anomaly_domain", "nte_hunter"):
            other_key = (
                "nte_hunter" if key == "nte_anomaly_domain" else "nte_anomaly_domain"
            )
            other = self.target_buttons.get(other_key)
            if other is not None and other.isChecked():
                blocker = QSignalBlocker(other)
                other.setChecked(False)
                del blocker
        if checked:
            self._show_module_by_key(key)
        self._save()
        self._refresh_config_summary()

    def _on_config_changed(self, *_args) -> None:
        self._save()
        self._refresh_config_summary()

    def _show_module_by_key(self, key: str) -> None:
        keys = [item[0] for item in self.MODULES]
        if key in keys:
            self._show_module(keys.index(key))

    def _sync_module_to_target(self) -> None:
        for key, _label in self.TARGETS:
            if self.target_buttons[key].isChecked():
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

    def _target_summary(self) -> str:
        parts: list[str] = []
        if self.target_buttons["nte_pilgrimage"].isChecked():
            parts.append(f"异象巡礼 · {self.pil_target.currentText()}")
        if self.target_buttons["nte_anomaly_domain"].isChecked():
            parts.append(f"异象界域 · {self.domain_type.currentText()}")
        if self.target_buttons["nte_hunter"].isChecked():
            parts.append(f"异象追猎 · {self.hunter_target.currentText()}")
        return " + ".join(parts) if parts else "未选择日常目标"

    def _plan_steps(self, *, filter_weekday: bool = False) -> list[str]:
        steps: list[str] = ["launch", "login", "monthly"]
        for key, _label in self.TARGETS:
            if self.target_buttons[key].isChecked():
                steps.append(_TARGET_STEP_KEYS[key])
        steps.extend(["coffee", "claim"])
        extras = [key for key, check in self.extra_checks.items() if check.isChecked()]
        if filter_weekday:
            extras = active_nte_extras(extras)
        for task_key in extras:
            step = _EXTRA_STEP_KEYS.get(task_key)
            if step:
                steps.append(step)
        return steps

    def _refresh_config_summary(self) -> None:
        self.summary_target.setText(self._target_summary())
        names = dict(self.EXTRAS)
        extras = [
            names.get(key, key)
            for key, check in self.extra_checks.items()
            if check.isChecked()
        ]
        self.summary_extras.set_items(extras, "无附加任务")
        if not self._running:
            self._reset_flow_to_config()

    def _routine_step_keys(self) -> list[str]:
        """当前界面勾选对应的日常步骤顺序（与 _save 写入的 routine_steps 一致）。"""
        steps: list[str] = []
        if self.target_buttons["nte_pilgrimage"].isChecked():
            steps.append("pilgrimage")
        if self.target_buttons["nte_anomaly_domain"].isChecked():
            steps.append("domain")
        elif self.target_buttons["nte_hunter"].isChecked():
            steps.append("hunter")
        steps.extend(["coffee", "claim"])
        return list(dict.fromkeys(steps))

    def _save(self, *_args) -> bool:
        settings = load_nte_settings()
        steps = self._routine_step_keys()
        settings.routine_steps = list(steps)
        settings.extra_tasks = [
            key for key, check in self.extra_checks.items() if check.isChecked()
        ]
        settings.city_delivery_limit = self.city_limit_spin.value()
        settings.exit_after_task = self.exit_after_check.isChecked()
        if hasattr(self, "domain_type"):
            settings.anomaly_domain_type = self.domain_type.currentData()
            settings.anomaly_domain_exp_target = self.domain_exp.currentData()
            settings.anomaly_domain_ability_id = self.ability_id.value()
            settings.anomaly_domain_arc_id = self.arc_id.value()
            settings.anomaly_domain_console_id = self.console_id.value()
            settings.anomaly_domain_claim_count = self.domain_rounds.value()
        if hasattr(self, "pil_target"):
            settings.pilgrimage_target = self.pil_target.currentData()
            settings.pilgrimage_start_day = self.pil_day.currentText()
        if hasattr(self, "hunter_target"):
            settings.hunter_target = self.hunter_target.currentData() or self.hunter_target.currentText()
            settings.hunter_keep_dungeon = self.hunter_keep.isChecked()
        try:
            try:
                save_nte_settings(settings)
            except SelectionError as exc:
                if not self._editing:
                    raise
                extras = "、".join(label for key, label in self.EXTRAS if key in settings.extra_tasks)
                if QMessageBox.question(
                    self, "重新确认异环日常",
                    f"{exc}\n目标：{self._target_summary()}\n固定任务：咖舍、领取\n"
                    f"附加任务：{extras or '无'}\n要按当前页面的全部设置保存吗？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                ) != QMessageBox.Yes:
                    return False
                save_nte_settings(settings, confirm_selection=True)
        except (OSError, ValueError) as exc:
            self.append_log(f"异环设置未保存：{exc}")
            return False
        return True

    def selected_keys(self) -> list[str]:
        if not self._save():
            return []
        keys = active_nte_extras(
            key for key, check in self.extra_checks.items() if check.isChecked()
        )
        keys.insert(0, "nte_daily")
        return keys

    def remaining_daily_keys(self, keys) -> list[str]:
        """今日已完成的附加任务不再派发；日常内的步骤由 NteRoutineTask 跳过。"""
        from ..tasks.routine import ordered_routine_keys

        done = self._daily_done()
        routine_steps = ordered_routine_keys(self._routine_step_keys())
        routine_left = [step for step in routine_steps if step not in done]
        result: list[str] = []
        for key in keys:
            if key == "nte_daily":
                if routine_steps and not routine_left:
                    continue
                result.append(key)
                continue
            step = _EXTRA_STEP_KEYS.get(key)
            if step and step in done:
                continue
            result.append(key)
        return result

    # ------------------------------------------------------------ 执行流程
    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._run_step_keys = self._plan_steps(filter_weekday=True)
        self._step_states = self._restore_daily_states(self._run_step_keys)
        self._render_flow()

    def _target_step_summary(self, key: str) -> str:
        """目标步骤当前选择的配置，空闲时与进行中显示在步骤下方（同鸣潮「体力副本」）。"""
        if key == "pilgrimage" and hasattr(self, "pil_target"):
            return f"巡礼副本 · {self.pil_target.currentText()}"
        if key == "hunter" and hasattr(self, "hunter_target"):
            return f"追猎目标 · {self.hunter_target.currentText()}"
        if key == "domain" and hasattr(self, "domain_type"):
            kind = str(self.domain_type.currentData() or "exp")
            if kind == "skill":
                target = f"序号 {self.ability_id.value()}"
            elif kind == "arc":
                target = f"序号 {self.arc_id.value()}"
            elif kind == "console":
                target = f"序号 {self.console_id.value()}"
            else:
                target = self.domain_exp.currentText()
            return f"{self.domain_type.currentText()} · {target}"
        return ""

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key in keys:
            state = self._step_states.get(key, "pending")
            detail = ""
            if state == "skipped":
                detail = self.optional_skip_detail
            elif key in self._TARGET_STEPS:
                summary = self._target_step_summary(key)
                if state == "pending":
                    detail = summary
                elif state == "running":
                    detail = "正在刷取：" + summary if summary else ""
                elif state in ("failed", "stopped"):
                    detail = _STEP_DETAILS.get(key, summary)
            elif state in ("running", "failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key].update_step(_STEP_LABELS[key], state, detail)
        self._refresh_timeline()

    result_keys = {**_TARGET_STEP_KEYS, **_EXTRA_STEP_KEYS, "nte_claim_daily": "claim", "nte_coffee": "coffee"}

    def _apply_tone(self, tone: str) -> None:
        if tone == self._tone:
            return
        self._tone = tone
        self.status_label.setProperty("tone", tone)
        repolish(self.status_label)
        self.status_dot.set_color(_TONE_COLORS.get(tone, _TONE_COLORS["idle"]))

    def _refresh_elapsed(self) -> None:
        if self._running and self._started_at is not None:
            self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))

    def _apply_running_status(self, text: str) -> None:
        if not self._flow_started or self._flow_finished:
            return
        if text == "等待回到大世界":
            self._advance_to("login")
            return
        if text == "已完成":
            self._complete_current()
            return
        if "失败" in text:
            self._fail_current()
            return
        if "停止" in text:
            return
        for name, key in _STATUS_STEP_NAMES:
            if name in text:
                self._advance_to_step(key)
                return

    def set_status(self, message: str) -> None:
        text = str(message or "")
        self.status_label.setText(text)
        self.status_label.setToolTip(text)
        tone = status_tone(text)
        self._apply_tone(tone)
        if text == "启动完成" and self._complete_launch():
            return
        if self._running:
            self._apply_running_status(text)
        elif tone == "done":
            self._finish_steps("done")
        elif tone == "failed":
            self._finish_steps("failed")
        elif tone == "stopped":
            self._finish_steps("stopped")

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)
        if any(marker in str(message) for marker in self._MONTHLY_LOG_MARKERS):
            self._advance_to("monthly")

    def show_frame(self, frame: np.ndarray) -> None:
        return None

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.start_button.setText("运行中…" if running else "运行任务")
        self.start_button.setProperty("running", running)
        repolish(self.start_button)
        self.stop_button.setEnabled(running)
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._started_at = time.monotonic()
            self.elapsed_label.setText("00:00")
            self.elapsed_label.setVisible(True)
            self._run_step_keys = self._plan_steps(filter_weekday=True)
            self._step_states = self._restore_daily_states(self._run_step_keys)
            self._current_step = None
            self._flow_started = True
            self._flow_finished = False
            pending = self._pending_step_keys()
            if pending:
                self._advance_to(pending[0])
            else:
                self._render_flow()
            self._apply_tone("running")
            if not self._timer.isActive():
                self._timer.start()
            return
        if self._running:
            self._running = False
            self._timer.stop()
            if self._started_at is not None:
                self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))
