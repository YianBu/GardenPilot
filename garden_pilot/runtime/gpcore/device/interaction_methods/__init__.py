from gpcore.device.interaction_methods.adb import ADBInteraction
from gpcore.device.interaction_methods.base import BaseInteraction
from gpcore.device.interaction_methods.browser import BrowserInteraction
from gpcore.device.interaction_methods.do_nothing import DoNothingInteraction
from gpcore.device.interaction_methods.foreground_post_message import ForegroundPostMessageInteraction
from gpcore.device.interaction_methods.genshin import GenshinInteraction, INPUT, MOUSEINPUT, SendInput
from gpcore.device.interaction_methods.keys import ADB_KEY_MAP, PYDIRECT_KEY_MAP, normalize_pydirect_key, vk_key_dict
from gpcore.device.interaction_methods.post_message import PostMessageInteraction
from gpcore.device.interaction_methods.pydirect import PyDirectInteraction
from gpcore.device.interaction_methods.pynput import PynputInteraction
from gpcore.device.interaction_methods.swipe import insert_swipe
