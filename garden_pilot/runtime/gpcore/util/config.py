"""Compatibility imports for settings owned by GardenPilot."""
from garden_pilot.runtime.engine.settings import Config, ConfigOption
from gpcore.core.events import communicate
from gpcore.util.logger import Logger

Config.validation_notice = staticmethod(communicate.config_validation.emit)
logger = Logger.get_logger("Config")
