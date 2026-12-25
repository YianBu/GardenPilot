"""中央运行日志页。"""

from __future__ import annotations

import os
import time
import zipfile

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .paths import LOG_DIR


# 中央日志页的来源筛选与 GardenWindow.append_log 共用同一张表，避免筛选缺项。
LOG_SOURCES = (
    ("鸣潮", "鸣潮"),
    ("异环", "异环"),
    ("二重螺旋", "二重螺旋"),
    ("蓝色星原", "蓝色星原"),
    ("白银之城", "白银之城"),
    ("鸣潮每日", "鸣潮每日"),
    ("计划任务", "计划任务"),
    ("任务", "任务"),
)


class LogsPage(QWidget):
    """Central live log with source, level, search and export."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: list[dict] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("来源"))
        self.source_combo = QComboBox()
        self.source_combo.addItem("全部", "")
        for label, value in LOG_SOURCES:
            self.source_combo.addItem(label, value)
        self.source_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.source_combo)
        bar.addWidget(QLabel("级别"))
        self.level_combo = QComboBox()
        for label, value in (
            ("全部", ""),
            ("信息", "info"),
            ("警告", "warn"),
            ("错误", "error"),
        ):
            self.level_combo.addItem(label, value)
        self.level_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.level_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索日志关键词…")
        self.search_edit.textChanged.connect(self._rebuild)
        bar.addWidget(self.search_edit, 1)
        self.auto_scroll_check = QCheckBox("自动滚动")
        self.auto_scroll_check.setChecked(True)
        bar.addWidget(self.auto_scroll_check)
        clear = QPushButton("清空")
        clear.setObjectName("ghost")
        clear.clicked.connect(self.clear_logs)
        bar.addWidget(clear)
        export = QPushButton("导出日志")
        export.clicked.connect(self.export_logs)
        bar.addWidget(export)
        layout.addLayout(bar)

        self.view = QPlainTextEdit()
        self.view.setObjectName("log")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(4000)
        layout.addWidget(self.view, 1)
        hint = QLabel(
            "集中显示任务、计划、环境自检和后台调度日志。"
            "导出会打包 logs 下的日志文件和报告正文，不包含报告截图。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def append(self, source: str, message: str) -> None:
        text = str(message or "")
        if not text:
            return
        if any(word in text for word in ("错误", "失败", "Traceback", "Exception", "ERROR", "FATAL")):
            level = "error"
        elif any(word in text for word in ("警告", "WARNING", "WARN")):
            level = "warn"
        else:
            level = "info"
        entry = {
            "time": time.strftime("%H:%M:%S"),
            "source": str(source or "任务"),
            "level": level,
            "message": text,
        }
        self.entries.append(entry)
        if len(self.entries) > 4000:
            del self.entries[: len(self.entries) - 4000]
        if self._visible(entry):
            self.view.appendPlainText(self._line(entry))
            if self.auto_scroll_check.isChecked():
                self.view.verticalScrollBar().setValue(
                    self.view.verticalScrollBar().maximum()
                )

    @staticmethod
    def _line(entry: dict) -> str:
        return f"{entry['time']} [{entry['source']}] {entry['message']}"

    def _visible(self, entry: dict) -> bool:
        source = self.source_combo.currentData()
        level = self.level_combo.currentData()
        query = self.search_edit.text().strip().lower()
        if source and entry["source"] != source:
            return False
        if level and entry["level"] != level:
            return False
        if query and query not in entry["message"].lower():
            return False
        return True

    def _rebuild(self, *_args) -> None:
        self.view.setPlainText(
            chr(10).join(
                self._line(entry) for entry in self.entries if self._visible(entry)
            )
        )
        if self.auto_scroll_check.isChecked():
            self.view.verticalScrollBar().setValue(
                self.view.verticalScrollBar().maximum()
            )

    def clear_logs(self) -> None:
        self.entries.clear()
        self.view.clear()

    def export_logs(self) -> None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        target = LOG_DIR / f"gardenpilot-logs-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in LOG_DIR.glob("*.log"):
                    try:
                        archive.write(path, path.name)
                    except OSError:
                        continue
                reports = LOG_DIR / "reports"
                if reports.is_dir():
                    for path in reports.rglob("report.html"):
                        try:
                            archive.write(path, str(path.relative_to(LOG_DIR)))
                        except OSError:
                            continue
                    for path in reports.rglob("run.log"):
                        try:
                            archive.write(path, str(path.relative_to(LOG_DIR)))
                        except OSError:
                            continue
                archive.writestr("gardenpilot-live-log.txt", self.view.toPlainText())
        except OSError as exc:
            QMessageBox.warning(self, "GardenPilot", f"导出日志失败：{exc}")
            return
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except OSError:
            pass
