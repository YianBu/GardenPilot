"""Schedule progress, backed by the existing bounded schedule log."""

from datetime import datetime

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from .ui_theme import current_theme, ink, set_themed_style
from .ui_art import STATE_INK, glyph, illustration, set_symbol


def next_plan(plans, one_offs, now: datetime, *, skip_reason=None, skipped=None) -> tuple[datetime, str] | None:
    """与后台共用计划筛选和防重判断。未来标记按候选时间的逻辑日读取。"""
    from .orchestration.plan import select_plan

    def marked(item, moment):
        reason = skip_reason(item, moment) if skip_reason else ""
        if reason and skipped is not None and moment.date() == now.date():
            skipped.append(f"{item.name}：{reason}")
        return bool(reason)

    candidates = []
    for plan in plans:
        if not plan.enabled or not plan.active_task_keys:
            continue
        moment = plan.next_run(now)
        # 每份接管最多排除一天，另预留当日与下一个逻辑日。
        for _ in range(len(one_offs) + 2):
            if moment is None:
                break
            if select_plan(plan, moment.date().isoformat(), one_offs).keys and not marked(plan, moment):
                candidates.append((moment, plan.name))
                break
            moment = plan.next_run(moment)
    for item in one_offs:
        moment = item.scheduled_at()
        if moment and moment > now and not marked(item, moment):
            candidates.append((moment, f"{item.game_label}一次性计划"))
    return min(candidates, default=None)


def next_plan_hint(plans, one_offs, now: datetime) -> str:
    upcoming = next_plan(plans, one_offs, now)
    if not upcoming:
        return "暂无待运行的计划。"
    moment, name = upcoming
    day = "今天" if moment.date() == now.date() else moment.strftime("%m 月 %d 日")
    return f"下个计划时间为{day} {moment:%H:%M}，{name}。"


