"""计划任务编辑对话框与计划卡片组件。"""

from __future__ import annotations

import json
from datetime import datetime

from PySide6.QtCore import QDate, QMimeData, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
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
    split_plan_lanes,
    task_lane,
)
from .ui_art import STATE_INK, set_symbol
from .ui_theme import ACCENT_HOVER, TEXT_SECONDARY, set_themed_style
from .tasks import (
    SCHEDULE_MODULES,
    get_spec,
    group_task_keys,
    schedule_plan_name,
)
from .ui_common import repolish as _repolish


class ScheduleDialog(QDialog):
    """Create or edit one local one-stop plan."""

    def __init__(self, parent=None, plan=None) -> None:
        super().__init__(parent)
        self.plan = plan
        window_title = "编辑启动时间" if plan is not None else "新建计划"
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
        for key, label, description in SCHEDULE_MODULES:
            self.module_combo.addItem(label, key)
            self.module_combo.setItemData(
                self.module_combo.count() - 1, description, Qt.ToolTipRole
            )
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
        timeout_row.addWidget(QLabel("小时（0 = 无限制）"))
        timeout_row.addStretch(1)
        form.addWidget(QLabel("超时时间"), row, 0)
        form.addLayout(timeout_row, row, 1)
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

        if plan is not None:
            self.name_edit.setText(plan.name)
            self._set_time(self.time_edit, plan.time_text)
            for key in plan.client_task_keys:
                self._add_module(key)
            for key in plan.cloud_task_keys:
                self._add_module(key)
            self.timeout_spin.setValue(int(plan.timeout_hours))
            self.exit_check.setChecked(bool(plan.exit_after))
            self.wait_check.setChecked(bool(plan.wait_previous))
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
        label = (
            self._module_labels.get(module_key)
            or schedule_plan_name([module_key])
            or module_key
        )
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
        super().accept()

    @staticmethod
    def _set_time(editor: QTimeEdit, text: str) -> None:
        value = QTime.fromString(str(text or ""), "HH:mm")
        if value.isValid():
            editor.setTime(value)

    def values(self) -> dict:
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
        name_time = time_text.replace(":", "")
        name = self.name_edit.text().strip() or f"{label} {name_time}"
        return {
            "id": self.plan.id if self.plan is not None else "",
            "name": name,
            "time": time_text,
            "tasks": tasks,
            "client_tasks": client_keys,
            "cloud_tasks": cloud_keys,
            "timeout_hours": self.timeout_spin.value(),
            "exit_after": self.exit_check.isChecked(),
            "wait_previous": self.wait_check.isChecked(),
        }


