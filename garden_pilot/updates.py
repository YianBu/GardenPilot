"""检查更新与应用内更新：读取 GitHub Releases、下载校验更新包，退出后替换文件并重启。

检查更新只做只读查询；只有用户点击「立即更新」才会下载与安装，不在后台静默下载/安装。
Windows 打包版更新 Release 附件 ``GardenPilot-v<版本>-win64.zip``；
源码运行版更新对应 tag 的源码 zip 并覆盖程序文件（保留 config/logs/cache/.git）。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from .paths import APP_DIR, CONFIG_DIR, LOG_DIR
from .settings_io import atomic_json, read_object
from .version import VERSION, version_tag, version_tuple

REPO = "YianBu/GardenPilot"
REPO_URL = f"https://github.com/{REPO}"
RELEASES_URL = f"{REPO_URL}/releases"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
USER_AGENT = f"GardenPilot-UpdateCheck/{VERSION}"
TIMEOUT = 10.0
_MAX_BYTES = 512 * 1024
DOWNLOAD_TIMEOUT = 30.0
DOWNLOAD_CHUNK = 256 * 1024
MAX_ARCHIVE_ENTRIES = 30000
MAX_ARCHIVE_BYTES = 4 * 1024 ** 3
PACKAGE_ASSET_TEMPLATE = "GardenPilot-{tag}-win64.zip"
UPDATE_SETTINGS_PATH = CONFIG_DIR / "updates.json"
PROXY_SYSTEM = "system"
PROXY_DIRECT = "direct"
PROXY_CUSTOM = "custom"
SOURCE_ARCHIVE_TEMPLATE = f"{REPO_URL}/archive/refs/tags/{{tag}}.zip"
UPDATE_DIR_PREFIX = "GardenPilot-update-"
_LAUNCH_DROP_ARGS = {"--wait-instance", "--background", "--tray"}


class UpdateError(RuntimeError):
    """检查或安装更新失败（网络、服务、文件或返回内容异常）。"""


def is_frozen() -> bool:
    """是否以 PyInstaller 打包的 GardenPilot.exe 运行。"""
    return bool(getattr(sys, "frozen", False))


def parse_release(payload) -> dict:
    """从 GitHub release JSON 中取出标签、版本、发布页、更新说明与附件。"""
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
        "assets": _parse_assets(payload.get("assets")),
    }


def _parse_assets(raw) -> list[dict]:
    assets: list[dict] = []
    if not isinstance(raw, (list, tuple)):
        return assets
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or "").strip()
        if not name or not _is_allowed_download_url(url):
            continue
        try:
            size = max(0, int(item.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        sha256 = ""
        digest = str(item.get("digest") or "").strip().lower()
        if digest.startswith("sha256:"):
            value = digest.split(":", 1)[1].strip()
            if len(value) == 64 and all(ch in "0123456789abcdef" for ch in value):
                sha256 = value
        assets.append({"name": name, "url": url, "size": size, "sha256": sha256})
    return assets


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


def check_for_update(current: str = VERSION, *, fetcher=None) -> dict:
    """返回 ``{status, current, version, tag, url, name, notes, published_at, assets}``。"""
    latest = fetcher() if fetcher is not None else fetch_latest_release(opener=download_opener())
    status = "available" if is_newer(latest["version"], current) else "latest"
    return {
        "status": status,
        "current": version_tag(current),
        **latest,
    }


# ---------------------------------------------------------------- 更新目标


def _is_allowed_download_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != "github.com":
        return False
    path = parsed.path or ""
    return path.startswith(f"/{REPO}/releases/download/") or path.startswith(
        f"/{REPO}/archive/"
    )


def package_asset_name(tag: str) -> str:
    return PACKAGE_ASSET_TEMPLATE.format(tag=tag)


def select_package_asset(release: dict) -> dict | None:
    """从 Release 附件中选出当前版本的 Windows 打包 zip。"""
    tag = str(release.get("tag") or "").strip()
    if not tag and release.get("version"):
        try:
            tag = version_tag(str(release["version"]))
        except ValueError:
            tag = ""
    expected = package_asset_name(tag)
    raw_assets = release.get("assets")
    if not isinstance(raw_assets, (list, tuple)):
        return None
    for item in raw_assets:
        if not isinstance(item, dict):
            continue
        if str(item.get("name") or "").strip() != expected:
            continue
        url = str(item.get("url") or item.get("browser_download_url") or "").strip()
        if not _is_allowed_download_url(url):
            continue
        try:
            size = max(0, int(item.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        sha256 = str(item.get("sha256") or "").strip().lower()
        if len(sha256) != 64 or any(ch not in "0123456789abcdef" for ch in sha256):
            sha256 = ""
        return {"name": expected, "url": url, "size": size, "sha256": sha256}
    return None


def update_target(release: dict, *, frozen: bool | None = None) -> dict | None:
    """返回可下载的更新目标，或 ``None``（打包版没有对应附件时）。"""
    if frozen is None:
        frozen = is_frozen()
    if frozen:
        asset = select_package_asset(release)
        if asset is None:
            return None
        return {
            "kind": "package",
            "name": asset["name"],
            "url": asset["url"],
            "size": asset["size"],
            "sha256": asset["sha256"],
        }
    tag = str(release.get("tag") or "").strip()
    if not tag:
        version = str(release.get("version") or "").strip()
        try:
            tag = version_tag(version)
        except ValueError as exc:
            raise UpdateError("最新发布缺少有效版本标签") from exc
    try:
        if version_tuple(tag) and version_tag(tag) != tag:
            raise ValueError(tag)
    except ValueError as exc:
        raise UpdateError(f"最新发布标签无效：{tag}") from exc
    return {
        "kind": "source",
        "name": f"GardenPilot-{tag}-source.zip",
        "url": SOURCE_ARCHIVE_TEMPLATE.format(tag=tag),
        "size": 0,
        "sha256": "",
    }


# ---------------------------------------------------------------- 下载与解压


def normalize_proxy(value: str) -> str:
    """规范化可选的 HTTP/HTTPS 下载代理地址。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    try:
        parsed = urlparse(text)
        if (parsed.scheme in ("http", "https") and parsed.hostname
                and parsed.port != 0 and parsed.path in ("", "/")
                and not parsed.query and not parsed.fragment
                and not any(ch.isspace() for ch in text)):
            return text.rstrip("/")
    except ValueError:
        pass
    raise UpdateError("下载代理格式不正确，应形如 http://主机:端口。")


