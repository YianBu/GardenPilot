"""Minimal json5 shim backed by the standard library ``json`` module.

Used only when the optional json5 package is unavailable.
"""

from __future__ import annotations

import json

load = json.load
loads = json.loads
dump = json.dump
dumps = json.dumps
JSONDecodeError = json.JSONDecodeError
