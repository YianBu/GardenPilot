"""异环（NTE）· 角色中心独立配置页。

页面按角色管理 / 队伍管理两块组织：角色管理负责角色资料、特征图与出招表；
队伍管理负责扫描当前队伍、关联特征和维护可固定的队伍方案。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from garden_pilot.capture import create_capture
from garden_pilot.games import get_game
from garden_pilot.window import find_game_window

from ...ui_common import frame_to_pixmap
from ...ui_theme import (
    set_themed_style,
    ACCENT,
    BORDER,
    FAILED,
    SURFACE,
    SURFACE_ALT,
    TEXT,
    TEXT_SECONDARY,
)
from ..assets import nte_asset
from ..character_center import (
    TEAM_SLOT_COUNT,
    WORKSHOP_UPLOAD_URL,
    character_impl_options,
    character_manager,
    export_character_center_data,
    impl_display_name,
    import_character_center_data,
    rescan_external_characters,
    workshop_repository,
    workshop_service,
)

# Team portrait boxes are laid out on a 2560x1440 reference screenshot.
_CHAR_X = 2374.0 / 2560.0
_CHAR_Y = 279.0 / 1440.0
_CHAR_STEP_Y = 176.0 / 1440.0
_CHAR_W = 60.0 / 2560.0
_CHAR_H = 77.0 / 1440.0


def _cv_to_pixmap(image, size: int = 80) -> QPixmap:
    if image is None or getattr(image, "size", 0) == 0:
        return QPixmap()
    return frame_to_pixmap(image).scaled(
        size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def _slot_crop(frame: np.ndarray, index: int) -> np.ndarray | None:
    if frame is None or getattr(frame, "size", 0) == 0:
        return None
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return None
    x = round(_CHAR_X * width)
    y = round((_CHAR_Y + index * _CHAR_STEP_Y) * height)
    crop_w = max(1, round(_CHAR_W * width))
    crop_h = max(1, round(_CHAR_H * height))
    x = max(0, min(width - 1, x))
    y = max(0, min(height - 1, y))
    crop_w = min(crop_w, width - x)
    crop_h = min(crop_h, height - y)
    crop = frame[y : y + crop_h, x : x + crop_w]
    return np.ascontiguousarray(crop.copy()) if crop.size else None


class _MatchTaskAdapter:
    """Minimal task surface needed by CustomCharManager.match_feature."""

    def __init__(self, width: int, height: int, sample_width: int, sample_height: int):
        self.width = int(width)
        self.height = int(height)
        self._box = type(
            "_Box", (), {"width": max(1, int(sample_width)), "height": max(1, int(sample_height))}
        )()

    def get_box_by_name(self, _name):
        return self._box


class NteSearchableCombo(QComboBox):
    """Editable combo box with contains-completion for searchable selectors."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.lineEdit().setClearButtonEnabled(True)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        completer = self.completer()
        if completer is not None:
            completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def set_placeholder(self, text: str) -> None:
        self.lineEdit().setPlaceholderText(text)

    def current_data(self) -> str:
        text = self.currentText().strip()
        if not text:
            return ""
        index = self.findText(text)
        if index >= 0:
            data = self.itemData(index)
            return str(data) if isinstance(data, str) else ""
        return ""

    def set_by_data(self, data: str) -> None:
        text = "" if data is None else str(data)
        with QSignalBlocker(self):
            if not text:
                self.setCurrentIndex(-1)
                self.setEditText("")
                return
            index = self.findData(text)
            if index >= 0:
                self.setCurrentIndex(index)
                self.setEditText(self.itemText(index))
            else:
                self.setCurrentIndex(-1)
                self.setEditText(text)


class NteFeatureCard(QFrame):
    delete_requested = Signal(str)

    def __init__(self, feature_id: str, image_bgr, parent=None):
        super().__init__(parent)
        self.feature_id = feature_id
        self.setObjectName("featureCard")
        self.setFixedSize(104, 104)
        set_themed_style(self,
            f"QFrame#featureCard {{ background: {SURFACE}; border: 1px solid {BORDER};"
            " border-radius: 10px; }"
            f"QFrame#featureCard:hover {{ border-color: {ACCENT}; background: {SURFACE_ALT}; }}"
        )
        self.image_label = QLabel(self)
        self.image_label.setPixmap(_cv_to_pixmap(image_bgr, 82))
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setGeometry(11, 11, 82, 82)
        self.delete_button = QPushButton("×", self)
        self.delete_button.setFixedSize(22, 22)
        self.delete_button.setToolTip("删除这张特征图")
        set_themed_style(self.delete_button,
            f"QPushButton {{ background: {FAILED[1]}; color: {FAILED[0]}; border: 1px solid {FAILED[2]};"
            " border-radius: 11px; padding: 0; font-weight: 700; }"
            "QPushButton:hover { background: #FECACA; }"
        )
        self.delete_button.clicked.connect(lambda: self.delete_requested.emit(self.feature_id))
        self.delete_button.move(78, 4)


