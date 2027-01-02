"""白银之城拖动轨迹，时间单位为秒。"""
from math import ceil
from time import sleep as pause


def drag_path(x1, y1, x2, y2, duration):
    steps = max(2, ceil(duration * 90))
    for i in range(1, steps + 1):
        t = i / steps
        progress = t * t * (3 - 2 * t)
        yield round(x1 + (x2 - x1) * progress), round(y1 + (y2 - y1) * progress)


def perform_drag(x1, y1, x2, y2, duration, *, down, up, move_held, move=None,
                 settle_time=0, hold=0.1, sleep=pause):
    if move:
        move(x1, y1)
        sleep(0.05)
    seconds = max(0.05, duration)
    interval = seconds / max(2, ceil(seconds * 90))
    position = (x1, y1)
    down(*position)
    try:
        sleep(max(0, hold))
        for point in drag_path(x1, y1, x2, y2, seconds):
            sleep(interval)
            move_held(*point)
            position = point
        for offset in (-1, 0):
            move_held(x2 + offset, y2)
            sleep(0.01)
        if settle_time > 0:
            sleep(settle_time)
    finally:
        up(*position)
