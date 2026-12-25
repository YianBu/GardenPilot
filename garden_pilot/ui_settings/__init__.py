"""全局设置页：分段面板与快捷键录制控件。"""

from .background_panel import BackgroundPanel
from .hotkey_edit import HotkeyEdit
from .hotkey_panel import HotkeyPanel
from .maintenance_panel import MaintenancePanel
from .notification_panel import NotificationPanel
from .page import TAB_LABELS, SettingsPage
from .theme_panel import ThemePanel

__all__ = [
    "BackgroundPanel",
    "HotkeyEdit",
    "HotkeyPanel",
    "MaintenancePanel",
    "NotificationPanel",
    "SettingsPage",
    "ThemePanel",
    "TAB_LABELS",
]
