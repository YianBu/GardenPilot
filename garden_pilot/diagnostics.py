"""Read-only environment checks and a plain-text diagnostics report."""

from __future__ import annotations

import ctypes
import importlib.util
import platform
import shutil
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .games import GAMES, get_game
from .hotkeys import load_settings as load_hotkey_settings, parse_hotkey
from .modules.base import DiagnosticModule
from .notifications import (
    load_settings as load_serverchan_settings,
    validate_api_url as validate_serverchan_url,
)
from .paths import APP_DIR, CONFIG_DIR, LOG_DIR, TEMPLATE_DIR
from .plans import PLANS_PATH, load_plans
from .window import find_game_window


@dataclass
class CheckResult:
    label: str
    status: str
    detail: str


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _capture_check(game_key: str) -> CheckResult:
    game = get_game(game_key)
    window = find_game_window(game)
    if window is None:
        return CheckResult(f"{game.name}窗口", "warn", "未检测到游戏窗口")
    try:
        from .capture import create_capture

        capture, backend = create_capture(window, game.screen)
    except Exception as exc:  # noqa: BLE001 - diagnostics should continue
        return CheckResult(f"{game.name}截图", "error", f"初始化失败：{exc}")
    try:
        frame = capture.grab()
    except Exception as exc:  # noqa: BLE001 - diagnostics should continue
        capture.close()
        return CheckResult(f"{game.name}截图", "error", f"抓取失败：{exc}")
    black = bool(getattr(capture, "last_black_frame", False))
    capture.close()
    if frame is None:
        return CheckResult(f"{game.name}截图", "error", f"{backend} 没有返回画面")
    height, width = frame.shape[:2]
    if black:
        return CheckResult(
            f"{game.name}截图",
            "warn",
            f"{backend} 返回近似全黑画面（{width}×{height}），请确认游戏未最小化",
        )
    return CheckResult(f"{game.name}截图", "ok", f"{backend}，{width}×{height}")


def collect_module_diagnostics(modules: Iterable[DiagnosticModule] | None = None) -> list[CheckResult]:
    """Collect the diagnostics each game module declares via ``diagnostics()``."""
    from .modules import REGISTRY
    from .game_packs import availability_error

    checks: list[CheckResult] = []
    for module in REGISTRY.modules if modules is None else modules:
        if reason := availability_error(module.key):
            checks.append(CheckResult(f"{module.profile.name}模块", "warn", reason))
            continue
        try:
            module_checks = list(module.diagnostics() or [])
        except Exception as exc:  # noqa: BLE001 - diagnostics should continue
            checks.append(
                CheckResult(
                    f"{module.profile.name}模块", "error", f"模块自检失败：{exc}"
                )
            )
            continue
        checks.extend(module_checks)
    return checks


