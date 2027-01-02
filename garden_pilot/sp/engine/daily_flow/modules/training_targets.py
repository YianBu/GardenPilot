"""按所选历练定位目标。地图只接受直达入口。"""
from garden_pilot.sp.engine.daily_flow.modules.training_catalog import GROUPS, category, list_target
from garden_pilot.sp.engine.daily_flow.modules.training_vision import Scene, _list_balance, _read

TARGET = '历练目标'
OFF = '不刷'
EXERCISE = '实战锻炼'

# 不按某个账号的传送状态筛选。周本的 60 精力编队页不套用普通副本结算。
TARGETS = tuple(name for group, names in GROUPS.items() if group != '重案回顾' for name in names)
_MAP_TEMPLATES = {EXERCISE:'map', '燃烧实验':'flame_map', '重力实验':'gravity_map',
                  '狼王的狩猎':'wolf_map', '乱党的骚动':'riot_map'}


def indirect(hit):
    return bool((hit('training_notice', 878, 360, 1046, 476, .86)
                 and hit('training_indirect', 655, 463, 1265, 591, .86))
                or (hit('training_track', 1664, 940, 1842, 1032, .85)
                    and hit('training_nearby', 1396, 940, 1595, 1032, .85)))


def direct(frame, hit):
    # 「前往 / 追踪」与「快速移动」在同一底栏。只接受完整的一枚长按钮。
    if indirect(hit):
        return None
    button = hit('training_travel', 1490, 932, 1793, 1035, .84)
    if (button and hit('training_direct_left', 1385, 943, 1496, 1040, .78)
            and hit('training_direct_right', 1755, 942, 1888, 1040, .78)
            and (frame[975:1000, 1460:1540, :3].min(axis=2) > 153).mean() > .80):
        return button


def _gate_glow(portal):
    blue, green, red = (portal[:, :, i] for i in range(3))
    return (blue > 185) & (green > 155) & (blue.astype('int16') - red > 12)


def _close_wolf_gate(frame):
    # 近处左门柱会被角色遮住。找连续的右门柱，核对横梁、底座、暗色门心和柱外背景。
    glow = _gate_glow(frame[:720, 540:960, :3])
    if glow.shape != (720, 420):
        return None
    columns = glow[225:545].mean(axis=0)
    # 中间的摆锤也会发光，从外侧向内取第一条足够宽的长边。
    right = next((x for x in range(359, 179, -3) if columns[x-6:x+6].mean() > .62), None)
    if (right is not None
            and glow[260:525, right+30:right+60].mean() < .22
            and glow[65:325, right-120:right].mean(axis=1).max() > .72
            and glow[525:720, right-90:right].mean(axis=1).max() > .65
            and glow[360:470, right-100:right-20].mean() < .53):
        return right + 540