class ModuleLink(QLabel):
    """Arrow indicating serial execution within a lane."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        set_symbol(self, "arrow", 15, "#849281")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)


class ModuleChip(QFrame):
    """A small task card attached to one start time."""

    MODULE_DRAG_MIME = "application/x-gardenpilot-module"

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
        self.setFixedHeight(27)
        self.setCursor(Qt.OpenHandCursor)
        self.setAcceptDrops(True)
        self.setProperty("dragOver", False)
        self.setProperty("taskEnabled", self.task_enabled)
        self._press_pos = None
        self._dragging = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        name = QLabel(label)
        name.setObjectName("moduleName")
        name.setProperty("taskEnabled", self.task_enabled)
        if not self.task_enabled:
            font = name.font()
            font.setStrikeOut(True)
            name.setFont(font)
        layout.addWidget(name)
        self.setAccessibleName(f"第 {index + 1} 项，{label}，" + ("启用" if enabled else "停用"))
        self.setFocusPolicy(Qt.StrongFocus)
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

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.toggle_requested.emit(self.key)
            return
        super().keyPressEvent(event)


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

        self._outcome = (today_entry or {}).get("outcome") or ("success" if done_today else "")
        self._running = bool(running)
        self.setMinimumHeight(128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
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

        cloud, client = split_plan_lanes(row.task_keys)
        details = [row.name, f"下次运行 {row.next_run_text()}" if row.enabled else "计划已停用"]
        if row.wait_previous:
            details.append("等待上一项完成。")
        if row.timeout_hours:
            details.append(f"超时限制为 {row.timeout_hours} 小时。")
        tasks = QVBoxLayout()
        tasks.setSpacing(3)
        tasks.addStretch()
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("planTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        tasks.addWidget(self.title)
        labels = {key: label for key, label, _ in SCHEDULE_MODULES}
        descriptions = {key: desc for key, _, desc in SCHEDULE_MODULES}
        for lane, caption, keys in (("client", "客户端", client), ("cloud", "云游戏", cloud)):
            if not keys:
                continue
            details.append(caption + "：" + schedule_plan_name(keys))
            # Reserve space for the clock and actions even at the minimum window width.
            per_line = 2 if len(keys) > 3 else 3
            for start in range(0, len(keys), per_line):
                line = QHBoxLayout()
                line.setSpacing(3)
                if start == 0:
                    symbol = QLabel()
                    set_symbol(symbol, lane, 16, TEXT_SECONDARY)
                    line.addWidget(symbol)
                    tag = QLabel(caption)
                    tag.setObjectName("laneTag")
                    tag.setFixedWidth(47)
                    line.addWidget(tag)
                else:
                    line.addSpacing(48)
                for index, key in enumerate(keys[start:start + per_line], start):
                    if index:
                        line.addWidget(ModuleLink())
                    chip = ModuleChip(
                        index, key, self._chip_label(key, labels), descriptions.get(key, ""),
                        plan_id=row.id, enabled=key not in row.disabled_task_keys,
                    )
                    chip.reorder_requested.connect(
                        lambda dragged, target, before: self.module_reorder_requested.emit(
                            self.row, dragged, target, before
                        )
                    )
                    chip.toggle_requested.connect(
                        lambda key: self.module_toggle_requested.emit(self.row, key)
                    )
                    line.addWidget(chip)
                line.addStretch()
                tasks.addLayout(line)
        if not row.task_keys:
            tasks.addWidget(QLabel("暂无任务，可在更多菜单中添加。"))
        tasks.addStretch()
        layout.addLayout(tasks, 1)
        self.setToolTip("\n".join(details))
        self.title.setToolTip(self.toolTip())

        self.run_button = QPushButton()
        self.run_button.setObjectName("planRun")
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self.row))
        layout.addWidget(self.run_button)
        more = QPushButton("•••")
        more.setObjectName("planMore")
        more.setAccessibleName("更多计划操作")
        more.setToolTip("编辑、添加或移除任务、启停与删除计划")
        menu = QMenu(more)
        menu.addAction("编辑计划", lambda: self.edit_requested.emit(self.row))
        if today_entry and today_entry.get("report_path"):
            menu.addAction("每日报告", lambda: self.report_requested.emit(self.row))
        menu.addSeparator()
        add = menu.addMenu("添加任务")
        remove = menu.addMenu("移除任务")
        for key, label, description in SCHEDULE_MODULES:
            if key not in row.task_keys:
                action = add.addAction(self._chip_label(key, labels))
                action.setToolTip(description)
                action.triggered.connect(
                    lambda checked=False, key=key: self.module_add_requested.emit(self.row, key)
                )
        for key in row.task_keys:
            action = remove.addAction(self._chip_label(key, labels))
            action.triggered.connect(
                lambda checked=False, key=key: self.module_remove_requested.emit(self.row, key)
            )
        add.setEnabled(not add.isEmpty())
        remove.setEnabled(not remove.isEmpty())
        menu.addSeparator()
        menu.addAction("停用计划" if row.enabled else "启用计划", lambda: self.toggle_requested.emit(self.row))
        menu.addAction("删除计划", lambda: self.delete_requested.emit(self.row))
        more.setMenu(menu)
        layout.addWidget(more)
        self._sync_state()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.title.setText(self.title.fontMetrics().elidedText(
            self.row.name or "每日计划", Qt.ElideRight, self.title.width()
        ))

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
        set_symbol(self.run_button, "play", color=ACCENT_HOVER)
        self.run_button.setText("重新运行" if kind == "failed" else "立即运行")
        policy = self.run_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.run_button.setSizePolicy(policy)
        self.run_button.setVisible(not self._running)
        self.run_button.setEnabled(not self._running)
        self.setProperty("running", self._running)
        _repolish(self)

    def set_running(self, running: bool) -> None:
        if self._running != running:
            self._running = running
            self._sync_state()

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
        self.setWindowTitle("编辑一次性计划" if editing else "新建一次性计划")
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)

        title = QLabel("编辑一次性计划" if editing else "新建一次性计划")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel(
            "为某个游戏单独指定执行日期和时间。当天该游戏以一次性计划为主，"
            "主计划运行时会跳过它，直接执行下一个游戏。"
        )
        subtitle.setObjectName("hint")
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        form = QGridLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(12)
        form.setColumnStretch(1, 1)

        self.game_combo = QComboBox()
        for module_key, _label, description in SCHEDULE_MODULES:
            try:
                game = get_spec(module_key).game
            except KeyError:
                continue
            if game not in GAME_DAILY_MODULES:
                continue
            self.game_combo.addItem(GAME_LABELS.get(game, game), game)
            self.game_combo.setItemData(
                self.game_combo.count() - 1,
                description or f"执行{GAME_LABELS.get(game, game)}每日任务。",
                Qt.ToolTipRole,
            )
        form.addWidget(QLabel("游戏"), 0, 0)
        form.addWidget(self.game_combo, 0, 1)

        today = QDate.currentDate()
        minimum = today
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        self.date_edit.setMinimumDate(minimum)
        self.date_edit.setDate(today)
        form.addWidget(QLabel("执行日期"), 1, 0)
        form.addWidget(self.date_edit, 1, 1)

        self.time_edit = QTimeEdit(QTime(12, 0))
        self.time_edit.setDisplayFormat("HH:mm")
        form.addWidget(QLabel("执行时间"), 2, 0)
        form.addWidget(self.time_edit, 2, 1)

        self.wait_check = QCheckBox("等待上一项 GardenPilot 任务完成后再执行")
        self.wait_check.setToolTip(
            "到点时若另一个 GardenPilot 任务仍在运行，会等它结束后再执行本一次性计划；"
            "不勾选则本次跳过。"
        )
        form.addWidget(QLabel("排队执行"), 3, 0)
        form.addWidget(self.wait_check, 3, 1)
        layout.addLayout(form)

        if editing:
            index = self.game_combo.findData(one_off.game)
            if index >= 0:
                self.game_combo.setCurrentIndex(index)
            old_date = QDate.fromString(one_off.date_text, "yyyy-MM-dd")
            if old_date.isValid():
                self.date_edit.setMinimumDate(old_date if old_date < minimum else minimum)
                self.date_edit.setDate(old_date)
            old_time = QTime.fromString(one_off.time_text, "HH:mm")
            if old_time.isValid():
                self.time_edit.setTime(old_time)
            self.wait_check.setChecked(bool(one_off.wait_previous))

        hint = QLabel("到点后由 GardenPilot 在后台按当前每日配置执行该游戏，完成后写入今日收获。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setMinimumHeight(38)
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存" if editing else "创建")
        save.setObjectName("start")
        save.setMinimumHeight(38)
        save.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

    def accept(self) -> None:  # noqa: N802 - Qt API
        game = str(self.game_combo.currentData() or "")
        date_text = self.date_edit.date().toString("yyyy-MM-dd")
        time_text = self.time_edit.time().toString("HH:mm")
        try:
            scheduled = datetime.strptime(f"{date_text} {time_text}", "%Y-%m-%d %H:%M")
        except ValueError:
            QMessageBox.warning(self, "一次性计划", "日期或时间格式有误，请重新选择。")
            return
        editing = self.one_off is not None
        if not editing and scheduled <= datetime.now():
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
