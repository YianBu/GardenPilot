"""中央运行日志页。"""

from __future__ import annotations

from collections import Counter
import os
import re
import time
import zipfile

from PySide6.QtCore import QEvent, QSignalBlocker
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCursor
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
from .themes import STAMP_COLORS
from .ui_theme import current_theme


# 中央日志页的来源筛选与 GardenWindow.append_log 共用同一张表，避免筛选缺项。
LOG_SOURCES = (
    ("鸣潮", "鸣潮"),
    ("异环", "异环"),
    ("二重螺旋", "二重螺旋"),
    ("蓝色星原", "蓝色星原"),
    ("白银之城", "白银之城"),
    ("鸣潮每日", "鸣潮每日"),
    ("计划任务", "计划任务"),
    ("测试页", "测试页"),
    ("任务", "任务"),
)


LEVELS = {"info": "信息", "warn": "警告", "error": "错误"}
MAX_ENTRIES = 4000


class _LogHighlighter(QSyntaxHighlighter):
    """Format the plain-text log without inserting markup or affecting export."""

    prefix = re.compile(r"^(\d{2}:\d{2}:\d{2})  (信息|警告|错误)  (\[.*?\])  ")

    def highlightBlock(self, text: str) -> None:
        match = self.prefix.match(text)
        if not match:
            return
        theme = current_theme()
        colors = STAMP_COLORS[theme.key]
        tone = {"错误": "failed", "警告": "running"}.get(match[2])
        self.setFormat(0, 8, QColor(theme.muted))
        self.setFormat(match.start(3), len(match[3]), QColor(theme.accent))
        self.setFormat(match.start(2), 2, QColor(colors[tone][2] if tone else theme.muted))
        if tone:
            self.setFormat(match.end(), self.currentBlock().length() - match.end() - 1,
                           QColor(colors[tone][2]))


