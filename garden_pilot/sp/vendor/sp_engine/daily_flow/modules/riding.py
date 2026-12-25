"""皇家骑术竞技赛。按当前客户区返回本帧需保持的按键，不操作输入设备。"""
import cv2 as cv
import numpy as np

from sp_engine.daily_flow.modules import riding_tracks
from sp_engine.daily_flow.modules.riding_tracks import CHOSEN_BOX, DEFAULT, EVIDENCE, LOCK_BOX, MAP_BOX, REWARD

NEEDS = tuple('ride_' + key for key in (
    'laps', 'time', 'hoof', 'shift', 'ms', 'zero', 'finish', 'title', 'stage', 'select',
    'map', 'chosen', 'confirm', 'first', 'second', 'ready', 'final', 'success', 'best',
    'continue', 'items', 'cost', 'skip', 'exit', 'again',
))
LAP_NEEDS = ('ride_lap00', 'ride_lap01', 'ride_lap_total', 'ride_half')

# 跑偏与撞停恢复（帧数）。只用已确认过的方向转向，不倒退、不用重置键。
LOST_START = 6     # 连续这么多帧既无路标也无护栏，开始按最近确认的方向找回
LOST_LIMIT = 60    # 仍找不回则停止按键并报因
STALL_START = 4    # 速度归零这么多帧后，沿记忆方向转向脱困
STALL_FLIP = 14    # 仍未起步则换另一侧
STALL_LIMIT = 24   # 有方向记忆时的撞停上限；没有方向记忆时沿用 12 帧


def _arrow(mask):
    # 赛道箭头尖端上下两臂的斜率相反。按方向累计对角线像素差，横向护栏会抵消。
    m = mask.astype(np.int16)
    diagonal = m[:-2, :-2] * m[2:, 2:] - m[2:, :-2] * m[:-2, 2:]
    grid = diagonal[:, 7:471].reshape(len(diagonal), -1, 16).sum(axis=2)
    # 相邻三列合并，以不同半径比较上、下两臂，优先正前方的近处路标。
    grid = grid[:, :-2] + grid[:, 1:-1] + grid[:, 2:]
    acc = np.vstack((np.zeros((1, grid.shape[1]), np.int32), np.cumsum(grid, axis=0, dtype=np.int32)))
    weights = 1 - np.abs(np.arange(grid.shape[1]) - 13) * .031
    best = (0, 0)
    for radius in (5, 10, 18, 28):
        top = acc[radius:-radius] - acc[:-radius*2]
        bottom = acc[radius:-radius] - acc[radius*2:]
        strength = np.minimum(abs(top), abs(bottom)) * (top * bottom > 0)
        scores = strength * weights
        # 画面边缘仍可看到上一弯的反向路标，避免据此向外侧转向。
        scores[:, :4] *= top[:, :4] > 0
        scores[:, -4:] *= top[:, -4:] < 0
        row, col = np.unravel_index(np.argmax(scores), scores.shape)
        score = int(scores[row, col])
        if score > best[0]:
            best = score, int(np.sign(top[row, col]))
    return best


def _rails(hsv):
    # 只取朝向消失点的两侧橙色护栏，投影到同一高度。
    mask = cv.inRange(hsv[86:189], (7, 135, 93), (25, 255, 255))
    mask = cv.morphologyEx(mask, cv.MORPH_CLOSE, np.ones((3, 5), np.uint8))
    lines = cv.HoughLinesP(mask, 1, np.pi/90, 30, minLineLength=60, maxLineGap=14)
    left, right = [], []
    if lines is not None:
        for x, y, r, b in lines.reshape(-1, 4).astype(float):
            if r-x < 35:
                continue
            slope = (b-y)/(r-x)
            if not .09 < abs(slope) < 1.4:
                continue
            pos = x + (45-y)/slope
            if slope < 0 and (r+x)/2 < 231 and 0 < pos < 230:
                left.append(pos)
            if slope > 0 and (r+x)/2 > 249 and 250 < pos < 480:
                right.append(pos)
    return (int(np.median(left)) if len(left) >= 3 else -1,
            int(np.median(right)) if len(right) >= 3 else -1)


def _course(frame):
    hsv = cv.cvtColor(cv.resize(frame, (480, 270)), cv.COLOR_BGR2HSV)
    roi = hsv[12:119]
    red = cv.inRange(roi, (169, 183, 117), (179, 255, 255)) | cv.inRange(roi, (0, 183, 117), (4, 255, 255))
    gold = cv.inRange(roi, (12, 112, 217), (30, 255, 255))
    return _arrow(red > 0), _arrow(gold > 0), _rails(hsv)


