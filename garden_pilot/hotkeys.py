"""Global hotkeys for starting and stopping GardenPilot runs.

The bindings are registered with the Windows :func:`RegisterHotKey` API, so
they keep working while the game has focus or GardenPilot is in the
background.  ``config/hotkeys.json`` stores the user's choice.
"""

from __future__ import annotations

import ctypes
import json
import re
import time
from ctypes import wintypes
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QApplication

from .paths import CONFIG_DIR

SETTINGS_PATH = CONFIG_DIR / "hotkeys.json"

ACTION_TOGGLE = "toggle"
ACTION_STOP = "stop"
ACTION_LABELS = {ACTION_TOGGLE: "启动 / 停止", ACTION_STOP: "仅停止"}

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_NAMED_KEYS: dict[str, tuple[str, int]] = {
    "space": ("Space", 0x20),
    "tab": ("Tab", 0x09),
    "esc": ("Esc", 0x1B),
    "escape": ("Esc", 0x1B),
    "backspace": ("Backspace", 0x08),
    "enter": ("Enter", 0x0D),
    "return": ("Enter", 0x0D),
    "insert": ("Insert", 0x2D),
    "delete": ("Delete", 0x2E),
    "del": ("Delete", 0x2E),
    "home": ("Home", 0x24),
    "end": ("End", 0x23),
    "pageup": ("PageUp", 0x21),
    "page up": ("PageUp", 0x21),
    "page-down": ("PageDown", 0x22),
    "pagedown": ("PageDown", 0x22),
    "page down": ("PageDown", 0x22),
    "up": ("Up", 0x26),
    "down": ("Down", 0x28),
    "left": ("Left", 0x25),
    "right": ("Right", 0x27),
    "pause": ("Pause", 0x13),
    "print": ("Print", 0x2C),
    "printscreen": ("Print", 0x2C),
    "print screen": ("Print", 0x2C),
    "prtsc": ("Print", 0x2C),
    "scrolllock": ("ScrollLock", 0x91),
    "numlock": ("NumLock", 0x90),
    "capslock": ("CapsLock", 0x14),
}

_MODIFIER_KEYS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "windows": MOD_WIN,
    "meta": MOD_WIN,
}

_FUNCTION_KEY = re.compile(r"f([1-9]|1[0-9]|2[0-4])")


@dataclass(frozen=True)
class HotkeySpec:
    """A parsed global hotkey."""

    modifiers: int
    vk: int
    text: str


def _key_parts(part: str) -> tuple[str, int]:
    low = part.strip().lower()
    if low in _NAMED_KEYS:
        return _NAMED_KEYS[low]
    match = _FUNCTION_KEY.fullmatch(low)
    if match:
        number = int(match.group(1))
        return f"F{number}", 0x70 + number - 1
    if len(part) == 1 and part.isascii():
        if part.isalpha():
            return part.upper(), ord(part.upper())
        if part.isdigit():
            return part, ord(part)
    raise ValueError(f"不支持的按键：{part}")


def _modifier_text(modifiers: int) -> list[str]:
    parts = []
    if modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if modifiers & MOD_ALT:
        parts.append("Alt")
    if modifiers & MOD_SHIFT:
        parts.append("Shift")
    if modifiers & MOD_WIN:
        parts.append("Win")
    return parts


