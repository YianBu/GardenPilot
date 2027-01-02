"""本地报告索引与归档维护。只读查询不依赖图形界面、截图和游戏引擎。"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import weakref
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from .paths import LOG_DIR
from .task_keys import TASK_KEY_SCHEMA, migrate_task_key

REPORT_ROOT = LOG_DIR / "reports"
HISTORY_PATH = REPORT_ROOT / "history.json"
REPORT_DAYS = 7

_OUTCOME_LABELS = {
    "success": "成功",
    "failed": "失败",
    "stopped": "已停止",
}

def _parse_time(value: str) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value))
        return stamp.astimezone().replace(tzinfo=None) if stamp.tzinfo else stamp
    except (TypeError, ValueError):
        return None

def _from_document(folder):
    """Reconstruct an index row from a local report, never from paths in its JSON."""
    path = folder / "report.json"
    html_path = folder / "report.html"
    if (path.is_symlink() or html_path.is_symlink() or not html_path.is_file()
            or path.stat().st_size > 16 * 1024 * 1024):
        raise ValueError("报告文件缺失或超出范围")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{6}", str(doc.get("id", ""))):
        raise ValueError("无效报告编号")
    if (not folder.name.startswith(doc["id"] + "-") or not _parse_time(doc.get("started_at"))
            or doc.get("outcome") not in _OUTCOME_LABELS):
        raise ValueError("报告数据不完整")
    for key in ("game_keys", "task_keys", "issues", "results", "timeline"):
        if not isinstance(doc.get(key, []), list):
            raise ValueError("报告字段格式无效")
    if any(not isinstance(row, dict) for key in ("results", "issues") for row in doc.get(key, [])):
        raise ValueError("报告明细格式无效")
    row = {key: doc.get(key) for key in (
        "id", "kind", "label", "outcome", "started_at", "ended_at", "duration_seconds",
        "task_key_schema", "task_keys", "game_keys", "issues", "failure", "run_location", "cleanup_error",
        "launch_started_at", "execution_started_at", "launch_seconds", "execution_seconds",
    )}
    artifacts = doc.get("artifacts") or {}
    final = str(artifacts.get("final_frame") or "")
    if not re.fullmatch(r"frames/final_[\w-]+\.jpg", final):
        final = ""
    row.update(
        report_path=str(html_path), report_json=str(path), log_path=str(folder / "run.log"),
        task_results=doc.get("results") or [], timeline_count=len(doc.get("timeline") or []),
        frame_count=len(artifacts.get("frames") or []), final_frame=final,
        final_at=str(artifacts.get("final_at") or "") if final else "",
        final_fresh=bool(final and artifacts.get("final_fresh") is True),
        final_source=str(artifacts.get("final_source") or "") if final else "",
        final_game=str(artifacts.get("final_game") or next(iter(doc.get("game_keys") or []), "")) if final else "",
        evidence=(doc.get("evidence") or {}).get("events") or [],
    )
    return current_report_task_keys(row)


def _migrate_result(row):
    if not isinstance(row, dict):
        return row
    fields = {}
    if isinstance(row.get("key"), str):
        fields["key"] = migrate_task_key(row["key"])
    if isinstance(row.get("steps"), list):
        fields["steps"] = [_migrate_result(step) for step in row["steps"]]
    return dict(row, **fields) if fields else row


def current_report_task_keys(row):
    """Read legacy task keys in an index row or report document."""
    if row.get("task_key_schema") not in (None, 1):
        return row
    fields = {}
    keys = row.get("task_keys")
    if isinstance(keys, list):
        fields["task_keys"] = [migrate_task_key(key) if isinstance(key, str) else key for key in keys]
    for name in ("task_results", "results"):
        if isinstance(row.get(name), list):
            fields[name] = [_migrate_result(result) for result in row[name]]
    return dict(row, **fields, task_key_schema=TASK_KEY_SCHEMA) if fields else row


class _DamagedHistory(OSError):
    """仍可读取的旧版行会保留在重建结果中。"""

    def __init__(self, rows=()):
        super().__init__("报告索引格式损坏，请使用运行报告页的修复功能。")
        self.rows = list(rows)


def _valid_row(row):
    if not isinstance(row, dict):
        return False
    for key in ("task_keys", "game_keys", "issues", "task_results"):
        items = row.get(key)
        if items is None:
            continue
        if not isinstance(items, list):
            return False
        if key in ("task_keys", "game_keys") and not all(isinstance(k, str) for k in items):
            return False
        if key == "task_results" and not all(isinstance(r, dict) for r in items):
            return False
    return True


class ReportIndex:
    """仅查询现有历史，不创建目录，也不尝试修复。"""

    def __init__(self, root: Path, path: Path | None = None):
        self.root = root
        self.path = path if path is not None else root / "history.json"
        self._cache = {"key": None, "entries": []}
        self._lock = threading.RLock()

    def load(self, *, strict=False) -> list[dict]:
        """只读界面可降级展示。读改写必须区分首次运行、暂时不可读和索引损坏。"""
        with self._lock:
            try:
                return self._read()
            except _DamagedHistory as exc:
                if strict:
                    raise
                return exc.rows
            except OSError:
                if strict:
                    raise
                return []

    def _read(self):
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            self._cache.update(key=None, entries=[])
            return []
        key = (str(self.path), stat.st_mtime_ns, stat.st_size)
        if self._cache["key"] == key:
            return list(self._cache["entries"])
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, RecursionError) as exc:
            raise _DamagedHistory() from exc
        entries = raw.get("reports") if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            raise _DamagedHistory()
        cleaned = [current_report_task_keys(entry) for entry in entries if _valid_row(entry)]
        if len(cleaned) != len(entries):
            raise _DamagedHistory(cleaned)
        self._cache.update(key=key, entries=cleaned)
        return list(cleaned)

    def recent(self):
        return sorted(self.load(), key=lambda row: str(row.get("started_at")), reverse=True)


class ReportStore(ReportIndex):
    """每个写入方共享一个实例。扫描目录时释放锁，提交时再核对最新索引。"""

    def __init__(self, root: Path, path: Path | None = None):
        super().__init__(root, path)
        self._active = weakref.WeakSet()

    def begin(self, recorder):
        with self._lock:
            self._active.add(recorder)

    def end(self, recorder):
        with self._lock:
            self._active.discard(recorder)

    def append(self, row: dict):
        with self._lock:
            try:
                current = self.load(strict=True)
            except _DamagedHistory:
                self.check(repair=True)
                current = self.load(strict=True)
            entries = [item for item in current if item.get("id") != row["id"]]
            entries.append(row)
            entries.sort(key=lambda item: str(item.get("started_at", "")))
            self.save(entries)

    def save(self, entries: list[dict]) -> None:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(
                f"history-{os.getpid()}-{threading.get_ident()}.tmp"
            )
            try:
                tmp.write_text(
                    json.dumps({"reports": entries}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                tmp.replace(self.path)
            finally:
                tmp.unlink(missing_ok=True)
            try:
                stat = self.path.stat()
                self._cache["key"] = (str(self.path), stat.st_mtime_ns, stat.st_size)
                self._cache["entries"] = [entry for entry in entries if isinstance(entry, dict)]
            except OSError:
                self._cache["key"] = None
                self._cache["entries"] = []

    def check(self, *, repair=False, details=False):
        """Merge complete orphan reports without overwriting concurrently appended or legacy entries."""
        found, damaged, legacy = {}, 0, 0
        problems = []
        with self._lock:
            active = {rec.folder for rec in self._active}
            indexed = {(str(row.get("id")), Path(str(row.get("report_path") or "")))
                       for row in self.load()}
        for folder in self.root.glob("????????-??????-??????-*"):
            if not folder.is_dir() or folder in active or folder.is_symlink() or folder.is_junction():
                continue
            try:
                html_path = folder / "report.html"
                report_id = "-".join(folder.name.split("-", 3)[:3])
                if (not (folder / "report.json").exists() and html_path.is_file()
                        and (report_id, html_path) in indexed):
                    legacy += 1
                    continue
                present = [(folder / name).is_file() for name in ("report.json", "report.html")]
                if not all(present):
                    if not any(present):
                        reason = "未写完，缺少报告文件"
                    else:
                        reason = "缺少 " + ("report.html" if present[0] else "report.json")
                    problems.append({"folder": folder.name, "reason": reason})
                    damaged += 1
                    continue
                row = _from_document(folder)
                if not _valid_row(row):
                    raise ValueError("报告字段格式无效")
                if row["id"] in found:
                    raise ValueError("报告编号重复")
                found[row["id"]] = row
            except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
                damaged += 1
                problems.append({"folder": folder.name, "reason": "文件无法读取或报告格式损坏"})
        with self._lock:
            damaged_index = False
            try:
                entries = self.load(strict=True)
            except _DamagedHistory as exc:
                damaged_index = True
                entries = exc.rows
                if repair:
                    backup = self.path.with_name(f"history-damaged-{uuid4().hex}.bak")
                    shutil.copyfile(self.path, backup)
            valid = {str(row.get("id")) for row in entries
                     if Path(str(row.get("report_path") or "")).is_file()}
            missing = {key: row for key, row in found.items() if key not in valid}
            if repair and (missing or damaged_index):
                entries = [row for row in entries if str(row.get("id")) not in missing]
                entries.extend(missing.values())
                entries.sort(key=lambda item: str(item.get("started_at", "")))
                self.save(entries)
        stats = {"missing": len(missing), "repaired": len(missing) if repair else 0, "damaged": damaged, "legacy": legacy}
        if details:
            stats["details"] = sorted(problems, key=lambda item: item["folder"])
        return stats


    def prune(self, days: int = REPORT_DAYS, *, snapshot=None) -> list[dict]:
        cutoff = datetime.now() - timedelta(days=days)
        obsolete = {}
        for entry in (snapshot if snapshot is not None else self.load()):
            started = _parse_time(entry.get("started_at", ""))
            report_path = Path(str(entry.get("report_path") or ""))
            if started is None or started < cutoff or not report_path.is_file():
                obsolete.setdefault(str(entry.get("id")), []).append(entry)
        # 目录检查可能很慢。只提交仍与扫描时完全一致的旧行，保留新增及修复项。
        with self._lock:
            latest = self.load(strict=True)
            active = {rec.folder.resolve() for rec in self._active}
            kept = [row for row in latest if row not in obsolete.get(str(row.get("id")), ())]
            if kept != latest:
                self.save(kept)
        referenced = active | {Path(str(row["report_path"])).resolve().parent
                               for row in kept if row.get("report_path")}
        if self.root.is_dir():
            for folder in self.root.iterdir():
                if (not folder.is_dir() or folder.is_symlink() or folder.is_junction()
                        or not re.match(r"^\d{8}-\d{6}-[a-f0-9]{6}-", folder.name)):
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
            for daily in self.root.glob("daily-*.html"):
                try:
                    if datetime.fromtimestamp(daily.stat().st_mtime) < cutoff:
                        daily.unlink()
                except OSError:
                    continue
        return kept
