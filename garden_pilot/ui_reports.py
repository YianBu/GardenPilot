"""运行报告历史页。"""

from __future__ import annotations

import os
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .app_settings import load_settings as load_app_settings
from .ui_art import SearchEdit, glyph, paint_placeholder, set_symbol
from .modules import REGISTRY
from .ui_theme import FAILED, NEUTRAL, STOPPED, SUCCESS, TEXT_MUTED, current_theme, ink
from .run_reports import (
    REPORT_ROOT,
    check_history,
    entry_display_label,
    entry_seconds,
    issue_summary,
    load_history,
    open_daily_report,
    open_report,
    open_report_folder,
    prune_reports,
)


class _SuccessRing(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(48, 48)
        self.fraction = 0

    def paintEvent(self, event):
        theme = current_theme()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            circle = QRectF(self.rect()).adjusted(4, 4, -4, -4)
            painter.setPen(QPen(QColor(theme.line), 5))
            painter.drawEllipse(circle)
            painter.setPen(QPen(QColor(theme.accent), 5, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(circle, 90 * 16, -round(self.fraction * 360 * 16))
            painter.drawPixmap(14, 14, glyph("harvest", 20))


class _ReportTree(QTreeWidget):
    empty_message = ""

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.empty_message:
            paint_placeholder(self.viewport(), self.empty_message)


class ReportsPage(QWidget):
    """Run history grouped by day, with screenshots and HTML reports."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        strip = QFrame()
        strip.setObjectName("paperPanel")
        bar = QHBoxLayout(strip)
        bar.setContentsMargins(20, 16, 18, 16)
        bar.setSpacing(14)
        self.ring = _SuccessRing()
        bar.addWidget(self.ring)
        self.metrics = []
        for label in ("近 7 天成功率", "运行次数", "累计耗时"):
            if self.metrics:
                rule = QFrame()
                rule.setObjectName("paperRule")
                rule.setFixedSize(1, 36)
                bar.addWidget(rule)
            metric = QVBoxLayout()
            metric.setSpacing(2)
            caption = QLabel(label)
            caption.setObjectName("paperHint")
            metric.addWidget(caption)
            value = QLabel("—")
            value.setObjectName("reportValue")
            self.metrics.append(value)
            metric.addWidget(value)
            bar.addLayout(metric, 1)
        daily = QPushButton("今日完成报告")
        set_symbol(daily, "report", color="#FFFFFF")
        daily.setObjectName("start")
        daily.setToolTip("按游戏汇总今天最后一次成功领取后的截图")
        daily.clicked.connect(self._open_daily_report)
        bar.addWidget(daily)
        more = QPushButton("更多")
        menu = QMenu(more)
        self.open_action = menu.addAction("打开选中报告", self._open_selected)
        self.open_action.setEnabled(False)
        self.review_action = menu.addAction("查看待核验记录", self._review_selected)
        self.review_action.setEnabled(False)
        menu.addAction("打开报告目录", self._open_folder)
        menu.addAction("导出报告", self._export_reports)
        menu.addSeparator()
        menu.addAction("检查并补全报告索引", self._repair_reports)
        menu.addAction("清理旧报告", self._cleanup_reports)
        more.setMenu(menu)
        bar.addWidget(more)
        layout.addWidget(strip)

        history = QHBoxLayout()
        title = QLabel("运行记录")
        title.setObjectName("scheduleSection")
        history.addWidget(title)
        self.summary = QLabel()
        self.summary.setObjectName("paperHint")
        history.addWidget(self.summary, 1)
        self.outcome_filter = QComboBox()
        self.outcome_filter.setAccessibleName("按运行结果筛选")
        for label, value in (("全部结果", ""), ("成功", "success"), ("失败", "failed"),
                             ("已停止", "stopped"), ("有问题", "issues")):
            self.outcome_filter.addItem(label, value)
        history.addWidget(self.outcome_filter)
        self.search = SearchEdit()
        self.search.setAccessibleName("搜索运行记录")
        self.search.setPlaceholderText("搜索日期、任务或问题…")
        self.search.setMaximumWidth(250)
        history.addWidget(self.search, 1)
        self.reset_filter = QPushButton("重置")
        self.reset_filter.setObjectName("paperLink")
        self.reset_filter.clicked.connect(self._reset_filter)
        history.addWidget(self.reset_filter)
        refresh = QPushButton("刷新")
        set_symbol(refresh, "refresh")
        refresh.setObjectName("paperLink")
        refresh.clicked.connect(self.refresh)
        history.addWidget(refresh)
        layout.addLayout(history)

        self.tree = _ReportTree()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["时间", "任务", "结果", "问题", "时长", "问题摘要"])
        self.tree.setRootIsDecorated(True)
        self.tree.setObjectName("reportHistory")
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.tree.header()
        header.setStretchLastSection(False)
        for column, width in ((0, 118), (2, 102), (3, 76), (4, 90)):
            header.resizeSection(column, width)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(5, QHeaderView.Stretch)
        self.tree.itemActivated.connect(self._on_double_click)
        self.tree.itemSelectionChanged.connect(self._sync_open_action)
        self.search.textChanged.connect(self._filter_entries)
        self.outcome_filter.currentIndexChanged.connect(self._filter_entries)
        layout.addWidget(self.tree, 1)

        hint = QLabel("双击记录或按回车查看截图、问题和日志。筛选仅影响记录列表，顶部统计涵盖近 7 天。")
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

        self._entries = entries
        today = datetime.now().date()
        start = (today - timedelta(days=6)).isoformat()
        recent = [e for e in entries if start <= str(e.get("started_at") or "")[:10] <= today.isoformat()]
        success = sum(e.get("outcome") == "success" for e in recent)
        failed = sum(e.get("outcome") == "failed" for e in recent)
        stopped = sum(e.get("outcome") == "stopped" for e in recent)
        if recent:
            total_seconds = sum(entry_seconds(e) for e in recent)
            rate = success * 100 // len(recent)
            hours, remainder = divmod(total_seconds, 3600)
            minutes = remainder // 60
            duration = f"{hours} 小时 {minutes} 分" if hours else f"{minutes} 分 {remainder % 60} 秒"
            values = (f"{rate}%", f"{len(recent)} 次", duration)
        else:
            values = ("—", "0 次", "—")
        self._summary_text = f"共 {len(entries)} 次" if entries else "暂无运行记录"
        self.ring.setToolTip(f"近 7 天成功 {success} 次，失败 {failed} 次，已停止 {stopped} 次")
        for widget, text in zip(self.metrics, values):
            widget.setText(text)
        self.ring.fraction = success / len(recent) if recent else 0
        self.ring.update()

        self._filter_entries()

    def _reset_filter(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.outcome_filter):
            self.search.clear()
            self.outcome_filter.setCurrentIndex(0)
        self._filter_entries()

    def _sync_open_action(self):
        selected = self.tree.selectedItems()
        self.open_action.setEnabled(bool(selected and selected[0].data(0, Qt.UserRole)))
        self.review_action.setEnabled(self._review_handler() is not None)

    def _review_handler(self):
        selected = self.tree.selectedItems()
        games = selected[0].data(0, Qt.UserRole + 2) if selected else None
        if games:
            for module in REGISTRY.modules:
                if module.key in games and hasattr(module, "open_pending_review"):
                    return module.open_pending_review
        return None

    def _review_selected(self):
        handler = self._review_handler()
        if handler:
            handler(self)

    def _filter_entries(self):
        query = self.search.text().strip().casefold()
        kind = self.outcome_filter.currentData()
        filtered = bool(query or kind)
        self.reset_filter.setEnabled(filtered)
        entries = []
        for entry in self._entries:
            if kind == "issues":
                if not entry.get("issues"):
                    continue
            elif kind and kind != entry.get("outcome"):
                continue
            if query:
                fields = [entry.get("started_at"), entry_display_label(entry), issue_summary(entry),
                          *(entry.get("task_keys") or [])]
                for issue in entry.get("issues") or []:
                    fields.append(issue.get("message") if isinstance(issue, dict) else issue)
                if not any(query in str(value or "").casefold() for value in fields):
                    continue
            entries.append(entry)
        self.summary.setText(f"显示 {len(entries)} / {len(self._entries)} 次"
                             if filtered else self._summary_text)
        current = self.tree.currentItem()
        previous = current.data(0, Qt.UserRole) if current and current.isSelected() else None
        collapsed = {item.data(0, Qt.UserRole + 1) for item in
                     (self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount()))
                     if not item.isExpanded()}
        self.tree.clear()
        self.open_action.setEnabled(False)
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

        self.tree.empty_message = ""
        if not grouped:
            self.tree.empty_message = ("没有匹配的运行记录，请重置筛选。" if filtered
                                       else "任务运行并保存报告后，记录会出现在这里。")
        self.tree.setAccessibleDescription(self.tree.empty_message)
        self.tree.viewport().update()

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
            day_item.setFlags(Qt.ItemIsEnabled)
            font = day_item.font(0)
            font.setBold(True)
            day_item.setFont(0, font)
            self.tree.addTopLevelItem(day_item)
            day_item.setFirstColumnSpanned(True)
            day_item.setData(0, Qt.UserRole + 1, day)
            day_item.setExpanded(filtered or day not in collapsed)

            for entry in day_entries:
                started = str(entry.get("started_at", ""))
                clock = started[11:16] if len(started) >= 16 else started
                outcome = str(entry.get("outcome") or "")
                label, colour = outcome_meta.get(outcome, ("已运行", QColor(ink(NEUTRAL[0]))))
                issues = len(entry.get("issues") or [])
                seconds = entry_seconds(entry)
                duration = (
                    f"{seconds // 3600}:{(seconds % 3600) // 60:02d}:{seconds % 60:02d}"
                    if seconds >= 3600
                    else f"{seconds // 60}:{seconds % 60:02d}"
                ) if started and entry.get("ended_at") else "—"
                child = QTreeWidgetItem(
                    [
                        clock,
                        entry_display_label(entry),
                        label,
                        f"{issues} 个" if issues else "无",
                        duration,
                        issue_summary(entry),
                    ]
                )
                child.setForeground(2, colour)
                symbol = {"success": "harvest", "failed": "failed", "stopped": "stopped"}.get(outcome)
                if symbol:
                    child.setIcon(2, QIcon(glyph(symbol, 16)))
                if type(entry.get("execution_seconds")) in (int, float):
                    child.setToolTip(4, f"总时长 {duration}，其中任务执行 {entry['execution_seconds']:.1f} 秒")
                child.setToolTip(5, child.text(5))
                child.setForeground(5, colour if outcome == "failed" else QColor(ink(TEXT_MUTED)))
                if issues:
                    child.setForeground(3, QColor(ink(STOPPED[0])))
                child.setData(0, Qt.UserRole, str(entry.get("report_path") or ""))
                child.setData(0, Qt.UserRole + 2, list(entry.get("game_keys") or ()))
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
                if previous and previous == child.data(0, Qt.UserRole) and day_item.isExpanded():
                    self.tree.setCurrentItem(child)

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
        selected = self.tree.selectedItems()
        if selected:
            self._on_double_click(selected[0], 0)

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

    def _repair_reports(self) -> None:
        try:
            stats = check_history(repair=True, details=True)
        except OSError as exc:
            QMessageBox.warning(self, "运行报告", f"无法保存报告索引：{exc}")
            return
        self.refresh()
        QMessageBox.information(
            self, "运行报告",
            f"已补全 {stats['repaired']} 条记录，保留 {stats['legacy']} 份旧版报告，"
            f"跳过 {stats['damaged']} 个不完整目录。"
            + "".join(f"\n{row['folder']} · {row['reason']}" for row in stats.get("details", [])),
        )

    def _cleanup_reports(self) -> None:
        before = len(load_history())
        try:
            prune_reports()
        except OSError as exc:
            QMessageBox.warning(self, "运行报告", f"无法清理旧报告：{exc}")
            return
        after = len(load_history())
        self.refresh()
        QMessageBox.information(
            self, "运行报告", f"已清理旧报告：保留 {after} 条（清理前 {before} 条）。"
        )
