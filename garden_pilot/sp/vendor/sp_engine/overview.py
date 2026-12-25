"""在线窗口和离线检查共用的只读 Qt 总览，以及待核验记录的查看和逐笔归档窗口。"""
from html import escape

from PySide6.QtCore import QObject, Qt, QTimer
from shiboken6 import isValid
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QTextEdit, QVBoxLayout)

from sp_engine.rounds import ROUND
from sp_engine.daily import DONE, READY, STATES, TODO, UNKNOWN
from sp_engine.daily_flow.journal import (ARCHIVE_DIR_NAME, PendingArchiveError, archive_pending_record,
                                    list_pending_records)
from sp_engine.daily_flow.report import record_summary

PENDING_LINK = 'ok-sp:pending-records'
PENDING_ENTRY = '查看与归档待核验记录'
_manager = None  # 唯一的管理窗口。独立顶层窗口，不随结果弹窗关闭或被新结果替换而销毁。


def open_pending_manager(journal=None, lease_manager=None):
    """打开或前置唯一的待核验记录窗口。已打开时只刷新并前置，不关闭正在进行的确认。"""
    global _manager
    if _manager is not None and isValid(_manager):
        if _manager.confirm_box is None:
            _manager.refresh()
        _manager.show()
        _manager.raise_()
        _manager.activateWindow()
        return _manager
    dialog = PendingRecordsDialog(None, journal, lease_manager)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.finished.connect(_forget_manager)
    _manager = dialog
    dialog.show()
    return dialog


def _forget_manager(_result=None):
    global _manager
    _manager = None


def pending_count(journal=None) -> int:
    """只读统计四类待核验记录。读取出错时返回 0，不影响结果显示。"""
    try:
        return len(list_pending_records(journal))
    except (OSError, ValueError):
        return 0


def add_pending_entry(layout, journal=None, lease_manager=None):
    """有待核验记录时在结果窗口底部加入口按钮（只读打开管理窗口）。没有记录时不加，返回 None。"""
    count = pending_count(journal)
    if not count:
        return None
    button = QPushButton(f'{PENDING_ENTRY}（{count} 笔）')
    button.clicked.connect(lambda: open_pending_manager(journal, lease_manager))
    layout.addWidget(button)
    return button


def attach_pending_entry(layout, journal=None, lease_manager=None):
    """结果窗口的入口：布局里的总览已显示链接时不重复添加。"""
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if isinstance(widget, Overview) and PENDING_ENTRY in widget.toPlainText():
            return None
    return add_pending_entry(layout, journal, lease_manager)


class PendingWatch(QObject):
    """启动时和之后定时只读检查待核验记录；出现新的记录集合时弹出不抢焦点的提示。

    只在没有任务持有窗口租约时提示，避免运行中弹窗遮挡游戏。提示关闭后同一批记录不再重复提示。
    咖啡和红藤商店记录不阻止一键日常，任务也不会报错，所以要靠这里给出入口。
    """

    def __init__(self, parent=None, journal=None, lease_manager=None, interval_ms=15000):
        super().__init__(parent)
        self.journal = journal
        self.lease_manager = lease_manager
        self.seen = frozenset()
        self.notice = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(interval_ms)
        QTimer.singleShot(0, self.check)

    def lease_busy(self) -> bool:
        from sp_engine.daily_flow.actions import default_lease_manager
        manager = self.lease_manager or default_lease_manager()
        # 只读查看，不去取租约，避免恰好与任务启动争抢。
        return getattr(manager, '_owner', None) is not None

    def check(self):
        if self.lease_busy():
            return None
        try:
            records = list_pending_records(self.journal)
        except (OSError, ValueError):
            return None
        key = frozenset((record.file_name, record.digest) for record in records)
        if key == self.seen:
            return None
        self.seen = key
        if not records:
            return None
        return self.show_notice(records)

    def show_notice(self, records):
        if self.notice is not None and isValid(self.notice):
            self.notice.close()
        notice = QDialog()
        notice.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        notice.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        notice.setWindowTitle('待核验记录')
        layout = QVBoxLayout(notice)
        names = '、'.join(dict.fromkeys(record.title for record in records))
        label = QLabel(f'有 {len(records)} 笔待核验记录（{names}），会阻止对应的自动领取。'
                       '请先在游戏内核对结果，再决定是否归档。')
        label.setWordWrap(True)
        layout.addWidget(label)
        button = QPushButton(PENDING_ENTRY)
        button.clicked.connect(lambda: (open_pending_manager(self.journal, self.lease_manager), notice.close()))
        layout.addWidget(button)
        self.notice = notice
        notice.show()
        return notice


