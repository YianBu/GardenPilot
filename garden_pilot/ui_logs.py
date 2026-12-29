"""中央运行日志页。"""

from __future__ import annotations

from collections import Counter
import os
import re
import time
from datetime import datetime
import zipfile

from PySide6.QtCore import QEvent, QSignalBlocker
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .background_task import BackgroundTask
from .paths import LOG_DIR
from .themes import STAMP_COLORS
from .ui_art import LogView, SearchEdit, set_symbol
from .ui_theme import current_theme


# 中央日志页的来源筛选与 GardenWindow.append_log 共用同一张表，避免筛选缺项。
LOG_SOURCES = (
    ("系统", "系统"),
    ("更新", "更新"),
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
        self.setObjectName("logsPage")
        self.entries: list[dict] = []
        self._counts = Counter()
        self._shown = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        filters = QFrame()
        filters.setObjectName("paperPanel")
        bar = QHBoxLayout(filters)
        bar.setContentsMargins(16, 13, 16, 13)
        bar.setSpacing(10)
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
        self.search_edit = SearchEdit()
        self.search_edit.setAccessibleName("搜索日志")
        self.search_edit.setPlaceholderText("搜索日志内容…")
        self.search_edit.textChanged.connect(self._rebuild)
        bar.addWidget(self.search_edit, 1)
        self.reset_button = QPushButton("重置筛选")
        self.reset_button.setObjectName("ghost")
        self.reset_button.clicked.connect(self.reset_filters)
        bar.addWidget(self.reset_button)
        layout.addWidget(filters)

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
        set_symbol(export, "export", color="#FFFFFF")
        export.setObjectName("start")
        self.export_button = export
        self._export_task = None
        menu = QMenu(export)
        menu.addAction("仅导出筛选结果（文本）", lambda: self.export_logs(False))
        menu.addAction("完整诊断包（不含截图）", lambda: self.export_logs(True))
        export.setMenu(menu)
        actions.addWidget(export)
        layout.addLayout(actions)

        self.view = LogView()
        self.view.setObjectName("log")
        self.view.setReadOnly(True)
        self.view.setAccessibleName("实时日志")
        self._highlight = _LogHighlighter(self.view.document())
        self._update_summary()
        layout.addWidget(self.view, 1)
        self.export_hint = hint = QLabel(
            f"保留最近 {MAX_ENTRIES} 条。可单独导出筛选结果，或打包磁盘日志、报告正文和当前列表，不含截图。"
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

    def append(self, source: str, message: str, *, level=None) -> None:
        text = str(message or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u2029", "\n")
        if not text:
            return
        if level not in LEVELS:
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

    def export_logs(self, full=False):
        if self._export_task is not None:
            return
        text, shown = self.view.toPlainText(), self._shown
        self.export_button.setEnabled(False)
        self.export_hint.setText("正在导出诊断包…" if full else f"正在导出 {shown} 条筛选结果…")

        def finish(result):
            self._export_task = None
            self.export_button.setEnabled(True)
            path, count, skipped = result
            self.export_hint.setText(f"已导出 {shown} 条筛选结果，共 {count} 个文件，跳过 {skipped} 个。保存于 logs/{path.name}")
            self.export_hint.setToolTip(str(path))
            try:
                os.startfile(str(path.parent))
            except OSError:
                pass

        def failed(message):
            self._export_task = None
            self.export_button.setEnabled(True)
            self.export_hint.setText("导出失败，请检查目录权限与磁盘空间。")
            QMessageBox.warning(self, "导出日志", message)

        self._export_task = BackgroundTask(self)
        self._export_task.start(lambda _: _write_export(LOG_DIR, text, full), on_result=finish, on_error=failed)


def _write_export(folder, text, full):
    """在后台使用点击时的列表快照。单独导出时不扫描磁盘上的其他日志。"""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if not full:
        path = folder / f"gardenpilot-filtered-{stamp}.txt"
        with path.open("x", encoding="utf-8-sig") as stream:
            stream.write(text)
        return path, 1, 0
    path = folder / f"gardenpilot-logs-{stamp}.zip"
    count, skipped = 1, 0
    reports = folder / "reports"
    bundle = zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED)
    try:
        with bundle as archive:
            archive.writestr("gardenpilot-live-log.txt", text)
            for paths in (folder.glob("*.log"), reports.rglob("report.html"), reports.rglob("run.log")):
                for source in paths:
                    try:
                        archive.write(source, str(source.relative_to(folder)))
                    except (FileNotFoundError, PermissionError, IsADirectoryError):
                        skipped += 1
                    else:
                        count += 1
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return path, count, skipped
