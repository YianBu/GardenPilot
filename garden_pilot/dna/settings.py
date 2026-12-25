"""GardenPilot-side settings for the 二重螺旋 daily flow."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..paths import CONFIG_DIR

SETTINGS_PATH = CONFIG_DIR / "dna_daily.json"

HEDGE = "避险"
DEFENCE = "扼守"

DAILY_COMBAT_CONFIGS = ("AutoHedge", "Auto65ArtifactTask_Fast")
DAILY_COMBAT_DEFAULTS = {
    "超时时间": 90,
    "随机游走": False,
    "挂机模式": "开局向前走",
    "开局向前走": 4.0,
    "战斗侦测": True,
    "角色": "黎瑟",
}
MIJIN_TASK_CONFIG = "AutoMijinTask"
# 周一随每日流程跑的 DnaMijinWeeklyTask 是 AutoMijinTask 的子类，gpcore 按类名
# 读写它自己的配置文件；设置页只改了 AutoMijinTask.json 的话，周常检查会继续用
# 旧文件里的「轮次」（比如 4 而不是 5）。保存时两份一起写，引擎启动周常任务前也会
# 用 load_mijin_task_config() 覆盖一次。
MIJIN_WEEKLY_TASK_CONFIG = "DnaMijinWeeklyTask"
MIJIN_TASK_DEFAULTS = {
    "超时时间": 180,
    "轮次": 5,
    "挂机模式": "开局向前走",
    "开局向前走": 1.0,
    "进本等待(秒)": 0.0,
    "使用角色": "止流",
}


def dna_task_config_path(name: str) -> Path:
    return CONFIG_DIR / "dna" / f"{name}.json"


def load_task_config(name: str, defaults: dict | None = None) -> dict:
    """Read one DNA engine task config, overlaying it on *defaults*."""
    values = dict(defaults or {})
    try:
        raw = json.loads(dna_task_config_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return values
    if isinstance(raw, dict):
        values.update(raw)
    return values


def save_task_config(name: str, values: dict) -> Path:
    """Merge *values* into an existing task config and write it back."""
    target = dna_task_config_path(name)
    cfg = load_task_config(name, {})
    cfg.update(values)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def load_daily_combat_config() -> dict:
    return load_task_config(DAILY_COMBAT_CONFIGS[0], DAILY_COMBAT_DEFAULTS)


def save_daily_combat_config(values: dict) -> None:
    payload = dict(values)
    payload["角色"] = "黎瑟"
    for name in DAILY_COMBAT_CONFIGS:
        save_task_config(name, payload)


def load_mijin_task_config() -> dict:
    return load_task_config(MIJIN_TASK_CONFIG, MIJIN_TASK_DEFAULTS)


def save_mijin_task_config(values: dict) -> None:
    save_task_config(MIJIN_TASK_CONFIG, values)
    save_task_config(MIJIN_WEEKLY_TASK_CONFIG, values)


@dataclass
class DnaDailySettings:
    targets: list[str] = field(default_factory=lambda: [HEDGE])
    extra_tasks: list[str] = field(default_factory=lambda: ["mijin"])
    exit_after: bool = False


def load_settings(path: Path | None = None) -> DnaDailySettings:
    target = Path(path) if path else SETTINGS_PATH
    defaults = DnaDailySettings()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    targets = [str(item) for item in raw.get("targets", defaults.targets)]
    targets = [item for item in targets if item in (HEDGE, DEFENCE)]
    extras = [str(item) for item in raw.get("extra_tasks", defaults.extra_tasks)]
    extras = [item for item in extras if item in ("mijin",)]
    return DnaDailySettings(
        targets=targets or [HEDGE],
        extra_tasks=extras,
        exit_after=bool(raw.get("exit_after", False)),
    )


def save_settings(settings: DnaDailySettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target
