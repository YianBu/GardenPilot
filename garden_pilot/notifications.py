"""Server酱 Max / Server酱³ push notifications for GardenPilot run results.

Server酱³ (sc3.ft07.com) stops in Q1 2027 and directs users to Server酱 Max.
The primary API follows https://doc.max.ft07.com/api/send.md:

* Max SendKey ``scx-<uid>-<token>`` -> ``POST https://<uid>.max.ft07.com/v1/send``
  with ``Authorization: Bearer <SendKey>`` and JSON fields
  ``title`` / ``desp`` / ``short`` / ``tags``.
* ``short`` is the notification-bar preview, so results are readable without
  opening the app.
* Legacy Server酱³ (``sctp…`` / ``*.push.ft07.com/send/<key>.send``) and
  Server酱 Turbo (``SCT…`` / ``sctapi.ftqq.com``) SendKeys and URLs are still
  accepted for compatibility.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

from .paths import CONFIG_DIR


SETTINGS_PATH = CONFIG_DIR / "notifications.json"
NOTIFY_MODES = ("auto", "always", "failure")
from .results import LABELS

OUTCOME_LABELS = {**LABELS, "success": "成功"}
MAX_NOTIFY_ISSUES = 8
MAX_URL_TEMPLATE = "https://{uid}.max.ft07.com/v1/send"
SC3_URL_TEMPLATE = "https://{uid}.push.ft07.com/send/{sendkey}.send"
TURBO_URL_TEMPLATE = "https://sctapi.ftqq.com/{sendkey}.send"
SC3_TAG = "GardenPilot"
SERVERCHAN_DOC_URL = "https://doc.max.ft07.com/"
_MAX_SENDKEY_RE = re.compile(r"^scx-(\d+)-[0-9A-Za-z]{24}$")
_SC3_SENDKEY_RE = re.compile(r"^sctp(\d+)t\S+$")
_TURBO_SENDKEY_RE = re.compile(r"^SCT\d+T[0-9A-Za-z]+$")
MAX_SHORT_CHARS = 200


@dataclass(frozen=True)
class ServerChanTarget:
    """Resolved push endpoint: ``max`` (/v1/send with Bearer) or ``compat`` URL."""

    mode: str
    url: str
    sendkey: str = ""


@dataclass
class ServerChanSettings:
    """Settings for the Server酱 Max / Server酱³ channel.

    ``api_url`` stores the Server酱 Max SendKey (``scx-<uid>-<token>``) as-is;
    the push URL ``https://<uid>.max.ft07.com/v1/send`` is derived from it.
    For compatibility it also accepts a legacy Server酱³ or Server酱 Turbo
    SendKey (converted to its API URL) or a full legacy API URL.
    """

    enabled: bool = False
    api_url: str = ""
    bypass_proxy: bool = True
    notify_on: str = "auto"
    timeout_seconds: int = 10

    def __post_init__(self) -> None:
        self.api_url = normalize_api_url(self.api_url)
        if self.notify_on not in NOTIFY_MODES:
            self.notify_on = "auto"
        try:
            self.timeout_seconds = max(3, min(30, int(self.timeout_seconds)))
        except (TypeError, ValueError):
            self.timeout_seconds = 10


def _coerce(value, default):
    try:
        if isinstance(default, bool):
            return bool(value)
        if isinstance(default, int):
            return int(value)
        return str(value)
    except (TypeError, ValueError):
        return default


def load_settings(path: Path | None = None) -> ServerChanSettings:
    target = Path(path) if path else SETTINGS_PATH
    defaults = ServerChanSettings()
    if not target.exists():
        try:
            save_settings(defaults, target)
        except OSError:
            pass
        return defaults
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    # Accept both a flat file and a future friendly wrapper.
    nested = raw.get("serverchan")
    if isinstance(nested, dict):
        raw = nested
    values = {}
    for item in fields(ServerChanSettings):
        if item.name in raw:
            values[item.name] = _coerce(raw[item.name], getattr(defaults, item.name))
    try:
        return ServerChanSettings(**values)
    except (TypeError, ValueError):
        return defaults


def save_settings(settings: ServerChanSettings, path: Path | None = None) -> Path:
    target = Path(path) if path else SETTINGS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def is_max_sendkey(value: str) -> bool:
    """True for a Server酱 Max SendKey (``scx-<uid>-<token>``, case-sensitive)."""
    return bool(_MAX_SENDKEY_RE.match(str(value or "").strip()))


def is_sc3_url(url: str) -> bool:
    """True for legacy Server酱³ endpoints (``*.push.ft07.com``)."""
    host = (urlparse(str(url or "").strip()).hostname or "").lower()
    return host == "push.ft07.com" or host.endswith(".push.ft07.com")


def is_max_url(url: str) -> bool:
    """True for Server酱 Max hosts (``*.max.ft07.com``)."""
    host = (urlparse(str(url or "").strip()).hostname or "").lower()
    return host == "max.ft07.com" or host.endswith(".max.ft07.com")


def normalize_api_url(value: str) -> str:
    """Normalize a SendKey/API URL; a Max SendKey is kept verbatim."""
    text = str(value or "").strip()
    if not text:
        return text
    if is_max_sendkey(text):
        return text
    match = _SC3_SENDKEY_RE.match(text)
    if match:
        return SC3_URL_TEMPLATE.format(uid=match.group(1), sendkey=text)
    if _TURBO_SENDKEY_RE.match(text):
        return TURBO_URL_TEMPLATE.format(sendkey=text)
    return text


def validate_api_url(url: str) -> str:
    """Return a normalized SendKey/URL or raise a user-facing ValueError."""
    text = normalize_api_url(url)
    if not text:
        raise ValueError("请填写 Server酱 Max 的 SendKey（scx- 开头）。")
    if is_max_sendkey(text):
        return text
    if text.lower().startswith("scx-"):
        raise ValueError(
            "Server酱 Max SendKey 格式不正确，应为 scx-<uid>-<24位字符>（区分大小写）。"
        )
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(
            "请粘贴 Server酱 Max 的 SendKey（scx- 开头）；"
            "旧版 Server酱³（sctp…）或 Server酱 Turbo（SCT…）的 SendKey 也可以。"
        )
    if is_max_url(text):
        raise ValueError(
            "这是 Server酱 Max 的推送域名，请改填 scx- 开头的 SendKey，"
            "GardenPilot 会自动生成 https://<uid>.max.ft07.com/v1/send。"
        )
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("API URL 应使用 https://，避免密钥明文传输。")
    return text


def resolve_endpoint(value: str) -> ServerChanTarget:
    """Resolve a saved SendKey/URL into the request target."""
    text = validate_api_url(value)
    if is_max_sendkey(text):
        match = _MAX_SENDKEY_RE.match(text)
        uid = match.group(1) if match else ""
        return ServerChanTarget("max", MAX_URL_TEMPLATE.format(uid=uid), text)
    return ServerChanTarget("compat", text)


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds >= 3600:
        return f"{seconds // 3600}小时{(seconds % 3600) // 60}分{seconds % 60}秒"
    if seconds >= 60:
        return f"{seconds // 60}分{seconds % 60}秒"
    return f"{seconds}秒"


def _format_started(value) -> str:
    text = str(value or "").strip()
    moment = None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            moment = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    if moment is None:
        if text:
            return text
        moment = datetime.now()
    return f"{moment.year}-{moment.month:02d}-{moment.day:02d} {moment.hour}:{moment.minute:02d}"


def _one_line(value) -> str:
    return " ".join(str(value or "").split()).strip()


def _failure_detail(error, flow="") -> str:
    """Where a task failed: prefer short error text, else the failed flow."""
    text = _one_line(error)
    if text.startswith("失败："):
        text = text[len("失败：") :].strip()
    flow_text = _one_line(flow)
    if text and len(text) <= 60:
        return text
    if flow_text:
        return flow_text if len(flow_text) <= 60 else flow_text[:59] + "…"
    if text:
        return text[:59] + "…"
    return ""


def _failure_items(summary: dict) -> list[str]:
    """Return compact ``game · flow`` labels for failed modules."""
    failures = summary.get("failures")
    if not isinstance(failures, (list, tuple)):
        return []
    items: list[str] = []
    for failure in failures:
        if not isinstance(failure, dict):
            continue
        game = str(failure.get("game") or "").strip()
        flow = str(failure.get("flow") or "").strip()
        module = str(failure.get("module") or "").strip()
        text = " · ".join(part for part in (game, flow) if part)
        if not text:
            text = module
        if not text:
            continue
        if module and module != flow and text != module:
            text = f"{text}（{module}）"
        if text not in items:
            items.append(text)
    return items


def _task_entries(summary: dict) -> list[dict]:
    """Per-task results in run order: ``{name, outcome, detail}``."""
    outcome = str(summary.get("outcome") or "stopped").strip() or "stopped"
    raw = summary.get("task_results")
    entries: list[dict] = []
    if isinstance(raw, (list, tuple)):
        for row in raw:
            if isinstance(row, dict):
                name = str(row.get("name") or row.get("task") or "").strip()
                if not name:
                    continue
                row_outcome = str(row.get("outcome") or outcome).strip() or outcome
                detail = str(row.get("evidence") or "")[:160]
                if row_outcome == "failed" and not detail:
                    detail = _failure_detail(row.get("error"), row.get("flow"))
                entries.append(
                    {"name": name, "outcome": row_outcome, "detail": detail}
                )
            elif isinstance(row, str) and row.strip():
                entries.append(
                    {"name": row.strip(), "outcome": outcome, "detail": ""}
                )
    if entries:
        return entries

    # Legacy summaries without per-task results: recover task names and map
    # failures back to them by module name.
    tasks = summary.get("tasks")
    if isinstance(tasks, (list, tuple)):
        raw_names = [str(item) for item in tasks if item]
    elif tasks:
        raw_names = [str(tasks)]
    elif isinstance(summary.get("task_keys"), (list, tuple)):
        raw_names = [str(item) for item in summary["task_keys"] if item]
    else:
        raw_names = []
    names: list[str] = []
    for item in raw_names:
        for part in item.replace(" → ", "\n").splitlines():
            part = part.strip()
            if part and part not in names:
                names.append(part)
    if not names:
        names = [str(summary.get("label") or "任务").strip() or "任务"]

    failures = summary.get("failures")
    by_module: dict[str, dict] = {}
    if isinstance(failures, (list, tuple)):
        for failure in failures:
            if not isinstance(failure, dict):
                continue
            module = str(failure.get("module") or "").strip()
            if module and module not in by_module:
                by_module[module] = failure
    for name in names:
        failure = by_module.get(name)
        if failure is not None:
            row_outcome = "failed"
            detail = _failure_detail(failure.get("error"), failure.get("flow"))
        elif by_module:
            row_outcome = "success"
            detail = ""
        else:
            row_outcome = outcome
            detail = ""
            if row_outcome == "failed":
                detail = _failure_detail(summary.get("error"), summary.get("flow"))
        entries.append({"name": name, "outcome": row_outcome, "detail": detail})
    return entries


def _issue_items(summary: dict) -> list[dict]:
    raw = summary.get("issue_items")
    items: list[dict] = []
    if not isinstance(raw, (list, tuple)):
        return items
    for row in raw:
        if isinstance(row, dict):
            message = _one_line(row.get("message"))
            if not message:
                continue
            items.append(
                {
                    "at": _one_line(row.get("at")),
                    "kind": _one_line(row.get("kind")),
                    "message": message,
                }
            )
        elif str(row or "").strip():
            items.append({"at": "", "kind": "", "message": _one_line(row)})
    return items


def _issue_count(summary: dict) -> int:
    try:
        count = int(summary.get("issues") or 0)
    except (TypeError, ValueError):
        count = 0
    return max(count, len(_issue_items(summary)))


_OUTCOME_SHORT = {
    "success": "已完成", "already": "已完成", "empty": "无可做",
    "failed": "失败", "uncertain": "待核验", "blocked": "受阻",
    "unstarted": "未启动", "stopped": "已停止", "deferred": "已延后",
}
_OK_OUTCOMES = frozenset({"success", "already", "empty"})


def _row_outcome(row: dict) -> str:
    return str(row.get("outcome") or "").strip() or "failed"


def _is_step_row(row: dict) -> bool:
    return ":step:" in str(row.get("key") or "")


def _game_name_for_row(row: dict, summary: dict) -> str:
    """把结果行的 game key 换成游戏显示名；旧摘要退回 summary['game']。"""
    game_key = str(row.get("game") or "").strip()
    if not game_key:
        key = str(row.get("key") or "")
        if key and ":" not in key:
            try:
                from .tasks import get_spec  # noqa: PLC0415

                game_key = str(get_spec(key).game or "")
            except Exception:
                game_key = ""
    if game_key:
        try:
            from .games import get_game  # noqa: PLC0415

            return str(get_game(game_key).name or game_key)
        except Exception:
            return game_key
    fallback = str(summary.get("game") or "").strip()
    return fallback if fallback and "、" not in fallback else ""


def _short_text(text, limit: int = 60) -> str:
    value = _one_line(text)
    for prefix in ("失败：", "错误：", "警告："):
        if value.startswith(prefix):
            value = value[len(prefix) :].strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _notification_rows(summary: dict) -> list[dict]:
    raw = summary.get("task_results")
    rows: list[dict] = []
    if isinstance(raw, (list, tuple)):
        for row in raw:
            if isinstance(row, dict) and str(row.get("name") or "").strip():
                rows.append(row)
    if rows:
        return rows
    tasks = summary.get("tasks")
    if isinstance(tasks, (list, tuple)):
        names = [str(item) for item in tasks if item]
    elif tasks:
        names = [str(tasks)]
    else:
        names = []
    outcome = str(summary.get("outcome") or "stopped")
    fallback = [
        {"name": part.strip(), "outcome": outcome, "key": ""}
        for item in names
        for part in str(item).replace(" → ", "\n").splitlines()
        if part.strip()
    ]
    return fallback or [{"name": str(summary.get("label") or "任务"), "outcome": outcome}]


def _game_completion(rows: list[dict]) -> str:
    """每个游戏的完成情况：全部正常→已完成；否则列出未完成项与状态。"""
    unresolved = [row for row in rows if _row_outcome(row) not in _OK_OUTCOMES]
    if not unresolved:
        return "已完成"
    labels = []
    for row in unresolved:
        status = _OUTCOME_SHORT.get(_row_outcome(row), "未完成")
        name = str(row.get("name") or "").strip() or "任务"
        labels.append(f"{name} {status}")
    prefix = "部分完成 · " if len(unresolved) < len(rows) else ""
    return prefix + "；".join(labels)


def _error_lines(summary: dict, rows: list[dict]) -> list[str]:
    """哪里出错了：优先失败的子步骤，其次失败任务，最后是问题/错误摘要。"""
    lines: list[str] = []

    def add(row: dict) -> None:
        game = _game_name_for_row(row, summary)
        name = str(row.get("name") or "").strip() or "任务"
        where = f"{game} · {name}" if game and not name.startswith(game) else name
        message = _short_text(row.get("error") or row.get("evidence") or "")
        if not message:
            message = _OUTCOME_SHORT.get(_row_outcome(row), "未完成")
        line = f"- {where}：{message}"
        if line not in lines:
            lines.append(line)

    for row in rows:
        if _is_step_row(row) and _row_outcome(row) not in _OK_OUTCOMES:
            add(row)
    if not lines:
        for row in rows:
            if not _is_step_row(row) and _row_outcome(row) not in _OK_OUTCOMES:
                add(row)
    if not lines:
        for issue in _issue_items(summary):
            message = _short_text(issue.get("message"), 80)
            if not message:
                continue
            kind = issue.get("kind")
            line = f"- {kind}：{message}" if kind else f"- {message}"
            if line not in lines:
                lines.append(line)
        if not lines and str(summary.get("error") or "").strip():
            lines.append("- " + _short_text(summary.get("error"), 80))
    return lines[:6]


def _build_message(summary: dict) -> tuple[str, str, str]:
    """Build ``title``, Markdown ``desp`` and plain-text card ``short``.

    ``short`` 是 Server酱³ 消息卡片（通知栏）直接显示的内容，所以用纯文本、
    不带 Markdown 标记，确保不点进 App 也能看到完成情况和出错位置。
    """
    label = str(summary.get("label") or "任务").strip() or "任务"
    outcome = str(summary.get("outcome") or "stopped")
    rows = _notification_rows(summary)
    top_rows = [row for row in rows if not _is_step_row(row)] or rows
    error_lines = _error_lines(summary, rows)

    grouped: dict[str, list[dict]] = {}
    order: list[str] = []
    for row in top_rows:
        game = _game_name_for_row(row, summary)
        if not game:
            game = str(row.get("name") or "").strip() if len(top_rows) == 1 else "任务"
        game = game or "任务"
        if game not in grouped:
            grouped[game] = []
            order.append(game)
        grouped[game].append(row)
    status_lines = []
    for game in order:
        rows_in = grouped[game]
        if len(rows_in) == 1 and str(rows_in[0].get("name") or "").strip() == game:
            status = _OUTCOME_SHORT.get(_row_outcome(rows_in[0]), "未完成")
            status_lines.append(f"- {game}：{status}")
        else:
            status_lines.append(f"- {game}：{_game_completion(rows_in)}")

    issue_count = _issue_count(summary)
    if outcome == "failed":
        first = error_lines[0].lstrip("- ").split("：", 1)[0].strip() if error_lines else ""
        title = f"GardenPilot 运行失败：{first or label}"
    elif outcome == "stopped":
        title = f"GardenPilot 已停止：{label}"
    elif issue_count > 0:
        title = f"GardenPilot 运行完成（{issue_count} 个问题）：{label}"
    elif any(_row_outcome(row) not in _OK_OUTCOMES for row in top_rows):
        title = f"GardenPilot 部分完成：{label}"
    else:
        title = f"GardenPilot 运行完成：{label}"
    if len(title) > 100:
        title = title[:97] + "..."

    lines = ["**各游戏完成情况**", *status_lines]
    cleanup = list(dict.fromkeys(summary.get("cleanup_errors") or []))
    if cleanup:
        lines += ["", "**退出未确认**", *[f"- {message}" for message in cleanup]]
    if error_lines:
        lines += ["", "**出错位置**", *error_lines]

    def _plain(line: str) -> str:
        return line[2:].strip() if line.startswith("- ") else line.strip()

    short_lines = ["；".join(_plain(line) for line in status_lines)]
    plain_errors = [_plain(line) for line in error_lines if _plain(line)]
    if plain_errors:
        short_lines.append("；".join(plain_errors[:3]))
    if cleanup:
        short_lines.append("退出未确认：" + "；".join(str(item) for item in cleanup[:2]))
    short = "\n".join(part for part in short_lines if part).strip()
    if len(short) > MAX_SHORT_CHARS:
        short = short[: MAX_SHORT_CHARS - 1] + "…"
    return title, "\n".join(lines), short


def build_payload(summary: dict) -> tuple[str, str]:
    """Build the concise Server酱 ``title`` and Markdown ``desp`` fields.

    只保留两部分：哪里出错了、每个游戏的完成情况（不再列出开始时间、用时与逐条问题流水）。
    """
    title, desp, _short = _build_message(summary)
    return title, desp


def build_short(summary: dict) -> str:
    """Plain-text summary for the Server酱³ message card / notification."""
    return _build_message(summary)[2]


def build_request_params(summary: dict, api_url: str = "") -> dict[str, str]:
    """Build the documented Server酱³ API parameters.

    ``title`` + ``desp`` (Markdown, shown in the app detail page) + ``short``
    (plain text shown directly on the message card).  ``tags`` is Server酱³
    only and groups GardenPilot messages in the app sidebar.
    """
    title, desp, short = _build_message(summary)
    params = {"title": title, "desp": desp, "short": short}
    if is_sc3_url(api_url):
        params["tags"] = SC3_TAG
    return params


def should_notify(settings: ServerChanSettings, summary: dict, is_auto: bool) -> bool:
    if not settings.enabled:
        return False
    if settings.notify_on == "auto" and not is_auto:
        return False
    if settings.notify_on == "failure":
        outcome = str(summary.get("outcome") or "")
        try:
            issues = int(summary.get("issues") or 0)
        except (TypeError, ValueError):
            issues = 0
        if outcome not in ("failed", "stopped") and issues <= 0:
            return False
    return True


def describe_http_error(response, payload) -> str:
    """User-facing error for a non-2xx response; never includes keys or URLs."""
    try:
        status = int(getattr(response, "status_code", 0) or 0)
    except (TypeError, ValueError):
        status = 0
    detail = ""
    if isinstance(payload, dict):
        message = str(payload.get("message") or "").strip()
        code = str(payload.get("code") or "").strip()
        error = str(payload.get("error") or "").strip()
        scope = str(payload.get("scope") or "").strip()
        detail = message or error or code
        notes = []
        if code and code != detail:
            notes.append(code)
        if scope:
            notes.append(f"scope={scope}")
        if notes:
            suffix = ", ".join(notes)
            detail = f"{detail}（{suffix}）" if detail else suffix
    headers = getattr(response, "headers", None) or {}
    try:
        retry_after = str(headers.get("Retry-After") or "").strip()
    except Exception:  # noqa: BLE001 - fake/odd response objects
        retry_after = ""
    if status == 429:
        text = "发送过于频繁（HTTP 429）"
        if retry_after:
            text += f"，请 {retry_after} 秒后再试"
        if detail:
            text += f"：{detail}"
        return text
    text = f"HTTP {status}" if status else "请求失败"
    if detail:
        text += f"：{detail}"
    return text


def send_serverchan(settings: ServerChanSettings, summary: dict) -> tuple[bool, str]:
    """Send one message and return ``(ok, message)``.

    ``message`` is safe to show in the UI and in the central log; it never
    contains the full API URL, SendKey or Authorization header.
    """
    try:
        target = resolve_endpoint(settings.api_url)
    except ValueError as exc:
        return False, str(exc)

    session = requests.Session()
    session.trust_env = not bool(settings.bypass_proxy)
    session.headers.update({"User-Agent": "GardenPilot/1.0"})
    headers = {"Content-Type": "application/json;charset=utf-8"}
    if target.mode == "max":
        # https://doc.max.ft07.com/api/send.md
        title, desp, short = _build_message(summary)
        headers["Authorization"] = f"Bearer {target.sendkey}"
        body = {
            "title": title,
            "desp": desp,
            "short": short,
            "tags": [SC3_TAG],
        }
    else:
        body = build_request_params(summary, target.url)
    try:
        response = session.post(
            target.url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            timeout=max(3, int(settings.timeout_seconds)),
        )
    except requests.exceptions.ProxyError:
        return False, "代理连接失败，可尝试勾选「发送时绕过系统代理」。"
    except requests.exceptions.SSLError:
        return False, "TLS 连接失败，请检查证书、网络或代理设置。"
    except requests.exceptions.Timeout:
        return False, "连接超时，请检查网络或代理设置。"
    except requests.exceptions.ConnectionError:
        return False, "连接失败，请检查网络或代理设置。"
    except requests.RequestException as exc:
        # Do not include str(exc): it can contain the API URL path/key.
        return False, f"请求失败：{exc.__class__.__name__}"
    finally:
        session.close()

    try:
        payload = response.json()
    except ValueError:
        # Server酱 Max 超过防火墙上限 2 倍时会返回空 body 的 429。
        payload = None
    if response.status_code >= 400:
        return False, describe_http_error(response, payload)
    if payload is None:
        return False, "Server酱返回了非 JSON 内容，请检查 SendKey、API URL 或网络代理。"
    if target.mode == "max":
        if isinstance(payload, dict):
            if payload.get("code") or payload.get("error"):
                return False, describe_http_error(response, payload)
            ident = payload.get("message_id") or payload.get("pushid")
            if ident:
                return True, f"通知已发送（message_id {ident}）"
            return True, "通知已发送"
        return False, "Server酱 Max 返回了无法识别的内容，请检查 SendKey 或网络代理。"
    if isinstance(payload, dict):
        code = payload.get("code")
        if code not in (None, 0, "0"):
            reason = payload.get("message") or payload.get("msg") or f"code={code}"
            return False, str(reason)
        data = payload.get("data")
        if isinstance(data, dict):
            errno = data.get("errno")
            if errno not in (None, 0):
                reason = data.get("error") or data.get("errmsg") or f"errno={errno}"
                return False, str(reason)
            pushid = data.get("pushid")
            if pushid:
                return True, f"通知已发送（pushid {pushid}）"
    return True, "通知已发送"


def send_test(settings: ServerChanSettings) -> tuple[bool, str]:
    summary = {
        "label": "测试消息",
        "outcome": "success",
        "tasks": ["Server酱连通测试"],
        "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "seconds": 0,
        "issues": 0,
        "error": "",
        "report_path": "",
    }
    return send_serverchan(settings, summary)
