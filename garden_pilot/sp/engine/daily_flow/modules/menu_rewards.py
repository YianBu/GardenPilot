"""主菜单里的声望和成就奖励。只看履迹当前页和成就总览。"""
from datetime import datetime
import hashlib
import json
import re

from garden_pilot.sp.engine.daily import Word, words_from_boxes
from garden_pilot.sp.engine.daily_flow.journal import archive_checked_record
from garden_pilot.sp.engine.daily_flow.modules.key_watch import KeyWatch, window_back
from garden_pilot.sp.engine.daily_flow.modules.pc_ui import page
from garden_pilot.sp.engine.daily_flow.modules.reward_cycle import RewardModule, FlowError
from garden_pilot.sp.engine.daily_flow.modules.reward_ui import ESC, HOME, MENU, Snapshot, Target
from garden_pilot.sp.engine.daily_flow.window_retry import INTERRUPTIONS

SECOND = 'menu_second'
REPUTATION = 'reward_reputation'
ACHIEVEMENT = 'reward_achievement'
# 只翻页或选级的动作：点的时候在哪一页、点哪里。都不在领取按钮上。
TURNS = {'reputation': {(MENU, 'rep_entry'), (REPUTATION, 'rep_level'), (SECOND, 'menu_back')},
         'achievement': {(MENU, 'menu_arrow'), (SECOND, 'achievement_entry'), (SECOND, 'menu_back')}}
# 记录写盘时的字段和次序，见 ActionJournal.begin。
FIELDS = ('token', 'module_id', 'action_id', 'target_key', 'expected_page', 'expected_effect', 'created_at', 'uncertain')
CLAIM_ALL = '全部领取', '一键领取'  # 成就总览右下角，12 月 26 日的客户端写「全部领取」


class MenuReader:
    def __init__(self, mode):
        self.mode = mode
        self.achievement_point = None

    @staticmethod
    def overlay_title(frame, task):
        # 一键日常一打开就会载入本模块，识图库等真要读字时再取。
        from garden_pilot.sp.engine.daily_flow.ocr import region_is
        return region_is(frame, task, (874, 182, 1046, 284), '获得道具')

    def __call__(self, frame, task, hit, home, menu, label):
        if self.mode == 'reputation':
            # 履迹页标题在 (108,51) 附近。
            title = hit('rep_title', 94, 37, 183, 96)
        else:
            # 成就页的标题贴在左上角（实测 1920×1080 在 (81,19)，履迹页在 (108,51)），搜索框放宽到左上角。
            title = hit('achievement_title', 60, 5, 220, 110)
        if title:
            left, top, right, bottom = (title[0] - 27, title[1] - 15, title[0] + 27, title[1] + 15)
            bright = int(frame[max(0, top):bottom, max(0, left):right, :3].max())
            if home or menu or label or bright < 200:
                _diag(task, f'画面被拦截 home={bool(home)} menu={bool(menu)} label={bool(label)} '
                            f'标题亮度={bright}', key='声望识别' if self.mode == 'reputation' else DIAG_ACHIEVEMENT)
                return Snapshot()
            if self.mode == 'reputation':
                return read_reputation(frame, task, hit)
            result = read_achievement(frame, task, hit)
            if target := result.target('achievement_claim'):
                self.achievement_point = target.point
            elif result.page == ACHIEVEMENT and self.achievement_point:
                # 字没读到但原位仍亮着，不能当作按钮消失。
                if button_state(frame, *self.achievement_point) == 'ready':
                    return Snapshot()
            return result
        if menu and not home:
            return read_menu(frame, task, hit, self.mode, bool(label))


def _words(frame, task):
    boxes = task.ocr(frame=frame[:, :, :3], threshold=.75, log=False, screenshot=False)
    return tuple(words_from_boxes(boxes, frame.shape[1], frame.shape[0]))


DIAG_ACHIEVEMENT = '成就识别'


def _diag(task, text, key='声望识别'):
    """页面上读不到东西时把卡在哪一步记到任务信息里，值变了才刷（日志里能直接看到）。"""
    setter = getattr(task, 'info_set', None)
    if callable(setter):
        try:
            setter(key, text)
        except Exception:  # noqa: BLE001 - 诊断失败不影响识别
            pass


def _level(frame, task):
    words = _words(frame, task)
    digits = [word for word in words if re.fullmatch('[1-9][0-9]{0,2}', word.text)]
    if len(digits) == 1:
        return int(digits[0].text)


