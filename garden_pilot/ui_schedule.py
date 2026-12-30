"""计划任务编辑对话框与计划卡片组件。"""

from __future__ import annotations

import json
from datetime import datetime

from PySide6.QtCore import QDate, QDateTime, QRectF, QMimeData, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDateEdit,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedLayout,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from .plans import (
    GAME_DAILY_MODULES,
    GAME_LABELS,
    OneOffPlan,
    Plan,
    normalize_plan_keys,
)
from .ui_art import STATE_INK, ScenicStrip, set_symbol
from .ui_theme import current_theme, ACCENT_HOVER, TEXT_SECONDARY, set_themed_style
from .tasks import (
    SCHEDULE_MODULES,
    get_spec,
    schedule_plan_name,
)
from .ui_common import repolish as _repolish


class _EditorBanner(ScenicStrip):
    def __init__(self, title, detail):
        super().__init__()
        self.setFixedHeight(84)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(19, 10, 12, 12)
        layout.setSpacing(2)
        layout.addWidget(_label(title, "editorTitle"))
        layout.addWidget(_label(detail, "paperHint"))


class EmptySchedule(ScenicStrip):
    def __init__(self):
        super().__init__()
        self.setMaximumHeight(184)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 16, 18)
        layout.setSpacing(8)
        layout.addStretch()
        layout.addWidget(_label("还没有每日计划", "scheduleSection"))
        layout.addWidget(_label("选好游戏和时间，每天就能按顺序自动运行。", "paperHint"))
        layout.addSpacing(6)
        self.create = QPushButton("新建每日计划")
        self.create.setObjectName("planRunLarge")
        layout.addWidget(self.create, 0, Qt.AlignLeft)
        layout.addStretch()


class _PlanRules(ScenicStrip):
    def __init__(self, plan: Plan):
        super().__init__()
        self.setMinimumHeight(56)
        self.setMaximumHeight(98)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 4, 0, 4)
        row.setSpacing(12)
        if plan.exit_after:
            finish = "注销子会话并退出" if plan.logoff_child_session else "退出 GardenPilot"
        else:
            finish = "注销子会话" if plan.logoff_child_session else "保持运行"
        rules = (
            ("运行时限", f"{plan.timeout_hours} 小时" if plan.timeout_hours else "不限时"),
            ("已有任务运行时", "排队等待" if plan.wait_previous else "跳过本次"),
            ("计划完成后", finish),
        )
        for index, (caption, value) in enumerate(rules):
            if index:
                line = QFrame()
                line.setObjectName("scheduleTimeRule")
                line.setFixedSize(1, 32)
                row.addWidget(line)
            column = QVBoxLayout()
            column.setSpacing(4)
            column.addStretch()
            column.addWidget(_label(caption, "scheduleMeta"))
            column.addWidget(_label(value, "scheduleGroupTitle"))
            column.addStretch()
            row.addLayout(column, 3 if index == 2 else 2)
        row.addStretch(3)


def _label(text, name="settingTitle"):
    label = QLabel(text)
    label.setObjectName(name)
    return label


def _editor(dialog, title, detail, width):
    dialog.setWindowTitle(title)
    dialog.setModal(True)
    dialog.setMinimumWidth(width)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.setSpacing(16)
    layout.addWidget(_EditorBanner(title, detail))
    return layout


def _panel(layout):
    frame = QFrame()
    frame.setObjectName("paperPanel")
    body = QVBoxLayout(frame)
    body.setContentsMargins(16, 14, 16, 15)
    body.setSpacing(10)
    layout.addWidget(frame)
    return body


def _fields(layout, *items):
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(6)
    for i, (caption, control, stretch) in enumerate(items):
        label = _label(caption)
        label.setBuddy(control)
        control.setMinimumHeight(36)
        grid.addWidget(label, 0, i)
        grid.addWidget(control, 1, i)
        grid.setColumnStretch(i, stretch)
    layout.addLayout(grid)


def _choices(layout, items, *, exclusive=False):
    row = QHBoxLayout()
    row.setSpacing(8)
    buttons = {}
    for key, title, description in items:
        button = QPushButton(title)
        button.setObjectName("gameChoice")
        button.setAutoDefault(False)
        button.setMinimumHeight(38)
        button.setCheckable(True)
        button.setAutoExclusive(exclusive)
        button.setCursor(Qt.PointingHandCursor)
        button.setToolTip(description)
        button.toggled.connect(
            lambda active, b=button: set_symbol(b, "done" if active else ("pending" if exclusive else "plus"), 15)
        )
        set_symbol(button, "pending" if exclusive else "plus", 15)
        row.addWidget(button, 1)
        buttons[key] = button
    layout.addLayout(row)
    return buttons


def _footer(dialog, layout, action):
    row = QHBoxLayout()
    summary = _label("", "paperHint")
    row.addWidget(summary, 1)
    cancel = QPushButton("取消")
    cancel.setAutoDefault(False)
    cancel.clicked.connect(dialog.reject)
    save = QPushButton(action)
    save.setObjectName("start")
    save.setDefault(True)
    save.clicked.connect(dialog.accept)
    for button in (cancel, save):
        button.setMinimumSize(86, 38)
        row.addWidget(button)
    layout.addLayout(row)
    return summary, save


