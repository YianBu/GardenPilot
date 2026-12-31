"""Separation and reporting for the existing read-only daily inspection."""
from dataclasses import replace

from garden_pilot.sp.engine.daily import ROAM, TRAIN, Item, Observation
from garden_pilot.sp.engine.rewards import MAIL, SETTLE, SIGNS
from garden_pilot.sp.engine.rounds import DailyRound

INSPECTION = '一键日常巡检（只读）'
PRIVATE_MAIL = '邮件（专用隐私模式）'
MODULES = {
    '活动签到': SIGNS,
    '历练': (TRAIN, SETTLE),
    '城中漫游（基础只读）': (ROAM,),
    PRIVATE_MAIL: (MAIL,),
}


class DailyInspection:
    """Accumulate samples through DailyRound, not a task scheduler."""

    def __init__(self, selected):
        names = frozenset(selected)
        self.selected = tuple(name for name in MODULES if name in names)
        self.private_mail = PRIVATE_MAIL in self.selected
        self.active = (PRIVATE_MAIL,) if self.private_mail else self.selected
        self.pages = frozenset(page for name in self.active for page in MODULES[name])
        self.round = DailyRound()
        self.missed = 0

    def add(self, result):
        self.round.add(result if result.page in self.pages else Observation())

    def miss(self):
        self.missed += 1
        self.round.add(Observation())

    def complete(self):
        return bool(self.active) and all(any(page in self.round.pages for page in MODULES[name])
                                         for name in self.active)

    def summary(self):
        items = []
        for name, pages in MODULES.items():
            found = [self.round.pages[p] for p in pages if p in self.round.pages]
            if found:
                items.append(Item(name, '本轮已观察', '不表示日常任务已完成', group='模块'))
                items.extend(replace(r, name=f'{page.page} · {r.name}') for page in found for r in page.items)
            elif name in self.active:
                items.append(Item(name, '未确认', '本轮未取得连续一致的画面', group='模块'))
            elif name in self.selected:
                items.append(Item(name, '未运行', '邮件隐私模式独占，请关闭邮件后另跑普通巡检', group='模块'))
            else:
                items.append(Item(name, '未启用', '未运行', group='模块'))
        note = ('邮件专用：OCR 只读四个裁区。' if self.private_mail else
                '普通模式：请手动翻页，不要打开私密邮件；本模式使用整幅 OCR。')
        if not self.active:
            note = '没有启用任何模块，未额外采集或识别画面。'
        elif self.missed:
            note += f' 跳过 {self.missed} 次未能读取的画面；已确认的其他页保留。'
        return Observation(INSPECTION, tuple(items), '手动翻页 · 只读', note)