def load_download_proxy(path: Path | None = None) -> tuple[str, str]:
    target = Path(path) if path is not None else UPDATE_SETTINGS_PATH
    raw = read_object(target, strict=False) or {}
    try:
        address = normalize_proxy(raw.get("proxy") or "")
    except UpdateError:
        address = ""
    mode = raw.get("proxy_mode")
    if mode in (PROXY_SYSTEM, PROXY_DIRECT):
        return mode, address
    # 旧版仅保存地址。缺省时继续跟随系统，有地址时沿用指定代理。
    return (PROXY_CUSTOM if address else PROXY_SYSTEM), address


def save_download_proxy(mode: str, address: str, path: Path | None = None) -> tuple[str, str]:
    if mode not in (PROXY_SYSTEM, PROXY_DIRECT, PROXY_CUSTOM):
        raise UpdateError("请选择有效的下载连接方式。")
    address = normalize_proxy(address)
    if mode == PROXY_CUSTOM and not address:
        raise UpdateError("请填写下载代理地址。")
    target = Path(path) if path is not None else UPDATE_SETTINGS_PATH
    raw = read_object(target) or {}
    raw.update(proxy_mode=mode, proxy=address)
    atomic_json(target, raw)
    return mode, address


def load_proxy(path: Path | None = None) -> str:
    mode, address = load_download_proxy(path)
    return address if mode == PROXY_CUSTOM else ""


