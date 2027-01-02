"""战后只跟本场宝箱。沿用标记寻路的进度判断、绕行和持键松键，屏边只给转向。"""
from math import asin, copysign, degrees, radians, sin

import numpy as np

from garden_pilot.sp.engine.daily_flow import turn_rate
from garden_pilot.sp.engine.daily_flow.modules import marker_walk as mw
from garden_pilot.sp.engine.daily_flow.modules.marker_vision import Stillness, screen_bearing
from garden_pilot.sp.engine.daily_flow.modules.training_reward_vision import UPPER_MARK_Y
from garden_pilot.sp.engine.daily_flow.modules.training_vision import Scene

# GardenPilot 容错参数：强光下标记/里程读数会短暂缺失或跳动（01-01 10:20、01-02 08:16 两次实机都因此
# 在 5 秒时直接判「未重获同一领奖标记」）。丢标后先补读并小幅横移找回，给足重新确认的时间再放弃。
LOST_GRACE = 5.          # 连续这么久没再确认同一标记：开始原地补读 / 小幅横移找回
LOST_STOP = 15.          # 找回期间仍一直确认不到，达到这么久才停下
RECOVER_GAP = 1.5        # 两次找回动作之间的最短间隔（秒）
RECOVER_STEPS = (1, -2, 1)  # 找回时每步横移一下（0.12 秒 A/D，正为 D、负为 A）
RECOVER_CAP = len(RECOVER_STEPS)
DIAG_GAP = 1.5           # 常规诊断的最短间隔（秒）
DISTANCE_JUMP = 3        # 里程读数与最近可信值相差超过这么多米，先当单帧抖动，等下一帧复核
FRONT = 8                 # 已基本对准时先走，不专门转动视角
AIM_PROBE = 1900          # 未量过灵敏度时首转约 12 度，再看新画面
TRACKED_AIM = 24          # 有历史灵敏度时沿用，首转仍保留余量
EDGE_TURN = 55            # 确认灵敏度后，屏边标记允许较大的分段转向
SWEEP_LIMIT = 185         # 同侧远端标记最多追踪约半圈
CHEST_NEAR = 10
NEAR_STEP = .36
FAR_STEP = 1.1
NO_DISTANCE_STEPS = 2
RANGE_REREAD = 3.
PITCH_TRIES = 2


class RewardWalkLost(RuntimeError):
    """战后跟随宝箱丢标或走位失败：外层可改用近点对齐流程继续领奖。"""


def bearing(view):
    point = view.reward_marker or view.reward_edge
    angle = screen_bearing(*point, edge=bool(view.reward_edge))
    if view.reward_edge:
        # 宝箱悬在高处，转到身后图标也可能在上半圈。两场录像逐段量转角，
        # y=346、392 时还差约 43、60～75 度，432～452 时约 100～155 度。
        # 只在这一段粗估，转后看新帧，不能靠屏边读数校正灵敏度。
        if 346 <= point[1] <= 452:
            return copysign(np.interp(point[1], (346, 392, 432), (43, 65, 120)), angle)
        return angle
    # 画内的角度是从镜头看的。角色在镜头前面，近处需要转得更多。
    if view.reward_distance:
        offset = turn_rate.BOOM * sin(radians(angle))
        angle += degrees(asin(max(-1., min(1., offset/view.reward_distance))))
    return angle


def aim_units(units, rate_ready):
    if rate_ready:
        return units
    cap = turn_rate.TURN.units(TRACKED_AIM) if turn_rate.TURN.known else AIM_PROBE
    return max(-cap, min(cap, units))


