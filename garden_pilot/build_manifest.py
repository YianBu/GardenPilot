"""PyInstaller 打包清单：汇总各游戏模块声明的资源目录、随附包与隐式导入。

只依赖模块注册表与标准库（不导入 PySide6 / 引擎），可同时被 ``GardenPilot.spec``
与离线自检调用；新增游戏时在模块里声明 ``bundle_dirs`` / ``bundle_hidden_imports`` /
``bundle_collect_packages`` / ``bundle_pathex`` 即可，不需要改 spec。
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .modules import REGISTRY
from .modules.base import BundleModule

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent


def module_bundle_entries(modules: Iterable[BundleModule] | None = None) -> tuple[
    list[tuple[str, str]], list[str], list[str], list[str]
]:
    """汇总全部游戏模块的打包声明。

    返回 ``(datas, hiddenimports, collect_packages, pathex)``：

    - ``datas``：``(源目录绝对路径, 包内目标目录)``，源目录不存在时跳过；
    - ``hiddenimports``：延迟导入或子进程入口需要、静态分析不到的模块名；
    - ``collect_packages``：需要用 ``collect_all`` 收集的随附包，调用前先把 pathex 加进 sys.path；
    - ``pathex``：随附包源码根目录的绝对路径。
    """
    datas: list[tuple[str, str]] = []
    hidden: list[str] = []
    collect: list[str] = []
    pathex: list[str] = []
    for module in REGISTRY.modules if modules is None else modules:
        for source, destination in module.bundle_dirs():
            path = PACKAGE_ROOT / source
            if path.is_dir():
                datas.append((str(path), destination))
        for name in module.bundle_hidden_imports():
            if name not in hidden:
                hidden.append(name)
        for name in module.bundle_collect_packages():
            if name not in collect:
                collect.append(name)
        for source in module.bundle_pathex():
            path = PACKAGE_ROOT / source
            if path.is_dir() and str(path) not in pathex:
                pathex.append(str(path))
    return datas, hidden, collect, pathex
