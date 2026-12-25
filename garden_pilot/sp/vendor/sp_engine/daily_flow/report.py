"""统一执行报告。默认不含邮件正文、原始 OCR 或截图。"""
from dataclasses import asdict, dataclass, field
from datetime import datetime
import json
from pathlib import Path
import re
import secrets

from sp_engine.daily import DONE, UNKNOWN, Item, Observation
from sp_engine.daily_flow.contracts import ModuleResult, ModuleStatus

# 原生任务页逐项展示。只换说法，不改模块状态或核验口径。
DONE_GROUP, SKIPPED, NOT_STARTED, TO_VERIFY, UNFINISHED = '已完成', '已跳过', '未开始', '待核验', '未完成'
GROUPS = (DONE_GROUP, SKIPPED, NOT_STARTED, TO_VERIFY, UNFINISHED)
_LABELS = {
    ModuleStatus.COMPLETED: (DONE_GROUP, '已完成'),
    ModuleStatus.SKIPPED_NO_WORK: (SKIPPED, '已跳过（无可领）'),
    ModuleStatus.SKIPPED_COOLDOWN: (SKIPPED, '已跳过（冷却中）'),
    ModuleStatus.NOT_AUTHORIZED: (SKIPPED, '已跳过（未授权）'),
    ModuleStatus.NOT_IMPLEMENTED: (SKIPPED, '已跳过（缺少适配）'),
    ModuleStatus.PENDING: (NOT_STARTED, '未开始'),
    ModuleStatus.UNCERTAIN: (TO_VERIFY, '待核验（结果不明）'),
    ModuleStatus.UNCONFIRMED: (TO_VERIFY, '待核验（结果未确认）'),
    ModuleStatus.PARTIAL: (UNFINISHED, '未完成（部分完成）'),
    ModuleStatus.NOT_RETURNED: (UNFINISHED, '未完成（未确认返回）'),
    ModuleStatus.FAILED: (UNFINISHED, '失败'),
}
RESULT_PREFIX = '结果 · '
RESULT_COUNTS = '结果统计'
_REASON_LIMIT = 80
# 说明由代码写入，个别会带异常原文。展示前再去掉异常原文、本地路径和长数字串（如 UID）。
_EXCEPTION = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_.]*)\s*:\s.*$', re.S)
_PATH = re.compile(r'[^\s=，。；：、（）()「」]*(?:\\|/[^\s/，。；（）()]*/)[^\s，。；（）()「」]*')
_DIGITS = re.compile(r'\d{6,}')


_OPERATION = re.compile(r'操作=([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+)')
_TIME = re.compile(r'时间=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2}|Z)?)')
_RECORD = re.compile(r'(?:待核文件=|记录文件 )(\S+?)(?:（|\s|$)')
_FILE_NAME = re.compile(r'[A-Za-z0-9_.-]+')
PENDING_ROW = '上轮操作待核验'


def pending_summary(text: str) -> str | None:
    """待核验记录提示只留操作名、时间和记录文件名，不带本机路径或预期说明。"""
    text = text or ''
    if 'estate-pending.txt' in text and '旧的' in text:
        return '存在旧的地产待核验记录，请人工核对并归档 · 记录文件 estate-pending.txt'
    if '待核文件=' not in text and not ('未核验' in text and '记录文件 ' in text):
        return None
    parts = _safe_parts(text)
    if '无法读取' in text or '格式异常' in text:
        parts.append('记录无法读取，原样保留')
    head = '咖啡工坊 20 行程领奖记录未核验' if '咖啡工坊' in text else '存在未核验的操作记录'
    return head + '，请人工核对：' + ' · '.join(parts or ['详情见记录文件'])


def _safe_parts(text: str) -> list[str]:
    parts = []
    operation, created, record = _OPERATION.search(text), _TIME.search(text), _RECORD.search(text)
    if operation:
        parts.append('操作 ' + operation.group(1))
    if created:
        parts.append('时间 ' + created.group(1))
    if record:
        name = re.split(r'[\\/]', record.group(1))[-1]
        if _FILE_NAME.fullmatch(name):
            parts.append('记录文件 ' + name)
    return parts


