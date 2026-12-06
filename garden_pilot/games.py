"""Game module registry.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GameProfile:
    """Everything the launcher needs to find and drive one game client."""

    key: str
    name: str
    subtitle: str
    exe_names: tuple[str, ...]
    title_hints: tuple[str, ...]
    window_classes: tuple[str, ...] = ("UnrealWindow",)
    screen: tuple[int, int] = (1920, 1080)
    foreground_default: bool = False
    template_prefix: str = ""

    def matches(self, exe: str, title: str, class_name: str) -> int:
        """Score a top-level window; higher is a better candidate."""
        score = 0
        exe = (exe or "").lower()
        if exe in self.exe_names:
            score += 100
        lowered = (title or "").lower()
        if lowered and any(hint in lowered for hint in self.title_hints):
            score += 50
        if class_name and class_name in self.window_classes:
            score += 30
        return score


WUTHERING = GameProfile(
    key="wuthering",
    name="鸣潮",
    subtitle="鸣潮 · 自动化助手",
    exe_names=("client-win64-shipping.exe",),
    title_hints=("鸣潮", "wuthering waves", "鳴潮"),
    foreground_default=False,
    template_prefix="",

)


NTE = GameProfile(
    key="nte",
    name="异环",
    subtitle="异环 · 自动化助手",
    exe_names=("htgame.exe",),
    title_hints=("异环", "neverness", "nte"),
    foreground_default=False,
    template_prefix="nte_",

)


GAMES: tuple[GameProfile, ...] = (WUTHERING, NTE)


def get_game(key: str) -> GameProfile:
    for game in GAMES:
        if game.key == key:
            return game
    raise KeyError(f"unknown game: {key}")


def default_game() -> GameProfile:
    return GAMES[0]


def game_names() -> str:
    return "、".join(game.name for game in GAMES)