class _SequenceList(QListWidget):
    def __init__(self, caption):
        super().__init__()
        self.setObjectName("editorLane")
        self.setAccessibleName(caption)
        self.setFlow(QListWidget.LeftToRight)
        self.setMinimumHeight(58)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setSpacing(3)
        self.setWrapping(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragDropOverwriteMode(False)

    def sizeHint(self):
        hint = super().sizeHint()
        height = self.sizeHintForRow(0) if self.count() else self.fontMetrics().height()
        hint.setHeight(max(58, height + 2 * (self.spacing() + self.frameWidth()) + 8))
        return hint

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.count():
            with QPainter(self.viewport()) as painter:
                painter.setPen(QColor(current_theme().muted))
                painter.drawText(self.viewport().rect().adjusted(12, 0, 0, 0),
                                 Qt.AlignVCenter | Qt.AlignLeft, "未选择任务")


class ScheduleDialog(QDialog):
    """Choose games and arrange the queue without changing plan semantics."""

    def __init__(self, parent=None, plan=None) -> None:
        super().__init__(parent)
        self.plan = plan
        layout = _editor(self, "编辑每日计划" if plan else "新建每日计划",
                         "每天定时启动，按你设置的顺序逐个执行。", 710)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("留空时按游戏和时间命名")
        self.time_edit = QTimeEdit(QTime(9, 0))
        self.time_edit.setDisplayFormat("HH:mm")
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(0, 24)
        self.timeout_spin.setSpecialValueText("不限时")
        self.timeout_spin.setSuffix(" 小时")
        _fields(layout, ("计划名称", self.name_edit, 5), ("每天执行", self.time_edit, 2),
                ("超时限制", self.timeout_spin, 2))

        body = _panel(layout)
        heading = QHBoxLayout()
        heading.addWidget(_label("选择游戏", "planTitle"))
        heading.addStretch()
        self.select_all = QPushButton("全部选择")
        self.select_all.setObjectName("paperLink")
        self.select_all.setAutoDefault(False)
        self.select_all.clicked.connect(self._toggle_all)
        heading.addWidget(self.select_all)
        body.addLayout(heading)
        self._module_labels = {key: title for key, title, _ in SCHEDULE_MODULES}
        self.game_buttons = _choices(body, [
            (key, title.removesuffix("每日"), tip) for key, title, tip in SCHEDULE_MODULES
        ])
        for key, button in self.game_buttons.items():
            button.clicked.connect(lambda on, k=key: self._toggle_module(k, on))

        order = QHBoxLayout()
        order.addWidget(_label("执行顺序", "planTitle"))
        order.addWidget(_label("从左到右依次执行，可拖动排序", "scheduleMeta"))
        order.addStretch()
        self.move_buttons = []
        for delta, text in ((-1, "左移"), (1, "右移")):
            button = QPushButton(text)
            button.setObjectName("paperLink")
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, d=delta: self._move_module(d))
            self.move_buttons.append(button)
            order.addWidget(button)
        self.remove_button = QPushButton("移除")
        self.remove_button.setObjectName("paperLink")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self._remove_module)
        order.addWidget(self.remove_button)
        body.addLayout(order)
        self._normalizing_sequence = False
        self.sequence_list = _SequenceList("执行顺序")
        self.sequence_list.currentRowChanged.connect(lambda *_: self._sync_editor())
        self.sequence_list.model().rowsMoved.connect(lambda *_: self._schedule_sequence_normalize())
        body.addWidget(self.sequence_list)

        options = QHBoxLayout()
        self.exit_check = QCheckBox("完成后自动退出")
        self.exit_check.setChecked(True)
        self.exit_check.setToolTip("计划结束后退出 GardenPilot。手动停止、超时或仍有排队计划时不退出。")
        self.logoff_check = QCheckBox("完成后注销子会话")
        self.logoff_check.setToolTip(
            "计划结束后关闭并注销 Windows 子会话（其中的游戏随之关闭），"
            "GardenPilot 继续在托盘运行。手动停止、超时或仍有排队计划时不注销。"
        )
        self.timeout_spin.setToolTip("从计划实际启动时计时，整个计划共用时限。超时后请求停止本计划，保留排队任务。")
        self.wait_check = QCheckBox("有任务运行时排队等待")
        self.wait_check.setToolTip("不勾选时，若到点仍有任务运行，本次计划将跳过。")
        options.addWidget(self.exit_check)
        options.addSpacing(20)
        options.addWidget(self.logoff_check)
        options.addSpacing(20)
        options.addWidget(self.wait_check)
        options.addStretch()
        layout.addLayout(options)
        self.summary, self.save_button = _footer(self, layout, "保存修改" if plan else "创建计划")
        self.time_edit.timeChanged.connect(self._sync_editor)
        if plan is not None:
            self.name_edit.setText(plan.name)
            self._set_time(self.time_edit, plan.time_text)
            for key in plan.task_keys:
                self._add_module(key)
            self.timeout_spin.setValue(int(plan.timeout_hours))
            self.exit_check.setChecked(bool(plan.exit_after))
            self.logoff_check.setChecked(bool(plan.logoff_child_session))
            self.wait_check.setChecked(bool(plan.wait_previous))
        elif self.game_buttons:
            self._add_module(next(iter(self.game_buttons)))
        self._sync_editor()

    def _toggle_all(self):
        choose = not all(button.isChecked() for button in self.game_buttons.values())
        for key, button in self.game_buttons.items():
            if choose != button.isChecked():
                self._toggle_module(key, choose)

    def _toggle_module(self, key, checked):
        if checked:
            self._add_module(key)
        else:
            widget = self.sequence_list
            keys = self._list_keys(widget)
            if key in keys:
                widget.takeItem(keys.index(key))
        self._sync_editor()

    def _sync_editor(self):
        keys = self._all_sequence_keys()
        for key, button in self.game_buttons.items():
            button.setChecked(key in keys)
        self.select_all.setText("清空选择" if all(k in keys for k in self.game_buttons) else "全部选择")
        self.save_button.setEnabled(bool(keys))
        self.summary.setText(f"每天 {self.time_edit.text()}  ·  已选 {len(keys)} 项任务" if keys else "请至少选择一项任务")
        widget = self.sequence_list
        row = widget.currentRow()
        self.remove_button.setEnabled(row >= 0)
        self.move_buttons[0].setEnabled(self._can_move(row, row - 1))
        self.move_buttons[1].setEnabled(self._can_move(row, row + 1))

    def _can_move(self, row: int, target: int) -> bool:
        count = self.sequence_list.count()
        return 0 <= row < count and 0 <= target < count

    def _add_module(self, module_key: str) -> None:
        if not module_key:
            return
        widget = self.sequence_list
        for index in range(widget.count()):
            if str(widget.item(index).data(Qt.UserRole)) == module_key:
                widget.setCurrentRow(index)
                self._sync_editor()
                return
        label = (
            self._module_labels.get(module_key)
            or schedule_plan_name([module_key])
            or module_key
        )
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, module_key)
        widget.insertItem(self._insert_row_for_game(widget, module_key), item)
        self._sync_editor()
        self._normalize_sequence(widget)
        self._select_key(module_key)

    def _list_keys(self, widget: QListWidget) -> list[str]:
        return [
            str(widget.item(index).data(Qt.UserRole))
            for index in range(widget.count())
        ]

    def _all_sequence_keys(self) -> list[str]:
        return normalize_plan_keys(self._list_keys(self.sequence_list))

    def _module_game(self, module_key: str) -> str:
        try:
            return get_spec(module_key).game
        except KeyError:
            return ""

    def _insert_row_for_game(self, widget: QListWidget, module_key: str) -> int:
        """Insert after the last card of the same game, or append a new game."""
        game = self._module_game(module_key)
        last = -1
        for index in range(widget.count()):
            other = str(widget.item(index).data(Qt.UserRole))
            if self._module_game(other) == game:
                last = index
        return last + 1 if last >= 0 else widget.count()

    def _normalize_sequence(self, widget: QListWidget | None = None) -> None:
        """Keep cards of one game adjacent, including after drag and drop."""
        target = widget or self.sequence_list
        keys = self._list_keys(target)
        ordered = normalize_plan_keys(keys)
        if ordered == keys:
            self._sync_editor()
            return
        labels: dict[str, str] = {}
        for index in range(target.count()):
            item = target.item(index)
            labels[str(item.data(Qt.UserRole))] = item.text()
        current = target.currentItem()
        selected = str(current.data(Qt.UserRole)) if current is not None else ""
        self._normalizing_sequence = True
        target.blockSignals(True)
        try:
            target.clear()
            for key in ordered:
                item = QListWidgetItem(
                    labels.get(key)
                    or self._module_labels.get(key)
                    or schedule_plan_name([key])
                    or key
                )
                item.setData(Qt.UserRole, key)
                target.addItem(item)
        finally:
            target.blockSignals(False)
            self._normalizing_sequence = False
        self._select_key(selected)

    def _schedule_sequence_normalize(self, widget: QListWidget | None = None) -> None:
        if self._normalizing_sequence:
            return
        target = widget or self.sequence_list
        QTimer.singleShot(0, lambda: self._normalize_sequence(target))

    def _select_key(self, key: str) -> None:
        if not key:
            return
        widget = self.sequence_list
        keys = self._list_keys(widget)
        if key in keys:
            widget.setCurrentRow(keys.index(key))
        self._sync_editor()

    def _remove_module(self):
        widget = self.sequence_list
        if widget.currentRow() >= 0:
            widget.takeItem(widget.currentRow())
            self._sync_editor()

    def _move_module(self, delta: int) -> None:
        widget = self.sequence_list
        row = widget.currentRow()
        target = row + delta
        if not self._can_move(row, target):
            return
        item = widget.takeItem(row)
        widget.insertItem(target, item)
        moved = str(item.data(Qt.UserRole))
        self._normalize_sequence(widget)
        self._select_key(moved)

    def accept(self) -> None:  # noqa: N802 - Qt API
        self._normalize_sequence()
        if not self._all_sequence_keys():
            QMessageBox.warning(self, "计划任务", "请至少添加一个模块。")
            return
        super().accept()

    @staticmethod
    def _set_time(editor: QTimeEdit, text: str) -> None:
        value = QTime.fromString(str(text or ""), "HH:mm")
        if value.isValid():
            editor.setTime(value)

    def values(self) -> dict:
        time_text = self.time_edit.time().toString("HH:mm")

        tasks = self._all_sequence_keys()
        label = schedule_plan_name(tasks) or "未选择模块"
        name_time = time_text.replace(":", "")
        name = self.name_edit.text().strip() or f"{label} {name_time}"
        return {
            "id": self.plan.id if self.plan is not None else "",
            "name": name,
            "time": time_text,
            "tasks": tasks,
            "timeout_hours": self.timeout_spin.value(),
            "exit_after": self.exit_check.isChecked(),
            "logoff_child_session": self.logoff_check.isChecked(),
            "wait_previous": self.wait_check.isChecked(),
        }


