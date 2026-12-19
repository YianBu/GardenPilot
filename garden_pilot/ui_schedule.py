"""计划任务编辑对话框与计划卡片组件。"""

from __future__ import annotations

import json
import time

from PySide6.QtCore import QMimeData, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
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
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from .plans import Plan, normalize_plan_keys, split_plan_lanes, task_lane
from .ui_icons import IconBadge, spec_icon
from .ui_theme import (
    ACCENT,
    NEUTRAL,
    RUNNING,
    SUCCESS,
    badge_style,
    outcome_colors,
)
from .scheduler import WEEKDAY_NAMES
from .tasks import (
    SCHEDULE_MODULES,
    get_spec,
    group_task_keys,
    schedule_modules_for,
    schedule_plan_name,
)
from .ui_common import repolish as _repolish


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
            "设置一个启动时间，再把任务卡片放进下面两行；客户端行与云游戏行同时开始，"
            "各自按行内卡片顺序执行。"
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
        self._normalizing_sequence = False
        self.client_list = QListWidget()
        self.cloud_list = QListWidget()
        self.lane_lists: dict[str, QListWidget] = {
            "client": self.client_list,
            "cloud": self.cloud_list,
        }
        self._active_sequence_list = self.client_list
        lane_grid = QGridLayout()
        lane_grid.setContentsMargins(0, 0, 0, 0)
        lane_grid.setHorizontalSpacing(10)
        lane_grid.setVerticalSpacing(6)
        lane_grid.setColumnStretch(1, 1)
        lane_defs = (
            (0, "客户端行", "鸣潮 / 异环", self.client_list),
            (1, "云游戏行", "二重螺旋", self.cloud_list),
        )
        for grid_row, title_text, sub_text, widget in lane_defs:
            tag_box = QWidget()
            tag_layout = QVBoxLayout(tag_box)
            tag_layout.setContentsMargins(0, 2, 0, 2)
            tag_layout.setSpacing(1)
            lane_title = QLabel(title_text)
            lane_title.setObjectName("scheduleMeta")
            lane_hint = QLabel(sub_text)
            lane_hint.setObjectName("hint")
            tag_layout.addWidget(lane_title)
            tag_layout.addWidget(lane_hint)
            tag_layout.addStretch(1)
            widget.setMinimumHeight(62)
            widget.setMaximumHeight(96)
            widget.setSelectionMode(QAbstractItemView.SingleSelection)
            widget.setDragDropMode(QAbstractItemView.InternalMove)
            widget.currentItemChanged.connect(
                lambda current, _previous, target=widget: self._set_active_sequence_list(
                    target
                )
                if current is not None
                else None
            )
            widget.itemClicked.connect(
                lambda _item, target=widget: self._set_active_sequence_list(target)
            )
            for signal in (
                widget.model().rowsMoved,
                widget.model().rowsInserted,
                widget.model().rowsRemoved,
            ):
                signal.connect(
                    lambda *_args, target=widget: self._schedule_sequence_normalize(
                        target
                    )
                )
            lane_grid.addWidget(tag_box, grid_row, 0, Qt.AlignTop)
            lane_grid.addWidget(widget, grid_row, 1)
        sequence_layout.addLayout(lane_grid)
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
            "添加任务时会按游戏自动放入对应行；每行从上到下执行，同一游戏的卡片自动相邻。"
            "客户端行与云游戏行同时开始，只有一行有任务时只运行该行。"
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
            for key in plan.client_task_keys:
                self._add_module(key)
            for key in plan.cloud_task_keys:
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
        widget = self._list_for_key(module_key)
        for index in range(widget.count()):
            if str(widget.item(index).data(Qt.UserRole)) == module_key:
                widget.setCurrentRow(index)
                self._set_active_sequence_list(widget)
                return
        label = self._module_labels.get(module_key, module_key)
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, module_key)
        widget.insertItem(self._insert_row_for_game(widget, module_key), item)
        self._set_active_sequence_list(widget)
        self._normalize_sequence(widget)
        self._select_key(module_key)

    def _set_active_sequence_list(self, widget) -> None:
        if widget in (self.client_list, self.cloud_list):
            self._active_sequence_list = widget

    def _list_for_lane(self, lane: str) -> QListWidget:
        return self.cloud_list if lane == "cloud" else self.client_list

    def _list_for_key(self, module_key: str) -> QListWidget:
        return self._list_for_lane(task_lane(module_key))

    def _list_keys(self, widget: QListWidget) -> list[str]:
        return [
            str(widget.item(index).data(Qt.UserRole))
            for index in range(widget.count())
        ]

    def _all_sequence_keys(self) -> list[str]:
        return normalize_plan_keys(
            [*self._list_keys(self.client_list), *self._list_keys(self.cloud_list)]
        )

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
        target = widget or self.client_list
        keys = self._list_keys(target)
        ordered = group_task_keys(keys)
        if ordered == keys:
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
                item = QListWidgetItem(labels.get(key, self._module_labels.get(key, key)))
                item.setData(Qt.UserRole, key)
                target.addItem(item)
        finally:
            target.blockSignals(False)
            self._normalizing_sequence = False
        self._select_key(selected)

    def _schedule_sequence_normalize(self, widget: QListWidget | None = None) -> None:
        if self._normalizing_sequence:
            return
        target = widget or self.client_list
        QTimer.singleShot(0, lambda: self._normalize_sequence(target))

    def _select_key(self, key: str) -> None:
        if not key:
            return
        for widget in (self.client_list, self.cloud_list):
            for index in range(widget.count()):
                if str(widget.item(index).data(Qt.UserRole)) == key:
                    widget.setCurrentRow(index)
                    self._set_active_sequence_list(widget)
                    return

    def _move_module(self, delta: int) -> None:
        widget = self._active_sequence_list
        row = widget.currentRow()
        target = row + delta
        if row < 0 or target < 0 or target >= widget.count():
            return
        item = widget.item(row)
        other = widget.item(target)
        if self._module_game(str(item.data(Qt.UserRole))) != self._module_game(
            str(other.data(Qt.UserRole))
        ):
            return
        item = widget.takeItem(row)
        widget.insertItem(target, item)
        moved = str(item.data(Qt.UserRole))
        self._normalize_sequence(widget)
        self._select_key(moved)

    def _remove_module(self) -> None:
        widget = self._active_sequence_list
        row = widget.currentRow()
        if row >= 0:
            widget.takeItem(row)

    def accept(self) -> None:  # noqa: N802 - Qt API
        for widget in (self.client_list, self.cloud_list):
            self._normalize_sequence(widget)
        if not self._all_sequence_keys():
            QMessageBox.warning(self, "计划任务", "请至少添加一个模块。")
            return
        repeat = "每周" if self.trigger_combo.currentIndex() == 1 else "每天"
        allowed = {key for key, _label, _desc in schedule_modules_for(repeat)}
        invalid: list[str] = []
        for widget in (self.client_list, self.cloud_list):
            for index in range(widget.count()):
                item = widget.item(index)
                if item.data(Qt.UserRole) not in allowed:
                    invalid.append(item.text())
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
        def lane_values(widget: QListWidget) -> tuple[list[str], list[str]]:
            keys: list[str] = []
            labels: list[str] = []
            for index in range(widget.count()):
                item = widget.item(index)
                key = str(item.data(Qt.UserRole) or "")
                if key:
                    keys.append(key)
                    labels.append(item.text())
            return keys, labels

        client_keys, client_labels = lane_values(self.client_list)
        cloud_keys, cloud_labels = lane_values(self.cloud_list)
        tasks = normalize_plan_keys([*client_keys, *cloud_keys])
        lane_texts: list[str] = []
        if client_labels:
            lane_texts.append("客户端：" + " → ".join(client_labels))
        if cloud_labels:
            lane_texts.append("云游戏：" + " → ".join(cloud_labels))
        label = " ｜ ".join(lane_texts) if lane_texts else "未选择模块"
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
            "client_tasks": client_keys,
            "cloud_tasks": cloud_keys,
            "timeout_hours": self.timeout_spin.value(),
            "exit_after": self.exit_check.isChecked(),
            "wait_previous": self.wait_check.isChecked(),
        }


