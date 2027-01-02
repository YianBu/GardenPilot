"""Task keys at the boundaries of saved plans, reports and old commands."""

TASK_KEY_SCHEMA = 2

_RENAMED = {"daily": "ww_daily", "nte_routine": "nte_daily", "nte_daily": "nte_claim_daily"}
_PREVIOUS = {current: previous for previous, current in _RENAMED.items()}


def migrate_task_key(key: str) -> str:
    entry, separator, step = key.partition(":")
    return _RENAMED.get(entry, entry) + separator + step


def command_task_key(key: str) -> str:
    """Keep the unambiguous aliases in old shortcuts."""
    return _RENAMED.get(key, key) if key != "nte_daily" else key


def marker_task_key(key: str) -> str:
    """Keep the filenames of existing completion and stop markers."""
    return _PREVIOUS.get(key, key)