def save_proxy(proxy: str, path: Path | None = None) -> str:
    text = normalize_proxy(proxy)
    return save_download_proxy(PROXY_CUSTOM if text else PROXY_SYSTEM, text, path)[1]


def proxy_opener(proxy: str):
    text = normalize_proxy(proxy)
    if not text:
        return None
    handler = urllib.request.ProxyHandler({"http": text, "https": text})
    return urllib.request.build_opener(handler).open


def download_opener():
    """为下一次下载创建独立连接，直连时忽略系统代理与环境变量。"""
    mode, address = load_download_proxy()
    if mode == PROXY_CUSTOM:
        return proxy_opener(address)
    if mode == PROXY_DIRECT:
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    return urllib.request.build_opener().open


def download_file(
    url: str,
    dest: Path | str,
    *,
    progress=None,
    expected_size: int = 0,
    expected_sha256: str = "",
    timeout: float = DOWNLOAD_TIMEOUT,
    opener=None,
    proxy: str = "",
) -> Path:
    """下载更新文件到 ``dest``，校验大小与 SHA-256；失败时抛出 UpdateError。

    ``proxy`` 为空时使用系统/环境变量代理（HTTPS_PROXY 等）或直连；
    填写后（如本机代理软件）通过该 HTTP/HTTPS 代理下载。
    """
    if not _is_allowed_download_url(url):
        raise UpdateError("更新下载地址无效。")
    digest = str(expected_sha256 or "").strip().lower()
    if digest.startswith("sha256:"):
        digest = digest.split(":", 1)[1].strip()
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/octet-stream",
        },
    )
    if opener is not None:
        open_url = opener
    else:
        custom_opener = proxy_opener(proxy)
        open_url = custom_opener or urllib.request.urlopen
    hasher = hashlib.sha256()
    done = 0
    total = max(0, int(expected_size or 0))
    try:
        with open_url(request, timeout=timeout) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = getattr(response, "code", 200)
            if status and int(status) >= 400:
                raise UpdateError(f"下载更新失败：HTTP {status}")
            if not total:
                headers = getattr(response, "headers", None)
                try:
                    total = (
                        max(0, int(headers.get("Content-Length") or 0))
                        if headers
                        else 0
                    )
                except (TypeError, ValueError):
                    total = 0
            with part.open("wb") as sink:
                while True:
                    chunk = response.read(DOWNLOAD_CHUNK)
                    if not chunk:
                        break
                    sink.write(chunk)
                    hasher.update(chunk)
                    done += len(chunk)
                    if callable(progress):
                        progress(done, total)
        if expected_size and done != int(expected_size):
            raise UpdateError("更新包大小与发布信息不一致，请重试。")
        if digest and hasher.hexdigest() != digest:
            raise UpdateError("更新包校验失败（SHA-256 不一致），请重试。")
        os.replace(part, dest)
        return dest
    except UpdateError:
        _unlink_quietly(part)
        raise
    except urllib.error.HTTPError as exc:
        _unlink_quietly(part)
        raise UpdateError(f"下载更新失败：HTTP {exc.code}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        _unlink_quietly(part)
        reason = getattr(exc, "reason", None) or exc
        raise UpdateError(f"下载更新失败：{reason}") from exc


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _safe_member_parts(name: str) -> list[str]:
    raw = str(name or "")
    if not raw or "\x00" in raw:
        raise UpdateError("更新包包含不安全的文件路径。")
    normalized = raw.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise UpdateError("更新包包含不安全的文件路径。")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." or ":" in part or part.endswith((" ", ".")) for part in parts):
        raise UpdateError("更新包包含不安全的文件路径。")
    return parts


def extract_archive(archive_path: Path | str, dest_dir: Path | str) -> Path:
    """安全解压 zip 并返回唯一的顶层目录。"""
    root = Path(dest_dir)
    root.mkdir(parents=True, exist_ok=True)
    resolved_root = root.resolve()
    try:
        with zipfile.ZipFile(archive_path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise UpdateError("更新包文件数量异常，已取消解压。")
            if sum(max(0, info.file_size) for info in infos) > MAX_ARCHIVE_BYTES:
                raise UpdateError("更新包解压后体积异常，已取消解压。")
            for info in infos:
                parts = _safe_member_parts(info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise UpdateError("更新包包含不支持的符号链接。")
                if not parts:
                    continue
                target = resolved_root.joinpath(*parts)
                try:
                    target.relative_to(resolved_root)
                except ValueError as exc:
                    raise UpdateError("更新包包含不安全的文件路径。") from exc
                if info.is_dir() or info.filename.endswith(("/", "\\")):
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink, 1024 * 1024)
    except UpdateError:
        raise
    except zipfile.BadZipFile as exc:
        raise UpdateError("更新包不是有效的 zip 文件。") from exc
    except OSError as exc:
        raise UpdateError(f"解压更新包失败：{exc}") from exc
    return _single_extracted_root(root)


def _single_extracted_root(root: Path) -> Path:
    entries = [path for path in root.iterdir() if path.name != "__MACOSX"]
    dirs = [path for path in entries if path.is_dir()]
    files = [path for path in entries if path.is_file()]
    if len(dirs) == 1 and not files:
        return dirs[0]
    if (root / "garden_app.py").is_file() or (root / "GardenPilot.exe").is_file():
        return root
    raise UpdateError("更新包目录结构无法识别。")


def _validate_stage(stage_root: Path, kind: str) -> None:
    names = {p.name for p in stage_root.iterdir()}
    if kind == "package":
        if names - {"GardenPilot.exe", "_internal"}:
            raise UpdateError("更新包结构不完整或含多余文件，已取消安装。")
        if not (stage_root / "GardenPilot.exe").is_file() or not (
            stage_root / "_internal"
        ).is_dir():
            raise UpdateError("更新包内容不完整：缺少 GardenPilot.exe 或 _internal。")
        if not any(p.is_file() for p in (stage_root / "_internal").rglob("*")):
            raise UpdateError("更新包的依赖目录为空。")
    else:
        if {n.casefold() for n in names} & {"config", "cache", "logs", ".git"}:
            raise UpdateError("源码包包含受保护的本地目录，已取消安装。")
        if not (stage_root / "garden_app.py").is_file() or not (
            stage_root / "garden_pilot"
        ).is_dir():
            raise UpdateError("更新包内容不完整：缺少 garden_app.py 或 garden_pilot。")


def download_and_prepare(
    release: dict,
    *,
    frozen: bool | None = None,
    progress=None,
    stage=None,
    temp_dir: Path | str | None = None,
    opener=None,
    proxy: str | None = None,
) -> dict:
    """下载并解压更新，返回交给更新助手执行的计划（不会改动当前安装目录）。"""
    target = update_target(release, frozen=frozen)
    if target is None:
        raise UpdateError("该版本未提供 Windows 更新包，请前往发布页下载。")
    version = str(release.get("version") or "").strip()
    if not version:
        version = version_text(str(release.get("tag") or ""))
    base = str(temp_dir) if temp_dir else None
    work_dir = Path(tempfile.mkdtemp(prefix=f"{UPDATE_DIR_PREFIX}{version}-", dir=base))
    archive = work_dir / target["name"]
    try:
        _notify(stage, "download")
        if opener is None and proxy is None:
            opener = download_opener()
        download_file(
            target["url"],
            archive,
            progress=progress,
            expected_size=target["size"],
            expected_sha256=target["sha256"],
            opener=opener,
            proxy=proxy or "",
        )
        _notify(stage, "extract")
        stage_root = extract_archive(archive, work_dir / "extracted")
        _validate_stage(stage_root, target["kind"])
        _unlink_quietly(archive)
        return build_update_plan(
            version,
            target["kind"],
            stage_root=stage_root,
            work_dir=work_dir,
        )
    except Exception:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise


def _notify(callback, value) -> None:
    if callable(callback):
        callback(value)


# ---------------------------------------------------------------- 更新计划与助手


def build_update_plan(
    version: str,
    kind: str,
    *,
    stage_root: Path | str,
    work_dir: Path | str,
    install_dir: Path | str | None = None,
    parent_pid: int | None = None,
    launch_exe: str | None = None,
    launch_args: list[str] | None = None,
    working_dir: str | Path | None = None,
    log_path: Path | str | None = None,
) -> dict:
    """生成更新助手执行计划：退出后替换哪些文件、如何重启。"""
    install = Path(install_dir) if install_dir is not None else Path(APP_DIR)
    if launch_exe is None:
        launch_exe = sys.executable
    if launch_args is None:
        raw = [str(arg) for arg in sys.argv[1:] if arg not in _LAUNCH_DROP_ARGS]
        if kind == "source":
            launch_args = [str(install / "garden_app.py"), *raw]
        else:
            launch_args = raw
    if working_dir is None:
        working_dir = install
    if log_path is None:
        log_path = Path(LOG_DIR) / "update.log"
    return {
        "version": str(version),
        "mode": "package" if kind == "package" else "source",
        "install_dir": str(install),
        "stage_root": str(stage_root),
        "work_dir": str(work_dir),
        "log_path": str(log_path),
        "parent_pid": int(os.getpid() if parent_pid is None else parent_pid),
        "launch_exe": str(launch_exe),
        "launch_args_line": subprocess.list2cmdline([str(arg) for arg in launch_args]),
        "working_dir": str(working_dir),
    }


def cleanup_staged_update(plan: dict | None) -> None:
    """清理已下载但未安装的临时更新目录。"""
    if not isinstance(plan, dict):
        return
    work_dir = str(plan.get("work_dir") or "")
    if not work_dir:
        return
    path = Path(work_dir)
    if path.name.startswith(UPDATE_DIR_PREFIX) and path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def write_plan(plan: dict, directory: Path | str | None = None) -> Path:
    folder = Path(directory) if directory is not None else Path(plan["work_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "update-plan.json"
    target.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8-sig"
    )
    return target


def write_helper_script(directory: Path | str) -> Path:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "apply-update.ps1"
    target.write_text(_APPLY_UPDATE_PS1, encoding="utf-8-sig")
    return target


def helper_command(script_path: Path | str, plan_path: Path | str) -> list[str]:
    return [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-WindowStyle",
        "Hidden",
        "-File",
        str(script_path),
        "-PlanPath",
        str(plan_path),
    ]


def launch_update_helper(plan: dict) -> None:
    """启动独立的 PowerShell 更新助手；它会等待本进程退出后再替换并重启。"""
    _validate_stage(Path(plan["stage_root"]), plan["mode"])
    install = Path(plan["install_dir"])
    if plan["mode"] == "source" and (install / ".git").exists():
        try:
            status = subprocess.run(
                ["git", "-C", str(install), "status", "--porcelain", "--untracked-files=normal"],
                capture_output=True, timeout=10, check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise UpdateError("无法确认源码工作区状态，请备份后手动更新。") from exc
        if status.stdout.strip():
            raise UpdateError("源码目录有未提交的改动，请先保存改动或手动更新。")
        plan["check_git"] = True
    work_dir = Path(plan["work_dir"])
    plan_path = write_plan(plan, work_dir)
    script_path = write_helper_script(work_dir)
    command = helper_command(script_path, plan_path)
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    try:
        subprocess.Popen(
            command,
            creationflags=creationflags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise UpdateError(f"无法启动更新程序：{exc}") from exc


_APPLY_UPDATE_PS1 = r"""param(
    [Parameter(Mandatory = $true)][string]$PlanPath
)
$ErrorActionPreference = 'Stop'
$script:plan = Get-Content -LiteralPath $PlanPath -Raw -Encoding UTF8 | ConvertFrom-Json

function Write-PlanLog {
    param([string]$Message)
    try {
        $logPath = [string]$script:plan.log_path
        $logDir = Split-Path -Parent $logPath
        if ($logDir -and -not (Test-Path -LiteralPath $logDir)) {
            New-Item -ItemType Directory -Path $logDir -Force | Out-Null
        }
        $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $logPath -Value ("[" + $stamp + "] " + $Message) -Encoding UTF8
    } catch {
    }
}

function Test-ParentAlive {
    return [bool](Get-Process -Id ([int]$script:plan.parent_pid) -ErrorAction SilentlyContinue)
}

function Wait-ParentExit {
    $deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $deadline) {
        if (-not (Test-ParentAlive)) { return $true }
        Start-Sleep -Milliseconds 300
    }
    return $false
}

function Start-GardenPilot {
    try {
        $arguments = [string]$script:plan.launch_args_line
        if ($arguments) {
            Start-Process -FilePath ([string]$script:plan.launch_exe) -ArgumentList $arguments -WorkingDirectory ([string]$script:plan.working_dir) | Out-Null
        } else {
            Start-Process -FilePath ([string]$script:plan.launch_exe) -WorkingDirectory ([string]$script:plan.working_dir) | Out-Null
        }
        return $true
    } catch {
        Write-PlanLog ("failed to relaunch: " + $_.Exception.Message)
        return $false
    }
}

Write-PlanLog ("update helper started: mode=" + $script:plan.mode + " version=" + $script:plan.version + " parent=" + $script:plan.parent_pid)
if (-not (Wait-ParentExit)) {
    Write-PlanLog "timed out waiting for GardenPilot to exit; update aborted"
    exit 1
}
Start-Sleep -Milliseconds 800

function Get-FullPath([string]$Path) {
    # 8.3 短路径（如 ADMINI~1）和 Get-ChildItem 返回的 FullName 前缀长度不同，先统一成实际完整路径。
    try { return (Get-Item -LiteralPath $Path -Force -ErrorAction Stop).FullName }
    catch { return $Path }
}
$install = Get-FullPath ([string]$script:plan.install_dir)
$stage = Get-FullPath ([string]$script:plan.stage_root)
$package = [string]$script:plan.mode -eq 'package'
$transaction = Join-Path $install (".update-" + [guid]::NewGuid().ToString("N"))
$backup = Join-Path $transaction 'previous'
$ready = Join-Path $transaction 'ready'

# Always prepare on the installation volume. Never consume the extracted source.
function Assert-Package([string]$Root) {
    $entries = @(Get-ChildItem -LiteralPath $Root -Force)
    if ($entries.Count -ne 2 -or
        -not (Test-Path -LiteralPath (Join-Path $Root 'GardenPilot.exe') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $Root '_internal') -PathType Container) -or
        -not (Get-ChildItem -LiteralPath (Join-Path $Root '_internal') -File -Recurse -Force | Select-Object -First 1)) {
        throw "invalid package layout"
    }
}

function Get-ContentDigest([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return [Convert]::ToBase64String($algorithm.ComputeHash($stream)) }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}

function Copy-VerifiedTree {
    [IO.Directory]::CreateDirectory($ready) | Out-Null
    foreach ($entry in Get-ChildItem -LiteralPath $stage -Force) {
        Copy-Item -LiteralPath $entry.FullName -Destination $ready -Force -Recurse
    }
    foreach ($file in Get-ChildItem -LiteralPath $stage -File -Force -Recurse) {
        $copy = Join-Path $ready $file.FullName.Substring($stage.Length + 1)
        if ((Get-ContentDigest $file.FullName) -ne (Get-ContentDigest $copy)) {
            throw "staged file verification failed"
        }
    }
}

try {
    if ($package) {
        Assert-Package $stage
    } else {
        if ($script:plan.check_git) {
            $dirty = git -C $install status --porcelain --untracked-files=normal
            if ($LASTEXITCODE -ne 0 -or $dirty) { throw "working tree changed, manual update required" }
        }
        foreach ($entry in Get-ChildItem -LiteralPath $stage -Force) {
            if ($entry.Name -in @('config','logs','cache','.git')) { throw "protected source path" }
        }
        if (-not (Test-Path -LiteralPath (Join-Path $stage 'garden_app.py') -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $stage 'garden_pilot') -PathType Container)) {
            throw "invalid source layout"
        }
    }
    Copy-VerifiedTree
    [IO.Directory]::CreateDirectory($backup) | Out-Null
    if ($package) {
        Assert-Package $ready
        $names = @('_internal', 'GardenPilot.exe')
    } else {
        $names = @(Get-ChildItem -LiteralPath $ready -Recurse -Force -File | ForEach-Object {
            $_.FullName.Substring($ready.Length + 1)
        })
    }
    for ($attempt = 1; $attempt -le 20; $attempt++) {
        $saved = [Collections.Generic.Stack[string]]::new()
        $installed = [Collections.Generic.Stack[string]]::new()
        try {
            # Park all old files before exposing any new ones.
            foreach ($name in $names) {
                $dest = Join-Path $install $name
                $old = Join-Path $backup $name
                if (-not $package) {
                    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest)) | Out-Null
                    if ([IO.Directory]::Exists($dest)) { throw "source path conflicts with directory: $name" }
                }
                if (Test-Path -LiteralPath $dest) {
                    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($old)) | Out-Null
                    Move-Item -LiteralPath $dest -Destination $old -Force
                    $saved.Push($name)
                }
            }
            foreach ($name in $names) {
                Move-Item -LiteralPath (Join-Path $ready $name) -Destination (Join-Path $install $name) -Force
                $installed.Push($name)
            }
            if ($installed.Count -ne $names.Count) { throw "incomplete install" }
            break
        } catch {
            Write-PlanLog ("replace attempt " + $attempt + " failed: " + $_.Exception.Message)
            try {
                foreach ($name in $installed) {
                    Move-Item -LiteralPath (Join-Path $install $name) -Destination (Join-Path $ready $name) -Force
                }
                foreach ($name in $saved) {
                    Move-Item -LiteralPath (Join-Path $backup $name) -Destination (Join-Path $install $name) -Force
                }
            } catch {
                Write-PlanLog ("rollback failed, restore previous files manually from " + $backup + ": " + $_.Exception.Message)
                exit 2
            }
            if ($attempt -ge 20 -or -not $package) { throw }
            Assert-Package $ready
            Start-Sleep -Milliseconds 500
        }
    }
} catch {
    Write-PlanLog ("update aborted, previous version retained: " + $_.Exception.Message)
    if (Test-Path -LiteralPath $transaction) { Remove-Item -LiteralPath $transaction -Recurse -Force -ErrorAction SilentlyContinue }
    Start-GardenPilot | Out-Null
    exit 1
}
if ($package) { Write-PlanLog "package files replaced: _internal, GardenPilot.exe" }
else { Write-PlanLog "source files updated" }
Remove-Item -LiteralPath $transaction -Recurse -Force -ErrorAction SilentlyContinue

Start-Sleep -Milliseconds 300
$launched = Start-GardenPilot
Write-PlanLog ("update finished, relaunched=" + $launched)
try {
    Remove-Item -LiteralPath ([string]$script:plan.work_dir) -Recurse -Force -ErrorAction SilentlyContinue
} catch {
}
exit 0
"""
