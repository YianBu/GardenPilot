"""蓝色星原家园每日页面使用的物品目录（名称、星级、图标与搜索）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .engine.data.home_orders import BACKPACK_ITEMS, FOOD_PRIORITIES, SALE_PRICES, TERMINAL_RECIPES, output_ids
from .engine.data.home_seeds import SEED_PRODUCTS, SHOP_SEEDS
from .settings import CROP_KEYS, SEED_KEYS

GRADE_PREFIXES = ("普通", "优质", "卓越", "完美", "臻品")
PRIORITY_LABELS = {"high": "优先高品质食材", "low": "优先低品质食材"}


@dataclass(frozen=True)
class HomeItem:
    key: int
    label: str
    name: str
    icon: Path | None


def format_graded_name(name: str, grade: int) -> str:
    return f"{name}  {grade}★" if grade else name


def item_grade(key: int) -> int:
    return BACKPACK_ITEMS[key].grade if key in BACKPACK_ITEMS else 0


def item_base_name(key: int) -> str:
    item = BACKPACK_ITEMS[key]
    raw = item.name
    if item.grade and raw.startswith(GRADE_PREFIXES):
        return raw[2:]
    return raw


def item_label(key: int) -> str:
    if key in FOOD_PRIORITIES:
        priority = FOOD_PRIORITIES[key]
        name = f"{TERMINAL_RECIPES[key].name} · {PRIORITY_LABELS.get(priority, priority)}"
        return name + ("  ★↓" if priority == "high" else "  ★↑")
    if key in BACKPACK_ITEMS:
        return format_graded_name(item_base_name(key), BACKPACK_ITEMS[key].grade)
    return f"物品 {key}"


def item_icon(key: int) -> Path | None:
    if key in FOOD_PRIORITIES:
        outputs = output_ids(key)
        return BACKPACK_ITEMS[outputs[0]].icon if outputs and outputs[0] in BACKPACK_ITEMS else None
    item = BACKPACK_ITEMS.get(key)
    return item.icon if item is not None else None


def make_item(key: int) -> HomeItem:
    return HomeItem(key=key, label=item_label(key), name=item_base_name(key) if key in BACKPACK_ITEMS else item_label(key), icon=item_icon(key))


def craft_items(exclude: set[int] | None = None) -> list[HomeItem]:
    used = exclude or set()
    return [make_item(key) for key in TERMINAL_RECIPES if key not in used]


def sale_items(exclude: set[int] | None = None) -> list[HomeItem]:
    used = exclude or set()
    return [make_item(key) for key in SALE_PRICES if key not in used]


def seed_options() -> list[tuple[str, Path]]:
    return [(name, SHOP_SEEDS[name].icon) for name in SEED_KEYS]


def crop_options() -> list[tuple[str, Path]]:
    options: list[tuple[str, Path]] = []
    for name in CROP_KEYS:
        product = SEED_PRODUCTS[SHOP_SEEDS[f"{name}种子"].value]
        options.append((name, BACKPACK_ITEMS[product].icon))
    return options


def matches(label: str, query: str) -> bool:
    text = label.casefold().replace(" ", "")
    terms = [term.casefold() for term in query.split() if term]
    return all(term.replace(" ", "") in text for term in terms)
