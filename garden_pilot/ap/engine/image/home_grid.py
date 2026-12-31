"""Shared icon matching for both backpack readers. Geometry and star detection stay reader-specific."""

from collections import defaultdict
from dataclasses import dataclass
from functools import cache

import cv2
import numpy as np

from garden_pilot.ap.engine.data.home_orders import BACKPACK_ITEMS
from garden_pilot.ap.engine.image.home_items import item_score, item_texture

RARITY_BGR = np.array([(173, 159, 134), (129, 210, 38), (255, 170, 52), (255, 81, 140), (41, 182, 255)])


def backpack_tab(item: int) -> int:
    tab = BACKPACK_ITEMS[item].tab
    return 203 if tab in (204, 206) else tab


def _vector(image):
    small = cv2.resize(image, (24, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    if small.shape[2] == 4:
        small = (small[:, :, :3] - 232) * (small[:, :, 3:] / 255)
    else:
        small -= 232
    # Ignore the rarity strip, stars, and the food category tag.
    small[:5, :5] = 0
    flat = small[:21].flatten()
    return flat / max(cv2.norm(flat), 1.0)


@cache
def _gallery(tab):
    groups = defaultdict(list)
    for key, item in BACKPACK_ITEMS.items():
        if backpack_tab(key) == tab:
            groups[item.icon].append(key)
    return tuple(groups.values()), np.stack([_vector(item_texture(path)) for path in groups])


@dataclass(frozen=True, slots=True)
class Cell:
    x: int
    y: int
    items: tuple[int, ...]

    def selected(self, frame) -> bool:
        """卡片选中时左侧和数量下方都有高亮金边，避免把上一件物品的详情当成当前数量。"""
        x, y = self.x, self.y
        left = frame[y + 15 : y + 80, x - 58 : x - 54, 2]
        bottom = frame[y + 119 : y + 125, x - 36 : x + 36, 2]
        return bool(left.mean(axis=0).max() > 150 and bottom.mean(axis=1).max() > 135)

    def number(self, frame):
        return frame[self.y + 98 : self.y + 119, self.x - 37 : self.x + 38]


def match_cells(frame, tab, cards, read_grade, *, focus: Cell | None = None):
    # Keep the full gallery and both rival scores. Only skip other positions
    # when rechecking the open detail panel on a new frame.
    if focus is not None:
        cards = [(x, y) for x, y in cards if x == focus.x and abs(y - focus.y) <= 3]
        if not cards:
            return []
    groups, vectors = _gallery(tab)
    samples = np.stack([_vector(frame[y - 1 : y + 94, x - 47 : x + 48]) for x, y in cards])
    scores = cv2.gemm(samples, vectors, 1, np.empty((0, 0), np.float32), 0, flags=cv2.GEMM_2_T)
    cells = []
    for (x, y), row in zip(cards, scores, strict=True):
        best, other = np.argsort(row)[-2:][::-1]
        # The card edge and the icon can be a couple of pixels out of sync
        # during a tab change. Keep the same cutoff and still verify with
        # the masked template below when only an offset matches.
        if row[best] < 0.77 and not any(
            vectors[best] @ _vector(frame[y - 1 + dy : y + 94 + dy, x - 47 : x + 48]) >= 0.77 for dy in (2, -2)
        ):
            continue
        if row[best] < 0.92 or row[best] - row[other] < 0.025:
            area = frame[y - 5 : y + 98, x - 51 : x + 52]
            first, second = sorted(
                ((item_score(area, BACKPACK_ITEMS[groups[i][0]].icon), i) for i in (best, other)), reverse=True
            )
            if first[0] < 0.58 or first[0] - second[0] < 0.045:
                continue
            best = first[1]
        group = groups[best]
        if len({BACKPACK_ITEMS[key].rarity for key in group}) > 1:
            bar = frame[y + 94 : y + 96, x + 30 : x + 42].mean(axis=(0, 1))
            rarity = np.linalg.norm(RARITY_BGR - bar, axis=1).argmin()
            group = [key for key in group if BACKPACK_ITEMS[key].rarity == rarity]
        if any(BACKPACK_ITEMS[key].grade for key in group):
            grade = read_grade(frame, x, y)
            group = [key for key in group if BACKPACK_ITEMS[key].grade == grade]
        if group:
            cells.append(Cell(x, y, tuple(group)))
    return cells
