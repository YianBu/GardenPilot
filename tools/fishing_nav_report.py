"""Summarize fishing navigation traces into reusable route profiles."""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TRACE_DIR = ROOT / "logs" / "fishing_nav"
SUMMARY_PATH = TRACE_DIR / "summary.json"


def _read_run(path: Path) -> dict:
    events = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return {}
    if not events:
        return {}
    end = next((item for item in reversed(events) if item.get("type") == "end"), {})
    start = next((item for item in events if item.get("type") == "start"), {})
    initial = next(
        (item for item in events if item.get("type") == "initial_icon"), {}
    )
    success = bool(end.get("success")) or any(
        item.get("type") == "arrive_result" and item.get("success")
        for item in events
    )
    width = max(1, int(start.get("screen_w") or 1))
    height = max(1, int(start.get("screen_h") or 1))
    if initial:
        icon_cx = float(initial.get("x", 0)) + float(initial.get("width", 0)) / 2
        icon_cy = float(initial.get("y", 0)) + float(initial.get("height", 0)) / 2
        start_key = f"{round(icon_cx / width, 1):.1f}:{round(icon_cy / height, 1):.1f}"
    else:
        start_key = "unknown"
    return {
        "path": str(path),
        "success": success,
        "events": events,
        "start_key": start_key,
        "duration": float(end.get("t") or 0.0),
        "last_dx": float(end.get("last_dx") or 0.0),
    }


def _median(values, default=0.0):
    values = [float(value) for value in values if value is not None]
    return statistics.median(values) if values else default


def _profile(runs: list[dict]) -> dict:
    bucket_ticks: dict[int, list[float]] = {}
    bucket_turns: dict[int, list[float]] = {}
    turn_total, walk_total, avoid_total = [], [], []
    walking_since = None
    for run in runs:
        turns = 0.0
        walk = 0.0
        avoids = 0
        for event in run["events"]:
            kind = event.get("type")
            t = float(event.get("t") or 0.0)
            bucket = int(t * 2)
            if kind == "tick" and "dx" in event:
                bucket_ticks.setdefault(bucket, []).append(float(event["dx"]))
            elif kind == "turn" and "step" in event:
                step = float(event["step"])
                bucket_turns.setdefault(bucket, []).append(step)
                turns += abs(step)
            elif kind == "move_start":
                walking_since = t
            elif kind == "move_stop" and walking_since is not None:
                walk += max(0.0, t - walking_since)
                walking_since = None
            elif kind == "avoid":
                avoids += 1
        if walking_since is not None:
            walk += max(0.0, float(run["duration"]) - walking_since)
        turn_total.append(turns)
        walk_total.append(walk)
        avoid_total.append(avoids)
    timeline = []
    for bucket in sorted(set(bucket_ticks) | set(bucket_turns)):
        timeline.append(
            {
                "t": round(bucket / 2, 1),
                "dx": round(_median(bucket_ticks.get(bucket, [])), 1),
                "turn": round(_median(bucket_turns.get(bucket, [])), 1),
            }
        )
    return {
        "runs": len(runs),
        "median_duration": round(_median([run["duration"] for run in runs]), 1),
        "median_last_dx": round(_median([run["last_dx"] for run in runs]), 1),
        "median_turn_total": round(_median(turn_total), 1),
        "median_walk_seconds": round(_median(walk_total), 2),
        "median_avoid_count": round(_median(avoid_total), 1),
        "timeline": timeline,
    }


def main() -> int:
    traces = sorted(TRACE_DIR.glob("*.jsonl")) if TRACE_DIR.is_dir() else []
    runs = [item for item in (_read_run(path) for path in traces) if item]
    successful = [item for item in runs if item.get("success")]
    groups: dict[str, list[dict]] = {}
    for run in successful:
        groups.setdefault(run["start_key"], []).append(run)
    summary = {
        "total_runs": len(runs),
        "successful_runs": len(successful),
        "groups": {
            key: _profile(items)
            for key, items in sorted(
                groups.items(), key=lambda pair: len(pair[1]), reverse=True
            )
        },
    }
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    SUMMARY_PATH.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"traces={len(runs)} successful={len(successful)} groups={len(groups)}")
    for key, profile in summary["groups"].items():
        print(
            f"{key}: runs={profile['runs']} "
            f"duration={profile['median_duration']}s "
            f"turn={profile['median_turn_total']}px "
            f"walk={profile['median_walk_seconds']}s "
            f"avoid={profile['median_avoid_count']}"
        )
    print(f"summary={SUMMARY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
