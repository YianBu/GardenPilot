"""测试页：近期出过问题模块的单项测试入口（不跑完整流程、不写周常/计划标记）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .ui_common import append_log_line, frame_to_pixmap, repolish, scaled_to_label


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
        self.setObjectName("taskCard")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel(spec.name)
        title.setObjectName("settingTitle")
        top.addWidget(title)
        if spec.resource:
            badge = QLabel(spec.resource)
            badge.setObjectName("badge")
            top.addWidget(badge)
        top.addStretch(1)
        left.addLayout(top)
        description = QLabel(spec.description)
        description.setObjectName("hint")
        description.setWordWrap(True)
        left.addWidget(description)
        if spec.expect:
            expect = QLabel("通过标志：" + spec.expect)
            expect.setObjectName("settingHint")
            expect.setWordWrap(True)
            left.addWidget(expect)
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
        self.run_button.setCursor(Qt.PointingHandCursor)
        self.run_button.clicked.connect(lambda: self.run_requested.emit(self.key))
        right.addWidget(self.run_button, 0, Qt.AlignRight)
        layout.addLayout(right)

    def set_result(self, text: str, tone: str = "", tooltip: str = "") -> None:
        self.result_label.setText(text)
        self.result_label.setToolTip(tooltip or text)
        self.result_label.setProperty("tone", tone)
        repolish(self.result_label)


class TestPage(QWidget):
    test_requested = Signal(str)
    stop_requested = Signal()

    def __init__(self, groups, parent=None) -> None:
        super().__init__(parent)
        self.rows: dict[str, TestRow] = {}
        self._tested: set[str] = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        hint = QLabel(
            "单项测试只运行一个模块/入口，不写周常完成标记、不写计划完成标记、不触发通知。"
            "标注「不消耗」的项目在引擎里停在扣资源之前；失败时报告会自动附带事件短片与关键帧。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        bar.addWidget(hint, 1)
        self.clips_check = QCheckBox("录制事件短片与关键帧")
        self.clips_check.setChecked(True)
        self.clips_check.setToolTip("按约 4 fps 在内存保留最近 8 秒游戏画面；出现错误、警告或停止时写入报告目录。")
        bar.addWidget(self.clips_check, 0, Qt.AlignTop)
        self.stop_button = QPushButton("停止测试")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        bar.addWidget(self.stop_button, 0, Qt.AlignTop)
        layout.addLayout(bar)

        body = QHBoxLayout()
        body.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        groups_layout = QVBoxLayout(inner)
        groups_layout.setContentsMargins(0, 0, 6, 0)
        groups_layout.setSpacing(10)
        for _game_key, game_name, specs in groups:
            header = QLabel(f"{game_name} · {len(specs)} 项")
            header.setObjectName("sectionTitle")
            groups_layout.addWidget(header)
            panel = QFrame()
            panel.setObjectName("panel")
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(10, 10, 10, 10)
            panel_layout.setSpacing(8)
            for spec in specs:
                row = TestRow(spec)
                row.run_requested.connect(self.test_requested.emit)
                panel_layout.addWidget(row)
                self.rows[spec.key] = row
            groups_layout.addWidget(panel)
        groups_layout.addStretch(1)
        scroll.setWidget(inner)
        body.addWidget(scroll, 3)

        side = QVBoxLayout()
        side.setSpacing(8)
        preview_title = QLabel("最新画面")
        preview_title.setObjectName("sectionTitle")
        side.addWidget(preview_title)
        self.preview = QLabel("运行测试时在此显示最新画面")
        self.preview.setObjectName("preview")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(360, 220)
        self.preview.setWordWrap(True)
        side.addWidget(self.preview, 1)
        self.status_label = QLabel("空闲")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        side.addWidget(self.status_label)
        log_title = QLabel("测试日志")
        log_title.setObjectName("sectionTitle")
        side.addWidget(log_title)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(200)
        self.log_view._auto_scroll = True
        side.addWidget(self.log_view)
        body.addLayout(side, 2)
        layout.addLayout(body, 1)

    def append_log(self, message: str) -> None:
        append_log_line(self.log_view, str(message))

    def record_clips_checked(self) -> bool:
        return bool(self.clips_check.isChecked())

    def set_running(self, key: str | None) -> None:
        running = key is not None
        for row_key, row in self.rows.items():
            row.run_button.setEnabled(not running)
            if running and row_key == key:
                row.run_button.setText("运行中…")
                row.set_result("运行中…", "")
            elif not running:
                row.run_button.setText("重新测试" if row_key in self._tested else "运行测试")
        self.stop_button.setEnabled(running)
        self.clips_check.setEnabled(not running)
        self.status_label.setText("测试运行中，可随时停止…" if running else "空闲")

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
            row.set_result("通过 · " + _short(evidence), "done", evidence)
        else:
            row.set_result("失败 · " + _short(error or evidence or "未通过"), "failed", error or evidence)
        self.status_label.setText(
            f"{row.spec.name}：{'通过' if ok else ('已停止' if stopped else '失败')}"
        )

    def set_status(self, message: str) -> None:
        text = str(message or "").strip()
        if text:
            self.status_label.setText(text)

    def show_frame(self, frame) -> None:
        try:
            pixmap = frame_to_pixmap(frame)
            self.preview.setPixmap(scaled_to_label(pixmap, self.preview))
        except Exception:
            return
