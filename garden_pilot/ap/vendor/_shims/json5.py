"""Minimal json5 shim backed by the standard library ``json`` module.

The vendored 蓝色星原 assets and configuration files are plain JSON; the real
``json5`` package is used automatically when it is installed because this
shim directory is appended to ``sys.path`` after site-packages.
"""

from __future__ import annotations

import json

load = json.load
loads = json.loads
dump = json.dump
dumps = json.dumps
JSONDecodeError = json.JSONDecodeError
