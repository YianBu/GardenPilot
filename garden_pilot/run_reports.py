"""Local run reports with screenshots, stuck detection and an HTML summary."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import threading
import time
import uuid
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
LOG_RETENTION_DAYS = 7
SCREENSHOT_RETENTION_DAYS = 7
SCREENSHOT_KEEP_MAX = 200
_ROTATED_LOG_RE = re.compile(r"^.+\.(\d{4}-\d{2}-\d{2})\.log$")
CAPTURE_INTERVAL = 15.0
STUCK_SECONDS = 300.0
MAX_FRAMES = 160
MAX_LOG_LINES = 3000

_HISTORY_LOCK = threading.RLock()

_OUTCOME_LABELS = {
    "success": "成功",
    "failed": "失败",
    "stopped": "已停止",
}

# Daily plans are the only ones that feed the daily completion report.  A
# plan may carry extra NTE keys, so membership is checked instead of equality.
DAILY_TASK_KEYS = frozenset({"daily", "nte_routine", "dna_daily"})
DAILY_GAME_ORDER = ("wuthering", "nte", "dna")
_DAILY_GAME_TITLES = {
    "wuthering": "鸣潮",
    "nte": "异环",
    "dna": "二重螺旋",
}

_ERROR_RE = re.compile(
    r"\b(?:ERROR|CRITICAL|FATAL)\b|\[(?:ERR|FTL)\]|Traceback \(most recent call last\)|"
    r"(?:\w+Error|\w+Exception):|错误[：:]|失败[：:]",
    re.IGNORECASE,
)
_WARN_RE = re.compile(r"\bWARNING\b|\[(?:WRN|WARN)\]|警告[：:]", re.IGNORECASE)


def _now_text(value: datetime | None = None) -> str:
    return (value or datetime.now()).isoformat(timespec="seconds")


def logical_day(reset_hour: int = 5, now: datetime | None = None) -> str:
    """Return the plan day, matching the daily reset used by the scheduler."""
    moment = now or datetime.now()
    try:
        reset_hour = max(0, min(23, int(reset_hour)))
    except (TypeError, ValueError):
        reset_hour = 5
    if moment.hour < reset_hour:
        moment -= timedelta(days=1)
    return moment.date().isoformat()


def _entry_logical_day(started_at, reset_hour: int = 5) -> str:
    moment = _parse_time(str(started_at or ""))
    if moment is None:
        return ""
    return logical_day(reset_hour, moment)


def _format_seconds(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds >= 3600:
        return f"{seconds // 3600} 小时 {(seconds % 3600) // 60} 分 {seconds % 60} 秒"
    if seconds >= 60:
        return f"{seconds // 60} 分 {seconds % 60} 秒"
    return f"{seconds} 秒"


def _parse_time(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _safe_slug(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label)).strip("-")
    return slug[:40] or "run"


# 历史文件按 (mtime_ns, size) 缓存，UI 热路径反复查询时不重复全量解析。
_HISTORY_CACHE: dict = {"key": None, "entries": []}


def load_history() -> list[dict]:
    with _HISTORY_LOCK:
        try:
            stat = HISTORY_PATH.stat()
        except OSError:
            _HISTORY_CACHE["key"] = None
            _HISTORY_CACHE["entries"] = []
            return []
        key = (stat.st_mtime_ns, stat.st_size)
        if _HISTORY_CACHE["key"] == key:
            return list(_HISTORY_CACHE["entries"])
        try:
            raw = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        entries = raw.get("reports") if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            return []
        cleaned = [entry for entry in entries if isinstance(entry, dict)]
        _HISTORY_CACHE["key"] = key
        _HISTORY_CACHE["entries"] = cleaned
        return list(cleaned)


def save_history(entries: list[dict]) -> None:
    with _HISTORY_LOCK:
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
        tmp = HISTORY_PATH.with_name(
            f"history-{os.getpid()}-{threading.get_ident()}.tmp"
        )
        tmp.write_text(
            json.dumps({"reports": entries}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.replace(HISTORY_PATH)
        try:
            stat = HISTORY_PATH.stat()
            _HISTORY_CACHE["key"] = (stat.st_mtime_ns, stat.st_size)
            _HISTORY_CACHE["entries"] = [entry for entry in entries if isinstance(entry, dict)]
        except OSError:
            _HISTORY_CACHE["key"] = None
            _HISTORY_CACHE["entries"] = []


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
        for daily in REPORT_ROOT.glob("daily-*.html"):
            try:
                if datetime.fromtimestamp(daily.stat().st_mtime) < cutoff:
                    daily.unlink()
            except OSError:
                continue
    if kept != entries:
        save_history(kept)
    return kept


def prune_logs(
    days: int = LOG_RETENTION_DAYS,
    screenshot_days: int = SCREENSHOT_RETENTION_DAYS,
    keep_screenshots: int = SCREENSHOT_KEEP_MAX,
) -> dict:
    """清理 logs 下的轮转引擎日志与旧截图，返回删除数量与字节数。

    只处理 `logs/<引擎>.<YYYY-MM-DD>.log` 这类轮转文件（保留当前正在写的
    `*.log`）以及 `logs/screenshots` 下的截图，不碰运行报告目录。
    """
    log_dir = Path(LOG_DIR)
    now = time.time()
    log_cutoff = now - max(0, int(days)) * 86400
    screenshot_cutoff = now - max(0, int(screenshot_days)) * 86400
    removed = 0
    removed_bytes = 0

    def remove(path: Path) -> None:
        nonlocal removed, removed_bytes
        try:
            size = path.stat().st_size
            path.unlink()
        except OSError:
            return
        removed += 1
        removed_bytes += size

    if log_dir.is_dir():
        try:
            candidates = list(log_dir.iterdir())
        except OSError:
            candidates = []
        for path in candidates:
            if not path.is_file():
                continue
            match = _ROTATED_LOG_RE.match(path.name)
            if match is None:
                continue
            try:
                stamp = datetime.strptime(match.group(1), "%Y-%m-%d").timestamp()
            except ValueError:
                continue
            if stamp < log_cutoff:
                remove(path)

    shots = log_dir / "screenshots"
    if shots.is_dir():
        kept: list[tuple[float, Path]] = []
        try:
            files = [path for path in shots.rglob("*") if path.is_file()]
        except OSError:
            files = []
        for path in files:
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime < screenshot_cutoff:
                remove(path)
            else:
                kept.append((mtime, path))
        if keep_screenshots > 0 and len(kept) > keep_screenshots:
            kept.sort(key=lambda item: item[0])
            for _mtime, path in kept[: len(kept) - keep_screenshots]:
                remove(path)
    return {"files": removed, "bytes": removed_bytes}


def latest_task_result(
    task_key: str,
    day: str | None = None,
    reset_hour: int = 5,
    history: list[dict] | None = None,
) -> dict | None:
    target_day = str(day) if day else logical_day(reset_hour)
    entries = history if history is not None else load_history()
    for entry in reversed(entries):
        if _entry_logical_day(entry.get("started_at"), reset_hour) == target_day and task_key in (
            entry.get("task_keys") or []
        ):
            return entry
    return None


def latest_plan_result(
    task_keys,
    reset_hour: int = 5,
    history: list[dict] | None = None,
) -> dict | None:
    """Return the newest run today that belongs to any key of a plan."""
    entries = history if history is not None else load_history()
    best: dict | None = None
    for key in task_keys or []:
        entry = latest_task_result(str(key), reset_hour=reset_hour, history=entries)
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


def _entry_game_keys(entry: dict) -> list[str]:
    keys = [str(key) for key in (entry.get("game_keys") or []) if key]
    if keys:
        return list(dict.fromkeys(keys))
    try:
        from .tasks.registry import get_spec  # noqa: PLC0415 - avoids an import cycle
    except Exception:
        return []
    games: list[str] = []
    for key in entry.get("task_keys") or []:
        try:
            game = get_spec(str(key)).game
        except (KeyError, TypeError):
            continue
        if game and game not in games:
            games.append(game)
    return games


def _is_daily_entry(entry: dict) -> bool:
    keys = {str(key) for key in (entry.get("task_keys") or [])}
    return bool(keys & DAILY_TASK_KEYS)


def entry_display_label(entry: dict) -> str:
    """Return the report label, collapsing expanded NTE daily sub-tasks."""
    label = str(entry.get("label") or "任务")
    keys = [str(key) for key in (entry.get("task_keys") or []) if key]
    if "nte_routine" not in keys:
        return label
    try:
        from .tasks.registry import report_task_label  # noqa: PLC0415
    except Exception:
        return label
    return report_task_label(keys) or label


def _entry_seconds(entry: dict) -> int:
    begin = _parse_time(str(entry.get("started_at") or ""))
    end = _parse_time(str(entry.get("ended_at") or ""))
    if begin is None or end is None:
        return 0
    return max(0, int((end - begin).total_seconds()))


def _entry_final_image(entry: dict) -> Path | None:
    """Return the run's completion screenshot, falling back to its last frame."""
    report_path = Path(str(entry.get("report_path") or ""))
    folder = report_path.parent
    name = str(entry.get("final_frame") or "")
    if name:
        candidate = Path(name)
        if not candidate.is_absolute():
            candidate = folder / candidate
        if candidate.is_file():
            return candidate
    frames = folder / "frames"
    try:
        images = [
            path
            for path in frames.iterdir()
            if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
        ]
    except OSError:
        return None
    if not images:
        return None

    def key(path: Path) -> tuple[float, str]:
        try:
            return path.stat().st_mtime, path.name
        except OSError:
            return 0.0, path.name

    return max(images, key=key)


