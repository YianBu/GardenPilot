"""Both home ledgers use the same selection and count checks with their own item grids."""

from garden_pilot.ap.engine.home.reading import HomeReadError, item_name, recognize
from garden_pilot.ap.engine.image.home_items import reference_frame
from garden_pilot.ap.engine.image.stability import RegionSettle

COMPASS_NAMES = {1830001: "praise_compass", 1830002: "fertility_compass"}


def inspect_item(task, cell, tab, *, grid, active_tab):
    settle = previous = None
    next_click = 0.0
    for frame in task.loop(4, raise_if_time_out=False):
        candidate, previous = previous, None
        if frame is None:
            if settle is not None:
                settle.reset_baseline()
            continue
        image = reference_frame(frame)
        if active_tab(image) != tab:
            if settle is not None:
                settle.reset_baseline()
            continue
        current = next(
            (c for c in grid(image, tab, focus=cell)[0]
             if c.items == cell.items and c.x == cell.x and abs(c.y - cell.y) <= 3),
            None,
        )
        if current is None:
            if settle is not None:
                settle.reset_baseline()
            continue
        now = task.active_time()
        number = image[211:244, 1367:1500]
        if not current.selected(image):
            if now >= next_click:
                settle = RegionSettle(number.copy(), now)
                task.click(current.x / 1920, (current.y + 47) / 1080, after_sleep=0)
                next_click = now + 0.75
            elif settle is not None:
                settle.reset_baseline()
            continue
        # 选中框可能先于详情切换。数量没有明显变化时保留完整的慢加载等待。
        if settle is not None and not settle.update(number, now):
            continue
        key = cell.items[0]
        if len(cell.items) > 1:
            title = item_name("".join(b.name for b in task.ocr(0.711, 0.317, 0.929, 0.373, frame=frame)))
            match = [
                k
                for k in cell.items
                if any(
                    item_name(s) == title
                    for s in task.lang.home_order.matchers_for_all_locales(COMPASS_NAMES[k])
                )
            ]
            if len(match) != 1:
                continue
            key = match[0]
        (text,) = recognize(task, [number])
        if text.isdecimal() and int(text):
            previous = key, int(text)
            if candidate == previous:
                return previous
    raise HomeReadError(f"Unreadable item in backpack: {cell.items}")
