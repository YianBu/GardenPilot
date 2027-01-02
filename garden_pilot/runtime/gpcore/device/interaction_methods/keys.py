"""Button aliases and Win32 virtual-key lookup shared by input backends."""
import win32con


_side_buttons = {
    alias: number
    for number, aliases in enumerate(
        ("x1 xbutton1 mouse4 mb4 button.x1 mouseback", "x2 xbutton2 mouse5 mb5 button.x2 mouseforward"), 1)
    for alias in aliases.split()
}


def get_mouse_button(key):
    return _side_buttons.get(str(key).lower().translate(str.maketrans("", "", "_ ")))


def is_mouse_button(key):
    return get_mouse_button(key) is not None


_named_keys = {
    "ESCAPE": "ESC", "CONTROL": "CTRL", "LCONTROL": "LCTRL CTRL_L", "RCONTROL": "RCTRL CTRL_R",
    "MENU": "ALT", "LMENU": "LALT ALT_L", "RMENU": "RALT ALT_R",
    "LSHIFT": "SHIFT_L", "RSHIFT": "SHIFT_R", "RETURN": "ENTER",
    "BACK": "BACKSPACE", "PRIOR": "PAGEUP PAGE_UP", "NEXT": "PAGEDOWN PAGE_DOWN",
    "CAPITAL": "CAPSLOCK CAPS_LOCK", "NUMLOCK": "NUM_LOCK", "SCROLL": "SCROLLLOCK SCROLL_LOCK",
    "SNAPSHOT": "PRINTSCREEN PRINT_SCREEN", "LWIN": "WIN WINDOWS COMMAND CMD CMD_L META", "RWIN": "CMD_R",
}

vk_key_dict = {
    alias: getattr(win32con, f"VK_{name}")
    for name, aliases in _named_keys.items() for alias in (name + " " + aliases).split()
}
for name in ("SHIFT TAB SPACE LEFT UP RIGHT DOWN HOME END INSERT DELETE".split()
             + [f"F{i}" for i in range(1, 25)]):
    vk_key_dict[name] = getattr(win32con, f"VK_{name}", 111 + int(name[1:]) if name.startswith("F") else 0)

PYDIRECT_KEY_MAP = {
    alias.lower(): f"{key}{side}"
    for key, sides in {"alt": ("LALT ALT_L", "RALT ALT_R"),
                       "ctrl": ("LCTRL CTRL_L LCONTROL", "RCTRL CTRL_R RCONTROL"),
                       "shift": ("LSHIFT SHIFT_L", "RSHIFT SHIFT_R")}.items()
    for side, aliases in zip(("left", "right"), sides) for alias in aliases.split()
}
PYDIRECT_KEY_MAP.update((key, key.replace("_", "")) for key in
                        ("page_up", "page_down", "caps_lock", "num_lock", "scroll_lock", "print_screen"))
PYDIRECT_KEY_MAP.update(dict.fromkeys(("cmd", "cmd_l", "cmd_r", "command", "meta", "windows"), "win"))


def normalize_pydirect_key(key):
    return PYDIRECT_KEY_MAP.get(str(key).lower(), str(key))
