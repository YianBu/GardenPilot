"""白银之城（SP）· 希尔伯特旅馆设置面板（周常任务页使用）。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import option_row
from ..settings import (
    HOTEL_DIFFICULTIES,
    HOTEL_LEVELS,
    HOTEL_MODE_LABELS,
    HOTEL_MODES,
    HOTEL_POLICIES,
    HOTEL_REWARD_CHOICES,
    hotel_reward_label,
    load_settings,
    parse_hotel_reward_picks,
    save_settings,
)

REWARD_PLACEHOLDER = "未选择"
REWARD_HINT = (
    "选择奖励：登记入住前在住宿激励栏打开自选入口，清空旧选择后点选这两个奖励并确认；"
    "下拉显示为「奖励名/角色名」，按所选层级列出对应奖励。未选择时跳过；"
    "辉煌岁月从难度 IV 起、窃语与秘辛与摩登时代从难度 III 起才会出现自选入口。"
)

MODE_HINTS = {
    "off": "关闭：只在周常任务页手动运行，按下方「刷取次数」「退房后领取免费奖励」「自动领取宝箱奖励」「四层速刷」设置执行；两项领奖设置在各模式下均可调整。",
    "weekly": (
        "周常：达标（功绩进度 3000 且领完每周报酬）前替代每日主任务（重案回顾/历练），"
        "每天一轮完整旅馆；达标当天回到大世界补跑常规历练（剩余 0~59 精力时不补跑），次日刷新后恢复正常每日。"
    ),
    "daily": (
        "周常+日常：达标前同「周常」；达标后每天继续跑旅馆（不打普通历练）。"
        "若配置了要打重案回顾，达标次日为「重案回顾日」，当天不打旅馆、改跑重案回顾。"
    ),
}
GUIDE_HINT = (
    "周常 / 周常+日常模式固定：每天一轮完整旅馆、关闭四层速刷、结束后退回大世界。"
    "「退房后领取旅馆免费奖励」与「自动领取 5/12、12/12 住宿激励宝箱」仍按下方勾选执行，不随模式锁定；"
    "领奖时按实时精力选倍率（≥120 双倍 120、60~119 单倍 60、不足 60 放弃，5/12 放弃后退出本局，"
    "12/12 放弃后照常退房结算）。"
)
BAILOUT_HINT = (
    "实在无法继续时自动按 Esc 点「保留进度」并退回大世界；当天改跑选定的普通历练，"
    "日常模式下第二天先续打保留的进度再开一把新的。保留进度和退回大世界都失败时判定失败并关闭白银之城客户端。"
)


class SpHotelSettings(QWidget):
    """希尔伯特旅馆设置面板。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.settings = load_settings()
        self._loading = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        hint = QLabel(
            "希尔伯特旅馆：从大世界任意位置开始，按所选层级、难度与选牌策略刷取，退房结算后退出。"
            "住宿激励宝箱始终按弹窗上的实时精力自动选倍率，不再使用固定单倍/双倍选项。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.mode = QComboBox()
        self.mode.addItems([HOTEL_MODE_LABELS[key] for key in HOTEL_MODES])
        current_mode = str(getattr(self.settings, "hotel_mode", "off") or "off").strip().lower()
        self.mode.setCurrentText(HOTEL_MODE_LABELS.get(current_mode, HOTEL_MODE_LABELS["off"]))
        layout.addWidget(option_row("旅馆模式", self.mode))

        self.mode_hint = QLabel(MODE_HINTS["off"])
        self.mode_hint.setObjectName("hint")
        self.mode_hint.setWordWrap(True)
        layout.addWidget(self.mode_hint)

        self.guide_hint = QLabel(GUIDE_HINT + BAILOUT_HINT)
        self.guide_hint.setObjectName("hint")
        self.guide_hint.setWordWrap(True)
        layout.addWidget(self.guide_hint)

        self.level = QComboBox()
        self.level.addItems(HOTEL_LEVELS)
        self.level.setCurrentText(self.settings.hotel_level)
        layout.addWidget(option_row("旅馆层级", self.level))

        self.reward_1 = QComboBox()
        self.reward_2 = QComboBox()
        self.reward_1.setObjectName("hotel_reward_1")
        self.reward_2.setObjectName("hotel_reward_2")
        layout.addWidget(option_row("选择奖励一", self.reward_1))
        layout.addWidget(option_row("选择奖励二", self.reward_2))
        self._load_rewards()
        self.reward_hint = QLabel(REWARD_HINT)
        self.reward_hint.setObjectName("hint")
        self.reward_hint.setWordWrap(True)
        layout.addWidget(self.reward_hint)

        self.difficulty = QComboBox()
        self.difficulty.addItems(HOTEL_DIFFICULTIES)
        self.difficulty.setCurrentText(self.settings.hotel_difficulty)
        layout.addWidget(option_row("旅馆难度", self.difficulty))

        self.difficulty_offset = QSpinBox()
        self.difficulty_offset.setRange(1, 4)
        self.difficulty_offset.setValue(int(self.settings.hotel_difficulty_offset))
        self.difficulty_offset.setEnabled(self.difficulty.currentText() == "最高-X")
        layout.addWidget(option_row("最高-X 降低档数", self.difficulty_offset, min_width=90, max_width=120))

        self.policy = QComboBox()
        self.policy.addItems(HOTEL_POLICIES)
        self.policy.setCurrentText(self.settings.hotel_policy_mode)
        layout.addWidget(option_row("选牌策略", self.policy))

        self.run_count = QSpinBox()
        self.run_count.setRange(1, 99)
        self.run_count.setValue(int(self.settings.hotel_run_count))
        layout.addWidget(option_row("刷取次数", self.run_count, min_width=120, max_width=150))

        self.perks = QCheckBox("每轮开打前自动点会员特权（只用会员印章）")
        self.perks.setChecked(bool(self.settings.hotel_perks))
        layout.addWidget(self.perks)

        self.free = QCheckBox("退房后领取旅馆免费奖励（每周报酬与积分兑换）")
        self.free.setChecked(bool(self.settings.hotel_free))
        layout.addWidget(self.free)

        self.claim_reward = QCheckBox("自动领取 5/12、12/12 住宿激励宝箱（按实时精力自动选单倍/双倍，消耗精力）")
        self.claim_reward.setChecked(bool(self.settings.hotel_claim_reward))
        layout.addWidget(self.claim_reward)

        self.four_floor = QCheckBox("四层速刷（第四层精英房后结束本局）")
        self.four_floor.setChecked(bool(self.settings.hotel_four_floor))
        layout.addWidget(self.four_floor)

        self.auto_roster = QCheckBox("自动选人（未配队时由程序选主控与队友）")
        self.auto_roster.setChecked(bool(self.settings.hotel_auto_roster))
        layout.addWidget(self.auto_roster)

        self.auto_register = QCheckBox("选人后自动登记入住")
        self.auto_register.setChecked(bool(self.settings.hotel_auto_register))
        layout.addWidget(self.auto_register)

        self.lineup = QLineEdit(str(self.settings.hotel_lineup or ""))
        self.lineup.setPlaceholderText("按 1~4 号位填角色名，逗号分隔；留空则自动选人")
        layout.addWidget(option_row("目标阵容", self.lineup, min_width=260, max_width=340))

        self.timeout = QSpinBox()
        self.timeout.setRange(60, 5400)
        self.timeout.setSuffix(" 秒")
        self.timeout.setValue(int(self.settings.hotel_timeout))
        layout.addWidget(option_row("总超时", self.timeout, min_width=120, max_width=150))
        layout.addStretch(1)

        self._apply_mode()
        for combo in (self.mode, self.difficulty, self.policy):
            combo.currentIndexChanged.connect(self._save)
        self.level.currentIndexChanged.connect(self._level_changed)
        self.reward_1.currentIndexChanged.connect(lambda *_: self._reward_changed(self.reward_2))
        self.reward_2.currentIndexChanged.connect(lambda *_: self._reward_changed(self.reward_1))
        self.run_count.valueChanged.connect(self._save)
        self.difficulty_offset.valueChanged.connect(self._save)
        self.timeout.valueChanged.connect(self._save)
        self.lineup.editingFinished.connect(self._save)
        for check in (self.perks, self.free, self.claim_reward, self.four_floor,
                      self.auto_roster, self.auto_register):
            check.toggled.connect(self._save)
        self._loading = False

    def _load_rewards(self) -> None:
        level = self.level.currentText()
        choices = HOTEL_REWARD_CHOICES.get(level, ())
        picks = parse_hotel_reward_picks(
            level, (getattr(self.settings, "hotel_rewards", {}) or {}).get(level, "")
        ) or ()
        for combo, index in ((self.reward_1, 0), (self.reward_2, 1)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(REWARD_PLACEHOLDER, "")
            for name in choices:
                combo.addItem(hotel_reward_label(level, name), name)
            found = combo.findData(picks[index]) if len(picks) > index else -1
            combo.setCurrentIndex(found if found >= 0 else 0)
            combo.setEnabled(bool(choices))
            combo.blockSignals(False)

    def _level_changed(self, *_args) -> None:
        self._load_rewards()
        self._save()

    def _reward_changed(self, other: QComboBox) -> None:
        if self._loading:
            return
        current = self.reward_1 if other is self.reward_2 else self.reward_2
        if current.currentData() and current.currentData() == other.currentData():
            other.blockSignals(True)
            other.setCurrentIndex(0)
            other.blockSignals(False)
        self._save()

    def _mode(self) -> str:
        label = self.mode.currentText()
        for key, text in HOTEL_MODE_LABELS.items():
            if text == label:
                return key
        return "off"

    def _set_silently(self, widget, value) -> None:
        if isinstance(widget, QCheckBox):
            if widget.isChecked() != value:
                widget.blockSignals(True)
                widget.setChecked(value)
                widget.blockSignals(False)
        elif widget.value() != value:
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)

    def _apply_mode(self) -> None:
        mode = self._mode()
        guide = mode in ("weekly", "daily")
        if guide:
            # 接管模式固定：每天一轮完整旅馆、关闭四层速刷；两项领奖开关不锁定，按勾选值执行。
            self._set_silently(self.run_count, 1)
            self._set_silently(self.four_floor, False)
        for widget in (self.run_count, self.four_floor):
            widget.setEnabled(not guide)
        self.mode_hint.setText(MODE_HINTS.get(mode, MODE_HINTS["off"]))
        self.guide_hint.setVisible(guide)

    def _save(self, *_args) -> None:
        if self._loading:
            return
        self._apply_mode()
        self.difficulty_offset.setEnabled(self.difficulty.currentText() == "最高-X")
        fresh = load_settings()
        level = self.level.currentText()
        rewards = dict(fresh.hotel_rewards or {})
        first, second = self.reward_1.currentData() or "", self.reward_2.currentData() or ""
        if (parse_hotel_reward_picks(level, f"{first},{second}") if first and second else None):
            rewards[level] = f"{first},{second}"
        else:
            rewards.pop(level, None)
        self.settings = replace(
            fresh,
            hotel_mode=self._mode(),
            hotel_level=level,
            hotel_difficulty=self.difficulty.currentText(),
            hotel_difficulty_offset=int(self.difficulty_offset.value()),
            hotel_policy_mode=self.policy.currentText(),
            hotel_run_count=int(self.run_count.value()),
            hotel_perks=self.perks.isChecked(),
            hotel_free=self.free.isChecked(),
            hotel_claim_reward=self.claim_reward.isChecked(),
            hotel_four_floor=self.four_floor.isChecked(),
            hotel_auto_roster=self.auto_roster.isChecked(),
            hotel_auto_register=self.auto_register.isChecked(),
            hotel_lineup=self.lineup.text().strip(),
            hotel_rewards=rewards,
            hotel_timeout=int(self.timeout.value()),
        )
        save_settings(self.settings)
        changed = getattr(self, "on_changed", None)
        if callable(changed):
            changed()
