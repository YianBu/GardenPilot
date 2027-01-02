"""Build the optional Windows game-packs from the current Git source tree."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from garden_pilot.game_packs import PACK_CODES, PACK_SCHEMA, _REQUIRED, asset_name
from garden_pilot.version import VERSION


def _source_files(module: str, template: Path | None) -> list[Path]:
    scopes = [module, "assets/templates"] if template is not None else [module]
    raw = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *scopes],
        cwd=ROOT,
    )
    files = []
    for item in sorted(set(raw.decode("utf-8").split("\0")) - {""}):
        relative = Path(item)
        path = ROOT / relative
        if not relative.is_relative_to(module):
            if template is None or not relative.is_relative_to(template):
                continue
            if template.name == "templates" and relative.parent != template:
                continue
        if not path.is_file():
            continue
        if path.resolve() != path.absolute():
            raise ValueError(f"不能将链接或重定向路径打入游戏包：{relative}")
        if {"__pycache__", "logs", "cache", "local_notes"} & set(relative.parts):
            continue
        if relative.suffix.lower() in {".pyc", ".pyo"} or relative.name == "selftest.py":
            continue
        if relative.parts[:3] == ("garden_pilot", "nte", "app_home") and (
            len(relative.parts) > 3 and relative.parts[3] in {"configs", "custom_chars", "mid_lib"}
        ):
            continue
        files.append(relative)
    return files


def build_pack(game: str, output: Path) -> Path:
    code = PACK_CODES[game]
    module = f"garden_pilot/{code}"
    template = {
        "ww": Path("assets/templates"),
        "nte": Path("assets/templates/nte"),
    }.get(code)
    files = _source_files(module, template)
    required = {Path(module) / name for name in ("__init__.py", *_REQUIRED[code])}
    if missing := required.difference(files):
        raise ValueError(f"{code} 的运行文件缺失：{sorted(str(path) for path in missing)}")
    if template is not None and not any(path.is_relative_to(template) for path in files):
        raise ValueError(f"{code} 缺少模板。")
    output.mkdir(parents=True, exist_ok=True)
    path = output / asset_name(game)
    temporary = path.with_suffix(".zip.part")
    manifest = dict(schema=PACK_SCHEMA, game=game, platform="win64",
                    package_version=VERSION, host_version=VERSION)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as bundle:
            bundle.writestr(f"{code}/manifest.json", json.dumps(manifest, ensure_ascii=False) + "\n")
            bundle.write(ROOT / "LICENSE", f"{code}/LICENSE")
            bundle.write(ROOT / "assets" / "THIRD_PARTY_LICENSE.txt", f"{code}/THIRD_PARTY_LICENSE.txt")
            for source in files:
                destination = source
                if template is not None and source.is_relative_to(template):
                    destination = Path("templates") / source.relative_to(template)
                bundle.write(ROOT / source, f"{code}/{destination.as_posix()}")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 GardenPilot 可选游戏包。")
    parser.add_argument("--game", action="append", choices=tuple(PACK_CODES.values()))
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "game-packs")
    args = parser.parse_args()
    for game, code in PACK_CODES.items():
        if not args.game or code in args.game:
            print(build_pack(game, args.output))


if __name__ == "__main__":
    main()