def collect_diagnostics() -> list[CheckResult]:
    checks: list[CheckResult] = []
    checks.append(
        CheckResult(
            "Windows",
            "ok" if sys.maxsize > 2**32 else "error",
            f"{platform.platform()} · {'64 位' if sys.maxsize > 2**32 else '32 位'}",
        )
    )
    checks.append(
        CheckResult(
            "管理员权限",
            "ok" if _is_admin() else "warn",
            "已以管理员身份运行" if _is_admin() else "未以管理员身份运行，游戏提权时截图/输入可能失效",
        )
    )
    try:
        from .child_session import config as child_config, win_api as child_win

        child_settings = child_config.load_settings()
        child_games = [key for key, on in child_settings["games"].items() if on]
        if not child_games:
            checks.append(CheckResult("Windows 子会话", "ok", "未选择子会话游戏（使用桌面运行）"))
        elif not child_win.is_enabled():
            checks.append(
                CheckResult(
                    "Windows 子会话",
                    "warn",
                    "已选择子会话游戏，但 Windows 子会话未启用（在「设置 → 子会话」以管理员身份启用一次）",
                )
            )
        elif not _is_admin():
            checks.append(
                CheckResult(
                    "Windows 子会话",
                    "warn",
                    "已选择子会话游戏，但当前未以管理员身份运行（启动子会话运行器需要管理员权限或确认一次 UAC）",
                )
            )
        else:
            names = "、".join(
                get_game(key).name if key in {g.key for g in GAMES} else key for key in child_games
            )
            session = child_win.child_session_id()
            checks.append(
                CheckResult(
                    "Windows 子会话",
                    "ok",
                    f"已启用 · {names}" + (f" · 当前子会话 #{session}" if session else " · 按需连接"),
                )
            )
    except Exception as exc:  # noqa: BLE001 - diagnostics should continue
        checks.append(CheckResult("Windows 子会话", "warn", f"检查失败：{exc}"))
    checks.append(
        CheckResult(
            "程序目录",
            "ok" if APP_DIR.is_dir() else "error",
            str(APP_DIR),
        )
    )
    checks.append(
        CheckResult(
            "配置目录",
            "ok" if CONFIG_DIR.is_dir() else "warn",
            str(CONFIG_DIR),
        )
    )

    for game in GAMES:
        window = find_game_window(game)
        if window is None:
            checks.append(CheckResult(f"{game.name}窗口", "warn", "未检测到窗口"))
        else:
            width, height = window.client_rect()
            checks.append(
                CheckResult(
                    f"{game.name}窗口",
                    "ok",
                    f"{window.title} · {width}×{height}",
                )
            )
        checks.append(_capture_check(game.key))

    checks.extend(collect_module_diagnostics())

    wgc = _has_module("windows_capture") or _has_module("garden_pilot.capture_wgc")
    checks.append(
        CheckResult(
            "截图后端",
            "ok" if wgc else "warn",
            "WGC 可用，遮挡窗口也能截图" if wgc else "WGC 未加载，将回退 PrintWindow",
        )
    )

    ocr_missing = [name for name in ("onnxocr", "openvino") if not _has_module(name)]
    engine_model = (
        Path(__file__).resolve().parent / "ww" / "engine" / "assets" / "echo_model" / "echo.onnx"
    )
    checks.append(
        CheckResult(
            "OCR / 模型",
            "error" if ocr_missing else ("warn" if not engine_model.is_file() else "ok"),
            (
                "缺少依赖：" + "、".join(ocr_missing)
                if ocr_missing
                else (
                    "声骸模型缺失"
                    if not engine_model.is_file()
                    else "onnxocr、OpenVINO 和声骸模型均存在"
                )
            ),
        )
    )

    png_count = 0
    if TEMPLATE_DIR.is_dir():
        png_count = sum(1 for _ in TEMPLATE_DIR.rglob("*.png"))
    checks.append(
        CheckResult(
            "识别模板",
            "ok" if png_count > 0 else "error",
            f"{TEMPLATE_DIR} · {png_count} 个 PNG",
        )
    )

    hotkeys = load_hotkey_settings()
    hotkey_errors = []
    for label, text in (("启动/停止", hotkeys.toggle), ("仅停止", hotkeys.stop)):
        if not text:
            continue
        try:
            parse_hotkey(text)
        except ValueError:
            hotkey_errors.append(label)
    checks.append(
        CheckResult(
            "全局快捷键",
            "warn" if hotkey_errors else "ok",
            (
                "格式有误：" + "、".join(hotkey_errors)
                if hotkey_errors
                else (
                    f"{hotkeys.toggle or '未设置'} / {hotkeys.stop or '未设置'}"
                    if hotkeys.enabled
                    else "快捷键已关闭"
                )
            ),
        )
    )

    plans = load_plans()
    checks.append(
        CheckResult(
            "启动计划",
            "ok",
            f"共 {len(plans)} 个计划 · {PLANS_PATH}",
        )
    )

    serverchan = load_serverchan_settings()
    if not serverchan.enabled:
        checks.append(CheckResult("Server酱通知", "ok", "未启用"))
    else:
        try:
            validate_serverchan_url(serverchan.api_url)
        except ValueError as exc:
            checks.append(CheckResult("Server酱通知", "error", str(exc)))
        else:
            checks.append(CheckResult("Server酱通知", "ok", "已启用，SendKey 已填写"))

    try:
        usage = shutil.disk_usage(APP_DIR)
        free_gb = usage.free / (1024**3)
        checks.append(
            CheckResult(
                "磁盘空间",
                "warn" if free_gb < 2 else "ok",
                f"剩余 {free_gb:.1f} GB",
            )
        )
    except OSError as exc:
        checks.append(CheckResult("磁盘空间", "warn", str(exc)))

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        probe = LOG_DIR / ".diagnostics.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        checks.append(CheckResult("日志目录", "ok", str(LOG_DIR)))
    except OSError as exc:
        checks.append(CheckResult("日志目录", "error", f"不可写：{exc}"))

    return checks


def format_report(checks: list[CheckResult] | None = None) -> str:
    checks = checks or collect_diagnostics()
    icons = {"ok": "[OK]", "warn": "[WARN]", "error": "[ERROR]"}
    lines = [
        "GardenPilot 运行环境诊断",
        f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    for check in checks:
        lines.append(f"{icons.get(check.status, '[?]')} {check.label}：{check.detail}")
    return "\n".join(lines)


def export_report(checks: list[CheckResult] | None = None) -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    target = LOG_DIR / f"diagnostics-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    target.write_text(format_report(checks), encoding="utf-8")
    return target