def parse_hotkey(text: str | None) -> HotkeySpec | None:
    """Parse ``Ctrl+Shift+F9`` style text.

    Empty text means the action has no binding.  Invalid text raises
    ``ValueError`` with a user-facing Chinese message.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    parts = [part.strip() for part in raw.replace("＋", "+").split("+") if part.strip()]
    if not parts:
        return None
    modifiers = 0
    key_text: str | None = None
    vk = 0
    for part in parts:
        low = part.lower()
        if low in _MODIFIER_KEYS:
            modifiers |= _MODIFIER_KEYS[low]
            continue
        if key_text is not None:
            raise ValueError("一个快捷键只能包含一个主键")
        key_text, vk = _key_parts(part)
    if key_text is None:
        raise ValueError("快捷键需要包含一个主键，例如 F9")
    display = format_hotkey(modifiers, key_text)
    return HotkeySpec(modifiers=modifiers, vk=vk, text=display)


def format_hotkey(modifiers: int, key_text: str) -> str:
    return "+".join([*_modifier_text(modifiers), key_text])


@dataclass
class HotkeySettings:
    enabled: bool = True
    toggle: str = "F9"
    stop: str = "F10"


def _clean_binding(value, default: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        spec = parse_hotkey(text)
    except ValueError:
        return default
    return spec.text if spec is not None else ""


def load_settings(path: Path | None = None) -> HotkeySettings:
    """Read ``config/hotkeys.json``, creating it with defaults on first run."""
    target = Path(path) if path else SETTINGS_PATH
    defaults = HotkeySettings()
    if not target.exists():
        try:
            save_settings(defaults, target)
        except OSError:
            pass
        return defaults
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    enabled = raw.get("enabled", defaults.enabled)
    return HotkeySettings(
        enabled=bool(enabled),
        toggle=_clean_binding(raw.get("toggle", defaults.toggle), defaults.toggle),
        stop=_clean_binding(raw.get("stop", defaults.stop), defaults.stop),
    )


def save_settings(settings: HotkeySettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


class _HotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, manager: "GlobalHotkeyManager") -> None:
        super().__init__()
        self._manager = manager
        self._last_message: tuple[int, int, int, int, int] | None = None
        self._last_seen = 0.0

    def nativeEventFilter(self, event_type, message):  # noqa: N802 - Qt API
        try:
            if message is None:
                return False, 0
            name = bytes(event_type) if not isinstance(event_type, str) else event_type.encode()
            if b"windows" not in name:
                return False, 0
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                # Qt can hand the same posted message to native event filters
                # twice.  Ignore the second copy so one key press toggles once.
                key = (
                    int(msg.hWnd),
                    int(msg.message),
                    int(msg.wParam),
                    int(msg.lParam),
                    int(msg.time),
                )
                now = time.monotonic()
                if key == self._last_message and now - self._last_seen < 0.05:
                    return False, 0
                self._last_message = key
                self._last_seen = now
                self._manager._dispatch(int(msg.wParam))
        except Exception:  # noqa: BLE001 - native messages must never crash the UI
            return False, 0
        return False, 0


def _register_error(code: int) -> str:
    if code == 1409:
        return "已被其他程序占用"
    if code == 1400:
        return "窗口句柄无效"
    return f"注册失败（Windows 错误 {code}）"


class GlobalHotkeyManager(QObject):
    """Register a small set of system-wide hotkeys for the main window."""

    triggered = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._registered: dict[int, str] = {}
        self._hwnd = 0
        self._next_id = 0xB100
        self._user32 = None
        try:
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._user32.RegisterHotKey.argtypes = [
                wintypes.HWND,
                ctypes.c_int,
                wintypes.UINT,
                wintypes.UINT,
            ]
            self._user32.RegisterHotKey.restype = wintypes.BOOL
            self._user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            self._user32.UnregisterHotKey.restype = wintypes.BOOL
        except Exception:  # noqa: BLE001 - non-Windows or restricted runtime
            self._user32 = None
        self._filter = _HotkeyEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    def apply(self, hwnd: int, bindings: dict[str, str], enabled: bool = True) -> dict[str, str]:
        """Replace the current bindings. Return per-action error messages."""
        self.clear()
        self._hwnd = int(hwnd or 0)
        errors: dict[str, str] = {}
        if not enabled:
            return errors
        if self._user32 is None:
            return {action: "当前系统不支持全局快捷键" for action in bindings}
        if not self._hwnd:
            return {action: "窗口尚未就绪" for action in bindings}
        used: set[tuple[int, int]] = set()
        for action, text in bindings.items():
            try:
                spec = parse_hotkey(text)
            except ValueError as exc:
                errors[action] = str(exc)
                continue
            if spec is None:
                continue
            key = (spec.modifiers, spec.vk)
            if key in used:
                errors[action] = "与另一个快捷键重复"
                continue
            hotkey_id = self._next_id
            self._next_id += 1
            if self._user32.RegisterHotKey(
                self._hwnd, hotkey_id, spec.modifiers | MOD_NOREPEAT, spec.vk
            ):
                used.add(key)
                self._registered[hotkey_id] = action
            else:
                errors[action] = _register_error(ctypes.get_last_error())
        return errors

    def clear(self) -> None:
        if self._user32 is None:
            self._registered.clear()
            return
        for hotkey_id in list(self._registered):
            try:
                self._user32.UnregisterHotKey(self._hwnd, hotkey_id)
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass
        self._registered.clear()

    def registered_actions(self) -> tuple[str, ...]:
        return tuple(self._registered.values())

    def _dispatch(self, hotkey_id: int) -> None:
        action = self._registered.get(hotkey_id)
        if action:
            self.triggered.emit(action)

    def dispose(self) -> None:
        self.clear()
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:  # noqa: BLE001 - already gone
                pass
