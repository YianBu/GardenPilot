"""Vector landscapes shared by the theme picker, rail and game cards."""

from functools import lru_cache
from math import cos, sin

from PySide6.QtSvg import QSvgRenderer


def _circle(x, y, radius, color):
    return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{color}"/>'


def _flower(x, y, scale, angle=0):
    petals = "".join(
        f'<path d="M0 0Q-8-5-3-11L0-9L3-11Q8-5 0 0" transform="rotate({a})"/>'
        for a in range(0, 360, 72)
    )
    return (
        f'<g transform="translate({x} {y}) scale({scale}) rotate({angle})" fill="#FFF9F4">'
        + petals + _circle(0, 0, 2.3, "#EE9F80") + "</g>"
    )


def _cherry():
    branches = (
        '<path fill="#864257" d="M320 16Q286 31 264 48L272 29L304 0H320ZM289 24'
        'Q239 43 169 25Q215 42 267 34L247 54L219 64L249 57Z"/>'
    )
    clusters = ""
    for x, y, r in ((307, 8, 37), (267, 13, 27), (246, 28, 18), (204, 22, 18),
                    (176, 23, 12), (230, 58, 10), (258, 49, 15), (295, 49, 16),
                    (120, 131, 24), (82, 122, 22), (38, 103, 39), (2, 81, 33)):
        for i, color in enumerate(("#DC7794", "#EB96AB", "#F6B3C2", "#FFD1D6")):
            clusters += _circle(x + r * cos(i * 1.9) * .48, y - i * r * .18, r * .81, color)
    return branches + clusters + "".join(
        _flower(x, y, size, i * 23) for i, (x, y, size) in enumerate((
            (30, 77, 1.5), (62, 102, 1.2), (93, 115, .8), (204, 24, .7),
            (240, 16, 1.2), (269, 33, .85), (303, 44, 1.4), (230, 56, .58),
        ))
    )


def _stars():
    return "".join(
        _circle((31 + i * 71) % 320, (7 + i * i * 3) % 106, (.5, .8, 1.1)[i % 3], "#FFEFC4")
        for i in range(36)
    ) + "".join(
        f'<path fill="#FFEECC" transform="translate({x} {y}) scale({s})" '
        'd="M-6 0Q0 0 0-8Q0 0 6 0Q0 0 0 8Q0 0-6 0"/>'
        for x, y, s in [(64, 44, .9), (152, 24, .58), (230, 76, .7), (255, 32, 1.2)]
    )


def _planet():
    return (
        '<g transform="translate(177 59) rotate(-22)">'
        '<ellipse rx="74" ry="12" fill="none" stroke="#E3C6FF" stroke-width="4"/>'
        + _circle(0, 0, 33, "#B297F4") +
        '<path d="M-30-14A33 33 0 0 1 30-14Q3-3-30-14" fill="#F2CBFA"/>'
        '<path d="M-32 6A33 33 0 0 0 32 6Q0 21-32 6" fill="#856DDD"/>'
        '<path d="M-74 0A74 12 0 0 0 74 0" fill="none" stroke="#F5DCFF" stroke-width="4"/></g>'
    )


def _coast():
    return (
        '<path fill="#FFFDF4" d="M-6 45Q3 33 27 35Q57 2 81 33Q103 32 107 45Z'
        'M230 54Q246 39 263 43Q287 17 308 42L330 54Z"/>'
        '<path d="M-8 68L35 47L100 74L269 73L307 55L326 65V145H-8" fill="#609FC4"/>'
        '<path d="M0 72H320V142H0" fill="#399ECF"/>'
        '<path fill="#0876AD" d="M0 93Q65 75 171 100T320 81V140H0"/>'
        '<path fill="#9BE3EC" d="M0 100Q103 125 220 97T320 100V142H0"/>'
        '<path fill="#F6DEAC" d="M0 113Q105 133 191 115T320 111V146H0"/>'
        '<path fill="none" stroke="#FFFDF1" stroke-width="3" d="M0 111Q105 131 191 113T320 109"/>'
        '<path fill="#174872" d="M128 87H177L169 93H137Z"/>'
        '<path fill="#FFFAE5" d="M153 42V84H130ZM157 54L175 84H157Z"/>'
        '<path fill="none" stroke="#326687" stroke-width="1.6" d="M102 30q6-3 10 3q5-7 13-6M125 14q4-2 8 2q2-4 7-4"/>'
    )