def _energy(frame):
    """估计底部绿条剩余百分比。右端是白色渐变，不能只数绿色像素。"""
    blue, green, red = frame[1034:1041, 787:1134, :3].mean(axis=0).T
    filled = (green > 169) & (blue > 113) & (red > 90)
    # 跳过压缩噪点，连续三列变暗才算终点。后方大片亮斑视为遮挡。
    dark = ~filled
    breaks = np.flatnonzero(dark[:-2] & dark[1:-1] & dark[2:])
    end = int(breaks[0]) if len(breaks) else len(filled)
    if filled[end+4:].sum() > 8:
        return None
    if end <= 5:
        return 0 if (green < 110).mean() > .90 else None
    left = min(62, end)
    if (green[:left] - red[:left] > 22).mean() < .58:
        return None
    return round(100*end/len(filled))


def _menu(frame, find, track=DEFAULT, verified=False):
    """赛前三页。只确认所选赛道；未解锁、其他赛道已选中或设置无效时停止。

    有区分同名赛道的额外证据时（06 在 2/3、10 在 1/3），该证据所在页及之前各页的结果带
    same_name：本帧见到证据为 True，否则为 False（调用方据此作废之前的核对）。
    verified 为假时第 3 页不开赛，避免从第 3 页启动或改选后漏掉该证据。
    """
    if track is None:
        return {'page': 'stuck', 'label': '赛道设置无效，未操作'}
    ev = EVIDENCE[track.id]

    def own(key, *box):
        # 位置未知（None）的证据一律视为未命中。
        return find(key[5:], *box) if box and box[0] is not None else None

    if ev.locked and own(ev.locked, *LOCK_BOX):
        return {'page': 'stuck', 'label': f'赛道 {track.code}（{track.title}）未解锁，未操作'}
    for other in REWARD:
        seen = EVIDENCE[other.id]
        if other is not track and (own(seen.stage, *(seen.stage_box or (None,)))
                                   or own(seen.map, *MAP_BOX) or own(seen.chosen, *CHOSEN_BOX)):
            return {'page': 'stuck', 'label': f'赛前页显示{other.title}，与所选{track.title}不符，未开赛'}
    stage = own(ev.stage, *(ev.stage_box or (None,)))
    extra = all(box and own(key, *box) for key, box in ev.extra)
    detail = not stage and own(ev.map, *MAP_BOX)
    shown = all(box and own(key, *box) for key, box in ev.detail) if detail else False
    # 区分证据所在页：第 1 页（extra）或第 2 页（detail）；之前的页面看不到证据。
    proof = 1 if ev.extra else 2 if ev.detail else 0
    mark = {}
    if proof and stage:
        mark = {'same_name': proof == 1 and extra}
    elif proof == 2 and detail:
        mark = {'same_name': shown}
    if stage and find('select', 410, 307, 561, 369) and extra:
        step = find('first', 1644, 910, 1746, 995, .94)
        target = find('confirm', 1428, 916, 1605, 1001)
        label = '确认' + track.name
    elif detail:
        # 右侧详情会滑入。额外证据未出现时视为未就绪，不确认。
        if not shown and ev.detail:
            return {'page': 'unknown', **mark}
        step = find('second', 1644, 910, 1746, 995, .94)
        target = find('confirm', 1428, 916, 1605, 1001)
        label = '确认赛道详情'
    elif stage:
        return {'page': 'unknown', **mark}
    elif own(ev.chosen, *CHOSEN_BOX):
        step = find('final', 1640, 914, 1741, 997, .94)
        target = find('ready', 1421, 905, 1605, 988)
        if frame[927:976, 1575:1647, :3].mean() < 195:
            return {'page': 'unknown'}
        label = '使用当前骑手和坐骑'
        if step and target and not ev.race_ready:
            return {'page': 'stuck', 'label': f'已核对{track.title}，赛中识别尚未按该赛道验证，未开赛'}
        if step and target and (ev.extra or ev.detail) and not verified:
            page = '1' if ev.extra else '2'
            return {'page': 'stuck', 'label': (f'本次未在赛前第 {page} 页核对{track.title}与同名非奖励赛道的区别，'
                                               '未开赛；请从赛前第 1 页启动')}
    else:
        return {'page': 'unknown'}
    if not (step and target):
        return {'page': 'unknown', **mark}
    return {'page': 'setup', 'click': target, 'label': label, **mark}


def _result(find, last):
    result = dict(page='result', won=True, again=None, next=None, last=last)
    if find('continue', 850, 980, 1062, 1057, .88):
        return {'page': 'score', 'click': (960, 1018), 'label': '成绩榜继续'}
    if find('cost', 730, 700, 1190, 772):
        # 另一个按钮消耗 25 空闲行程，永远不给调用方该坐标。
        skip = find('skip', 658, 949, 762, 1029, .91)
        if skip:
            return dict(result, skip=skip, label='跳过消耗空闲行程的奖励')
    elif find('items', 887, 474, 1033, 553):
        leave = find('exit', 658, 949, 762, 1029, .90)
        again = find('again', 1140, 949, 1294, 1029, .86)
        if leave and again:
            return dict(result, exit=leave, again=again, label='竞秘成功')
    return {'page': 'unknown'}


