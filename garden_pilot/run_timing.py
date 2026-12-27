"""按执行步骤记录单调时钟耗时。仅写入阶段和毫秒数，分析时按报告属性分组。"""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict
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

    def enter(self, phase=None, *, since=None):
        if phase is not None and phase not in PHASES:
            raise ValueError(phase)
        now = self.clock()
        if self._phase is not None:
            elapsed = max(0.0, now - self._started)
            self._seconds[self._phase] = self._seconds.get(self._phase, 0) + elapsed
        self._phase = phase
        self._started = now if since is None else min(since, now)

    def milliseconds(self):
        return {name: round(seconds * 1000, 3) for name, seconds in self._seconds.items()}

    def save(self, folder: Path):
        path = folder / "timings.json"
        tmp = path.with_suffix(".json.tmp")
        payload = {"schema": 1, "phases_ms": self.milliseconds()}
        tmp.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        tmp.replace(path)


def summarize(root: Path):
    """只比较相同任务序列、执行桌面、结果和报告类型。P95 取最近秩。"""
    samples = defaultdict(list)
    for path in root.glob("*/timings.json"):
        try:
            timing = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(timing, dict) or timing.get("schema") != 1:
                continue
            phases = timing["phases_ms"]
            doc = json.loads(path.with_name("report.json").read_text(encoding="utf-8"))
            keys = doc["task_keys"]
            if not isinstance(keys, list) or not all(isinstance(key, str) for key in keys):
                continue
            desktop = doc["run_location"]["desktop"]
            kind, outcome = doc["kind"], doc["outcome"]
            if not isinstance(phases, dict) or not all(isinstance(v, str) for v in (desktop, kind, outcome)):
                continue
            for phase in PHASES:
                value = phases.get(phase)
                if type(value) in (float, int) and 0 <= value <= 1e12 and math.isfinite(value):
                    samples[kind, tuple(keys), desktop, outcome, phase].append(value)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    rows = []
    for (kind, keys, desktop, outcome, phase), values in sorted(samples.items()):
        values.sort()
        rows.append(dict(kind=kind, task_keys=list(keys), desktop=desktop, outcome=outcome,
                         phase=phase, samples=len(values), median_ms=round(median(values), 3),
                         p95_ms=values[math.ceil(len(values) * 0.95) - 1]))
    return rows


if __name__ == "__main__":
    import argparse
    from .report_store import REPORT_ROOT

    parser = argparse.ArgumentParser(description="按任务和桌面统计各阶段耗时（毫秒）")
    parser.add_argument("root", type=Path, nargs="?", default=REPORT_ROOT, help="报告根目录")
    print(json.dumps(summarize(parser.parse_args().root), ensure_ascii=False, indent=2))
