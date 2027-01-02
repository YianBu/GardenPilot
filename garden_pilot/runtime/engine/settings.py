"""Storage and validation for settings used by the built-in game engines."""

from copy import deepcopy
from pathlib import Path
from threading import RLock

from garden_pilot.settings_io import atomic_json, read_object


class ConfigOption:
    """Defaults and UI metadata for a named group of engine options."""

    def __init__(self, name, default=None, description="", config_description=None,
                 config_type=None, validator=None, icon=None, show_at_tab=False):
        self.name = name
        self.default_config = deepcopy(default or {})
        self.description = description
        self.config_description = dict(config_description or {})
        self.config_type = None if config_type is None else dict(config_type)
        self.validator = validator
        self.icon = icon
        self.show_at_tab = show_at_tab


class Config(dict):
    """A dict-compatible view that commits edits using the application's JSON writer."""

    config_folder = "configs"
    validation_notice = staticmethod(lambda message: None)
    # A few task-specific subclasses use different storage but share the mutation API.
    _edit_lock = RLock()

    def __init__(self, name, default, folder=None, validator=None):
        super().__init__()
        self.default = deepcopy(default)
        self.validator = validator
        self.config_file = str((Path(self.config_folder if folder is None else folder) / f"{name}.json").absolute())
        with self._edit_lock:
            saved = read_object(Path(self.config_file))
            if saved is None:
                self.reset_to_default()
            else:
                # Opening an older file fills defaults in memory. Only an edit writes a new file.
                self.verify_config(saved, self.default)

    def save_file(self):
        with self._edit_lock:
            atomic_json(Path(self.config_file), self)

    def get_default(self, key):
        return deepcopy(self.default.get(key))

    def has_user_config(self):
        return any(not key.startswith("_") for key in self)

    def validate(self, key, value):
        if self.validator is None:
            return True
        accepted, message = self.validator(key, value)
        if not accepted and message:
            self.validation_notice(message)
        return accepted

    def verify_config(self, current, default_config):
        merged = deepcopy(dict(default_config))
        for key, value in current.items():
            # Keep keys added by other versions so editing one option cannot erase them.
            if key not in default_config:
                merged[key] = deepcopy(value)
                continue
            sample = default_config[key]
            if isinstance(value, type(sample)) and self.validate(key, value):
                merged[key] = deepcopy(value)
        with self._edit_lock:
            dict.clear(self)
            dict.update(self, merged)
        return merged != current

    def _commit(self, updated):
        original = dict(self)
        dict.clear(self)
        dict.update(self, updated)
        try:
            self.save_file()
        except BaseException:
            dict.clear(self)
            dict.update(self, original)
            raise

    def __setitem__(self, key, value):
        self.update({key: value})

    def __delitem__(self, key):
        with self._edit_lock:
            updated = dict(self)
            del updated[key]
            self._commit(updated)

    def update(self, *args, **kwargs):
        changes = dict(*args, **kwargs)
        with self._edit_lock:
            updated = dict(self)
            for key, value in changes.items():
                if (key not in updated or updated[key] != value) and self.validate(key, value):
                    updated[key] = deepcopy(value)
            if updated != self:
                self._commit(updated)

    def __ior__(self, other):
        self.update(other)
        return self

    def setdefault(self, key, default=None):
        with self._edit_lock:
            if key not in self:
                self[key] = default
            return self.get(key)

    def clear(self):
        with self._edit_lock:
            if self:
                self._commit({})

    def reset_to_default(self):
        with self._edit_lock:
            self._commit(deepcopy(self.default))

    def pop(self, key, *default):
        with self._edit_lock:
            updated = dict(self)
            result = updated.pop(key, *default)
            if key in self:
                self._commit(updated)
            return result

    def popitem(self):
        with self._edit_lock:
            updated = dict(self)
            result = updated.popitem()
            self._commit(updated)
            return result


class GlobalConfig:
    """Registry shared by the tasks in one engine session."""

    def __init__(self, config_options=None):
        self.configs = {}
        self.config_options = {}
        self.lock = RLock()
        self.folder = Config.config_folder
        for option in config_options or ():
            self.get_config(option)

    def get_config(self, option):
        with self.lock:
            if isinstance(option, str):
                if option in self.configs:
                    return self.configs[option]
                for values in self.configs.values():
                    if option in values:
                        return values
                raise RuntimeError(f"找不到全局配置 {option}")
            if option.name not in self.configs:
                values = Config(option.name, option.default_config, self.folder, option.validator)
                self.register_config(option, values)
            return self.configs[option.name]

    def register_config(self, option, config):
        with self.lock:
            if option.name not in self.configs:
                self.configs[option.name] = config
                self.config_options[option.name] = option
            return self.configs[option.name]

    def get_config_desc(self, key):
        with self.lock:
            return next((option.config_description[key] for option in self.config_options.values()
                         if key in option.config_description), None)

    def get_all_visible_configs(self):
        with self.lock:
            return [(name, self.configs[name], self.config_options[name]) for name in sorted(self.configs)
                    if not name.startswith("_")]
