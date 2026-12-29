"""关于页：项目与版本、检查更新、支持内容与爱发电支持。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import updates
from .background_task import BackgroundTask
from .modules import REGISTRY
from .ui_art import set_symbol
from .ui_library import signal_dot_pixmap
from .ui_theme import game_signal
from .version import VERSION, version_tag

AFDIAN_URL = "https://afdian.com/a/yianbu"
GITHUB_URL = updates.REPO_URL

GAME_SUPPORT = {
    "wuthering": "每日登录、月卡、体力副本、日常奖励、邮件与战令；周常乐园；融合声骸与 4C 声骸刷取。",
    "nte": "异象巡礼、异象界域、异象追猎、每日领取、一咖舍、商店购买、影院约会与羁遇赠礼；"
           "周常钓鱼、排球之星、排球清活力；角色中心自动匹配方案。",
    "dna": "云游戏运行；夜航手册、今日行程、吟游诗集与协会；周常迷津。",
    "ap": "委托每日、家园每日、每日收菜、一键家园订单与家园生产规划。",
    "sp": "重案回顾（每周）、历练、希尔伯特旅馆、咖啡工坊、城市地产、邮件、城中漫游/足迹、"
          "侦探行令、声望奖励与成就奖励。",
}

GENERAL_SUPPORT = (
    ("计划任务", "把每日入口挂到启动时间，按卡片顺序执行；支持等待上一项、补跑与一次性计划。"),
    ("运行位置", "逐游戏选择主桌面或 Windows 子会话运行；子会话不占用当前鼠标键盘。"),
    ("报告与日志", "运行报告保留截图时间线、失败分类与下一步建议；日志页集中筛选与导出。"),
    ("通知与维护", "全局快捷键、Server酱通知、配置备份与恢复、运行环境自检与多套界面主题。"),
)

MAX_NOTES_CHARS = 600


class AboutPage(QWidget):
    """关于页：版本与检查更新、支持内容、GitHub 与爱发电链接。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._check_task = None
        self._latest: dict | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(14)
        layout.addWidget(self._build_project_card())
        layout.addWidget(self._build_update_card())
        layout.addWidget(self._build_support_card())
        layout.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    # ------------------------------------------------------------ 卡片搭建
    @staticmethod
    def _card() -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("paperPanel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        return card, layout

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("daCardTitle")
        return label

    def _build_project_card(self) -> QFrame:
        card, layout = self._card()
        head = QHBoxLayout()
        head.setSpacing(12)
        emblem = QLabel()
        emblem.setFixedSize(42, 42)
        set_symbol(emblem, "brand", 42)
        head.addWidget(emblem)
        name = QLabel("GardenPilot")
        name.setObjectName("libraryName")
        head.addWidget(name)
        self.version_chip = QLabel(version_tag())
        self.version_chip.setObjectName("daChip")
        self.version_chip.setToolTip(f"当前版本 {version_tag()}")
        head.addWidget(self.version_chip)
        head.addStretch(1)
        layout.addLayout(head)
        intro = QLabel(
            "面向《鸣潮》《异环》《蓝色星原》《白银之城》Windows PC 客户端和"
            "《二重螺旋》云游戏的本地自动化工具。"
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        note = QLabel(
            "本软件免费开源。如在其他渠道被收费，请立即申请退款，并只从 GitHub Releases 下载。"
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)
        links = QHBoxLayout()
        links.setSpacing(8)
        self.github_button = QPushButton("GitHub 仓库")
        self.github_button.setObjectName("ghost")
        self.github_button.setToolTip(GITHUB_URL)
        self.github_button.clicked.connect(lambda: self._open(GITHUB_URL))
        links.addWidget(self.github_button)
        self.afdian_button = QPushButton("爱发电支持")
        self.afdian_button.setObjectName("ghost")
        self.afdian_button.setToolTip(AFDIAN_URL)
        self.afdian_button.clicked.connect(lambda: self._open(AFDIAN_URL))
        links.addWidget(self.afdian_button)
        self.afdian_link = QLabel(f"爱发电：{AFDIAN_URL}")
        self.afdian_link.setObjectName("paperHint")
        self.afdian_link.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        links.addWidget(self.afdian_link, 0, Qt.AlignmentFlag.AlignVCenter)
        links.addStretch(1)
        layout.addLayout(links)
        return card

    def _build_update_card(self) -> QFrame:
        card, layout = self._card()
        layout.addWidget(self._heading("检查更新"))
        row = QHBoxLayout()
        row.setSpacing(10)
        self.current_label = QLabel(f"当前版本 {version_tag()}")
        row.addWidget(self.current_label)
        row.addStretch(1)
        self.release_button = QPushButton("打开发布页")
        self.release_button.setObjectName("paperLink")
        self.release_button.setToolTip(updates.RELEASES_URL)
        self.release_button.clicked.connect(self._open_release)
        self.release_button.setVisible(False)
        row.addWidget(self.release_button)
        self.check_button = QPushButton("检查更新")
        self.check_button.setObjectName("start")
        self.check_button.clicked.connect(self.check_updates)
        row.addWidget(self.check_button)
        layout.addLayout(row)
        self.update_status = QLabel("点击「检查更新」查询 GitHub Releases 上的最新版本。")
        self.update_status.setObjectName("paperHint")
        self.update_status.setWordWrap(True)
        self.update_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.update_status)
        self.release_notes = QLabel("")
        self.release_notes.setObjectName("hint")
        self.release_notes.setWordWrap(True)
        self.release_notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.release_notes.setVisible(False)
        layout.addWidget(self.release_notes)
        return card

    def _build_support_card(self) -> QFrame:
        card, layout = self._card()
        layout.addWidget(self._heading("支持内容"))
        intro = QLabel("支持以下游戏与常用桌面功能：")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        games = QVBoxLayout()
        games.setSpacing(10)
        for module in REGISTRY.modules:
            games.addLayout(self._game_block(module))
        layout.addLayout(games)
        rule = QFrame()
        rule.setObjectName("paperRule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        for index, (title, detail) in enumerate(GENERAL_SUPPORT):
            name = QLabel(title)
            name.setObjectName("settingTitle")
            name.setMinimumWidth(78)
            grid.addWidget(name, index, 0, Qt.AlignmentFlag.AlignTop)
            body = QLabel(detail)
            body.setWordWrap(True)
            grid.addWidget(body, index, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        return card

    @staticmethod
    def _game_block(module) -> QVBoxLayout:
        block = QVBoxLayout()
        block.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(7)
        marker = QLabel()
        marker.setFixedSize(10, 10)
        marker.setPixmap(signal_dot_pixmap(game_signal(module.key)))
        marker.setToolTip(module.profile.name)
        top.addWidget(marker)
        name = QLabel(module.profile.name)
        name.setObjectName("settingTitle")
        top.addWidget(name)
        top.addStretch(1)
        block.addLayout(top)
        detail = GAME_SUPPORT.get(module.key) or module.profile.subtitle or ""
        body = QLabel(detail)
        body.setWordWrap(True)
        body.setContentsMargins(17, 0, 0, 0)
        block.addWidget(body)
        return block

    # ------------------------------------------------------------ 操作
    @staticmethod
    def _open(url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))

    def _open_release(self) -> None:
        url = updates.RELEASES_URL
        if self._latest and str(self._latest.get("url") or "").startswith(updates.RELEASES_URL):
            url = str(self._latest["url"])
        self._open(url)

    def check_updates(self) -> None:
        """后台检查 GitHub Releases 最新版本，结果回到界面线程显示。"""
        if self._check_task is not None:
            return
        self.check_button.setEnabled(False)
        self.release_button.setVisible(False)
        self.release_notes.setVisible(False)
        self.update_status.setText("正在检查更新…")
        task = BackgroundTask(self)
        self._check_task = task
        task.start(
            lambda _log: updates.check_for_update(VERSION),
            on_result=self._on_update_result,
            on_error=self._on_update_error,
        )

    def _on_update_result(self, result) -> None:
        self._check_task = None
        self.check_button.setEnabled(True)
        self.apply_update_result(result)

    def _on_update_error(self, message: str) -> None:
        self._check_task = None
        self.check_button.setEnabled(True)
        self.apply_update_error(message)

    def apply_update_error(self, message: str) -> None:
        self._latest = None
        self.release_button.setVisible(False)
        self.release_notes.setVisible(False)
        self.update_status.setText(f"检查更新失败：{message}")

    def apply_update_result(self, result: dict) -> None:
        """显示检查结果（异步回调与离线测试共用）。"""
        self._latest = dict(result or {})
        status = str(self._latest.get("status") or "")
        latest = str(self._latest.get("tag") or self._latest.get("version") or "")
        if status != "available":
            self.release_button.setVisible(False)
            self.release_notes.setVisible(False)
            self.update_status.setText(f"已是最新版本 {version_tag()}。")
            return
        self.update_status.setText(
            f"发现新版本 {latest}（当前 {version_tag()}），可前往发布页下载。"
        )
        self.release_button.setVisible(True)
        title = str(self._latest.get("name") or "").strip()
        notes = str(self._latest.get("notes") or "").strip()
        parts = []
        if title and title not in (latest, latest.lstrip("v")):
            parts.append(title)
        if notes:
            parts.append(notes)
        text = "\n".join(parts)
        if len(text) > MAX_NOTES_CHARS:
            text = text[: MAX_NOTES_CHARS - 1] + "…"
        self.release_notes.setText(text)
        self.release_notes.setVisible(bool(text))