def _gate_label(frame, task, target, *, follow_gate=False):
    if not callable(getattr(task, 'ocr', None)):
        return False
    # 向前走一步后，门牌会从 y=165 上移到屏幕顶端，门框也随之放大。
    # 01-02 实机：只走了一小步时门牌停在 y≈75~137（标题在上、分类行在下），只读到 110 会截掉第二行；
    # 窄区域没读全两行时再读高一些的同一区域（命中即返回，不改变原有判定）。
    right = _close_wolf_gate(frame) if target == '狼王的狩猎' else None
    if right is not None:
        saw_labels = False
        # 按门柱位置聚焦识别。已确认并开始接近时优先读这个区域。
        focused = (right-172, 53, right+59, 150)
        wide = ((641, 0, 1056, 110), (641, 0, 1056, 150))
        for area in ((focused, *wide) if follow_gate else (*wide, focused)):
            labels = _read(task, frame, area)
            texts = tuple(w.text.strip().replace(' ', '') for w in labels)
            if area == focused:
                # 聚焦框可能只读到门上的数字刻度。
                saw_labels |= any('\u4e00' <= ch <= '\u9fff' for word in texts for ch in word)
            else:
                saw_labels |= bool(texts)
            if len(texts) != 2:
                continue
            name, category_name = texts
            known = name in (target, '狼正的狩猎', '狼工的狩猎') and category_name in ('行装整顿', '装整顿', '行装整')
            partial = (area == focused and name.startswith('狼王的') and 4 <= len(name) <= 5
                       and category_name.startswith('行装整') and len(category_name) <= 4)
            title, group = labels
            if ((known or partial) and 35 <= right - title.x * 1920 <= 130
                    and abs(group.x - title.x) * 1920 <= 40
                    and 18 <= (group.y - title.y) * 1080 <= 46):
                return True
        # 门牌出屏后，门上刻度可能读成数字或拉丁字母。仍有中文时必须核对目标。
        if follow_gate and not saw_labels:
            lower = _read(task, frame, (641, 110, 1056, 464))
            if not any('\u4e00' <= ch <= '\u9fff' for word in lower for ch in word.text):
                return True
    for region in ((641, 214, 1056, 464), (641, 110, 1056, 464)):
        labels = _read(task, frame, region)
        texts = tuple(w.text.strip().replace(' ', '') for w in labels)
        if texts == (target, category(target)):
            return True
        # 亮背景会吞掉浅色笔画。残字只用于狼王入口，还须复核两行对齐和下方蓝白门框。
        if (target == '狼王的狩猎' and len(texts) == 2
                and texts[0] in ('狼王的狩猎', '狼王的猎', '狼工的猎', '狼工的狩猎')
                and texts[1] in ('行装整顿', '行装整', '行装')):
            title, group = labels
            x, y = round(title.x * 1920), round(title.y * 1080)
            if abs(group.x * 1920 - x) > 40 or not 18 <= group.y * 1080 - y <= 46:
                continue
            portal = frame[y+115:y+335, x-85:x+85, :3]
            glow = _gate_glow(portal)
            if (glow[:95].mean() > .35 and glow[:, :55].mean() > .20
                    and glow[:, -55:].mean() > .20 and glow[110:, 55:115].mean() < .65):
                return True
    return False


def recognize(frame, task, hit, target, *, bright_key=None, follow_gate=False):
    if target not in TARGETS or indirect(hit):
        return Scene()

    def words(box):
        if not callable(getattr(task, 'ocr', None)):
            return ()
        return tuple(w.text.strip().replace(' ', '') for w in _read(task,frame,box))

    if hit('training_heading', 560,182,784,290,.90):
        step = list_target(frame, hit, target, read=lambda box: [
            (w.text.strip().replace(' ', ''), round(w.x*1920), round(w.y*1080)) for w in _read(task, frame, box)]
            if callable(getattr(task, 'ocr', None)) else [])
        if step:
            energy, cap = _list_balance(task, frame)
            return Scene(*step, energy, energy_cap=cap)
        return Scene()

    if hit('training_travel_cost', 1482,851,1779,962,.86):
        point = direct(frame, hit)
        if point:
            marker = _MAP_TEMPLATES.get(target)
            title = marker and hit('training_'+marker,1362,14,1646,114,.90)
            if title or words((1412,33,1614,92)) == (target,):
                return Scene('travel',point)
        return Scene()

    # 传送后 H 键可能融入背景，此时用左侧 J 和通用主界面识别复核。
    hud = hit('hud_h',310,25,365,88,.84) or bright_key and bright_key()
    if hud or hit('hud_j',38,134,108,220,.81):
        # 传送后只允许朝正前方的同名、同分类标记短距离接近。
        if hud and target == EXERCISE and any(
                hit('training_'+key,641,221,1055,473,.76)
                for key in ('gate','gate_med','gate_mid','gate_walk','gate_near','portal1','portal2')):
            return Scene('gate_walk')
        if _gate_label(frame, task, target, follow_gate=follow_gate):
            if hud:
                return Scene('gate_walk')
            from garden_pilot.sp.engine.daily_flow.modules.training_nav import navigation_scene
            features = getattr(getattr(task, 'executor', None), 'feature_set', None)
            if features is not None and navigation_scene(frame, task, features, hit).page == 'world':
                return Scene('gate_walk')
    return Scene()