def _contours():
    curves = ""
    for i in range(13):
        curves += (
            f'<path transform="translate(0 {i * 6})" d="M-5 40L54 14L92 36L112 32L155 66'
            'L219 19L246 27L290 6L330 25" fill="none" stroke="#F3B653" stroke-width="1.4"/>'
        )
    return (
        '<path d="M0 70H320M160 0V140" stroke="#AD8240" stroke-dasharray="3 5"/>'
        + _circle(160, 55, 31, "#F8BA55") +
        '<path d="M-5 40L54 14L92 36L112 32L155 66L219 19L246 27L290 6L330 25V150H-5" fill="#2A251B"/>'
        + curves
    )


def _hills(moon):
    colors = ("#476D5E", "#315948", "#21473B", "#15362C") if moon else (
        "#B4CCA2", "#8AAF85", "#548464", "#2A5D47"
    )
    return "".join(f'<path d="{d}V150H0Z" fill="{c}"/>' for c, d in zip(colors, (
        "M0 65Q57 41 115 73T240 72Q290 50 320 56",
        "M0 74Q60 101 152 67T320 84",
        "M0 88Q77 61 163 98T320 83",
        "M0 112Q92 96 162 114T320 99",
    )))


def _scene(key):
    if key == "sakura":
        return _circle(122, 52, 31, "#FFF8E7") + (
            '<path fill="#F4CAD1" d="M0 94Q69 79 126 96T320 75V150H0"/>'
            '<path fill="#E79FB4" d="M0 120Q89 113 180 119T320 88V150H0"/>'
            + _cherry() +
            '<path fill="#D86D8F" d="M154 57q-1 9-10 7q1-8 10-7M174 89q10-3 9 7q-8 1-9-7M91 38q-6 10-12 2q6-6 12-2M280 86q-7 10-11 1q4-6 11-1"/>'
        )
    if key == "coast":
        return _circle(209, 38, 23, "#FFD579") + _coast()
    if key == "orbit":
        return _stars() + _planet() + (
            '<path fill="#544D95" d="M0 105L52 81L92 100L128 94L195 110L255 87L320 104V145H0"/>'
            '<path fill="#282B5C" d="M0 120L89 96L157 113L215 104L260 109L320 87V145H0"/>'
        )
    if key == "amber":
        return _contours()
    moon = key == "moon"
    sky = (_stars() + ' <path d="M184 17A25 25 0 1 0 205 54A23 23 0 0 1 184 17" fill="#FFE8A6"/>'
           if moon else _circle(181, 50, 27, "#F6BE66"))
    trees = ""
    for i in range(28):
        x = (17 + i * 53) % 321
        y = 91 + 16 * sin(i * 7) + (20 if 87 < x < 217 else 0)
        trees += (
            f'<path fill="{"#102E26" if moon else "#346B4B"}" transform="translate({x} {y})" '
            'd="M0-24L-8-6H-5L-12 8H-7L-16 26H16L7 8H12L5-6H8Z"/>'
        )
    return sky + _hills(moon) + trees + (
        "".join(_circle(12 + (i*37) % 290, 92 + (i*23) % 38, 1.3, "#FADF92") for i in range(12))
        if moon else ""
    )


@lru_cache(maxsize=24)
def landscape(theme, part: str) -> QSvgRenderer:
    background = {
        "paper": "#E7F0DA", "moon": "#22483F", "sakura": "#FCE3E3",
        "coast": "#A0DDFB", "orbit": "#312E66", "amber": "#29261E",
    }[theme.key]
    scene = _scene(theme.key)
    if part == "preview":
        view = "0 0 320 135"
        body = f'<rect width="320" height="135" fill="{background}"/>' + scene
    elif part == "rail":
        view = "62 -99 196 234"
        body = scene
    elif part == "hills":
        view = "0 0 974 142"
        body = (
            f'<path fill="{theme.accent}" opacity=".09" d="M0 116Q140 148 295 123T627 126T980 112V150H0Z"/>'
            f'<g opacity=".17" transform="translate(783 33) scale(.82)">{scene}</g>'
        )
    else:
        view = "0 0 160 135"
        body = f'<g transform="translate(-82 0)">{scene}</g>'
    return QSvgRenderer(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}">{body}</svg>'.encode()
    )