def _menu_level(crop, task):
    # 声望数字是亮白色，背后转动的金色纹样会让 OCR 偶尔把 43 读成 843。
    # 只压暗主菜单的底纹，保留数字的灰度边缘。履迹页使用原图。
    import cv2
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    digits = cv2.convertScaleAbs(cv2.subtract(gray, 110), alpha=2)
    return _level(cv2.cvtColor(digits, cv2.COLOR_GRAY2BGR), task)


def _arrow(hit, **side):
    """主菜单左右两侧的翻页箭头。那一页有新内容时，右上角的「新」字盖住箭头上面三分之一，就只比露出来的部分，门槛不变。"""
    place = 'menu_arrow', 214, 490, 268, 544
    return hit(*place, threshold=.85, **side) or hit(*place, threshold=.85, below=10, **side)


def _rep_entry(frame, task, hit):
    """主菜单顶部的「声望」入口：模板优先，动态背景下模板分下降时用同位置 OCR 交叉确认。"""
    if hit('rep_entry', 914, 251, 1006, 300, threshold=.85):
        return True
    try:
        words = _words(frame[240:320, 880:1040], task)
    except Exception:
        return False
    return any('声望' in word.text for word in words)


def read_menu(frame, task, hit, mode, first):
    back = _arrow(hit)
    entry = hit('achievement_entry', 1420, 398, 1514, 510, threshold=.85)
    if back or entry:
        if first or not (back and entry):
            return Snapshot()
        return page(SECOND, (Target('menu_back', back), Target('achievement_entry', entry)))
    if not first:
        return Snapshot()
    if mode == 'reputation':
        if _rep_entry(frame, task, hit):
            level = _menu_level(frame[168:257, 880:1040], task)
            if level:
                return page(MENU, (Target('rep_entry', (960, 210)),), (level,))
    else:
        # 第二页的左箭头与首页右箭头方向相反。只比较箭头，不带右上角红点。
        arrow = _arrow(hit, mirror=True)
        if arrow:
            return page(MENU, (Target('menu_arrow', (1919-arrow[0], arrow[1])),))
    return page(MENU)


def button_state(frame, x, y):
    """只认字两侧都亮的底色。两侧都暗且接近灰色才算灰按钮。"""
    if not (80 <= x < 1840 and 14 <= y < 1066):
        return 'unknown'
    sides = [frame[y-10:y+10, a:a+16, :3].mean(axis=(0, 1)) for a in (x-76, x+60)]
    if all(color.mean() > 160 for color in sides):
        return 'ready'
    if all(color.mean() < 92 and color.max()-color.min() < 25 for color in sides):
        return 'grey'
    return 'unknown'


def _rep_current(frame, task, hit):
    """声望页左上角的「当前声望等级」标题：模板优先，背景纹饰压低模板分时用 OCR 兜底。"""
    if hit('rep_current', 89, 133, 260, 183):
        return True
    try:
        seen = [word.text for word in _words(frame[125:195, 80:300], task)]
    except Exception as error:  # noqa: BLE001
        seen = [f'OCR异常 {type(error).__name__}']
    if any('当前声望' in text and '等级' in text for text in seen):
        return True
    _diag(task, f'未认出「当前声望等级」标题，标题区读到{seen}')
    return False


REPUTATION_LABELS = ('已领取', '领取', '一键领取', '未达到该等级')
# 履迹页右侧选中等级的大数字：原裁剪在原生 1080p 帧上可能切字读不出，依次换略宽的裁剪兜底。
# 上下都要避开相邻等级（44 在 y≈480–540，42 在 y≈672 起），所以纵向只留 546–662 左右。
SELECTED_LEVEL_BOXES = ((552, 655, 1734, 1864), (548, 660, 1725, 1875), (546, 662, 1715, 1885),
                        (546, 662, 1700, 1900), (546, 662, 1660, 1900))


def _selected_level(frame, task):
    """读右侧选中等级：依次试裁剪框，取唯一一个纯数字词。返回 (等级或 None, 各框读到的词)。"""
    seen = []
    for top, bottom, left, right in SELECTED_LEVEL_BOXES:
        words = _words(frame[top:bottom, left:right], task)
        texts = [word.text for word in words]
        seen.append((f'{left}:{right}', texts))
        digits = [text for text in texts if re.fullmatch('[1-9][0-9]{0,2}', text)]
        if len(digits) > 1:
            return None, seen
        if len(digits) == 1:
            return int(digits[0]), seen
    return None, seen


