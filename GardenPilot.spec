# -*- mode: python ; coding: utf-8 -*-

import os
import sys

from PyInstaller.utils.hooks import collect_all

engine_dir = os.path.join(SPECPATH, "garden_pilot", "ww", "engine")
runtime_dir = os.path.join(SPECPATH, "garden_pilot", "runtime")
for build_path in (engine_dir, runtime_dir):
    if build_path not in sys.path:
        sys.path.insert(0, build_path)

vendor_dir = os.path.join(SPECPATH, "garden_pilot", "nte", "combat_vendor")
if os.path.isdir(vendor_dir) and vendor_dir not in sys.path:
    sys.path.insert(0, vendor_dir)

datas = [("assets", "assets")]
binaries = []
hiddenimports = ["config"]
hiddenimports += [
    "garden_pilot.dna.tasks",
    "garden_pilot.dna.engine_main",
    "garden_pilot.dna.engine_config",
    "garden_pilot.dna.runtime",
    "garden_pilot.dna.engine.mijin",
    "garden_pilot.dna.engine.config_tasks",
    "garden_pilot.dna.engine.daily",
    "garden_pilot.dna.engine.hedge",
    "garden_pilot.dna.engine.defence",
    "garden_pilot.dna.engine.dungeon_flow",
]

nte_root = os.path.join(SPECPATH, "garden_pilot", "nte")
for folder in ("app_home", "combat_assets"):
    source = os.path.join(nte_root, folder)
    if os.path.isdir(source):
        datas.append((source, os.path.join("garden_pilot", "nte", folder)))

if os.path.isdir(vendor_dir):
    datas.append((vendor_dir, os.path.join("garden_pilot", "nte", "combat_vendor")))
    vendor_datas, vendor_binaries, vendor_hidden = collect_all("nte_combat")
    datas += vendor_datas
    binaries += vendor_binaries
    hiddenimports += vendor_hidden

dna_root = os.path.join(SPECPATH, "garden_pilot", "dna")
if os.path.isdir(dna_root):
    datas.append((os.path.join(dna_root, "assets"), os.path.join("garden_pilot", "dna", "assets")))

for package in ("gpcore", "src", "pyappify"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for folder in ("assets", "configs", "icons", "i18n"):
    source = os.path.join(engine_dir, folder)
    if os.path.isdir(source):
        datas.append((source, os.path.join("garden_pilot", "ww", "engine", folder)))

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
    pathex=[engine_dir, runtime_dir, vendor_dir],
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
