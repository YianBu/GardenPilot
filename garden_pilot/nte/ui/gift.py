"""异环（NTE）· 羁遇赠礼管理界面。"""

from __future__ import annotations

import cv2
from PySide6.QtCore import QObject, QSize, QSignalBlocker, Qt, QThread, Signal, Slot
from PySide6.QtGui import QColor, QCursor, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...capture import create_capture
from ...features import TemplateSet
from ...games import get_game
from ...game_packs import template_folder
from ...ui_common import TaskLogPanel, append_log_line, frame_to_pixmap, repolish
from ...ui_theme import ACCENT, BORDER, FAILED, SURFACE, set_themed_style
from ...window import find_game_window
from .. import gifts as gift_profiles


_gift_ocr = None


class GiftNameWorker(QObject):
    """Read the selected gift character's name without blocking the UI."""

    finished = Signal(str)

    def __init__(self, crop) -> None:
        super().__init__()
        self.crop = crop

    @Slot()
    def run(self) -> None:
        global _gift_ocr
        name = ""
        try:
            if _gift_ocr is None:
                from garden_pilot.ocr import TextRecognizer

                _gift_ocr = TextRecognizer()
            name = "".join(_gift_ocr.texts(self.crop)).strip()
        except Exception:
            name = ""
        self.finished.emit(name)