class RewardWalker(mw.Walker):
    def _can_jump(self, sight, metres):
        return False    # 量过转角后沿用宝箱绕行，只有未量到时的小步接近才试跳。

    def _blocked(self, bearing):
        end = super()._blocked(bearing)
        if not end:
            # 宝箱不能靠小地图复核。绕行也要让它留在画内，退到屏边就松键重新对准。
            self.detour[1] = 25
        return end

    def _turn(self, error, why):
        units = max(-20000, min(20000, turn_rate.TURN.units(error)))
        return self._send(mw.Intent(mw.TURN, why, step=units))

    def _go(self, reach, why, error=0.):
        # 分段按键，先松 W 再读取下一帧。同步取帧和 OCR 可能比原定按键时长更久。
        if abs(error) > self.limits.front:
            return self._turn(error, why)
        near = self.metres is None or self.metres <= CHEST_NEAR
        seconds = max(.12, min(NEAR_STEP if near else FAR_STEP, reach*.65))
        return self._send(mw.Intent(mw.STEP, why, seconds=seconds))

    def decide(self, sight, walking=False):
        if self.detour and (sight.rough or self.detour[3] and self.detour[2] <= self.lag):
            self._restart()
        if sight.rough:
            self.last = sight
            return self._turn(max(-EDGE_TURN, min(EDGE_TURN, sight.bearing)), '屏边转向')
        if sight.metres is None and not self.detour:
            # 强光下近点常常读不到米数。只认连续出现的宝箱，短按后重看。
            self.last, self.walking = sight, walking
            return self._go(.12, '核对宝箱位置', sight.bearing)
        return super().decide(sight, walking)