def _relative_href(base_file: Path, target: Path) -> str:
    try:
        return Path(os.path.relpath(target, base_file.parent)).as_posix()
    except ValueError:
        return target.resolve().as_uri()


def build_daily_report(day: str | None = None, reset_hour: int = 5) -> Path:
    """Write the day's completion report and return its HTML path.

    For every game the newest successful daily run of the logical day is
    picked, and its final screenshot (captured when the run finished) is shown
    as the "领取完成" picture.  The report is rebuilt on demand, so repeated
    calls always reflect the latest runs.
    """
    target_day = str(day) if day else logical_day(reset_hour)
    chosen: dict[str, dict] = {}
    for entry in load_history():
        if str(entry.get("outcome") or "") != "success":
            continue
        if not _is_daily_entry(entry):
            continue
        if _entry_logical_day(entry.get("started_at"), reset_hour) != target_day:
            continue
        for game in _entry_game_keys(entry):
            if game not in DAILY_GAME_ORDER:
                continue
            current = chosen.get(game)
            if current is None or str(entry.get("started_at") or "") >= str(
                current.get("started_at") or ""
            ):
                chosen[game] = entry

    try:
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    report_path = REPORT_ROOT / f"daily-{target_day}.html"

    try:
        weekday = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[
            datetime.strptime(target_day, "%Y-%m-%d").weekday()
        ]
    except ValueError:
        weekday = ""
    title = f"{target_day} {weekday} 每日完成报告".strip()

    cards: list[str] = []
    total_seconds = 0
    total_issues = 0
    for game_key in DAILY_GAME_ORDER:
        title_text = _DAILY_GAME_TITLES.get(game_key, game_key)
        entry = chosen.get(game_key)
        if entry is None:
            cards.append(
                '<article class="game missing">'
                f'<h3>{html.escape(title_text)}</h3>'
                '<span class="stamp idle">今天还没有完成记录</span>'
                '<p class="muted">该游戏今天没有成功的每日完成记录，暂无可展示的领取截图。</p>'
                "</article>"
            )
            continue

        seconds = _entry_seconds(entry)
        total_seconds += seconds
        try:
            total_issues += len(entry.get("issues") or [])
        except TypeError:
            pass
        ended = str(entry.get("ended_at") or "")
        finished_at = str(entry.get("final_at") or "") or (
            ended[11:19] if len(ended) >= 19 else ended
        )
        label = entry_display_label(entry)
        image = _entry_final_image(entry)
        image_html = ""
        if image is not None:
            src = _relative_href(report_path, image)
            image_html = (
                '<figure class="shot">'
                f'<img loading="lazy" src="{html.escape(src)}" '
                f'alt="{html.escape(title_text)}领取完成截图">'
                f'<figcaption>最后领取完成 · {html.escape(finished_at)}</figcaption>'
                "</figure>"
            )
        else:
            image_html = '<p class="muted">这次运行没有留下可用截图。</p>'

        run_report = Path(str(entry.get("report_path") or ""))
        run_link = ""
        if run_report.is_file():
            href = _relative_href(report_path, run_report)
            run_link = (
                f'<p class="run-link"><a href="{html.escape(href)}">'
                "打开完整运行报告</a></p>"
            )
        cards.append(
            '<article class="game">'
            f'<h3>{html.escape(title_text)}</h3>'
            '<span class="stamp done">已领取完成</span>'
            f'<p class="muted">{html.escape(label)} · 用时 {html.escape(_format_seconds(seconds))}</p>'
            f"{image_html}{run_link}</article>"
        )

    completed = len(chosen)
    document = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root{{--bg:#F4F5F7;--card:#FFFFFF;--text:#18181B;--muted:#8B90A0;--line:#E4E6EB;
--good:#15803D;--good-bg:#DCFCE7;--warn:#B45309;--warn-bg:#FEF3C7;--code:#FAFAFB}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121216;--card:#1B1B1F;--text:#EDEDF2;
--muted:#A6A6B3;--line:#2E2E35;--good:#4ADE80;--good-bg:#14301F;--warn:#FBBF24;
--warn-bg:#33260D;--code:#17171B}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);
font:14px/1.65 "Segoe UI","Microsoft YaHei UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:24px 16px 48px}}
header,section{{background:var(--card);border:1px solid var(--line);border-radius:14px;
padding:20px;margin-bottom:16px;box-shadow:0 8px 24px rgba(0,0,0,.05)}}
h1{{margin:0 0 12px;font-size:24px}}h2{{margin:0 0 12px;font-size:18px}}
.eyebrow{{margin:0;color:var(--muted);font-size:12px}}
.meta{{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));
gap:8px 16px;margin:0}}.meta dt{{color:var(--muted);font-size:12px}}
.meta dd{{margin:0}}.muted{{color:var(--muted)}}
.games{{display:grid;gap:16px;grid-template-columns:repeat(auto-fill,minmax(340px,1fr))}}
.game{{margin:0;border:1px solid var(--line);border-radius:12px;padding:14px;
background:var(--code)}}.game h3{{margin:0 8px 4px 0;font-size:19px;display:inline-block}}
.game.missing{{opacity:.78}}
.stamp{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;
font-weight:700;vertical-align:middle}}.stamp.done{{color:var(--good);background:var(--good-bg)}}
.stamp.idle{{color:var(--warn);background:var(--warn-bg)}}
.shot{{margin:10px 0 0}}.shot img{{display:block;width:100%;height:auto;border-radius:8px;
border:1px solid var(--line);background:#000}}
.shot figcaption{{margin-top:6px;color:var(--muted);font-size:12px;
font-variant-numeric:tabular-nums}}
.run-link{{margin:8px 0 0}}.run-link a{{color:var(--good);font-weight:600}}
</style></head><body><main>
<header><p class="eyebrow">GardenPilot 每日完成报告</p><h1>{html.escape(title)}</h1>
<dl class="meta">
<div><dt>完成游戏</dt><dd>{completed} / {len(DAILY_GAME_ORDER)}</dd></div>
<div><dt>累计用时</dt><dd>{html.escape(_format_seconds(total_seconds))}</dd></div>
<div><dt>记录问题</dt><dd>{total_issues} 个</dd></div>
</dl></header>
<section><h2>各游戏最后领取完成</h2>
<p class="muted">每个游戏展示当天最后一次成功完成的每日任务，以及任务结束后的画面。</p>
<div class="games">{''.join(cards)}</div></section>
</main></body></html>
"""
    report_path.write_text(document, encoding="utf-8")
    return report_path


def open_daily_report(day: str | None = None, reset_hour: int = 5) -> Path:
    path = build_daily_report(day, reset_hour)
    open_report(path)
    return path


class RunReportRecorder:
    """Collects a run's output and a sparse screenshot timeline."""

    def __init__(
        self,
        label: str,
        task_keys: list[str] | tuple[str, ...] | None = None,
        game_keys: list[str] | tuple[str, ...] | None = None,
    ) -> None:
        self.task_keys = list(task_keys or [])
        if "nte_routine" in {str(key) for key in self.task_keys if key}:
            try:
                from .tasks.registry import report_task_label  # noqa: PLC0415

                label = report_task_label(self.task_keys) or label
            except Exception:
                pass
        self.label = str(label or "任务")
        self.game_keys = list(game_keys or [])
        self.started = datetime.now()
        self.report_id = (
            self.started.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        )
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
        self._final: dict | None = None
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
        if self.outcome == "success" and set(
            str(key) for key in self.task_keys
        ) & DAILY_TASK_KEYS:
            self._capture_final()
        if latest is not None and not self._frames:
            self._save_frame(latest, time.time(), changed=True)
        self._close_capture()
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
        # 预览回调给出的帧已是任务侧新建的小图（emit_preview 负责拷贝/缩放），
        # 这里直接持有引用，避免每次预览再来一次全帧深拷贝。
        if isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] >= 3:
            image = frame
        else:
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

    def _capture_final(self) -> dict | None:
        """Grab the completion screen once, before the game is closed."""
        with self._lock:
            if self._final is not None:
                return self._final
        frame = self._grab_capture()
        fresh = frame is not None
        if frame is None:
            with self._lock:
                if self._latest_frame is not None:
                    frame = self._latest_frame.copy()
                elif self._frames:
                    latest = self.frames_dir / self._frames[-1]["name"]
                    frame = cv2.imread(str(latest))
        if frame is None:
            return None
        with self._lock:
            if self._final is not None:
                return self._final
            at = time.strftime("%H:%M:%S")
            name = f"final_{time.strftime('%H%M%S')}.jpg"
            target = self.frames_dir / name
            try:
                self.frames_dir.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(
                    str(target), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88]
                )
            except Exception:
                return None
            game = self._capture_game or (self.game_keys[0] if self.game_keys else "")
            self._final = {
                "name": name,
                "at": at,
                "game": game,
                "label": "领取完成",
                "fresh": bool(fresh),
            }
            return self._final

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

        final_html = ""
        if self._final:
            final_html = (
                '<section><h2>领取完成截图</h2>'
                '<figure class="final">'
                f'<img src="frames/{html.escape(self._final["name"])}" '
                'alt="领取完成截图">'
                f'<figcaption>{html.escape(self._final["at"])} · '
                f'{html.escape(str(self._final.get("label") or "领取完成"))}</figcaption>'
                "</figure></section>"
            )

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
        try:
            from .tasks.registry import report_task_label  # noqa: PLC0415

            task_text = report_task_label(self.task_keys)
        except Exception:
            task_text = ""
        if not task_text:
            task_text = "、".join(str(key) for key in self.task_keys)
        tasks = html.escape(task_text) or "—"
        document = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} 运行报告</title>