class LogsPage(QWidget):
    """Central live log with source, level, search and export."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.entries: list[dict] = []
        self._counts = Counter()
        self._shown = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("来源"))
        self.source_combo = QComboBox()
        self.source_combo.setAccessibleName("日志来源")
        self.source_combo.addItem("全部", "")
        for label, value in LOG_SOURCES:
            self.source_combo.addItem(label, value)
        self.source_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.source_combo)
        bar.addWidget(QLabel("级别"))
        self.level_combo = QComboBox()
        self.level_combo.setAccessibleName("日志级别")
        self.level_combo.addItem("全部", "")
        for value, label in LEVELS.items():
            self.level_combo.addItem(label, value)
        self.level_combo.currentIndexChanged.connect(self._rebuild)
        bar.addWidget(self.level_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setAccessibleName("搜索日志")
        self.search_edit.setPlaceholderText("搜索日志内容…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._rebuild)
        bar.addWidget(self.search_edit, 1)
        self.reset_button = QPushButton("重置筛选")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self.reset_filters)
        bar.addWidget(self.reset_button)
        layout.addLayout(bar)

        actions = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("paperHint")
        actions.addWidget(self.summary, 1)
        self.locate_button = QPushButton("定位最近错误")
        self.locate_button.setObjectName("paperLink")
        self.locate_button.setToolTip("选中当前筛选结果中的最后一条错误并暂停自动滚动。")
        self.locate_button.clicked.connect(self._locate_error)
        actions.addWidget(self.locate_button)
        self.auto_scroll_check = QCheckBox("自动滚动")
        self.auto_scroll_check.setChecked(True)
        self.auto_scroll_check.toggled.connect(self._follow)
        actions.addWidget(self.auto_scroll_check)
        self.clear_button = QPushButton("清空显示")
        self.clear_button.setToolTip("清空本次会话的全部日志，保留磁盘文件。")
        self.clear_button.setObjectName("ghost")
        self.clear_button.clicked.connect(self.clear_logs)
        actions.addWidget(self.clear_button)
        export = QPushButton("导出日志")
        export.setObjectName("start")
        export.clicked.connect(self.export_logs)
        actions.addWidget(export)
        layout.addLayout(actions)

        self.view = QPlainTextEdit()
        self.view.setObjectName("log")
        self.view.setReadOnly(True)
        self.view.setAccessibleName("实时日志")
        self._highlight = _LogHighlighter(self.view.document())
        self._update_summary()
        layout.addWidget(self.view, 1)
        hint = QLabel(
            f"保留最近 {MAX_ENTRIES} 条。导出包含当前筛选结果、磁盘日志和报告正文，不含截图。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.PaletteChange and hasattr(self, "_highlight"):
            self._highlight.rehighlight()

    def _update_summary(self):
        filtered = bool(self.source_combo.currentData() or self.level_combo.currentData()
                        or self.search_edit.text().strip())
        self.reset_button.setEnabled(filtered)
        self.clear_button.setEnabled(bool(self.entries))
        self.locate_button.setEnabled(self._counts["error"] > 0)
        self.summary.setText(
            f"显示 {self._shown} / {len(self.entries)} 条    "
            f"警告 {self._counts['warn']}    错误 {self._counts['error']}"
        )
        self.view.setPlaceholderText(
            "没有匹配的日志，请调整关键词或重置筛选。" if self.entries
            else "暂无日志。任务、计划和后台调度的记录将在这里显示。"
        )

    def _locate_error(self) -> None:
        # Count blocks backwards so multiline errors include their full traceback.
        document = self.view.document()
        end = document.blockCount()
        for entry in reversed(self.entries):
            if not self._visible(entry):
                continue
            start = end - self._line(entry).count("\n") - 1
            if entry["level"] == "error":
                self.auto_scroll_check.setChecked(False)
                cursor = QTextCursor(document.findBlockByNumber(end - 1))
                cursor.movePosition(QTextCursor.EndOfBlock)
                cursor.setPosition(document.findBlockByNumber(start).position(), QTextCursor.KeepAnchor)
                self.view.setTextCursor(cursor)
                self.view.setFocus()
                self.view.centerCursor()
                return
            end = start

    def _follow(self, enabled: bool) -> None:
        if enabled:
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def reset_filters(self):
        for control in (self.source_combo, self.level_combo):
            with QSignalBlocker(control):
                control.setCurrentIndex(0)
        with QSignalBlocker(self.search_edit):
            self.search_edit.clear()
        self._rebuild()

    def append(self, source: str, message: str) -> None:
        text = str(message or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u2029", "\n")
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
        bar = self.view.verticalScrollBar()
        position = bar.value()
        if len(self.entries) > MAX_ENTRIES:
            expired = self.entries.pop(0)
            if self._visible(expired):
                # Count records, not document blocks. Tracebacks span multiple lines.
                self._shown -= 1
                self._counts[expired["level"]] -= 1
                if self._shown:
                    cursor = QTextCursor(self.view.document())
                    cursor.movePosition(QTextCursor.NextBlock, QTextCursor.KeepAnchor,
                                        self._line(expired).count("\n") + 1)
                    cursor.removeSelectedText()
                else:
                    self.view.clear()
                position = bar.value()
        if self._visible(entry):
            self._shown += 1
            self._counts[level] += 1
            self.view.appendPlainText(self._line(entry))
            bar.setValue(bar.maximum() if self.auto_scroll_check.isChecked() else position)
        self._update_summary()

    @staticmethod
    def _line(entry: dict) -> str:
        return f"{entry['time']}  {LEVELS[entry['level']]}  [{entry['source']}]  {entry['message']}"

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
        visible = [entry for entry in self.entries if self._visible(entry)]
        self._counts = Counter(entry["level"] for entry in visible)
        self._shown = len(visible)
        self.view.setPlainText("\n".join(map(self._line, visible)))
        self._follow(self.auto_scroll_check.isChecked())
        self._update_summary()

    def clear_logs(self) -> None:
        self.entries.clear()
        self._rebuild()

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