def read_reputation(frame, task, hit):
    if not _rep_current(frame, task, hit):
        return Snapshot()
    level = _level(frame[177:249, 103:206], task)
    if not level:
        _diag(task, '未读出当前声望等级')
        return Snapshot()
    words = _words(frame[960:1020, 1380:1700], task)
    labels = [item for item in words if item.text in REPUTATION_LABELS]
    if len(labels) == 1:
        word = labels[0]
    elif len(words) == 1:
        word = words[0]
    else:
        word = None
    if word is None:
        _diag(task, f'读数不全 等级={level} 按钮={[item.text for item in words]}')
        return Snapshot()
    if not (.38 <= word.x <= .62 and .2 <= word.y <= .8):
        _diag(task, f'按钮位置异常 {word.text!r} x={word.x:.2f} y={word.y:.2f}')
        return Snapshot()
    label = word.text
    targets = []
    side = button_state(frame, 1540, 990)
    # 只有标题、当前等级和按钮都能定位，才尝试右侧最多五次的裁剪识别。
    selected, selected_seen = _selected_level(frame, task)
    if selected is None:
        # 弹窗关闭后右侧数字可能读不到。灰色「已领取」可以收尾，但不能据此点领取或切换等级。
        if label == '已领取' and side == 'grey' and not any(
                any(re.search(r'\d', text) for text in texts) for _, texts in selected_seen):
            return page(REPUTATION, payload=('done', level, None, None))
        _diag(task, f'未读出选中等级 当前={level} 按钮={label!r} 选中区={selected_seen}')
        return Snapshot()
    if label == '未达到该等级' and selected > level:
        return page(REPUTATION, payload=('locked', level, selected))
    if selected > level:
        _diag(task, f'选中等级 {selected} 高于当前等级 {level}，按钮={label!r}')
        return Snapshot()
    if label == '已领取' and side == 'grey':
        state = 'done'
    elif label in ('领取', '一键领取') and side == 'ready':
        state = 'ready'
        targets.append(Target('rep_claim', (1540, 990)))
    else:
        _diag(task, f'按钮状态不符 字={label!r} 底色={side} 等级={level}/{selected}')
        return Snapshot()

    # 较低的等级从选中行下方开始。只选最近的一行，切换后按新画面重新读。
    next_level = None
    for y in (698, 758, 818, 878):
        if hit('rep_tick', 1734, y-17, 1770, y+17):
            continue
        number = _level(frame[y-28:y+28, 1765:1836], task)
        if number and number < selected:
            targets.append(Target('rep_level', (1798, y)))
            next_level = number
            break
    return page(REPUTATION, tuple(targets), (state, level, selected, next_level))


def _achievement_words(frame, task):
    # 整页缩小认字容易漏掉「一」。分区留出按钮宽度，交界处按文字中心只收一次。
    for x, y in ((0, 440), (760, 440), (760, 0)):
        for word in _words(frame[y:y+640, x:x+1160], task):
            cx, cy = x+word.x*1160, y+word.y*640
            if (cx >= 960) == bool(x) and (cy >= 540) == bool(y):
                yield Word(word.text, cx/1920, cy/1080)


