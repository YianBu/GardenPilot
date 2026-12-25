"""Schedule progress, backed by the existing bounded schedule log."""

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from .plans import one_off_games_on, strip_one_off_games
from .ui_theme import ink, set_themed_style
from .ui_art import STATE_INK, glyph, set_symbol


def next_plan_hint(plans, one_offs, now: datetime) -> str:
    candidates = []
    for plan in plans:
        moment = plan.next_run(now)
        if not plan.enabled or not moment:
            continue
        games = one_off_games_on(moment.date().isoformat(), one_offs)
        kept, _ = strip_one_off_games(plan.active_task_keys, games)
        if kept:
            candidates.append((moment, plan.name))
    candidates.extend(
        (moment, f"{item.game_label}一次性计划") for item in one_offs
        if (moment := item.scheduled_at()) and moment > now
    )
    if not candidates:
        return "暂无待运行的计划。"
    moment, name = min(candidates)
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
        self.setToolTip("\n".join(f"{t} {line}" for t, line, _ in self.events))
        self.setAccessibleName(self.toolTip() or "暂无运行记录")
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
                painter.drawText(self.rect(), Qt.AlignCenter, "运行后将在这里显示进度。")
                return
            for index, (stamp, message, kind) in enumerate(self.events):
                y = line_height * index
                if index + 1 < len(self.events):
                    painter.setPen(QColor(ink("#D5DECF")))
                    painter.drawLine(8, y + 20, 8, y + line_height - 2)
                painter.drawPixmap(0, y + 1, glyph(kind))
                painter.setPen(QColor(ink(STATE_INK["info"])))
                font.setFamily("Consolas")
                painter.setFont(font)
                painter.drawText(29, y + 14, stamp)
                font.setFamily("Microsoft YaHei UI")
                painter.setFont(font)
                painter.setPen(QColor(ink(STATE_INK[kind] if kind in ("running", "failed") else "#21372C")))
                text = painter.fontMetrics().elidedText(message, Qt.ElideRight, self.width() - 30)
                painter.drawText(29, y + 37, text)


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
        layout.addWidget(self.stack, 1)
        self.set_summary("pending", "当前空闲", "暂无待运行的计划。")

    def set_summary(self, kind, title, detail):
        if self.title.text() != title or self.title.property("kind") != kind:
            self.title.setText(title)
            self.title.setToolTip(title)
            self.title.setProperty("kind", kind)
            set_themed_style(self.title, f"font-size: 16px; font-weight: bold; color: {STATE_INK[kind]};")
            set_symbol(self.mark, kind, 17)
        if self.status.text() != detail:
            self.status.setText(detail)
        self.status.setToolTip(detail)

    def show_log(self, checked):
        self.stack.setCurrentWidget(self.log if checked else self.timeline)
        self.clear_button.setVisible(checked)
        if checked:
            bar = self.log.verticalScrollBar()
            bar.setValue(bar.maximum())