def walk_reward(task, native, sample, guard, measure_turn, search, clock, anchor, *, rate_ready=False, start_view=None):
    walker = RewardWalker(mw.Limits(front=FRONT, swerve=12, arrive=2, total=60))
    stillness = Stillness()
    start = last_seen = clock()
    previous = start_view or Scene()
    pending = None
    frame = holds = misses = 0
    trusted = None              # 最近一次接受的里程读数；单帧异常读数不再直接推翻它
    candidate = None            # 与可信值不一致、等下一帧复现的新读数
    recovered = 0               # 丢标后已做过的找回动作次数
    last_recover = float('-inf')
    last_note = float('-inf')
    unmeasured = 0
    rechecked = False
    sweep = 0.
    pitches = blind_steps = 0
    range_blocked_at = None

    def describe(scene):
        point = scene.reward_marker or scene.reward_edge
        return f'{scene.page} 标记={point or "无"} 距离={scene.reward_distance}'

    def note(reason, view, old, *, force=False):
        nonlocal last_note
        now = clock()
        if not force and now-last_note < DIAG_GAP:
            return
        last_note = now
        task.info_set('历练领奖诊断', f'{reason}；本帧 {describe(view)}；上一帧 {describe(old)}'
                      f'；距上次确认 {now-last_seen:.1f}/{LOST_STOP:.0f} 秒')

    def turn(units, check):
        nonlocal pending, previous, anchor
        search.before_turn(previous)
        if search.exhausted() or search.aimed >= 12:
            raise RuntimeError('接近目标未完成，未继续移动')
        units = aim_units(units, rate_ready)
        native.view_turn(units, check)
        search.after_turn('turned', aimed=True)
        pending = previous, units, units*turn_rate.TURN.value
        previous, anchor = Scene(), None
        task.sleep(turn_rate.SETTLE)

    def recheck():
        nonlocal previous, anchor, rate_ready, rechecked
        rechecked = True
        rate_ready = bool(measure_turn(guard))
        previous, anchor = Scene(), None
        return mw.Intent(mw.LOOK, '重测后重新确认宝箱')

    def look():
        nonlocal previous, anchor, last_seen, pending, frame, holds, misses
        nonlocal trusted, candidate, recovered, last_recover
        nonlocal rate_ready, unmeasured, sweep, pitches, blind_steps, range_blocked_at
        guard()
        view = sample(True)
        guard()
        now = clock()
        frame += 1
        old, previous = previous, view
        pending_distance, candidate = candidate, None
        if now-start >= walker.limits.total:
            return mw.stop(f'走向宝箱已达 {walker.limits.total:g} 秒')
        if view.page == 'reward_prompt' and old.page == view.page:
            return mw.Intent(mw.ARRIVED, '已确认领取奖励')
        lost_for = now-last_seen
        if lost_for >= LOST_STOP:
            note('未重获同一领奖标记，停止', view, old, force=True)
            return mw.stop('未重获同一领奖标记')
        if not view.page.startswith('reward_') and view.page != 'unknown':
            return mw.stop('战后页面已变化')

        def wait(reason='原地复核宝箱'):
            note(reason, view, old)
            task.sleep(.08)
            return mw.Intent(mw.LOOK, '原地复核宝箱')

        def wait_for_range(reason):
            nonlocal range_blocked_at
            if range_blocked_at is None:
                range_blocked_at = now
            if now-range_blocked_at >= RANGE_REREAD:
                return mw.stop(reason)
            return wait(reason)

        point = view.reward_marker or view.reward_edge
        before = old.reward_marker or old.reward_edge
        world = ('reward_world', 'reward_search_world')
        if (not point and not before and view.page in world and old.page in world
                and lost_for >= LOST_GRACE and recovered < RECOVER_CAP
                and now-last_recover >= RECOVER_GAP):
            steps = RECOVER_STEPS[recovered]
            recovered += 1
            last_recover = now
            pending = None
            previous, anchor = Scene(), None
            note(f'小幅横移找回，第 {recovered}/{RECOVER_CAP} 次，'
                 f'{"右" if steps > 0 else "左"}移 {abs(steps)} 步', view, old, force=True)
            return mw.Intent(mw.SIDE, '横移后重新确认宝箱', step=steps)

        both_markers = view.reward_marker is not None and old.reward_marker is not None
        # 同一画内标记在 reward_walk / reward_adjacent / 两侧小转向之间切换只反映横向位置阈值，不算换了目标。
        if not point or not before or (view.page != old.page and not both_markers):
            why = ('未识别到领奖标记' if not point else '上一帧没有领奖标记' if not before
                   else f'页面变化 {old.page}→{view.page}')
            return wait(why)
        x, y = point
        # 宝箱图标走近时会明显往画面下方移动；画内唯一匹配到的图标允许更大的帧间位移。
        jump = 260 if both_markers else 42
        if max(abs(x-before[0]), abs(y-before[1])) > jump:
            return wait(f'标记位置跳变 {before}→{point}')
        distance = view.reward_distance
        upper = view.reward_marker is not None and distance is None and abs(x-960) <= 180 and y <= UPPER_MARK_Y
        upper_clip = (upper and both_markers and old.reward_distance is None and before[1] <= UPPER_MARK_Y
                      and abs(x-before[0]) <= 42)
        if upper and not upper_clip:
            return wait('宝箱标记移到上缘，暂停前进并复核')
        if view.reward_recovered and not upper_clip:
            return mw.stop('补读到领奖标记，交由近点对齐')
        if (view.reward_marker is None and anchor
                and (abs(x-anchor[0]) > 180 or abs(y-anchor[1]) > 140)):
            return wait('屏边标记偏离已确认位置')
        if distance is not None:
            if distance >= 100:
                return wait(f'里程读数 {distance} 米，疑似远处任务标记')
            if trusted is None or abs(distance-trusted) <= DISTANCE_JUMP:
                trusted, candidate = distance, None
            elif (pending_distance is not None and abs(distance-pending_distance) <= DISTANCE_JUMP
                  and (distance-trusted)*(pending_distance-trusted) > 0):
                note(f'连续两帧复核 {pending_distance}/{distance} 米，由 {trusted} 米改用新读数', view, old)
                trusted = distance
                # 同步内部读数，避免再次滤掉已复核的距离或误判越过宝箱。
                walker.metres, walker.read_at = distance, now
                walker.leg = walker.best = distance
            else:
                candidate = distance
                return wait(f'里程读数 {trusted}→{distance} 米跳变，等下一帧复核')
            blind_steps = 0
            range_blocked_at = None
        last_seen, anchor = clock(), point
        angle = bearing(view)
        if pending:
            source, units, wanted = pending
            pending = None
            actual = None
            old_bearing = bearing(source)
            error = abs(mw.wrap(angle-walker.aim))
            improving = error < abs(mw.wrap(old_bearing-walker.aim))-2
            compare = ((not rate_ready or not improving) and abs(wanted) <= turn_rate.FURTHEST
                       and source.picture is not None and view.picture is not None)
            if compare:
                actual = turn_rate.turned(source.picture, view.picture)
            learned = actual is not None and abs(actual) >= 2 and turn_rate.TURN.learn(units, actual)
            if learned:
                rate_ready = True
            unmeasured = 0 if learned else unmeasured+1
            edge_moved = (source.page == view.page and source.reward_edge and view.reward_edge
                          and 6 < max(abs(a-b) for a,b in zip(source.reward_edge, view.reward_edge)) <= 64)
            if sweep*wanted < 0:
                sweep = 0.
            sweep += actual if learned else wanted
            same_far_side = wanted*angle > 0 and old_bearing*angle > 0 and (view.reward_edge or abs(angle) > 18)
            if same_far_side and abs(sweep) >= SWEEP_LIMIT:
                return mw.stop('同侧已转近半圈，仍未对准宝箱')
            progressed = edge_moved or improving or learned and same_far_side
            misses = 0 if progressed else misses+1
            measured = '按标记位置复核'
            if actual is not None:
                measured = f'实转 {actual:+.1f} 度'
            elif compare:
                measured = '转角未量出'
            task.info_set('历练转向诊断', f'预计转 {wanted:+.1f} 度，{measured}，宝箱还偏 {angle:+.1f} 度')
            if misses >= 3:
                return mw.stop('转向后宝箱仍未靠近正前方')
            remaining = mw.wrap(old_bearing-wanted)
            off = not source.reward_edge and abs(mw.wrap(angle-remaining)) > 12
            if (not progressed and measure_turn and not rechecked and (view.reward_edge or error > FRONT)
                    and (off and abs(wanted) <= turn_rate.FURTHEST or unmeasured >= 2 and misses)):
                # 优先用真正对准宝箱的转动估算比例。连续量不到且仍需转向时才补测一次。
                return recheck()
        if upper_clip:
            if pitches >= PITCH_TRIES:
                return wait_for_range('宝箱标记仍贴近上缘，暂停前进')
            # 标记贴在上缘，前进会继续丢标。先抬一点视角，把图标和里程带回可读区域。
            limit = 1200 if rate_ready or turn_rate.TURN.known else 800
            native.view_turn(0, guard, down=-min(limit, max(1, turn_rate.TURN.units(10))))
            pitches += 1
            previous, anchor = Scene(), None
            task.info_set('历练转向诊断', f'宝箱标记贴近上缘，抬高视角后复核（{pitches}/{PITCH_TRIES}）')
            task.sleep(turn_rate.SETTLE)
            return mw.Intent(mw.LOOK, '抬高视角后复核宝箱')
        still = view.picture is not None and stillness(view.picture)
        sight = mw.Sight(now, frame, angle, distance, still, bool(view.reward_edge), arrived=False)
        intent = walker.decide(sight)
        if intent.action == mw.SIDE:
            return wait('等待重新确认宝箱后横移')
        if intent.action == mw.STEP:
            if distance is None:
                if blind_steps >= NO_DISTANCE_STEPS:
                    return wait_for_range('无里程短步达到上限，仍未确认宝箱距离')
                blind_steps += 1
            sweep = 0.
            holds += 1
            if holds > 36:
                return mw.stop('前进已达本场上限')
            task.info_set('历练导航', intent.reason + (f'，距宝箱 {distance} 米' if distance is not None else ''))
        return intent

    end = mw.follow(native, look, guard, turn, steer=None)
    if end.action != mw.ARRIVED:
        raise RewardWalkLost(f'近点横移或前进未确认领奖：{end.reason}')
    return previous
