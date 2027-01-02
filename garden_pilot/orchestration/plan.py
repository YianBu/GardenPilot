"""运行编排 · 计划编译：把有序任务 key 编译为可执行的步骤分组。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..modules import REGISTRY
from ..settings_io import SettingsError
from ..modules.base import TaskCatalog
from ..plans import OneOffPlan, Plan, normalize_plan_keys, one_off_games_on, strip_one_off_games
from ..tasks import get_spec, group_by_game

ENGINE_STEP = "engine"
WORKER_STEP = "worker"

# 单个可执行步骤：(step kind, task keys)。kind 与 HUD / 报告的步骤类型保持一致。
Step = tuple[str, list[str]]


@dataclass(frozen=True)
class Selection:
    keys: tuple[str, ...]
    skipped: tuple[str, ...] = ()
    disabled: tuple[str, ...] = ()

    @property
    def skip_reason(self) -> str:
        return "今日一次性计划接管" if self.skipped else ""


def select_keys(keys, day: str, one_offs, *, disabled=(), queued_for=None) -> Selection:
    covered = one_off_games_on(day, one_offs)
    if queued_for is not None:
        # 排队跨午夜但尚未刷新时，既不能补回触发日已被接管的游戏，也不能抢跑今天的安排。
        original_day = queued_for.date().isoformat()
        if original_day != day:
            covered.update(one_off_games_on(original_day, one_offs))
    kept, skipped = strip_one_off_games(keys, covered)
    return Selection(tuple(kept), tuple(skipped), tuple(disabled))


def select_plan(item: Plan | OneOffPlan, day: str, one_offs) -> Selection:
    """仅做卡片筛选，保持立即运行可手动执行已停用的计划。"""
    if isinstance(item, OneOffPlan):
        return Selection((item.module_key,))
    return select_keys(item.active_task_keys, day, one_offs, disabled=item.disabled_task_keys,
                       queued_for=getattr(item, "_queued_for", None))


@dataclass(frozen=True)
class CompiledStep:
    kind: str
    game: str
    keys: tuple[str, ...]


@dataclass(frozen=True)
class CompiledPlan:
    selection: Selection
    steps: tuple[CompiledStep, ...]

    def groups(self) -> list[Step]:
        # 队列可以插入待办或重试，不能因此改变原始编译结果。
        return [(step.kind, list(step.keys)) for step in self.steps]


def compile_plan(selection: Selection, *, nte_extras=None, issues=None) -> CompiledPlan:
    """读取模块声明并展开操作，执行位置由步骤开始时的会话绑定决定。"""
    groups = _expand(normalize_plan_keys(selection.keys), nte_extras=nte_extras, issues=issues)
    return CompiledPlan(selection, tuple(
        CompiledStep(kind, plan_target_game(kind, keys), tuple(keys)) for kind, keys in groups
    ))


def plan_target_game(kind: str, keys: list[str]) -> str:
    """Return the game key a compiled step belongs to."""
    try:
        return get_spec(keys[0]).game
    except Exception:
        return ""


def worker_execution_order(keys) -> list[str]:
    """Worker execution order, matching the game grouping inside Worker.run()."""
    ordered: list[str] = []
    for _game_key, group in group_by_game(list(keys or [])):
        ordered.extend(group)
    return ordered


def report_keys(keys, original=(), board=None):
    """只为报告与页面保留每日入口，不向执行器补回未勾选的主任务。"""
    keys = list(keys)
    if keys:
        module: TaskCatalog = REGISTRY.get(get_spec(keys[0]).game)
        entry = module.daily_entry()
        if (entry and entry not in keys and (module.daily_alias or set(keys) <= module.daily_group_keys()) and
                (entry in original or entry == getattr(board, "daily_entry_key", None))):
            keys.insert(0, entry)
    return keys


def current_actions(keys, started_at, now=None):
    """切换客户端可能耗时很长，实际启动前丢弃上周的周常和已过期的待办。"""
    from ..game_packs import availability_error
    from ..weekly import week_key, weekly_weekday

    now = now or datetime.now()
    week = week_key(datetime.fromisoformat(started_at)) if started_at else week_key(now)
    return [
        key for key in keys
        if (weekly_weekday(key) is None or week == week_key(now))
        and not availability_error(get_spec(key).game)
        and REGISTRY.get(get_spec(key).game).allows_scheduled(key, now)
    ]


def pending_group(keys=None):
    """计划队尾只取本计划各模块的待办。空闲轮询可恢复重启前的待办。"""
    from ..game_packs import availability_error

    allowed = {get_spec(key).game for key in keys} if keys is not None else None
    for module in REGISTRY.modules:
        if (allowed is not None and module.key not in allowed) or availability_error(module.key):
            continue
        key = module.pending_task()
        if key:
            return [(WORKER_STEP, [key])]
    return []


def continues_same_game(keys, groups) -> bool:
    return bool(keys and groups and get_spec(keys[0]).game == plan_target_game(*groups[0]))


def has_following_client(keys, groups) -> bool:
    current = get_spec(keys[0]).game
    return any(
        game != current and not REGISTRY.get(game).cloud_client
        for kind, group in groups if (game := plan_target_game(kind, group))
    )


def build_plan_groups(keys: list[str], *, nte_extras: list[str] | None = None, issues=None) -> list[Step]:
    return compile_plan(Selection(tuple(keys)), nte_extras=nte_extras, issues=issues).groups()


def _expand(keys: list[str], *, nte_extras=None, issues=None) -> list[Step]:
    """Turn the ordered schedule keys into executable plan groups.

    - 模块每日入口（``daily_entry()``）单独成组：引擎类每日（如鸣潮每日）编译为
      ``engine`` 步骤；普通每日入口按模块的 ``daily_expansion()`` 附带展开子任务。
    - 其余同游戏卡片合并进上一个 ``worker`` 步骤，保持计划卡片顺序。
    - ``nte_extras`` 仅供测试显式指定异环每日附加任务，否则读取 config/nte.json。
    """
    from ..game_packs import availability_error

    plans: list[Step] = []
    ordered = keys
    # 兼容旧计划同时含每日入口和同一主任务的独立卡片。
    pending = set(ordered)
    seen: set[str] = set()
    invalid_games = set()
    checked_games = set()
    for key in ordered:
        if not key or key in seen:
            continue
        try:
            spec = get_spec(key)
            module = REGISTRY.get(spec.game)
        except KeyError:
            if issues is None:
                raise
            issues.append(f"未识别的计划任务：{key}")
            continue
        if module.key not in checked_games:
            checked_games.add(module.key)
            error = availability_error(module.key)
            if error:
                invalid_games.add(module.key)
                if issues is not None:
                    issues.append(error)
            elif issues is not None:
                try:
                    module.validate_run_settings()
                except SettingsError as exc:
                    invalid_games.add(module.key)
                    issues.append(f"{module.profile.name}未启动：{exc}")
        if module.key in invalid_games:
            continue
        if module.daily_alias == key and module.daily_entry() in pending:
            continue
        if module.daily_entry() == key:
            if spec.kind == "engine":
                plans.append((ENGINE_STEP, [key]))
                seen.add(key)
                continue
            try:
                actions = module.daily_actions()
            except SettingsError as exc:
                if issues is None:
                    raise
                issues.append(f"{spec.name}未启动：{exc}")
                continue
            if nte_extras is not None and not module.daily_alias:
                actions = [key, *nte_extras]
            group = []
            for action in actions:
                if not action or action in seen:
                    continue
                try:
                    if get_spec(action).game != module.key:
                        continue
                except KeyError:
                    continue
                group.append(action)
                seen.add(action)
            seen.add(key)
            if group:
                plans.append((WORKER_STEP, group))
            elif not actions and issues is not None:
                issues.append(f"{spec.name}无可执行项，请检查每日设置。")
            continue
        game = spec.game
        previous = plans[-1] if plans else None
        if (
            previous is not None
            and previous[0] == WORKER_STEP
            and get_spec(previous[1][0]).game == game
        ):
            previous[1].append(key)
        else:
            plans.append((WORKER_STEP, [key]))
        seen.add(key)
    return plans