def record_summary(record) -> str:
    """待核验记录管理窗口的一行摘要，与 pending_summary 同一套过滤：只留操作名、时间和记录文件名。"""
    # 文件名和操作名放在时间前，记录里伪造的「待核文件=」「操作=」不会先被匹配。
    detail = [f'待核文件={record.file_name}',
              f'操作={record.operation}' if record.operation else '',
              f'时间={record.created_at}' if record.created_at else '']
    return ' · '.join(_safe_parts(' '.join(part for part in detail if part)))


def _clean(text: str, limit: int | None = _REASON_LIMIT) -> str:
    pending = pending_summary(text)
    if pending:  # 记录提示整段改写，不截断时间。
        return pending
    error = _EXCEPTION.match(text or '')
    if error:  # 「类型: 原文」整段只留类型，原文可能带识别文字或路径。
        return f'运行异常（{error.group(1)}）'
    parts = []
    for part in re.split(r'[；;\n]+', text or ''):
        part = part.strip()
        if not part:
            continue
        part = _DIGITS.sub('〈数字已隐藏〉', _PATH.sub('〈本地路径〉', part)).replace('@', '＠')
        if part not in parts:
            parts.append(part)
    text = '；'.join(parts)
    return text if limit is None or len(text) <= limit else text[:limit - 1] + '…'


def status_label(result: ModuleResult) -> tuple[str, str]:
    """返回 (分组, 中文状态)。中途状态说明本项被打断，按未完成展示。"""
    return _LABELS.get(result.status, (UNFINISHED, '未完成（已中断）'))


def display_reason(result: ModuleResult) -> str:
    return _clean(result.note) or ('已核验' if result.status is ModuleStatus.COMPLETED else '未给出原因')


def final_modules(modules: list[ModuleResult]) -> list[ModuleResult]:
    """同一模块只保留最后一次结果，位置按首次出现。"""
    latest: dict[str, ModuleResult] = {}
    for module in modules:
        latest[module.module_id] = module
    return list(latest.values())


def blocked_by_previous(report: 'DailyReport') -> str | None:
    """整轮开始前被上轮待核验记录拦下时，返回安全的记录摘要。

    编排器此时给每个启用项写同一份 UNCERTAIN（说明即记录提示，没有动作），并把提示作为第一条备注。
    本轮真实提交后结果不明的项目带动作或不同说明，不归入此类。构建期跳过的项目不影响判断。
    """
    if not (report.pending and report.notes and report.action_count == 0):
        return None
    summary = pending_summary(report.notes[0])
    if summary is None:
        return None
    for module in report.modules:
        if module.status is ModuleStatus.NOT_AUTHORIZED:
            continue
        if not (module.status is ModuleStatus.UNCERTAIN and module.note == report.notes[0]
                and module.actions == 0 and module.verified_actions == 0):
            return None
    return summary


def _view(report: 'DailyReport') -> tuple[str | None, list[tuple[ModuleResult, str, str, str]]]:
    blocked = blocked_by_previous(report)
    view = []
    for module in final_modules(report.modules):
        if blocked and module.status is ModuleStatus.UNCERTAIN:
            view.append((module, NOT_STARTED, '未开始', ''))
        else:
            group, label = status_label(module)
            view.append((module, group, label, display_reason(module)))
    return blocked, view


def result_rows(report: 'DailyReport') -> list[tuple[str, str]]:
    """任务页逐项展示的 (键, 值)。完成项只写状态，其余写具体原因。"""
    blocked, view = _view(report)
    counts = {group: 0 for group in GROUPS}
    rows = [(PENDING_ROW, blocked)] if blocked else []
    for module, group, label, reason in view:
        counts[group] += 1
        value = label if not reason or module.status is ModuleStatus.COMPLETED else f'{label}：{reason}'
        rows.append((RESULT_PREFIX + module.display_name(), value))
    total = ' · '.join(f'{group} {counts[group]}' for group in GROUPS) if view else '本轮没有项目结果'
    if blocked:
        total += '；上轮操作待核验 1'
    return [(RESULT_COUNTS, total), *rows]


