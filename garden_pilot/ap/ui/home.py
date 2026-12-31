"""蓝色星原（AP）· 家园每日页面（参照 ok-ap 家园每日：买种子 / 调整耕作小屋 / 家园订单 / 制作 / 出售）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import TaskLogPanel, append_log_line, repolish, setting_row
from .. import home_catalog
from ..settings import (
    CROP_KEYS,
    DEFAULT_HOME_CROP_RATIOS,
    MAX_HOME_QUANTITY,
    MINUTES_PER_DAY,
    SEED_KEYS,
    load_settings,
    save_settings,
)

TAB_LABELS: tuple[tuple[str, str], ...] = (
    ("seeds", "1  买种子"),
    ("farm", "2  调整耕作小屋"),
    ("orders", "3  家园订单"),
    ("craft", "4  制作"),
    ("sell", "5  出售"),
)


def _icon_label(path, size: int = 30) -> QLabel:
    label = QLabel()
    label.setFixedSize(size, size)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if path is not None:
        pixmap = QPixmap(str(path))
        if not pixmap.isNull():
            label.setPixmap(
                pixmap.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
    return label


def _quantity_spin(value: int, name: str, *, upper: int = MAX_HOME_QUANTITY, width: int = 96) -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(0, upper)
    spin.setValue(int(value))
    spin.setFixedWidth(width)
    spin.setAccessibleName(name)
    spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return spin


class _ItemPicker(QWidget):
    """可输入搜索的物品选择框（中文或数字子串匹配，选中后才可添加）。"""

    selection_changed = Signal(object)

    def __init__(self, placeholder: str, parent=None) -> None:
        super().__init__(parent)
        self._items: list[home_catalog.HomeItem] = []
        self._key: int | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.combo.setMaxVisibleItems(16)
        self.combo.setIconSize(QSize(20, 20))
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo.setMinimumWidth(200)
        line = self.combo.lineEdit()
        if line is not None:
            line.setPlaceholderText(placeholder)
            line.setClearButtonEnabled(True)
            line.setAccessibleName(placeholder)
        layout.addWidget(self.combo, 1)
        self.combo.editTextChanged.connect(self._on_text)
        self.combo.currentIndexChanged.connect(self._on_index)

    def items(self) -> list[home_catalog.HomeItem]:
        return list(self._items)

    def selected_key(self) -> int | None:
        return self._key

    def set_items(self, items: list[home_catalog.HomeItem]) -> None:
        self._items = list(items)
        self.combo.blockSignals(True)
        self.combo.clear()
        for item in self._items:
            icon = QIcon(str(item.icon)) if item.icon is not None else QIcon()
            self.combo.addItem(icon, item.label, item.key)
        self.combo.setCurrentIndex(-1)
        self.combo.setEditText("")
        self.combo.blockSignals(False)
        completer = QCompleter(self.combo.model(), self.combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        completer.setMaxVisibleItems(12)
        self.combo.setCompleter(completer)
        self._set_key(None)

    def set_text(self, text: str) -> None:
        self.combo.setEditText(text)

    def clear_selection(self) -> None:
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(-1)
        self.combo.setEditText("")
        self.combo.blockSignals(False)
        self._set_key(None)

    def _set_key(self, key: int | None) -> None:
        if key == self._key:
            return
        self._key = key
        self.selection_changed.emit(key)

    def _match_text(self, text: str) -> int | None:
        normalized = text.strip().casefold()
        if not normalized:
            return None
        for item in self._items:
            if item.label.casefold() == normalized:
                return item.key
        return None

    def _on_text(self, text: str) -> None:
        self._set_key(self._match_text(text))

    def _on_index(self, index: int) -> None:
        if index < 0:
            self._set_key(None)
            return
        self._set_key(self.combo.itemData(index))


class ApHomePage(QWidget):
    """蓝色星原（AP）· 家园每日设置与运行页。"""

    run_requested = Signal(object)
    stop_requested = Signal(object)
    snapshot_requested = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.game_key = "ap"
        self.last_frame = None
        self.settings = load_settings()
        self._run_key = "ap_home_daily"
        self._loading = True
        self._grids: list[tuple[QGridLayout, list[QWidget], int, int]] = []
        self._craft_rows: list[tuple[int, QSpinBox]] = []
        self._sale_items: list[int] = []

        self.ocr_check = QCheckBox()
        self.ocr_check.setChecked(False)
        self.ocr_check.setVisible(False)
        self.foreground_check = QCheckBox()
        self.foreground_check.setChecked(False)
        self.foreground_check.setVisible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("家园每日")
        title.setObjectName("sectionTitle")
        titles.addWidget(title)
        hint = QLabel(
            "家园每日先收菜，再按设置买种子、调整小屋和下单。"
            "运行「制作出售」按清单开工（只做不领，成品在下次收菜时顺带领取）。更改自动保存。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        titles.addWidget(hint)
        header.addLayout(titles, 1)

        self.start_button = QPushButton("运行家园每日")
        self.start_button.setObjectName("start")
        self.start_button.setMinimumHeight(40)
        self.start_button.clicked.connect(self._run_home_daily)
        header.addWidget(self.start_button)
        self.production_button = QPushButton("制作出售")
        self.production_button.setObjectName("start")
        self.production_button.setMinimumHeight(40)
        self.production_button.setToolTip(
            "只做不领：按制作清单安排开工，不等新批次完工；成品留到下次家园每日收菜时顺带领取，"
            "已完工的出售清单与到点的定时出售也在这里处理。"
        )
        self.production_button.clicked.connect(self._run_production)
        header.addWidget(self.production_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stop")
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(lambda: self.stop_requested.emit(self))
        header.addWidget(self.stop_button)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setObjectName("apHomeTabs")
        self.tabs.tabBar().setExpanding(False)
        self.tabs.addTab(self._build_seeds_page(), TAB_LABELS[0][1])
        self.tabs.addTab(self._build_farm_page(), TAB_LABELS[1][1])
        self.tabs.addTab(self._build_orders_page(), TAB_LABELS[2][1])
        self.tabs.addTab(self._build_craft_page(), TAB_LABELS[3][1])
        self.tabs.addTab(self._build_sell_page(), TAB_LABELS[4][1])
        layout.addWidget(self.tabs, 1)

        log_group = TaskLogPanel()
        self.status_label = log_group.status
        self.log_view = log_group.view
        layout.addWidget(log_group)

        self._connect_signals()
        self._load_into_widgets()
        self._loading = False
        self._sync_controls()

    # ── 页面构建 ────────────────────────────────────────
    @staticmethod
    def _scroll_page(container: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(4, 10, 8, 12)
        holder_layout.setSpacing(12)
        holder_layout.addWidget(container)
        holder_layout.addStretch(1)
        scroll.setWidget(holder)
        scroll.viewport().setObjectName("apHomeViewport")
        return scroll

    @staticmethod
    def _section(title: str, hint: str = "") -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = QLabel(title)
        label.setObjectName("settingTitle")
        layout.addWidget(label)
        if hint:
            hint_label = QLabel(hint)
            hint_label.setObjectName("hint")
            hint_label.setWordWrap(True)
            layout.addWidget(hint_label)
        return layout

    def _page_card(self) -> tuple[QWidget, QVBoxLayout]:
        card = QWidget()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(12)
        return card, card_layout

    def _switch_row(self, title: str, hint: str, check: QCheckBox, *, indent: bool = False) -> QFrame:
        margins = (32, 9, 14, 9) if indent else (14, 9, 14, 9)
        return setting_row(title, hint, check, margins=margins, min_width=80, max_width=120)

    def _build_seeds_page(self) -> QScrollArea:
        card, layout = self._page_card()
        self.auto_buy_seeds = QCheckBox()
        self.auto_buy_seeds.setAccessibleName("自动买种子")
        layout.addWidget(
            self._switch_row(
                "买种子",
                "合计背包和耕作小屋的一星或无星种子。低于上限就按 MAX 买满当天余量，买后可能超过上限。",
                self.auto_buy_seeds,
            )
        )
        layout.addLayout(self._section("库存上限"))
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        layout.addLayout(grid)
        self.seed_limits: dict[str, QSpinBox] = {}
        cards: list[QWidget] = []
        for name, icon in home_catalog.seed_options():
            frame = QFrame()
            frame.setObjectName("panel")
            row = QHBoxLayout(frame)
            row.setContentsMargins(12, 8, 12, 8)
            row.setSpacing(10)
            row.addWidget(_icon_label(icon))
            label = QLabel(name)
            label.setWordWrap(True)
            row.addWidget(label, 1)
            spin = _quantity_spin(self.settings.home_seed_limits.get(name, 0), name)
            row.addWidget(spin)
            self.seed_limits[name] = spin
            cards.append(frame)
        self._grids.append((grid, cards, 260, 3))
        return self._scroll_page(card)

    def _build_farm_page(self) -> QScrollArea:
        card, layout = self._page_card()
        self.adjust_farm = QCheckBox()
        self.adjust_farm.setAccessibleName("调整耕作小屋")
        layout.addWidget(
            self._switch_row(
                "调整耕作小屋",
                "汇总背包中各星级的产物，按「库存 ÷ 比例」由缺到足轮选最多 12 格种子"
                "（更缺且数量不少于当前项的优先入选），再按更缺、同种数量多、同量高星排序配置。",
                self.adjust_farm,
            )
        )
        heading = QHBoxLayout()
        heading.setContentsMargins(0, 0, 0, 0)
        heading.setSpacing(8)
        ratio_title = QLabel("产物比例")
        ratio_title.setObjectName("settingTitle")
        heading.addWidget(ratio_title)
        heading.addStretch(1)
        self.reset_ratios_button = QPushButton("恢复默认")
        self.reset_ratios_button.setObjectName("daLink")
        self.reset_ratios_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_ratios_button.setFlat(True)
        self.reset_ratios_button.setAccessibleName("恢复默认产物比例")
        self.reset_ratios_button.setToolTip("把各作物的产物比例恢复为默认配置。")
        self.reset_ratios_button.clicked.connect(self._reset_ratios)
        heading.addWidget(self.reset_ratios_button)
        layout.addLayout(heading)
        ratio_hint = QLabel("填 0 不参与种植。全部为 0 时不调整小屋。")
        ratio_hint.setObjectName("hint")
        ratio_hint.setWordWrap(True)
        layout.addWidget(ratio_hint)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        layout.addLayout(grid)
        self.crop_ratios: dict[str, QSpinBox] = {}
        cards: list[QWidget] = []
        for name, icon in home_catalog.crop_options():
            frame = QFrame()
            frame.setObjectName("panel")
            row = QHBoxLayout(frame)
            row.setContentsMargins(12, 8, 12, 8)
            row.setSpacing(10)
            row.addWidget(_icon_label(icon))
            label = QLabel(name)
            label.setWordWrap(True)
            row.addWidget(label, 1)
            spin = _quantity_spin(
                self.settings.home_crop_ratios.get(name, 0), f"{name}产物比例"
            )
            row.addWidget(spin)
            self.crop_ratios[name] = spin
            cards.append(frame)
        self.ratio_box = card
        self._grids.append((grid, cards, 260, 3))
        return self._scroll_page(card)

    def _build_orders_page(self) -> QScrollArea:
        card, layout = self._page_card()
        self.home_orders_check = QCheckBox()
        self.home_orders_check.setAccessibleName("家园订单")
        layout.addWidget(
            self._switch_row(
                "家园订单",
                "每次按当前看板重选能完成的中高级订单，替换账本中的旧订单。材料备齐后由终端交单。",
                self.home_orders_check,
            )
        )
        group = QFrame()
        group.setObjectName("panel")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(6, 4, 6, 4)
        group_layout.setSpacing(0)
        self.order_submit_normal = QCheckBox()
        group_layout.addWidget(
            self._switch_row(
                "提交普通订单",
                "只提交材料齐备的普通订单，不为普通订单补产。",
                self.order_submit_normal,
            )
        )
        self.order_refresh_insufficient = QCheckBox()
        self.order_refresh_row = self._switch_row(
            "刷新材料不足订单",
            "普通订单缺料时反复刷新，材料齐备就提交。刷新次数用完后跳过缺料订单。",
            self.order_refresh_insufficient,
            indent=True,
        )
        group_layout.addWidget(self.order_refresh_row)
        self.order_use_kiln = QCheckBox()
        group_layout.addWidget(
            self._switch_row(
                "使用元素石炉转换",
                "允许转换低阶材料，可能消耗元素微粒或星质原液。",
                self.order_use_kiln,
            )
        )
        layout.addWidget(group)
        return self._scroll_page(card)

    def _item_list(self, title: str) -> tuple[QVBoxLayout, _ItemPicker, QPushButton, QVBoxLayout]:
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(0, 0, 0, 0)
        toolbar.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("settingTitle")
        toolbar.addWidget(label)
        picker = _ItemPicker("搜索物品")
        toolbar.addWidget(picker, 1)
        add_button = QPushButton("添加物品")
        add_button.setAccessibleName(f"添加{title}物品")
        add_button.setEnabled(False)
        toolbar.addWidget(add_button)
        layout.addLayout(toolbar)
        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        layout.addLayout(rows)
        return layout, picker, add_button, rows

    def _build_craft_page(self) -> QScrollArea:
        card, layout = self._page_card()
        self.home_craft_check = QCheckBox()
        self.home_craft_check.setAccessibleName("制作")
        layout.addWidget(
            self._switch_row(
                "制作",
                "依次按 MAX 减去预留份数下单。运行「制作出售」或点击终端的「制作」开始生产；"
                "只做不领，成品在下次家园每日收菜时顺带领取。",
                self.home_craft_check,
            )
        )
        item_layout, self.craft_picker, self.craft_add_button, self.craft_rows = self._item_list("制作清单")
        layout.addLayout(item_layout)
        self.craft_box = card
        return self._scroll_page(card)

    def _build_sell_page(self) -> QScrollArea:
        card, layout = self._page_card()
        self.home_sell_check = QCheckBox()
        self.home_sell_check.setAccessibleName("出售")
        layout.addWidget(
            self._switch_row(
                "出售",
                "完工时只卖清单中选定星级的整堆物品。定时出售还会检查其他清单库存。"
                "临近周上限时自动减量，卖满后本周停止出售。",
                self.home_sell_check,
            )
        )
        group = QFrame()
        group.setObjectName("panel")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(6, 4, 6, 4)
        group_layout.setSpacing(0)
        self.sell_increased_only = QCheckBox()
        group_layout.addWidget(
            self._switch_row(
                "仅涨价时出售",
                "价格固定的物品随时出售。",
                self.sell_increased_only,
            )
        )
        self.timed_collect_sell = QCheckBox()
        group_layout.addWidget(
            self._switch_row(
                "定时收菜出售",
                "行情刷新前收菜并尝试出售一次。当天完工后已卖出过物品，就跳过本次定时收菜和出售。",
                self.timed_collect_sell,
            )
        )
        self.sell_lead_spin = _quantity_spin(
            self.settings.home_sell_lead_minutes, "提前出售分钟数", upper=MINUTES_PER_DAY, width=120
        )
        self.sell_lead_spin.setMinimum(1)
        group_layout.addWidget(
            setting_row(
                "提前出售分钟数",
                "行情按当地时间在国服 00:00、日服 01:00 刷新。",
                self.sell_lead_spin,
                min_width=120,
                max_width=160,
            )
        )
        layout.addWidget(group)
        item_layout, self.sale_picker, self.sale_add_button, self.sale_rows = self._item_list("出售清单")
        layout.addLayout(item_layout)
        self.sell_box = card
        return self._scroll_page(card)

    # ── 物品清单渲染 ────────────────────────────────────
    def _row_widget(self, key: int, *, reserve: QSpinBox | None, index: int, total: int, on_move, on_remove) -> QFrame:
        frame = QFrame()
        frame.setObjectName("panel")
        row = QHBoxLayout(frame)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(10)
        item = home_catalog.make_item(key)
        row.addWidget(_icon_label(item.icon, 32))
        label = QLabel(item.label)
        label.setObjectName("settingTitle")
        label.setWordWrap(True)
        row.addWidget(label, 1)
        if reserve is not None:
            reserve_title = QLabel("预留份数")
            reserve_title.setObjectName("hint")
            row.addWidget(reserve_title)
            row.addWidget(reserve)
        for text, tip, enabled, handler in (
            ("↑", "上移", index > 0, lambda: on_move(-1)),
            ("↓", "下移", index < total - 1, lambda: on_move(1)),
            ("×", "删除", True, on_remove),
        ):
            button = QPushButton(text)
            button.setObjectName("ghost")
            button.setFixedSize(30, 28)
            button.setToolTip(tip)
            button.setAccessibleName(tip)
            button.setEnabled(enabled)
            button.clicked.connect(handler)
            row.addWidget(button)
        return frame

    @staticmethod
    def _clear_layout(layout: QVBoxLayout) -> None:
        while (item := layout.takeAt(0)) is not None:
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _render_craft(self) -> None:
        self._clear_layout(self.craft_rows)
        rows = list(self.settings.home_craft_items.items())
        self._craft_rows = []
        for index, (key_text, reserve) in enumerate(rows):
            key = int(key_text)
            spin = _quantity_spin(reserve, f"{home_catalog.item_label(key)} 预留份数")
            spin.valueChanged.connect(self._save)
            self._craft_rows.append((key, spin))
            frame = self._row_widget(
                key,
                reserve=spin,
                index=index,
                total=len(rows),
                on_move=lambda offset, i=index: self._move_craft(i, offset),
                on_remove=lambda i=index: self._remove_craft(i),
            )
            self.craft_rows.addWidget(frame)
        self.craft_picker.set_items(home_catalog.craft_items({int(k) for k, _ in self._craft_rows}))
        self.craft_add_button.setEnabled(False)

    def _render_sale(self) -> None:
        self._clear_layout(self.sale_rows)
        self._sale_items = [int(key_text) for key_text in self.settings.home_sale_items]
        total = len(self._sale_items)
        for index, key in enumerate(self._sale_items):
            frame = self._row_widget(
                key,
                reserve=None,
                index=index,
                total=total,
                on_move=lambda offset, i=index: self._move_sale(i, offset),
                on_remove=lambda i=index: self._remove_sale(i),
            )
            self.sale_rows.addWidget(frame)
        self.sale_picker.set_items(home_catalog.sale_items(set(self._sale_items)))
        self.sale_add_button.setEnabled(False)

    # ── 数据与联动 ──────────────────────────────────────
    def _connect_signals(self) -> None:
        for check in (
            self.auto_buy_seeds,
            self.adjust_farm,
            self.home_orders_check,
            self.order_submit_normal,
            self.order_refresh_insufficient,
            self.order_use_kiln,
            self.home_craft_check,
            self.home_sell_check,
            self.sell_increased_only,
            self.timed_collect_sell,
        ):
            check.toggled.connect(self._save)
        for spin in self.seed_limits.values():
            spin.valueChanged.connect(self._save)
        for spin in self.crop_ratios.values():
            spin.valueChanged.connect(self._save)
        self.sell_lead_spin.valueChanged.connect(self._save)
        self.order_submit_normal.toggled.connect(self._sync_controls)
        self.timed_collect_sell.toggled.connect(self._sync_controls)
        for check in (
            self.auto_buy_seeds,
            self.adjust_farm,
            self.home_orders_check,
            self.home_craft_check,
            self.home_sell_check,
        ):
            check.toggled.connect(self._sync_steps)
        self.craft_picker.selection_changed.connect(
            lambda key: self.craft_add_button.setEnabled(key is not None)
        )
        self.sale_picker.selection_changed.connect(
            lambda key: self.sale_add_button.setEnabled(key is not None)
        )
        self.craft_add_button.clicked.connect(self._add_craft)
        self.sale_add_button.clicked.connect(self._add_sale)

    def _load_into_widgets(self) -> None:
        values = self.settings
        self.auto_buy_seeds.setChecked(bool(values.home_auto_buy_seeds))
        for name, spin in self.seed_limits.items():
            spin.setValue(int(values.home_seed_limits.get(name, 0)))
        self.adjust_farm.setChecked(bool(values.home_adjust_farm))
        for name, spin in self.crop_ratios.items():
            spin.setValue(int(values.home_crop_ratios.get(name, 0)))
        self.home_orders_check.setChecked(bool(values.home_orders))
        self.order_submit_normal.setChecked(bool(values.order_submit_normal))
        self.order_refresh_insufficient.setChecked(bool(values.order_refresh_insufficient))
        self.order_use_kiln.setChecked(bool(values.order_use_kiln))
        self.home_craft_check.setChecked(bool(values.home_craft))
        self.home_sell_check.setChecked(bool(values.home_sell))
        self.sell_increased_only.setChecked(bool(values.home_sell_increased_only))
        self.timed_collect_sell.setChecked(bool(values.home_timed_collect_sell))
        self.sell_lead_spin.setValue(int(values.home_sell_lead_minutes))
        self._render_craft()
        self._render_sale()

    def _sync_controls(self, *_args) -> None:
        self.order_refresh_row.setVisible(self.order_submit_normal.isChecked())
        self.sell_lead_spin.setEnabled(self.timed_collect_sell.isChecked())
        self._sync_steps()
        self._reflow()

    def _sync_steps(self, *_args) -> None:
        if self._loading:
            return
        wide = self.width() >= 620
        enabled = {
            "seeds": self.auto_buy_seeds.isChecked(),
            "farm": self.adjust_farm.isChecked(),
            "orders": self.home_orders_check.isChecked(),
            "craft": self.home_craft_check.isChecked(),
            "sell": self.home_sell_check.isChecked(),
        }
        for index, (key, label) in enumerate(TAB_LABELS):
            self.tabs.setTabText(index, label + (" ✓" if wide and enabled[key] else ""))

    def _reflow(self) -> None:
        available = max(300, self.width() - 120)
        for grid, widgets, width, maximum in self._grids:
            columns = max(1, min(maximum, available // width))
            if grid.property("columns") == columns:
                continue
            grid.setProperty("columns", columns)
            for i, widget in enumerate(widgets):
                grid.addWidget(widget, i // columns, i % columns)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reflow()
        self._sync_steps()

    def _persist(self, **overrides) -> None:
        if self._loading:
            return
        values = dict(
            home_auto_buy_seeds=self.auto_buy_seeds.isChecked(),
            home_seed_limits={name: spin.value() for name, spin in self.seed_limits.items()},
            home_adjust_farm=self.adjust_farm.isChecked(),
            home_crop_ratios={name: spin.value() for name, spin in self.crop_ratios.items()},
            home_orders=self.home_orders_check.isChecked(),
            order_submit_normal=self.order_submit_normal.isChecked(),
            order_refresh_insufficient=self.order_refresh_insufficient.isChecked(),
            order_use_kiln=self.order_use_kiln.isChecked(),
            home_craft=self.home_craft_check.isChecked(),
            home_craft_items={str(key): spin.value() for key, spin in self._craft_rows},
            home_sell=self.home_sell_check.isChecked(),
            home_sale_items=[str(key) for key in self._sale_items],
            home_sell_increased_only=self.sell_increased_only.isChecked(),
            home_timed_collect_sell=self.timed_collect_sell.isChecked(),
            home_sell_lead_minutes=self.sell_lead_spin.value(),
        )
        values.update(overrides)
        self.settings = replace(load_settings(), **values)
        save_settings(self.settings)

    def _save(self, *_args) -> None:
        self._persist()

    def _reset_ratios(self) -> None:
        for name, field in self.crop_ratios.items():
            field.blockSignals(True)
            field.setValue(DEFAULT_HOME_CROP_RATIOS.get(name, 0))
            field.blockSignals(False)
        self._persist()

    def _mutate_craft(self, mutate) -> None:
        items = dict(self.settings.home_craft_items)
        mutate(items)
        self._persist(home_craft_items=items)
        self._render_craft()

    def _add_craft(self) -> None:
        key = self.craft_picker.selected_key()
        if key is None or str(key) in self.settings.home_craft_items:
            return
        self._mutate_craft(lambda items: items.__setitem__(str(key), 0))

    def _move_craft(self, index: int, offset: int) -> None:
        def mutate(items):
            rows = list(items.items())
            if not (0 <= index < len(rows)):
                return
            target = index + offset
            if not (0 <= target < len(rows)):
                return
            entry = rows.pop(index)
            rows.insert(target, entry)
            items.clear()
            items.update(rows)

        self._mutate_craft(mutate)

    def _remove_craft(self, index: int) -> None:
        def mutate(items):
            rows = list(items.items())
            if 0 <= index < len(rows):
                rows.pop(index)
                items.clear()
                items.update(rows)

        self._mutate_craft(mutate)

    def _mutate_sale(self, mutate) -> None:
        items = list(self._sale_items)
        mutate(items)
        self._persist(home_sale_items=[str(key) for key in items])
        self._render_sale()

    def _add_sale(self) -> None:
        key = self.sale_picker.selected_key()
        if key is None or key in self._sale_items:
            return
        self._mutate_sale(lambda items: items.append(key))

    def _move_sale(self, index: int, offset: int) -> None:
        def mutate(items):
            if not (0 <= index < len(items)):
                return
            target = index + offset
            if not (0 <= target < len(items)):
                return
            entry = items.pop(index)
            items.insert(target, entry)

        self._mutate_sale(mutate)

    def _remove_sale(self, index: int) -> None:
        def mutate(items):
            if 0 <= index < len(items):
                items.pop(index)

        self._mutate_sale(mutate)

    # ── 运行接口（与主窗口约定） ────────────────────────
    def _run_home_daily(self) -> None:
        self._run_key = "ap_home_daily"
        self.run_requested.emit(self)

    def _run_production(self) -> None:
        self._run_key = "ap_home_production"
        self.run_requested.emit(self)

    def selected_keys(self) -> list[str]:
        return [self._run_key]

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, message)

    def set_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_label.setToolTip(message)

    def show_frame(self, frame) -> None:
        self.last_frame = frame

    def set_running(self, running: bool) -> None:
        running = bool(running)
        self.start_button.setEnabled(not running)
        self.production_button.setEnabled(not running)
        self.start_button.setProperty("running", running and self._run_key == "ap_home_daily")
        self.production_button.setProperty("running", running and self._run_key == "ap_home_production")
        repolish(self.start_button)
        repolish(self.production_button)
        self.stop_button.setEnabled(running)

    def refresh_task_statuses(self) -> None:
        return None
