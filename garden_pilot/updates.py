"""检查更新：读取 GitHub Releases 的最新发布并与当前版本比较。

只做只读查询，不下载、不自动安装、不改动任何文件；发现新版本时由关于页打开浏览器。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .version import VERSION, version_tag, version_tuple

REPO = "YianBu/GardenPilot"
REPO_URL = f"https://github.com/{REPO}"
RELEASES_URL = f"{REPO_URL}/releases"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
USER_AGENT = f"GardenPilot-UpdateCheck/{VERSION}"
TIMEOUT = 10.0
_MAX_BYTES = 512 * 1024


class UpdateError(RuntimeError):
    """检查更新失败（网络、服务或返回内容异常）。"""


def parse_release(payload) -> dict:
    """从 GitHub release JSON 中取出标签、版本与发布页链接；标签不合法时报错。"""
    if not isinstance(payload, dict):
        raise UpdateError("更新服务返回了无法识别的内容")
    raw_tag = str(payload.get("tag_name") or "").strip()
    try:
        version = version_text(raw_tag)
    except ValueError as exc:
        raise UpdateError(f"最新发布标签无效：{raw_tag or '空'}") from exc
    url = str(payload.get("html_url") or "").strip()
    if url != RELEASES_URL and not url.startswith(RELEASES_URL + "/"):
        url = RELEASES_URL
    return {
        "version": version,
        "tag": version_tag(version),
        "url": url,
        "name": str(payload.get("name") or ""),
        "notes": str(payload.get("body") or ""),
        "published_at": str(payload.get("published_at") or ""),
    }


def version_text(text: str) -> str:
    major, minor, patch = version_tuple(text)
    return f"{major}.{minor}.{patch}"


def is_newer(latest: str, current: str = VERSION) -> bool:
    """latest 是否比 current 新（按 major.minor.patch 数值比较）。"""
    return version_tuple(latest) > version_tuple(current)


def fetch_latest_release(
    *, url: str = LATEST_API, timeout: float = TIMEOUT, opener=None
) -> dict:
    """读取仓库最新正式 Release；网络或服务异常时抛出 UpdateError。"""
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=timeout) as response:
            raw = response.read(_MAX_BYTES)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError("仓库尚未发布 Release。") from exc
        raise UpdateError(f"更新服务返回 HTTP {exc.code}。") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise UpdateError(f"无法连接更新服务：{reason}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise UpdateError("更新服务返回了无法解析的内容。") from exc
    return parse_release(payload)


def check_for_update(current: str = VERSION, *, fetcher=fetch_latest_release) -> dict:
    """返回 ``{status, current, version, tag, url, name, notes, published_at}``。"""
    latest = fetcher()
    status = "available" if is_newer(latest["version"], current) else "latest"
    return {
        "status": status,
        "current": version_tag(current),
        **latest,
    }
