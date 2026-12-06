"""Resolve game launchers from common install layouts."""

from __future__ import annotations

import ctypes
import json
import os
import string
from pathlib import Path

from .paths import CONFIG_DIR

GAME_CONFIG_PATH = CONFIG_DIR / "game_paths.json"
GAME_FOLDER_NAME = "Wuthering Waves"
GAME_EXE_RELATIVE = Path("Wuthering Waves Game") / "Wuthering Waves.exe"
GAME_BOOTSTRAP = "Wuthering Waves.exe"
GAME_LAUNCHER = "launcher.exe"

NTE_FOLDER_NAMES = ("Neverness To Everness", "NevernessToEverness", "异环")
NTE_LAUNCHER_RELATIVE = (
    Path("NTELauncher") / "NTELauncher.exe",
    Path("NTELauncher") / "NTEGame.exe",
    Path("NTELauncher.exe"),
    Path("NTEGame.exe"),
)
NTE_GAME_RELATIVE = Path("Client") / "WindowsNoEditor" / "HT" / "Binaries" / "Win64" / "HTGame.exe"

_CACHE: tuple[str, str | None] | None = None
_NTE_CACHE: tuple[str, str | None] | None = None


def _configured_value(key: str = "wuthering") -> str | None:
    try:
        data = json.loads(GAME_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().strip('"')


def _resolve(candidate: Path) -> str | None:
    """Return the launcher inside *candidate*, accepting a folder or exe path."""
    candidate = Path(os.path.expandvars(str(candidate)))
    if candidate.is_file():
        return str(candidate)
    for relative in (GAME_EXE_RELATIVE, GAME_BOOTSTRAP, GAME_LAUNCHER):
        path = candidate / relative
        if path.is_file():
            return str(path)
    # Versioned launcher folders, for example F:\Wuthering Waves\3.1.0.1\launcher.exe.
    if candidate.is_dir():
        try:
            versions = sorted(
                (entry / GAME_LAUNCHER for entry in candidate.iterdir() if entry.is_dir()),
                key=lambda entry: entry.parent.name,
                reverse=True,
            )
        except OSError:
            versions = []
        for path in versions:
            if path.is_file():
                return str(path)
    return None


def _drive_roots():
    try:
        kernel32 = ctypes.windll.kernel32
        mask = kernel32.GetLogicalDrives()
    except Exception:
        return []
    roots = []
    for index, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << index):
            continue
        root = Path(f"{letter}:\\")
        try:
            drive_type = kernel32.GetDriveTypeW(str(root))
        except Exception:
            continue
        # Fixed and removable drives only; skip network and optical drives.
        if drive_type in (2, 3):
            roots.append(root)
    return roots


def _candidates():
    configured = _configured_value()
    if configured:
        yield Path(configured)
    for root in _drive_roots():
        for base in (
            root,
            root / "Games",
            root / "Game",
            root / "Program Files",
            root / "Program Files (x86)",
            root / "Kuro Games",
            root / "KuroGames",
            root / "SteamLibrary" / "steamapps" / "common",
            root / "Epic Games",
        ):
            yield base / GAME_FOLDER_NAME


def find_wuthering_launcher() -> str | None:
    """Return the game bootstrap path, or ``None`` when no install is found."""
    global _CACHE
    configured = _configured_value()
    if _CACHE is not None and _CACHE[0] == (configured or ""):
        return _CACHE[1]
    found = None
    for candidate in _candidates():
        found = _resolve(candidate)
        if found:
            break
    _CACHE = (configured or "", found)
    return found


def _resolve_nte(candidate: Path) -> str | None:
    """Return an NTE launcher from a configured path or install folder."""
    candidate = Path(os.path.expandvars(str(candidate)))
    launcher_names = {
        "ntelauncher.exe",
        "ntegame.exe",
        "nteglobalgame.exe",
        "ntetwgame.exe",
    }
    if candidate.is_file():
        if candidate.name.lower() in launcher_names:
            return str(candidate)
        if candidate.name.lower() == "htgame.exe":
            try:
                root = candidate.parents[5]
            except IndexError:
                root = candidate.parent
            for relative in NTE_LAUNCHER_RELATIVE:
                path = root / relative
                if path.is_file():
                    return str(path)
            return str(candidate)
        return None
    for relative in NTE_LAUNCHER_RELATIVE:
        path = candidate / relative
        if path.is_file():
            return str(path)
    game = candidate / NTE_GAME_RELATIVE
    if game.is_file():
        return str(game)
    return None


def _shortcut_target() -> str | None:
    try:
        import win32com.client  # noqa: PLC0415 - optional desktop shortcut lookup

        shell = win32com.client.Dispatch("WScript.Shell")
        for path in (
            Path.home() / "Desktop" / "异环.lnk",
            Path("C:/Users/Public/Desktop/异环.lnk"),
        ):
            if path.is_file():
                target = shell.CreateShortcut(str(path)).TargetPath
                if target:
                    return target
    except Exception:
        return None
    return None


def _nte_candidates():
    configured = _configured_value("nte")
    if configured:
        yield Path(configured)
    shortcut = _shortcut_target()
    if shortcut:
        yield Path(shortcut)
    for root in _drive_roots():
        for base in (
            root,
            root / "Games",
            root / "Game",
            root / "Program Files",
            root / "Program Files (x86)",
            root / "Epic Games",
            root / "SteamLibrary" / "steamapps" / "common",
        ):
            for name in NTE_FOLDER_NAMES:
                yield base / name


def find_nte_launcher() -> str | None:
    """Return the NTE launcher (or game executable) path."""
    global _NTE_CACHE
    configured = _configured_value("nte")
    if _NTE_CACHE is not None and _NTE_CACHE[0] == (configured or ""):
        return _NTE_CACHE[1]
    found = None
    for candidate in _nte_candidates():
        found = _resolve_nte(candidate)
        if found:
            break
    _NTE_CACHE = (configured or "", found)
    return found
