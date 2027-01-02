"""白银之城（SP）· 用户可调参数（config/sp.json）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from ..paths import CONFIG_DIR
from ..settings_io import SettingsError, read_object, save_object

SETTINGS_PATH = CONFIG_DIR / "sp.json"
SETTINGS_VERSION = 2

# 每日主任务：体力刷本。重案回顾（每周最多 3 次）优先，其后是培养目标 / 选定分类副本。
CORE_TASK_KEYS: tuple[str, ...] = ("sp_weekly_review", "sp_training")
EXTRA_TASK_KEYS: tuple[str, ...] = (
    "sp_estate",
    "sp_mail",
    "sp_roam",
    "sp_detective",
)
# 全部每日子任务的执行顺序：重案回顾 → 历练（培养目标/分类副本）→ 附加任务。
DAILY_TASK_KEYS: tuple[str, ...] = CORE_TASK_KEYS + EXTRA_TASK_KEYS
# 每日免费奖励（随每日运行，可单独关闭）与仍在周常页的周常任务 key。
FREE_REWARD_KEYS: tuple[str, ...] = ("sp_reputation", "sp_achievement")
WEEKLY_TASK_KEYS: tuple[str, ...] = ("sp_coffee", "sp_hotel")
DAILY_TASK_LABELS: dict[str, str] = {
    "sp_weekly_review": "重案回顾（每周）",
    "sp_training": "历练",
    "sp_coffee": "咖啡工坊",
    "sp_estate": "城市地产",
    "sp_mail": "邮件",
    "sp_roam": "城中漫游/足迹",
    "sp_detective": "侦探行令",
    "sp_reputation": "声望奖励",
    "sp_achievement": "成就奖励",
    "sp_hotel": "白银之城-旅馆",
}

TRAINING_OFF = "不刷"
# 普通历练分类（重案回顾不再是普通历练分类，改为每日主任务里的每周限次项）。
TRAINING_CATEGORIES: tuple[str, ...] = ("日常筹备", "潜质探索", "行装整顿", "手法积累")
TRAINING_TARGETS: tuple[str, ...] = (TRAINING_OFF, *TRAINING_CATEGORIES)
TRAINING_DUNGEON_PLACEHOLDER = "请选择副本"
TRAINING_DUNGEONS: dict[str, tuple[str, ...]] = {
    "日常筹备": ("实战锻炼", "动机分析", "资金筹集"),
    "潜质探索": (
        "燃烧实验",
        "凝结实验",
        "电激实验",
        "重力实验",
        "辐射实验",
        "纯化实验",
        "腐化实验",
    ),
    "行装整顿": ("狼王的狩猎", "督察的管制", "乱党的骚动", "滚石的炮火"),
    "手法积累": (
        "英雄的道路",
        "护卫的刚韧",
        "凶手的执意",
        "亡者的谕示",
        "救星的援手",
        "证人的裁决",
    ),
}
TRAINING_AUTO_RATE = "自动（按实时精力）"
COFFEE_AUTO_CLAIMS = "自动（剩余行程≥单笔消耗）"

# 重案回顾（每周）：两个周本共用每周 3 次可收取次数，每次 60 精力；阶段固定「最高已解锁」。
WEEKLY_REVIEW_DUNGEONS: tuple[str, ...] = ("永恒与瞬息", "告别与焚毁")
WEEKLY_REVIEW_MAX_COUNT = 3
WEEKLY_REVIEW_COST = 60
WEEKLY_REVIEW_STAGE = "最高已解锁"

# 希尔伯特旅馆（周常）设置选项（与内置引擎配置值一致）。
HOTEL_LEVELS: tuple[str, ...] = ("辉煌岁月", "窃语与秘辛", "摩登时代")
HOTEL_DIFFICULTIES: tuple[str, ...] = (
    "最低",
    "难度 I",
    "难度 II",
    "难度 III",
    "难度 IV",
    "难度 V",
    "最高",
    "最高-X",
)
HOTEL_DIFFICULTY_OFFSET_KEY = "X（降低档数）"
HOTEL_POLICIES: tuple[str, ...] = ("生存优先", "输出优先", "固定中间")
# 旅馆通关奖励自选（住宿激励）：每个层级可选的奖励名（从左到右的固定顺序），登记前选其中两个。
HOTEL_REWARD_CHOICES: dict[str, tuple[str, ...]] = {
    "辉煌岁月": ("莫戈街惨案", "荒岛生存记", "奉承与真心", "灰姑娘", "红舞鞋", "银中剑", "最后一叶"),
    "窃语与秘辛": ("再见，骑士时代", "亡者归途", "丰草区的理发师", "变虫记", "少年的烦恼", "卑鄙者的王冠", "钻石项链"),
    "摩登时代": ("枯朽之屋的倒塌", "圣骑士之歌", "魔犬的诅咒", "直到死亡分离我们", "雷霆之击", "小办事员之死", "杀死汝爱"),
}
# 与奖励一一对应的启示角色，仅用于界面显示「奖励名/角色名」。
HOTEL_REWARD_CHARACTERS: dict[str, tuple[str, ...]] = {
    "辉煌岁月": ("雾宁", "咯噔队长", "考狄莱", "厄什栗", "红蔷薇", "古科", "雾宁"),
    "窃语与秘辛": ("库拉蒂", "法索", "尔阁", "馨西亚二世", "梭闪", "蓝舌", "菲斯"),
    "摩登时代": ("摩戈", "汀思黎", "雷可司", "阿芙", "劳伦", "格林", "边沁"),
}
HOTEL_REWARD_COUNT = 2
# 旅馆三档开关：关闭（只在周常页手动运行）/ 周常（达标前替代每日历练）/ 周常+日常（达标后每天继续跑旅馆）。
HOTEL_MODES: tuple[str, ...] = ("off", "weekly", "daily")
HOTEL_MODE_LABELS: dict[str, str] = {"off": "关闭", "weekly": "周常", "daily": "周常+日常"}

_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "daily_timeout": (60, 3600),
    "coffee_timeout": (30, 7200),
    "hotel_run_count": (1, 99),
    "hotel_difficulty_offset": (1, 4),
    "hotel_timeout": (60, 5400),
    "weekly_review_timeout": (60, 3600),
}


@dataclass
class SpSettings:
    """白银之城一键日常（各功能模块）与咖啡工坊设置。"""

    schema_version: int = SETTINGS_VERSION
    # 每日主任务 key（由下方开关推导后写回）：sp_weekly_review、sp_training。
    daily_tasks: list[str] = field(default_factory=lambda: ["sp_weekly_review"])
    # 每日任务后运行的附加任务：城市地产 / 邮件 / 城中漫游/足迹 / 侦探行令。
    exit_after_task: bool = True
    extra_tasks: list[str] = field(
        default_factory=lambda: ["sp_estate", "sp_mail", "sp_roam"]
    )
    auto_authorized: bool = True
    daily_timeout: int = 600
    # 重案回顾（每周，每日主任务）：勾选即参与每日主任务；阶段固定最高已解锁。
    weekly_review_enabled: bool = True
    weekly_review_dungeon: str = WEEKLY_REVIEW_DUNGEONS[0]
    weekly_review_timeout: int = 600
    # 历练（大模块）：选定分类与副本后按实时精力自动消耗领奖。
    training_target: str = TRAINING_OFF
    training_dungeons: dict[str, str] = field(default_factory=dict)
    # 培养目标：优先读游戏内「培养目标」列表选第一个可打的副本，没有时回退所选分类与副本。
    training_by_goal: bool = False
    # 读培养目标列表前把游戏内「仅显示当前危情等级所需材料」拨到与该设置一致（默认打开）。
    training_goal_only: bool = True
    # 战斗方式（简化模式）
    combat_hold_attack: bool = True
    combat_parry: bool = False
    combat_dodge: bool = True
    # 咖啡工坊（每周一执行的周常任务）：自动领取直至剩余行程不足单笔消耗
    coffee_timeout: int = 1800
    # 每日免费奖励：邮件后领取声望与成就奖励（默认开启，可单独关闭）。
    claim_reputation: bool = True
    claim_achievement: bool = True
    roam_topup: bool = False
    roam_wolf: bool = True
    roam_hotel: bool = False
    roam_idle: bool = False
    roam_energy: bool = False
    # 希尔伯特旅馆：三档模式（off 关闭 / weekly 周常 / daily 周常+日常）。
    # 关闭时只在周常页手动运行；周常=达标（功绩 3000 且领完每周报酬）前替代每日历练；
    # 周常+日常=达标后每天继续跑旅馆（达标次日为重案回顾日时不打旅馆）。
    hotel_mode: str = "off"
    hotel_level: str = HOTEL_LEVELS[0]
    hotel_difficulty: str = HOTEL_DIFFICULTIES[0]
    hotel_difficulty_offset: int = 1
    hotel_policy_mode: str = HOTEL_POLICIES[0]
    hotel_auto_roster: bool = False
    hotel_lineup: str = ""
    hotel_auto_register: bool = True
    hotel_run_count: int = 1
    hotel_perks: bool = True
    hotel_free: bool = True
    hotel_claim_reward: bool = False
    hotel_four_floor: bool = False
    # 每个层级选定的两个通关奖励（"名1,名2"）；未配置的层级不执行选择奖励步骤。
    hotel_rewards: dict[str, str] = field(default_factory=dict)
    hotel_timeout: int = 1800


def _as_bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
    return default


def _as_int(value: object, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def training_dungeon_valid(settings: SpSettings) -> bool:
    target = settings.training_target
    if target not in TRAINING_DUNGEONS:
        return False
    dungeon = str((settings.training_dungeons or {}).get(target, "") or "")
    return dungeon in TRAINING_DUNGEONS[target]


def training_selected(settings: SpSettings | None) -> bool:
    """每日主任务里的「历练」是否参与：勾了培养目标，或选了有效的分类与副本。"""
    if settings is None:
        return False
    return bool(settings.training_by_goal or training_dungeon_valid(settings))


def hotel_reward_label(level: str, name: str) -> str:
    """配置下拉显示文本：奖励名/角色名（如「灰姑娘/厄什栗」）；未知名字原样返回。"""
    choices = HOTEL_REWARD_CHOICES.get(level, ())
    characters = HOTEL_REWARD_CHARACTERS.get(level, ())
    if name in choices:
        index = choices.index(name)
        if index < len(characters):
            return f"{name}/{characters[index]}"
    return name


def parse_hotel_reward_picks(level: str, value: object) -> tuple[str, str] | None:
    """解析某层级配置的两个通关奖励：必须是该层级奖励表里的两个不同名字。"""
    choices = HOTEL_REWARD_CHOICES.get(level)
    if choices is None or not isinstance(value, str):
        return None
    names = [part.strip() for part in value.split(",") if part.strip()]
    if len(names) != HOTEL_REWARD_COUNT or len(set(names)) != HOTEL_REWARD_COUNT:
        return None
    if any(name not in choices for name in names):
        return None
    return names[0], names[1]


def hotel_reward_picks(settings: SpSettings | None) -> dict[str, tuple[str, str]]:
    """按层级返回有效的两个通关奖励；无效或被改坏的值直接忽略。"""
    raw = getattr(settings, "hotel_rewards", None)
    if not isinstance(raw, dict):
        return {}
    picks: dict[str, tuple[str, str]] = {}
    for level in HOTEL_REWARD_CHOICES:
        value = parse_hotel_reward_picks(level, raw.get(level))
        if value is not None:
            picks[level] = value
    return picks


def weekly_review_configured(settings: SpSettings | None) -> bool:
    """「配置了要打重案回顾」：勾了重案回顾，或勾了培养目标（培养目标列表里可能出现重案回顾行）。

    旅馆替代历练的「重案回顾日」也以它为准。
    """
    if settings is None:
        return False
    return bool(settings.weekly_review_enabled or settings.training_by_goal)


def weekly_review_due(settings: SpSettings | None, moment=None) -> bool:
    """重案回顾今天是否参与：配置了要打且本周还没完成（周一 05:00 换周）。"""
    from ..weekly import weekly_done

    return weekly_review_configured(settings) and not weekly_done("sp_weekly_review", moment)


# 保留旧计划入口 sp_daily，日常进度统一使用实际执行的步骤名。
DAILY_RESULT_KEYS = {"sp_daily": "sp_training"}


def remaining_daily_actions(keys, done) -> list[str]:
    """手动运行、计划和重试都按同一组游戏日进度去重，保留原始派发 key。"""
    seen = {DAILY_RESULT_KEYS.get(key, key) for key in done}
    pending = []
    for key in keys:
        step = DAILY_RESULT_KEYS.get(key, key)
        if step not in seen:
            pending.append(key)
            seen.add(step)
    return pending


def daily_actions(settings: SpSettings | None = None, moment=None) -> list[str]:
    """今日「白银之城每日」展开的任务 key 顺序（由设置与本周状态推导）。

    - 旅馆替代模式接管日：主任务槽是「sp_hotel」（排最前），不排重案回顾/历练；
    - 其它日子：重案回顾（配置了且本周未完成）→ sp_daily（培养目标/选定分类副本）→
      附加任务 → 每日免费奖励 → 到期的咖啡工坊。启用足迹补满时移到最后。
    """
    from ..weekly import weekly_due
    from .hotel_state import hotel_takes_over

    current = settings if settings is not None else load_settings(create_missing=False)
    keys: list[str] = []
    if hotel_takes_over(current, moment):
        keys.append("sp_hotel")
    else:
        if weekly_review_due(current, moment):
            keys.append("sp_weekly_review")
        if training_selected(current):
            keys.append("sp_daily")
    enabled_extras = set(current.extra_tasks or [])
    keys.extend(key for key in EXTRA_TASK_KEYS if key in enabled_extras)
    if current.claim_reputation:
        keys.append("sp_reputation")
    if current.claim_achievement:
        keys.append("sp_achievement")
    if weekly_due("sp_coffee", moment):
        keys.append("sp_coffee")
    if current.roam_topup and "sp_roam" in keys:
        # 先让其他日常自然推进足迹，最后才按实际缺口补做。
        keys.remove("sp_roam")
        keys.append("sp_roam")
    return keys


def save_settings(settings: SpSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    save_object(target, asdict(settings), defaults=vars(SpSettings()))
    return target


def load_settings(path: Path | None = None, *, create_missing: bool = True, strict: bool = False) -> SpSettings:
    """Read config/sp.json, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = SpSettings()
    raw = read_object(target, strict=strict, defaults=vars(defaults))
    if raw is None:
        if create_missing:
            try:
                save_settings(defaults, target)
            except OSError:
                if strict:
                    raise
        return defaults
    if not raw:
        return defaults
    if strict:
        if raw.get("schema_version", 1) not in range(1, SETTINGS_VERSION + 1):
            raise SettingsError(f"{target.name} 不支持的设置版本。")
        if "daily_tasks" not in raw and "weekly_review_enabled" not in raw:
            raise SettingsError(f"{target.name} 缺少每日任务选择。")
        for key, (low, high) in _INT_BOUNDS.items():
            if key in raw and not low <= raw[key] <= high:
                raise SettingsError(f"{target.name} 的 {key} 超出范围。")
        if "weekly_review_dungeon" in raw and raw["weekly_review_dungeon"] not in WEEKLY_REVIEW_DUNGEONS:
            raise SettingsError(f"{target.name} 重案回顾副本无效。")
    values: dict = {}
    if raw.get("schema_version") == SETTINGS_VERSION and "daily_tasks" in raw and "weekly_review_enabled" not in raw:
        values["weekly_review_enabled"] = "sp_weekly_review" in raw["daily_tasks"]
    for item in fields(SpSettings):
        if item.name not in raw:
            continue
        default = getattr(defaults, item.name)
        value = raw[item.name]
        if isinstance(default, bool):
            values[item.name] = value is True if item.name.startswith("roam_") else _as_bool(value, default)
        elif isinstance(default, int):
            bounds = _INT_BOUNDS.get(item.name, (0, 10**6))
            values[item.name] = _as_int(value, default, *bounds)
        elif isinstance(default, list):
            if isinstance(value, list):
                values[item.name] = [str(entry) for entry in value]
        elif isinstance(default, dict):
            if isinstance(value, dict):
                values[item.name] = {
                    str(key): str(entry) for key, entry in value.items()
                }
        elif isinstance(default, str):
            if isinstance(value, str):
                values[item.name] = value
    old_version = _as_int(raw.get("schema_version", 1), 1, 1, 100)
    # 旧版配置只有一个 daily_tasks 列表容纳全部模块，读取时把非主任务的项拆成 extra_tasks。
    if "daily_tasks" in raw and "extra_tasks" not in values:
        wanted = set(str(key) for key in (raw.get("daily_tasks") or []))
        values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in wanted]
    if "extra_tasks" in values:
        chosen = set(values["extra_tasks"])
        values["extra_tasks"] = [key for key in EXTRA_TASK_KEYS if key in chosen]
    if old_version < 2:
        # 旧版「仅显示当前危情等级所需材料」默认关闭；升级后按新默认打开（旧值不沿用）。
        values["training_goal_only"] = True
        values["schema_version"] = SETTINGS_VERSION
    old_dungeons = values.get("training_dungeons")
    if old_dungeons is not None:
        cleaned: dict[str, str] = {}
        for category, options in TRAINING_DUNGEONS.items():
            chosen = old_dungeons.get(category, "")
            if chosen in options:
                cleaned[category] = chosen
        values["training_dungeons"] = cleaned
        if old_version < 2 and "weekly_review_dungeon" not in raw:
            # 旧版把「重案回顾」当历练分类，副本只有一个「永恒与瞬息」：带到新的重案回顾副本下拉。
            legacy = old_dungeons.get("重案回顾", "")
            if legacy in WEEKLY_REVIEW_DUNGEONS:
                values["weekly_review_dungeon"] = legacy
    if values.get("training_target") == "重案回顾":
        # 旧版的「重案回顾」分类已由每日主任务里的重案回顾取代，不再作为普通历练分类。
        values["training_target"] = TRAINING_OFF
    if values.get("training_target") not in TRAINING_TARGETS:
        values["training_target"] = TRAINING_OFF
    if old_version < 2 and "weekly_review_dungeon" not in raw:
        # 旧版周本两项次数（已废弃）只用来延续副本偏好：只填了「告别与焚毁」时选它。
        eternal = _as_int(raw.get("weekly_review_eternal", 0), 0, 0, WEEKLY_REVIEW_MAX_COUNT)
        farewell = _as_int(raw.get("weekly_review_farewell", 0), 0, 0, WEEKLY_REVIEW_MAX_COUNT)
        if farewell > 0 and eternal == 0:
            values["weekly_review_dungeon"] = "告别与焚毁"
    if values.get("weekly_review_dungeon") not in WEEKLY_REVIEW_DUNGEONS:
        values["weekly_review_dungeon"] = WEEKLY_REVIEW_DUNGEONS[0]
    for name, choices in (
        ("hotel_level", HOTEL_LEVELS),
        ("hotel_difficulty", HOTEL_DIFFICULTIES),
        ("hotel_policy_mode", HOTEL_POLICIES),
    ):
        if name in values and values[name] not in choices:
            values[name] = choices[0]
    if "hotel_rewards" in values:
        cleaned_rewards: dict[str, str] = {}
        for level, value in values["hotel_rewards"].items():
            picks = parse_hotel_reward_picks(level, value)
            if picks is not None:
                cleaned_rewards[level] = ",".join(picks)
        values["hotel_rewards"] = cleaned_rewards
    if isinstance(values.get("hotel_mode"), str):
        values["hotel_mode"] = values["hotel_mode"].strip().lower()
    if "hotel_mode" not in raw or values.get("hotel_mode") not in HOTEL_MODES:
        # 旧版「每周随每日检查自动补跑」的旅馆勾选迁移为「周常」模式；其余回落关闭。
        legacy_weekly = "hotel_mode" not in raw and _as_bool(raw.get("hotel_weekly"), False)
        values["hotel_mode"] = "weekly" if legacy_weekly else "off"
    settings = SpSettings(**values)
    # daily_tasks 由主任务开关推导，保证配置里的列表与开关一致。
    derived = [
        key
        for key in CORE_TASK_KEYS
        if (key == "sp_weekly_review" and settings.weekly_review_enabled)
        or (key == "sp_training" and training_selected(settings))
    ]
    settings.daily_tasks = derived
    return settings
