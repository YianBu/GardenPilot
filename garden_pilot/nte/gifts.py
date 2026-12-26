"""Local gift profiles, captured gift frames and slot layout."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import cv2
import numpy as np

from ..paths import CONFIG_DIR

PROFILES_PATH = CONFIG_DIR / "gift_profiles.json"
FRAMES_DIR = CONFIG_DIR / "gift_frames"

# The NTE client prints the account UID in the bottom-left corner. Gift frames
# are reference screenshots, and the gift grid / character name box used for
# matching never reach this strip, so blank it before the frame is stored or
# read back.
UID_MASK = (0.0, 0.968, 0.16, 1.0)
_frames_sanitized = False

GIFT_FIRST = (0.533, 0.479, 0.584, 0.516)
GIFT_COLUMNS = 5
GIFT_ROWS = 2
GIFT_COLUMN_STEP = 0.0651
GIFT_ROW_STEP = 0.1351
MAX_GIFT_SLOTS = GIFT_COLUMNS * GIFT_ROWS


def _normalize_name(name: str) -> str:
    return re.sub(r"[\s\W_]+", "", str(name or "")).lower()


def normalize_slots(value) -> list[int]:
    """Keep valid slot indexes in the user's priority order."""
    if not isinstance(value, list):
        return []
    slots: list[int] = []
    for item in value:
        try:
            index = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= index < MAX_GIFT_SLOTS and index not in slots:
            slots.append(index)
    return slots


def _frame_path(frame_id: str) -> Path:
    return FRAMES_DIR / f"{frame_id}.png"


def _avatar_path(frame_id: str) -> Path:
    return FRAMES_DIR / f"{frame_id}_avatar.png"


def delete_avatar_frame(frame_id: str) -> None:
    """Drop the cached sidebar portrait used for visual avatar matching."""
    frame_id = str(frame_id or "").strip()
    if not frame_id:
        return
    try:
        _avatar_path(frame_id).unlink(missing_ok=True)
    except OSError:
        pass


def save_avatar_frame(frame_id: str, crop: np.ndarray) -> None:
    frame_id = str(frame_id or "").strip()
    if not frame_id or crop is None or getattr(crop, "size", 0) == 0:
        return
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", crop)
    if not success:
        raise OSError("无法编码角色头像")
    encoded.tofile(str(_avatar_path(frame_id)))


def load_avatar_frame(profile_or_id) -> np.ndarray | None:
    if isinstance(profile_or_id, str):
        frame_id = profile_or_id.strip()
    elif isinstance(profile_or_id, dict):
        frame_id = str(profile_or_id.get("frame_id", "")).strip()
    else:
        frame_id = ""
    if not frame_id:
        return None
    path = _avatar_path(frame_id)
    if not path.is_file():
        return None
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        crop = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None
    return crop


