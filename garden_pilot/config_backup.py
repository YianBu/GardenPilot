"""Backup and restore GardenPilot's config directory."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

from .paths import CONFIG_DIR, LOG_DIR


def _target(name: str) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    return LOG_DIR / f"gardenpilot-{name}-{time.strftime('%Y%m%d-%H%M%S')}.zip"


def export_config() -> Path:
    target = _target("config-backup")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(CONFIG_DIR.rglob("*")):
            if not path.is_file():
                continue
            try:
                archive.write(path, str(Path("config") / path.relative_to(CONFIG_DIR)))
            except OSError:
                continue
        archive.writestr(
            "CONFIG-BACKUP.txt",
            "GardenPilot config backup\n"
            f"created: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"source: {CONFIG_DIR}\n",
        )
    return target


def restore_config(archive_path: str | Path) -> Path:
    source = Path(archive_path)
    if not source.is_file():
        raise OSError("找不到备份文件。")
    with zipfile.ZipFile(source, "r") as archive:
        members = []
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise OSError(f"备份包含不安全路径：{name}")
            if not name.startswith("config/") or info.is_dir():
                continue
            members.append((info, name))
        if not members:
            raise OSError("备份中没有找到 config 文件。")

    backup = export_config()
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source, "r") as archive:
        for info, name in members:
            target = CONFIG_DIR / Path(name).relative_to("config")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, target.open("wb") as dst:
                dst.write(src.read())
    return backup
