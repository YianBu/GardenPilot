"""白银之城（SP）· 只读核对记录，人工确认后逐笔归档。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QMessageBox, QPushButton, QVBoxLayout,
)

from garden_pilot.runtime.engine.scope import engine_scope
from .. import engine_config


def pending_count():
    """只读取记录快照，引擎忙时延后统计。"""
    try:
        with engine_scope(lambda: False) as acquired:
            if acquired:
                engine_config.prepare_paths()
                from garden_pilot.sp.engine.daily_flow import journal

                return len(journal.list_pending_records())
    except (ImportError, OSError, RuntimeError, ValueError):
        pass
    return None


def open_pending(parent):
    try:
        with engine_scope(lambda: False) as acquired:
            if not acquired:
                raise RuntimeError("引擎正忙，请在任务结束后查看。")
            engine_config.prepare_paths()
            from garden_pilot.sp.engine.daily_flow import journal
        dialog = PendingDialog(parent, journal)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        QMessageBox.warning(parent, "待核验记录", str(exc))


class PendingDialog(QDialog):
    def __init__(self, parent, api, journal=None):
        super().__init__(parent)
        self.api = api
        self.journal = journal or api.ActionJournal()
        self.records = []
        self.setWindowTitle("白银之城 · 待核验记录")
        self.resize(630, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        hint = QLabel("请先在游戏内核对领取结果。归档会解除该笔保护并保存副本，不会领取、重跑或标记为到账。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.items = QListWidget()
        self.items.currentRowChanged.connect(self.show_record)
        layout.addWidget(self.items, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.detail)
        buttons = QHBoxLayout()
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh)
        buttons.addWidget(refresh)
        buttons.addStretch()
        self.archive = QPushButton("核对后归档…")
        self.archive.setAutoDefault(False)
        self.archive.clicked.connect(self.archive_selected)
        buttons.addWidget(self.archive)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self):
        self.records = []
        self.items.clear()
        self.archive.setEnabled(False)
        try:
            self.records = self.api.list_pending_records(self.journal)
        except (OSError, ValueError) as exc:
            self.detail.setText(self.api.read_error_text(exc))
            return
        self.items.addItems([r.short_reason for r in self.records])
        self.items.setCurrentRow(-1)
        self.show_record(-1)

    def show_record(self, index):
        row = self.records[index] if 0 <= index < len(self.records) else None
        self.archive.setEnabled(bool(row and row.archivable and row.digest))
        if row is None and len(self.records) == 1:
            # 直接展示唯一记录，归档仍需用户显式选中。
            row = self.records[0]
        if row is None:
            self.detail.setText("请选择一笔记录查看核对方法。" if self.records else "当前没有待核验记录。")
        else:
            self.detail.setText("\n".join(filter(None, [row.scope, row.check_hint(), row.refusal])))

    def archive_selected(self):
        index = self.items.currentRow()
        if not self.archive.isEnabled() or not 0 <= index < len(self.records):
            return
        row = self.records[index]
        if QMessageBox.question(
            self, "确认归档这一笔",
            f"{row.short_reason}\n\n已在游戏内核对这笔操作，确认解除保护并归档？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        # 确认期间定时计划仍可能启动，实际归档前再次检查宿主与子会话。
        busy = getattr(self.parentWidget().window(), "_any_run_active", None)
        if not busy or busy():
            QMessageBox.warning(self, "暂时无法归档", "请在所有任务结束后再归档。")
            return
        try:
            self.api.archive_pending_record(row, confirmed=True, journal=self.journal)
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "归档未完成", str(exc))
        self.refresh()