class Player:
    def __init__(self):
        self.last = None
        self.turn = 0
        self.stopped = 0
        self.boosting = False
        self.first_frames = 0
        self.crossing = False
        self.missed_lap = 0
        self.lap_result = None
        self.heading = 0  # 最近一次由路标或护栏确认的转向，0 表示还没有
        self.lost = 0
        self.stall_dir = 0  # 本次撞停开始时锁定的脱困方向，换边以它为准
        self.verified = None  # 本次运行中已连续两帧核对过区分证据的赛道 ID
        self.proof_seen = None  # 上一帧见到区分证据的赛道 ID（两帧确认用）
        self.settled = False  # 本场已冲线或结算；再见比赛画面即为新一场

    def _lap(self, find):
        # 分子、分母各自核对。录像中先到 50%，稍后才计入第二圈。
        first = find('lap00', 185, 123, 224, 151, .88)
        second = find('lap01', 185, 123, 224, 151, .88)
        total = find('lap_total', 215, 122, 255, 151, .85)
        if not total or bool(first) == bool(second):
            self.missed_lap += 1
            if self.first_frames < 2:
                self.first_frames = 0
            if self.missed_lap < 3 and not self.crossing:
                return {'page': 'transition'}
            return {'page': 'lap_unknown', 'label': '圈数未能确认，已停止按键，请接管'}
        self.missed_lap = 0
        if first:
            if self.crossing:
                return {'page': 'lap_unknown', 'label': '圈数前后不一致，已停止按键，请接管'}
            self.first_frames = min(2, self.first_frames+1)
            return None if self.first_frames == 2 else {'page': 'transition'}
        if self.first_frames != 2:
            return {'page': 'lap_unknown', 'label': '当前已在第二圈，未接管比赛'}
        if not find('half', 37, 117, 122, 158, .90):
            return {'page': 'lap_unknown', 'label': '已进入第二圈但未核实过线进度，请接管'}
        if self.crossing:
            return {'page': 'lap_done', 'label': '首圈已结束，已停止按键，请手动接管第二圈'}
        self.crossing = True
        return {'page': 'transition'}

    def step(self, frame, task, hit):
        if self.lap_result is not None:
            return self.lap_result
        proof_before, self.proof_seen = self.proof_seen, None  # 只认紧接着的两帧
        # 新建的 Player（如「重新挑战」后）不继承上一场的赛道证据。
        riding_tracks.adopt(task, self)
        if frame is None or frame.shape[:2] != (1080, 1920):
            self.turn = 0
            self.boosting = False
            return {'page': 'unknown'}

        def find(key, x, y, r, b, threshold=.90):
            return hit('ride_' + key, x, y, r, b, threshold=threshold)

        single = riding_tracks.single(task)
        track = riding_tracks.of(task)
        # 同时核实左上比赛状态与底部速度、右下操作标志。倒计时与冲线不输出任何按键。
        if (find('laps', 128, 111, 201, 167, .73)
                and find('time', 26, 160, 107, 214, .76)
                and find('hoof', 756, 956, 813, 1018, .84)
                and find('shift', 1803, 770, 1880, 825, .80)):
            if self.settled:
                # 新一场比赛：上一场的赛前核实不能延续，须重新经过赛前第 3 页。
                riding_tracks.unprove(task)
                self.settled = False
            if track is None or not EVIDENCE[track.id].race_ready:
                # 比赛画面不显示赛道名。所选赛道的赛中识别未验证时不接管。
                self.turn = 0
                self.boosting = False
                return {'page': 'stuck', 'label': ('赛道设置无效，未接管比赛' if track is None else
                                                   f'{track.title}的赛中识别尚未验证，未接管比赛')}
            if single:
                gate = self._lap(find)
                if gate is not None:
                    self.boosting = False
                    if gate['page'] != 'transition':
                        self.lap_result = gate
                    return gate
            return self._ride(frame, find)
        self.turn = 0
        self.stopped = 0
        self.lost = 0
        self.stall_dir = 0
        self.boosting = False
        if single and (self.first_frames or self.crossing):
            self.missed_lap += 1
            if self.missed_lap < 3 and not self.crossing:
                if self.first_frames == 1:
                    self.first_frames = 0
                return {'page': 'transition'}
            self.lap_result = {'page': 'lap_unknown', 'label': '比赛标记消失，已停止按键，请接管'}
            return self.lap_result
        if find('title', 73, 25, 341, 112):
            setup = _menu(frame, find, track, verified=track is not None and self.verified == track.id)
            shown = setup.pop('same_name', None)
            if track is None or setup['page'] == 'stuck' or setup.get('label') in ('确认' + track.name, '确认赛道详情'):
                # 其他赛道的赛前页、改选（回到第 1/2 页）：作废本场赛道证据，待第 3 页重新核实。
                riding_tracks.unprove(task)
            elif setup.get('label') == '使用当前骑手和坐骑':
                # 第 3 页按所选赛道自身模板核实（06/10 还须本次核对过同名区分证据），开赛点击前记录。
                riding_tracks.prove(task, track)
                self.settled = False
            if shown is False:
                # 证据页或之前的页面没有证据（同名非奖励行、改选或详情未出现）：作废之前的核对。
                self.verified = self.proof_seen = None
            elif shown:
                # 与活动循环点击前的两帧确认一致：连续两帧都见到证据才记为已核对。
                if proof_before == track.id:
                    self.verified = track.id
                self.proof_seen = track.id
            if 'click' in setup:
                # 选中赛道下方另有赛道，1/3 至 3/3 指赛前确认流程。
                self.last = False
                self.heading = 0
                self.stall_dir = 0
            return setup
        if single:
            return {'page': 'unknown'}
        if find('success', 866, 153, 1053, 244) and find('best', 1159, 240, 1313, 321):
            self.settled = True
            return _result(find, self.last)
        if find('finish', 1157, 456, 1500, 621, .84):
            self.settled = True
            return {'page': 'finish', 'label': '已冲线，等待成绩'}
        return {'page': 'unknown'}

    def _ride(self, frame, find):
        red, yellow, (left, right) = _course(frame[:, :, :3])
        sign = red if red[0] >= yellow[0] else yellow
        strong = sign[0] >= 19
        turn = 0
        label = '前行'
        if strong or (sign[0] >= 10 and sign[1] == self.turn):
            turn = sign[1]
            label = '红色路标' if sign is red else '黄色路标'
        elif left >= 0 and right >= 0 and right-left >= 105:
            delta = (left+right)/2 - 240
            if abs(delta) > 26:
                turn = 1 if delta > 0 else -1
                label = '护栏纠偏'
        elif left > 164 and right < 0:
            turn, label = 1, '避开左护栏'
        elif 0 <= right < 316 and left < 0:
            turn, label = -1, '避开右护栏'
        if not strong and turn and turn == -self.turn:
            turn, label = 0, '回正'
        if turn:
            self.heading = turn
        zero = find('zero', 802, 964, 870, 1009, .93)
        # 跑偏或漏标：既无路标也无护栏。只按最近确认的方向找回，找不回就停。
        recovering = False
        if sign[0] >= 10 or left >= 0 or right >= 0:
            self.lost = 0
        else:
            self.lost += 1
            if self.lost >= LOST_LIMIT:
                return {'page': 'stuck', 'label': f'连续 {self.lost} 帧看不到路标和护栏，找不回路线，已停止按键'}
            if self.lost >= LOST_START and self.heading:
                turn, label, recovering = self.heading, '跑偏找回', True
        self.stopped = self.stopped + 1 if zero else 0
        if not self.stopped:
            self.stall_dir = 0  # 速度恢复，结束本次脱困
        # 撞停：有方向记忆时先沿该方向转向脱困，过半仍未起步换另一侧。
        # 脱困开始时锁定方向，撞停期间新出现的路标不改变本次换边。
        if self.stopped >= STALL_START and self.heading and not self.stall_dir:
            self.stall_dir = self.heading
        if self.stopped >= (STALL_LIMIT if self.stall_dir else 12):
            return {'page': 'stuck', 'label': ('速度持续为零，转向脱困后仍未起步，已停止按键' if self.stall_dir
                                               else '速度持续为零，请人工接管')}
        if self.stall_dir:
            turn = self.stall_dir if self.stopped < STALL_FLIP else -self.stall_dir
            label, recovering = '撞停脱困', True
        self.turn = turn
        energy = _energy(frame)
        # 满条再起按，消耗期间保持，余量低、碰停或读数丢失时立即松开。
        # 转向只更换方向键，不打断已经开始的加速。找回路线期间不加速。
        self.boosting = bool(energy is not None and not zero and not recovering
                             and (energy >= 99 or (self.boosting and energy > 8))
                             and find('ms', 859, 966, 931, 1018, .83))
        keys = ['w']
        if turn:
            keys.append('a' if turn < 0 else 'd')
            label += '左转' if turn < 0 else '右转'
        if self.boosting:
            keys.append('shift')
            label = label + '加速' if turn else '前行加速'
        return {'page': 'race', 'keys': tuple(keys), 'seconds': .12 if strong else .08,
                'label': label, 'energy': energy}