class ModuleLink(QWidget):
    """A short line that links cards belonging to the same game."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(ACCENT)
        self.setFixedWidth(18)
        self.setFixedHeight(42)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(self._color)
        pen.setWidth(2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        middle = self.height() // 2
        painter.drawLine(0, middle, self.width() - 1, middle)
        painter.end()


class ModuleChip(QFrame):
    """A small task card attached to one start time."""

    MODULE_DRAG_MIME = "application/x-gardenpilot-module"

    remove_requested = Signal(str)
    reorder_requested = Signal(str, str, bool)
    toggle_requested = Signal(str)

    def __init__(
        self,
        index: int,
        key: str,
        label: str,
        description: str = "",
        plan_id: str = "",
        enabled: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.key = key
        self.plan_id = plan_id
        self.task_enabled = bool(enabled)
        self.setObjectName("moduleCard")
        self.setFixedHeight(42)
        self.setCursor(Qt.OpenHandCursor)
        self.setAcceptDrops(True)
        self.setProperty("dragOver", False)
        self.setProperty("taskEnabled", self.task_enabled)
        self._press_pos = None
        self._dragging = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 7, 4)
        layout.setSpacing(8)
        number = QLabel(f"{index + 1:02d}")
        number.setObjectName("moduleIndex")
        number.setProperty("taskEnabled", self.task_enabled)
        badge = IconBadge(spec_icon(key), 22)
        badge.setEnabled(self.task_enabled)
        name = QLabel(label)
        name.setObjectName("moduleName")
        name.setProperty("taskEnabled", self.task_enabled)
        layout.addWidget(number)
        layout.addWidget(badge)
        layout.addWidget(name, 1)
        self.state_label = QLabel("已停用")
        self.state_label.setObjectName("moduleState")
        self.state_label.setVisible(not self.task_enabled)
        layout.addWidget(self.state_label)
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
        self.setToolTip(
            (description + "\n" if description else "")
            + ("当前已停用；点击启用；" if not self.task_enabled else "点击启用或停用；")
            + "拖动可调整执行顺序"
        )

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
                if moved <= QApplication.startDragDistance():
                    self.toggle_requested.emit(self.key)
            event.accept()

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
    module_reorder_requested = Signal(object, str, str, bool)
    module_toggle_requested = Signal(object, str)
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

        cloud_keys, client_keys = split_plan_lanes(row.task_keys)
        tooltip_lines = [row.name]
        if client_keys:
            tooltip_lines.append("客户端行：" + schedule_plan_name(client_keys))
        if cloud_keys:
            tooltip_lines.append("云游戏行：" + schedule_plan_name(cloud_keys))
        self.setToolTip("\n".join(tooltip_lines))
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

        self.status_badge = QLabel()
        self.status_badge.setObjectName("badge")
        header.addWidget(self.status_badge)

        if today_entry:
            outcome = str(today_entry.get("outcome") or "")
            labels = {
                "success": "今日成功",
                "failed": "今日失败",
                "stopped": "今日已停止",
            }
            today = QLabel(labels.get(outcome, "今日已运行"))
            today.setStyleSheet(badge_style(outcome_colors(outcome), padding="1px 8px"))
            header.addWidget(today)
        elif done_today:
            done = QLabel("今日已完成")
            done.setStyleSheet(badge_style(SUCCESS, padding="1px 8px"))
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

        tasks_box = QVBoxLayout()
        tasks_box.setSpacing(4)
        module_labels = {key: label for key, label, _desc in SCHEDULE_MODULES}
        module_descriptions = {key: desc for key, _label, desc in SCHEDULE_MODULES}

        def add_lane_row(lane_key: str, title_text: str, keys: list[str]) -> None:
            lane_row = QHBoxLayout()
            lane_row.setSpacing(0)
            tag = QLabel(title_text)
            tag.setObjectName("badge")
            tag.setAlignment(Qt.AlignCenter)
            tag.setFixedWidth(58)
            lane_row.addWidget(tag)
            lane_row.addSpacing(8)
            previous_key = ""
            for index, key in enumerate(keys):
                if previous_key:
                    try:
                        same_game = get_spec(previous_key).game == get_spec(key).game
                    except KeyError:
                        same_game = False
                    if same_game:
                        lane_row.addWidget(ModuleLink())
                    else:
                        lane_row.addSpacing(8)
                chip = ModuleChip(
                    index,
                    key,
                    module_labels.get(key, schedule_plan_name([key]) or key),
                    module_descriptions.get(key, ""),
                    plan_id=self.row.id,
                    enabled=key not in set(self.row.disabled_task_keys or []),
                )
                chip.remove_requested.connect(
                    lambda module_key, plan=self.row: self.module_remove_requested.emit(
                        plan, module_key
                    )
                )
                chip.reorder_requested.connect(
                    lambda dragged, target, before, plan=self.row: (
                        self.module_reorder_requested.emit(
                            plan, dragged, target, before
                        )
                    )
                )
                chip.toggle_requested.connect(
                    lambda key, plan=self.row: self.module_toggle_requested.emit(
                        plan, key
                    )
                )
                lane_row.addWidget(chip)
                previous_key = key
            if not keys:
                empty = QLabel("未安排任务")
                empty.setObjectName("hint")
                lane_row.addWidget(empty)
            add_module = QPushButton("+ 添加")
            add_module.setObjectName("ghost")
            add_module.setFixedHeight(32)
            add_module.setStyleSheet(
                "QPushButton { padding: 2px 10px; font-size: 12px; }"
            )
            add_module.clicked.connect(
                lambda _checked=False, anchor=add_module, lane=lane_key: self._show_add_menu(
                    anchor, lane
                )
            )
            lane_row.addWidget(add_module)
            lane_row.addStretch(1)
            tasks_box.addLayout(lane_row)

        add_lane_row("client", "客户端", client_keys)
        add_lane_row("cloud", "云游戏", cloud_keys)
        layout.addLayout(tasks_box)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        active_cloud, active_client = split_plan_lanes(row.active_task_keys)
        if active_cloud and active_client:
            order_text = "两行同时开始，行内按卡片顺序执行"
        else:
            order_text = "按卡片顺序执行"
        order_hint = QLabel(order_text)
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
            report_text = "每日报告" if self.row.repeat == "每天" else "查看报告"
            report = QPushButton(report_text)
            report.setObjectName("ghost")
            report.setFixedHeight(26)
            report.setStyleSheet("QPushButton { padding: 2px 10px; font-size: 12px; }")
            if self.row.repeat == "每天":
                report.setToolTip("按游戏查看今天最后一次领取完成后的截图")
            report.clicked.connect(lambda: self.report_requested.emit(self.row))
            footer.addWidget(report)
        edit = QPushButton("编辑")
        edit.setObjectName("ghost")
        edit.setFixedHeight(26)
        edit.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        edit.clicked.connect(lambda: self.edit_requested.emit(self.row))
        footer.addWidget(edit)
        self.run_button = QPushButton("立即运行")
        self.run_button.setObjectName("runSmall")
        self.run_button.setFixedHeight(26)
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self.row))
        footer.addWidget(self.run_button)
        delete = QPushButton("删除")
        delete.setObjectName("danger")
        delete.setFixedHeight(26)
        delete.setStyleSheet("QPushButton { padding: 2px 12px; font-size: 12px; }")
        delete.clicked.connect(lambda: self.delete_requested.emit(self.row))
        footer.addWidget(delete)
        layout.addLayout(footer)

        self._running = bool(running)
        self._refresh_status_badge()
        self.run_button.setText("运行中…" if running else "立即运行")
        self.run_button.setEnabled(not running)
        self.run_button.setProperty("running", bool(running))
        self.setProperty("running", bool(running))

    def _refresh_status_badge(self) -> None:
        if self._running:
            text, colors = "运行中", RUNNING
        elif not self.row.enabled:
            text, colors = "已停用", NEUTRAL
        else:
            text, colors = "已启用", SUCCESS
        self.status_badge.setText(text)
        self.status_badge.setStyleSheet(
            badge_style(colors, padding="1px 8px")
            + (" font-weight: 700;" if self._running else "")
        )

    def set_running(self, running: bool) -> None:
        running = bool(running)
        if bool(getattr(self, "_running", False)) == running:
            return
        self._running = running
        self._refresh_status_badge()
        self.run_button.setText("运行中…" if running else "立即运行")
        self.run_button.setEnabled(not running)
        self.run_button.setProperty("running", running)
        _repolish(self.run_button)
        self.setProperty("running", running)
        _repolish(self)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", bool(selected))
        style = self.style()
        style.unpolish(self)
        style.polish(self)
        self.update()

    def _show_add_menu(self, anchor: QPushButton, lane: str | None = None) -> None:
        menu = QMenu(self)
        existing = set(self.row.task_keys)
        options = [
            (key, label, description)
            for key, label, description in schedule_modules_for(self.row.repeat)
            if key not in existing and (lane is None or task_lane(key) == lane)
        ]
        if not options:
            action = menu.addAction(
                "该行已添加全部任务" if lane is not None else "已添加全部任务"
            )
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
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self.selected.emit(self.row)
