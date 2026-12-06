"""Local run reports with screenshots, stuck detection and an HTML summary."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

from .capture import create_capture
from .games import get_game
from .paths import LOG_DIR
from .window import find_game_window


REPORT_ROOT = LOG_DIR / "reports"
HISTORY_PATH = REPORT_ROOT / "history.json"
REPORT_DAYS = 7
CAPTURE_INTERVAL = 15.0
STUCK_SECONDS = 300.0
MAX_FRAMES = 160
MAX_LOG_LINES = 3000

_OUTCOME_LABELS = {
    "success": "成功",
    "failed": "失败",
    "stopped": "已停止",
}

_ERROR_RE = re.compile(
    r"\b(?:ERROR|CRITICAL|FATAL)\b|\[(?:ERR|FTL)\]|Traceback \(most recent call last\)|"
    r"(?:\w+Error|\w+Exception):|错误[：:]|失败[：:]",
    re.IGNORECASE,
)
_WARN_RE = re.compile(r"\bWARNING\b|\[(?:WRN|WARN)\]|警告[：:]", re.IGNORECASE)


def _now_text(value: datetime | None = None) -> str:
    return (value or datetime.now()).isoformat(timespec="seconds")


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _safe_slug(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label)).strip("-")
    return slug[:40] or "run"


def load_history() -> list[dict]:
    try:
        raw = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = raw.get("reports") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict)]


def save_history(entries: list[dict]) -> None:
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_PATH.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"reports": entries}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(HISTORY_PATH)


def prune_reports(days: int = REPORT_DAYS) -> list[dict]:
    cutoff = datetime.now() - timedelta(days=days)
    entries = load_history()
    kept: list[dict] = []
    referenced: set[Path] = set()
    for entry in entries:
        started = _parse_time(entry.get("started_at", ""))
        report_path = Path(str(entry.get("report_path") or ""))
        if started is None or started < cutoff or not report_path.is_file():
            continue
        kept.append(entry)
        referenced.add(report_path.resolve().parent)
    if REPORT_ROOT.is_dir():
        for folder in REPORT_ROOT.iterdir():
            if not folder.is_dir():
                continue
            if folder.resolve() in referenced:
                continue
            try:
                if datetime.fromtimestamp(folder.stat().st_mtime) >= cutoff:
                    continue
            except OSError:
                continue
            try:
                shutil.rmtree(folder, ignore_errors=True)
            except OSError:
                pass
    if kept != entries:
        save_history(kept)
    return kept


def latest_task_result(task_key: str, day: str | None = None) -> dict | None:
    day = day or datetime.now().date().isoformat()
    for entry in reversed(load_history()):
        if str(entry.get("started_at", "")).startswith(day) and task_key in (
            entry.get("task_keys") or []
        ):
            return entry
    return None


def latest_plan_result(task_keys) -> dict | None:
    """Return the newest run today that belongs to any key of a plan."""
    best: dict | None = None
    for key in task_keys or []:
        entry = latest_task_result(str(key))
        if entry is None:
            continue
        if best is None or str(entry.get("started_at", "")) > str(
            best.get("started_at", "")
        ):
            best = entry
    return best


def open_report(path: str | Path) -> None:
    os.startfile(str(path))  # type: ignore[attr-defined]


def open_report_folder() -> None:
    REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    os.startfile(str(REPORT_ROOT))  # type: ignore[attr-defined]


class RunReportRecorder:
    """Collects a run's output and a sparse screenshot timeline."""

    def __init__(
        self,
        label: str,
        task_keys: list[str] | tuple[str, ...] | None = None,
        game_keys: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.label = str(label or "任务")
        self.task_keys = list(task_keys or [])
        self.game_keys = list(game_keys or [])
        self.started = datetime.now()
        self.report_id = self.started.strftime("%Y%m%d-%H%M%S")
        folder = f"{self.report_id}-{_safe_slug(self.label)}"
        self.folder = REPORT_ROOT / folder
        self.frames_dir = self.folder / "frames"
        self.log_path = self.folder / "run.log"
        self.report_path = self.folder / "report.html"

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._finished = False
        self._latest_frame: np.ndarray | None = None
        self._latest_frame_at = 0.0
        self._capture = None
        self._capture_window = None
        self._capture_game = ""
        self._capture_black = 0
        self._last_capture_at = 0.0
        self._last_saved_at = 0.0
        self._last_hash: bytes | None = None
        self._last_change_at = time.time()
        self._last_log_at = time.time()
        self._last_log_issue_at = time.time()
        self._last_stuck_issue_at = 0.0
        self._frames: list[dict] = []
        self._issues: list[dict] = []
        self._issue_keys: set[tuple[str, str]] = set()
        self._log_lines: list[str] = []
        self.outcome = "stopped"
        self.error = ""

    @property
    def issue_count(self) -> int:
        with self._lock:
            return len(self._issues)

    @property
    def frame_count(self) -> int:
        with self._lock:
            return len(self._frames)

    @property
    def duration_seconds(self) -> int:
        return max(0, int((datetime.now() - self.started).total_seconds()))

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.log_path.write_text("", encoding="utf-8")
        except OSError:
            pass
        self._thread = threading.Thread(
            target=self._loop,
            name=f"garden-report-{self.report_id}",
            daemon=True,
        )
        self._thread.start()

    def finish(self, outcome: str, error: str = "") -> Path | None:
        with self._lock:
            if self._finished:
                return self.report_path if self.report_path.is_file() else None
            self._finished = True
            self.outcome = outcome if outcome in _OUTCOME_LABELS else "stopped"
            self.error = str(error or "")
            latest = None if self._latest_frame is None else self._latest_frame.copy()
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=4.0)
        self._close_capture()
        if latest is not None and not self._frames:
            self._save_frame(latest, time.time(), changed=True)
        try:
            self._write_report()
            self._append_history()
            prune_reports()
        except OSError:
            return None
        return self.report_path

    # ---------------------------------------------------------------------- input
    def log(self, message: str) -> None:
        text = str(message).strip()
        if not text:
            return
        line = time.strftime("%H:%M:%S ") + text
        with self._lock:
            self._log_lines.append(line)
            if len(self._log_lines) > MAX_LOG_LINES:
                del self._log_lines[: len(self._log_lines) - MAX_LOG_LINES]
            self._last_log_at = time.time()
            try:
                with self.log_path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass
        if _ERROR_RE.search(text):
            self.add_issue("错误", text)
        elif _WARN_RE.search(text):
            self.add_issue("警告", text)

    def frame(self, frame) -> None:
        if frame is None:
            return
        try:
            image = np.array(frame, copy=True)
        except Exception:
            return
        if image.ndim != 3 or image.shape[2] < 3:
            return
        with self._lock:
            self._latest_frame = image
            self._latest_frame_at = time.time()

    def add_issue(self, kind: str, message: str) -> None:
        text = str(message).strip()
        if not text:
            return
        key = (kind, re.sub(r"\s+", " ", text)[:180])
        with self._lock:
            if key in self._issue_keys or len(self._issues) >= 60:
                return
            self._issue_keys.add(key)
            self._issues.append(
                {"at": time.strftime("%H:%M:%S"), "kind": kind, "message": text[:600]}
            )
            if self._frames:
                self._frames[-1]["flagged"] = True

    # --------------------------------------------------------------------- loop
    def _loop(self) -> None:
        while not self._stop.wait(0.5):
            now = time.time()
            frame = None
            if now - self._last_capture_at >= CAPTURE_INTERVAL:
                previous_capture_at = self._last_capture_at
                self._last_capture_at = now
                frame = self._grab_capture()
                if frame is None:
                    with self._lock:
                        if (
                            self._latest_frame is not None
                            and self._latest_frame_at > previous_capture_at
                        ):
                            frame = self._latest_frame.copy()
                if frame is not None:
                    self._evaluate_frame(frame, now)
            self._check_stagnation(now)

    def _grab_capture(self) -> np.ndarray | None:
        if self._capture is not None and self._capture_window is not None:
            if not self._capture_window.valid:
                self._close_capture()
        if self._capture is None:
            for game_key in self.game_keys or ["wuthering", "nte"]:
                try:
                    window = find_game_window(game_key)
                    if window is None:
                        continue
                    game = get_game(game_key)
                    capture, _backend = create_capture(
                        window, game.screen, prefer_wgc=False
                    )
                except Exception:
                    continue
                self._capture = capture
                self._capture_window = window
                self._capture_game = game_key
                break
        if self._capture is None:
            return None
        try:
            frame = self._capture.grab()
        except Exception:
            self._close_capture()
            return None
        if frame is None or getattr(self._capture, "last_black_frame", False):
            self._capture_black += 1
            if self._capture_black >= 3:
                self._close_capture()
            return None
        self._capture_black = 0
        return frame

    def _close_capture(self) -> None:
        if self._capture is not None:
            try:
                self._capture.close()
            except Exception:
                pass
        self._capture = None
        self._capture_window = None

    def _evaluate_frame(self, frame: np.ndarray, now: float) -> None:
        try:
            small = cv2.resize(frame, (80, 45), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            digest = bytes(gray.tobytes())
        except Exception:
            return
        changed = digest != self._last_hash
        if changed:
            self._last_hash = digest
            self._last_change_at = now
        elif now - self._last_change_at >= STUCK_SECONDS:
            if now - self._last_stuck_issue_at >= STUCK_SECONDS:
                self._last_stuck_issue_at = now
                self.add_issue(
                    "画面卡住",
                    f"画面已经 {int((now - self._last_change_at) // 60)} 分钟没有变化",
                )
            self._last_change_at = now
        if changed or now - self._last_saved_at >= 60.0:
            self._save_frame(frame, now, changed)

    def _save_frame(self, frame: np.ndarray, now: float, changed: bool) -> None:
        with self._lock:
            if len(self._frames) >= MAX_FRAMES:
                return
            index = len(self._frames) + 1
            name = f"frame_{index:03d}_{time.strftime('%H%M%S', time.localtime(now))}.jpg"
            target = self.frames_dir / name
            try:
                cv2.imwrite(str(target), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            except Exception:
                return
            self._frames.append(
                {
                    "name": name,
                    "at": time.strftime("%H:%M:%S", time.localtime(now)),
                    "changed": bool(changed),
                    "flagged": False,
                }
            )
            self._last_saved_at = now

    def _check_stagnation(self, now: float) -> None:
        with self._lock:
            last_log = self._last_log_at
            last_issue = self._last_log_issue_at
        if now - last_log < STUCK_SECONDS:
            return
        if now - last_issue < STUCK_SECONDS:
            return
        with self._lock:
            self._last_log_issue_at = now
        self.add_issue(
            "日志停滞",
            f"日志已经 {int((now - last_log) // 60)} 分钟没有新内容",
        )

    # ------------------------------------------------------------------- output
    def _write_report(self) -> None:
        outcome_label = _OUTCOME_LABELS.get(self.outcome, "已停止")
        started = self.started.strftime("%Y-%m-%d %H:%M:%S")
        ended = datetime.now()
        duration = max(0, int((ended - self.started).total_seconds()))
        duration_text = (
            f"{duration // 3600} 小时 {(duration % 3600) // 60} 分 {duration % 60} 秒"
            if duration >= 3600
            else f"{duration // 60} 分 {duration % 60} 秒"
        )
        tone = {"success": "good", "failed": "bad", "stopped": "warn"}.get(
            self.outcome, "warn"
        )
        issues_html = ""
        if self._issues:
            blocks = []
            for issue in self._issues:
                blocks.append(
                    '<article class="issue"><div class="issue-head">'
                    f'<span class="badge {tone}">{html.escape(issue["kind"])}</span>'
                    f'<span class="time">{html.escape(issue["at"])}</span></div>'
                    f'<p class="issue-msg">{html.escape(issue["message"])}</p></article>'
                )
            issues_html = "".join(blocks)
        else:
            issues_html = '<p class="muted">没有发现卡住或报错。</p>'

        frames_html = ""
        if self._frames:
            cells = []
            for frame in self._frames:
                flagged = " flagged" if frame.get("flagged") else ""
                change = "有变化" if frame.get("changed") else "无变化"
                cells.append(
                    f'<figure class="tick{flagged}">'
                    f'<figcaption>{html.escape(frame["at"])} · {change}</figcaption>'
                    f'<img loading="lazy" src="frames/{html.escape(frame["name"])}" '
                    f'alt="{html.escape(frame["at"])}"></figure>'
                )
            frames_html = f'<div class="timeline">{"".join(cells)}</div>'
        else:
            frames_html = '<p class="muted">本次运行没有捕获到可用画面。</p>'

        log_tail = self._log_lines[-220:]
        log_html = ""
        if log_tail:
            lines = []
            for line in log_tail:
                cls = "err" if _ERROR_RE.search(line) else "wrn" if _WARN_RE.search(line) else ""
                lines.append(
                    f'<span class="{cls}">{html.escape(line)}</span>'
                    if cls
                    else html.escape(line)
                )
            log_html = '<pre class="log">' + "\n".join(lines) + "</pre>"
        else:
            log_html = '<p class="muted">没有日志。</p>'

        error_html = (
            f'<p class="issue-msg"><strong>失败原因：</strong>{html.escape(self.error)}</p>'
            if self.error
            else ""
        )
        title = html.escape(self.label)
        tasks = "、".join(html.escape(str(key)) for key in self.task_keys) or "—"
        document = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} 运行报告</title>
<style>
:root{{--bg:#edf9f8;--card:#fff;--text:#173b3b;--muted:#628481;--line:#c9e6e3;
--good:#1f7a5c;--good-bg:#e0f6ee;--warn:#a86b1f;--warn-bg:#fdf1dd;
--bad:#b84a5a;--bad-bg:#fde9ec;--code:#f3fbfa;--accent:#3a97ad}}
@media (prefers-color-scheme:dark){{:root{{--bg:#10201f;--card:#17302e;--text:#e8f7f4;
--muted:#9bbdb9;--line:#2b4a47;--good:#6fd6b3;--good-bg:#173a2e;--warn:#e9c27a;
--warn-bg:#3a2f18;--bad:#ff9aa8;--bad-bg:#3c1d22;--code:#122321;--accent:#6fc6d5}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);
font:14px/1.65 "Segoe UI","Microsoft YaHei UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:24px 16px 48px}}
header,section{{background:var(--card);border:1px solid var(--line);border-radius:14px;
padding:20px;margin-bottom:16px;box-shadow:0 8px 24px rgba(38,102,101,.06)}}
h1{{margin:0 0 12px;font-size:24px}}h2{{margin:0 0 12px;font-size:18px}}
.eyebrow{{margin:0;color:var(--muted);font-size:12px}}
.verdict{{display:inline-block;padding:6px 12px;border-radius:999px;font-weight:700;
margin-bottom:12px}}.good{{color:var(--good);background:var(--good-bg)}}
.warn{{color:var(--warn);background:var(--warn-bg)}}.bad{{color:var(--bad);background:var(--bad-bg)}}
.meta{{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));
gap:8px 16px;margin:0}}.meta dt{{color:var(--muted);font-size:12px}}
.meta dd{{margin:0}}.muted{{color:var(--muted)}}
.issue{{border-top:1px solid var(--line);padding:14px 0}}.issue:first-of-type{{border-top:0;padding-top:0}}
.issue-head{{display:flex;gap:10px;align-items:center;flex-wrap:wrap}}
.badge{{padding:2px 8px;border-radius:999px;font-size:12px;font-weight:700}}
.time{{color:var(--muted);font-variant-numeric:tabular-nums}}
.issue-msg{{margin:6px 0 0;overflow-wrap:anywhere}}
.timeline{{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))}}
.tick{{margin:0;border:1px solid var(--line);border-radius:10px;padding:8px;background:var(--code)}}
.tick.flagged{{border-color:var(--warn);box-shadow:0 0 0 2px var(--warn-bg)}}
.tick figcaption{{font-size:12px;color:var(--muted);margin-bottom:6px;
font-variant-numeric:tabular-nums}}.tick img{{display:block;width:100%;height:auto;border-radius:6px}}
.log{{background:var(--code);border-radius:10px;padding:12px;margin:0;max-height:460px;
overflow:auto;font:12px/1.55 Consolas,"Cascadia Mono",monospace;white-space:pre-wrap;
overflow-wrap:anywhere}}.log .err{{color:var(--bad);font-weight:600}}
.log .wrn{{color:var(--warn)}}
</style></head><body><main>
<header><p class="eyebrow">GardenPilot 运行报告</p><h1>{title}</h1>
<div class="verdict {tone}">{outcome_label}</div>{error_html}
<dl class="meta"><div><dt>开始</dt><dd>{started}</dd></div>
<div><dt>时长</dt><dd>{duration_text}</dd></div>
<div><dt>任务</dt><dd>{tasks}</dd></div>
<div><dt>截图</dt><dd>保留 {len(self._frames)} 张</dd></div></dl></header>
<section><h2>问题</h2>{issues_html}</section>
<section><h2>画面时间线</h2><p class="muted">定时截取游戏窗口；画面变化时保存，平稳时段每分钟保留一张，问题时段标黄。</p>{frames_html}</section>
<section><h2>日志末尾</h2>{log_html}</section>
</main></body></html>
"""
        self.report_path.write_text(document, encoding="utf-8")

    def _append_history(self) -> None:
        entries = [entry for entry in load_history() if entry.get("id") != self.report_id]
        entries.append(
            {
                "id": self.report_id,
                "label": self.label,
                "task_keys": list(self.task_keys),
                "game_keys": list(self.game_keys),
                "started_at": _now_text(self.started),
                "ended_at": _now_text(),
                "outcome": self.outcome,
                "issues": list(self._issues),
                "frame_count": len(self._frames),
                "report_path": str(self.report_path),
                "log_path": str(self.log_path),
            }
        )
        entries.sort(key=lambda item: str(item.get("started_at", "")))
        save_history(entries)
