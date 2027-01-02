# -*- mode: python ; coding: utf-8 -*-

import os
import sys

from PyInstaller.utils.hooks import collect_all

if SPECPATH not in sys.path:
    sys.path.insert(0, SPECPATH)

engine_dir = os.path.join(SPECPATH, "garden_pilot", "ww", "engine")
runtime_dir = os.path.join(SPECPATH, "garden_pilot", "runtime")
for build_path in (engine_dir, runtime_dir):
    if build_path not in sys.path:
        sys.path.insert(0, build_path)

# 各游戏模块声明的资源目录、随附包与隐式导入（见 garden_pilot/build_manifest.py）。
from garden_pilot.build_manifest import module_bundle_entries
from garden_pilot.game_packs import PACK_CODES

_module_datas, module_hidden_imports, module_collect_packages, module_pathex = (
    module_bundle_entries()
)
for build_path in module_pathex:
    if build_path not in sys.path:
        sys.path.insert(0, build_path)

# 主许可证与统一许可说明随程序分发；第三方许可原文另由 assets 与各游戏 licenses/ 目录随附。
datas = [("LICENSE", "."), ("docs/licenses.md", "docs"), ("docs/screenshot.png", "docs"), ("assets/THIRD_PARTY_LICENSE.txt", "assets")]
datas += [
    (os.path.join("assets", name), "assets" if os.path.isfile(os.path.join("assets", name))
     else os.path.join("assets", name))
    for name in os.listdir("assets") if name not in ("templates", "THIRD_PARTY_LICENSE.txt")
]
datas += [("README.md", "."), ("GardenPilot.spec", ".")]
datas += [("garden_pilot/runtime/licenses", "garden_pilot/runtime/licenses")]
datas += [
    ("garden_pilot/ap/licenses", "garden_pilot/ap/licenses"),
    ("garden_pilot/sp/licenses", "garden_pilot/sp/licenses"),
]
binaries = []
hiddenimports = ["config"]
hiddenimports += module_hidden_imports
# Windows 子会话（子会话运行器入口、回环 RDP 控件与凭据存储）。
hiddenimports += [
    "comtypes",
    "comtypes.client",
    "win32cred",
    "win32crypt",
    "garden_pilot.child_session",
    "garden_pilot.child_session.runner",
    "garden_pilot.child_session.manager",
    "garden_pilot.child_session.executors",
    "garden_pilot.child_session.rdp",
    "garden_pilot.child_session.view",
    "garden_pilot.child_session.client",
    "garden_pilot.child_session.launcher",
    "garden_pilot.child_session.host",
    "garden_pilot.child_session.credentials",
    "garden_pilot.child_session.win_api",
    "garden_pilot.child_session.audio",
    "pycaw",
    "pycaw.api.audioclient",
    "pycaw.utils",
]

for package in module_collect_packages:
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for package in ("gpcore", "src", "pyappify"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for package in ("onnxocr", "openvino"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# Let Windows supply the VC/UCRT runtime: the ones bundled by some wheels are
# older than what Qt 6.12 expects and cause "DLL load failed" at startup.
blocked_prefixes = (
    "vcruntime140",
    "msvcp140",
    "api-ms-win-",
    "ucrtbase",
    "icuuc",
    "icudt",
    "icuin",
    "zlib1",
)

a = Analysis(
    ["garden_app.py"],
    pathex=[engine_dir, runtime_dir, *module_pathex],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

a.binaries = [item for item in a.binaries if not item[0].lower().startswith(blocked_prefixes)]

# Analyze all five adapters to collect their shared Python and native dependencies.
# The game code and resources themselves are loaded from optional release packs.
optional_modules = (*(f"garden_pilot.{code}" for code in PACK_CODES.values()),
                    "src", "config", "nte_combat")
optional_data = (*(f"garden_pilot/{code}/" for code in PACK_CODES.values()),
                 "src/", "nte_combat/", "assets/templates/")
a.pure = [item for item in a.pure if not any(
    item[0] == name or item[0].startswith(name + ".") for name in optional_modules
)]
a.datas = [
    item for item in a.datas
    if not item[0].replace("\\", "/").startswith(optional_data)
    or item[0].replace("\\", "/").startswith(("garden_pilot/ap/licenses/", "garden_pilot/sp/licenses/"))
]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GardenPilot",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    uac_admin=True,
    icon="assets/icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="GardenPilot",
)