class PendingRecordsDialog(QDialog):
    """只读列出待核验记录；玩家选中一笔并再次确认后才归档该笔。关闭或取消不改变任何文件。"""

    def __init__(self, parent=None, journal=None, lease_manager=None):
        super().__init__(parent)
        self.journal = journal
        self.lease_manager = lease_manager
        self.records = []
        self.confirm_box = None
        self.setWindowTitle('待核验记录')
        self.resize(640, 420)
        layout = QVBoxLayout(self)
        intro = QLabel('领取前写下的记录。结果不明时保留，用来防止重复领取。请先在游戏内核对该笔操作是否已生效；'
                       f'能确认后才归档。归档把原记录移入 configs/{ARCHIVE_DIR_NAME} 保存，'
                       '不会领取、重跑或记为到账。')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.show_detail)
        layout.addWidget(self.list, 2)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.detail, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.refresh_button = QPushButton('刷新')
        self.refresh_button.clicked.connect(self.refresh)
        self.archive_button = QPushButton('已人工核对，归档所选记录…')
        self.archive_button.clicked.connect(self.archive_selected)
        close = QPushButton('关闭')
        close.clicked.connect(self.reject)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch(1)
        buttons.addWidget(self.archive_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self):
        try:
            self.records = list_pending_records(self.journal)
        except (OSError, ValueError) as error:  # 读取失败或记录对象不对时不显示任何可归档项。
            self.records = []
            self.status.setText(f'无法读取记录目录（{type(error).__name__}），记录保持原样。')
        self.list.clear()
        for record in self.records:
            self.list.addItem(QListWidgetItem(f'{record.title} · {record.status}'))
        if self.records:
            self.list.setCurrentRow(0)
        else:
            self.detail.setText('当前没有待核验记录。')
        self.show_detail(self.list.currentRow())

    def selected(self):
        row = self.list.currentRow()
        return self.records[row] if 0 <= row < len(self.records) else None

    def show_detail(self, _row=None):
        record = self.selected()
        self.archive_button.setEnabled(record is not None and record.archivable)
        if record is None:
            return
        lines = [record_summary(record), '状态：' + record.status, '影响：' + record.scope,
                 '核对方法：' + record.check_hint()]
        if not record.archivable:
            lines.append('不能归档：' + record.refusal)
        self.detail.setText('\n'.join(lines))

    def ask_confirm(self, record) -> bool:
        text = (f'请确认已在游戏内核对这笔记录：\n{record_summary(record)}\n\n'
                f'归档后解除它的保护：{record.scope}\n'
                f'原记录移入 configs/{ARCHIVE_DIR_NAME} 保留。归档不代表到账，不会领取、重跑或计入已核验。')
        # 堆上创建、不挂父窗口：任何窗口在确认期间被关闭或销毁都不会连带删除正在运行的确认框。
        box = QMessageBox(QMessageBox.Icon.Question, '确认归档这一笔记录', text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setEscapeButton(QMessageBox.StandardButton.No)
        box.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.confirm_box = box
        try:
            box.exec()
            clicked = box.clickedButton() if isValid(box) else None
            answer = box.standardButton(clicked) if clicked is not None else None
        finally:
            if isValid(self):
                self.confirm_box = None
            if isValid(box):
                box.deleteLater()
        return isValid(self) and answer == QMessageBox.StandardButton.Yes

    def archive_selected(self):
        record = self.selected()
        if record is None or not record.archivable:
            return
        confirmed = self.ask_confirm(record)
        if not isValid(self):  # 确认期间窗口已被销毁：不归档。
            return
        if not confirmed:
            self.status.setText('已取消，记录保持原样。')
            return
        try:
            result = archive_pending_record(record, confirmed=True, journal=self.journal,
                                            lease_manager=self.lease_manager)
        except PendingArchiveError as error:
            message = '未归档：' + str(error)
        except OSError as error:  # 兜底：归档函数已把文件错误转为 PendingArchiveError，这里只防界面崩溃
            message = f'未归档：出现文件错误（{type(error).__name__}），保护以原位记录和保护标记为准；请刷新后核对。'
        else:
            message = (f'已归档 {result.file_name}，原记录保存为 {ARCHIVE_DIR_NAME}/{result.archived_name}。'
                       '这不代表到账。')
        self.refresh()
        self.status.setText(message)


class Overview(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.setStyleSheet('QTextEdit {background:#ffffff;color:#203041;border:1px solid #d9e0e6;padding:5px;}')
        self.pending_journal = None  # 测试用；默认读取 configs 下的记录

    def mouseReleaseEvent(self, event):
        href = self.anchorAt(event.position().toPoint())
        super().mouseReleaseEvent(event)
        if href == PENDING_LINK and event.button() == Qt.MouseButton.LeftButton:
            self.open_pending_manager()

    def open_pending_manager(self, journal=None, lease_manager=None):
        return open_pending_manager(journal or self.pending_journal, lease_manager)

    def show_observation(self, result):
        if result.page == UNKNOWN:
            self.setPlainText(result.report())
            return
        if result.page == '一键日常':
            labels = {'completed': '已核验', 'skipped_no_work': '无可领奖励',
                      'skipped_cooldown': '冷却中', 'partial': '部分完成', 'unconfirmed': '未确认',
                      'not_implemented': '缺少适配', 'not_authorized': '未启用', 'pending': '未执行',
                      'uncertain': '待核账', 'not_returned': '未返回', 'failed': '已停止'}
            lines = ['<h3>一键日常</h3>', escape(result.note), '<hr>']
            blocked = any(row.group == '记录' and row.value == 'uncertain' for row in result.items)
            not_started = []
            for row in result.items:
                if blocked and row.group == '记录':
                    lines.append(f'<p><b>{escape(row.name)}</b><br>{escape(row.evidence)}</p>')
                    continue
                if blocked and row.value == 'pending':
                    not_started.append(escape(row.name))
                    continue
                state = labels.get(row.value, row.value)
                color = '#147052' if row.value == 'completed' else '#7a4323'
                lines.append(f'<p><b>{escape(row.name)}</b>　'
                             f'<span style="color:{color}">{escape(state)}</span>'
                             f'<br>{escape(row.evidence)}</p>')
            if not_started:
                lines.append(f'<p><b>未开始（{len(not_started)} 项）</b><br>' + '、'.join(not_started) + '</p>')
            if (any(row.value == 'uncertain' for row in result.items)
                    or pending_count(self.pending_journal)):
                lines.append(f'<hr><p><a href="{PENDING_LINK}">{PENDING_ENTRY}</a>　'
                             '<small>先在游戏内核对结果；归档只移走记录，不代表到账。</small></p>')
            self.setHtml(''.join(lines))
            return
        colors = {READY: '#a14e00', TODO: '#1758a0', DONE: '#147052', UNKNOWN: '#576673'}
        if result.source == '地产专查':
            colors.update({'读数': '#1758a0', '预览': '#576673'})
        summary = '&nbsp; &nbsp; '.join(
            f'<b style="color:{colors[s]}">{s} {sum(row.state == s for row in result.items)}</b>'
            for s in STATES)
        lines = [f'<b>{escape(result.page)}</b> · {escape(result.source)} &nbsp; &nbsp; {summary}']
        if result.note:
            lines.append('<br>' + escape(result.note))
        lines.append('<table cellspacing="0" cellpadding="3" width="100%">'
                     '<tr bgcolor="#e7eef6"><td width="14%">状态</td><td width="40%">项目</td>'
                     '<td width="23%">进度或数值</td><td>识别依据</td></tr>')
        for i, row in enumerate(result.items):
            bg = '#f4f7fa' if i % 2 else '#ffffff'
            lines.append(f'<tr bgcolor="{bg}"><td><b style="color:{colors[row.state]}">{row.state}</b></td>'
                         f'<td>{escape(row.name)}</td><td>{escape(row.value)}</td>'
                         f'<td>{escape(row.evidence)}</td></tr>')
        scope = '仅汇总本轮各页最后稳定画面。' if result.page == ROUND else '仅统计本帧列出的项目。'
        footer = scope + '已领取只表示界面标记。'
        if result.source == '地产专查':
            footer = '左右两栏用 / 分隔，? 表示缺少读数。已领取仅表示画面核验通过。'
        lines.append('</table><small>' + footer + '</small>')
        self.setHtml(''.join(lines))