class GiftSlotDialog(QDialog):
    """Pick the captured gift slots that should be sent, in priority order."""

    def __init__(self, frame, name: str, selected_slots=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择赠礼")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setMinimumSize(780, 520)
        self._selected = list(selected_slots or [])
        self._buttons: list[QPushButton] = []
        self._crops = [self._crop(frame, index) for index in range(gift_profiles.MAX_GIFT_SLOTS)]

        layout = QVBoxLayout(self)
        title = QLabel(f"{name}：点击礼物卡片选择要赠送的礼物，数字顺序即优先级")
        title.setWordWrap(True)
        layout.addWidget(title)
        grid = QGridLayout()
        grid.setSpacing(8)
        for index, crop in enumerate(self._crops):
            button = QPushButton()
            button.setCheckable(True)
            button.setMinimumSize(130, 82)
            button.setIconSize(QSize(110, 52))
            if crop is not None and crop.size:
                button.setIcon(QIcon(frame_to_pixmap(crop)))
            button.clicked.connect(lambda _checked=False, slot=index: self._toggle(slot))
            self._buttons.append(button)
            grid.addWidget(button, index // gift_profiles.GIFT_COLUMNS, index % gift_profiles.GIFT_COLUMNS)
        layout.addLayout(grid)
        hint = QLabel("未选择时会尝试自动勾选前三个可见礼物；也可以全部取消后重新选择。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if not self._selected:
            self._selected = self._auto_slots()
        self._refresh_labels()

    @staticmethod
    def _crop(frame, index: int):
        if frame is None or getattr(frame, "size", 0) == 0:
            return None
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gift_profiles.GIFT_FIRST
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        row, column = divmod(index, gift_profiles.GIFT_COLUMNS)
        x1 = round((first_x + column * gift_profiles.GIFT_COLUMN_STEP) * width)
        y1 = round((first_y + row * gift_profiles.GIFT_ROW_STEP) * height)
        x2 = round(x1 + box_width * width)
        y2 = round(y1 + box_height * height)
        return frame[y1:y2, x1:x2]

    def _auto_slots(self) -> list[int]:
        visible = []
        for index, crop in enumerate(self._crops):
            if crop is None or crop.size == 0:
                continue
            if float(crop.std()) > 8 and float(crop.mean()) > 8:
                visible.append(index)
        return visible[:3]

    def _toggle(self, index: int) -> None:
        if index in self._selected:
            self._selected.remove(index)
        else:
            self._selected.append(index)
        self._refresh_labels()

    def _refresh_labels(self) -> None:
        for index, button in enumerate(self._buttons):
            button.setChecked(index in self._selected)
            button.setText(str(self._selected.index(index) + 1) if index in self._selected else "")

    def selected_slots(self) -> list[int]:
        return list(self._selected)


class GiftPriorityCard(QFrame):
    """One captured gift slot; clicking cycles its send priority."""

    clicked = Signal(int)

    def __init__(self, slot: int, image, parent=None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.blocked = False
        self.setObjectName("giftCard")
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(104, 112)
        self.setMaximumHeight(126)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 4)
        layout.setSpacing(4)
        self.image = QLabel()
        self.image.setFixedSize(92, 68)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setAttribute(Qt.WA_TransparentForMouseEvents)
        if image is not None and getattr(image, "size", 0):
            self.image.setPixmap(
                frame_to_pixmap(image).scaled(
                    92, 68, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
        self.caption = QLabel()
        self.caption.setAlignment(Qt.AlignCenter)
        self.caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(self.image, 1, Qt.AlignCenter)
        layout.addWidget(self.caption)
        self.set_priority(None)

    def keyPressEvent(self, event):
        if not self.blocked and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.slot)
            event.accept()
            return
        super().keyPressEvent(event)

    def _apply_style(self, selected: bool, blocked: bool) -> None:
        self.setAccessibleName(f"礼物 {self.slot + 1}，{self.caption.text()}")
        color = FAILED[0] if blocked else ACCENT if selected else BORDER
        width = 2 if selected or blocked else 1
        set_themed_style(self,
            "QFrame#giftCard {"
            f" background: {SURFACE};"
            f" border: {width}px solid {color};"
            " border-radius: 8px; }"
            f"QFrame#giftCard:focus {{ border: 2px dashed {ACCENT}; }}",
        )

    def set_priority(self, priority: int | None) -> None:
        if self.blocked:
            self.caption.setText("不可赠送")
            self._apply_style(True, True)
            return
        if priority is None:
            self.caption.setText("不赠送")
            self._apply_style(False, False)
        else:
            self.caption.setText(f"优先级 {priority}")
            self._apply_style(True, False)

    def set_blocked(self, blocked: bool) -> None:
        self.blocked = blocked
        self.setCursor(QCursor(Qt.ForbiddenCursor if blocked else Qt.PointingHandCursor))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt API
        if (
            not self.blocked
            and event.button() == Qt.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self.slot)
        super().mouseReleaseEvent(event)


class GiftEditorWidget(QWidget):
    """Full gift manager: character list, settings and ten priority cards."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        self.current_profile_id = None
        self.gift_cards: list[GiftPriorityCard] = []
        self._name_thread: QThread | None = None
        self._name_worker: GiftNameWorker | None = None
        self._pending_frame = None
        self._pending_profile_id = None
        self._pending_name = ""
        self._task_running = False
        self._gift_templates = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 12)
        left_layout.setSpacing(8)
        heading = QLabel("角色列表")
        heading.setObjectName("sectionTitle")
        left_layout.addWidget(heading)
        self.capture_button = QPushButton("新增角色")
        self.capture_button.setObjectName("start")
        self.capture_button.clicked.connect(lambda: self._capture(None))
        left_layout.addWidget(self.capture_button)
        self.recapture_button = QPushButton("更新当前角色")
        self.recapture_button.clicked.connect(
            lambda: self._capture(self.current_profile_id)
        )
        left_layout.addWidget(self.recapture_button)
        self.delete_button = QPushButton("删除当前角色")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self._delete_current)
        left_layout.addWidget(self.delete_button)
        self.profile_list = QListWidget()
        self.profile_list.setAccessibleName("赠礼角色")
        self.profile_list.currentItemChanged.connect(self._on_profile_selected)
        left_layout.addWidget(self.profile_list, 1)
        root.addWidget(left)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)
        self.name_card = QFrame()
        self.name_card.setObjectName("panel")
        name_layout = QHBoxLayout(self.name_card)
        name_layout.setContentsMargins(14, 10, 14, 10)
        name_title = QLabel("角色名称")
        name_title.setObjectName("sectionTitle")
        name_layout.addWidget(name_title)
        self.name_preview = QLabel()
        self.name_preview.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.name_preview.setMinimumHeight(72)
        name_layout.addWidget(self.name_preview, 1)
        right.addWidget(self.name_card)

        self.empty_hint = QLabel("暂无赠礼角色。请在游戏中打开角色赠礼界面，再点击「新增角色」采集礼物。")
        self.empty_hint.setObjectName("giftEmpty")
        self.empty_hint.setWordWrap(True)
        self.empty_hint.setAlignment(Qt.AlignCenter)
        right.addWidget(self.empty_hint, 1)
        settings = self.profile_settings = QGroupBox("赠礼设置")
        settings_grid = QGridLayout(settings)
        settings_grid.setHorizontalSpacing(12)
        settings_grid.setVerticalSpacing(8)
        self.enabled_check = QCheckBox("已启用")
        self.enabled_check.toggled.connect(self._save_options)
        settings_grid.addWidget(QLabel("赠礼状态"), 0, 0)
        settings_grid.addWidget(self.enabled_check, 0, 1)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("角色显示名称")
        self.name_edit.setAccessibleName("赠礼角色名称")
        self.name_edit.editingFinished.connect(self._save_options)
        settings_grid.addWidget(QLabel("名称"), 1, 0)
        settings_grid.addWidget(self.name_edit, 1, 1)
        self.count_combo = QComboBox()
        self.count_combo.setAccessibleName("赠送次数")
        for count in range(1, 4):
            self.count_combo.addItem(str(count), count)
        self.count_combo.currentIndexChanged.connect(self._save_options)
        settings_grid.addWidget(QLabel("赠送次数"), 2, 0)
        settings_grid.addWidget(self.count_combo, 2, 1)
        right.addWidget(settings)

        gifts_group = self.priority_box = QGroupBox("礼物优先级")
        gifts_layout = QVBoxLayout(gifts_group)
        hint = QLabel("点击礼物卡片设定优先级，再次点击取消。")
        hint.setObjectName("hint")
        gifts_layout.addWidget(hint)
        self.gift_grid_widget = QWidget()
        self.gift_grid = QGridLayout(self.gift_grid_widget)
        self.gift_grid.setContentsMargins(0, 0, 0, 0)
        self.gift_grid.setSpacing(10)
        self.gift_grid.setAlignment(Qt.AlignTop)
        gift_scroll = QScrollArea()
        gift_scroll.setWidgetResizable(True)
        gift_scroll.setFrameShape(QFrame.NoFrame)
        gift_scroll.setWidget(self.gift_grid_widget)
        gifts_layout.addWidget(gift_scroll, 1)
        right.addWidget(gifts_group, 1)
        root.addLayout(right, 1)
        self.refresh()

    # ------------------------------------------------------------- lifecycle
    def set_task_running(self, running: bool) -> None:
        self._task_running = running
        self.capture_button.setEnabled(not running)
        self.recapture_button.setEnabled(not running and self.current_profile_id is not None)
        self.delete_button.setEnabled(not running and self.current_profile_id is not None)
        self.name_edit.setEnabled(not running and self.current_profile_id is not None)
        self.enabled_check.setEnabled(not running and self.current_profile_id is not None)
        self.count_combo.setEnabled(not running and self.current_profile_id is not None)

    def refresh(self, selected_id=None) -> None:
        selected_id = selected_id or self.current_profile_id
        profiles = gift_profiles.load_profiles()
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for profile_id, profile in profiles.items():
            item = QListWidgetItem(profile["display_name"])
            item.setData(Qt.UserRole, profile_id)
            self.profile_list.addItem(item)
            if profile_id == selected_id:
                self.profile_list.setCurrentItem(item)
        if self.profile_list.currentItem() is None and self.profile_list.count():
            self.profile_list.setCurrentRow(0)
        self.profile_list.blockSignals(False)
        self._on_profile_selected(self.profile_list.currentItem(), None)

    def _on_profile_selected(self, current, _previous) -> None:
        self.current_profile_id = (
            current.data(Qt.UserRole) if current is not None else None
        )
        self._render_current()

    def _current_profile(self):
        if not self.current_profile_id:
            return None
        return gift_profiles.load_profiles().get(self.current_profile_id)

    def _clear_gift_grid(self) -> None:
        self.gift_cards = []
        while self.gift_grid.count():
            item = self.gift_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _render_current(self) -> None:
        profile = self._current_profile()
        has_profile = profile is not None
        self.recapture_button.setEnabled(has_profile and not self._task_running)
        self.delete_button.setEnabled(has_profile and not self._task_running)
        self.empty_hint.setVisible(not has_profile)
        self.profile_settings.setVisible(has_profile)
        self.priority_box.setVisible(has_profile)
        self.name_card.setVisible(has_profile)
        self.name_edit.setEnabled(has_profile and not self._task_running)
        self.enabled_check.setEnabled(has_profile and not self._task_running)
        self.count_combo.setEnabled(has_profile and not self._task_running)
        self._clear_gift_grid()
        self.name_preview.clear()
        if not has_profile:
            return
        with QSignalBlocker(self.enabled_check), QSignalBlocker(self.count_combo):
            self.enabled_check.setChecked(bool(profile.get("enabled", True)))
            index = self.count_combo.findData(int(profile.get("target_count", 3)))
            self.count_combo.setCurrentIndex(max(0, index))
        if self.name_edit.text() != profile["display_name"]:
            self.name_edit.setText(profile["display_name"])
        current = self.profile_list.currentItem()
        if current is not None:
            current.setText(profile["display_name"])
        frame = gift_profiles.load_frame(profile)
        if frame is None:
            self.name_preview.setText("请点「更新当前角色」重新抓取")
            return
        height, width = frame.shape[:2]
        name_crop = frame[
            round(0.148 * height) : round(0.222 * height),
            round(0.524 * width) : round(0.750 * width),
        ]
        if name_crop.size:
            self.name_preview.setPixmap(
                frame_to_pixmap(name_crop).scaled(
                    300, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
        priorities = {
            slot: index + 1 for index, slot in enumerate(profile.get("selected_slots", []))
        }
        blocked = set(profile.get("blocked_slots", []))
        for index in range(gift_profiles.MAX_GIFT_SLOTS):
            card = GiftPriorityCard(index, self._slot_crop(frame, index), self.gift_grid_widget)
            card.set_blocked(index in blocked)
            card.set_priority(priorities.get(index))
            card.clicked.connect(self._toggle_slot)
            self.gift_cards.append(card)
            self.gift_grid.addWidget(
                card, index // gift_profiles.GIFT_COLUMNS, index % gift_profiles.GIFT_COLUMNS
            )

    @staticmethod
    def _slot_crop(frame, index: int):
        if frame is None:
            return None
        height, width = frame.shape[:2]
        first_x, first_y, first_to_x, first_to_y = gift_profiles.GIFT_FIRST
        first_y -= 0.012
        first_to_y += 0.012
        box_width = first_to_x - first_x
        box_height = first_to_y - first_y
        row, column = divmod(index, gift_profiles.GIFT_COLUMNS)
        x1 = round((first_x + column * gift_profiles.GIFT_COLUMN_STEP) * width)
        y1 = round((first_y + row * gift_profiles.GIFT_ROW_STEP) * height)
        x2 = round(x1 + box_width * width)
        y2 = round(y1 + box_height * height)
        return frame[max(0, y1) : min(height, y2), max(0, x1) : min(width, x2)]

    def _toggle_slot(self, slot: int) -> None:
        profile = self._current_profile()
        if profile is None or self._task_running:
            return
        if slot in profile.get("blocked_slots", []):
            return
        slots = list(profile.get("selected_slots", []))
        if slot in slots:
            slots.remove(slot)
        else:
            slots.append(slot)
        gift_profiles.update_profile(self.current_profile_id, selected_slots=slots)
        self._render_current()

    def _save_options(self, *_args) -> None:
        if not self.current_profile_id or self._task_running:
            return
        gift_profiles.update_profile(
            self.current_profile_id,
            enabled=self.enabled_check.isChecked(),
            target_count=self.count_combo.currentData(),
            display_name=self.name_edit.text(),
        )
        if self.current_profile_id:
            self.refresh(self.current_profile_id)

    # -------------------------------------------------------------- capture
    def _capture(self, profile_id) -> None:
        if self._name_worker is not None:
            return
        game = get_game("nte")
        window = find_game_window(game)
        if window is None:
            QMessageBox.warning(self, "羁遇赠礼", "没有找到异环窗口，请先启动游戏")
            return
        capture, _backend = create_capture(window, screen=game.screen)
        try:
            frame = capture.grab()
        finally:
            capture.close()
        if frame is None:
            QMessageBox.warning(self, "羁遇赠礼", "截图失败")
            return
        profile = None
        if profile_id:
            profile = gift_profiles.load_profiles().get(profile_id)
        self._pending_frame = frame
        self._pending_profile_id = profile_id
        self._pending_name = profile["display_name"] if profile else ""
        height, width = frame.shape[:2]
        crop = frame[
            round(0.148 * height) : round(0.222 * height),
            round(0.524 * width) : round(0.750 * width),
        ]
        self.capture_button.setEnabled(False)
        self.recapture_button.setEnabled(False)
        self.capture_button.setText("识别中…")
        self._name_thread = QThread(self)
        self._name_worker = GiftNameWorker(crop)
        self._name_worker.moveToThread(self._name_thread)
        self._name_thread.started.connect(self._name_worker.run)
        self._name_worker.finished.connect(self._on_name_read)
        self._name_worker.finished.connect(self._name_thread.quit)
        self._name_thread.finished.connect(self._on_name_thread_finished)
        self._name_thread.finished.connect(self._name_thread.deleteLater)
        self._name_thread.start()

    def _on_name_thread_finished(self) -> None:
        self._name_thread = None
        self._name_worker = None
        self.capture_button.setText("新增角色")
        self.capture_button.setEnabled(not self._task_running)
        self.recapture_button.setEnabled(not self._task_running and self.current_profile_id is not None)

    def _on_name_read(self, name: str) -> None:
        name = (name or "").strip() or self._pending_name
        if not name:
            dialog = QInputDialog(self)
            dialog.setWindowTitle("角色名称")
            dialog.setLabelText("没有识别到角色名，请手动输入：")
            dialog.setInputMode(QInputDialog.TextInput)
            dialog.setWindowFlag(Qt.WindowStaysOnTopHint, True)
            dialog.setWindowModality(Qt.ApplicationModal)
            ok = dialog.exec()
            name = dialog.textValue().strip()
            if not ok or not name:
                self._pending_frame = None
                return
        frame = self._pending_frame
        if frame is None:
            return
        blocked = self._blocked_slots(frame)
        profile_id = self._pending_profile_id
        try:
            if profile_id:
                gift_profiles.recapture_profile(
                    profile_id, frame, display_name=name, blocked_slots=blocked
                )
            else:
                profile_id = gift_profiles.add_profile(
                    name,
                    3,
                    frame=frame,
                    selected_slots=[],
                    blocked_slots=blocked,
                )
        except Exception as error:
            QMessageBox.warning(self, "羁遇赠礼", f"保存失败：{error}")
            return
        finally:
            self._pending_frame = None
            self._pending_profile_id = None
            self._pending_name = ""
        self.refresh(profile_id)

    def _blocked_slots(self, frame) -> list[int]:
        if frame is None or getattr(frame, "size", 0) == 0:
            return []
        if self._gift_templates is None:
            try:
                from ...features import get_template_set

                self._gift_templates = get_template_set(template_folder("nte"), screen=(1920, 1080))
            except Exception:
                self._gift_templates = False
        if not self._gift_templates or "unlimit_gift" not in self._gift_templates:
            return []
        template = self._gift_templates.get("unlimit_gift").image
        blocked = []
        for index in range(gift_profiles.MAX_GIFT_SLOTS):
            crop = self._slot_crop(frame, index)
            if crop is None or crop.size == 0:
                continue
            try:
                result = cv2.matchTemplate(crop, template, cv2.TM_CCOEFF_NORMED)
                if float(cv2.minMaxLoc(result)[1]) >= 0.8:
                    blocked.append(index)
            except cv2.error:
                continue
        return blocked

    def _delete_current(self) -> None:
        if not self.current_profile_id or self._task_running:
            return
        profile = self._current_profile()
        if profile is None:
            return
        if (
            QMessageBox.question(
                self, "删除角色", f"删除「{profile['display_name']}」的赠礼档案？"
            )
            != QMessageBox.Yes
        ):
            return
        gift_profiles.delete_profile(self.current_profile_id)
        self.current_profile_id = None
        self.refresh()


class NteGiftPanel(QWidget):
    """异环（NTE）· 羁遇赠礼管理页，带独立控制与日志。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "nte"
        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(True)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(True)
        self.foreground_check.setVisible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("羁遇赠礼")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("新增/更新角色后，点击礼物卡片设置优先级；运行时会按角色头像定位目标、按截图匹配礼物并核对赠送次数。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        header.addWidget(hint, 1)
        self.start_button = QPushButton("开始赠礼")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(40)
        self.start_button.clicked.connect(self._start_run)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.start_button)
        header.addWidget(self.stop_button)
        layout.addLayout(header)
        self.profiles_widget = GiftEditorWidget()
        layout.addWidget(self.profiles_widget, 1)
        log_group = TaskLogPanel()
        self.status_label = log_group.status
        self.log_view = log_group.view
        layout.addWidget(log_group)

    def _start_run(self) -> None:
        profiles = gift_profiles.load_profiles()
        if not any(
            profile.get("enabled") and profile.get("selected_slots")
            for profile in profiles.values()
        ):
            QMessageBox.warning(
                self, "羁遇赠礼", "请先捕获角色、选择礼物并启用至少一个角色。"
            )
            return
        self.run_requested.emit(self)

    def selected_keys(self) -> list[str]:
        return ["nte_gift"]

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_label.setToolTip(message)

    def show_frame(self, frame) -> None:
        return None

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.start_button.setText("赠礼运行中…" if running else "开始赠礼")
        self.start_button.setProperty("running", running)
        repolish(self.start_button)
        self.stop_button.setEnabled(running)
        self.profiles_widget.set_task_running(running)
