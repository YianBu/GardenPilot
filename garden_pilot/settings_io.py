"""运行配置只接受明确值，界面可展示缺省值但不能覆盖损坏的原件。"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from uuid import uuid4


class SettingsError(ValueError):
    pass


def _valid(value, default):
    if isinstance(default, float):
        return type(value) in (float, int) and math.isfinite(value)
    if type(value) is not type(default):
        return False
    if isinstance(default, list):
        return all(isinstance(item, str) for item in value)
    if isinstance(default, dict):
        if default and all(type(item) is int for item in default.values()):
            return all(type(item) is int for item in value.values())
        return all(isinstance(item, str) for item in value.values())
    return True


def read_object(path: Path, *, strict=True, defaults=None):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("根节点应为对象")
        if strict and defaults is not None:
            if not raw.keys() & defaults.keys():
                raise ValueError("缺少可识别的配置项")
            for key in raw.keys() & defaults.keys():
                if not _valid(raw[key], defaults[key]):
                    raise ValueError(f"字段 {key} 类型错误")
        return raw
    except FileNotFoundError:
        return None
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        if strict:
            raise SettingsError(f"{path.name} 无法使用，已保留原文件，请检查或恢复备份。{exc}") from exc
        return {}


def save_object(path: Path, data, *, defaults=None, indent=2):
    read_object(path, defaults=defaults)
    atomic_json(path, data, indent=indent)


def atomic_json(path: Path, data, *, indent=2):
    text = json.dumps(data, ensure_ascii=False, indent=indent, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
