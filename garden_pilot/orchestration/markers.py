"""按计划启动时的逻辑日读写防重标记，兼容已有文件名。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..plans import OneOffPlan
from .plan import select_plan


def _token(keys) -> str:
    if isinstance(keys, (list, tuple, set)):
        return "_".join(str(key) for key in keys if key)
    return str(keys or "")


@dataclass(frozen=True)
class PlanMarkers:
    root: Path
    moment: datetime
    reset_hour: int
    one_offs: tuple[OneOffPlan, ...] = ()

    def path(self, keys) -> Path:
        token = "".join(c if c.isalnum() or c in "_-" else "_" for c in _token(keys))[:140]
        day = self.moment - timedelta(hours=max(0, min(23, int(self.reset_hour))))
        return self.root / f"plan_{day:%Y%m%d}_{token}.done"

    def recent(self, keys, seconds: float) -> bool:
        path = self.path(keys)
        for candidate in (path, path.with_suffix(".stopped")):
            try:
                if candidate.is_file() and self.moment.timestamp() - candidate.stat().st_mtime <= seconds:
                    return True
            except OSError:
                continue
        return False

    def skip_reason(self, item) -> str:
        checks = [(item.id, "计划 ID")]
        if not isinstance(item, OneOffPlan):
            keys = select_plan(item, self.moment.date().isoformat(), self.one_offs).keys
            if keys:
                checks.append((keys, "相同任务组合"))
        for key, source in checks:
            path = self.path(key)
            if path.is_file():
                return source + "已有完成标记"
            if path.with_suffix(".stopped").is_file():
                return source + "已手动停止"
        return ""

    def mark(self, keys, marker, *, stopped: bool, on_error):
        for token in dict.fromkeys((marker, _token(keys))):
            if not token:
                continue
            try:
                path = self.path(token)
                if stopped:
                    path = path.with_suffix(".stopped")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
            except OSError as exc:
                on_error(f"写入计划防重标记失败：{type(exc).__name__}")

    def prune(self):
        cutoff = self.moment.timestamp() - 8 * 86400
        for pattern in ("plan_*.done", "plan_*.stopped"):
            for path in self.root.glob(pattern):
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                except OSError:
                    continue
