"""Desktop themes. Keep the catalogue independent of Qt for config and CLI use."""

from dataclasses import dataclass
from functools import lru_cache
import re

DEFAULT_THEME = "paper"


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    description: str
    dark: bool
    window: str
    rail: str
    card: str
    layer: str
    line: str
    edge: str
    text: str
    muted: str
    heading: str
    accent: str
    button: str
    hover: str
    soft: str
    banner: str
    highlight: str
    radius: int = 15
    font: str = "Noto Serif SC"


THEMES = {theme.key: theme for theme in (
    Theme("paper", "纸上游园", "暖纸色、苔绿与田园山丘", False,
          "#F4F2EB", "#FBF9F3", "#FFFDF8", "#F3EFE4", "#E2E0D4", "#C4B99F",
          "#21372C", "#62695E", "#1B4332", "#276A4D", "#1B4332", "#16382A",
          "#E1ECDF", "#F1F5E9", "#F2C074"),
    Theme("sakura", "樱花手札", "胭脂粉、象牙白与落樱", False,
          "#FBF3F4", "#FFF8F8", "#FFFCFB", "#FAEFF1", "#EBD9DC", "#D1AAB4",
          "#442933", "#765965", "#742D48", "#A03C60", "#963857", "#7B2949",
          "#F7DDE6", "#FFF1F0", "#DB7492", 18),
    Theme("coast", "晴空海岸", "晴空蓝、云白与海浪", False,
          "#EFF5FA", "#F8FCFF", "#FFFFFF", "#EBF3FB", "#D5E2EF", "#9FB8CD",
          "#19354E", "#4B6479", "#113F66", "#076299", "#116295", "#094C78",
          "#D7EAFA", "#E9F7FE", "#F8B453", 10, "Microsoft YaHei UI"),
    Theme("moon", "月下花园", "深松绿、月光与萤火", True,
          "#101D1B", "#122521", "#1A302B", "#213C35", "#324D46", "#53796E",
          "#E5F2EA", "#A8C4B7", "#DCF4DE", "#95DFB3", "#27684F", "#357C60",
          "#254C3E", "#19392F", "#F6D998"),
    Theme("orbit", "星河夜航", "午夜蓝、星云紫与行星", True,
          "#101426", "#14192F", "#1B213A", "#242C49", "#343D5F", "#56628B",
          "#ECEEFF", "#B4BFDE", "#E0DEFF", "#C1B4FF", "#6552B7", "#7761CD",
          "#333360", "#212949", "#E0BCFF", 12, "Microsoft YaHei UI"),
    Theme("amber", "琥珀终端", "炭黑、琥珀金与等高线", True,
          "#171715", "#1C1C19", "#23231F", "#2E2D27", "#413F36", "#736A54",
          "#F4EFDE", "#C7BFA9", "#FFDF9E", "#F4C56E", "#855514", "#966221",
          "#473820", "#302919", "#FFD180", 5, "Microsoft YaHei UI"),
)}


# Harvest seals use their own paper, rim and ink. Each state also has a
# distinct glyph and caption, so it remains recognisable without colour.
STAMP_COLORS = {
    "paper": {
        "done":    ("#F1F7EE", "#2F7D5B", "#1F5C40"),
        "running": ("#FFF2D9", "#B5630B", "#934506"),
        "failed":  ("#FBEAE8", "#B33831", "#961D1D"),
        "stopped": ("#F2ECE1", "#907354", "#6E5136"),
        "pending": ("#FAFBF4", "#828675", "#565E51"),
    },
    "sakura": {
        "done":    ("#FFF5F8", "#AF4268", "#8B2B4E"),
        "running": ("#FFF2DE", "#B46122", "#92440D"),
        "failed":  ("#FFE4E0", "#BC332C", "#9B201D"),
        "stopped": ("#F5EAF4", "#8E648C", "#70456D"),
        "pending": ("#FFFAF9", "#9D777F", "#77545D"),
    },
    "coast": {
        "done":    ("#EDF8FF", "#146BA3", "#07588E"),
        "running": ("#FFF4D6", "#AC6613", "#8C4804"),
        "failed":  ("#FFEEEC", "#BF493D", "#A32C26"),
        "stopped": ("#E8F0F9", "#637F9D", "#435F7A"),
        "pending": ("#F9FDFF", "#6E8496", "#476378"),
    },
    "moon": {
        "done":    ("#173B31", "#82CBA2", "#B3F0C7"),
        "running": ("#42371B", "#E9B94E", "#FFDB86"),
        "failed":  ("#472926", "#F78776", "#FFB6A5"),
        "stopped": ("#2E3935", "#A0B1A6", "#C9D5C9"),
        "pending": ("#152C27", "#799C8F", "#B2CFC3"),
    },
    "orbit": {
        "done":    ("#332C59", "#B7A0FC", "#DFD0FF"),
        "running": ("#42304C", "#F6AA75", "#FFD1A4"),
        "failed":  ("#462436", "#FD819F", "#FFB8CB"),
        "stopped": ("#303351", "#98A2CD", "#C1C8EB"),
        "pending": ("#1B213A", "#7E8DBB", "#BFC8ED"),
    },
    "amber": {
        "done":    ("#3E321D", "#DEB360", "#FFE2A3"),
        "running": ("#46291A", "#FF924E", "#FFC38B"),
        "failed":  ("#492522", "#FF7966", "#FFB3A2"),
        "stopped": ("#343129", "#BAA37E", "#E0CFB2"),
        "pending": ("#24231E", "#A39477", "#D0C3AB"),
    },
}


