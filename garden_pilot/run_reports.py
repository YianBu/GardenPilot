"""Local run reports with screenshots, stuck detection and an HTML summary."""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np

from .capture import create_capture
from .child_session.protocol import AGENT_VERSION, BUILD_ID
from .games import get_game
from .modules.registry import REGISTRY
from .paths import LOG_DIR
from .report_store import (
    HISTORY_PATH, REPORT_DAYS, REPORT_ROOT, ReportStore, _OUTCOME_LABELS, _parse_time,
)
from .run_timing import StepTiming
from .runtime_log import append_runtime_log
from .window import find_game_window


LOG_RETENTION_DAYS = 7
SCREENSHOT_RETENTION_DAYS = 7
SCREENSHOT_KEEP_MAX = 200
_ROTATED_LOG_RE = re.compile(r"^.+\.(\d{4}-\d{2}-\d{2})\.log$")
CAPTURE_INTERVAL = 15.0
STUCK_SECONDS = 300.0
MAX_FRAMES = 160
MAX_LOG_LINES = 3000

_STORE_LOCK = threading.Lock()
_HISTORY_CACHE = {}


def _store() -> ReportStore:
    with _STORE_LOCK:
        current = _HISTORY_CACHE.get("store")
        if current is None or current.path != HISTORY_PATH or current.root != REPORT_ROOT:
            current = _HISTORY_CACHE["store"] = ReportStore(REPORT_ROOT, HISTORY_PATH)
        return current


# Daily plans are the only ones that feed the daily completion report.  A
# plan may carry extra NTE keys, so membership is checked instead of equality.
# 每日入口、报告顺序与显示名都由游戏模块的 daily_* 声明生成。
def daily_task_keys() -> frozenset[str]:
    return REGISTRY.daily_task_keys()


def daily_game_order() -> tuple[str, ...]:
    return REGISTRY.daily_game_keys()


def default_capture_games() -> list[str]:
    """没有指定目标时仅考虑可通过游戏进程取图的模块。"""
    return [module.key for module in REGISTRY.modules if not module.owns_game_session]


DAILY_TASK_KEYS = daily_task_keys()
DAILY_GAME_ORDER = daily_game_order()
_DAILY_GAME_TITLES = {module.key: module.profile.name for module in REGISTRY.modules}


def _collapses_entry_labels(keys: list[str]) -> bool:
    """该组任务 keys 是否包含会归并子任务名的每日入口（例如异环每日）。"""
    for module in REGISTRY.modules:
        entry = module.daily_entry()
        if entry and entry in keys and module.collapses_daily_labels():
            return True
    return False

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


def format_seconds(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds >= 3600:
        return f"{seconds // 3600} 小时 {(seconds % 3600) // 60} 分 {seconds % 60} 秒"
    if seconds >= 60:
        return f"{seconds // 60} 分 {seconds % 60} 秒"
    return f"{seconds} 秒"


def _safe_slug(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label)).strip("-")
    return slug[:40] or "run"


# 保留原有调用接口，录制与历史页共用同一存储实例。
def load_history() -> list[dict]:
    return _store().load()


def save_history(entries: list[dict]) -> None:
    _store().save(entries)


def check_history(*, repair=False, details=False):
    return _store().check(repair=repair, details=details)


def prune_reports(days: int = REPORT_DAYS) -> list[dict]:
    return _store().prune(days, snapshot=load_history())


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
        if _entry_logical_day(entry.get("started_at"), reset_hour) != target_day:
            continue
        if task_key in daily_task_keys() and task_key in (entry.get("task_keys") or []):
            return entry  # 每日入口仍显示整组结论。
        for row in reversed(entry.get("task_results") or []):
            if row.get("key") == task_key:
                state = row["outcome"]
                if state in ("already", "empty"):
                    state = "success"
                elif state not in ("success", "stopped"):
                    state = "failed"
                return {**entry, "outcome": state}
        if task_key in (entry.get("task_keys") or []):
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
    return bool(keys & daily_task_keys())


