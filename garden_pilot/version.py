"""GardenPilot 版本号与递增规则。

版本号形如 ``major.minor.patch``。每次更新发布把最后一位加 ``0.0.1``，逢十进一：
``1.0.0`` → ``1.0.1`` … ``1.0.9`` → ``1.1.0`` … ``1.9.9`` → ``2.0.0``。
GitHub Release 的标签在版本号前加 ``v``，例如 ``v1.0.0``。

命令行：``python -m garden_pilot.version`` 打印当前版本，
``python -m garden_pilot.version next`` 查看下一版本，``bump`` 把下一版本写回本文件。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

APP_NAME = "GardenPilot"
VERSION = "1.0.0"

_PARTS = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SOURCE_LINE = re.compile(r'^VERSION\s*=\s*"[^"]*"\s*$', re.MULTILINE)


def version_tuple(text: str = VERSION) -> tuple[int, int, int]:
    """把 ``1.2.3`` / ``v1.2.3`` 解析为整数三元组；格式不对时抛出 ValueError。"""
    match = _PARTS.fullmatch(str(text or "").strip())
    if not match:
        raise ValueError(f"版本号格式应为 vX.Y.Z：{text!r}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def version_text(text: str = VERSION) -> str:
    major, minor, patch = version_tuple(text)
    return f"{major}.{minor}.{patch}"


def version_tag(text: str = VERSION) -> str:
    """GitHub Release 标签：``v1.0.0``。"""
    return "v" + version_text(text)


def bump_version(text: str = VERSION) -> str:
    """下一个版本：末位加 0.0.1，逢十进一（1.0.9 → 1.1.0，1.9.9 → 2.0.0）。"""
    major, minor, patch = version_tuple(text)
    patch += 1
    if patch >= 10:
        patch = 0
        minor += 1
    if minor >= 10:
        minor = 0
        major += 1
    return f"{major}.{minor}.{patch}"


def _write_version(path: Path, version: str) -> None:
    source = path.read_text(encoding="utf-8")
    replaced, count = _SOURCE_LINE.subn(f'VERSION = "{version}"', source, count=1)
    if count != 1:
        raise RuntimeError(f"无法在 {path.name} 中找到 VERSION 定义")
    path.write_text(replaced, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    action = args[0] if args else "current"
    if action == "current":
        print(VERSION)
        return 0
    if action == "next":
        print(bump_version(VERSION))
        return 0
    if action == "bump":
        next_version = bump_version(VERSION)
        _write_version(Path(__file__).resolve(), next_version)
        print(f"{VERSION} -> {next_version}")
        return 0
    print("用法：python -m garden_pilot.version [current|next|bump]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