class ModuleLink(QLabel):
    """Arrow indicating serial execution in the queue."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        set_symbol(self, "arrow", 15, "#849281")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)


class _Grip(QWidget):
    """Six-dot drag handle shown at the left of a large module card."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(14, 22)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event) -> None:
        theme = current_theme()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.muted))
            for column in (-2.5, 2.5):
                for row in (-5.0, 0.0, 5.0):
                    painter.drawEllipse(
                        QRectF(7.0 + column - 1.3, 11.0 + row - 1.3, 2.6, 2.6)
                    )


class _ChipName(QLabel):
    """Centered game name that may shrink without forcing the row wider."""

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if hint.height() < 0:
            hint = super().sizeHint()
        hint.setWidth(0)
        return hint


def _paint_theme_switch(
    painter: QPainter,
    bounds: QRectF,
    checked: bool,
    theme,
    *,
    text_px: int,
    focus: bool = False,
) -> None:
    """Draw the shared on/off switch: solid rail when on, empty dashed-free card when off."""
    painter.setRenderHint(QPainter.Antialiasing)
    rect = bounds.adjusted(1.0, 1.0, -1.0, -1.0)
    radius = rect.height() / 2.0
    if checked:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.button))
        knob_color = QColor("#FFFFFF")
        text_color = QColor("#FFFFFF")
    else:
        painter.setPen(QPen(QColor(theme.muted), 1.0))
        painter.setBrush(QColor(theme.card))
        knob_color = QColor(theme.muted)
        text_color = QColor(theme.text)
    painter.drawRoundedRect(rect, radius, radius)

    knob_radius = max(4.0, radius - 3.0)
    knob_center_x = (
        rect.right() - radius if checked else rect.left() + radius
    )
    painter.setPen(Qt.NoPen)
    painter.setBrush(knob_color)
    painter.drawEllipse(
        QRectF(
            knob_center_x - knob_radius,
            rect.center().y() - knob_radius,
            knob_radius * 2.0,
            knob_radius * 2.0,
        )
    )

    font = painter.font()
    font.setPixelSize(text_px)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(text_color)
    half = rect.width() / 2.0
    text_rect = QRectF(
        rect.left() if checked else rect.left() + half,
        rect.top(),
        half,
        rect.height(),
    )
    painter.drawText(text_rect, Qt.AlignCenter, "开" if checked else "关")

    if focus:
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(theme.accent), 1.6))
        ring = bounds.adjusted(0.8, 0.8, -0.8, -0.8)
        painter.drawRoundedRect(ring, ring.height() / 2.0, ring.height() / 2.0)


