"""异环（NTE）· 周常任务页面。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...ui_common import WeeklyTasksPage
from ..settings import (
    NteSettings,
    load_settings as load_nte_settings,
    save_settings as save_nte_settings,
)


class NteWeeklyPage(WeeklyTasksPage):
    """异环（NTE）· 周常任务页，沿用统一的任务列表与设置布局。"""

    game_key = "nte"
    TASKS = (
        ("nte_fishing", "异环-钓鱼", "自动前往钓鱼点并完成抛竿、控条与补饵。"),
        (
            "nte_volleyball",
            "异环-排球之星",
            "自动进入周常联赛、选择球员并开始比赛，支持自动追球。",
        ),
        (
            "nte_volleyball_energy",
            "异环-排球清活力",
            "进入新秀赛事「热身时间 01」，反复比赛清空右上角活力。",
        ),
        (
            "nte_trackless",
            "异环-轨外之境",
            "从大世界进入轨外之境环线，按预设编队连续挑战未满星站点。",
        ),
        (
            "nte_fish_frenzy",
            "异环-渔获大作战",
            "在渔获大作战 NPC 旁启动，只刷等级不自动卖鱼，运行到手动停止。",
        ),
    )
    TASK_PAGE = {
        "nte_fishing": 0,
        "nte_volleyball": 1,
        "nte_volleyball_energy": 2,
        "nte_trackless": 3,
        "nte_fish_frenzy": 4,
    }

    def _build_settings_page(self, key: str) -> QWidget:
        builders = {
            "nte_fishing": self._build_fishing_page,
            "nte_volleyball": self._build_volleyball_page,
            "nte_volleyball_energy": self._build_volleyball_energy_page,
            "nte_trackless": self._build_trackless_page,
            "nte_fish_frenzy": self._build_fish_frenzy_page,
        }
        return builders[key]()

    def _build_fishing_page(self) -> QWidget:
        settings = load_nte_settings()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.fishing_casts = QSpinBox()
        self.fishing_casts.setRange(0, 999)
        self.fishing_casts.setValue(int(settings.fishing_casts))
        layout.addWidget(
            self._setting_row("循环次数", "设置为 0 时一直运行。", self.fishing_casts)
        )

        self.fishing_control = QComboBox()
        self.fishing_control.addItem("长按", "hold")
        self.fishing_control.addItem("点按", "tap")
        self.fishing_control.setCurrentIndex(
            max(0, self.fishing_control.findData(settings.fishing_control_mode))
        )
        layout.addWidget(
            self._setting_row(
                "控条模式",
                "长按：平滑流畅，易过冲\n点按：安全较慢，防过冲",
                self.fishing_control,
            )
        )

        self.fishing_auto_bait = QCheckBox()
        self.fishing_auto_bait.setChecked(bool(settings.fishing_auto_bait))
        layout.addWidget(
            self._setting_row(
                "自动补饵卖鱼",
                "抛竿失败时，补充默认鱼饵、出售鱼获后重试。",
                self.fishing_auto_bait,
            )
        )

        self.fishing_exit = QCheckBox()
        self.fishing_exit.setChecked(bool(settings.fishing_exit_after))
        layout.addWidget(
            self._setting_row("完成后退出", "任务结束后关闭异环游戏。", self.fishing_exit)
        )
        layout.addStretch(1)

        self.fishing_casts.valueChanged.connect(self._save)
        self.fishing_control.currentIndexChanged.connect(self._save)
        self.fishing_auto_bait.toggled.connect(self._save)
        self.fishing_exit.toggled.connect(self._save)
        return page

    def _build_volleyball_page(self) -> QWidget:
        settings = load_nte_settings()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.volleyball_mode = QComboBox()
        self.volleyball_mode.addItem("自动周赛", "wc")
        self.volleyball_mode.addItem("测试（只执行比赛内操作）", "test")
        if settings.volleyball_mode not in {"wc", "test"}:
            settings.volleyball_mode = "wc"
        self.volleyball_mode.setCurrentIndex(
            max(0, self.volleyball_mode.findData(settings.volleyball_mode))
        )
        layout.addWidget(self._setting_row("模式", "", self.volleyball_mode))

        note = QLabel(
            "自动周赛可从大世界或比赛界面启动，任务会自动进入周常联赛、选球员并开始比赛；"
            "使用前请在游戏内关闭自动扣球。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        note.setMinimumWidth(320)
        note.setMaximumWidth(620)
        layout.addWidget(self._setting_row("启动位置", "完整原版周赛流程。", note))

        self.volleyball_minutes = QDoubleSpinBox()
        self.volleyball_minutes.setRange(1.0, 9999.0)
        self.volleyball_minutes.setDecimals(0)
        self.volleyball_minutes.setSuffix(" 分钟")
        self.volleyball_minutes.setValue(float(settings.volleyball_minutes))
        self.volleyball_minutes.valueChanged.connect(self._save)
        layout.addWidget(
            self._setting_row(
                "单次时长",
                "周赛完成或界面空闲 30 秒会提前结束；这里是最长运行时间。",
                self.volleyball_minutes,
            )
        )
        self.volleyball_auto_chase = QCheckBox()
        self.volleyball_auto_chase.setChecked(bool(settings.volleyball_auto_chase))
        self.volleyball_auto_chase.toggled.connect(self._save)
        layout.addWidget(
            self._setting_row(
                "自动追球",
                "开启后每局开始会把游戏切到前台调整视角，并自动追踪落点、接球与扣球；"
                "关闭后周赛只自动发球和扣球，刷经验和自动闯关仍会自动接球/传球。",
                self.volleyball_auto_chase,
            )
        )
        layout.addStretch(1)
        self.volleyball_mode.currentIndexChanged.connect(self._save)
        return page

    def _build_volleyball_energy_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        mode = QLabel("清活力（固定）")
        mode_row = self._setting_row(
            "模式",
            "只运行新秀赛事「热身时间 01」，不显示周赛和测试模式。",
            mode,
        )
        layout.addWidget(mode_row)

        rules = QLabel(
            "自动读取右上角第一个活力计数，胜利每场按 40 计算，失败按 0 计算。"
            "目标场次按「开始活力 ÷ 40」向上取整；结算出现「都市活力不足」立即完成。"
        )
        rules.setWordWrap(True)
        rules_row = self._setting_row("清活力规则", "本任务没有额外参数。", rules)
        rules.setMinimumWidth(320)
        rules.setMaximumWidth(620)
        layout.addWidget(rules_row)

        note = QLabel(
            "任务会反复进入新秀赛事「热身时间 01」，直到读图确认活力为 0。"
            "除手动停止或清空活力外，遇到读图失败、点击失败或游戏退出都会自动恢复。"
        )
        note.setWordWrap(True)
        note_row = self._setting_row("运行方式", "完成后自动回到球场。", note)
        note.setMinimumWidth(320)
        note.setMaximumWidth(620)
        layout.addWidget(note_row)
        layout.addStretch(1)
        return page

    def _build_trackless_page(self) -> QWidget:
        settings = load_nte_settings()
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.trackless_route = QComboBox()
        self.trackless_route.addItem("限时环线", "限时环线")
        self.trackless_route.addItem("节理环线", "节理环线")
        self.trackless_route.setCurrentIndex(
            max(0, self.trackless_route.findData(settings.trackless_route))
        )
        layout.addWidget(
            self._setting_row(
                "目标路线",
                "默认限时环线；尚未解锁时请选择节理环线（全日路线）。",
                self.trackless_route,
            )
        )

        self.trackless_auto_start = QCheckBox()
        self.trackless_auto_start.setChecked(bool(settings.trackless_auto_start))
        layout.addWidget(
            self._setting_row(
                "从最低未满星站开始",
                "开启时忽略起始站序，从第一个未满三星的站点开始挑战。",
                self.trackless_auto_start,
            )
        )

        self.trackless_start_station = QSpinBox()
        self.trackless_start_station.setRange(1, 12)
        self.trackless_start_station.setValue(int(settings.trackless_start_station))
        layout.addWidget(
            self._setting_row(
                "起始站序",
                "关闭自动选站时从第几站开始（1 为始发站）。",
                self.trackless_start_station,
            )
        )

        self.trackless_station_count = QSpinBox()
        self.trackless_station_count.setRange(1, 12)
        self.trackless_station_count.setValue(int(settings.trackless_station_count))
        layout.addWidget(
            self._setting_row(
                "连打站数",
                "从起始站开始连续挑战的站数（12 为打到最后一站）。",
                self.trackless_station_count,
            )
        )

        self.trackless_upper_team = QSpinBox()
        self.trackless_upper_team.setRange(1, 4)
        self.trackless_upper_team.setValue(int(settings.trackless_upper_team))
        layout.addWidget(
            self._setting_row(
                "上行线预设队伍",
                "游戏内「预设编队」列表从上到下第 1–4 项。",
                self.trackless_upper_team,
            )
        )

        self.trackless_lower_team = QSpinBox()
        self.trackless_lower_team.setRange(1, 4)
        self.trackless_lower_team.setValue(int(settings.trackless_lower_team))
        layout.addWidget(
            self._setting_row(
                "下行线预设队伍",
                "游戏内「预设编队」列表从上到下第 1–4 项。",
                self.trackless_lower_team,
            )
        )

        self.trackless_claim_reward = QCheckBox()
        self.trackless_claim_reward.setChecked(bool(settings.trackless_claim_reward))
        layout.addWidget(
            self._setting_row(
                "满星后自动领取奖励",
                "路线满星时在路线图自动打开累计奖励面板并逐项领取。",
                self.trackless_claim_reward,
            )
        )
        layout.addStretch(1)

        self.trackless_route.currentIndexChanged.connect(self._save)
        self.trackless_auto_start.toggled.connect(self._save)
        self.trackless_start_station.valueChanged.connect(self._save)
        self.trackless_station_count.valueChanged.connect(self._save)
        self.trackless_upper_team.valueChanged.connect(self._save)
        self.trackless_lower_team.valueChanged.connect(self._save)
        self.trackless_claim_reward.toggled.connect(self._save)
        return page

    def _build_fish_frenzy_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        note = QLabel(
            "在游戏内渔获大作战可进行 NPC 交互的位置启动任务；任务会自动交互并持续刷取等级，"
            "不自动卖鱼，运行到手动停止。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        note.setMinimumWidth(320)
        note.setMaximumWidth(620)
        layout.addWidget(self._setting_row("启动位置", "本任务没有额外参数。", note))
        layout.addStretch(1)
        return page

    def _save(self, *_args) -> None:
        settings = load_nte_settings()
        settings.fishing_casts = int(self.fishing_casts.value())
        settings.fishing_control_mode = self.fishing_control.currentData()
        settings.fishing_auto_bait = self.fishing_auto_bait.isChecked()
        settings.fishing_exit_after = self.fishing_exit.isChecked()
        settings.volleyball_mode = self.volleyball_mode.currentData()
        settings.volleyball_minutes = float(self.volleyball_minutes.value())
        settings.volleyball_auto_chase = self.volleyball_auto_chase.isChecked()
        settings.trackless_route = self.trackless_route.currentData() or "限时环线"
        settings.trackless_auto_start = self.trackless_auto_start.isChecked()
        settings.trackless_start_station = int(self.trackless_start_station.value())
        settings.trackless_station_count = int(self.trackless_station_count.value())
        settings.trackless_upper_team = int(self.trackless_upper_team.value())
        settings.trackless_lower_team = int(self.trackless_lower_team.value())
        settings.trackless_claim_reward = self.trackless_claim_reward.isChecked()
        try:
            save_nte_settings(settings)
        except (OSError, ValueError) as exc:
            self.append_log(f"异环设置未保存：{exc}")

    def _reset_task(self, key: str) -> None:
        defaults = NteSettings()
        if key == "nte_fishing":
            self.fishing_casts.setValue(int(defaults.fishing_casts))
            self.fishing_control.setCurrentIndex(
                max(0, self.fishing_control.findData(defaults.fishing_control_mode))
            )
            self.fishing_auto_bait.setChecked(bool(defaults.fishing_auto_bait))
            self.fishing_exit.setChecked(False)
        elif key == "nte_volleyball":
            self.volleyball_mode.setCurrentIndex(
                max(0, self.volleyball_mode.findData(defaults.volleyball_mode))
            )
            self.volleyball_minutes.setValue(float(defaults.volleyball_minutes))
            self.volleyball_auto_chase.setChecked(bool(defaults.volleyball_auto_chase))
        elif key == "nte_trackless":
            self.trackless_route.setCurrentIndex(
                max(0, self.trackless_route.findData(defaults.trackless_route))
            )
            self.trackless_auto_start.setChecked(bool(defaults.trackless_auto_start))
            self.trackless_start_station.setValue(int(defaults.trackless_start_station))
            self.trackless_station_count.setValue(int(defaults.trackless_station_count))
            self.trackless_upper_team.setValue(int(defaults.trackless_upper_team))
            self.trackless_lower_team.setValue(int(defaults.trackless_lower_team))
            self.trackless_claim_reward.setChecked(bool(defaults.trackless_claim_reward))
        else:
            return
        self._save()

    @property
    def exit_after_check(self):
        return self.fishing_exit if self.current_key == "nte_fishing" else self._never_exit
