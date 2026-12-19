"""二重螺旋（DNA）· 周常任务设置页。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import WeeklyTasksPage


class DnaTaskPage(WeeklyTasksPage):
    """二重螺旋（DNA）· 任务页基类，沿用 NTE 周常页结构。"""

    game_key = "dna"
    TASK_PAGE: dict[str, int] = {}

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.reset_button.setVisible(False)

    def _info_page(self, rows) -> QWidget:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        for title, value in rows:
            label = QLabel(value)
            label.setWordWrap(True)
            layout.addWidget(self._setting_row(title, "", label))
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    def _settings_scroll(self, content: QWidget) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll


class DnaWeeklyPage(DnaTaskPage):
    """二重螺旋（DNA）· 周常任务页。"""

    TASKS = (
        (
            "dna_mijin",
            "二重螺旋-迷津",
            "从大世界进入迷津，使用止流手法战斗并累计时之纺线。",
        ),
    )
    TASK_PAGE = {"dna_mijin": 0}
    SECTION_TITLE = "周常任务"
    SECTION_HINT = "自动进入迷津并按止流角色循环持续战斗。"

    def _build_settings_page(self, key: str) -> QWidget:
        from ..settings import load_mijin_task_config

        cfg = load_mijin_task_config()
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.mijin_timeout = QSpinBox()
        self.mijin_timeout.setRange(0, 9999)
        self.mijin_timeout.setSuffix(" 秒")
        self.mijin_timeout.setValue(int(cfg.get("超时时间", 180) or 0))
        layout.addWidget(self._setting_row("超时时间", "", self.mijin_timeout))

        self.mijin_mode = QComboBox()
        for text in ("原地不动", "开局向前走", "自动前进到开战"):
            self.mijin_mode.addItem(text, text)
        self.mijin_mode.setCurrentIndex(
            max(0, self.mijin_mode.findData(cfg.get("挂机模式", "开局向前走")))
        )
        layout.addWidget(self._setting_row("挂机模式", "", self.mijin_mode))

        self.mijin_forward = QDoubleSpinBox()
        self.mijin_forward.setRange(0.0, 30.0)
        self.mijin_forward.setDecimals(1)
        self.mijin_forward.setSuffix(" 秒")
        self.mijin_forward.setValue(float(cfg.get("开局向前走", 1.0) or 0.0))
        layout.addWidget(self._setting_row("开局向前走", "", self.mijin_forward))

        self.mijin_settle = QDoubleSpinBox()
        self.mijin_settle.setRange(0.0, 30.0)
        self.mijin_settle.setDecimals(1)
        self.mijin_settle.setSuffix(" 秒")
        self.mijin_settle.setValue(float(cfg.get("进本等待(秒)", 0.0) or 0.0))
        layout.addWidget(self._setting_row("进本等待", "", self.mijin_settle))

        self.mijin_rounds = QSpinBox()
        self.mijin_rounds.setRange(0, 999)
        self.mijin_rounds.setValue(int(cfg.get("轮次", 5) or 0))
        layout.addWidget(self._setting_row("轮次", "", self.mijin_rounds))

        self.mijin_role = QComboBox()
        self.mijin_role.addItem("止流", "止流")
        self.mijin_role.setCurrentIndex(0)
        layout.addWidget(self._setting_row("角色", "", self.mijin_role))
        layout.addStretch(1)

        self.mijin_timeout.valueChanged.connect(self._save_weekly_settings)
        self.mijin_mode.currentIndexChanged.connect(self._save_weekly_settings)
        self.mijin_forward.valueChanged.connect(self._save_weekly_settings)
        self.mijin_settle.valueChanged.connect(self._save_weekly_settings)
        self.mijin_rounds.valueChanged.connect(self._save_weekly_settings)
        self.mijin_role.currentIndexChanged.connect(self._save_weekly_settings)
        return self._settings_scroll(content)

    def _save_weekly_settings(self, *_args) -> None:
        from ..settings import save_mijin_task_config

        save_mijin_task_config(
            {
                "超时时间": self.mijin_timeout.value(),
                "挂机模式": self.mijin_mode.currentData(),
                "开局向前走": float(self.mijin_forward.value()),
                "进本等待(秒)": float(self.mijin_settle.value()),
                "轮次": self.mijin_rounds.value(),
                "使用角色": "止流",
            }
        )
