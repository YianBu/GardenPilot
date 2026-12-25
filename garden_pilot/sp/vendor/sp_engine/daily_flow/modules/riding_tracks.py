"""皇家骑术竞技赛的奖励赛道。

身份以赛道表 ID 为准（同名的非奖励条目不可选），名称只用于界面核对。
只记录资料包里的编号和已核验的模板；没有画面证据的位置记为 None，
运行时缺任何一项都直接停止并说明，不猜坐标。
06、08、10 的赛前三页模板取自 #28 的脱敏演示（见 tasks/28-riding-tracks/TASK.md）。
"""
from dataclasses import dataclass

OPTION = '赛道'


@dataclass(frozen=True)
class Track:
    id: int            # 赛道表 ID（c_horseracetrack / p_horseracetrack）
    name: str          # 界面文字去掉「赛道」
    gameplay_id: int   # 比赛规则 GameplayID
    rule_id: int       # p_horseracetrack.ruleID → c_horseracingtable.ID
    laps: int
    teleport_id: int
    reward: bool

    @property
    def code(self):
        return f'{self.id:02d}'

    @property
    def title(self):
        return self.name + '赛道'


TRACKS = {t.id: t for t in (
    Track(6, '四冠街金融区', 11231901, 7, 2, 2991005, True),
    Track(7, '白日大道教堂北区', 11411901, 8, 2, 2991006, True),
    Track(8, '四冠街公司分部', 11251901, 9, 2, 2991007, True),
    Track(10, '莫戈街桥前区', 11141901, 10, 2, 2991009, True),
    # 与奖励赛道同名的非奖励条目：02 为 1 圈，09 与 06 同规则但没有奖励。只用于拒绝。
    Track(2, '莫戈街桥前区', 11141902, 4, 1, 992007, False),
    Track(9, '四冠街金融区', 11231901, 7, 2, 2991008, False),
)}
REWARD = tuple(t for t in TRACKS.values() if t.reward)
DEFAULT = TRACKS[7]
# 下拉选项按 ID 生成，只含奖励赛道。
OPTIONS = {t.name: t.id for t in REWARD}


@dataclass(frozen=True)
class Evidence:
    """一条赛道从活动地点到开赛前需要的模板（不含 sp_auto_ 前缀）与搜索区域。"""
    nav_row: str          # 「相关活动地点」列表中该赛道一行
    nav_row_box: tuple    # (搜索区, 白字区, 选中框区)；None 表示位置未知
    nav_title: str        # 右侧详情标题
    nav_title_box: tuple
    nav_district: str     # 右侧详情地区行
    floating: tuple       # 接待员上方赛道名（远、近两种字号）
    floating_box: tuple   # 与 floating 对应的搜索区；None 表示未知
    stage: str            # 赛前 1/3 左侧选中的赛道行
    stage_box: tuple
    map: str              # 赛前 2/3 右上赛道名
    chosen: str           # 赛前 3/3 右下赛道名
    extra: tuple = ()     # 赛前 1/3 区分同名非奖励条目的额外必需证据（模板名, 区域）；区域 None 表示未知
    detail: tuple = ()    # 赛前 2/3 的额外必需证据，格式同 extra
    locked: str = ''      # 可选：未解锁提示（整屏唯一匹配），命中即停止
    race_ready: bool = False  # 赛中识别是否已按该赛道回放验证；否则核对后不开赛
    reward_ready: bool = False  # 该赛道的领奖回执是否已核验；否则不允许「领取次数」大于 0


# 同一控件在各赛道相同的区域。赛前三页已在四段演示中核对：选中行总在列表同一高度，
# 各页赛道名左对齐，较短的名称只缩短模板宽度。导航两项仍只按 07 的画面。
NAV_TITLE_BOX = (1360, 25, 1760, 102)
NAV_DISTRICT_BOX = (1360, 105, 1610, 163)
STAGE_BOX = (90, 306, 354, 367)
MAP_BOX = (1420, 19, 1792, 101)
CHOSEN_BOX = (1401, 694, 1682, 766)
LOCK_BOX = (0, 0, 1920, 1080)  # 未解锁提示只用于停止，整屏唯一匹配
# 赛前 1/3 选中行「圈数 2」中的数字。02 只有 1 圈，用数字本身区分（整块 ride_select 对数字不敏感）。
LAPS2_BOX = (494, 316, 536, 360)
# 赛前 2/3 右侧「奖励预览」标题。资料表中 09 没有任何奖励，06 以此与 09 区分。
REWARD_PREVIEW_BOX = (1370, 555, 1495, 610)


def _pending(code, **known):
    keys = dict(nav_row=f'ride_nav_target_{code}', nav_row_box=None,
                nav_title=f'ride_nav_title_{code}', nav_title_box=NAV_TITLE_BOX,
                nav_district=f'ride_nav_district_{code}',
                floating=(f'ride_nav_floating_{code}', f'ride_nav_floating_close_{code}'),
                floating_box=None, stage=f'ride_stage_{code}', stage_box=None,
                map=f'ride_map_{code}', chosen=f'ride_chosen_{code}', locked=f'ride_locked_{code}')
    keys.update(known)
    return Evidence(**keys)