def mask_account_ids(frame: np.ndarray, copy: bool = True) -> np.ndarray:
    """Blank the bottom-left account UID strip on a captured NTE frame."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return frame
    masked = frame.copy() if copy else frame
    height, width = masked.shape[:2]
    if height <= 0 or width <= 0:
        return masked
    left = max(0, min(width, int(round(UID_MASK[0] * width))))
    top = max(0, min(height, int(round(UID_MASK[1] * height))))
    right = max(left, min(width, int(round(UID_MASK[2] * width))))
    bottom = max(top, min(height, int(round(UID_MASK[3] * height))))
    if right > left and bottom > top:
        masked[top:bottom, left:right] = 0
    return masked


def save_frame(frame_id: str, frame: np.ndarray) -> None:
    if frame is None or getattr(frame, "size", 0) == 0:
        return
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", mask_account_ids(frame))
    if not success:
        raise OSError("无法编码赠礼截图")
    encoded.tofile(str(_frame_path(frame_id)))


def sanitize_frames() -> None:
    """Rewrite stored frames that still contain the account UID."""
    global _frames_sanitized
    if _frames_sanitized:
        return
    _frames_sanitized = True
    if not FRAMES_DIR.is_dir():
        return
    for path in sorted(FRAMES_DIR.glob("*.png")):
        # Sidebar portrait crops are small squares far from the UID strip.
        if path.name.endswith("_avatar.png"):
            continue
        try:
            data = np.fromfile(str(path), dtype=np.uint8)
            frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if frame is None:
                continue
            masked = mask_account_ids(frame)
            if np.array_equal(masked, frame):
                continue
            success, encoded = cv2.imencode(".png", masked)
            if success:
                encoded.tofile(str(path))
        except Exception:
            continue


def load_frame(profile_or_id) -> np.ndarray | None:
    if isinstance(profile_or_id, str):
        profile = load_profiles().get(profile_or_id)
    else:
        profile = profile_or_id
    if not profile:
        return None
    frame_id = str(profile.get("frame_id", "")).strip()
    if not frame_id:
        return None
    path = _frame_path(frame_id)
    if not path.is_file():
        return None
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None
    return mask_account_ids(frame, copy=False)


def load_profiles() -> dict[str, dict]:
    sanitize_frames()
    if not PROFILES_PATH.exists():
        return {}
    try:
        raw = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    profiles = raw.get("profiles") if isinstance(raw, dict) else None
    if not isinstance(profiles, dict):
        return {}
    cleaned: dict[str, dict] = {}
    for profile_id, item in profiles.items():
        if not isinstance(item, dict):
            continue
        name = str(item.get("display_name", "")).strip()
        if not name:
            continue
        try:
            target = min(3, max(1, int(item.get("target_count", item.get("gift_count", 3)))))
        except (TypeError, ValueError):
            target = 3
        blocked = normalize_slots(item.get("blocked_slots", []))
        selected = [
            slot
            for slot in normalize_slots(item.get("selected_slots", []))
            if slot not in blocked
        ]
        cleaned[str(profile_id)] = {
            "display_name": name,
            "frame_id": str(item.get("frame_id", "")).strip(),
            "selected_slots": selected,
            "blocked_slots": blocked,
            "target_count": target,
            "enabled": bool(item.get("enabled", True)),
        }
    return cleaned


def save_profiles(profiles: dict[str, dict]) -> Path:
    PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"profiles": profiles}, ensure_ascii=False, indent=2) + "\n"
    PROFILES_PATH.write_text(text, encoding="utf-8")
    return PROFILES_PATH


def add_profile(
    name: str,
    gift_count: int = 3,
    frame: np.ndarray | None = None,
    selected_slots=None,
    blocked_slots=None,
) -> str:
    profiles = load_profiles()
    normalized = _normalize_name(name)
    existing_id = None
    for profile_id, item in profiles.items():
        if _normalize_name(item["display_name"]) == normalized:
            existing_id = profile_id
            break
    profile_id = existing_id or f"gift_{uuid.uuid4().hex[:10]}"
    existing = profiles.get(profile_id, {})
    frame_id = str(existing.get("frame_id", ""))
    if frame is not None:
        frame_id = profile_id
        save_frame(frame_id, frame)
        delete_avatar_frame(frame_id)
    slots = existing.get("selected_slots", []) if selected_slots is None else selected_slots
    blocked = existing.get("blocked_slots", []) if blocked_slots is None else blocked_slots
    blocked = normalize_slots(blocked)
    profiles[profile_id] = {
        "display_name": str(name).strip(),
        "frame_id": frame_id,
        "selected_slots": [slot for slot in normalize_slots(slots) if slot not in blocked],
        "blocked_slots": blocked,
        "target_count": min(3, max(1, int(gift_count))),
        "enabled": bool(existing.get("enabled", True)),
    }
    save_profiles(profiles)
    return profile_id


def delete_profile(profile_id: str) -> None:
    profiles = load_profiles()
    profile = profiles.pop(profile_id, None)
    if profile is None:
        return
    frame_id = str(profile.get("frame_id", "")).strip()
    if frame_id:
        try:
            _frame_path(frame_id).unlink(missing_ok=True)
        except OSError:
            pass
        delete_avatar_frame(frame_id)
    save_profiles(profiles)


def recapture_profile(
    profile_id: str,
    frame: np.ndarray,
    display_name: str | None = None,
    selected_slots=None,
    target_count=None,
    blocked_slots=None,
) -> str:
    profiles = load_profiles()
    profile = profiles.get(profile_id)
    if profile is None:
        raise KeyError(profile_id)
    if display_name is not None:
        profile["display_name"] = str(display_name).strip() or profile["display_name"]
    if selected_slots is not None:
        profile["selected_slots"] = normalize_slots(selected_slots)
    if target_count is not None:
        profile["target_count"] = min(3, max(1, int(target_count)))
    if blocked_slots is not None:
        blocked = normalize_slots(blocked_slots)
        profile["blocked_slots"] = blocked
        profile["selected_slots"] = [slot for slot in profile["selected_slots"] if slot not in blocked]
    profile["frame_id"] = profile_id
    save_frame(profile_id, frame)
    delete_avatar_frame(profile_id)
    profiles[profile_id] = profile
    save_profiles(profiles)
    return profile_id


def update_profile(
    profile_id: str,
    *,
    enabled=None,
    target_count=None,
    display_name=None,
    selected_slots=None,
) -> None:
    profiles = load_profiles()
    profile = profiles.get(profile_id)
    if profile is None:
        return
    if enabled is not None:
        profile["enabled"] = bool(enabled)
    if target_count is not None:
        profile["target_count"] = min(3, max(1, int(target_count)))
    if display_name is not None:
        profile["display_name"] = str(display_name).strip() or profile["display_name"]
    if selected_slots is not None:
        blocked = set(profile.get("blocked_slots", []))
        profile["selected_slots"] = [
            slot for slot in normalize_slots(selected_slots) if slot not in blocked
        ]
    save_profiles(profiles)


def find_profile(name: str, profiles: dict[str, dict] | None = None) -> tuple[str, dict] | None:
    profiles = profiles if profiles is not None else load_profiles()
    target = _normalize_name(name)
    if not target:
        return None
    for profile_id, item in profiles.items():
        stored = _normalize_name(item["display_name"])
        if stored and (stored == target or stored in target or target in stored):
            return profile_id, item
    return None
