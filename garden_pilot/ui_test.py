"""测试页：近期出过问题模块的单项测试入口（不跑完整流程、不写周常/计划标记）。"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLineEdit,
    QSizePolicy,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .ui_art import LogView, paint_placeholder, set_symbol
from .ui_common import append_log_line, frame_to_pixmap, log_heading, repolish, scaled_to_label


def _short(text: str, limit: int = 96) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


class TestRow(QFrame):
    """一项测试：名称、资源口径、说明、通过标志、结果与运行按钮。"""

    run_requested = Signal(str)

    def __init__(self, spec, parent=None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.key = spec.key
        self.setObjectName("testRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(4)
        title = QLabel(spec.name)
        title.setObjectName("settingTitle")
        title.setWordWrap(True)
        left.addWidget(title)
        if spec.resource and spec.resource not in spec.name:
            resource = QLabel(spec.resource)
            resource.setObjectName("resourceNote")
            resource.setWordWrap(True)
            left.addWidget(resource)
        description = QLabel(spec.description)
        description.setObjectName("hint")
        description.setWordWrap(True)
        left.addWidget(description)
        if spec.expect:
            expect = QLabel("通过标志：" + spec.expect)
            expect.setObjectName("settingHint")
            expect.setWordWrap(True)
            left.addWidget(expect)
        self.evidence = QLabel()
        self.evidence.setTextFormat(Qt.PlainText)
        self.evidence.setWordWrap(True)
        self.evidence.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.evidence.setObjectName("testEvidence")
        self.evidence.hide()
        left.addWidget(self.evidence)
        layout.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.result_label = QLabel("未运行")
        self.result_label.setObjectName("status")
        self.result_label.setWordWrap(True)
        self.result_label.setMaximumWidth(300)
        self.result_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        right.addWidget(self.result_label, 0, Qt.AlignRight)
        self.run_button = QPushButton("运行测试")
        self.run_button.setObjectName("runSmall")
        self.run_button.setAccessibleName(f"运行测试：{spec.name}")
        self.run_button.setMinimumHeight(32)
        self.run_button.setCursor(Qt.PointingHandCursor)
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self.key))
        right.addWidget(self.run_button, 0, Qt.AlignRight)
        layout.addLayout(right)

    def set_result(self, text: str, tone: str = "", tooltip: str = "") -> None:
        self.evidence.setText(_short(tooltip, 140))
        self.evidence.setToolTip(tooltip)
        self.evidence.setVisible(bool(tooltip) and tone in ("done", "failed"))
        self.evidence.setProperty("tone", tone)
        repolish(self.evidence)
        self.result_label.setText(text)
        self.result_label.setToolTip(tooltip or text)
        self.result_label.setProperty("tone", tone)
        repolish(self.result_label)


class _Preview(QLabel):
    def paintEvent(self, event):
        if self.text() and self.height() >= 110:
            paint_placeholder(self, self.text(), "client")
        else:
            super().paintEvent(event)


class TestPage(QWidget):
    test_requested = Signal(str)
    stop_requested = Signal()

    def __init__(self, groups, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("testPage")
        groups = [(key, name, tuple(specs)) for key, name, specs in groups]
        groups = [(key, name, specs) for key, name, specs in groups if specs]
        count = sum(len(specs) for _, _, specs in groups)
        self.single = count == 1
        self.rows: dict[str, TestRow] = {}
        self._tested: set[str] = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.game_combo = QComboBox()
        self.game_combo.setAccessibleName("测试游戏")
        self.game_combo.addItem("全部游戏", "")
        bar.addWidget(self.game_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText("搜索测试名称、资源或通过标志…")
        self.search_edit.setAccessibleName("搜索测试")
        bar.addWidget(self.search_edit, 1)
        self.count_label = QLabel()
        self.count_label.setObjectName("paperHint")
        bar.addWidget(self.count_label)
        bar.addSpacing(10)
        self.clips_check = QCheckBox("录制事件短片与关键帧")
        self.clips_check.setChecked(True)
        self.clips_check.setToolTip("按约 4 fps 在内存保留最近 8 秒游戏画面；出现错误、警告或停止时写入报告目录。")
        bar.addWidget(self.clips_check)
        self.capture_hint = QLabel()
        self.capture_hint.setObjectName("paperHint")
        self.capture_hint.setToolTip("事件短片与关键帧保存在 logs/reports 下对应报告的 evidence 目录。")
        self.clips_check.toggled.connect(self._capture_label)
        self._capture_label()
        bar.addWidget(self.capture_hint)
        self.stop_button = QPushButton("停止测试")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        bar.addWidget(self.stop_button, 0, Qt.AlignTop)
        layout.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        groups_layout = QVBoxLayout(inner)
        groups_layout.setContentsMargins(0, 0, 6, 0)
        groups_layout.setSpacing(10)
        self._groups = []
        for game_key, game_name, specs in groups:
            self.game_combo.addItem(game_name, game_key)
            header = QLabel()
            header.setObjectName("sectionTitle")
            if self.single:
                bar.insertWidget(0, header)
                bar.insertStretch(1, 1)
            else:
                groups_layout.addWidget(header)
            rows = []
            for spec in specs:
                row = TestRow(spec)
                row.run_requested.connect(self.test_requested.emit)
                if self.single:
                    row.setProperty("single", True)
                    row.run_button.setObjectName("start")
                    set_symbol(row.run_button, "play", color="#FFFFFF")
                    layout.addWidget(row)
                else:
                    groups_layout.addWidget(row)
                self.rows[spec.key] = row
                rows.append(row)
            self._groups.append((game_key, game_name, header, rows))
        self.empty = QLabel("未找到测试项，请切换游戏或清空关键词。")
        self.empty.setObjectName("hint")
        self.game_combo.setVisible(len(groups) > 1)
        self.search_edit.setVisible(count > 1)
        self.count_label.setVisible(count > 1)
        if count > 1:
            groups_layout.addWidget(self.empty)
            groups_layout.addStretch(1)
            body.addWidget(scroll, 3)
        else:
            scroll.setParent(self)
            scroll.hide()
            layout.addWidget(self.empty)
            if not count:
                self.empty.setText("暂无可用的单项测试。")
                bar.insertStretch(0, 1)
                self.clips_check.setEnabled(False)
        scroll.setWidget(inner)
        self.game_combo.currentIndexChanged.connect(self._filter)
        self.search_edit.textChanged.connect(self._filter)

        monitor = QFrame()
        monitor.setObjectName("panel")
        side = QVBoxLayout(monitor)
        side.setContentsMargins(14, 12, 14, 14)
        side.setSpacing(8)
        self.preview_title = preview_title = QLabel("最新画面")
        self._frame_time = None
        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(1000)
        self._frame_timer.timeout.connect(self._sync_preview_age)
        preview_title.setObjectName("sectionTitle")
        side.addWidget(preview_title)
        self.preview = _Preview("运行测试时在此显示最新画面")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.preview.setMinimumSize(280, 150)
        self.preview.setWordWrap(True)
        side.addWidget(self.preview, 1)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("status")
        self.status_label.setTextFormat(Qt.PlainText)
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._last_result = ""
        self.status_label.setWordWrap(True)
        side.addWidget(self.status_label)
        self.log_view = LogView()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        self.log_view.setPlaceholderText("运行测试后，这里会显示执行记录。")
        output = side
        if len(self.rows) <= 1:
            log_panel = QFrame()
            log_panel.setObjectName("panel")
            output = QVBoxLayout(log_panel)
            output.setContentsMargins(14, 12, 14, 14)
            body.addWidget(log_panel, 2)
        output.addLayout(log_heading("测试日志", self.log_view))
        self.log_view._auto_scroll = True
        output.addWidget(self.log_view, 1)
        body.addWidget(monitor, 2)
        layout.addLayout(body, 1)
        self._filter()

    def _filter(self):
        game = self.game_combo.currentData()
        query = self.search_edit.text().strip().casefold()
        total = 0
        for key, name, header, rows in self._groups:
            shown = 0
            for row in rows:
                spec = row.spec
                content = f"{name} {spec.name} {spec.resource} {spec.description} {spec.expect}"
                match = (not game or key == game) and query in content.casefold()
                row.setVisible(match)
                shown += int(match)
            header.setText(name if self.single else f"{name} · {shown} 项")
            header.setVisible(bool(shown))
            total += shown
        self.count_label.setText(f"显示 {total} / {len(self.rows)} 项")
        self.empty.setVisible(not total)
        self.scroll.verticalScrollBar().setValue(0)

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, str(message))

    def record_clips_checked(self) -> bool:
        return bool(self.clips_check.isChecked())

    def _capture_label(self):
        self.capture_hint.setText("保存到报告目录" if self.clips_check.isChecked() else "录制已关闭")

    def _sync_preview_age(self):
        if self._frame_time is None:
            self.preview_title.setText("尚未收到画面")
        else:
            age = int(time.monotonic() - self._frame_time)
            self.preview_title.setText(f"画面已过期 · {age} 秒前" if age >= 8 else "最新画面")

    def set_running(self, key: str | None) -> None:
        running = key is not None
        if running:
            self._frame_time = None
            self._sync_preview_age()
            self._frame_timer.start()
        else:
            self._frame_timer.stop()
            self.preview_title.setText("最后画面" if self._frame_time is not None else "未收到画面")
        for row_key, row in self.rows.items():
            row.run_button.setEnabled(not running)
            if running and row_key == key:
                row.run_button.setText("运行中…")
                row.set_result("执行中", "running")
                self._last_result = ""
                self.status_label.setToolTip("")
                self.preview.setText("正在等待本次测试画面…")
            elif not running:
                row.run_button.setText("重新测试" if row_key in self._tested else "运行测试")
        self.stop_button.setEnabled(running)
        self.clips_check.setEnabled(not running)
        if running and key in self.rows:
            self.status_label.setProperty("tone", "running")
            repolish(self.status_label)
            self.status_label.setText(f"正在测试 · {self.rows[key].spec.name}")
        else:
            self.status_label.setText(self._last_result or "空闲")

    def apply_result(self, key: str, outcome: dict) -> None:
        row = self.rows.get(key)
        if row is None:
            return
        self._tested.add(key)
        row.run_button.setText("重新测试")
        stopped = bool(outcome.get("stopped")) or outcome.get("outcome") == "stopped"
        ok = bool(outcome.get("ok")) and not stopped
        evidence = str(outcome.get("evidence") or "")
        error = str(outcome.get("error") or "")
        if stopped:
            row.set_result("已停止", "stopped", "用户停止")
        elif ok:
            row.set_result("通过", "done", evidence)
        else:
            row.set_result("失败", "failed", error or evidence or "未通过")
        self._last_result = (
            f"{row.spec.name}：{'通过' if ok else ('已停止' if stopped else '失败')}"
        )

        if self.preview.pixmap().isNull():
            self.preview.setText("本次测试未收到画面。")
        self.status_label.setText(self._last_result)
        self.status_label.setProperty("tone", row.result_label.property("tone"))
        repolish(self.status_label)

    def set_status(self, message: str) -> None:
        text = str(message or "").strip()
        if text:
            self.status_label.setText(_short(text, 80))

    def show_frame(self, frame) -> None:
        try:
            pixmap = frame_to_pixmap(frame)
            if pixmap.isNull():
                return
            self.preview.setPixmap(scaled_to_label(pixmap, self.preview))
            self._frame_time = time.monotonic()
            self._sync_preview_age()
        except Exception:
            return
