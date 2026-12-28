"""Filter the existing verified checkout by seed storage and backpack stock."""

from collections import Counter

from ap_engine.data.home_seeds import SHOP_SEEDS
from ap_engine.data.home_tabs import item_tab_key
from ap_engine.data.page import page_main
from ap_engine.home.advanced.inventory import HomeInventory
from ap_engine.home.farm_hut import FarmHut
from ap_engine.home.reading import HomeReadError


def below_threshold(task, requested, limit):
    items = {name: SHOP_SEEDS[name].value for name in requested}
    stored = Counter()
    for stack in FarmHut(task).read_slots():
        if stack is not None:
            stored[stack.item_id] += stack.count
    wanted = {key for key in items.values() if stored[key] < limit}
    bag = HomeInventory(task).scan_tabs({item_tab_key(key) for key in wanted}) if wanted else {}
    if not wanted.issubset(bag):
        raise HomeReadError("种子库存未核实，已取消购买。")
    if not task.ui_ensure(page_main):
        raise HomeReadError("未回到主界面，已取消购买。")
    return [name for name, key in items.items() if stored[key] + bag.get(key, 0) < limit]