def read_achievement(frame, task, hit):
    words = tuple(_achievement_words(frame, task))
    total = next((w for w in words if w.text == '达成总数' and w.x < .15 and w.y > .8), None)
    if total is None:
        # 「达成总数」模板在部分画面（实测 1080p）达不到门槛，以同位置的 OCR 文字兜底。
        if not hit('achievement_total', 102, 920, 249, 986):
            _diag(task, f'未认出成就总览：达成总数模板未命中且 OCR 未读到该文字，词数={len(words)}',
                  key=DIAG_ACHIEVEMENT)
            return Snapshot()
        # 模板命中后再单独识别标题，不能仅凭模板与一张空白 OCR 结果判为已领。
        if not any(w.text == '达成总数' for w in _words(frame[900:1000, 80:280], task)):
            _diag(task, '达成总数局部复核未通过', key=DIAG_ACHIEVEMENT)
            return Snapshot()
    bad = next((w.text for w in words if any(key in w.text for key in ('商城', '破幕', '购买', '消耗', '确认', '取消'))), None)
    if bad is not None:
        _diag(task, f'成就页出现干扰词 {bad!r}', key=DIAG_ACHIEVEMENT)
        return Snapshot()
    buttons = [w for w in words if '领取' in w.text]
    if not buttons:
        if button_state(frame, 1754, 988) == 'ready':
            _diag(task, '按钮仍亮但未读清文字', key=DIAG_ACHIEVEMENT)
            return Snapshot()
        return page(ACHIEVEMENT, payload=('gone',))
    if len(buttons) != 1 or buttons[0].text not in CLAIM_ALL:
        _diag(task, f'领取按钮不唯一或文字不认识：{[w.text for w in buttons]}', key=DIAG_ACHIEVEMENT)
        return Snapshot()
    button = buttons[0]
    x, y = round(button.x*1920), round(button.y*1080)
    if not (1650 <= x <= 1830 and 930 <= y <= 1030):
        _diag(task, '领取文字不在右下角按钮区域', key=DIAG_ACHIEVEMENT)
        return Snapshot()
    # 多帧定位常在 (1753,988) 与 (1754,988) 间跳动。只归一已落在按钮中心附近的坐标。
    if abs(x-1754) <= 6 and abs(y-988) <= 6:
        x, y = 1754, 988
    near = [w.text for w in words if w is not button and abs(w.x*1920-x) < 170 and abs(w.y*1080-y) < 40]
    if near:
        _diag(task, f'按钮旁有其它文字 {near}', key=DIAG_ACHIEVEMENT)
        return Snapshot()
    state = button_state(frame, x, y)
    if state == 'grey':
        return page(ACHIEVEMENT, payload=('grey',))
    if state == 'ready':
        # 再单独看按钮，防止总览缩小识别时漏读旁边的小字或价格。
        local = _words(frame[max(0, y-30):y+30, max(0, x-160):x+160], task)
        if len(local) != 1 or local[0].text != button.text:
            _diag(task, f'按钮局部复核不一致 {[w.text for w in local]}', key=DIAG_ACHIEVEMENT)
            return Snapshot()
        return page(ACHIEVEMENT, (Target('achievement_claim', (x, y)),), ('ready',))
    _diag(task, f'按钮底色未知 state={state} 位置=({x},{y}) 文字={button.text!r}', key=DIAG_ACHIEVEMENT)
    return Snapshot()


class MenuReward(RewardModule):
    resume_pages = {SECOND}
    page_reader = MenuReader

    def check_pending(self, task, lease, gateway, record, add_note):
        """上次停在翻页或选级时留下的记录：确认回到主菜单后归档。领取记录和说不清的都不动。"""
        def keep(reason):
            add_note(f'{self.title}的旧记录没有自动归档：{reason}。记录保留，请人工核对。')
            return False

        target = page_turn(gateway.journal.for_module(self.module_id), record, self.mode)
        if not target:
            return keep('不能确定只是翻页或选级')
        menu = MenuReturn(self)
        note = menu.run(task, lease, gateway, keep_menu=True).note
        if not menu.confirmed:
            if not interrupted() and not menu.touched:
                return keep(f'没有确认回到主菜单（{note}）')  # 什么都没按过，页面还是开跑时那一页
            touched, back = menu.touched, window_back(task, lease, gateway)
            if back:
                # 只再试一次。还有没生效的按键时，先等它生效。
                menu = MenuReturn(self, menu.waiting)
                note = menu.run(task, lease, gateway, keep_menu=True).note
            if not menu.confirmed:
                keep(f'没有确认回到主菜单（{note}）')
                if touched or menu.touched or interrupted():
                    raise RuntimeError('核对翻页旧记录时停止')  # 总调度据此不再继续后面的项目
                return False
        archive_checked_record(
            record, journal=gateway.journal, lease=lease,
            basis=f'记录与程序翻页时写下的完全一致（{target}），连续两张新画面确认在主菜单，没有还没生效的按键',
            note='只是翻页/选级，未领取。不计到账，不补发动作。')
        add_note(f'{self.title}的旧记录已归档：只是翻页/选级，未领取。')
        return True

    def collect(self, current, counts, goto, move, claim):
        if current.page == HOME:
            current = goto(current, ESC, {MENU, SECOND})
        partial = False
        if self.mode == 'achievement':
            if current.page == MENU:
                current = move(current, 'menu_arrow', lambda v: v.page == SECOND)
            current = move(current, 'achievement_entry', lambda v: v.page == ACHIEVEMENT)

            def done(view):
                return (view.page == ACHIEVEMENT and view.payload in (('gone',), ('grey',))
                        and not view.target('achievement_claim'))

            if current.payload == ('ready',):
                current = claim(current, 'achievement_claim', done, require_overlay=True)
            elif not done(current):
                raise FlowError('未确认成就领取状态')
            note = '成就奖励已领取' if counts.verified else '没有可领的成就奖励'
        else:
            if current.page == SECOND:
                current = move(current, 'menu_back', lambda v: v.page == MENU)
            if not current.target('rep_entry'):
                raise FlowError('菜单入口未匹配，未点击')
            level, = current.payload
            wanted = level

            def selected(view):
                if view.page != REPUTATION:
                    return False
                state, current_level, row = view.payload[:3]
                return current_level == level and (
                    (row == wanted and state in ('ready', 'done')) or
                    (row is None and state == 'done' and wanted == level))

            def received(view):
                return (selected(view) and view.payload[0] == 'done'
                        and not any(t.key == 'rep_claim' for t in view.targets))

            unstable_rows = False

            def same_receipt(first, second):
                # 仅用于已确认并关闭奖励弹窗之后。两帧均已通过 received；
                # 右栏读数闪动时可以核销这笔，但不能用单帧坐标继续切换等级。
                nonlocal unstable_rows
                unstable_rows = first != second
                return received(first) and received(second)

            current = move(current, 'rep_entry', selected)
            while True:
                if current.payload[0] == 'ready':
                    unstable_rows = False
                    current = claim(current, 'rep_claim', received, require_overlay=True,
                                    after_close_equal=same_receipt)
                    if unstable_rows:
                        break
                if not current.target('rep_level'):
                    break
                if counts.verified >= 10:
                    partial = True
                    break
                lower = current.payload[3]
                if not lower or lower >= wanted:
                    raise FlowError('未确认声望等级或领取状态')
                wanted = lower
                current = move(current, 'rep_level', selected)
            note = f'声望奖励已领取 {counts.verified} 次' if counts.verified else '没有可领的声望奖励'
            if partial:
                note = '已领满本轮 10 次，还有声望等级未检查'
        current = goto(current, ESC, {HOME, MENU, SECOND})
        if current.page == SECOND:
            current = move(current, 'menu_back', lambda v: v.page == MENU)
        return current, note, partial


