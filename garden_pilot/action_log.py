"""每日提交记录。点击前落盘，只有收到游戏回执后才解除同一动作的保护。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from uuid import uuid4

from . import weekly


class DailyActions:
    """每种操作由一个执行器串行写入。账号标识只用于隔离本地文件。"""

    def __init__(self, scope, owner=None):
        self.day = weekly.logical_date().isoformat()
        tag = hashlib.sha256(str(owner or "").encode()).hexdigest()[:16]
        self.path = weekly.LOG_DIR / "actions" / f"{scope}_{tag}.json"
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {"day": self.day, "entries": {}}
        if not isinstance(saved.get("entries"), dict) or not saved.get("day"):
            raise RuntimeError("操作记录异常，已停止提交，请核验")
        self.entries = saved["entries"] if saved["day"] == self.day else {}

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(f".{uuid4().hex}.tmp")
        data = {"day": self.day, "entries": self.entries}
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)

    def pending(self, key):
        row = self.entries.get(key)
        return row if row and "after" not in row else None

    def begin(self, items):
        if self.day != weekly.logical_date().isoformat():
            raise RuntimeError("已刷新，需重新读取当前页面")
        if any(self.pending(key) for key in items):
            raise RuntimeError("上次提交待核验，已阻止重复操作")
        stamp = datetime.now().isoformat(timespec="seconds")
        for key, before in items.items():
            self.entries[key] = {"before": before, "at": stamp}
        self._write()

    def finish(self, keys, evidence):
        for key in keys:
            self.entries[key]["after"] = evidence
        self._write()
