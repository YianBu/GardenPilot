"""以单调时钟计算阶段耗时，同时记录派发及各阶段首次开始的本地时间。"""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

PHASES = ("resource_wait", "launch", "execution", "close", "report_write")


class StepTiming:
    """每个执行步骤独占一个实例，从主线程移交给报告写入线程。"""

    def __init__(self, *, clock=time.monotonic):
        self.clock = clock
        self._phase = None
        self._started = None
        self._seconds = {}
        self.dispatched = None
        self.phase_starts = {}

    def enter(self, phase=None, *, since=None):
        if phase is not None and phase not in PHASES:
            raise ValueError(phase)
        now = self.clock()
        if self._phase is not None:
            elapsed = max(0.0, now - self._started)
            self._seconds[self._phase] = self._seconds.get(self._phase, 0) + elapsed
        self._phase = phase
        self._started = now if since is None else min(since, now)

        start = datetime.now() - timedelta(seconds=now - self._started)
        if self.dispatched is None:
            self.dispatched = start
        if phase:
            self.phase_starts.setdefault(phase, start.isoformat(timespec="milliseconds"))

    def report_fields(self):
        ms = self.milliseconds()
        return {
            "launch_started_at": self.phase_starts.get("launch"),
            "execution_started_at": self.phase_starts.get("execution"),
            "launch_seconds": ms.get("launch", 0) / 1000,
            "execution_seconds": ms.get("execution", 0) / 1000,
        }

    def milliseconds(self):
        return {name: round(seconds * 1000, 3) for name, seconds in self._seconds.items()}

    def save(self, folder: Path):
        path = folder / "timings.json"
        tmp = path.with_suffix(".json.tmp")
        payload = {"schema": 1, "phases_ms": self.milliseconds()}
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        tmp.replace(path)


class TaskTiming:
    """记录任务内按顺序发生的阶段，保留同名阶段的每次采样。"""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.samples = []
        self.phase = None

    def enter(self, phase=None):
        if phase == self.phase:
            return
        now = self.clock()
        if self.phase:
            self.samples.append({"phase": self.phase, "ms": round(max(0, now - self.start) * 1000, 3)})
        self.phase, self.start = phase, now


def _task_samples(rows):
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("key"), str):
            continue
        key = row["key"]
        seconds = row.get("seconds")
        if type(seconds) in (int, float) and 0 <= seconds <= 1e9:
            yield f"task:{key}", seconds * 1000
        phases = row.get("timings")
        if isinstance(phases, list):
            for part in phases:
                if isinstance(part, dict) and isinstance(part.get("phase"), str):
                    yield f"{key}:{part['phase']}", part.get("ms")
        yield from _task_samples(row.get("steps"))


def _executed(rows):
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, dict) or row.get("outcome") in ("already", "deferred", "unstarted"):
            continue
        if isinstance(row.get("key"), str):
            yield row["key"]
        yield from _executed(row.get("steps"))


def summarize(root: Path):
    """只比较相同任务序列、执行桌面、结果和报告类型。P95 取最近秩。"""
    from .report_store import current_report_task_keys

    samples = defaultdict(list)
    for path in root.glob("*/report.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict):
                continue
            doc = current_report_task_keys(doc)
            keys = doc["task_keys"]
            if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
                continue
            desktop = doc["run_location"]["desktop"]
            kind, outcome = doc["kind"], doc["outcome"]
            if not all(isinstance(v, str) for v in (desktop, kind, outcome)):
                continue
            build = str(doc["run_location"].get("host_build") or "")
            executed = tuple(_executed(doc.get("results")))
            values = list(_task_samples(doc.get("results")))
            try:
                timing = json.loads(path.with_name("timings.json").read_text(encoding="utf-8"))
                if isinstance(timing, dict) and timing.get("schema") == 1 and isinstance(timing.get("phases_ms"), dict):
                    values.extend((phase, timing["phases_ms"].get(phase)) for phase in PHASES)
            except (OSError, ValueError, RecursionError):
                pass
            for phase, value in values:
                if type(value) in (float, int) and 0 <= value <= 1e12 and math.isfinite(value):
                    samples[kind, tuple(keys), desktop, outcome, build, executed, phase].append(value)
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue
    rows = []
    for (kind, keys, desktop, outcome, build, executed, phase), values in sorted(samples.items()):
        values.sort()
        rows.append(dict(kind=kind, task_keys=list(keys), desktop=desktop, outcome=outcome,
                         build=build, executed=list(executed), phase=phase, samples=len(values), median_ms=round(median(values), 3),
                         p95_ms=values[math.ceil(len(values) * 0.95) - 1]))
    return rows


if __name__ == "__main__":
    import argparse
    from .report_store import REPORT_ROOT

    parser = argparse.ArgumentParser(description="按任务和桌面统计各阶段耗时（毫秒）")
    parser.add_argument("root", type=Path, nargs="?", default=REPORT_ROOT, help="报告根目录")
    print(json.dumps(summarize(parser.parse_args().root), ensure_ascii=False, indent=2))
