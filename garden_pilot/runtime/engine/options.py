"""Engine option schemas and the adapter for the separate application launcher."""

import logging
from pathlib import Path

from garden_pilot.runtime.engine.settings import ConfigOption, GlobalConfig
from gpcore.core.icons import Icon


_log = logging.getLogger("gpcore.settings")
KILL_LAUNCHER_AFTER_START = "Kill Launcher After Start"

_BLUR_DEFAULTS = {"Enable Blur": False, "Blur Algorithm": "Inpaint", "Blur Interval": 1}
_BASIC_DEFAULTS = {
    "Auto Start Game When App Starts": False,
    "Minimize Window to System Tray when Closing": False,
    "Mute Game while in Background": False,
    "Auto Resize Game Window": True,
    "Exit App when Game Exits": False,
    "Use DirectML": "Yes",
    "Trigger Interval": 1,
    "Start/Stop": "F9",
    KILL_LAUNCHER_AFTER_START: True,
    "Launch with DX11": False,
}


def _dropdown(*values):
    return {"type": "drop_down", "options": list(values)}


def create_basic_options(enable_blur=False):
    defaults = _BASIC_DEFAULTS.copy()
    widgets = {
        "Use DirectML": _dropdown("Auto", "Yes", "No"),
        "Start/Stop": _dropdown("None", "F9", "F10", "F11", "F12"),
    }
    descriptions = {"Use DirectML": "使用 GPU 推理", "Start/Stop": "启动与停止快捷键", "Trigger Interval": "触发任务间隔（毫秒）"}
    if enable_blur:
        defaults.update(_BLUR_DEFAULTS)
        widgets.update({
            "Enable Blur": {"sub_configs": {True: ["Blur Algorithm", "Blur Interval"]}},
            "Blur Algorithm": _dropdown("Blur", "Inpaint"),
            "Blur Interval": {"min": 0},
        })
        descriptions.update({"Enable Blur": "遮挡画面中的标识", "Blur Interval": "遮挡区域刷新间隔（秒）"})
    return ConfigOption("Basic Options", defaults, config_description=descriptions, config_type=widgets, icon=Icon.GAME)


basic_options = create_basic_options()


def register_basic_options(registry, enable_blur=False):
    options = create_basic_options(enable_blur)
    current = registry.get_config(options)
    if enable_blur:
        # A game can register the basic group before making its overlay capability known.
        with current._edit_lock:
            current.default.update(_BLUR_DEFAULTS)
            for key, default in _BLUR_DEFAULTS.items():
                current.setdefault(key, default)
        registered = registry.config_options[options.name]
        registered.default_config.update(_BLUR_DEFAULTS)
        registered.config_type.update(options.config_type)
        registered.config_description.update(options.config_description)
    return current


APP_LAUNCHER_OPTION_NAME = "App Launcher"
APP_LAUNCHER_AUTO_START = "Auto Start {app_name}"
APP_LAUNCHER_UPDATE_METHOD = "Auto Update"
APP_LAUNCHER_ACTION = "Launcher"
APP_LAUNCHER_OPEN = "Open Launcher"
UPDATE_METHOD_LABELS = {
    "Manual Update": "MANUAL_UPDATE",
    "Automatic Update(Release Only)": "AUTO_UPDATE",
    "Automatic Update (Pre-release)": "AUTO_UPDATE_PRE_RELEASE",
}
UPDATE_METHOD_VALUES = {code: display for display, code in UPDATE_METHOD_LABELS.items()}


def _launcher_values(raw):
    if type(raw.get("auto_start")) is not bool or raw.get("update_method") not in UPDATE_METHOD_VALUES:
        raise ValueError("启动器配置格式无效")
    return {APP_LAUNCHER_AUTO_START: raw["auto_start"],
            APP_LAUNCHER_UPDATE_METHOD: UPDATE_METHOD_VALUES[raw["update_method"]]}


class AppLauncherConfig(dict):
    """Present the launcher preferences through the same settings interface."""

    def __init__(self, launcher, stored, basic_config=None):
        self.launcher = launcher
        self.basic_config = basic_config
        self.default = {APP_LAUNCHER_AUTO_START: False,
                        APP_LAUNCHER_UPDATE_METHOD: UPDATE_METHOD_VALUES["AUTO_UPDATE"]}
        super().__init__(_launcher_values(stored))
        if basic_config is not None and KILL_LAUNCHER_AFTER_START in basic_config:
            dict.__setitem__(self, KILL_LAUNCHER_AFTER_START, basic_config[KILL_LAUNCHER_AFTER_START])

    def __setitem__(self, setting, value):
        if value == self.get(setting):
            return
        if setting == APP_LAUNCHER_AUTO_START and type(value) is bool:
            self._write(auto_start=value)
        elif setting == APP_LAUNCHER_UPDATE_METHOD and isinstance(value, str) and value in UPDATE_METHOD_LABELS:
            self._write(update_method=UPDATE_METHOD_LABELS[value])
        elif setting == KILL_LAUNCHER_AFTER_START and self.basic_config is not None and type(value) is bool:
            self.basic_config[setting] = value
            dict.__setitem__(self, setting, self.basic_config[setting])

    def get_default(self, key):
        if key == KILL_LAUNCHER_AFTER_START and self.basic_config is not None:
            return self.basic_config.get_default(key)
        return self.default.get(key)

    def has_user_config(self):
        return True

    def reset_to_default(self):
        self._write(auto_start=False, update_method="AUTO_UPDATE")

    def _write(self, **updates):
        try:
            values = _launcher_values(self.launcher.update_app_config(**updates))
        except Exception:
            _log.warning("无法写入启动器设置", exc_info=True)
            return
        dict.update(self, values)


def create_app_launcher_options(launcher, basic_config=None):
    methods = ("get_app_json_path", "get_app_config", "update_app_config")
    if not all(callable(getattr(launcher, name, None)) for name in methods):
        return None
    try:
        path = launcher.get_app_json_path()
        if not path or not Path(path).is_file():
            return None
        current = AppLauncherConfig(launcher, launcher.get_app_config(), basic_config)
    except Exception:
        _log.warning("启动器设置不可用", exc_info=True)
        return None
    widgets = {APP_LAUNCHER_UPDATE_METHOD: _dropdown(*UPDATE_METHOD_LABELS)}
    launch = getattr(launcher, "show_pyappify", None)
    if callable(launch):
        widgets[APP_LAUNCHER_ACTION] = {
            "type": "button", "text": APP_LAUNCHER_OPEN, "icon": Icon.UPDATE, "callback": launch,
        }
    options = ConfigOption(APP_LAUNCHER_OPTION_NAME, config_type=widgets, icon=Icon.APPLICATION)
    return options, current


def register_app_launcher_options(registry, launcher):
    item = create_app_launcher_options(launcher, registry.configs.get(basic_options.name))
    if item is None:
        return None
    basic = registry.config_options.get(basic_options.name)
    if basic is not None:
        basic.config_type[KILL_LAUNCHER_AFTER_START] = {"hidden": True}
    return registry.register_config(*item)
