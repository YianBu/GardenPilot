"""鸣潮（WW）· 每日任务页，采用方向 A「运行台」布局。

左列：执行流程（步骤流水线，由引擎日志与状态文本驱动）+ 本次配置
（默认折叠为摘要，点「编辑」展开原有设置控件）。
右列：运行控制、进度与流程日志。

对外的控件名与信号保持不变（run_button、stop_button、status_label、
log_view、target_buttons、settings() 等），GardenWindow 与自检按原名访问。
"""

from __future__ import annotations

import re
import time

from PySide6.QtCore import Qt, QTimer, Signal, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..ui_art import LogView
from ..ui_flow import DailyFlowMixin, StatusDot, StepRow, format_elapsed, repolish, status_tone
from ..ui_theme import page_qss
from .paths import ENGINE_DIR
from .engine.src.task.boss_catalog import DISPLAY, LABELS
from .settings import fourc_options
from .settings import (
    FARM_CULTIVATION,
    FARM_FORGERY,
    FARM_SIMULATION,
    FARM_TACET,
    load_settings,
    save_settings,
)

_CORE_STEPS = ("launch", "login", "monthly", "farm", "reward", "mail", "pass")
_EXTRA_STEPS = (
    ("garden", "检查每周乐园", "garden_check"),
    ("merge", "融合已弃置声骸", "merge_check"),
    ("fourc", "刷取 4C 声骸", "fourc_check"),
    ("echo_box", "声骸箱子", "echo_box_check"),
)
_STEP_LABELS = {
    "launch": "游戏启动",
    "login": "大世界",
    "monthly": "月卡",
    "farm": "体力副本",
    "reward": "每日奖励",
    "mail": "邮件",
    "pass": "先约电台",
    "garden": "周常乐园",
    "merge": "声骸融合",
    "fourc": "4C 声骸",
    "echo_box": "声骸箱子",
}
_STEP_DETAILS = {
    "launch": "正在启动游戏并等待登录…",
    "login": "等待进入大世界",
    "monthly": "发现月卡提示时自动领取",
    "reward": "通过坐标领取每日任务奖励",
    "mail": "打开邮件并领取附件",
    "pass": "领取先约电台奖励",
    "garden": "检查并完成周常乐园",
    "merge": "清理超过 1000 个已弃置声骸",
    "fourc": "传送到 Boss 并刷取 4C 声骸",
    "echo_box": "活跃度不足 100 时使用一个声骸箱子并领取奖励",
}
# 引擎日志（bridge.py 转译后的文案）到流程步骤的映射。
_LOG_TRIGGERS = (
    (("每日任务：将启动鸣潮", "每日任务：启动完整流程"), "launch"),
    (("步骤：等待进入大世界", "每日任务：等待进入大世界", "每日任务：等待游戏启动"), "login"),
    (("步骤：已进入大世界", "每日任务：游戏窗口已就绪"), "login"),
    (("发现月卡提示，点击领取",), "monthly"),
    (("打开每日任务",), "farm"),
    (("步骤：领取每日任务奖励", "通过坐标领取每日奖励"), "reward"),
    (("步骤：领取邮件",), "mail"),
    (("领取先约电台奖励",), "pass"),
    (("步骤：检查每周乐园",), "garden"),
    (("步骤：检查并融合声骸",), "merge"),
    (("start teleport to farm 4C echo",), "fourc"),
    (
        (
            "步骤：检查日常活跃度",
            "步骤：查找声骸箱子",
            "步骤：打开背包并定位特殊分类",
            "步骤：滚动背包分类栏",
            "步骤：读取物品名称与数量",
            "步骤：使用声骸箱子",
            "步骤：使用声骸箱子后领取每日奖励",
        ),
        "echo_box",
    ),
)
_LOG_DONE_MARKERS = ("每日任务已完成", "Daily Task Completed")
_TIMESTAMP = re.compile(r"^\d{1,2}:\d{2}:\d{2}\s*")
_TONE_COLORS = {
    "idle": "#C9C2B0",
    "running": "#D97706",
    "done": "#2F7D5B",
    "failed": "#9F1C1C",
    "stopped": "#A8A293",
}
_TARGET_LABELS = {
    FARM_CULTIVATION: "培养目标",
    FARM_TACET: "凝素领域（声骸）",
    FARM_FORGERY: "铸境研炼",
    FARM_SIMULATION: "模拟领域",
}

