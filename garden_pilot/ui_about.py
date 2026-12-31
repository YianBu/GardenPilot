"""关于页：项目与版本、检查更新、支持内容与爱发电支持。"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import updates
from .background_task import BackgroundTask
from .modules import REGISTRY
from .paths import RESOURCE_DIR
from .ui_art import ScenicStrip, set_symbol
from .ui_library import signal_dot_pixmap
from .ui_theme import ACCENT, BORDER, SURFACE_ALT, game_signal
from .version import VERSION, version_tag

AFDIAN_URL = "https://afdian.com/a/yianbu"
GITHUB_URL = updates.REPO_URL
LICENSE_GUIDE_REL = "docs/licenses.md"
LICENSE_GUIDE_PATH = RESOURCE_DIR / LICENSE_GUIDE_REL

GAME_SUPPORT = {
    "wuthering": "每日登录、月卡、体力副本、日常奖励、邮件与战令；周常乐园；融合声骸与 4C 声骸刷取。",
    "nte": "异象巡礼、异象界域、异象追猎、每日领取、一咖舍、商店购买、影院约会与羁遇赠礼；"
           "周常钓鱼、排球之星、排球清活力与轨外之境；角色中心自动匹配方案。",
    "dna": "云游戏运行；夜航手册、今日行程、吟游诗集与协会；周常迷津。",
    "ap": "委托每日、家园每日、每日收菜、制作出售与家园生产规划。",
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

    update_ready = Signal(object)
    update_failed = Signal(str)
    _update_progress = Signal(int, int)
    _update_stage = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._check_task = None
        self._update_task = None
        self._latest: dict | None = None
        self._update_target: dict | None = None
        self._prepared_plan: dict | None = None
        self._update_progress.connect(
            self._on_download_progress, Qt.ConnectionType.QueuedConnection
        )
        self._update_stage.connect(
            self._on_update_stage, Qt.ConnectionType.QueuedConnection
        )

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
        card = ScenicStrip()
        card.art_fraction = .32
        row = QHBoxLayout(card)
        row.setContentsMargins(22, 18, 0, 18)
        layout = QVBoxLayout()
        layout.setSpacing(9)
        row.addLayout(layout, 7)
        row.addStretch(3)
        head = QHBoxLayout()
        head.setSpacing(12)
        emblem = QLabel()
        emblem.setFixedSize(42, 42)
        set_symbol(emblem, "brand", 42)
        head.addWidget(emblem)
        name = QLabel("GardenPilot")
        name.setObjectName("editorTitle")
        head.addWidget(name)
        self.version_chip = QLabel(version_tag())
        self.version_chip.setObjectName("daChip")
        self.version_chip.setToolTip(f"当前版本 {version_tag()}")
        head.addWidget(self.version_chip)
        head.addStretch(1)
        layout.addLayout(head)
        intro = QLabel(
            "支持《鸣潮》《异环》《蓝色星原》《白银之城》PC 端和《二重螺旋》云游戏。"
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
        self.update_button = QPushButton("立即更新")
        self.update_button.setObjectName("start")
        self.update_button.setToolTip("下载新版本，退出后自动替换程序文件并重启")
        self.update_button.clicked.connect(self.start_update)
        self.update_button.setVisible(False)
        row.addWidget(self.update_button)
        self.check_button = QPushButton("检查更新")
        self.check_button.setObjectName("start")
        self.check_button.clicked.connect(self.check_updates)
        row.addWidget(self.check_button)
        layout.addLayout(row)
        proxy_row = QHBoxLayout()
        proxy_row.setSpacing(8)
        proxy_label = QLabel("下载代理（可选）")
        proxy_label.setObjectName("hint")
        proxy_row.addWidget(proxy_label)
        self.update_proxy_edit = QLineEdit()
        self.update_proxy_edit.setAccessibleName("更新下载代理")
        self.update_proxy_edit.setPlaceholderText(
            "http://代理地址:端口（留空使用系统代理或直连）"
        )
        self.update_proxy_edit.setToolTip(
            "下载更新包时使用的 HTTP/HTTPS 代理，只保存在本机 config/updates.json"
        )
        try:
            self.update_proxy_edit.setText(updates.load_proxy())
        except Exception:  # noqa: BLE001 - 配置读取失败按留空处理
            pass
        proxy_row.addWidget(self.update_proxy_edit, 1)
        layout.addLayout(proxy_row)
        self.update_status = QLabel("点击「检查更新」查询 GitHub Releases 上的最新版本。")
        self.update_status.setObjectName("paperHint")
        self.update_status.setWordWrap(True)
        self.update_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.update_status)
        self.update_progress = QProgressBar()
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(0)
        self.update_progress.setTextVisible(False)
        self.update_progress.setFixedHeight(8)
        self.update_progress.setVisible(False)
        self.update_progress.setStyleSheet(
            f"QProgressBar {{ background: {SURFACE_ALT}; border: 1px solid {BORDER};"
            f" border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}"
        )
        layout.addWidget(self.update_progress)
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
        rule = QFrame()
        rule.setObjectName("paperRule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        license_row = QHBoxLayout()
        license_row.setSpacing(10)
        license_title = QLabel("许可与来源")
        license_title.setObjectName("settingTitle")
        license_row.addWidget(license_title)
        license_hint = QLabel("主许可证 AGPL-3.0；第三方组件与游戏素材归各自权利人。")
        license_hint.setObjectName("hint")
        license_hint.setWordWrap(True)
        license_row.addWidget(license_hint, 1)
        self.license_button = QPushButton("查看许可说明")
        self.license_button.setObjectName("ghost")
        self.license_button.setToolTip("打开随程序分发的许可与来源说明")
        self.license_button.clicked.connect(self._open_license_guide)
        license_row.addWidget(self.license_button)
        layout.addLayout(license_row)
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

    def _open_license_guide(self) -> None:
        """优先打开随程序分发的许可说明；文件缺失时退回仓库页面。"""
        path = LICENSE_GUIDE_PATH
        if path.is_file():
            self._open(QUrl.fromLocalFile(str(path)).toString())
        else:
            self._open(f"{GITHUB_URL}/blob/main/{LICENSE_GUIDE_REL}")

    def _open_release(self) -> None:
        url = updates.RELEASES_URL
        if self._latest and str(self._latest.get("url") or "").startswith(updates.RELEASES_URL):
            url = str(self._latest["url"])
        self._open(url)

    @staticmethod
    def _set_button_kind(button: QPushButton, name: str) -> None:
        if button.objectName() == name:
            return
        button.setObjectName(name)
        style = button.style()
        style.unpolish(button)
        style.polish(button)
        button.update()

    def _discard_prepared_update(self) -> None:
        plan = self._prepared_plan
        self._prepared_plan = None
        if plan is not None:
            updates.cleanup_staged_update(plan)

    def check_updates(self) -> None:
        """后台检查 GitHub Releases 最新版本，结果回到界面线程显示。"""
        if self._check_task is not None or self._update_task is not None:
            return
        self._discard_prepared_update()
        self._latest = None
        self._update_target = None
        self.check_button.setEnabled(False)
        self.release_button.setVisible(False)
        self.release_notes.setVisible(False)
        self.update_button.setVisible(False)
        self.update_button.setEnabled(True)
        self.update_button.setText("立即更新")
        self.update_progress.setVisible(False)
        self._set_button_kind(self.check_button, "start")
        self.update_status.setText("正在检查更新…")
        task = BackgroundTask(self)
        self._check_task = task
        task.start(
            lambda _log: updates.check_for_update(VERSION),
            on_result=self._on_update_result,
            on_error=self._on_check_error,
        )

    def _on_update_result(self, result) -> None:
        self._check_task = None
        self.check_button.setEnabled(True)
        self.apply_update_result(result)

    def _on_check_error(self, message: str) -> None:
        self._check_task = None
        self.check_button.setEnabled(True)
        self.apply_update_error(message)

    def apply_update_error(self, message: str) -> None:
        self.update_failed.emit("检查更新失败，详情请见关于页。")
        self._latest = None
        self._update_target = None
        self._discard_prepared_update()
        self.release_button.setVisible(False)
        self.release_notes.setVisible(False)
        self.update_button.setVisible(False)
        self.update_progress.setVisible(False)
        self._set_button_kind(self.check_button, "start")
        self.update_status.setText(f"检查更新失败：{message}")

    def apply_update_result(self, result: dict) -> None:
        """显示检查结果（异步回调与离线测试共用）。"""
        self._latest = dict(result or {})
        status = str(self._latest.get("status") or "")
        latest = str(self._latest.get("tag") or self._latest.get("version") or "")
        self._discard_prepared_update()
        if status != "available":
            self._update_target = None
            self.release_button.setVisible(False)
            self.release_notes.setVisible(False)
            self.update_button.setVisible(False)
            self.update_progress.setVisible(False)
            self._set_button_kind(self.check_button, "start")
            self.update_status.setText(f"已是最新版本 {version_tag()}。")
            return
        try:
            target = updates.update_target(self._latest)
        except updates.UpdateError:
            target = None
        self._update_target = target
        self.release_button.setVisible(True)
        if target is not None:
            if target.get("kind") == "source":
                detail = "源码模式，将更新程序文件并保留 config、logs、cache 与 .git"
            else:
                detail = "下载完成后自动替换程序文件"
            self.update_status.setText(
                f"发现新版本 {latest}（当前 {version_tag()}），"
                f"可点击「立即更新」直接在应用内更新（{detail}），完成后自动重启。"
            )
            self.update_button.setText("立即更新")
            self.update_button.setEnabled(True)
            self.update_button.setVisible(True)
            self._set_button_kind(self.check_button, "ghost")
        else:
            self.update_status.setText(
                f"发现新版本 {latest}（当前 {version_tag()}），"
                "该版本未提供 Windows 更新包，请前往发布页下载。"
            )
            self.update_button.setVisible(False)
            self._set_button_kind(self.check_button, "start")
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

    def start_update(self) -> None:
        """点击「立即更新」：已下载则请求安装，否则后台下载并解压更新包。"""
        if self._prepared_plan is not None:
            self.update_button.setEnabled(False)
            self.update_ready.emit(self._prepared_plan)
            return
        if self._update_task is not None or self._latest is None:
            return
        try:
            target = self._update_target or updates.update_target(self._latest)
        except updates.UpdateError as exc:
            self.update_status.setText(f"更新失败：{exc}")
            return
        if target is None:
            return
        try:
            proxy = updates.normalize_proxy(self.update_proxy_edit.text())
        except updates.UpdateError as exc:
            self.update_status.setText(f"更新失败：{exc}")
            return
        try:
            updates.save_proxy(proxy)
        except OSError:
            pass
        if proxy != self.update_proxy_edit.text().strip():
            self.update_proxy_edit.setText(proxy)
        release = dict(self._latest)
        self._update_task = BackgroundTask(self)
        self.check_button.setEnabled(False)
        self.update_button.setEnabled(False)
        self.update_button.setText("正在下载…")
        self.release_button.setEnabled(False)
        self.update_proxy_edit.setEnabled(False)
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(0)
        self.update_progress.setVisible(True)
        self.update_status.setText("正在准备下载更新…")
        page = self
        state = {"last_progress": 0.0}

        def progress(done: int, total: int) -> None:
            now = time.monotonic()
            if done >= total or now - state["last_progress"] >= 0.12:
                state["last_progress"] = now
                page._update_progress.emit(int(done), int(total))

        def work(_log):
            return updates.download_and_prepare(
                release,
                frozen=updates.is_frozen(),
                progress=progress,
                stage=lambda name: page._update_stage.emit(str(name)),
                proxy=proxy,
            )

        self._update_task.start(
            work,
            on_result=self._on_update_prepared,
            on_error=self._on_update_error,
        )

    def _on_download_progress(self, done: int, total: int) -> None:
        if self._update_task is None:
            return
        done_mb = done / (1024 * 1024)
        if total > 0:
            total_mb = total / (1024 * 1024)
            percent = max(0, min(100, int(done * 100 / total)))
            self.update_progress.setRange(0, 100)
            self.update_progress.setValue(percent)
            self.update_status.setText(
                f"正在下载更新：{done_mb:.1f} / {total_mb:.1f} MB（{percent}%）"
            )
        else:
            self.update_progress.setRange(0, 0)
            self.update_status.setText(f"正在下载更新：{done_mb:.1f} MB")

    def _on_update_stage(self, stage: str) -> None:
        if self._update_task is None:
            return
        if stage == "extract":
            self.update_progress.setRange(0, 0)
            self.update_status.setText("正在解压并校验更新包…")

    def _on_update_prepared(self, plan) -> None:
        self._update_task = None
        self._prepared_plan = dict(plan or {})
        self.update_proxy_edit.setEnabled(True)
        self.update_progress.setRange(0, 100)
        self.update_progress.setValue(100)
        self.update_progress.setVisible(False)
        self.check_button.setEnabled(True)
        self.release_button.setEnabled(True)
        self.update_button.setText("安装更新")
        self.update_button.setEnabled(False)
        version = str(self._prepared_plan.get("version") or "").strip()
        label = version_tag(version) if version else "新版本"
        self.update_status.setText(f"{label} 已下载并准备就绪，正在安装…")
        self.update_ready.emit(self._prepared_plan)

    def _on_update_error(self, message: str) -> None:
        self.update_failed.emit("下载或准备更新失败，详情请见关于页。")
        self._update_task = None
        self.update_proxy_edit.setEnabled(True)
        self.update_progress.setVisible(False)
        self.check_button.setEnabled(True)
        self.release_button.setEnabled(True)
        self.update_button.setText("立即更新")
        self.update_button.setEnabled(True)
        self.update_status.setText(f"更新失败：{message}")

    # 由主窗口在准备安装后回调
    def on_update_blocked(self, reason: str) -> None:
        if self._prepared_plan is not None:
            self.update_button.setText("安装更新")
            self.update_button.setEnabled(True)
            self.update_status.setText(
                f"更新包已下载完成。{reason}，请等待或停止后点击「安装更新」。"
            )
        else:
            self.update_button.setEnabled(True)

    def on_update_launch_failed(self, message: str) -> None:
        self.update_failed.emit("启动更新程序失败，详情请见关于页。")
        self.update_button.setText("安装更新")
        self.update_button.setEnabled(True)
        self.update_status.setText(f"启动更新程序失败：{message}")

    def on_update_applying(self) -> None:
        # 更新助手还要使用临时目录，不能清理。
        self._prepared_plan = None
        self.update_button.setEnabled(False)
        self.check_button.setEnabled(False)
        self.release_button.setEnabled(False)
        self.update_status.setText("正在退出并安装更新，程序会自动重启…")