def issue_summary(entry: dict) -> str:
    """Show the latest recorded diagnostic without expanding the table."""
    for issue in reversed(entry.get("issues") or []):
        message = issue.get("message") if isinstance(issue, dict) else issue
        if message:
            return " ".join(str(message).split())
    return "查看报告了解详情" if entry.get("outcome") == "failed" else ""


def entry_display_label(entry: dict) -> str:
    """Return the report label, collapsing expanded daily sub-tasks."""
    label = str(entry.get("label") or "任务")
    keys = [str(key) for key in (entry.get("task_keys") or []) if key]
    if not _collapses_entry_labels(keys):
        return label
    try:
        from .tasks.registry import report_task_label  # noqa: PLC0415
    except Exception:
        return label
    return report_task_label(keys) or label


def entry_seconds(entry: dict) -> int:
    begin = _parse_time(str(entry.get("started_at") or ""))
    end = _parse_time(str(entry.get("ended_at") or ""))
    if begin is None or end is None or (begin.tzinfo is None) != (end.tzinfo is None):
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
            if game not in daily_game_order():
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
    game_order = daily_game_order()
    for game_key in game_order:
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

        seconds = entry_seconds(entry)
        total_seconds += seconds
        try:
            total_issues += len(entry.get("issues") or [])
        except TypeError:
            pass
        label = entry_display_label(entry)
        image = _entry_final_image(entry)
        image_html = ""
        if image is not None:
            src = _relative_href(report_path, image)
            declared = Path(str(entry.get("report_path") or "")).parent / str(entry.get("final_frame") or "")
            exact = image == declared and bool(entry.get("final_source"))
            caption = "结束时画面" if exact and entry.get("final_fresh") is True else "最后可用画面"
            if exact and entry.get("final_at"):
                caption += " · " + str(entry["final_at"])
            image_html = (
                '<figure class="shot">'
                f'<img loading="lazy" src="{html.escape(src)}" '
                f'alt="{html.escape(title_text)}运行截图">'
                f'<figcaption>{html.escape(caption)}</figcaption>'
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
            f'<p class="muted">{html.escape(label)} · 用时 {html.escape(format_seconds(seconds))}</p>'
            f"{image_html}{run_link}</article>"
        )

    completed = len(chosen)
    document = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
