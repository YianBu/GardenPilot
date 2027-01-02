"""Input backends used by the game engines."""
from .base import BaseInteraction
from .browser import BrowserInteraction
from .do_nothing import DoNothingInteraction
from .foreground_post_message import ForegroundPostMessageInteraction
from .genshin import INPUT, MOUSEINPUT, GenshinInteraction, SendInput
from .keys import PYDIRECT_KEY_MAP, normalize_pydirect_key, vk_key_dict
from .post_message import PostMessageInteraction
from .pydirect import PyDirectInteraction
from .pynput import PynputInteraction

__all__ = [
    "BaseInteraction", "BrowserInteraction", "DoNothingInteraction", "ForegroundPostMessageInteraction",
    "GenshinInteraction", "INPUT", "MOUSEINPUT", "SendInput", "PYDIRECT_KEY_MAP", "normalize_pydirect_key",
    "vk_key_dict", "PostMessageInteraction", "PyDirectInteraction", "PynputInteraction",
]
