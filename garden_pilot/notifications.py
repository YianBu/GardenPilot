"""Server酱 push notifications for GardenPilot run results."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

from .paths import CONFIG_DIR


SETTINGS_PATH = CONFIG_DIR / "notifications.json"
NOTIFY_MODES = ("auto", "always", "failure")
OUTCOME_LABELS = {"success": "成功", "failed": "失败", "stopped": "已停止"}


@dataclass
class ServerChanSettings:
    """Settings for the Server酱3 channel.

    ``api_url`` is the full URL copied from the Server酱3 console, not the
    SendKey by itself.  Keeping the URL configurable also supports Server酱
    Turbo and self-hosted compatible endpoints.
    """

    enabled: bool = False
    api_url: str = ""
    bypass_proxy: bool = True
    notify_on: str = "auto"
    timeout_seconds: int = 10

    def __post_init__(self) -> None:
        self.api_url = str(self.api_url or "").strip()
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


def validate_api_url(url: str) -> str:
    """Return a normalized URL or raise a user-facing ValueError."""
    text = str(url or "").strip()
    if not text:
        raise ValueError("请填写 Server酱 API URL。")
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Server酱 API URL 格式不正确，请粘贴完整的 https 地址。")
    if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Server酱 API URL 应使用 https://，避免 API URL 明文传输。")
    return text


def _format_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    if seconds >= 3600:
        return f"{seconds // 3600} 小时 {(seconds % 3600) // 60} 分 {seconds % 60} 秒"
    if seconds >= 60:
        return f"{seconds // 60} 分 {seconds % 60} 秒"
    return f"{seconds} 秒"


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


def build_payload(summary: dict) -> tuple[str, str]:
    """Build the Server酱 ``title`` and Markdown ``desp`` fields."""
    label = str(summary.get("label") or "任务").strip() or "任务"
    outcome = str(summary.get("outcome") or "stopped")
    status = OUTCOME_LABELS.get(outcome, "已结束")
    prefix = {
        "success": "运行完成",
        "failed": "运行失败",
        "stopped": "已停止",
    }.get(outcome, "运行结束")
    failure_items = _failure_items(summary)
    if outcome == "failed" and failure_items:
        title = f"GardenPilot {prefix}：{'；'.join(failure_items)}"
    else:
        title = f"GardenPilot {prefix}：{label}"
    if len(title) > 100:
        title = title[:97] + "..."

    tasks = summary.get("tasks")
    if isinstance(tasks, (list, tuple)):
        task_text = " → ".join(str(item) for item in tasks if item) or label
    else:
        task_text = str(tasks or summary.get("task_keys") or label)
        if isinstance(summary.get("task_keys"), (list, tuple)):
            task_text = " → ".join(str(item) for item in summary["task_keys"] if item) or label

    started = str(summary.get("started_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    seconds = int(summary.get("seconds") or 0)
    issues = int(summary.get("issues") or 0)
    error = str(summary.get("error") or "").strip()
    if len(error) > 500:
        error = error[:497] + "..."
    lines = [
        "## GardenPilot 运行结果",
        "",
        f"- **状态**：{status}",
        f"- **任务**：{task_text}",
        f"- **开始**：{started}",
        f"- **用时**：{_format_duration(seconds)}",
        f"- **问题**：{issues}",
    ]
    if failure_items:
        lines.append(f"- **失败流程**：{'；'.join(failure_items)}")
    if error:
        lines.append(f"- **失败原因**：{error}")
    return title, "\n".join(lines)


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


def send_serverchan(settings: ServerChanSettings, summary: dict) -> tuple[bool, str]:
    """Send one message and return ``(ok, message)``.

    ``message`` is safe to show in the UI and in the central log; it never
    contains the full API URL or its key.
    """
    try:
        url = validate_api_url(settings.api_url)
    except ValueError as exc:
        return False, str(exc)

    title, desp = build_payload(summary)
    session = requests.Session()
    session.trust_env = not bool(settings.bypass_proxy)
    session.headers.update({"User-Agent": "GardenPilot/1.0"})
    try:
        response = session.post(
            url,
            data={"title": title, "desp": desp},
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

    if response.status_code >= 400:
        return False, f"HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return False, "Server酱返回了非 JSON 内容，请检查 API URL 或网络代理。"
    if isinstance(payload, dict):
        code = payload.get("code")
        if code not in (None, 0):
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
