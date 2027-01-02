"""鸣潮（WW）· 杂项页：放置不随每日流程运行的手动工具。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..ui_common import WeeklyTasksPage


class WwMiscPage(WeeklyTasksPage):
    """鸣潮（WW）· 杂项页：沿用周常页的任务列表、任务面板与底部日志。"""

    game_key = "wuthering"
    # WeeklyTasksPage.set_running 自己同步「运行任务 / 停止」与左侧 ▶ 按钮。
    handles_engine_running_controls = True
    SECTION_TITLE = "杂项"
    SECTION_HINT = "点击任务查看说明，点右侧 ▶ 确认后运行。"
    TASKS = (
        (
            "ww_fusion",
            "鸣潮-手动标准融合",
            "仅限手动确认后运行，连续融合未锁定声骸，无法撤销。",
        ),
    )

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings_title.setText("说明")
        self.reset_button.setVisible(False)
        # 「运行任务」与左侧 ▶ 都先经过确认弹窗，确认后才发出运行请求。
        self.run_button.clicked.disconnect()
        self.run_button.clicked.connect(self._confirm_fusion)
        self.set_status("空闲")

    def _build_settings_page(self, key: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for title, hint in (
            ("风险提示", "融合会永久消耗未锁定的声骸，包括没有标为弃置的声骸。"),
            ("使用条件", "仅支持简体中文客户端。请先进入大世界并锁定所有要保留的声骸。"),
            ("结束位置", "本次将连续融合到剩余材料不足 5 件，结束后停留在标准融合页。"),
        ):
            layout.addWidget(self._note_row(title, hint))
        layout.addStretch(1)
        return page

    @staticmethod
    def _note_row(title: str, hint: str) -> QFrame:
        row = QFrame()
        row.setObjectName("settingRow")
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(14, 9, 14, 9)
        row_layout.setSpacing(2)
        title_label = QLabel(title)
        title_label.setObjectName("settingTitle")
        title_label.setWordWrap(True)
        row_layout.addWidget(title_label)
        hint_label = QLabel(hint)
        hint_label.setObjectName("settingHint")
        hint_label.setWordWrap(True)
        row_layout.addWidget(hint_label)
        return row

    # ------------------------------------------------------------ 手动标准融合
    def _run_task(self, key: str) -> None:
        self.select_task(key)
        self._confirm_fusion()

    def _confirm_fusion(self) -> None:
        if not self.run_button.isEnabled():
            return
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("鸣潮 · 手动标准融合")
        dialog.setText("融合会永久消耗未锁定的声骸，包括没有标为弃置的声骸。")
        dialog.setInformativeText(
            "仅支持简体中文客户端。请先进入大世界并锁定所有要保留的声骸。"
            "本次将连续融合到剩余材料不足 5 件，结束后停留在标准融合页。"
        )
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
        if confirmed and self.run_button.isEnabled():
            self.run_requested.emit(self)