_TIMESTAMP = re.compile(r"^\d{1,2}:\d{2}:\d{2}\s*")


def _strip_timestamp(line: str) -> str:
    return _TIMESTAMP.sub("", str(line or "").strip())


class StatusLabel(QLabel):
    """QLabel 没有 textChanged；GardenWindow 直接 setText，这里转发成信号。"""

    text_changed = Signal(str)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().setText(text)
        self.setToolTip(text)
        self.text_changed.emit(text)


class RunLogView(LogView):
    """日志框；每一行追加时发出 line_added，供流程步骤跟随引擎日志。"""

    line_added = Signal(str)

    def appendPlainText(self, text: str) -> None:  # noqa: N802 - Qt API
        super().appendPlainText(text)
        self.line_added.emit(text)


class WwDailyPage(DailyFlowMixin, QWidget):
    """鸣潮（WW）· 每日任务完整流程页。"""

    run_requested = Signal()
    fusion_requested = Signal()
    stop_requested = Signal()
    progress_game = "wuthering"
    daily_live_steps = ("launch", "login", "monthly")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("wwDaily")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(page_qss("wwDaily"))
        settings = load_settings()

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
        flow_hint = QLabel("登录后领取月卡、日常奖励和邮件，并按所选目标刷取体力副本。")
        flow_hint.setObjectName("daMuted")
        flow_hint.setWordWrap(True)
        flow_titles.addWidget(flow_hint)
        flow_head.addLayout(flow_titles, 1)
        self.flow_count = QLabel("")
        self.flow_count.setObjectName("flowCount")
        flow_head.addWidget(self.flow_count, 0, Qt.AlignmentFlag.AlignTop)
        flow_layout.addLayout(flow_head)
        flow_layout.addSpacing(12)

        for key in list(_CORE_STEPS) + [key for key, _label, _attr in _EXTRA_STEPS]:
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
        extra_caption = QLabel("附加")
        extra_caption.setObjectName("daCaption")
        extra_row.addWidget(extra_caption)
        self.summary_extras = QLabel("")
        self.summary_extras.setObjectName("daSummaryExtra")
        self.summary_extras.setWordWrap(True)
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
        self.target_buttons: dict[str, QRadioButton] = {}
        self.target_group = QButtonGroup(self)
        self.target_group.setExclusive(True)
        for index, (label, value) in enumerate(
            (
                ("培养目标", FARM_CULTIVATION),
                ("凝素领域（声骸）", FARM_TACET),
                ("铸境研炼", FARM_FORGERY),
                ("模拟领域", FARM_SIMULATION),
            )
        ):
            button = QRadioButton(label)
            self.target_group.addButton(button, index)
            self.target_buttons[value] = button
            target_grid.addWidget(button, index // 2, index % 2)
        editor_layout.addLayout(target_grid)

        self.detail_title = QLabel("")
        self.detail_title.setObjectName("daCaption")
        editor_layout.addWidget(self.detail_title)

        self.sub_stack = QStackedWidget()
        cultivation = QWidget()
        cultivation_layout = QVBoxLayout(cultivation)
        cultivation_layout.setContentsMargins(0, 0, 0, 0)
        cultivation_hint = QLabel("按索拉指南的「培养目标」自动刷取突破材料、技能材料与声骸套装。")
        cultivation_hint.setObjectName("daMuted")
        cultivation_hint.setWordWrap(True)
        cultivation_layout.addWidget(cultivation_hint)
        self.sub_stack.addWidget(cultivation)

        tacet = QWidget()
        tacet_layout = QHBoxLayout(tacet)
        tacet_layout.setContentsMargins(0, 0, 0, 0)
        tacet_layout.setSpacing(8)
        tacet_layout.addWidget(QLabel("凝素领域序号"))
        self.tacet_spin = QSpinBox()
        self.tacet_spin.setRange(1, 22)
        tacet_layout.addWidget(self.tacet_spin)
        tacet_layout.addStretch(1)
        self.sub_stack.addWidget(tacet)

        forgery = QWidget()
        forgery_layout = QHBoxLayout(forgery)
        forgery_layout.setContentsMargins(0, 0, 0, 0)
        forgery_layout.setSpacing(8)
        forgery_layout.addWidget(QLabel("铸境研炼序号"))
        self.forgery_spin = QSpinBox()
        self.forgery_spin.setRange(1, 20)
        forgery_layout.addWidget(self.forgery_spin)
        forgery_layout.addStretch(1)
        self.sub_stack.addWidget(forgery)

        simulation = QWidget()
        simulation_layout = QHBoxLayout(simulation)
        simulation_layout.setContentsMargins(0, 0, 0, 0)
        simulation_layout.setSpacing(8)
        simulation_layout.addWidget(QLabel("材料"))
        self.material_combo = QComboBox()
        self.material_combo.addItem("贝币", "Shell Credit")
        self.material_combo.addItem("共鸣者经验", "Resonator EXP")
        self.material_combo.addItem("武器经验", "Weapon EXP")
        simulation_layout.addWidget(self.material_combo)
        simulation_layout.addStretch(1)
        self.sub_stack.addWidget(simulation)
        editor_layout.addWidget(self.sub_stack)

        extra_caption = QLabel("每日任务后运行的附加任务")
        extra_caption.setObjectName("daCaption")
        editor_layout.addWidget(extra_caption)
        extra_grid = QGridLayout()
        extra_grid.setHorizontalSpacing(12)
        extra_grid.setVerticalSpacing(8)
        self.garden_check = QCheckBox("检查每周乐园")
        self.merge_check = QCheckBox("已弃置声骸超过 1000 时融合")
        self.fourc_check = QCheckBox("传送并刷取 4C 声骸")
        self.echo_box_check = QCheckBox("活跃度不足时使用声骸箱子")
        self.echo_box_check.setToolTip(
            "日常领取完成后若活跃度仍未满 100，从背包特殊分类使用一个声骸箱子获得声骸，"
            "再领取日常奖励补足活跃度；默认关闭。"
        )
        self.exit_check = QCheckBox("完成后退出游戏并关闭启动器")
        extra_grid.addWidget(self.garden_check, 0, 0)
        extra_grid.addWidget(self.merge_check, 0, 1)
        extra_grid.addWidget(self.fourc_check, 1, 0)
        extra_grid.addWidget(self.echo_box_check, 1, 1)
        extra_grid.addWidget(self.exit_check, 2, 0)
        editor_layout.addLayout(extra_grid)
        self.fourc_row = QWidget()
        fourc = QHBoxLayout(self.fourc_row)
        fourc.setContentsMargins(0, 0, 0, 0)
        self.fourc_target = QComboBox()
        self.fourc_target.setIconSize(QSize(32, 32))
        self.fourc_target.setMinimumContentsLength(10)
        self.fourc_target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.fourc_target.addItem("默认 · 讨伐强敌第 1 项（序号）", "")
        folder = ENGINE_DIR / "assets" / "templates"
        portraits = {p.name.split("_1920x1080_")[0]: p for p in folder.glob("boss_picker_*.png")}
        for key, mode, number, name in fourc_options():
            path = portraits.get(f"boss_picker_{key.split(':')[0]}_{number:02}")
            icon = QIcon(QPixmap(str(path)).copy(0, 0, 112, 112)) if path else QIcon()
            self.fourc_target.addItem(icon, f"{LABELS[mode]} · {DISPLAY.get(name, name)}", key)
        self.fourc_target.setToolTip("头像定位需要简体中文客户端。默认选项沿用原有序号。")
        fourc.addWidget(self.fourc_target, 1)
        self.fourc_count = QSpinBox()
        self.fourc_count.setRange(1, 10000)
        self.fourc_count.setSuffix(" 次")
        fourc.addWidget(self.fourc_count)
        editor_layout.addWidget(self.fourc_row)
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
        self.status_dot = StatusDot()
        status_row.addWidget(self.status_dot)
        self.status_label = StatusLabel("空闲")
        self.status_label.setObjectName("status")
        status_row.addWidget(self.status_label, 1)
        self.elapsed_label = QLabel("")
        self.elapsed_label.setObjectName("daElapsed")
        self.elapsed_label.setVisible(False)
        status_row.addWidget(self.elapsed_label)
        log_layout.addLayout(status_row)
        self.log_view = RunLogView()
        self.log_view.setObjectName("log")
        self.log_view.setPlaceholderText("任务启动后，这里会显示每一步的运行记录。")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        log_layout.addWidget(self.log_view, 1)
        body.addWidget(log_card, 2)

        # ------------------------------------------------------ 运行控制
        action_bar = QFrame()
        action_bar.setObjectName("daActionBar")
        action_layout = QHBoxLayout(action_bar)
        action_layout.setContentsMargins(0, 0, 0, 6)
        action_layout.setSpacing(8)
        self.run_button = QPushButton("运行任务")
        self.run_button.setObjectName("start")
        self.run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_button.clicked.connect(lambda: self.run_requested.emit())
        action_layout.addWidget(self.run_button)
        self.fusion_button = QPushButton("手动标准融合…")
        self.fusion_button.clicked.connect(self._confirm_fusion)
        action_layout.addWidget(self.fusion_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit())
        action_layout.addWidget(self.stop_button)
        self._setup_run_panel(log_layout, action_bar)
        outer.addLayout(body, 1)

        # 恢复保存的设置（此时信号尚未连接）
        selected_farm = str(settings.get("farm", FARM_CULTIVATION))
        if selected_farm not in self.target_buttons:
            selected_farm = FARM_CULTIVATION
        self.target_buttons[selected_farm].setChecked(True)
        self.tacet_spin.setValue(int(settings.get("tacet_index", 1)))
        self.forgery_spin.setValue(int(settings.get("forgery_index", 1)))
        material_index = self.material_combo.findData(settings.get("material", "Shell Credit"))
        if material_index >= 0:
            self.material_combo.setCurrentIndex(material_index)
        self.garden_check.setChecked(bool(settings.get("check_garden", True)))
        self.merge_check.setChecked(bool(settings.get("merge_echo", False)))
        self.fourc_check.setChecked(bool(settings.get("farm_4c", False)))
        key = settings.get("fourc_target", "")
        if self.fourc_target.findData(key) < 0:
            self.fourc_target.addItem("目标无效，请重新选择", key)
        self.fourc_target.setCurrentIndex(self.fourc_target.findData(key))
        self.fourc_count.setValue(settings.get("fourc_count", 10000))
        self.fourc_row.setVisible(self.fourc_check.isChecked())
        self.fourc_check.toggled.connect(self.fourc_row.setVisible)
        self.fourc_target.currentIndexChanged.connect(self._on_config_changed)
        self.fourc_count.valueChanged.connect(self._on_config_changed)
        self.echo_box_check.setChecked(bool(settings.get("echo_box", False)))
        self.exit_check.setChecked(bool(settings.get("exit_after", False)))

        # 连接信号
        for value, button in self.target_buttons.items():
            button.toggled.connect(
                lambda checked, farm=value: self._on_target_toggled(checked, farm)
            )
        self.tacet_spin.valueChanged.connect(self._on_config_changed)
        self.forgery_spin.valueChanged.connect(self._on_config_changed)
        self.material_combo.currentIndexChanged.connect(self._on_config_changed)
        self.garden_check.toggled.connect(self._on_config_changed)
        self.merge_check.toggled.connect(self._on_config_changed)
        self.fourc_check.toggled.connect(self._on_config_changed)
        self.echo_box_check.toggled.connect(self._on_config_changed)
        self.exit_check.toggled.connect(self._on_config_changed)
        self.edit_button.clicked.connect(self._toggle_editor)
        self.status_label.text_changed.connect(self._on_status_changed)
        self.log_view.line_added.connect(self._on_log_line)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._refresh_elapsed)

        self._update_subpage(selected_farm)
        self._apply_tone("idle")
        self._refresh_config_summary()

    # ------------------------------------------------------------ 配置面板
    def _on_target_toggled(self, checked: bool, farm: str) -> None:
        if checked:
            self._update_subpage(farm)
            self._on_config_changed()

    def _update_subpage(self, farm: str | None = None) -> None:
        farm = farm or self._target_value()
        mapping = {
            FARM_CULTIVATION: 0,
            FARM_TACET: 1,
            FARM_FORGERY: 2,
            FARM_SIMULATION: 3,
        }
        titles = {
            FARM_CULTIVATION: "培养目标",
            FARM_TACET: "凝素领域（声骸）",
            FARM_FORGERY: "铸境研炼",
            FARM_SIMULATION: "模拟领域",
        }
        self.sub_stack.setCurrentIndex(mapping.get(farm, 0))
        self.detail_title.setText(titles.get(farm, "培养目标"))

    def _target_value(self) -> str:
        for value, button in self.target_buttons.items():
            if button.isChecked():
                return value
        return FARM_CULTIVATION

    def _confirm_fusion(self):
        if self._running:
            return
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("鸣潮 · 手动标准融合")
        dialog.setText("融合会永久消耗未锁定的声骸，包括没有标为弃置的声骸。")
        dialog.setInformativeText("仅支持简体中文客户端。请先进入大世界并锁定所有要保留的声骸。"
                                  "本次将连续融合到剩余材料不足 5 件，结束后停留在标准融合页。")
        check = QCheckBox("我已锁定要保留的声骸，确认本次融合")
        dialog.setCheckBox(check)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        start = dialog.addButton("开始融合", QMessageBox.ButtonRole.AcceptRole)
        start.setEnabled(False)
        check.toggled.connect(start.setEnabled)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        confirmed = dialog.clickedButton() is start and check.isChecked()
        dialog.deleteLater()
        if confirmed and not self._running:
            self.fusion_requested.emit()

    def _on_config_changed(self, *_args) -> None:
        save_settings(self.settings())
        self._refresh_config_summary()

    def _farm_summary(self) -> str:
        target = self._target_value()
        if target == FARM_TACET:
            return f"凝素领域（声骸） · 序号 {self.tacet_spin.value()}"
        if target == FARM_FORGERY:
            return f"铸境研炼 · 序号 {self.forgery_spin.value()}"
        if target == FARM_SIMULATION:
            return f"模拟领域 · {self.material_combo.currentText()}"
        return "培养目标 · 按索拉指南自动刷取"

    def _enabled_extra_keys(self) -> list[str]:
        keys: list[str] = []
        from .settings import should_check_weekly_garden

        for key, _label, attr in _EXTRA_STEPS:
            if key == "garden" and not should_check_weekly_garden():
                continue
            box = getattr(self, attr, None)
            if box is not None and box.isChecked():
                keys.append(key)
        return keys

    def _refresh_config_summary(self) -> None:
        from .settings import should_check_weekly_garden

        self.summary_target.setText(self._farm_summary())
        extras: list[str] = []
        # 本周乐园已完成时每日流程不再附带这项检查，摘要与执行步骤保持一致。
        if self.garden_check.isChecked():
            extras.append("每周乐园 · 本次检查" if should_check_weekly_garden() else "每周乐园 · 本周已完成")
        if self.merge_check.isChecked():
            extras.append("融合已弃置声骸")
        if self.fourc_check.isChecked():
            extras.append(f"4C · {self.fourc_target.currentText()} × {self.fourc_count.value()}")
        if self.echo_box_check.isChecked():
            extras.append("使用声骸箱子补足日常")
        if self.exit_check.isChecked():
            extras.append("完成后退出游戏并关闭启动器")
        self.summary_extras.setText("　".join("✓ " + item for item in extras) if extras else "无附加任务")
        if not self._running:
            self._reset_flow_to_config()

    def settings(self) -> dict:
        settings = load_settings()
        settings.update(
            {
                "farm": self._target_value(),
                "tacet_index": self.tacet_spin.value(),
                "forgery_index": self.forgery_spin.value(),
                "material": self.material_combo.currentData(),
                "check_garden": self.garden_check.isChecked(),
                "merge_echo": self.merge_check.isChecked(),
                "farm_4c": self.fourc_check.isChecked(),
                "fourc_target": self.fourc_target.currentData(),
                "fourc_count": self.fourc_count.value(),
                "echo_box": self.echo_box_check.isChecked(),
                "exit_after": self.exit_check.isChecked(),
            }
        )
        return settings

    # ------------------------------------------------------------ 执行流程
    _WORK_STEPS = ("farm", "reward", "mail", "pass")

    def work_step_keys(self) -> list[str]:
        return list(self._WORK_STEPS) + self._enabled_extra_keys()

    def skip_steps_for_engine(self) -> list[str]:
        """今日已完成、本次引擎运行应跳过的步骤。"""
        done = self._daily_done()
        return [key for key in self.work_step_keys() if key in done]

    def all_work_done_note(self) -> str:
        work = self.work_step_keys()
        done = self._daily_done()
        if work and all(key in done for key in work):
            return "今日执行流程已全部完成，无需重跑；明日刷新后可再次运行。"
        return ""

    def _reset_flow_to_config(self) -> None:
        self._flow_started = False
        self._flow_finished = False
        self._current_step = None
        self._run_step_keys = list(_CORE_STEPS) + self._enabled_extra_keys()
        self._step_states = self._restore_daily_states(self._run_step_keys)
        self._render_flow()

    def _render_flow(self) -> None:
        keys = self._run_step_keys
        for key in keys:
            state = self._step_states.get(key, "pending")
            detail = ""
            if key == "farm":
                if state == "pending":
                    detail = self._farm_summary()
                elif state == "running":
                    detail = "正在刷取：" + self._farm_summary()
            elif state in ("running", "failed", "stopped"):
                detail = _STEP_DETAILS.get(key, "")
            self._step_widgets[key].update_step(_STEP_LABELS[key], state, detail)
        self._refresh_timeline()

    result_keys = {}

    def _on_log_line(self, line: str) -> None:
        message = _strip_timestamp(line)
        if not message or not self._flow_started or self._flow_finished:
            return
        if any(marker in message for marker in _LOG_DONE_MARKERS):
            self._finish_steps("done")
            return
        for needles, key in _LOG_TRIGGERS:
            if any(needle in message for needle in needles):
                self._advance_to(key)
                return

    def _apply_tone(self, tone: str) -> None:
        if tone == self._tone:
            return
        self._tone = tone
        self.status_label.setProperty("tone", tone)
        repolish(self.status_label)
        self.status_dot.set_color(_TONE_COLORS.get(tone, _TONE_COLORS["idle"]))

    def _on_status_changed(self, text: str) -> None:
        tone = status_tone(text)
        self._apply_tone(tone)
        if not self._flow_started or self._flow_finished:
            return
        if tone == "done":
            self._finish_steps("done")
        elif tone == "failed":
            self._finish_steps("failed")
        elif tone == "stopped":
            self._finish_steps("stopped")

    def _refresh_elapsed(self) -> None:
        if self._running and self._started_at is not None:
            self.elapsed_label.setText(format_elapsed(time.monotonic() - self._started_at))

    # ------------------------------------------------------------ 运行状态
    def set_running(self, running: bool) -> None:
        """由 GardenWindow 在每日引擎启动 / 结束时调用。"""
        running = bool(running)
        self.fusion_button.setEnabled(not running)
        if getattr(self, "_manual_fusion", False):
            self._running = running
            self._flow_started = False
            self.edit_button.setEnabled(not running)
            return
        if running:
            if self._editing:
                self._toggle_editor()
            self._running = True
            self._started_at = time.monotonic()
            self.elapsed_label.setText("00:00")
            self.elapsed_label.setVisible(True)
            self._run_step_keys = list(_CORE_STEPS) + self._enabled_extra_keys()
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