class NteCharacterDataDialog(QDialog):
    """Small data backup manager matching the original character-center dialog role."""

    def __init__(self, trigger_action, parent=None):
        super().__init__(parent)
        self._trigger_action = trigger_action
        self.setWindowTitle("资料管理")
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        title = QLabel("角色中心资料")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        hint = QLabel(
            "ZIP 格式备份包含角色、特征图、文本/外置出招表和队伍方案。"
            "导入会覆盖当前角色中心数据；若包含外置代码，会以当前程序权限运行。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        path_label = QLabel(str(nte_asset("custom_chars")))
        path_label.setObjectName("hint")
        path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        buttons = QHBoxLayout()
        import_button = QPushButton("导入数据")
        import_button.setObjectName("start")
        import_button.clicked.connect(lambda: self._finish("import"))
        export_button = QPushButton("导出数据")
        export_button.clicked.connect(lambda: self._finish("export"))
        folder_button = QPushButton("打开数据目录")
        folder_button.clicked.connect(lambda: self._finish("open_folder"))
        buttons.addWidget(import_button)
        buttons.addWidget(export_button)
        buttons.addWidget(folder_button)
        buttons.addStretch(1)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

    def _finish(self, action: str) -> None:
        self.accept()
        QTimer.singleShot(0, lambda: self._trigger_action(action))


class NteNewCharacterDialog(QDialog):
    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.char_id = ""
        self.setWindowTitle("新增角色")
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        title = QLabel("新增角色")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("角色名称"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("输入角色名称")
        layout.addWidget(self.name_edit)
        layout.addWidget(QLabel("出招表（可选）"))
        self.combo_select = NteSearchableCombo(self)
        self.combo_select.set_placeholder("输入或选择出招表")
        for name, impl_id in character_impl_options():
            self.combo_select.addItem(name, userData=impl_id)
        layout.addWidget(self.combo_select)
        hint = QLabel("可选择内置代码、外置代码或已有出招表；也可以直接输入名称创建新的文本出招表。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("确定")
        confirm.setObjectName("start")
        confirm.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

    def _accept(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "新增角色", "角色名称不能为空。")
            return
        existing = {
            data.get("char_name") for data in self.manager.get_all_characters().values()
        }
        if name in existing:
            QMessageBox.warning(self, "新增角色", "角色名称已存在。")
            return
        combo_text = self.combo_select.currentText().strip()
        combo_id = self.combo_select.current_data() if combo_text else ""
        if combo_text and not combo_id:
            combo_id = self.manager.add_combo(combo_text, "")
        self.char_id = self.manager.create_character(name, combo_id)
        if not self.char_id:
            QMessageBox.warning(self, "新增角色", "角色保存失败。")
            return
        self.accept()


class NteAssociateFeatureDialog(QDialog):
    def __init__(self, manager, image_bgr, width: int, height: int, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.image_bgr = image_bgr
        self.frame_width = width
        self.frame_height = height
        self.char_id = ""
        self.setWindowTitle("关联特征")
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        title = QLabel("关联特征")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        preview = QLabel()
        preview.setPixmap(_cv_to_pixmap(image_bgr, 80))
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(preview)
        tip = QLabel("输入或选择要关联的角色名称；新名称会创建角色。")
        tip.setObjectName("hint")
        tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tip)
        self.char_combo = NteSearchableCombo(self)
        self.char_combo.set_placeholder("输入或选择关联的角色名称")
        chars = self.manager.get_all_characters()
        for char_id, data in chars.items():
            self.char_combo.addItem(data["char_name"], userData=char_id)
        self.char_combo.currentTextChanged.connect(self._on_char_text)
        layout.addWidget(self.char_combo)
        self.combo_list = NteSearchableCombo(self)
        self.combo_list.set_placeholder("输入或选择绑定的出招表（可选）")
        for name, impl_id in character_impl_options():
            self.combo_list.addItem(name, userData=impl_id)
        layout.addWidget(self.combo_list)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("确定")
        confirm.setObjectName("start")
        confirm.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

    def _on_char_text(self, text: str) -> None:
        if not text.strip():
            return
        index = self.char_combo.findText(text.strip())
        if index < 0:
            return
        char_id = self.char_combo.itemData(index)
        info = self.manager.get_character_info_by_id(str(char_id))
        if not info or not info.get("impl_id"):
            return
        combo_index = self.combo_list.findData(info["impl_id"])
        if combo_index >= 0:
            with QSignalBlocker(self.combo_list):
                self.combo_list.setCurrentIndex(combo_index)
                self.combo_list.setEditText(self.combo_list.itemText(combo_index))
        elif info.get("impl_name"):
            self.combo_list.set_by_data(info["impl_id"])

    def _accept(self) -> None:
        name = self.char_combo.currentText().strip()
        if not name:
            QMessageBox.warning(self, "关联特征", "请选择或输入角色名称。")
            return
        chars = self.manager.get_all_characters()
        char_id = ""
        for item_id, data in chars.items():
            if data.get("char_name") == name:
                char_id = item_id
                break
        combo_text = self.combo_list.currentText().strip()
        combo_id = self.combo_list.current_data() if combo_text else ""
        if combo_text and not combo_id:
            combo_id = self.manager.add_combo(combo_text, "")
        if not char_id:
            char_id = self.manager.create_character(name, combo_id)
        elif combo_id:
            self.manager.update_character(char_id, impl_id=combo_id)
        if not char_id:
            QMessageBox.warning(self, "关联特征", "角色保存失败。")
            return
        if self.image_bgr is not None:
            self.manager.add_feature_to_character(
                char_id, self.image_bgr, width=self.frame_width, height=self.frame_height
            )
        self.char_id = char_id
        self.accept()


class NteCharManagerPage(QWidget):
    """角色管理：角色列表、特征图、出招表编辑与资料管理。"""

    changed = Signal()
    data_action_requested = Signal(str)
    workshop_requested = Signal()

    def __init__(self, manager, feedback, parent=None):
        super().__init__(parent)
        self.manager = manager
        self._feedback = feedback
        self.current_char_id = ""
        self.current_char_name = ""
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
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
        self.new_button = QPushButton("新增角色")
        self.new_button.setObjectName("start")
        self.new_button.clicked.connect(self._new_character)
        left_layout.addWidget(self.new_button)
        self.delete_button = QPushButton("删除角色")
        self.delete_button.setObjectName("danger")
        self.delete_button.clicked.connect(self._delete_character)
        left_layout.addWidget(self.delete_button)
        self.refresh_button = QPushButton("刷新列表")
        self.refresh_button.clicked.connect(self._refresh_all)
        left_layout.addWidget(self.refresh_button)
        self.data_button = QPushButton("资料管理")
        self.data_button.clicked.connect(self._open_data_manager)
        left_layout.addWidget(self.data_button)
        self.workshop_button = QPushButton("工坊")
        self.workshop_button.clicked.connect(lambda: self.workshop_requested.emit())
        left_layout.addWidget(self.workshop_button)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索角色")
        self.search_edit.setAccessibleName("搜索角色")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._filter_list)
        left_layout.addWidget(self.search_edit)
        self.char_list = QListWidget()
        self.char_list.currentItemChanged.connect(self._on_char_selected)
        left_layout.addWidget(self.char_list, 1)
        root.addWidget(left)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)
        title_row = QHBoxLayout()
        self.title_label = QLabel("请在左侧选择一个角色以管理特征和出招表")
        self.title_label.setObjectName("sectionTitle")
        set_themed_style(self.title_label, f"font-size: 19px; font-weight: 700; color: {TEXT};")
        self.title_label.setWordWrap(True)
        title_row.addWidget(self.title_label, 1)
        self.rename_button = QPushButton("重命名")
        self.rename_button.setObjectName("ghost")
        self.rename_button.setToolTip("重命名当前角色")
        self.rename_button.clicked.connect(self._rename_character)
        self.rename_button.hide()
        title_row.addWidget(self.rename_button, 0, Qt.AlignmentFlag.AlignTop)
        right.addLayout(title_row)
        self.subtitle = QLabel(
            "初次使用请先至「队伍管理」扫描队伍并关联角色特征，或点击左上角「新增角色」。"
        )
        self.subtitle.setObjectName("hint")
        self.subtitle.setWordWrap(True)
        right.addWidget(self.subtitle)

        feature_header = QHBoxLayout()
        feature_title = QLabel("角色特征")
        feature_title.setObjectName("sectionTitle")
        feature_header.addWidget(feature_title)
        feature_hint = QLabel("特征图用于自动识别队伍头像；悬停可删除。")
        feature_hint.setObjectName("hint")
        feature_header.addWidget(feature_hint)
        feature_header.addStretch(1)
        right.addLayout(feature_header)
        feature_card = QFrame()
        feature_card.setObjectName("panel")
        feature_card_layout = QVBoxLayout(feature_card)
        feature_card_layout.setContentsMargins(10, 10, 10, 10)
        feature_scroll = QScrollArea()
        feature_scroll.setWidgetResizable(True)
        feature_scroll.setFrameShape(QFrame.Shape.NoFrame)
        feature_scroll.setMinimumHeight(122)
        feature_scroll.setMaximumHeight(150)
        self.feature_container = QWidget()
        self.feature_grid = QGridLayout(self.feature_container)
        self.feature_grid.setContentsMargins(2, 2, 2, 2)
        self.feature_grid.setHorizontalSpacing(8)
        self.feature_grid.setVerticalSpacing(8)
        self.feature_grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        feature_scroll.setWidget(self.feature_container)
        feature_card_layout.addWidget(feature_scroll)
        right.addWidget(feature_card)

        combo_header = QHBoxLayout()
        combo_title = QLabel("出招表")
        combo_title.setObjectName("sectionTitle")
        combo_header.addWidget(combo_title)
        combo_hint = QLabel("除选择内置出招表外，也可以输入名称创建文本出招表。")
        combo_hint.setObjectName("hint")
        combo_header.addWidget(combo_hint)
        combo_header.addStretch(1)
        self.doc_toggle = QPushButton("可用指令")
        self.doc_toggle.setCheckable(True)
        self.doc_toggle.toggled.connect(self._toggle_doc)
        combo_header.addWidget(self.doc_toggle)
        right.addLayout(combo_header)

        self.combo_body = combo_body = QHBoxLayout()
        combo_body.setSpacing(10)
        self.combo_card = QFrame()
        self.combo_card.setObjectName("panel")
        combo_layout = QVBoxLayout(self.combo_card)
        combo_layout.setContentsMargins(12, 12, 12, 12)
        combo_layout.setSpacing(8)
        combo_row = QHBoxLayout()
        combo_row.setSpacing(8)
        self.combo_select = NteSearchableCombo(self.combo_card)
        self.combo_select.set_placeholder("下拉选择，或直接输入名称以创建新出招表")
        self.combo_select.currentTextChanged.connect(self._on_combo_text_changed)
        combo_row.addWidget(self.combo_select, 1)
        self.unbind_button = QPushButton("解除绑定")
        self.unbind_button.clicked.connect(self._unbind_combo)
        combo_row.addWidget(self.unbind_button)
        self.delete_combo_button = QPushButton("删除出招表")
        self.delete_combo_button.setObjectName("danger")
        self.delete_combo_button.clicked.connect(self._delete_combo)
        combo_row.addWidget(self.delete_combo_button)
        combo_layout.addLayout(combo_row)
        self.combo_text = QPlainTextEdit()
        self.combo_text.setAccessibleName("出招表内容")
        self.combo_text.setObjectName("commandText")
        self.combo_text.setMinimumHeight(220)
        self.combo_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.combo_text.setPlaceholderText("skill,wait(0.5),l_click(3),ultimate")
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        self.combo_text.setFont(mono)
        combo_layout.addWidget(self.combo_text, 1)
        combo_footer = QHBoxLayout()
        self.combo_hint = QLabel("")
        self.combo_hint.setObjectName("hint")
        self.combo_hint.setWordWrap(True)
        combo_footer.addWidget(self.combo_hint, 1)
        self.apply_button = QPushButton("应用更改")
        self.apply_button.setObjectName("start")
        self.apply_button.clicked.connect(self._apply_combo)
        combo_footer.addWidget(self.apply_button)
        combo_layout.addLayout(combo_footer)
        combo_body.addWidget(self.combo_card, 1)

        self.doc_panel = QFrame()
        self.doc_panel.setObjectName("panel")
        self.doc_panel.setMinimumHeight(210)
        doc_layout = QVBoxLayout(self.doc_panel)
        doc_layout.setContentsMargins(10, 10, 10, 10)
        doc_layout.setSpacing(6)
        self.doc_search = QLineEdit()
        self.doc_search.setPlaceholderText("搜索指令")
        self.doc_search.setAccessibleName("搜索指令")
        self.doc_search.setClearButtonEnabled(True)
        self.doc_search.textChanged.connect(self._filter_doc)
        doc_layout.addWidget(self.doc_search)
        self.doc_text = QPlainTextEdit()
        self.doc_text.setAccessibleName("指令说明")
        self.doc_text.setObjectName("commandText")
        self.doc_text.setReadOnly(True)
        self.doc_text.setFont(mono)
        self._command_doc = ""
        doc_layout.addWidget(self.doc_text, 1)
        self.doc_panel.hide()
        combo_body.addWidget(self.doc_panel)
        right.addLayout(combo_body, 1)
        root.addLayout(right, 1)

    @staticmethod
    def _build_command_doc() -> str:
        try:
            from nte_combat.char.custom.CustomChar import CustomChar

            docs = CustomChar.get_available_commands()
            lines = ["可以在出招表中输入以下指令 (以英文逗号 [ , ] 分隔):", ""]
            for cmd in docs:
                lines.append(f"▶ 【 {cmd.name} 】")
                lines.append(f"    • 参数: {cmd.params or '无'}")
                suffix = "（可用于 if 条件）" if getattr(cmd, "if_capable", False) else ""
                lines.append(f"    • 说明: {cmd.doc or '无'}{suffix}")
                lines.append(f"    • 示例: {cmd.example or cmd.name}")
                lines.append("")
            lines.append(CustomChar.get_combo_syntax_guide())
            return "\n".join(lines)
        except Exception as error:  # noqa: BLE001
            return f"生成指令说明失败：{error}"

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_commands()

    def _layout_commands(self):
        # Beside the editor on wide desktops, below it on smaller screens.
        compact = self.width() < 1120
        self.combo_body.setDirection(QBoxLayout.TopToBottom if compact else QBoxLayout.LeftToRight)
        self.doc_panel.setMinimumWidth(0 if compact else 320)
        self.doc_panel.setMaximumWidth(16777215 if compact else 320)

    def _toggle_doc(self, checked: bool) -> None:
        self._layout_commands()
        self.doc_panel.setVisible(bool(checked))
        if checked:
            self._command_doc = self._build_command_doc()
            self._filter_doc(self.doc_search.text())
            self.doc_search.setFocus()

    def _filter_doc(self, text: str) -> None:
        content = self._command_doc
        keyword = text.strip().lower()
        if not keyword:
            self.doc_text.setPlainText(content)
            return
        filtered: list[str] = []
        include = False
        for line in content.splitlines():
            if line.startswith("▶"):
                include = keyword in line.lower()
            if include:
                filtered.append(line)
        self.doc_text.setPlainText("\n".join(filtered) or "没有找到匹配的指令。")

    # ------------------------------------------------------------- refresh
    def _refresh_all(self) -> None:
        try:
            rescan_external_characters()
        except Exception:
            pass
        self.refresh()
        self._feedback("已刷新角色列表。")

    def refresh(self, selected_id: str | None = None) -> None:
        selected_id = selected_id or self.current_char_id
        characters = self.manager.get_all_characters()
        with QSignalBlocker(self.char_list):
            self.char_list.clear()
            selected_item = None
            for char_id, data in characters.items():
                item = QListWidgetItem(data.get("char_name") or char_id)
                item.setData(Qt.ItemDataRole.UserRole, char_id)
                self.char_list.addItem(item)
                if char_id == selected_id:
                    selected_item = item
            if selected_item is None and self.char_list.count():
                selected_item = self.char_list.item(0)
            if selected_item is not None:
                self.char_list.setCurrentItem(selected_item)
            self._filter_list(self.search_edit.text())
        current = self.char_list.currentItem()
        self.current_char_id = (
            str(current.data(Qt.ItemDataRole.UserRole)) if current is not None else ""
        )
        self._render_current()

    def _filter_list(self, text: str) -> None:
        keyword = text.strip().lower()
        for index in range(self.char_list.count()):
            item = self.char_list.item(index)
            item.setHidden(bool(keyword) and keyword not in item.text().lower())
        if self.char_list.currentItem() is not None and self.char_list.currentItem().isHidden():
            for index in range(self.char_list.count()):
                item = self.char_list.item(index)
                if not item.isHidden():
                    self.char_list.setCurrentItem(item)
                    break

    def _on_char_selected(self, current, _previous) -> None:
        self.current_char_id = (
            str(current.data(Qt.ItemDataRole.UserRole)) if current is not None else ""
        )
        self._render_current()

    def _reload_combo_options(self) -> None:
        with QSignalBlocker(self.combo_select):
            self.combo_select.clear()
            for name, impl_id in character_impl_options():
                self.combo_select.addItem(name, userData=impl_id)
            self.combo_select.setCurrentIndex(-1)
            self.combo_select.setEditText("")

    def _render_current(self, *, refresh_features: bool = True) -> None:
        info = self.manager.get_character_info_by_id(self.current_char_id) if self.current_char_id else None
        has_character = info is not None
        if not has_character:
            self.current_char_id = ""
            self.current_char_name = ""
        else:
            self.current_char_name = str(info.get("char_name") or "")
        self.delete_button.setEnabled(has_character)
        self.rename_button.setVisible(has_character)
        self.title_label.setText(
            self.current_char_name if has_character else "请在左侧选择一个角色以管理特征和出招表"
        )
        self.subtitle.setVisible(not has_character)
        self.subtitle.setText(
            "暂无角色档案。请先在「队伍管理」扫描队伍并关联特征，或点击左上角「新增角色」。"
            if self.char_list.count() == 0
            else "选择一个角色后可查看特征图、绑定内置/外置出招表或编写文本出招表。"
        )
        self._reload_combo_options()
        combo_id = str(info.get("impl_id") or "") if has_character else ""
        with QSignalBlocker(self.combo_select):
            if combo_id:
                index = self.combo_select.findData(combo_id)
                if index >= 0:
                    self.combo_select.setCurrentIndex(index)
                    self.combo_select.setEditText(self.combo_select.itemText(index))
                else:
                    self.combo_select.setCurrentIndex(-1)
                    self.combo_select.setEditText(combo_id)
            else:
                self.combo_select.setCurrentIndex(-1)
                self.combo_select.setEditText("")
        self.combo_select.setEnabled(has_character)
        self._render_combo_state(combo_id, has_character)
        if refresh_features:
            self._render_features(info.get("feature_ids", []) if has_character else [])

    def _render_features(self, feature_ids) -> None:
        while self.feature_grid.count():
            item = self.feature_grid.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        if not feature_ids:
            hint = QLabel("暂无特征图。可在「队伍管理」扫描队伍后点击「关联特征 / 加入特征」。")
            hint.setObjectName("hint")
            self.feature_grid.addWidget(hint, 0, 0)
            return
        for index, fid in enumerate(feature_ids):
            image, _w, _h = self.manager.load_feature_image(fid)
            if image is None:
                continue
            card = NteFeatureCard(fid, image)
            card.delete_requested.connect(self._delete_feature)
            self.feature_grid.addWidget(card, index // 5, index % 5)

    def _render_combo_state(self, combo_id: str, has_character: bool) -> None:
        current_text = self.combo_select.currentText().strip()
        bound_id = str(
            self.manager.get_character_impl_id_by_id(self.current_char_id) or ""
        ) if has_character else ""
        self.unbind_button.setEnabled(bool(bound_id))
        self.delete_combo_button.setEnabled(False)
        self.combo_text.setReadOnly(True)
        self.combo_text.setEnabled(True)
        self.apply_button.setEnabled(False)
        self.combo_hint.setText("")
        if not has_character:
            self.combo_text.setPlainText("请先选择或新增一个角色。")
            self.combo_text.setEnabled(False)
            return
        if not combo_id and not current_text:
            self.combo_text.setPlainText(
                "当前未绑定任何出招表。\n遇到此角色将默认使用基础通用脚本（BaseChar）。"
            )
            return
        if combo_id and self.manager.is_builtin_impl(combo_id):
            source = self.manager.get_builtin_impl_source(combo_id)
            self.combo_text.setPlainText(source or "无法读取内置角色代码。")
            self.apply_button.setEnabled(True)
            self.combo_hint.setText("内置角色代码只读；点击「应用更改」可绑定到当前角色。")
            return
        if combo_id and self.manager.is_registered_impl(combo_id):
            source = self.manager.get_external_impl_source(combo_id)
            self.combo_text.setPlainText(source or "无法读取外置 Python 脚本。")
            self.combo_text.setReadOnly(False)
            self.apply_button.setEnabled(bool(source))
            self.combo_hint.setText("外置 Python 脚本可编辑；点击「应用更改」保存并绑定到当前角色。")
            return
        if combo_id and self.manager.is_custom_combo_exist(combo_id):
            content = self.manager.get_combo(combo_id)
            self.combo_text.setPlainText(content or "")
            self.combo_text.setReadOnly(False)
            self.apply_button.setEnabled(True)
            self.delete_combo_button.setEnabled(True)
            self.combo_hint.setText("文本出招表保存后会立即绑定到当前角色。")
            return
        # A new name typed by the user creates a text combo on apply.
        self.combo_text.clear()
        self.combo_text.setReadOnly(False)
        self.apply_button.setEnabled(True)
        self.combo_hint.setText("点击「应用更改」创建新的文本出招表并绑定到当前角色。")

    def _on_combo_text_changed(self, text: str) -> None:
        if not self.current_char_id:
            return
        combo_id = self.combo_select.current_data() if text.strip() else ""
        self._render_combo_state(combo_id, True)

    def _delete_feature(self, feature_id: str) -> None:
        if not self.current_char_id:
            return
        self.manager.remove_feature_from_character(self.current_char_id, feature_id)
        self._render_current()
        self.changed.emit()
        self._feedback("已删除特征图。")

    def _apply_combo(self) -> None:
        if not self.current_char_id:
            return
        combo_input = self.combo_select.currentText().strip()
        if not combo_input:
            self._feedback("请输入或选择出招表。")
            return
        combo_id = self.combo_select.current_data()
        source = self.combo_text.toPlainText()
        content = source.strip()
        is_builtin = bool(combo_id and self.manager.is_builtin_impl(combo_id))
        is_external = bool(
            combo_id and self.manager.is_registered_impl(combo_id) and not is_builtin
        )
        if is_builtin:
            self.manager.update_character(self.current_char_id, self.current_char_name, combo_id)
            label = impl_display_name(combo_id, self.manager)
        elif is_external:
            ok, error = self.manager.update_external_impl_source(combo_id, source)
            if not ok:
                QMessageBox.warning(self, "外置代码应用失败", error or "保存失败。")
                return
            self.manager.update_character(self.current_char_id, self.current_char_name, combo_id)
            label = impl_display_name(combo_id, self.manager)
        else:
            from nte_combat.char.custom.CustomChar import CustomChar

            valid, error = CustomChar.validate_combo_syntax(content)
            if not valid:
                QMessageBox.warning(self, "出招表语法错误", error or "出招表语法错误。")
                return
            if combo_id:
                if not self.manager.update_combo(combo_id, content):
                    self._feedback("出招表保存失败。")
                    return
            else:
                combo_id = self.manager.add_combo(combo_input, content)
                if not combo_id:
                    self._feedback("出招表名称无效，保存失败。")
                    return
            self.manager.update_character(self.current_char_id, self.current_char_name, combo_id)
            label = self.manager.get_impl_name(combo_id, with_source_prefix=False) or combo_input
        self._render_current(refresh_features=False)
        self.changed.emit()
        self._feedback(f"保存成功：{label} 已绑定到「{self.current_char_name}」。")

    def _unbind_combo(self) -> None:
        if not self.current_char_id:
            return
        self.manager.update_character(self.current_char_id, impl_id="")
        self._render_current(refresh_features=False)
        self.changed.emit()
        self._feedback(f"已解除「{self.current_char_name}」的出招表绑定。")

    def _delete_combo(self) -> None:
        combo_id = self.combo_select.current_data()
        if not combo_id or self.manager.is_registered_impl(combo_id):
            return
        if not self.manager.is_custom_combo_exist(combo_id):
            return
        name = self.manager.get_impl_name(combo_id, with_source_prefix=False) or combo_id
        if (
            QMessageBox.question(
                self,
                "删除出招表",
                f"删除出招表「{name}」？绑定它的角色将解除绑定。",
            )
            != QMessageBox.Yes
        ):
            return
        self.manager.delete_combo(combo_id)
        for char_id, data in self.manager.get_all_characters().items():
            if data.get("impl_id") == combo_id:
                self.manager.update_character(char_id, impl_id="")
        self._render_current(refresh_features=False)
        self.changed.emit()
        self._feedback(f"已删除出招表：{name}。")

    # --------------------------------------------------------- char actions
    def _new_character(self) -> None:
        dialog = NteNewCharacterDialog(self.manager, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.char_id:
            return
        self.refresh(dialog.char_id)
        self.changed.emit()
        self._feedback("已新增角色。")

    def _delete_character(self) -> None:
        if not self.current_char_id:
            return
        name = self.current_char_name or self.current_char_id
        if (
            QMessageBox.question(
                self,
                "删除角色",
                f"删除「{name}」及其关联的特征图？",
            )
            != QMessageBox.Yes
        ):
            return
        self.manager.delete_character(self.current_char_id)
        self.current_char_id = ""
        self.refresh()
        self.changed.emit()
        self._feedback(f"已删除角色：{name}。")

    def _rename_character(self) -> None:
        if not self.current_char_id:
            return
        old_name = self.current_char_name
        new_name, ok = QInputDialog.getText(self, "重命名角色", "角色名称：", text=old_name)
        new_name = (new_name or "").strip()
        if not ok or not new_name or new_name == old_name:
            return
        if any(
            data.get("char_name") == new_name
            for cid, data in self.manager.get_all_characters().items()
            if cid != self.current_char_id
        ):
            QMessageBox.warning(self, "重命名失败", "角色名称已存在。")
            return
        if not self.manager.update_character(self.current_char_id, char_name=new_name):
            QMessageBox.warning(self, "重命名失败", "角色名称无效或已存在。")
            return
        self.refresh(self.current_char_id)
        self.changed.emit()
        self._feedback(f"角色已重命名为：{new_name}。")

    def _open_data_manager(self) -> None:
        dialog = NteCharacterDataDialog(self.data_action_requested.emit, self)
        dialog.exec()


class NteTeamSlotCard(QFrame):
    """Compact portrait result card used by the team scan section."""

    def __init__(self, index: int, manager, page, parent=None):
        super().__init__(parent)
        self.index = index
        self.manager = manager
        self.page = page
        self.current_mat = None
        self.current_w = 0
        self.current_h = 0
        self.match_char_id = ""
        self.confidence = None
        self.setObjectName("panel")
        self.setMinimumHeight(158)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        header = QHBoxLayout()
        title = QLabel(f"{index + 1} 号位")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.relink_button = QPushButton("不是该角色?")
        self.relink_button.setObjectName("ghost")
        set_themed_style(self.relink_button, "QPushButton { padding: 2px 6px; font-size: 11px; }")
        self.relink_button.clicked.connect(lambda: self.page._relink_slot(self))
        self.relink_button.hide()
        header.addWidget(self.relink_button)
        layout.addLayout(header)
        body = QHBoxLayout()
        body.setSpacing(8)
        self.image_label = QLabel()
        self.image_label.setFixedSize(82, 82)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_themed_style(self.image_label,
            f"QLabel {{ background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: 10px;"
            " color: #8A8474; font-size: 11px; }"
        )
        self.image_label.setText("无画面")
        body.addWidget(self.image_label)
        info = QVBoxLayout()
        info.setSpacing(4)
        self.status = QLabel("等待扫描...")
        self.status.setObjectName("hint")
        self.status.setWordWrap(True)
        info.addWidget(self.status)
        self.action_button = QPushButton("关联特征")
        self.action_button.clicked.connect(lambda: self.page._slot_action(self))
        self.action_button.hide()
        info.addWidget(self.action_button)
        info.addStretch(1)
        body.addLayout(info, 1)
        layout.addLayout(body)

    def show_empty(self, text: str = "等待扫描...") -> None:
        self.current_mat = None
        self.current_w = 0
        self.current_h = 0
        self.match_char_id = ""
        self.confidence = None
        self.image_label.clear()
        self.image_label.setText("无画面")
        self.status.setText(text)
        self.action_button.hide()
        self.relink_button.hide()

    def update_result(self, image, width, height, char_id, confidence) -> None:
        self.current_mat = image
        self.current_w = int(width)
        self.current_h = int(height)
        self.match_char_id = str(char_id or "")
        self.confidence = confidence
        if image is not None and getattr(image, "size", 0) > 0:
            self.image_label.setPixmap(_cv_to_pixmap(image, 78))
            self.image_label.setText("")
        else:
            self.image_label.clear()
            self.image_label.setText("无画面")
        if self.match_char_id:
            info = self.manager.get_character_info_by_id(self.match_char_id)
            display_name = (
                str(info.get("char_name") or self.match_char_id)
                if info is not None
                else self.match_char_id
            )
            status = f"匹配成功: {display_name}"
            if confidence is not None:
                status += f"\n置信度: {confidence:.2f}"
            self.status.setText(status)
            if confidence is not None and confidence > 0.95:
                self.action_button.setText("特征已加入")
                self.action_button.setEnabled(False)
            else:
                self.action_button.setText("加入特征")
                self.action_button.setEnabled(True)
            self.action_button.show()
            self.relink_button.show()
        elif image is not None:
            status = "未能识别该特征"
            if confidence is not None:
                status += f"\n置信度: {confidence:.2f}"
            self.status.setText(status)
            self.action_button.setText("关联特征")
            self.action_button.setEnabled(True)
            self.action_button.show()
            self.relink_button.hide()
        else:
            self.show_empty("未获取到特征")


class NtePresetSlotRow(QWidget):
    changed = Signal(int)

    def __init__(self, index: int, manager, parent=None):
        super().__init__(parent)
        self.index = index
        self.manager = manager
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = QLabel(f"{index + 1} 号位")
        label.setObjectName("sectionTitle")
        layout.addWidget(label)
        self.char_combo = NteSearchableCombo(self)
        self.char_combo.set_placeholder("输入或选择角色")
        self.combo_list = NteSearchableCombo(self)
        self.combo_list.set_placeholder("输入或选择出招表")
        layout.addWidget(self.char_combo)
        layout.addWidget(self.combo_list)
        self.char_combo.currentTextChanged.connect(self._on_char_changed)
        self.combo_list.currentTextChanged.connect(self._emit_changed)
        self.reload_options()

    def _selected_char_id(self) -> str:
        return self.char_combo.current_data()

    def _selected_combo_id(self) -> str:
        return self.combo_list.current_data()

    def _set_combo_by_id(self, combo_id: str) -> None:
        self.combo_list.set_by_data(combo_id)

    def _on_char_changed(self, _text: str) -> None:
        if self._loading:
            return
        char_info = self.manager.get_character_info_by_id(self._selected_char_id())
        if char_info is not None and not self._selected_combo_id():
            with QSignalBlocker(self.combo_list):
                self._set_combo_by_id(str(char_info.get("impl_id") or ""))
        self.changed.emit(self.index)

    def _emit_changed(self, _text: str) -> None:
        if not self._loading:
            self.changed.emit(self.index)

    def reload_options(self) -> None:
        char_id, combo_id = self.get_data()
        self._loading = True
        with QSignalBlocker(self.char_combo), QSignalBlocker(self.combo_list):
            self.char_combo.clear()
            self.char_combo.addItem("（未指定角色）", userData="")
            for item_id, data in self.manager.get_all_characters().items():
                self.char_combo.addItem(str(data.get("char_name") or item_id), userData=item_id)
            self.combo_list.clear()
            self.combo_list.addItem("（保持原出招表）", userData="")
            for name, impl_id in character_impl_options():
                self.combo_list.addItem(name, userData=impl_id)
            self.set_data(char_id, combo_id)
        self._loading = False

    def set_data(self, char_id: str, combo_id: str) -> None:
        self._loading = True
        with QSignalBlocker(self.char_combo), QSignalBlocker(self.combo_list):
            if char_id:
                index = self.char_combo.findData(char_id)
                if index >= 0:
                    self.char_combo.setCurrentIndex(index)
                    self.char_combo.setEditText(self.char_combo.itemText(index))
                else:
                    self._set_blank(self.char_combo, "（未指定角色）")
            else:
                self._set_blank(self.char_combo, "（未指定角色）")
            if combo_id:
                index = self.combo_list.findData(combo_id)
                if index >= 0:
                    self.combo_list.setCurrentIndex(index)
                    self.combo_list.setEditText(self.combo_list.itemText(index))
                else:
                    self._set_blank(self.combo_list, "（保持原出招表）")
            else:
                self._set_blank(self.combo_list, "（保持原出招表）")
        self._loading = False

    @staticmethod
    def _set_blank(combo: QComboBox, label: str) -> None:
        combo.setCurrentIndex(0)
        combo.setEditText(label)

    def get_data(self) -> tuple[str, str]:
        return self._selected_char_id(), self._selected_combo_id()

    def set_editor_enabled(self, enabled: bool) -> None:
        self.char_combo.setEnabled(enabled)
        self.combo_list.setEnabled(enabled)


class NteTeamManagerPage(QWidget):
    """队伍管理：扫描当前队伍、关联特征、维护并固定队伍方案。"""

    changed = Signal()
    data_action_requested = Signal(str)

    def __init__(self, manager, feedback, parent=None):
        super().__init__(parent)
        self.manager = manager
        self._feedback = feedback
        self.last_scan_results: list[dict] = []
        self.current_preset_id = ""
        self._loading_preset = False
        self._workshop_workers: list = []
        self._active_workshop_dialog = None
        self.slot_cards: list[NteTeamSlotCard] = []
        self.preset_rows: list[NtePresetSlotRow] = []
        self._build_ui()
        self.refresh(refresh_options=True)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        scan_header = QHBoxLayout()
        scan_title = QLabel("队伍识别")
        scan_title.setObjectName("sectionTitle")
        scan_header.addWidget(scan_title)
        scan_hint = QLabel("扫描当前队伍并关联角色特征；使用固定队伍方案时无需扫描。")
        scan_hint.setObjectName("hint")
        scan_header.addWidget(scan_hint)
        scan_header.addStretch(1)
        self.scan_button = QPushButton("扫描队伍")
        self.scan_button.setObjectName("start")
        self.scan_button.clicked.connect(self._scan_team)
        scan_header.addWidget(self.scan_button)
        root.addLayout(scan_header)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(10)
        for index in range(TEAM_SLOT_COUNT):
            card = NteTeamSlotCard(index, self.manager, self)
            self.slot_cards.append(card)
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        preset_header = QHBoxLayout()
        preset_title = QLabel("队伍方案")
        preset_title.setObjectName("sectionTitle")
        preset_header.addWidget(preset_title)
        self.auto_match = QCheckBox("自动匹配方案")
        self.auto_match.setToolTip("开启会取消固定队伍。再次固定方案会关闭自动匹配。")
        self.auto_match.clicked.connect(self._toggle_auto_match)
        preset_header.addWidget(self.auto_match)
        preset_hint = QLabel("全队成员一致即可匹配，顺序不限。未匹配时使用角色默认出招表。")
        preset_hint.setWordWrap(True)
        preset_hint.setObjectName("hint")
        preset_header.addWidget(preset_hint)
        preset_header.addStretch(1)
        root.addLayout(preset_header)

        content = QHBoxLayout()
        content.setSpacing(14)
        left = QFrame()
        left.setObjectName("panel")
        left.setFixedWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 14)
        left_layout.setSpacing(8)
        list_header = QHBoxLayout()
        list_title = QLabel("方案列表")
        list_title.setObjectName("sectionTitle")
        list_header.addWidget(list_title)
        list_header.addStretch(1)
        self.new_preset_button = QPushButton("+ 新增")
        self.new_preset_button.setToolTip("新建队伍方案")
        self.new_preset_button.setFixedHeight(28)
        set_themed_style(self.new_preset_button,
            f"QPushButton {{ padding: 2px 10px; font-weight: 600; color: {TEXT}; }}"
        )
        self.new_preset_button.clicked.connect(self._create_preset)
        list_header.addWidget(self.new_preset_button)
        self.delete_preset_button = QPushButton("删除")
        self.delete_preset_button.setFixedHeight(28)
        set_themed_style(self.delete_preset_button,
            f"QPushButton {{ padding: 2px 10px; color: {TEXT_SECONDARY}; }}"
        )
        self.delete_preset_button.clicked.connect(self._delete_preset)
        list_header.addWidget(self.delete_preset_button)
        left_layout.addLayout(list_header)
        self.preset_search = QLineEdit()
        self.preset_search.setPlaceholderText("搜索方案")
        self.preset_search.setAccessibleName("搜索方案")
        self.preset_search.setClearButtonEnabled(True)
        self.preset_search.textChanged.connect(self._filter_presets)
        left_layout.addWidget(self.preset_search)
        self.preset_list = QListWidget()
        self.preset_list.currentItemChanged.connect(self._on_preset_selected)
        left_layout.addWidget(self.preset_list, 1)
        content.addWidget(left)

        right = QVBoxLayout()
        right.setSpacing(10)
        command_bar = QFrame()
        command_bar.setObjectName("panel")
        command_layout = QHBoxLayout(command_bar)
        command_layout.setContentsMargins(10, 8, 10, 8)
        command_layout.setSpacing(8)
        self.add_character_button = QPushButton("新增角色")
        self.add_character_button.clicked.connect(self._add_character)
        command_layout.addWidget(self.add_character_button)
        self.fill_scan_button = QPushButton("填入扫描")
        self.fill_scan_button.clicked.connect(self._fill_from_scan)
        command_layout.addWidget(self.fill_scan_button)
        self.fixed_button = QPushButton("固定")
        self.fixed_button.setCheckable(True)
        self.fixed_button.clicked.connect(self._toggle_fixed)
        command_layout.addWidget(self.fixed_button)
        self.apply_button = QPushButton("应用方案")
        self.apply_button.clicked.connect(self._apply_preset)
        command_layout.addWidget(self.apply_button)
        command_layout.addStretch(1)
        self.import_button = QPushButton("导入")
        self.import_button.clicked.connect(self._import_package)
        command_layout.addWidget(self.import_button)
        self.export_button = QPushButton("导出")
        self.export_button.clicked.connect(self._export_package)
        command_layout.addWidget(self.export_button)
        self.workshop_button = QPushButton("工坊")
        self.workshop_button.clicked.connect(self.open_workshop)
        command_layout.addWidget(self.workshop_button)
        self.upload_button = QPushButton("上传")
        self.upload_button.clicked.connect(self._open_workshop_upload)
        command_layout.addWidget(self.upload_button)
        right.addWidget(command_bar)

        editor = QFrame()
        editor.setObjectName("panel")
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(14, 12, 14, 12)
        editor_layout.setSpacing(8)
        editor_header = QHBoxLayout()
        self.preset_name_label = QLabel("未选择方案")
        self.preset_name_label.setObjectName("sectionTitle")
        editor_header.addWidget(self.preset_name_label, 1)
        self.rename_preset_button = QPushButton("重命名")
        self.rename_preset_button.setObjectName("ghost")
        self.rename_preset_button.clicked.connect(self._rename_preset)
        editor_header.addWidget(self.rename_preset_button)
        editor_layout.addLayout(editor_header)
        editor_hint = QLabel(
            "方案中的 1~4 号位用于「固定」功能；只填出招表也可按号位固定角色。"
        )
        editor_hint.setObjectName("hint")
        editor_hint.setWordWrap(True)
        editor_layout.addWidget(editor_hint)
        slot_grid = QGridLayout()
        slot_grid.setHorizontalSpacing(18)
        slot_grid.setVerticalSpacing(10)
        for index in range(TEAM_SLOT_COUNT):
            row = NtePresetSlotRow(index, self.manager)
            row.changed.connect(self._on_slot_changed)
            self.preset_rows.append(row)
            slot_grid.addWidget(row, index // 2, index % 2)
        editor_layout.addLayout(slot_grid)
        bottom_hint = QLabel(
            "点击「应用方案」可更新方案中各角色绑定的出招表（未指定出招表则保持原配置）。"
            "点击「固定」将关闭自动匹配，直接按号位使用此阵容。"
        )
        bottom_hint.setObjectName("hint")
        bottom_hint.setWordWrap(True)
        editor_layout.addWidget(bottom_hint)
        right.addWidget(editor, 1)
        content.addLayout(right, 1)
        root.addLayout(content, 1)

    # ------------------------------------------------------------ helpers
    def _current_preset(self) -> dict | None:
        return next(
            (p for p in self.manager.get_team_presets() if p.get("id") == self.current_preset_id),
            None,
        )

    def _reload_slot_options(self) -> None:
        for row in self.preset_rows:
            row.reload_options()

    def refresh(self, selected_id: str | None = None, *, refresh_options: bool = True) -> None:
        if refresh_options:
            self._reload_slot_options()
        presets = self.manager.get_team_presets()
        with QSignalBlocker(self.auto_match):
            self.auto_match.setChecked(bool(self.manager.get_team_selection()["auto_match"]))
        if selected_id is None:
            selected_id = self.current_preset_id
            if not any(p.get("id") == selected_id for p in presets):
                fixed_preset = next((p for p in presets if p.get("is_fixed")), None)
                selected_id = (
                    str(fixed_preset.get("id"))
                    if fixed_preset is not None
                    else (str(presets[0].get("id")) if presets else "")
                )
        with QSignalBlocker(self.preset_list):
            self.preset_list.clear()
            selected_item = None
            for preset in presets:
                name = str(preset.get("name") or "")
                text = f"★ 固定 · {name}" if preset.get("is_fixed") else name
                item = QListWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, preset.get("id"))
                self.preset_list.addItem(item)
                if preset.get("id") == selected_id:
                    selected_item = item
            if selected_item is not None:
                self.preset_list.setCurrentItem(selected_item)
            elif self.preset_list.count():
                self.preset_list.setCurrentRow(0)
                selected_item = self.preset_list.item(0)
            self._filter_presets(self.preset_search.text())
        if selected_item is not None:
            self.current_preset_id = str(selected_item.data(Qt.ItemDataRole.UserRole) or "")
        else:
            self.current_preset_id = ""
        self._render_current_preset()

    def _filter_presets(self, text: str) -> None:
        keyword = text.strip().lower()
        for index in range(self.preset_list.count()):
            item = self.preset_list.item(index)
            item.setHidden(bool(keyword) and keyword not in item.text().lower())

    def _render_current_preset(self) -> None:
        preset = self._current_preset()
        self._loading_preset = True
        enabled = preset is not None
        for row in self.preset_rows:
            row.set_editor_enabled(enabled)
        self.apply_button.setEnabled(enabled)
        self.fixed_button.setEnabled(enabled)
        self.rename_preset_button.setEnabled(enabled)
        self.delete_preset_button.setEnabled(enabled)
        self.fill_scan_button.setEnabled(enabled and bool(self.last_scan_results))
        if not enabled:
            self.preset_name_label.setText("未选择方案")
            self.fixed_button.setChecked(False)
            for row in self.preset_rows:
                row.set_data("", "")
        else:
            self.preset_name_label.setText(str(preset.get("name") or ""))
            self.fixed_button.setChecked(bool(preset.get("is_fixed")))
            slots = preset.get("slots") or []
            for index, row in enumerate(self.preset_rows):
                slot = slots[index] if index < len(slots) and isinstance(slots[index], dict) else {}
                row.set_data(str(slot.get("char_id") or ""), str(slot.get("impl_id") or ""))
        self._loading_preset = False

    def _on_preset_selected(self, current, _previous) -> None:
        self.current_preset_id = (
            str(current.data(Qt.ItemDataRole.UserRole) or "") if current is not None else ""
        )
        self._render_current_preset()

    # ----------------------------------------------------------- operations
    def _on_slot_changed(self, _index: int) -> None:
        if self._loading_preset or not self.current_preset_id:
            return
        slots = [
            {"char_id": char_id, "impl_id": impl_id}
            for char_id, impl_id in (row.get_data() for row in self.preset_rows)
        ]
        if not self.manager.update_team_preset(self.current_preset_id, slots=slots):
            self._feedback("方案中不能重复选择角色。")
            self._render_current_preset()
            return
        self._render_current_preset()

    def _create_preset(self) -> None:
        preset = self.manager.create_team_preset("新建方案")
        self.refresh(str(preset.get("id") or ""))
        self._feedback("已新建队伍方案。")

    def _rename_preset(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        old_name = str(preset.get("name") or "")
        new_name, ok = QInputDialog.getText(self, "重命名方案", "方案名称：", text=old_name)
        new_name = (new_name or "").strip()
        if not ok or not new_name or new_name == old_name:
            return
        if not self.manager.update_team_preset(self.current_preset_id, name=new_name):
            QMessageBox.warning(self, "重命名失败", "方案名称重复或内容无效。")
            return
        self.refresh(self.current_preset_id)
        self._feedback(f"方案已重命名为：{new_name}。")

    def _delete_preset(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        name = str(preset.get("name") or "")
        if (
            QMessageBox.question(self, "删除方案", f"删除队伍方案「{name}」？")
            != QMessageBox.Yes
        ):
            return
        self.manager.delete_team_preset(self.current_preset_id)
        self.current_preset_id = ""
        self.refresh()
        self._feedback(f"已删除方案：{name}。")

    def _add_character(self) -> None:
        dialog = NteNewCharacterDialog(self.manager, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.char_id:
            return
        self.refresh(refresh_options=True)
        self.changed.emit()
        self._feedback("已新增角色。")

    def _apply_preset(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        applied = self.manager.apply_team_preset(self.current_preset_id)
        if applied is None:
            return
        self.refresh(self.current_preset_id, refresh_options=True)
        self.changed.emit()
        self._feedback(f"已更新 {len(applied)} 位角色的出招表。")

    def _toggle_auto_match(self, enabled: bool) -> None:
        try:
            self.manager.set_auto_match_team(enabled)
        except OSError as exc:
            self._feedback(f"保存自动匹配设置失败：{exc}")
        else:
            self._feedback("已开启自动匹配，取消固定队伍。" if enabled else "已关闭自动匹配。")
        self.refresh(self.current_preset_id, refresh_options=False)

    def _toggle_fixed(self) -> None:
        try:
            self._save_fixed()
        except OSError as exc:
            self.refresh(self.current_preset_id, refresh_options=False)
            self._feedback(f"保存固定队伍失败：{exc}")

    def _save_fixed(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        if preset.get("is_fixed"):
            self.manager.clear_fixed_team_preset()
            self.refresh(self.current_preset_id)
            self._feedback("已取消固定队伍；下次战斗将使用特征自动识别。")
            return
        applied = self.manager.apply_team_preset(self.current_preset_id, fixed=True)
        if applied is None:
            return
        self.refresh(self.current_preset_id, refresh_options=True)
        self.changed.emit()
        self._feedback("已固定当前方案，自动战斗将直接按号位加载角色。")

    def _fill_from_scan(self) -> None:
        preset = self._current_preset()
        if preset is None:
            return
        if not self.last_scan_results:
            self._feedback("请先点击「扫描队伍」。")
            return
        slots = [dict(slot) for slot in (preset.get("slots") or [])]
        while len(slots) < TEAM_SLOT_COUNT:
            slots.append({"char_id": "", "impl_id": ""})
        filled = 0
        for result in self.last_scan_results:
            index = int(result.get("index", -1))
            char_id = str(result.get("char_id") or "")
            if not (0 <= index < TEAM_SLOT_COUNT) or not char_id or slots[index].get("char_id"):
                continue
            info = self.manager.get_character_info_by_id(char_id)
            if info is None:
                continue
            slots[index]["char_id"] = char_id
            if not slots[index].get("impl_id"):
                slots[index]["impl_id"] = str(info.get("impl_id") or "")
            filled += 1
        if not filled:
            self._feedback("没有可填入的角色。")
            return
        if not self.manager.update_team_preset(self.current_preset_id, slots=slots):
            self._feedback("方案中不能重复选择角色。")
            return
        self.refresh(self.current_preset_id)
        self._feedback(f"已填入 {filled} 个角色。")

    # -------------------------------------------------------------- workshop
    @staticmethod
    def _workshop_error_text(error) -> str:
        try:
            from nte_combat.ui.features.characters.workshop_dialog import workshop_error_text

            return workshop_error_text(error, lambda text: str(text))
        except Exception:
            return str(error) or error.__class__.__name__

    def open_workshop(self) -> None:
        try:
            from nte_combat.ui.features.characters.workshop_dialog import WorkshopDialog
            from nte_combat.ui.foundation.dialogs import exec_owned_dialog

            repository = workshop_repository()
            service = workshop_service(self.manager)
            dialog = WorkshopDialog(repository, self.window(), service=service)
            self._active_workshop_dialog = dialog
            dialog.import_requested.connect(self._on_workshop_import_requested)
            dialog.packages_updated.connect(self._on_workshop_packages_updated)
            try:
                with exec_owned_dialog(dialog, owner=self):
                    pass
            finally:
                self._active_workshop_dialog = None
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            QMessageBox.warning(self, "工坊", f"打开工坊失败：{self._workshop_error_text(error)}")

    def _on_workshop_packages_updated(self) -> None:
        self.refresh(refresh_options=True)
        self.changed.emit()
        self._feedback("工坊方案已更新。")

    def _on_workshop_import_requested(self, entry, source) -> None:
        from nte_combat.ui.features.characters.workshop_dialog import BackgroundCall

        repository = workshop_repository()
        service = workshop_service(self.manager)
        self._feedback(f"正在下载工坊方案：{entry.package.name}…")
        worker = BackgroundCall(
            lambda: service.load_archive(repository.download_archive(source, entry)), self
        )
        self._workshop_workers.append(worker)

        def finished(contents):
            if worker in self._workshop_workers:
                self._workshop_workers.remove(worker)
            self._show_workshop_import(contents, entry.filename, service)
            worker.deleteLater()

        def failed(error):
            if worker in self._workshop_workers:
                self._workshop_workers.remove(worker)
            QMessageBox.warning(
                self, "工坊导入失败", self._workshop_error_text(error)
            )
            worker.deleteLater()

        worker.succeeded.connect(finished)
        worker.failed.connect(failed)
        worker.start()

    def _show_workshop_import(self, contents, filename: str, service) -> None:
        from nte_combat.ui.features.characters.workshop_dialog import PackageImportDialog
        from nte_combat.ui.foundation.dialogs import exec_owned_dialog

        dialog = PackageImportDialog(
            contents.package,
            filename,
            self.window(),
            directory_exists=self.manager.external_directory_exists,
        )
        with exec_owned_dialog(dialog, owner=self) as accepted:
            if not accepted:
                return
            preset_name, directory = dialog.installation()
        try:
            imported = service.install_contents(contents, preset_name, directory)
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            QMessageBox.warning(
                self, "工坊导入失败", self._workshop_error_text(error)
            )
            return
        self.refresh(imported.preset_id, refresh_options=True)
        self.changed.emit()
        self._feedback(f"已从工坊导入方案：{imported.preset_name}。")
        active_dialog = getattr(self, "_active_workshop_dialog", None)
        if active_dialog is not None:
            active_dialog.reload_catalog()

    def _import_package(self) -> None:
        from nte_combat.ui.features.characters.safety_dialog import confirm_external_code_import

        if not confirm_external_code_import(self):
            return
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "导入工坊方案",
            "",
            "工坊方案 (*.zip);;所有文件 (*)",
        )
        if not path:
            return
        service = workshop_service(self.manager)
        try:
            contents = service.load_archive(Path(path))
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            QMessageBox.warning(
                self, "工坊导入失败", self._workshop_error_text(error)
            )
            return
        self._show_workshop_import(contents, Path(path).name, service)

    def _export_slots(self, preset: dict) -> list:
        from nte_combat.char.core.CharRegistry import char_registry
        from nte_combat.char.workshop.models import PackageSlot

        slots: list = []
        for index, raw_slot in enumerate(preset.get("slots") or []):
            impl_id = str(raw_slot.get("impl_id") or "").strip() if isinstance(raw_slot, dict) else ""
            if not impl_id:
                continue
            entry = char_registry.get(impl_id)
            if entry is None:
                continue
            display = {"zh_CN": entry.cn_name, "en_US": entry.en_name}
            if entry.source == "builtin":
                slots.append(PackageSlot(index, "builtin", display, impl_id=impl_id))
            elif entry.source == "external":
                file_name = f"{impl_id.rsplit('/', 1)[-1]}.py"
                slots.append(
                    PackageSlot(
                        index,
                        "external",
                        display,
                        file_name=file_name,
                        class_name=entry.char_cls.__name__,
                    )
                )
        return slots

    def _export_package(self) -> None:
        from nte_combat.char.workshop.archive import default_archive_name
        from nte_combat.char.workshop.models import TeamPackage
        from nte_combat.ui.features.characters.workshop_dialog import PackageMetadataDialog
        from nte_combat.ui.foundation.dialogs import exec_owned_dialog

        preset = self._current_preset()
        if preset is None:
            self._feedback("请先选择一个队伍方案。")
            return
        slots = self._export_slots(preset)
        if not slots:
            QMessageBox.warning(self, "无法导出", "当前方案没有可导出的出招表。")
            return
        defaults = TeamPackage(str(preset.get("name") or ""), "", "", "1.0.0", ())
        defaults = replace(defaults, slots=tuple(slots))
        dialog = PackageMetadataDialog(
            defaults, self.window(), repository=workshop_repository()
        )
        with exec_owned_dialog(dialog, owner=self) as accepted:
            if not accepted:
                return
            package = replace(dialog.package(), slots=tuple(slots))
        path, _selected = QFileDialog.getSaveFileName(
            self,
            "导出社区方案",
            default_archive_name(package),
            "ZIP (*.zip);;所有文件 (*)",
        )
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            workshop_service(self.manager).export_preset(
                self.current_preset_id, package, Path(path)
            )
        except Exception as error:  # noqa: BLE001 - shown in the dialog
            QMessageBox.warning(self, "导出失败", self._workshop_error_text(error))
            return
        self._feedback(f"工坊方案已导出：{Path(path).name}")

    @staticmethod
    def _open_workshop_upload() -> None:
        QDesktopServices.openUrl(QUrl(WORKSHOP_UPLOAD_URL))

    # -------------------------------------------------------------- scanning
    def _reset_scan_button(self) -> None:
        self.scan_button.setEnabled(True)
        self.scan_button.setText("扫描队伍")

    def _scan_team(self) -> None:
        if getattr(self, "_scan_worker", None) is not None:
            return
        game = get_game("nte")
        window = find_game_window(game)
        if window is None:
            QMessageBox.warning(self, "队伍识别", "没有找到异环窗口，请先启动游戏并进入大世界。")
            return
        from nte_combat.ui.features.characters.workshop_dialog import BackgroundCall

        manager = self.manager

        def action():
            capture, _backend = create_capture(window, screen=game.screen)
            try:
                frame = capture.grab()
            finally:
                capture.close()
            if frame is None:
                raise RuntimeError("截图失败")
            height, width = frame.shape[:2]
            first_crop = _slot_crop(frame, 0)
            if first_crop is None:
                raise RuntimeError("未获取到队伍头像区域")
            adapter = _MatchTaskAdapter(width, height, first_crop.shape[1], first_crop.shape[0])
            results: list[dict] = []
            for index in range(TEAM_SLOT_COUNT):
                crop = _slot_crop(frame, index)
                if crop is None:
                    continue
                matched, char_id, sim = manager.match_feature(adapter, crop)
                results.append(
                    {
                        "index": index,
                        "image": crop,
                        "width": width,
                        "height": height,
                        "char_id": char_id if matched else "",
                        "confidence": float(sim),
                    }
                )
            return results

        self.scan_button.setEnabled(False)
        self.scan_button.setText("扫描中...")
        worker = BackgroundCall(action, self)
        self._scan_worker = worker
        worker.succeeded.connect(self._on_scan_succeeded)
        worker.failed.connect(self._on_scan_failed)
        worker.start()

    def _on_scan_succeeded(self, results: list[dict]) -> None:
        worker = getattr(self, "_scan_worker", None)
        self._scan_worker = None
        if worker is not None:
            worker.deleteLater()
        self.last_scan_results = list(results)
        by_index = {item["index"]: item for item in results}
        for index, card in enumerate(self.slot_cards):
            result = by_index.get(index)
            if result is None:
                card.update_result(None, 0, 0, "", None)
            else:
                card.update_result(
                    result["image"],
                    result["width"],
                    result["height"],
                    result["char_id"],
                    result["confidence"],
                )
        self._render_current_preset()
        self._feedback(f"已扫描到 {len(results)} 个队伍位。")
        self._reset_scan_button()

    def _on_scan_failed(self, error: object) -> None:
        worker = getattr(self, "_scan_worker", None)
        self._scan_worker = None
        if worker is not None:
            worker.deleteLater()
        self._reset_scan_button()
        QMessageBox.warning(self, "队伍识别", f"扫描队伍失败：{error}")

    def _slot_action(self, card: NteTeamSlotCard) -> None:
        if card.current_mat is None:
            return
        if card.match_char_id:
            self.manager.add_feature_to_character(
                card.match_char_id,
                card.current_mat,
                width=card.current_w,
                height=card.current_h,
            )
            info = self.manager.get_character_info_by_id(card.match_char_id)
            name = str(info.get("char_name") or "") if info else card.match_char_id
            card.action_button.setText("特征已加入")
            card.action_button.setEnabled(False)
            card.relink_button.hide()
            self.changed.emit()
            self._feedback(f"已将特征加入「{name}」。")
            return
        self._relink_slot(card)

    def _relink_slot(self, card: NteTeamSlotCard) -> None:
        if card.current_mat is None:
            return
        dialog = NteAssociateFeatureDialog(
            self.manager,
            card.current_mat,
            card.current_w,
            card.current_h,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.char_id:
            return
        card.update_result(
            card.current_mat,
            card.current_w,
            card.current_h,
            dialog.char_id,
            1.0,
        )
        info = self.manager.get_character_info_by_id(dialog.char_id)
        name = str(info.get("char_name") or dialog.char_id) if info else dialog.char_id
        self.changed.emit()
        self._feedback(f"已关联角色特征：{name}。")


class NteCharacterCenterPanel(QWidget):
    """异环（NTE）· 角色中心独立页签，内含角色管理与队伍管理。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.game_key = "nte"
        self.manager = character_manager()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("角色中心")
        title.setObjectName("sectionTitle")
        header.addWidget(title)
        hint = QLabel("为异环自动战斗配置角色资料、特征识别、出招表和固定队伍方案。")
        hint.setObjectName("hint")
        header.addWidget(hint)
        header.addStretch(1)
        layout.addLayout(header)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: list[QPushButton] = []
        for index, label in enumerate(("角色管理", "队伍管理")):
            button = QPushButton(label)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tab_group.addButton(button, index)
            self.tab_buttons.append(button)
            tab_row.addWidget(button)
        self.tab_buttons[0].setChecked(True)
        self.tab_group.idClicked.connect(self._show_subtab)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)

        self.stack = QTabWidget()
        self.stack.setDocumentMode(True)
        self.stack.tabBar().hide()
        set_themed_style(self.stack, "QTabWidget::pane { border: none; background: transparent; }")
        self.char_page = NteCharManagerPage(self.manager, self._feedback)
        self.team_page = NteTeamManagerPage(self.manager, self._feedback)
        self.char_page.changed.connect(lambda: self.team_page.refresh(refresh_options=True))
        self.team_page.changed.connect(lambda: self.char_page.refresh())
        self.char_page.data_action_requested.connect(self._handle_data_action)
        self.team_page.data_action_requested.connect(self._handle_data_action)
        self.char_page.workshop_requested.connect(self.team_page.open_workshop)
        for page in (self.char_page, self.team_page):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.stack.addTab(scroll, "")
        layout.addWidget(self.stack, 1)

        self.feedback_label = QLabel("角色中心配置会立即保存，自动战斗启动时自动读取。")
        self.feedback_label.setObjectName("hint")
        self.feedback_label.setWordWrap(True)
        layout.addWidget(self.feedback_label)

    def _show_subtab(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
        for button_index, button in enumerate(self.tab_buttons):
            button.setChecked(button_index == index)

    def _feedback(self, message: str) -> None:
        text = str(message or "").strip()
        if text:
            self.feedback_label.setText(text)

    def refresh(self) -> None:
        self.char_page.refresh()
        self.team_page.refresh(refresh_options=True)

    def _handle_data_action(self, action: str) -> None:
        if action == "open_folder":
            folder = Path(nte_asset("custom_chars"))
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
            return
        if action == "import":
            path, _selected = QFileDialog.getOpenFileName(
                self,
                "导入角色中心数据",
                "",
                "角色中心数据 (*.zip);;所有文件 (*)",
            )
            if not path:
                return
            answer = QMessageBox.question(
                self,
                "导入角色中心数据",
                "导入将覆盖当前角色中心中的角色、特征图、出招表和队伍方案；"
                "若包含外置代码，会以当前程序权限运行。是否继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
            self._run_data_worker("import", path)
            return
        if action == "export":
            path, _selected = QFileDialog.getSaveFileName(
                self,
                "导出角色中心数据",
                "角色中心数据.zip",
                "角色中心数据 (*.zip);;所有文件 (*)",
            )
            if not path:
                return
            if not path.lower().endswith(".zip"):
                path += ".zip"
            self._run_data_worker("export", path)

    def _run_data_worker(self, action: str, path: str) -> None:
        if getattr(self, "_data_worker", None) is not None:
            return
        from nte_combat.ui.features.characters.workshop_dialog import BackgroundCall

        if action == "import":
            self._feedback("正在导入角色中心数据…")

            def work():
                return import_character_center_data(path)
        else:
            self._feedback("正在导出角色中心数据…")

            def work():
                return export_character_center_data(path)

        worker = BackgroundCall(work, self)
        self._data_worker = worker
        self._data_action = action
        self._data_path = path
        worker.succeeded.connect(self._on_data_succeeded)
        worker.failed.connect(self._on_data_failed)
        worker.start()

    def _on_data_succeeded(self, result) -> None:
        worker = getattr(self, "_data_worker", None)
        action = getattr(self, "_data_action", "")
        path = getattr(self, "_data_path", "")
        self._data_worker = None
        if worker is not None:
            worker.deleteLater()
        if action == "import":
            self.refresh()
            self._feedback(f"导入成功：已导入 {result} 个文件。")
        elif result:
            self._feedback(f"导出完成：{path}")
        else:
            self._feedback("没有可导出的角色中心数据。")

    def _on_data_failed(self, error: object) -> None:
        worker = getattr(self, "_data_worker", None)
        action = getattr(self, "_data_action", "")
        self._data_worker = None
        if worker is not None:
            worker.deleteLater()
        if action == "import":
            QMessageBox.warning(self, "导入失败", f"角色中心数据导入失败：{error}")
        else:
            QMessageBox.warning(self, "导出失败", f"角色中心数据导出失败：{error}")