<style>
:root{{--bg:#F4F5F7;--card:#FFFFFF;--text:#18181B;--muted:#8B90A0;--line:#E4E6EB;
--good:#15803D;--good-bg:#DCFCE7;--warn:#B45309;--warn-bg:#FEF3C7;
--bad:#B91C1C;--bad-bg:#FEE2E2;--code:#FAFAFB;--accent:#4F46E5}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121216;--card:#1B1B1F;--text:#EDEDF2;
--muted:#A6A6B3;--line:#2E2E35;--good:#4ADE80;--good-bg:#14301F;--warn:#FBBF24;
--warn-bg:#33260D;--bad:#F87171;--bad-bg:#3A1C1C;--code:#17171B;--accent:#818CF8}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);
font:14px/1.65 "Segoe UI","Microsoft YaHei UI",sans-serif}}
main{{max-width:1180px;margin:0 auto;padding:24px 16px 48px}}
header,section{{background:var(--card);border:1px solid var(--line);border-radius:14px;
padding:20px;margin-bottom:16px;box-shadow:0 8px 24px rgba(0,0,0,.05)}}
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
.final{{margin:0}}.final img{{display:block;width:100%;height:auto;border-radius:10px;
border:1px solid var(--line);background:#000}}
.final figcaption{{margin-top:8px;color:var(--muted);font-size:12px;
font-variant-numeric:tabular-nums}}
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
{final_html}
<section><h2>问题</h2>{issues_html}</section>
<section><h2>画面时间线</h2><p class="muted">定时截取游戏窗口；画面变化时保存，平稳时段每分钟保留一张，问题时段标黄。</p>{frames_html}</section>
<section><h2>日志末尾</h2>{log_html}</section>
</main></body></html>
"""
        self.report_path.write_text(document, encoding="utf-8")

    def _append_history(self) -> None:
        with _HISTORY_LOCK:
            entries = [
                entry for entry in load_history() if entry.get("id") != self.report_id
            ]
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
                    "final_frame": (
                        f"frames/{self._final['name']}" if self._final else ""
                    ),
                    "final_at": self._final["at"] if self._final else "",
                    "final_game": self._final["game"] if self._final else "",
                    "report_path": str(self.report_path),
                    "log_path": str(self.log_path),
                }
            )
            entries.sort(key=lambda item: str(item.get("started_at", "")))
            save_history(entries)