EVIDENCE = {
    7: Evidence(nav_row='ride_nav_target',
                nav_row_box=((91, 302, 400, 358), (123, 315, 355, 346), (67, 305, 341, 315)),
                nav_title='ride_nav_chosen', nav_title_box=NAV_TITLE_BOX, nav_district='ride_nav_district',
                floating=('ride_nav_floating', 'ride_nav_floating_close'),
                floating_box=((520, 127, 944, 348), (505, 124, 926, 322)),
                stage='ride_stage', stage_box=STAGE_BOX,
                map='ride_map', chosen='ride_chosen', locked='', race_ready=True, reward_ready=True),
    # 活动地点列表、详情地区和接待员浮标的位置仍无画面证据（演示从接待员附近开始），保持 None。
    # 现有 ride_nav_first 即「相关活动地点」右侧详情显示的四冠街金融区赛道标题。
    # 06 与非奖励的 09 同名同圈数：赛前 2/3 须见到「奖励预览」。演示中没有 06 未解锁的画面。
    # 06（蓝色护栏）、10（青绿护栏）的护栏识别在回放中大段丢失，赛中识别未通过，race_ready 保持 False。
    6: _pending('06', nav_title='ride_nav_first', nav_title_box=(1360, 25, 1749, 102),
                stage_box=STAGE_BOX, detail=(('ride_reward_preview', REWARD_PREVIEW_BOX),), locked=''),
    # 08 的护栏与 07 同为橙黄色，赛中识别、首圈过线和结算已按 #28 演示回放核对。
    # 08 首通领奖后的多道具回执未被识别（会先扣 25 点再报结果不明），reward_ready 保持 False。
    8: _pending('08', stage_box=STAGE_BOX, race_ready=True),
    # 非奖励的 02 只有 1 圈：赛前 1/3 须见到选中行「圈数 2」的数字 2。
    10: _pending('10', stage_box=STAGE_BOX, extra=(('ride_stage_laps2', LAPS2_BOX),)),
}


def selected(config):
    """按设置返回 (Track, None) 或 (None, 原因)。缺省为 07。"""
    value = (config or {}).get(OPTION, DEFAULT.name)
    if value in (None, ''):
        return DEFAULT, None
    track = TRACKS.get(OPTIONS.get(value)) if isinstance(value, str) else None
    if track is None or not track.reward:
        return None, f'赛道设置「{value}」不是可选的奖励赛道，未操作'
    return track, None


def freeze(task, track):
    """开始前检查通过后冻结本轮赛道与「仅测试首圈」；track 为 None 时解除。

    与活动循环冻结「领取次数」一致：运行中改设置不沿用新值，由 of()/single() 停止本轮。
    """
    config = getattr(task, 'config', None) or {}
    task.riding_run = None if track is None else {'track': track, 'single': config.get('仅测试首圈', False),
                                                   'proven': None, 'owner': None}


def _frozen(task):
    run = getattr(task, 'riding_run', None)
    return run if isinstance(run, dict) else None


def of(task):
    """Player、导航与领奖用：没有 task 或没有设置时为 07；设置无效时为 None。

    本轮已冻结时，当前设置须仍为冻结的赛道，否则抛出异常停止本轮（不改用新赛道）。
    """
    track, _ = selected(getattr(task, 'config', None))
    run = _frozen(task)
    if run is not None and track is not run['track']:
        raise RuntimeError(f'赛道设置已变更（本轮为{run["track"].title}），停止本轮')
    return track


def single(task):
    """「仅测试首圈」。本轮已冻结时运行中改动即停止。"""
    value = (getattr(task, 'config', None) or {}).get('仅测试首圈', False)
    run = _frozen(task)
    if run is not None and value != run['single']:
        raise RuntimeError('「仅测试首圈」设置已变更，停止本轮')
    return value


def reward_ready(task):
    """领奖边界复核：本轮赛道的领奖回执须已核验。"""
    track = of(task)
    return track is not None and EVIDENCE[track.id].reward_ready


def adopt(task, owner):
    """赛道证据只属于见过第 3 页的那个 Player（一场比赛）。

    活动循环在「重新挑战」等结算点击后会重建 Player；新 Player 第一次运行即作废上一场的证据，
    之后的新一场必须重新经过赛前第 3 页才可付费领奖。
    """
    run = _frozen(task)
    if run is not None and run.get('owner') is not owner:
        run['proven'], run['owner'] = None, owner


def prove(task, track):
    """本场赛前第 3 页按所选赛道自身模板核实（开赛点击前）。比赛画面不显示赛道名，只有这里能作证。"""
    run = _frozen(task)
    if run is not None:
        run['proven'] = track


