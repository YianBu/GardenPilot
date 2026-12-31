"""漫游只规划当前可领取的一步。补活跃组合仅供离线估算。"""
from dataclasses import dataclass
from datetime import date
from itertools import combinations

TIERS = frozenset((20, 40, 60, 80, 100))


@dataclass(frozen=True)
class Candidate:
    key: str
    points: int
    capabilities: str
    cost: tuple[tuple[str, int], ...] = ()
    claimable: bool = False


@dataclass(frozen=True)
class Snapshot:
    day: str
    points: int
    candidates: tuple[Candidate, ...] = ()
    ready_gifts: frozenset[int] = frozenset()
    checked_gifts: frozenset[int] = frozenset()
    balances: tuple[tuple[str, int], ...] = ()
    foreground: bool = True
    returnable: bool = True
    known: bool = True


@dataclass(frozen=True)
class Plan:
    next_action: str | None
    reason: str
    deficit: int
    estimated_order: tuple[str, ...] = ()


def _totals(cost):
    sums = {}
    for kind, n in cost:
        if not kind or type(n) is not int or n < 0:
            return None
        sums[kind] = sums.get(kind, 0) + n
    return sums


def plan_daily(view: Snapshot, *, registered, authorized, enabled,
               allow_spend=False, pending=False) -> Plan:
    """Estimate shortest qualifying sequence; only next_action is eligible now."""
    gap = max(0, max(TIERS) - view.points)
    if pending or not (view.day and view.known and view.foreground and view.returnable):
        return Plan(None, 'blocked', gap)
    if ((view.ready_gifts | view.checked_gifts) - TIERS
            or view.ready_gifts & view.checked_gifts
            or any(t > view.points for t in view.ready_gifts | view.checked_gifts)
            or len({c.key for c in view.candidates}) != len(view.candidates)):
        return Plan(None, 'inconsistent_snapshot', gap)
    permitted = set(registered) & set(authorized) & set(enabled)
    claims = [c for c in view.candidates if c.claimable and c.points > 0
              and c.capabilities in permitted and not c.cost]
    if claims:
        return Plan(claims[0].key, 'claim_ready', gap)
    if view.ready_gifts and 'gift' in permitted:
        # read_roam 自上而下读 100 → 20，只暴露最高可领档的实际目标。
        return Plan(f'gift:{max(view.ready_gifts)}', 'gift_ready', gap)
    if not gap or view.checked_gifts == TIERS:
        return Plan(None, 'no_ready', gap)
    challengers = [c for c in view.candidates if not c.claimable and c.points > 0
                   and c.capabilities in permitted and (allow_spend or not c.cost)]
    # Refuse combinatorial guesses beyond a bounded current visible set.
    if len(challengers) > 16:
        return Plan(None, 'too_many_candidates', gap)
    budget = dict(view.balances)
    if len(budget) != len(view.balances):
        return Plan(None, 'inconsistent_snapshot', gap)
    for length in range(1, len(challengers) + 1):
        for group in combinations(challengers, length):
            if sum(c.points for c in group) < gap:
                continue
            costs = _totals(pair for c in group for pair in c.cost)
            if costs is not None and all(n <= budget.get(kind, -1) for kind, n in costs.items()):
                keys = tuple(c.key for c in group)
                return Plan(keys[0], 'shortest_projected', gap, keys)
    return Plan(None, 'no_affordable_route', gap)


def plan_roam(points, rows, gifts, done, *, pending=False) -> Plan:
    """只传入已授权漫游模块的同帧可领行和礼盒，不向实机注册消费或补活跃操作。"""
    claims = tuple(Candidate('row:'+name, amount, 'claim', claimable=True)
                   for name, amount in rows)
    # 此处日期只标识本地采样日；不以它推断服务器刷新或作为到账凭据。
    view = Snapshot(date.today().isoformat(), points, claims, frozenset(gifts), frozenset(done))
    if (len(gifts) != len(view.ready_gifts) or len(done) != len(view.checked_gifts)
            or any(not name or amount <= 0 for name, amount in rows)):
        return Plan(None, 'inconsistent_snapshot', max(0, max(TIERS)-points))
    allowed = {'claim', 'gift'}
    return plan_daily(view, registered=allowed, authorized=allowed, enabled=allowed, pending=pending)


def verify_claim(before: Snapshot, after: Snapshot, attempted: str) -> bool:
    """Receipts use actual explicit changes; proposed points never advance state."""
    if not (before.known and after.known and before.foreground and after.foreground
            and before.returnable and after.returnable and before.day and before.day == after.day):
        return False
    if attempted.startswith('gift:'):
        return any(attempted == f'gift:{tier}' and
                   after.checked_gifts == before.checked_gifts | {tier} and
                   after.ready_gifts == before.ready_gifts - {tier} and
                   before.points == after.points and before.candidates == after.candidates
                   for tier in before.ready_gifts)
    old = {c.key: c for c in before.candidates if c.claimable}
    new = {c.key: c for c in after.candidates if c.claimable}
    remaining_visible = {c.key for c in after.candidates}
    removed = old.keys() - remaining_visible
    return (
        attempted in removed
        and len(old) == sum(c.claimable for c in before.candidates)
        and len(remaining_visible) == len(after.candidates)
        and all(old[key] == new.get(key) for key in old.keys() - removed)
        and before.checked_gifts == after.checked_gifts
        and before.ready_gifts <= after.ready_gifts
        and all(old[key].points > 0 and not old[key].cost for key in removed)
        and after.points == before.points + sum(old[key].points for key in removed)
    )