class _TaskSwitch(QWidget):
    """Mouse-transparent indicator mirroring one task's enabled flag."""

    def __init__(self, checked: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.checked = bool(checked)
        self.setFixedSize(40, 21)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, event) -> None:
        theme = current_theme()
        with QPainter(self) as painter:
            _paint_theme_switch(
                painter,
                QRectF(self.rect()),
                self.checked,
                theme,
                text_px=11,
            )


class AutoSwitch(QAbstractButton):
    """Small themed sliding switch for the plan auto-run flag."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(50, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setObjectName("autoSwitch")
        self.setAccessibleName("自动执行")
        self.setToolTip("关闭后不再按时启动，仍可手动运行。")

    def paintEvent(self, event) -> None:
        theme = current_theme()
        with QPainter(self) as painter:
            _paint_theme_switch(
                painter,
                QRectF(self.rect()),
                self.isChecked(),
                theme,
                text_px=12,
                focus=self.hasFocus(),
            )


class ModuleChip(QFrame):
    """A small task card attached to one start time."""

    MODULE_DRAG_MIME = "application/x-gardenpilot-module"

    reorder_requested = Signal(str, str, bool)
    toggle_requested = Signal(str)
    details_requested = Signal(str)

    def __init__(
        self,
        index: int,
        key: str,
        label: str,
        description: str = "",
        plan_id: str = "",
        enabled: bool = True,
        parent=None,
        *,
        large: bool = False,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.plan_id = plan_id
        self.task_enabled = bool(enabled)
        self.large = bool(large)
        self._state = "pending"
        self._state_detail = ""
        self._progress_phase = 0.0
        self.setObjectName("moduleCard")
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip(f"{description}\n点击名称查看任务，拖动排序。空格切换启停，回车查看任务。")
        self.setAcceptDrops(True)
        self.setProperty("dragOver", False)
        self.setProperty("taskEnabled", self.task_enabled)
        self.setProperty("large", self.large)
        self.setProperty("taskState", self._state)
        self._press_pos = None
        self._dragging = False
        name = _ChipName(label) if self.large else QLabel(label)
        name.setObjectName("moduleName")
        name.setProperty("taskEnabled", self.task_enabled)
        self.name_label = name
        self.state_label = None
        self._left_stack = None
        self._grip = None
        self.task_switch = None
        self._progress_timer = None
        if self.large:
            self.setMinimumHeight(82)
            self.setMaximumHeight(142)
            stack = QVBoxLayout(self)
            stack.setContentsMargins(4, 5, 4, 6)
            stack.setSpacing(3)
            stack.addStretch(2)
            name.setAlignment(Qt.AlignCenter)
            stack.addWidget(name)
            self.detail_label = _ChipName("待执行" if enabled else "已停用")
            self.detail_label.setTextFormat(Qt.PlainText)
            self.detail_label.setObjectName("scheduleMeta")
            self.detail_label.setAlignment(Qt.AlignCenter)
            stack.addWidget(self.detail_label)
            stack.addStretch(2)
            layout = QHBoxLayout()
            stack.addLayout(layout)
            stack.addStretch(1)
            layout.addStretch()
            layout.setSpacing(8)
            left_slot = QWidget()
            left_slot.setFixedSize(14, 22)
            left_slot.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._left_stack = QStackedLayout()
            self._left_stack.setContentsMargins(0, 0, 0, 0)
            self._left_stack.setSpacing(0)
            left_slot.setLayout(self._left_stack)
            self._grip = _Grip()
            self.state_label = QLabel()
            self.state_label.setFixedWidth(14)
            self.state_label.setAlignment(Qt.AlignCenter)
            self.state_label.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._left_stack.addWidget(self._grip)
            self._left_stack.addWidget(self.state_label)
            self._left_stack.setCurrentWidget(self._grip)
            layout.addWidget(left_slot, 0, Qt.AlignVCenter)
            self.task_switch = _TaskSwitch(self.task_enabled)
            layout.addWidget(self.task_switch)
            layout.addStretch()
            self._progress_timer = QTimer(self)
            self._progress_timer.setInterval(50)
            self._progress_timer.timeout.connect(self._advance_progress)
        else:
            self.setFixedHeight(27)
            layout = QHBoxLayout(self)
            layout.setContentsMargins(4, 0, 4, 0)
            layout.setSpacing(0)
            if not self.task_enabled:
                font = name.font()
                font.setStrikeOut(True)
                name.setFont(font)
            layout.addWidget(name)
        self.setAccessibleName(f"第 {index + 1} 项，{label}，" + ("启用" if enabled else "停用"))
        self.setFocusPolicy(Qt.StrongFocus)

    def set_task_state(self, state: str, detail: str = "") -> None:
        state = str(state or "pending")
        if state not in ("pending", "running", "done", "failed", "stopped"):
            state = "pending"
        detail = str(detail or "")
        if self._state == state and self._state_detail == detail:
            return
        self._state = state
        self._state_detail = detail
        self.setProperty("taskState", state)
        if self.large:
            self._sync_state_indicator()
            if self._progress_timer is not None:
                if state == "running":
                    if not self._progress_timer.isActive():
                        self._progress_timer.start()
                else:
                    self._progress_timer.stop()
                    self._progress_phase = 0.0
        _repolish(self)
        if self.large:
            self.update()

    def _sync_state_indicator(self) -> None:
        label = self.state_label
        if label is None:
            return
        caption = {
            "pending": "待执行", "running": "执行中", "done": "已完成",
            "failed": "失败", "stopped": "已停止",
        }[self._state]
        clock = self._state_detail.split(" ", 1)[0]
        if self._state == "pending" and self._state_detail:
            caption = self._state_detail
        elif len(clock) == 5 and clock[2] == ":":
            caption = f"{clock} {caption.removeprefix('已')}"
        self.detail_label.setText(caption if self.task_enabled else "已停用")
        symbol = {
            "done": "harvest",
            "failed": "failed",
            "running": "running",
            "stopped": "stopped",
        }.get(self._state, "")
        if not symbol:
            label.clear()
            if hasattr(label, "_gp_symbol"):
                delattr(label, "_gp_symbol")
            if self._left_stack is not None and self._grip is not None:
                self._left_stack.setCurrentWidget(self._grip)
            return
        color = STATE_INK.get(self._state, "")
        if not self.task_enabled:
            color = TEXT_SECONDARY
        size = 13
        if symbol == "harvest":
            size = 14
            color = ""
        set_symbol(label, symbol, size, color)
        if self._left_stack is not None:
            self._left_stack.setCurrentWidget(label)

    def _advance_progress(self) -> None:
        self._progress_phase = (self._progress_phase + 0.025) % 1.0
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.large or self._state != "running":
            return
        theme = current_theme()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            track = QRectF(9.0, self.height() - 5.0, self.width() - 18.0, 2.5)
            if track.width() <= 4.0:
                return
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.line))
            painter.drawRoundedRect(track, 1.2, 1.2)
            span = max(18.0, track.width() * 0.28)
            travel = track.width() - span
            segment = QRectF(
                track.left() + travel * self._progress_phase,
                track.top(),
                span,
                track.height(),
            )
            painter.setBrush(QColor(theme.highlight))
            painter.drawRoundedRect(segment, 1.2, 1.2)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragging = False
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (
            self._press_pos is not None
            and not self._dragging
            and not self._over_switch(self._press_pos)
            and event.buttons() & Qt.LeftButton
            and (event.position().toPoint() - self._press_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            press_pos = self._press_pos
            self._press_pos = None
            self._dragging = True
            self._start_drag(press_pos)
            return
        super().mouseMoveEvent(event)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton:
            press_pos = self._press_pos
            dragged = self._dragging
            self._press_pos = None
            self._dragging = False
            if press_pos is not None and not dragged:
                moved = (event.position().toPoint() - press_pos).manhattanLength()
                if moved < QApplication.startDragDistance():
                    point = event.position().toPoint()
                    if self._over_switch(press_pos) and self._over_switch(point):
                        self.toggle_requested.emit(self.key)
                    elif self.name_label.geometry().contains(press_pos) and self.name_label.geometry().contains(point):
                        self.details_requested.emit(self.key)
            event.accept()

    def _over_switch(self, point):
        return self.task_switch is not None and self.task_switch.geometry().contains(point)

    def _start_drag(self, press_pos) -> None:
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(
            self.MODULE_DRAG_MIME,
            json.dumps(
                {"plan": self.plan_id, "key": self.key},
                ensure_ascii=False,
            ).encode("utf-8"),
        )
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        if press_pos is not None:
            drag.setHotSpot(press_pos)
        drag.exec(Qt.MoveAction)

    @classmethod
    def drag_payload(cls, mime) -> tuple[str, str]:
        if not mime.hasFormat(cls.MODULE_DRAG_MIME):
            return "", ""
        try:
            raw = json.loads(bytes(mime.data(cls.MODULE_DRAG_MIME)).decode("utf-8"))
        except (TypeError, ValueError):
            return "", ""
        return str(raw.get("plan") or ""), str(raw.get("key") or "")

    def _set_drag_over(self, active: bool) -> None:
        if bool(self.property("dragOver")) == bool(active):
            return
        self.setProperty("dragOver", bool(active))
        _repolish(self)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt API
        plan_id, key = self.drag_payload(event.mimeData())
        if plan_id == self.plan_id and key and key != self.key:
            event.acceptProposedAction()
            self._set_drag_over(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt API
        plan_id, key = self.drag_payload(event.mimeData())
        if plan_id == self.plan_id and key and key != self.key:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._set_drag_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._set_drag_over(False)
        plan_id, key = self.drag_payload(event.mimeData())
        if plan_id != self.plan_id or not key or key == self.key:
            event.ignore()
            return
        before = event.position().x() < self.width() / 2
        event.acceptProposedAction()
        self.reorder_requested.emit(key, self.key, before)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                signal = self.toggle_requested if event.key() == Qt.Key_Space else self.details_requested
                signal.emit(self.key)
            return
        super().keyPressEvent(event)


class ScheduleCard(QFrame):
    """One local one-stop plan rendered as a project card."""

    run_requested = Signal(object)
    stop_all_requested = Signal()
    edit_requested = Signal(object)
    toggle_requested = Signal(object)
    delete_requested = Signal(object)
    report_requested = Signal(object)
    module_add_requested = Signal(object, str)
    module_remove_requested = Signal(object, str)
    module_reorder_requested = Signal(object, str, str, bool)
    module_toggle_requested = Signal(object, str)
    selected = Signal(object)
    details_requested = Signal(str)

    def __init__(
        self,
        row: Plan,
        today_entry=None,
        running: bool = False,
        done_today: bool = False,
        parent=None,
        *,
        large: bool = False,
    ) -> None:
        super().__init__(parent)
        self.row = row
        self.large = bool(large)
        self._today_entry = today_entry or {}
        self._module_states: dict[str, tuple[str, str]] = {}
        self._running_keys: set[str] = set()
        self.module_chips: dict[str, ModuleChip] = {}
        self._labels = {key: label for key, label, _ in SCHEDULE_MODULES}
        self._descriptions = {key: desc for key, _, desc in SCHEDULE_MODULES}
        self.setObjectName("scheduleCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)
        self.setProperty("large", self.large)

        self._outcome = (today_entry or {}).get("outcome") or ("success" if done_today else "")
        self._running = bool(running)
        if self.large:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self._build_large()
        else:
            self.setMinimumHeight(128)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            self._build_compact()
        self._run_hint = "按顺序运行已启用的任务，跳过今日已盖章或由一次性计划接管的游戏。"
        self.run_button.clicked.connect(self._run_or_stop)
        self._sync_state()

    def _run_or_stop(self):
        if self._running:
            self.stop_all_requested.emit()
        else:
            self.run_requested.emit(self.row)

    def set_run_hint(self, hint: str) -> None:
        self._run_hint = hint
        description = "停止所有正在运行的任务并清空计划队列" if self._running else hint
        self.run_button.setAccessibleDescription(description)
        self.run_button.setToolTip(description if self._running else hint + "\n手动运行不受自动执行开关影响。")

    def _make_chip(self, index: int, key: str) -> ModuleChip:
        chip = ModuleChip(
            index,
            key,
            self._chip_label(key, self._labels),
            self._descriptions.get(key, ""),
            plan_id=self.row.id,
            enabled=key not in self.row.disabled_task_keys,
            large=self.large,
        )
        chip.reorder_requested.connect(
            lambda dragged, target, before: self.module_reorder_requested.emit(
                self.row, dragged, target, before
            )
        )
        chip.toggle_requested.connect(
            lambda key: self.module_toggle_requested.emit(self.row, key)
        )
        chip.details_requested.connect(self.details_requested)
        self.module_chips[key] = chip
        return chip

    def _build_compact(self) -> None:
        row = self.row
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 8, 12)
        layout.setSpacing(10)
        clock = QVBoxLayout()
        clock.setSpacing(6)
        clock.addStretch()
        time_label = QLabel(row.time_text)
        time_label.setObjectName("scheduleTime")
        time_label.setFixedWidth(108)
        clock.addWidget(time_label)
        state = QHBoxLayout()
        state.setSpacing(6)
        self.mark = QLabel()
        state.addWidget(self.mark)
        self.status_badge = QLabel()
        state.addWidget(self.status_badge)
        state.addStretch()
        clock.addLayout(state)
        clock.addStretch()
        layout.addLayout(clock)

        tasks = QVBoxLayout()
        tasks.setSpacing(3)
        tasks.addStretch()
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("planTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tasks.addWidget(self.title)
        keys = row.task_keys
        per_line = 3
        for start in range(0, len(keys), per_line):
            line = QHBoxLayout()
            line.setSpacing(3)
            for index, key in enumerate(keys[start:start + per_line], start):
                if index > start:
                    line.addWidget(ModuleLink())
                line.addWidget(self._make_chip(index, key))
            line.addStretch()
            tasks.addLayout(line)
        if not row.task_keys:
            tasks.addWidget(QLabel("暂无任务，可在更多菜单中添加。"))
        tasks.addStretch()
        layout.addLayout(tasks, 1)

        self.run_button = QPushButton()
        self.run_button.setObjectName("planRun")
        self.run_button.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.run_button)
        more = QPushButton("•••")
        more.setObjectName("planMore")
        more.setAccessibleName("更多计划操作")
        more.setToolTip("编辑、添加或移除任务、启停与删除计划")
        more.setMenu(self.create_menu(more))
        self.more_button = more
        layout.addWidget(more)

    def _build_large(self) -> None:
        row = self.row
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 7)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.time_button = QPushButton(row.time_text)
        self.time_button.setObjectName("scheduleTimeButton")
        self.time_button.setAutoDefault(False)
        self.time_button.setCursor(Qt.PointingHandCursor)
        self.time_button.setAccessibleName(f"编辑计划时间 {row.time_text}")
        self.time_button.setToolTip("点击编辑计划")
        self.time_button.clicked.connect(lambda: self.edit_requested.emit(self.row))
        top.addWidget(self.time_button, 0, Qt.AlignVCenter)

        rule = QFrame()
        rule.setObjectName("scheduleTimeRule")
        rule.setFixedSize(1, 38)
        top.addWidget(rule, 0, Qt.AlignVCenter)

        info = QVBoxLayout()
        info.setSpacing(2)
        info.addStretch()
        self.title = QLabel(row.name or "每日计划")
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("planTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        info.addWidget(self.title)
        state = QHBoxLayout()
        state.setSpacing(6)
        self.mark = QLabel()
        state.addWidget(self.mark)
        self.status_badge = QLabel()
        state.addWidget(self.status_badge)
        state.addStretch(1)
        info.addLayout(state)
        info.addStretch()
        top.addLayout(info, 1)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(7)
        self.auto_switch = AutoSwitch()
        self.auto_switch.setChecked(bool(row.enabled))
        self.auto_switch.clicked.connect(
            lambda _checked=False: self.toggle_requested.emit(self.row)
        )
        auto_row.addWidget(self.auto_switch)
        auto_label = QLabel("自动执行")
        auto_label.setObjectName("scheduleAutoLabel")
        auto_label.setToolTip("关闭后不再按时启动，仍可手动运行。")
        auto_row.addWidget(auto_label)
        top.addLayout(auto_row)

        self.run_button = QPushButton()
        self.run_button.setObjectName("planRunLarge")
        self.run_button.setCursor(Qt.PointingHandCursor)
        top.addWidget(self.run_button, 0, Qt.AlignVCenter)
        layout.addLayout(top, 1)

        divider = QFrame()
        divider.setObjectName("scheduleDivider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        body = QVBoxLayout()
        body.setSpacing(10)
        body.addStretch(1)
        if row.task_keys:
            self._add_large_sequence(body, row.task_keys)
        else:
            empty = QLabel("暂无任务，可在更多菜单中添加。")
            empty.setObjectName("scheduleMeta")
            body.addWidget(empty)
        body.addStretch(1)
        layout.addLayout(body, 3)
        layout.addWidget(_PlanRules(row), 1)

    def _add_large_sequence(self, body: QVBoxLayout, keys: list[str]) -> None:
        heading = QHBoxLayout()
        heading.setSpacing(10)
        heading.addWidget(_label("执行顺序", "scheduleGroupTitle"))
        self.selection_hint = _label(f"已启用 {len(self.row.active_task_keys)} / {len(keys)}", "scheduleGroupHint")
        self.selection_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        heading.addWidget(self.selection_hint, 1)
        if len(keys) > 1:
            heading.addWidget(_label("拖动调整顺序", "scheduleMeta"))
        body.addLayout(heading)
        columns = min(5, len(keys))
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(8)
        for slot in range(columns):
            grid.setColumnStretch(slot * 2, 1)
        for slot in range(columns - 1):
            grid.setColumnMinimumWidth(slot * 2 + 1, 18)
        for index, key in enumerate(keys):
            row_index, slot = divmod(index, columns)
            card_column = slot * 2
            chip = self._make_chip(index, key)
            chip.setMinimumWidth(0)
            grid.addWidget(chip, row_index, card_column)
            if slot + 1 < columns and index + 1 < len(keys):
                arrow = ModuleLink()
                arrow.setAlignment(Qt.AlignCenter)
                grid.addWidget(arrow, row_index, card_column + 1)
        body.addLayout(grid, 6)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.title.setText(self.title.fontMetrics().elidedText(
            self.row.name or "每日计划", Qt.ElideRight, self.title.width()
        ))

    def create_menu(self, parent=None) -> QMenu:
        row = self.row
        menu = QMenu(parent if parent is not None else self)
        menu.addAction("编辑计划", lambda: self.edit_requested.emit(self.row))
        if self._today_entry.get("report_path"):
            menu.addAction("每日报告", lambda: self.report_requested.emit(self.row))
        menu.addSeparator()
        switches = menu.addMenu("启停任务")
        for key in row.task_keys:
            action = switches.addAction(self._chip_label(key, self._labels))
            action.setCheckable(True)
            action.setChecked(key in row.active_task_keys)
            action.triggered.connect(lambda checked=False, key=key: self.module_toggle_requested.emit(self.row, key))
        add = menu.addMenu("添加任务")
        remove = menu.addMenu("移除任务")
        for key, label, description in SCHEDULE_MODULES:
            if key not in row.task_keys:
                action = add.addAction(self._chip_label(key, self._labels))
                action.setToolTip(description)
                action.triggered.connect(
                    lambda checked=False, key=key: self.module_add_requested.emit(self.row, key)
                )
        for key in row.task_keys:
            action = remove.addAction(self._chip_label(key, self._labels))
            action.triggered.connect(
                lambda checked=False, key=key: self.module_remove_requested.emit(self.row, key)
            )
        add.setEnabled(not add.isEmpty())
        remove.setEnabled(not remove.isEmpty())
        menu.addSeparator()
        menu.addAction("停用计划" if row.enabled else "启用计划", lambda: self.toggle_requested.emit(self.row))
        menu.addAction("删除计划", lambda: self.delete_requested.emit(self.row))
        return menu

    def set_module_states(self, states, running_keys=()) -> None:
        """Refresh chip indicators by task key without rebuilding the card."""
        self._module_states = dict(states or {})
        self._running_keys = set(running_keys or ())
        self._apply_module_states()

    def _apply_module_states(self) -> None:
        if not self.large:
            return
        disabled = set(self.row.disabled_task_keys or ())
        for key, chip in self.module_chips.items():
            if key in disabled:
                chip.set_task_state("pending", "")
                continue
            state, detail = self._module_states.get(key, ("pending", ""))
            state = str(state or "pending")
            detail = str(detail or "")
            if key in self._running_keys:
                state = "running"
                detail = "正在执行"
            elif state == "running":
                state = "pending"
                detail = ""
            chip.set_task_state(state, detail)

    def _sync_state(self) -> None:
        if self._running:
            kind, text = "running", "正在执行"
        elif not self.row.enabled or not self.row.active_task_keys:
            kind, text = "stopped", "已停用" if not self.row.enabled else "无启用任务"
        else:
            kind, text = {
                "success": ("done", "今日完成"),
                "failed": ("failed", "运行失败"),
                "stopped": ("stopped", "今日已停"),
            }.get(self._outcome, ("pending", "待执行"))
        set_symbol(self.mark, kind)
        self.status_badge.setText(text)
        set_themed_style(self.status_badge, f"color: {STATE_INK[kind]}; font-size: 13px;")
        ink = STATE_INK["failed"] if self._running else ACCENT_HOVER
        set_symbol(self.run_button, "stopped" if self._running else "play",
                   color="#FFFFFF" if self.large else ink)
        self.run_button.setText("全部停止" if self._running else "重新运行" if kind == "failed" else "立即运行")
        self.run_button.setProperty("stopAll", self._running)
        self.set_run_hint(self._run_hint)
        _repolish(self.run_button)
        self.setProperty("running", self._running)
        _repolish(self)

    def set_running(self, running: bool) -> None:
        if self._running != running:
            self._running = running
            self._sync_state()
            if self.large:
                self._apply_module_states()

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        _repolish(self)

    @staticmethod
    def _chip_label(key: str, module_labels: dict[str, str] | None = None) -> str:
        """计划卡片上的任务只显示游戏名，完整模块名放在提示里。"""
        try:
            game_label = GAME_LABELS.get(get_spec(key).game)
        except KeyError:
            game_label = ""
        if game_label:
            return game_label
        if module_labels:
            return module_labels.get(key, schedule_plan_name([key]) or key)
        return schedule_plan_name([key]) or key

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.row)


class OneOffDialog(QDialog):
    """Create or edit a one-off plan that runs one game's daily task on a date."""

    def __init__(self, parent=None, one_off: OneOffPlan | None = None, existing=()) -> None:
        super().__init__(parent)
        self.one_off = one_off
        self._existing = list(existing or ())
        self._result = {"game": "", "date": "", "time": "", "wait_previous": False}
        editing = one_off is not None
        layout = _editor(self, "编辑一次性计划" if editing else "新建一次性计划",
                         "仅执行一次，当天的每日计划会跳过这款游戏。", 620)
        body = _panel(layout)
        body.addWidget(_label("选择游戏", "planTitle"))
        choices = {}
        for key, _, tip in SCHEDULE_MODULES:
            try:
                game = get_spec(key).game
            except KeyError:
                continue
            if game in GAME_DAILY_MODULES:
                choices[game] = (game, GAME_LABELS.get(game, game), tip)
        self.game_buttons = _choices(body, choices.values(), exclusive=True)

        today = QDate.currentDate()
        default = QDateTime.currentDateTime().addSecs(15 * 60)
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setMinimumDate(today)
        self.date_edit.setDate(default.date())
        self.time_edit = QTimeEdit(default.time())
        self.time_edit.setDisplayFormat("HH:mm")
        date_row = QWidget()
        controls = QHBoxLayout(date_row)
        controls.setContentsMargins(0, 0, 0, 0)
        self.date_edit.setMinimumHeight(36)
        controls.addWidget(self.date_edit, 1)
        self.date_buttons = {}
        for offset, title in enumerate(("今天", "明天")):
            button = QPushButton(title)
            button.setObjectName("dateChoice")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setMinimumHeight(36)
            button.clicked.connect(lambda _, n=offset: self._choose_date(n))
            controls.addWidget(button)
            self.date_buttons[offset] = button
        body.addSpacing(5)
        _fields(body, ("执行日期", date_row, 3), ("执行时间", self.time_edit, 1))
        body.addSpacing(6)
        self.wait_check = QCheckBox("有任务运行时排队等待")
        body.addWidget(self.wait_check)
        self.wait_hint = _label("", "paperHint")
        body.addWidget(self.wait_hint)
        self.summary, self.save_button = _footer(self, layout, "保存修改" if editing else "创建计划")

        if editing:
            old_date = QDate.fromString(one_off.date_text, "yyyy-MM-dd")
            if old_date.isValid():
                self.date_edit.setMinimumDate(min(old_date, today))
                self.date_edit.setDate(old_date)
            old_time = QTime.fromString(one_off.time_text, "HH:mm")
            if old_time.isValid():
                self.time_edit.setTime(old_time)
            self.wait_check.setChecked(bool(one_off.wait_previous))
        game = one_off.game if editing else next(iter(self.game_buttons), None)
        if game in self.game_buttons:
            self.game_buttons[game].setChecked(True)
        for button in self.game_buttons.values():
            button.clicked.connect(self._sync_editor)
        self.wait_check.toggled.connect(self._sync_editor)
        self.date_edit.dateChanged.connect(self._sync_editor)
        self.time_edit.timeChanged.connect(self._sync_editor)
        self._sync_editor()

    def _choose_date(self, offset):
        self.date_edit.setDate(QDate.currentDate().addDays(offset))
        self._sync_editor()

    def _game(self):
        return next((key for key, button in self.game_buttons.items() if button.isChecked()), "")

    def _sync_editor(self):
        date = self.date_edit.date()
        for offset, button in self.date_buttons.items():
            button.setChecked(date == QDate.currentDate().addDays(offset))
        game = self._game()
        when = QDateTime(date, self.time_edit.time())
        future = when.toSecsSinceEpoch() // 60 > QDateTime.currentSecsSinceEpoch() // 60
        self.save_button.setEnabled(bool(game) and future)
        if not future:
            self.summary.setText("时间已过，请选择未来的时间。")
            self.wait_hint.setText("历史安排可查看，改期后才能保存。")
            return
        self.wait_hint.setText("到点时若有任务运行，等它结束后再执行。" if self.wait_check.isChecked()
                               else "到点时若有任务运行，将跳过本次计划。")
        when = date.toString("M 月 d 日") + " " + self.time_edit.text()
        self.summary.setText(f"{when}  ·  {GAME_LABELS.get(game, game)}每日" if game else "请选择游戏")

    def accept(self) -> None:  # noqa: N802 - Qt API
        game = self._game()
        date_text = self.date_edit.date().toString("yyyy-MM-dd")
        time_text = self.time_edit.time().toString("HH:mm")
        try:
            scheduled = datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M")
        except ValueError:
            QMessageBox.warning(self, "一次性计划", "日期或时间格式有误，请重新选择。")
            return
        if scheduled <= datetime.now():
            QMessageBox.warning(self, "一次性计划", "执行时间已经过去，请选择之后的时间。")
            return
        label = GAME_LABELS.get(game, game)
        for other in self._existing:
            if self.one_off is not None and other.id == self.one_off.id:
                continue
            if other.game == game and other.date_text == date_text:
                QMessageBox.warning(
                    self,
                    "一次性计划",
                    f"{date_text} 已有一份{label}一次性计划，请先修改或删除原有计划。",
                )
                return
        self._result = {
            "game": game,
            "date": date_text,
            "time": time_text,
            "wait_previous": self.wait_check.isChecked(),
        }
        super().accept()

    def values(self) -> dict:
        return dict(self._result)
