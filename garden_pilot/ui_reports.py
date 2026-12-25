"""运行报告历史页。"""

from __future__ import annotations

import os
import time
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .app_settings import load_settings as load_app_settings
from .ui_theme import FAILED, NEUTRAL, STOPPED, SUCCESS, TEXT_MUTED, ink
from .run_reports import (
    REPORT_ROOT,
    entry_display_label,
    load_history,
    open_daily_report,
    open_report,
    open_report_folder,
    prune_reports,
)


class ReportsPage(QWidget):
    """Run history grouped by day, with screenshots and HTML reports."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        bar = QHBoxLayout()
        self.summary = QLabel("正在读取运行记录…")
        self.summary.setObjectName("hint")
        bar.addWidget(self.summary, 1)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        bar.addWidget(refresh)
        open_folder = QPushButton("打开报告目录")
        open_folder.setObjectName("ghost")
        open_folder.clicked.connect(self._open_folder)
        bar.addWidget(open_folder)
        open_selected = QPushButton("打开选中报告")
        open_selected.setObjectName("ghost")
        open_selected.clicked.connect(self._open_selected)
        bar.addWidget(open_selected)
        export = QPushButton("导出报告")
        export.setObjectName("ghost")
        export.clicked.connect(self._export_reports)
        bar.addWidget(export)
        cleanup = QPushButton("清理旧报告")
        cleanup.setObjectName("ghost")
        cleanup.clicked.connect(self._cleanup_reports)
        bar.addWidget(cleanup)
        daily = QPushButton("今日完成报告")
        daily.setObjectName("ghost")
        daily.setToolTip("按游戏汇总今天最后一次成功领取后的截图")
        daily.clicked.connect(self._open_daily_report)
        bar.addWidget(daily)
        layout.addLayout(bar)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["时间", "任务", "结果", "问题", "时长", "报告"])
        self.tree.setRootIsDecorated(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self.tree, 1)

        hint = QLabel(
            "保留最近 7 天的运行记录。每条记录包含定时截图、卡住判断、错误摘要和日志末尾；"
            "双击条目即可打开 HTML 报告。「今日完成报告」按游戏汇总今天最后一次"
            "成功领取后的截图。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.refresh()

    def refresh(self) -> None:
        # 清理交给 RunReportRecorder.finish / 手动「清理旧报告」，刷新只读缓存后的历史。
        entries = []
        for entry in load_history():
            path = str(entry.get("report_path") or "")
            if path and Path(path).is_file():
                entries.append(entry)
        entries.sort(key=lambda item: str(item.get("started_at", "")), reverse=True)

        self.tree.clear()
        success = sum(1 for entry in entries if entry.get("outcome") == "success")
        failed = sum(1 for entry in entries if entry.get("outcome") == "failed")
        stopped = sum(1 for entry in entries if entry.get("outcome") == "stopped")
        if entries:
            total_seconds = 0
            for entry in entries:
                try:
                    begin = datetime.fromisoformat(str(entry.get("started_at", "")))
                    end = datetime.fromisoformat(str(entry.get("ended_at", "")))
                    total_seconds += max(0, int((end - begin).total_seconds()))
                except (TypeError, ValueError):
                    pass
            rate = success * 100 // max(1, len(entries))
            hours, remainder = divmod(total_seconds, 3600)
            minutes = remainder // 60
            self.summary.setText(
                f"最近 7 天 {len(entries)} 次 · 成功 {success} / 失败 {failed} / 已停止 {stopped}"
                f" · 成功率 {rate}% · 总耗时 {hours} 小时 {minutes} 分"
            )
        else:
            self.summary.setText("最近 7 天还没有运行记录")

        grouped: dict[str, list[dict]] = {}
        for entry in entries:
            day = str(entry.get("started_at", ""))[:10]
            grouped.setdefault(day, []).append(entry)

        outcome_meta = {
            "success": ("成功", QColor(ink(SUCCESS[0]))),
            "failed": ("失败", QColor(ink(FAILED[0]))),
            "stopped": ("已停止", QColor(ink(STOPPED[0]))),
        }
        weekdays = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
        today = datetime.now().date()

        if not grouped:
            empty = QTreeWidgetItem(["还没有运行记录"])
            empty.setFirstColumnSpanned(True)
            empty.setFlags(Qt.ItemIsEnabled)
            empty.setForeground(0, QColor(ink(TEXT_MUTED)))
            self.tree.addTopLevelItem(empty)
            return

        for day, day_entries in grouped.items():
            try:
                date_value = datetime.strptime(day, "%Y-%m-%d").date()
                delta = (today - date_value).days
                if delta == 0:
                    day_label = f"{day} 今天"
                elif delta == 1:
                    day_label = f"{day} 昨天"
                else:
                    day_label = f"{day} {weekdays[date_value.weekday()]}"
            except ValueError:
                day_label = day
            day_success = sum(1 for item in day_entries if item.get("outcome") == "success")
            day_failed = sum(1 for item in day_entries if item.get("outcome") == "failed")
            day_stopped = sum(1 for item in day_entries if item.get("outcome") == "stopped")
            day_item = QTreeWidgetItem(
                [f"{day_label}    {len(day_entries)} 次 · {day_success} 成功 · "
                 f"{day_failed} 失败 · {day_stopped} 已停止"]
            )
            day_item.setFirstColumnSpanned(True)
            day_item.setFlags(Qt.ItemIsEnabled)
            font = day_item.font(0)
            font.setBold(True)
            day_item.setFont(0, font)
            self.tree.addTopLevelItem(day_item)
            day_item.setExpanded(True)

            for entry in day_entries:
                started = str(entry.get("started_at", ""))
                clock = started[11:16] if len(started) >= 16 else started
                outcome = str(entry.get("outcome") or "")
                label, colour = outcome_meta.get(outcome, ("已运行", QColor(ink(NEUTRAL[0]))))
                issues = len(entry.get("issues") or [])
                duration = ""
                try:
                    begin = datetime.fromisoformat(started)
                    end = datetime.fromisoformat(str(entry.get("ended_at", "")))
                    seconds = max(0, int((end - begin).total_seconds()))
                    duration = (
                        f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
                        if seconds >= 3600
                        else f"{seconds // 60}:{seconds % 60:02d}"
                    )
                except (TypeError, ValueError):
                    pass
                child = QTreeWidgetItem(
                    [
                        clock,
                        entry_display_label(entry),
                        label,
                        f"{issues} 个" if issues else "无",
                        duration,
                        "双击查看",
                    ]
                )
                child.setForeground(2, colour)
                if issues:
                    child.setForeground(3, QColor(ink(STOPPED[0])))
                child.setData(0, Qt.UserRole, str(entry.get("report_path") or ""))
                task_keys = [str(key) for key in (entry.get("task_keys") or []) if key]
                child.setToolTip(
                    1,
                    (
                        entry_display_label(entry)
                        if "nte_routine" in task_keys
                        else "、".join(task_keys) or entry_display_label(entry)
                    ),
                )
                day_item.addChild(child)

    def _on_double_click(self, item: QTreeWidgetItem, _column: int) -> None:
        path = str(item.data(0, Qt.UserRole) or "")
        if not path:
            item.setExpanded(not item.isExpanded())
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def _open_selected(self) -> None:
        item = self.tree.currentItem()
        if item is not None:
            self._on_double_click(item, 0)

    def _open_folder(self) -> None:
        try:
            open_report_folder()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开报告目录：{exc}")

    def _open_daily_report(self) -> None:
        try:
            reset_hour = int(getattr(load_app_settings(), "daily_reset_hour", 5))
            open_daily_report(reset_hour=reset_hour)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "每日完成报告", f"无法打开每日完成报告：{exc}")

    def _export_reports(self) -> None:
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
        target = REPORT_ROOT / f"gardenpilot-reports-{time.strftime('%Y%m%d-%H%M%S')}.zip"
        try:
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in REPORT_ROOT.rglob("*"):
                    if not path.is_file() or path == target:
                        continue
                    if path.suffix.lower() not in {".html", ".log", ".json", ".jpg", ".png"}:
                        continue
                    archive.write(path, str(path.relative_to(REPORT_ROOT)))
        except OSError as exc:
            QMessageBox.warning(self, "运行报告", f"导出失败：{exc}")
            return
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except OSError:
            pass

    def _cleanup_reports(self) -> None:
        before = len(load_history())
        prune_reports()
        after = len(load_history())
        self.refresh()
        QMessageBox.information(
            self, "运行报告", f"已清理旧报告：保留 {after} 条（清理前 {before} 条）。"
        )
