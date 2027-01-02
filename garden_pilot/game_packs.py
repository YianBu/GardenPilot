"""Installation and import boundary for the optional game packages."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import stat
import sys
import tempfile
import zipfile
from importlib.abc import MetaPathFinder
from importlib.machinery import PathFinder
from pathlib import Path
from uuid import uuid4

from .paths import APP_DIR, TEMPLATE_DIR
from .version import VERSION, version_tag, version_tuple

PACK_ROOT = APP_DIR / "game_packs"
PACK_SCHEMA = 1
PACK_CODES = {"wuthering": "ww", "nte": "nte", "dna": "dna", "ap": "ap", "sp": "sp"}
_GAME_KEYS = {code: game for game, code in PACK_CODES.items()}
_REQUIRED = {
    "ww": ("engine/src/__init__.py", "engine/config.py"),
    "nte": ("combat_vendor/nte_combat/__init__.py", "app_home/assets/coco_annotations.json"),
    "dna": ("engine_main.py", "assets/coco_annotations.json"),
    "ap": ("engine/__init__.py", "assets/char_portraits/index.json"),
    "sp": ("engine/__init__.py", "assets/features.json"),
}
_DEVICE_NAME = re.compile(r"(?i)(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\.|$)")


class PackError(ValueError):
    pass


def managed() -> bool:
    """Release builds use optional packs. The source checkout keeps its development tree."""
    return bool(getattr(sys, "frozen", False) or os.environ.get("GARDENPILOT_GAME_PACKS_ONLY") == "1")


def _folder(game: str) -> Path:
    return Path(PACK_ROOT) / PACK_CODES[game]


def _linked(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _manifest(folder: Path, game: str, *, compatible=True) -> dict:
    code = PACK_CODES[game]
    manifest_path = folder / "manifest.json"
    package = folder / "garden_pilot" / code
    if any(_linked(path) for path in (folder, manifest_path, package.parent, package)):
        raise PackError("游戏包目录无效。")
    if manifest_path.stat().st_size > 16384:
        raise PackError("游戏包清单过大。")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] != PACK_SCHEMA:
        raise PackError("游戏包格式不受支持。")
    if data.get("game") != game or data.get("platform") != "win64":
        raise PackError("游戏包与所选游戏或平台不匹配。")
    version_tuple(data.get("package_version"))
    if compatible and data.get("host_version") != VERSION:
        raise PackError("游戏包与当前 GardenPilot 版本不兼容。")
    if not all((package / path).is_file() for path in ("__init__.py", *_REQUIRED[code])):
        raise PackError("游戏包缺少运行文件。")
    if code in ("ww", "nte") and not (folder / "templates").is_dir():
        raise PackError("游戏包缺少识别模板。")
    return data


def state(game: str) -> str:
    if not managed():
        return "bundled"
    folder = _folder(game)
    try:
        if not folder.exists() and not _linked(folder):
            return "absent"
        _manifest(folder, game)
    except (OSError, ValueError, TypeError, RecursionError):
        return "invalid"
    return "installed"


def availability_error(game: str) -> str:
    from .games import get_game

    status = state(game)
    if status == "absent":
        return f"{get_game(game).name}未安装游戏包"
    if status == "invalid":
        return f"{get_game(game).name}的游戏包不完整或与当前版本不兼容"
    return ""


def require_available(game: str) -> None:
    if message := availability_error(game):
        raise PackError(message + "。")


def template_folder(game: str, fallback: Path = TEMPLATE_DIR) -> Path:
    if managed():
        return _folder(game) / "templates"
    return Path(fallback) if game == "wuthering" else Path(fallback) / game


class _PackFinder(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        parent, _, code = fullname.rpartition(".")
        if parent != "garden_pilot" or code not in _GAME_KEYS or not managed():
            return None
        game = _GAME_KEYS[code]
        if state(game) == "installed":
            spec = PathFinder.find_spec(fullname, [str(_folder(game) / "garden_pilot")])
            if spec is not None:
                return spec
        raise ModuleNotFoundError(availability_error(game) or f"游戏包无法加载：{code}", name=fullname)


def enable_imports() -> None:
    if managed():
        sys.meta_path.insert(0, _PackFinder())


def asset_name(game: str, tag: str | None = None) -> str:
    return f"GardenPilot-{PACK_CODES[game]}-{tag or version_tag()}-win64.zip"


def runner_revision() -> str:
    """A runner from before a package change must reload its imports."""
    if not managed():
        return ""
    parts = []
    for game in PACK_CODES:
        try:
            data = _manifest(_folder(game), game)
            parts.append((game, data.get("installation"), data["package_version"]))
        except (OSError, ValueError, TypeError, RecursionError):
            continue
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()[:12]


def _validate_archive(archive: Path, code: str) -> None:
    from .updates import _safe_member_parts

    files = set()
    dirs = set()
    with zipfile.ZipFile(archive) as bundle:
        for item in bundle.infolist():
            parts = _safe_member_parts(item.filename)
            if not parts or parts[0] != code or any(_DEVICE_NAME.match(part) or any(
                ord(character) < 32 or character in '<>"|?*' for character in part
            ) for part in parts):
                raise PackError("游戏包包含无效路径。")
            nested = parts[1:]
            directory = item.is_dir()
            allowed = (
                (not nested and directory)
                or nested in (["manifest.json"], ["LICENSE"], ["THIRD_PARTY_LICENSE.txt"])
                or (nested == ["garden_pilot"] and directory)
                or nested[:2] == ["garden_pilot", code]
                or (code in ("ww", "nte") and nested[:1] == ["templates"])
            )
            if not allowed or stat.S_ISLNK(item.external_attr >> 16):
                raise PackError("游戏包包含不属于本游戏的文件。")
            key = tuple(part.casefold() for part in parts)
            parents = {key[:index] for index in range(1, len(key))}
            if key in files or parents & files or (not directory and key in dirs):
                raise PackError("游戏包包含冲突的文件路径。")
            dirs.update(parents)
            (dirs if directory else files).add(key)


def _prepare_root() -> Path:
    root = Path(PACK_ROOT)
    paths = (root, *root.absolute().parents)
    if any(_linked(path) for path in paths):
        raise PackError("游戏包安装目录无效。")
    root.mkdir(parents=True, exist_ok=True)
    if any(_linked(path) for path in paths):
        raise PackError("游戏包安装目录无效。")
    return root


def install(game: str, archive: Path | str) -> None:
    from .updates import UpdateError, extract_archive

    root = _prepare_root()
    target = _folder(game)
    archive = Path(archive)
    try:
        _validate_archive(archive, target.name)
        with tempfile.TemporaryDirectory(prefix=".install-", dir=root) as work:
            stage = extract_archive(archive, work)
            data = _manifest(stage, game)
            data["installation"] = uuid4().hex
            (stage / "manifest.json").write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
            previous = root / f".previous-{target.name}-{uuid4().hex}"
            if _linked(target) or (target.exists() and not target.is_dir()):
                raise PackError("已安装的游戏包目录无效。")
            if target.exists():
                target.rename(previous)
            try:
                stage.rename(target)
            except OSError:
                if previous.exists():
                    try:
                        previous.rename(target)
                    except OSError as exc:
                        raise PackError(f"恢复旧游戏包失败，备份位于 {previous.name}。") from exc
                raise
            if previous.exists():
                try:
                    with tempfile.TemporaryDirectory(prefix=".remove-", dir=root, ignore_cleanup_errors=True) as retired:
                        previous.rename(Path(retired) / target.name)
                except OSError:
                    # An older process can still hold a file. The active package has already committed.
                    pass
    except (UpdateError, zipfile.BadZipFile, OSError, ValueError, TypeError) as exc:
        if isinstance(exc, PackError):
            raise
        raise PackError(f"无法安装游戏包：{exc}") from exc
    importlib.invalidate_caches()


def uninstall(game: str) -> None:
    root = _prepare_root()
    target = _folder(game)
    if _linked(target) or (target.exists() and not target.is_dir()):
        raise PackError("已安装的游戏包目录无效。")
    if target.is_dir():
        with tempfile.TemporaryDirectory(prefix=".remove-", dir=root, ignore_cleanup_errors=True) as work:
            target.rename(Path(work) / target.name)
    importlib.invalidate_caches()


def install_release(game: str, progress=None) -> None:
    from . import updates

    tag = version_tag()
    opener = updates.download_opener()
    release = updates.fetch_latest_release(
        url=updates.LATEST_API.removesuffix("latest") + f"tags/{tag}",
        opener=opener,
    )
    expected = asset_name(game, tag)
    asset = next((item for item in release["assets"] if item["name"] == expected), None)
    if release["tag"] != tag or asset is None:
        raise PackError("此版本尚未发布这个游戏包，可从本地文件安装。")
    if not asset["sha256"] or not asset["size"]:
        raise PackError("发布附件缺少大小或校验值。")
    with tempfile.TemporaryDirectory(prefix=".download-", dir=_prepare_root()) as work:
        archive = updates.download_file(
            asset["url"], Path(work) / expected, progress=progress, opener=opener,
            expected_size=asset["size"], expected_sha256=asset["sha256"],
        )
        install(game, archive)