:root{{--bg:#F4F2EB;--card:#FFFDF8;--text:#1F2A24;--muted:#8A8474;--line:#E3DDCD;
--good:#1F5C40;--good-bg:#E4F0E1;--warn:#92400E;--warn-bg:#FBF0DA;--code:#FAF7F0}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121815;--card:#1A241F;--text:#ECF3EE;
--muted:#9AA89E;--line:#2C3A32;--good:#7FD0A0;--good-bg:#16301F;--warn:#FBBF24;
--warn-bg:#33260D;--code:#151E19}}}}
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
<div><dt>完成游戏</dt><dd>{completed} / {len(game_order)}</dd></div>
<div><dt>累计用时</dt><dd>{html.escape(format_seconds(total_seconds))}</dd></div>
<div><dt>记录问题</dt><dd>{total_issues} 个</dd></div>
</dl></header>
<section><h2>各游戏每日运行画面</h2>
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
        *,
        kind: str = "run",
        timing: StepTiming | None = None,
    ) -> None:
        self.task_keys = list(task_keys or [])
        self.results: list[dict] = []
        if _collapses_entry_labels(
            [str(key) for key in self.task_keys if key]
        ):
            try:
                from .tasks.registry import report_task_label  # noqa: PLC0415

                label = report_task_label(self.task_keys) or label
            except Exception:
                pass
        self.label = str(label or "任务")
        self.game_keys = list(game_keys or [])
        self.timing = timing if isinstance(timing, StepTiming) else StepTiming()
        self.started = self.timing.dispatched or datetime.now()
        self.report_id = (
            self.started.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        )
        folder = f"{self.report_id}-{_safe_slug(self.label)}"
        self.store = _store()
        self.folder = self.store.root / folder
        self.frames_dir = self.folder / "frames"
        self.log_path = self.folder / "run.log"
        self.report_path = self.folder / "report.html"
        self.json_path = self.folder / "report.json"
        self.kind = str(kind or "run")

        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._finished = False
        self._latest_frame: np.ndarray | None = None
        self._latest_frame_at = 0.0
        self._received_frames = 0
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
        self.evidence = None
        self._evidence_summary: dict = {}
        self._timeline: list[dict] = []
        self._document: dict | None = None
        self.location = None
        self._local_capture = True
        self.cleanup_error = ""
        self.outcome = "stopped"
        self.error = ""

    # ------------------------------------------------------------- 精细时间线
    def _mark(self, kind: str, text: str, **extra) -> None:
        """记录一条带相对秒数的时间线条目（任务阶段、问题、任务起止等）。"""
        entry = {
            "offset_seconds": round(max(0.0, (datetime.now() - self.started).total_seconds()), 2),
            "at": time.strftime("%H:%M:%S"),
            "kind": str(kind),
            "text": str(text)[:300],
        }
        entry.update(extra)
        with self._lock:
            if len(self._timeline) < 400:
                self._timeline.append(entry)

    def stage(self, message: str) -> None:
        """记录任务阶段状态（相邻重复只记一次）。"""
        text = str(message or "").strip()
        if not text:
            return
        with self._lock:
            if (
                self._timeline
                and self._timeline[-1].get("kind") == "stage"
                and self._timeline[-1].get("text") == text
            ):
                return
        self._mark("stage", text)

    def attach_evidence(self, evidence) -> None:
        """挂接后台取证器：新增问题（错误/警告/待核验）时自动保存事件短片。"""
        self.evidence = evidence

    def note_evidence(self, kind: str, message: str, context: dict | None = None) -> bool:
        evidence = self.evidence
        if evidence is None:
            return False
        try:
            return bool(evidence.note(kind, message, context))
        except Exception:
            return False

    @property
    def issue_count(self) -> int:
        with self._lock:
            return len(self._issues)

    def issues_snapshot(self) -> list[dict]:
        """Copies of recorded issues, used by notifications without touching UI."""
        with self._lock:
            return [dict(item) for item in self._issues]

    @property
    def frame_count(self) -> int:
        with self._lock:
            return len(self._frames)

    @property
    def duration_seconds(self) -> int:
        return max(0, int((datetime.now() - self.started).total_seconds()))

    # ------------------------------------------------------------------ lifecycle
    def start(self, *, capture=True) -> None:
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        self.store.begin(self)
        try:
            self.log_path.write_text("", encoding="utf-8")
        except OSError:
            pass
        remote = bool(self.location and self.location.remote)
        self._local_capture = bool(capture) and not remote
        if not self._local_capture and not remote:
            return
        self._thread = threading.Thread(
            target=self._loop,
            name=f"garden-report-{self.report_id}",
            daemon=True,
        )
        self._thread.start()

    def capture_before_close(self):
        if not set(self.task_keys) & daily_task_keys():
            return
        try:
            self._stop.set()
            if self._thread is not None:
                self._thread.join(timeout=4)
                if self._thread.is_alive():
                    return
            self._capture_final()
        except Exception as exc:
            append_runtime_log(f"报告 {self.report_id} 结束帧不可用：{type(exc).__name__}")

    def note_cleanup_error(self, message):
        self.cleanup_error = str(message)
        self.add_issue("退出未确认", self.cleanup_error)

    def finish(self, outcome: str, error: str = "") -> Path | None:
        from .results import resolve_completion

        if self.kind == "run":
            final = resolve_completion(outcome, self.results, error=error)
            outcome, error = final.outcome, final.error
        with self._lock:
            if self._finished:
                return self.report_path if self.report_path.is_file() else None
            self._finished = True
            self.timing.enter()
            self.outcome = outcome if outcome in _OUTCOME_LABELS else "stopped"
            self.error = str(error or "")
            latest = None if self._latest_frame is None else self._latest_frame.copy()
        evidence = self.evidence
        if evidence is not None:
            try:
                self._evidence_summary = dict(evidence.stop() or {})
            except Exception:
                self._evidence_summary = {}
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=4.0)
        if self.outcome == "success" and (self._local_capture or latest is not None) and set(
            str(key) for key in self.task_keys
        ) & daily_task_keys():
            self._capture_final()
        if latest is not None and not self._frames:
            self._save_frame(latest, self._latest_frame_at, changed=True)
        elif (self.outcome == "failed" and latest is not None and self.location and self.location.remote
              and self._latest_frame_at > self._last_saved_at):
            # 子会话的末次任务截图与失败结果可能在同一采样间隔抵达。
            self._evaluate_frame(latest, self._latest_frame_at)
        self._close_capture()
        try:
            self.timing.enter("report_write")
            self._write_report()
            self._append_history()
            self.timing.enter()
            if self.json_path.is_file():
                try:
                    self.timing.save(self.folder)
                except OSError as exc:
                    append_runtime_log(f"耗时记录保存失败：{type(exc).__name__}")
        except (OSError, TypeError, ValueError) as exc:
            append_runtime_log(f"报告 {self.report_id} 保存失败：{type(exc).__name__}")
        finally:
            self.store.end(self)
        try:
            self.store.prune()
        except OSError as exc:
            append_runtime_log(f"报告清理失败：{type(exc).__name__}")
        return self.report_path if self.report_path.is_file() else None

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
        if text.startswith("开始任务：") or text.startswith("开始测试："):
            self._mark("task_start", text)
        elif text.startswith("任务结束：") or text.startswith("测试结束："):
            self._mark("task_end", text)
        if _ERROR_RE.search(text):
            self.add_issue("错误", text)
        elif _WARN_RE.search(text):
            self.add_issue("警告", text)

    def frame(self, frame, *, captured_at=None) -> None:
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
            self._received_frames += 1
            self._latest_frame = image
            now = time.time()
            self._latest_frame_at = (captured_at if isinstance(captured_at, (int, float))
                                     and now - 86400 < captured_at <= now else now)
        if self.kind == "test" and self.location and self.location.remote and self.evidence:
            self.evidence.ring.push(image, time.time())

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
        self._mark("issue", text, level=str(kind))
        self.note_evidence(kind, text)

    # --------------------------------------------------------------------- loop
    def _loop(self) -> None:
        while not self._stop.wait(0.5):
            now = time.time()
            frame = None
            if now - self._last_capture_at >= CAPTURE_INTERVAL:
                previous_capture_at = self._last_capture_at
                self._last_capture_at = now
                sampled_at = now
                frame = self._sample_frame()
                if frame is None:
                    with self._lock:
                        if (
                            self._latest_frame is not None
                            and self._latest_frame_at > previous_capture_at
                        ):
                            frame = self._latest_frame.copy()
                            sampled_at = self._latest_frame_at
                if frame is not None:
                    self._evaluate_frame(frame, sampled_at)
            self._check_stagnation(now)

    def _sample_frame(self):
        if not self._local_capture:
            return None
        try:
            evidence = getattr(self, "evidence", None)
            source = getattr(evidence, "frame_source", None)
            if (
                source is not None
                and len(self.game_keys) == 1
                and getattr(source, "game_key", None) == self.game_keys[0]
                and callable(getattr(source, "latest_frame", None))
            ):
                frame = source.latest_frame()
                if (
                    isinstance(frame, np.ndarray)
                    and frame.dtype == np.uint8
                    and frame.ndim == 3
                    and frame.shape[2] == 3
                    and frame.size > 0
                ):
                    return frame
        except Exception:
            pass
        return self._grab_capture()

    def _grab_capture(self) -> np.ndarray | None:
        if not self._local_capture:
            return None
        if self._capture is not None and self._capture_window is not None:
            if not self._capture_window.valid:
                self._close_capture()
        if self._capture is None:
            for game_key in self.game_keys or default_capture_games():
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
                if not cv2.imwrite(str(target), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 78]):
                    return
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
        frame = self._grab_capture() if self._local_capture else None
        fresh = frame is not None
        source, at = "capture", time.strftime("%H:%M:%S")
        if frame is None:
            with self._lock:
                if self._latest_frame is not None:
                    frame = self._latest_frame.copy()
                    source = "child_preview" if self.location and self.location.remote else "preview"
                    at = time.strftime("%H:%M:%S", time.localtime(self._latest_frame_at))
                elif self._frames:
                    source, at = "saved_frame", self._frames[-1]["at"]
                    latest = self.frames_dir / self._frames[-1]["name"]
                    frame = cv2.imread(str(latest))
        if frame is None:
            return None
        with self._lock:
            if self._final is not None:
                return self._final
            name = f"final_{time.strftime('%H%M%S')}.jpg"
            target = self.frames_dir / name
            try:
                self.frames_dir.mkdir(parents=True, exist_ok=True)
                if not cv2.imwrite(str(target), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 88]):
                    return None
            except Exception:
                return None
            game = self._capture_game or (self.game_keys[0] if self.game_keys else "")
            self._final = {
                "name": name,
                "at": at,
                "game": game,
                "source": source,
                "label": "结束时画面" if fresh else "最后可用画面",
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
        from .results import LABELS, UNRESOLVED

        outcome_label = _OUTCOME_LABELS.get(self.outcome, "已停止")
        states = {str(row.get("outcome")) for row in self.results}
        if states & UNRESOLVED and states & {"success", "already", "empty"}:
            outcome_label = "部分完成"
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
        doc = self._build_document(ended, duration, outcome_label)
        self._document = doc
        try:
            tmp = self.json_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.json_path)
        except (OSError, TypeError, ValueError) as exc:
            append_runtime_log(f"报告 {self.report_id} JSON 保存失败：{type(exc).__name__}")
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
                '<section><h2>运行结束画面</h2>'
                '<figure class="final">'
                f'<img src="frames/{html.escape(self._final["name"])}" '
                'alt="运行结束画面">'
                f'<figcaption>{html.escape(self._final["at"])} · '
                f'{html.escape(str(self._final.get("label") or "最后可用画面"))}</figcaption>'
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
        failure = doc.get("failure") or None
        failure_html = ""
        if failure:
            parts = [
                str(failure.get("category") or ""),
                str(failure.get("label") or ""),
                str(failure.get("next_step") or failure.get("recovery") or ""),
            ]
            failure_html = (
                '<p class="issue-msg"><strong>失败分类：</strong>'
                + html.escape(" · ".join(part for part in parts if part))
                + "</p>"
            )
        evidence_events = list(self._evidence_summary.get("events") or [])
        evidence_html = ""
        if evidence_events:
            blocks = []
            for item in evidence_events:
                media = []
                clip = str(item.get("clip") or "")
                if clip:
                    media.append(
                        '<video controls preload="metadata" src="'
                        f'evidence/{html.escape(clip)}"></video>'
                    )
                for role, label in (("before", "动作前"), ("event", "事件"), ("after", "超时/之后")):
                    rel = str((item.get("frames") or {}).get(role) or "")
                    if rel:
                        media.append(
                            f'<figure class="tick"><figcaption>{label}</figcaption>'
                            f'<img loading="lazy" src="evidence/{html.escape(rel)}" '
                            f'alt="{label}"></figure>'
                        )
                blocks.append(
                    '<article class="evidence-item"><div class="issue-head">'
                    f'<span class="badge warn">{html.escape(str(item.get("kind") or "事件"))}</span>'
                    f'<span class="time">{html.escape(str(item.get("at") or ""))}</span>'
                    f'<span class="time">+{html.escape(str(item.get("offset_seconds", 0)))} 秒</span>'
                    '</div>'
                    f'<p class="issue-msg">{html.escape(str(item.get("message") or ""))}</p>'
                    f'<div class="evidence-media">{"".join(media)}</div></article>'
                )
            evidence_html = (
                "<section><h2>事件短片与关键帧</h2>"
                '<p class="muted">仅在错误、警告、待核验或停止时保存：事件前 '
                f'{html.escape(str(self._evidence_summary.get("before", "")))}'
                ' 秒与之后数秒的低清短片，以及动作前 / 事件 / 之后三帧。</p>'
                + "".join(blocks)
                + "</section>"
            )
        timeline_html = ""
        timeline_items = list(doc.get("timeline") or [])
        if timeline_items:
            rows_html = []
            for entry in timeline_items[-120:]:
                offset = max(0, int(float(entry.get("offset_seconds") or 0)))
                clock = f"{offset // 60:02d}:{offset % 60:02d}"
                kind = str(entry.get("kind") or "")
                text = str(entry.get("text") or "")
                rows_html.append(
                    f'<li><span class="time">+{clock}</span> '
                    f'<span class="badge">{html.escape(kind)}</span> '
                    f"{html.escape(text)}</li>"
                )
            timeline_html = (
                "<section><h2>阶段时间线</h2>"
                '<p class="muted">任务起止、阶段状态、逐项结果、问题与取证事件按相对时间排序；'
                "完整机器可读记录见同目录 report.json。</p>"
                f'<ul class="event-timeline">{"".join(rows_html)}</ul></section>'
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
        details = ""
        if self.results:
            lines = []
            for row in self.results:
                values = [
                    row.get("name", ""),
                    LABELS.get(row.get("outcome"), "未知"),
                    row.get("evidence", ""),
                ]
                if type(row.get("seconds")) in (int, float):
                    values.append("用时 " + format_seconds(int(row["seconds"])))
                for part in row.get("timings") or ():
                    if isinstance(part, dict) and type(part.get("ms")) in (int, float):
                        values.append(f"{part.get('phase', '')} {part['ms'] / 1000:.1f} 秒")
                if row.get("failure_class"):
                    values.append("分类：" + str(row["failure_class"]))
                if row.get("action"):
                    values.append(str(row["action"]))
                item = "<li>" + "　".join(html.escape(str(v)) for v in values if v) + "</li>"
                steps = [step for step in (row.get("steps") or []) if isinstance(step, dict)]
                if steps:
                    item += (
                        '<ul class="substeps">'
                        + "".join(
                            "<li>"
                            + html.escape(
                                "　".join(
                                    str(value)
                                    for value in (
                                        step.get("name", ""),
                                        LABELS.get(step.get("outcome"), "未知"),
                                        step.get("evidence", ""),
                                    )
                                    if value
                                )
                            )
                            + "</li>"
                            for step in steps
                        )
                        + "</ul>"
                    )
                lines.append(item)
            details = "<section><h2>逐项结果</h2><ol>" + "".join(lines) + "</ol></section>"
        document = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} 运行报告</title>
