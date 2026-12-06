# -*- mode: python ; coding: utf-8 -*-

import os
import sys

from PyInstaller.utils.hooks import collect_all

engine_dir = os.path.join(SPECPATH, "garden_pilot", "engine")
if engine_dir not in sys.path:
    sys.path.insert(0, engine_dir)

vendor_dir = os.path.join(SPECPATH, "garden_pilot", "nte", "combat_vendor")
if os.path.isdir(vendor_dir) and vendor_dir not in sys.path:
    sys.path.insert(0, vendor_dir)

datas = [("assets", "assets")]
binaries = []
hiddenimports = ["config"]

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

for package in ("gpcore", "src", "pyappify"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for folder in ("assets", "configs", "icons", "i18n"):
    source = os.path.join(engine_dir, folder)
    if os.path.isdir(source):
        datas.append((source, os.path.join("garden_pilot", "engine", folder)))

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
    pathex=[engine_dir, vendor_dir],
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