def theme_for(key: str) -> Theme:
    return THEMES.get(key, THEMES[DEFAULT_THEME])


# Original QSS and inline styles share the same paper swatches. Resolve them
# from the original source on each switch, never from a recoloured sheet.
@lru_cache(maxsize=len(THEMES))
def swatches(theme: Theme) -> dict[str, str]:
    if theme.key == DEFAULT_THEME:
        return {}
    colors = {}

    def bind(value, originals):
        for original in originals.split():
            colors["#" + original] = value

    bind(theme.window, "F4F2EB")
    bind(theme.rail, "FBF9F3")
    bind(theme.card, "FFFDF8 FBF9F2 FAFBF4")
    bind(theme.layer, "F3EFE4 F1EEE5 F6F3EA FAF7EF FAF7F0 FAF9F3 F1ECE0 F1EDE1 E6E1D5 EBE6D8")
    bind(theme.line, "E2E0D4 E4E2D7 E1D9C7 EAE3D3 D5DECF CFCEC2 D3C9B3 CDC3AB CFC5AE C6BDA8")
    bind(theme.edge, "C4B99F A99D82 AFA48A 9C917A B7CFAF A8BDA8 9DBF93 7FA976 8B907F B5AB93 C9C2B0")
    bind(theme.text, "1F2A24 21372C 44403C 505B51 57534E 12261C")
    bind(theme.muted, "62695E 6B6455 756F63 78716C 7A7465 8A8474 9B9585 A8A293 B5AF9F C2BCAC 849281 575E54")
    bind(theme.heading, "1B4332")
    bind(theme.accent, "2F7D5B 276A4D")
    bind(theme.hover, "16382A 112C21 2F5B46")
    bind(theme.soft, "E7EFE3 E1ECDF DCE9D6 CDE0C5 EEF4EA E1ECDC E4EEDD")
    bind(theme.banner, "F1F5E9")
    if theme.dark:
        bind("#8ADFB3", "1F5C40")
        bind("#1C4034", "E4F0E1 F1F7EE")
        bind("#538F74", "9EC49A")
        bind("#FFACA6", "9F1C1C")
        bind("#47292F", "FBEAE8 FECACA")
        bind("#A46568", "DE9C95 D7B7AE")
        bind("#FFCB83", "B45309 92400E D97706")
        bind("#433526", "FBF0DA FBF1DC FFFAEF")
        bind("#9F7947", "DCB273 E8C48D C08A45")
    return colors


_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_RADIUS = re.compile(r"border-radius: (10|12|14|15|16)px")


def stylesheet(source: str, theme: Theme) -> str:
    if theme.key == DEFAULT_THEME:
        return source
    # White button labels stay white. Input fields and solid actions use
    # dedicated background colours even when headings have light ink.
    for prop in ("background: ", "background-color: "):
        for color in ("#1B4332", "#2F7D5B", "#276A4D"):
            source = source.replace(prop + color, prop + "@primary@")
        source = source.replace(prop + "#FFFFFF", prop + "@input@")
        source = source.replace(prop + "#B45309", prop + "@running@")
    source = source.replace('font-family: "Noto Serif SC"', f'font-family: "{theme.font}"')
    if theme.radius != 15:
        source = _RADIUS.sub(lambda m: f"border-radius: {max(4, int(m[1]) + theme.radius - 15)}px", source)
    if theme.dark:
        source = source.replace("/chevron-down.svg", "/chevron-down-light.svg")
        source = source.replace("/chevron-up.svg", "/chevron-up-light.svg")
    palette = swatches(theme)
    source = _HEX.sub(lambda m: palette.get(m[0].upper(), m[0]), source)
    return (source.replace("@primary@", theme.button)
            .replace("@input@", theme.window if theme.dark else "#FFFFFF")
            .replace("@running@", "#A64F08"))