<style>
:root{{--bg:#F4F2EB;--card:#FFFDF8;--text:#1F2A24;--muted:#8A8474;--line:#E3DDCD;
--good:#1F5C40;--good-bg:#E4F0E1;--warn:#92400E;--warn-bg:#FBF0DA;
--bad:#9F1C1C;--bad-bg:#FBEAE8;--code:#FAF7F0;--accent:#2F7D5B}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121815;--card:#1A241F;--text:#ECF3EE;
--muted:#9AA89E;--line:#2C3A32;--good:#7FD0A0;--good-bg:#16301F;--warn:#FBBF24;
--warn-bg:#33260D;--bad:#F87171;--bad-bg:#3A1C1C;--code:#151E19;--accent:#6FC495}}}}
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
.evidence-item{{border-top:1px solid var(--line);padding:14px 0}}
.evidence-item:first-of-type{{border-top:0;padding-top:0}}
.evidence-media{{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));
margin-top:10px;align-items:start}}
.evidence-media video{{width:100%;border-radius:10px;background:#000;border:1px solid var(--line)}}
.evidence-media .tick img{{border-radius:6px}}
.substeps{{margin:4px 0 6px 18px;padding:0;color:var(--muted);font-size:13px}}
.event-timeline{{list-style:none;margin:0;padding:0;font-size:13px;line-height:1.9}}
.event-timeline .badge{{background:var(--code);color:var(--muted);font-weight:600}}
.event-timeline .time{{display:inline-block;min-width:52px;font-variant-numeric:tabular-nums}}
.log{{background:var(--code);border-radius:10px;padding:12px;margin:0;max-height:460px;
overflow:auto;font:12px/1.55 Consolas,"Cascadia Mono",monospace;white-space:pre-wrap;
overflow-wrap:anywhere}}.log .err{{color:var(--bad);font-weight:600}}
.log .wrn{{color:var(--warn)}}
</style></head><body><main>
<header><p class="eyebrow">GardenPilot 运行报告</p><h1>{title}</h1>
<div class="verdict {tone}">{outcome_label}</div>{error_html}{failure_html}
<dl class="meta"><div><dt>开始</dt><dd>{started}</dd></div>
<div><dt>时长</dt><dd>{duration_text}</dd></div>
<div><dt>任务</dt><dd>{tasks}</dd></div>
<div><dt>截图</dt><dd>保留 {len(self._frames)} 张</dd></div>
<div><dt>机器可读</dt><dd><a href="report.json">report.json</a></dd></div></dl></header>
{details}
{final_html}
{evidence_html}
{timeline_html}
<section><h2>问题</h2>{issues_html}</section>
<section><h2>画面时间线</h2><p class="muted">定时截取游戏窗口；画面变化时保存，平稳时段每分钟保留一张，问题时段标黄。</p>{frames_html}</section>
<section><h2>日志末尾</h2>{log_html}</section>
</main></body></html>
"""
        tmp = self.report_path.with_suffix(".html.tmp")
        tmp.write_text(document, encoding="utf-8")
        tmp.replace(self.report_path)

    # ------------------------------------------------------------ 精细报告结构
    def _build_timeline(self, results: list[dict], evidence_events: list[dict]) -> list[dict]:
        items = [dict(item) for item in self._timeline]
        for row in results:
            started = str(row.get("started_at") or "")
            try:
                offset = max(0.0, (datetime.fromisoformat(started) - self.started).total_seconds())
            except ValueError:
                offset = 0.0
            at = started[11:19] if len(started) >= 19 else ""
            items.append(
                {
                    "offset_seconds": round(offset, 2),
                    "at": at,
                    "kind": "result",
                    "name": str(row.get("name") or ""),
                    "key": str(row.get("key") or ""),
                    "outcome": str(row.get("outcome") or ""),
                    "text": str(row.get("evidence") or row.get("error") or "")[:200],
                }
            )
            for step in row.get("steps") or []:
                if not isinstance(step, dict):
                    continue
                items.append(
                    {
                        "offset_seconds": round(offset, 2),
                        "at": at,
                        "kind": "step",
                        "name": str(step.get("name") or ""),
                        "key": str(step.get("key") or ""),
                        "outcome": str(step.get("outcome") or ""),
                        "text": str(step.get("evidence") or step.get("error") or "")[:200],
                    }
                )
        for event in evidence_events:
            at = str(event.get("at") or "")
            items.append(
                {
                    "offset_seconds": round(float(event.get("offset_seconds") or 0.0), 2),
                    "at": at[11:19] if len(at) >= 19 else at,
                    "kind": "evidence",
                    "name": str(event.get("kind") or ""),
                    "outcome": "",
                    "text": str(event.get("message") or "")[:200],
                    "clip": str(event.get("clip") or ""),
                }
            )
        items.sort(key=lambda item: float(item.get("offset_seconds") or 0.0))
        return items

    def _build_document(self, ended: datetime, duration: int, outcome_label: str) -> dict:
        """生成 report.json：给 GPT / 修复 agent / 离线回放使用的完整结构化报告。"""
        from .failure_policy import classify_failure
        from .results import UNRESOLVED

        try:
            results = json.loads(json.dumps(self.results, ensure_ascii=False, default=str))
        except (TypeError, ValueError):
            results = []
        failures = [row for row in results if str(row.get("outcome")) in UNRESOLVED]
        failure = None
        if failures:
            top = failures[0]
            message = str(top.get("error") or top.get("evidence") or "")
            if top.get("failure_class"):
                failure = {
                    "category": str(top.get("failure_class")),
                    "recovery": str(top.get("recovery") or top.get("action") or ""),
                    "needs_agent": bool(top.get("needs_agent")),
                    "retryable": top.get("retryable"),
                    "source": str(top.get("name") or ""),
                    "message": message[:400],
                }
            else:
                decision = classify_failure(
                    message,
                    safe=top.get("safe"),
                    task_key=str(top.get("key") or ""),
                    outcome=str(top.get("outcome") or "failed"),
                )
                failure = {
                    **decision.as_dict(),
                    "source": str(top.get("name") or ""),
                    "message": message[:400],
                }
        elif self.error:
            decision = classify_failure(self.error, outcome=self.outcome or "failed")
            failure = {
                **decision.as_dict(),
                "source": self.label,
                "message": self.error[:400],
            }
        evidence_events = list(self._evidence_summary.get("events") or [])
        timeline = self._build_timeline(results, evidence_events)
        return {
            "schema": 2,
            "id": self.report_id,
            "kind": self.kind,
            "label": self.label,
            "outcome": self.outcome,
            "outcome_label": outcome_label,
            "error": self.error,
            "cleanup_error": self.cleanup_error,
            "started_at": self.started.strftime("%Y-%m-%d %H:%M:%S"),
            "ended_at": ended.strftime("%Y-%m-%d %H:%M:%S"),
            "duration_seconds": duration,
            **self.timing.report_fields(),
            "task_keys": list(self.task_keys),
            "game_keys": list(self.game_keys),
            "run_location": {
                "desktop": "child" if self.location and self.location.remote else
                           ("local" if self._local_capture else "none"),
                "session_pid": self.location.identity if self.location else None,
                "host_version": AGENT_VERSION,
                "host_build": BUILD_ID,
                "runner_version": getattr(self.location, "runner_version", None),
                "runner_build": getattr(self.location, "runner_build", ""),
                "missing_frames": "子会话未返回有效预览帧" if (
                    self.location and self.location.remote and not self._frames and not self._final
                ) else "",
            },
            "failure": failure,
            "results": results,
            "issues": [dict(item) for item in self._issues],
            "timeline": timeline,
            "evidence": {
                "index": "evidence/evidence.json" if evidence_events else "",
                "events": evidence_events,
            },
            "artifacts": {
                "report_html": "report.html",
                "report_json": "report.json",
                "run_log": "run.log",
                "frames_dir": "frames" if self._frames else "",
                "frames": [str(frame.get("name", "")) for frame in self._frames],
                **self._final_metadata(),
            },
            "metrics": {
                "frames": len(self._frames),
                "preview_frames_received": self._received_frames,
                "issues": len(self._issues),
                "log_lines": len(self._log_lines),
                "evidence_events": len(evidence_events),
                "clips": sum(1 for item in evidence_events if item.get("clip")),
                "result_rows": len(results),
                "step_rows": sum(len(row.get("steps") or []) for row in results),
            },
            "log_tail": list(self._log_lines[-120:]),
        }

    def _final_metadata(self):
        frame = self._final or {}
        return {
            "final_frame": f"frames/{frame['name']}" if frame else "",
            "final_at": frame.get("at", ""),
            "final_game": frame.get("game", ""),
            "final_fresh": bool(frame.get("fresh")),
            "final_source": frame.get("source", ""),
        }

    def _append_history(self) -> None:
        self.store.append(
            {
                "id": self.report_id,
                "label": self.label,
                "task_keys": list(self.task_keys),
                "task_results": list(self.results),
                "game_keys": list(self.game_keys),
                "started_at": _now_text(self.started),
                "ended_at": _now_text(),
                "outcome": self.outcome,
                "cleanup_error": self.cleanup_error,
                "run_location": (self._document or {}).get("run_location"),
                "issues": list(self._issues),
                "frame_count": len(self._frames),
                **self.timing.report_fields(),
                **self._final_metadata(),
                "report_path": str(self.report_path),
                "report_json": str(self.json_path),
                "log_path": str(self.log_path),
                "kind": self.kind,
                "duration_seconds": max(0, int((datetime.now() - self.started).total_seconds())),
                "failure": (self._document or {}).get("failure"),
                "timeline_count": len((self._document or {}).get("timeline") or []),
                "evidence": [
                    {
                        "id": item.get("id", ""),
                        "kind": item.get("kind", ""),
                        "message": item.get("message", ""),
                        "at": item.get("at", ""),
                        "clip": item.get("clip", ""),
                        "frames": item.get("frames", {}),
                    }
                    for item in (self._evidence_summary.get("events") or [])
                ],
            }
        )
