"""白银之城（SP）· 咖啡工坊设置面板（周常任务页使用）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import QLabel, QSpinBox, QVBoxLayout, QWidget

from ...ui_common import option_row
from ..settings import load_settings, save_settings


class SpCoffeeSettings(QWidget):
    """咖啡工坊设置面板。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings = load_settings()
        self._loading = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        hint = QLabel("自动领取：每笔按当前关实际标价（4/6/15/20 点空闲行程）核验到账，直到剩余行程不足该关单笔消耗。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.timeout = QSpinBox()
        self.timeout.setRange(30, 7200)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(self.settings.coffee_timeout))
        layout.addWidget(option_row("总超时", self.timeout, min_width=120, max_width=150))
        layout.addStretch(1)

        self.timeout.valueChanged.connect(self._save)
        self._loading = False

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self.settings = replace(
            load_settings(),
            coffee_timeout=int(self.timeout.value()),
        )
        save_settings(self.settings)
        changed = getattr(self, "on_changed", None)
        if callable(changed):
            changed()