def format_results(report: 'DailyReport') -> str:
    return '\n'.join(f'{key}：{value}' for key, value in result_rows(report))


def insert_skipped(report: 'DailyReport', result: ModuleResult, order: int,
                   orders: dict[str, int]) -> None:
    """把构建模块时就跳过的项目按模块顺序放进报告；已在报告中的同名模块不重复加入。"""
    if any(module.module_id == result.module_id for module in report.modules):
        return
    index = next((i for i, module in enumerate(report.modules)
                  if orders.get(module.module_id, order) > order), len(report.modules))
    report.modules.insert(index, result)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


@dataclass
class DailyReport:
    run_id: str
    started_at: str
    finished_at: str | None = None
    overall_status: str = 'pending'
    modules: list[ModuleResult] = field(default_factory=list)
    action_count: int = 0
    verified_count: int = 0
    pending: bool = False
    returned_home: bool | None = None
    notes: list[str] = field(default_factory=list)

    @classmethod
    def create(cls) -> 'DailyReport':
        return cls(run_id=secrets.token_hex(4), started_at=_now())

    def finish(self, status: str) -> 'DailyReport':
        self.overall_status = status
        self.finished_at = _now()
        return self

    def summary(self) -> str:
        home = {True: '是', False: '否', None: '未确认'}[self.returned_home]
        status = {'completed': '完成', 'partial': '部分完成', 'not_authorized': '未授权',
                  'no_work': '无启用项目', 'busy': '已有任务在运行', 'uncertain': '结果待核验',
                  'not_returned': '未确认返回', 'failed': '有模块失败', 'unconfirmed': '结果未确认',
                  'timed_out': '总超时'}.get(self.overall_status, self.overall_status)
        return (f'一键日常 · {status} · 动作 {self.action_count} / '
                f'已核验 {self.verified_count} · 返回主界面 {home}')

    def to_observation(self) -> Observation:
        blocked, view = _view(self)
        # 旧记录的完整摘要只放在单独的记录行。仍保留保存报告异常等独立提示。
        note = '本轮未执行任何操作。' if blocked else self.summary() + '；' + result_rows(self)[0][1]
        notes = [text for text in (_clean(text, None) for text in self.notes) if text and text != blocked]
        if notes:
            note += '；' + '；'.join(dict.fromkeys(notes))
        items = tuple(Item(module.display_name(), 'pending' if group == NOT_STARTED else module.status.value,
                           reason, DONE if module.status is ModuleStatus.COMPLETED else UNKNOWN, '模块')
                      for module, group, label, reason in view)
        if blocked:
            detail = blocked.replace('操作 training:training_reward ·', '历练领奖 ·')
            items = (Item(PENDING_ROW, ModuleStatus.UNCERTAIN.value, detail, UNKNOWN, '记录'), *items)
        return Observation('一键日常', items, 'OK BaseTask · 自动执行', note)

    def as_dict(self) -> dict:
        data = asdict(self)
        data['modules'] = [module.as_dict() for module in self.modules]
        return data

    def save(self, directory: Path | str | None = None) -> Path:
        folder = Path(directory or 'reports/daily')
        folder.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r'[^0-9A-Za-z_.-]+', '_', self.run_id) or 'run'
        date = self.started_at[:10]
        target = folder / f'{date}-{safe_id}.json'
        tmp = target.with_suffix(target.suffix + '.tmp')
        tmp.write_text(json.dumps(self.as_dict(), ensure_ascii=False, indent=2), encoding='utf8')
        tmp.replace(target)
        return target