def interrupted():
    return bool(INTERRUPTIONS.hard_stop or INTERRUPTIONS.blocked)


def page_turn(journal, record, mode):
    """整份记录都和翻页时写下的一样才返回动作名。发送时报过错的记成结果不明，不算。"""
    try:
        data = journal.path.read_bytes()
        entry = json.loads(data)
        # 逐字节比对，手改过、重复写同一字段的都不算。Windows 写盘时换行是 CRLF。
        written = json.dumps(entry, ensure_ascii=False, indent=2).encode('utf8')
    except (OSError, ValueError, RecursionError):
        return None
    if (not record.archivable or hashlib.sha256(data).hexdigest() != record.digest
            or data.replace(b'\r\n', b'\n') != written or tuple(entry) != FIELDS
            or entry['module_id'] != mode or entry['uncertain'] or entry['expected_effect'] != '等待界面回执'
            or (entry['expected_page'], entry['target_key']) not in TURNS[mode]
            or datetime.fromisoformat(entry['created_at']) > datetime.now().astimezone()):
        return None
    return entry['target_key']


class MenuReturn(KeyWatch, MenuReward):
    """只回到主菜单首页：从大世界按 Esc，从第二页点返回箭头。不进声望和成就，不领取。"""
    resume_pages = {MENU, SECOND}
    goal = MENU

    def __init__(self, module, waiting=None):
        self.module_id, self.mode, self.title = module.module_id, module.mode, module.title
        super().__init__(module.profile, waiting)

    @staticmethod
    def effect(source, key):
        return {MENU, SECOND} if key == ESC else {MENU}

    def simplify(self, view):
        # 等级读数和入口认不认得出，都不影响已经在主菜单。
        return page(MENU) if view.page == MENU else view

    def collect(self, current, counts, goto, move, claim):
        if current.page == HOME:
            current = goto(current, ESC, {MENU, SECOND})
        if current.page == SECOND:
            current = goto(current, 'menu_back', {MENU})
        return current, '', False


class ReputationModule(MenuReward):
    module_id = mode = 'reputation'
    title = config_key = '声望奖励'
    order = 31

    def exit_snapshot(self, view):
        # 声望已核验后，右栏可能在「当前等级」和缺字之间闪动。
        # Esc 不依赖下一等级坐标。仍须是同一等级的灰色已领取页，不能混入其他动作。
        if (view.page == REPUTATION and len(view.payload) == 4 and view.payload[0] == 'done'
                and view.payload[2] in (None, view.payload[1])
                and all(target.key in (ESC, 'rep_level') for target in view.targets)):
            return page(REPUTATION, payload=('done', view.payload[1], None, None))
        return view


class AchievementModule(MenuReward):
    module_id = mode = 'achievement'
    title = config_key = '成就奖励'
    order = 32