class Timeline(QWidget):
    """Render only the four latest lines. Full text remains available in the log."""

    def __init__(self, log):
        super().__init__()
        self.log = log
        self.events = []
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setMinimumHeight(184)
        log.textChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        block = self.log.document().lastBlock()
        self.events = []
        while block.isValid() and len(self.events) < 4:
            line = block.text().strip()
            block = block.previous()
            if not line:
                continue
            stamp, _, message = line.partition(" ")
            if len(stamp) != 8 or stamp[2:3] != ":":
                stamp, message = "", line
            kind = "info"
            if any(word in message for word in ("失败", "错误", "超时")):
                kind = "failed"
            elif any(word in message for word in ("停止", "跳过", "等待")):
                kind = "pending"
            elif message.startswith("完成模块") or message.endswith(("完成", "成功", "已完成。", "已领取")):
                kind = "done"
            elif not self.events and message.startswith(("步骤：", "开始运行")):
                kind = "running"
            self.events.append((stamp, message, kind))
            if message.startswith(("后台计划触发：", "开始运行：")):
                break
        self.setAccessibleName("\n".join(f"{t} {line}" for t, line, _ in self.events) or "暂无运行记录")
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            font = self.font()
            font.setPixelSize(13)
            painter.setFont(font)
            line_height = min(64, self.height() // 4)
            painter.setPen(QColor(ink(STATE_INK["info"])))
            if not self.events:
                painter.drawText(self.rect(), Qt.AlignCenter, "正在等待本次运行记录…")
                return
            for index, (stamp, message, kind) in enumerate(self.events):
                y = line_height * index
                if index + 1 < len(self.events):
                    painter.setPen(QColor(ink("#D5DECF")))
                    painter.drawLine(8, y + 20, 8, y + line_height - 2)
                painter.drawPixmap(0, y + 1, glyph("harvest" if kind == "done" else kind))
                painter.setPen(QColor(ink(STATE_INK["info"])))
                font.setFamily("Consolas")
                painter.setFont(font)
                painter.drawText(29, y + 14, stamp)
                font.setFamily("Microsoft YaHei UI")
                painter.setFont(font)
                painter.setPen(QColor(ink(STATE_INK[kind] if kind in ("running", "failed") else "#21372C")))
                text = painter.fontMetrics().elidedText(message, Qt.ElideRight, self.width() - 30)
                painter.drawText(29, y + 37, text)


class NextRun(QWidget):
    """Time remaining, with the theme artwork confined to the trailing edge."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(74)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(2)
        self.value = QLabel()
        self.value.setObjectName("scheduleTime")
        self.when = QLabel()
        self.when.setTextFormat(Qt.PlainText)
        self.when.setObjectName("paperHint")
        for label in (self.value, self.when):
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            layout.addWidget(label)

    def set_upcoming(self, upcoming, now):
        if upcoming is None:
            self.value.setText("—")
            self.when.setText("可手动运行计划")
            self.when.setToolTip("")
            return
        moment, name = upcoming
        seconds = max(0, int((moment - now).total_seconds()))
        hours, rest = divmod(seconds, 3600)
        self.value.setText(f"{hours:02d}:{rest // 60:02d}:{rest % 60:02d}")
        days = (moment.date() - now.date()).days
        day = {0: "今天", 1: "明天"}.get(days, moment.strftime("%m 月 %d 日"))
        when = f"{day} {moment:%H:%M}  ·  {name}"
        self.when.setToolTip(when)
        self.when.setText(self.when.fontMetrics().elidedText(when, Qt.ElideRight, max(160, self.width() - 64)))

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setOpacity(.34)
            illustration("right").render(painter, QRectF(self.width() - 78, 0, 78, 72))


class CompletionWeek(QWidget):
    """One segment per game completed on each of the last seven reset days."""

    def __init__(self):
        super().__init__()
        self.counts = []
        self.total = 0
        self.setMinimumHeight(52)
        self.setMaximumHeight(108)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)

    def set_counts(self, counts, total):
        self.counts = counts
        self.total = total
        summary = "\n".join(f"{day}  完成 {n} / {total} 款" for day, n in counts)
        self.setToolTip(summary)
        self.setAccessibleName("近 7 天每日任务完成数\n" + summary)
        self.update()

    def paintEvent(self, event):
        if not self.counts or not self.total:
            return
        theme = current_theme()
        column = self.width() / len(self.counts)
        width = min(25, column * .54)
        step = (self.height() - 21) / self.total
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            font = self.font()
            font.setPixelSize(12)
            painter.setFont(font)
            for i, (day, count) in enumerate(self.counts):
                today = i == len(self.counts) - 1
                x = column * i
                painter.setPen(Qt.NoPen)
                for j in range(self.total):
                    painter.setBrush(QColor(theme.accent if j < count else theme.line))
                    rect = QRectF(x + (column - width) / 2, (self.total - j - 1) * step, width, step - 2)
                    painter.drawRoundedRect(rect, 3, 3)
                painter.setPen(QColor(theme.accent if today else theme.muted))
                painter.drawText(QRectF(x, self.height() - 18, column, 18),
                                 Qt.AlignCenter, "今天" if today else day[-2:])


class ProgressPanel(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("paperPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 19, 20, 16)
        layout.setSpacing(10)
        head = QHBoxLayout()
        self.mark = QLabel()
        head.addWidget(self.mark)
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.title, 1)
        self.clear_button = QPushButton("清空日志")
        self.clear_button.setObjectName("paperLink")
        self.clear_button.hide()
        head.addWidget(self.clear_button)
        layout.addLayout(head)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("paperHint")
        self.status.setFixedHeight(52)
        self.status.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.status)
        self.next_run = NextRun()
        layout.addWidget(self.next_run)
        rule = QFrame()
        rule.setObjectName("paperRule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        self.log = QPlainTextEdit()
        self.log.setObjectName("progressLog")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(800)
        self.log.setPlaceholderText("暂无运行记录。")
        self.log._auto_scroll = True
        self.stack = QStackedWidget()
        self.timeline = Timeline(self.log)
        self.stack.addWidget(self.timeline)
        self.stack.addWidget(self.log)
        self.overview = QWidget()
        self.overview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        body = QVBoxLayout(self.overview)
        body.setContentsMargins(0, 6, 0, 0)
        body.setSpacing(6)
        self.count = QLabel()
        self.count.setObjectName("scheduleGroupTitle")
        self.duration = QLabel()
        self.duration.setObjectName("paperHint")
        self.last = QLabel()
        self.last.setObjectName("scheduleGroupTitle")
        self.note = QLabel()
        self.note.setObjectName("paperHint")
        self.note.setWordWrap(True)
        self.note.setMaximumHeight(54)
        for label in (self.count, self.duration, self.last, self.note):
            label.setTextFormat(Qt.PlainText)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        body.addWidget(self.count)
        body.addWidget(self.duration)
        body.addStretch(1)
        week_header = QHBoxLayout()
        week_title = QLabel("近 7 天完成数")
        week_title.setObjectName("scheduleGroupTitle")
        week_header.addWidget(week_title)
        week_header.addStretch()
        legend = QLabel("每格 1 款")
        legend.setObjectName("scheduleMeta")
        week_header.addWidget(legend)
        body.addLayout(week_header)
        self.week = CompletionWeek()
        body.addWidget(self.week, 8)
        body.addStretch(1)
        body.addWidget(self.last)
        body.addWidget(self.note)
        body.addStretch(1)
        links = QHBoxLayout()
        self.reports = QPushButton("运行报告  →")
        self.reports.setObjectName("paperLink")
        self.retry = QPushButton()
        self.retry.setObjectName("paperLink")
        self.retry_key = ""
        self.retry.hide()
        links.addWidget(self.reports)
        links.addStretch(1)
        links.addWidget(self.retry)
        body.addLayout(links)
        self.stack.addWidget(self.overview)
        layout.addWidget(self.stack, 1)
        self.set_idle(None, datetime.now(), True)

    def set_idle(self, upcoming, now, enabled):
        title = "距离下次执行" if upcoming else ("暂无待运行计划" if enabled else "后台计划已关闭")
        self.next_run.set_upcoming(upcoming, now)
        self.set_summary("pending", title, self.next_run.when.text())

    def set_history(self, count, duration, last, note, failed=False, retry_key="", game=""):
        self.count.setText(count)
        self.duration.setText(duration)
        self.last.setText(last)
        self.note.setText(note)
        self.note.setToolTip(note)
        color = STATE_INK["failed"] if failed else STATE_INK["info"]
        set_themed_style(self.note, f"font-size: 13px; color: {color};")
        self.retry_key = retry_key
        self.retry.setVisible(bool(retry_key))
        self.retry.setText(f"重试{game}")

    def set_summary(self, kind, title, detail):
        idle = kind == "pending"
        self.next_run.setVisible(idle)
        self.status.setVisible(not idle)
        self._content = self.timeline if kind == "running" else self.overview
        if self.stack.currentWidget() is not self.log:
            self.stack.setCurrentWidget(self._content)
        if self.title.text() != title or self.title.property("kind") != kind:
            self.title.setText(title)
            self.title.setToolTip(title)
            self.title.setProperty("kind", kind)
            set_themed_style(self.title, f"font-size: 16px; font-weight: bold; color: {STATE_INK[kind]};")
            set_symbol(self.mark, "harvest" if kind == "done" else kind, 17)
        if self.status.text() != detail:
            self.status.setText(detail)
            self.status.setToolTip(detail)

    def show_log(self, checked):
        self.stack.setCurrentWidget(self.log if checked else self._content)
        self.clear_button.setVisible(checked)
        if checked:
            bar = self.log.verticalScrollBar()
            bar.setValue(bar.maximum())