def unprove(task):
    """出现其他赛道证据、重新选赛道或开始新一场时作废本场的赛道证据。"""
    run = _frozen(task)
    if run is not None:
        run['proven'] = None


def paid_ready(task):
    """付费领奖资格：(True, None) 或 (False, 原因)。须本场核实的赛道即本轮冻结赛道且回执已核验。"""
    track = of(task)  # 设置已变更时抛出停止
    run = _frozen(task)
    if run is None or track is None:
        return False, '本轮赛道未在开始前确认，不提交付费领奖'
    if run.get('proven') is not track:
        return False, '本场未在赛前页核实赛道（可能从比赛中途接管），只免费完赛，不提交付费领奖'
    if not EVIDENCE[track.id].reward_ready:
        return False, f'{track.title}的领奖回执尚未核验，不提交付费领奖'
    return True, None


def missing(track, exists, nav=True):
    """列出该赛道缺的模板或未知区域。exists(key) 判断不带前缀的模板是否已加载。"""
    ev = EVIDENCE[track.id]
    keys = (ev.stage, ev.map, ev.chosen, *(k for k, _ in ev.extra + ev.detail))
    boxes = [('赛前选中行位置', ev.stage_box), *((k + ' 位置', b) for k, b in ev.extra + ev.detail)]
    if nav:
        keys = (ev.nav_row, ev.nav_title, ev.nav_district, *ev.floating) + keys
        boxes[:0] = [('活动地点列表位置', ev.nav_row_box), ('接待员赛道名位置', ev.floating_box)]
    return [k for k in keys if not exists(k)] + [name for name, box in boxes if box is None]


def readiness(config, exists):
    """开始前检查。返回 (Track, None) 或 (Track/None, 明确原因)；有原因时不得输入。"""
    track, reason = selected(config)
    if reason:
        return None, reason
    # 导航证据只在需要从活动地点列表传送时检查：07 由 riding_nav.NEEDS 检查，
    # 其他赛道缺位置时由 riding_nav 在列表页停止。各赛道都可从接待员附近或赛前页启动。
    lost = missing(track, exists, nav=False)
    if lost:
        return track, f'缺少赛道 {track.code}（{track.title}）的已授权模板或位置：{"、".join(lost)}；未操作'
    count = (config or {}).get('领取次数', 0)
    if count and not EVIDENCE[track.id].reward_ready:
        return track, f'{track.title}的领奖回执尚未核验，请把「领取次数」设为 0；未操作'
    return track, None


def nav_gaps(track):
    """从活动地点列表传送到该赛道还缺的画面位置；空表示可以导航。"""
    ev = EVIDENCE[track.id]
    return [name for name, box in (('活动地点列表位置', ev.nav_row_box), ('接待员赛道名位置', ev.floating_box))
            if box is None]


# 无法从大世界导航的赛道，开始时须已在这些骑术画面之一（全部命中才算）。
LOCAL_START = (
    (('ride_title', (73, 25, 341, 112)),),                                   # 赛前页
    (('ride_nav_key', (914, 495, 980, 596)), ('ride_nav_talk', (981, 528, 1280, 604))),  # 接待员 F 对话
    (('ride_nav_key', (914, 495, 980, 596)), ('ride_nav_join', (984, 488, 1283, 559))),  # 参加比赛选项
    (('ride_laps', (128, 111, 201, 167)), ('ride_time', (26, 160, 107, 214))),          # 比赛中
)


def _frame_hit(features, frame):
    from sp_engine.daily_flow.template_match import Feature, unique_hit

    def hit(key, x, y, r, b):
        try:
            return unique_hit(frame, features, Feature('sp_auto_'+key, (x/1920, y/1080, r/1920, b/1080)), .90)
        except RuntimeError:  # 多处匹配等：视为未确认
            return None
    return hit


def preflight(config, features, frame, hit=None):
    """开始前检查：先用一帧初始化 OK 的 FeatureSet，再核对所选赛道的模板。

    FeatureSet 按分辨率加载模板，未经 check_size(frame) 时 feature_exists 一律为假，
    会把已安装的模板误报为缺失（新会话第一次运行骑术即如此）。不发送输入。
    缺导航证据的赛道若当前不在骑术画面，就在此停止，不先走菜单、城中动向等导航步骤。
    """
    if frame is None or features is None or not features.check_size(frame):
        return None, '未取得游戏画面或识别模板未加载，未操作'
    track, reason = readiness(config, lambda key: features.feature_exists('sp_auto_' + key))
    if reason or not nav_gaps(track):
        return track, reason
    hit = hit or _frame_hit(features, frame)
    if not any(all(hit(key, *box) for key, box in page) for page in LOCAL_START):
        return None, (f'{track.title}暂不能从大世界或主菜单前往（缺少{"、".join(nav_gaps(track))}的画面证据）；'
                      '请先打开该赛道的赛前页或走到接待员前出现 F 对话后再启动，未操作')
    return track, None
