"""蓝色星原（AP）· 启动游戏并点击「开始旅程」进入主界面。"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np
import win32api
import win32con
import win32gui

from ..capture import create_capture
from ..game_paths import find_ap_game_exe
from ..input import GameInput
from ..window import GameWindow, find_game_window
from .assets import ap_asset

# 上游插件通过 os.startfile 以该参数启动游戏本体，等效于从官网启动器进入。
AP_LAUNCH_ARGS = "-start=azurpromilia_launcher"
SCREEN = (1920, 1080)
LOGIN_TEMPLATE = ap_asset("templates", "login_setting_1920x1080_1825_466.png")
MAIN_TEMPLATE = ap_asset("templates", "char_button_1920x1080_1842_32.png")
CONFIRM_TEMPLATE = ap_asset("templates", "confirm_button_1920x1080_1161_659.png")
LOGIN_LANG_FILE = ap_asset("lang", "login.json")
# 上游 page_login 的底部空白点击区中心，对应标题画面的「开始旅程」。
LOGIN_CLICK = (0.500, 0.892)
LOGIN_THRESHOLD = 0.80
MAIN_THRESHOLD = 0.80
CONFIRM_THRESHOLD = 0.80
# 更新提示正文区域（归一化坐标）：「需要更新…游戏资源」/「检测到更新内容…」。
UPDATE_TEXT_REGION = (0.26, 0.44, 0.74, 0.57)
# 进入游戏后可能弹出的「获得」奖励弹窗（标题 + 底部「点击下方空白处关闭」）。
REWARD_TITLE_REGION = (0.42, 0.29, 0.58, 0.37)
REWARD_HINT_REGION = (0.36, 0.71, 0.64, 0.80)
REWARD_CLICK = (0.50, 0.85)
REWARD_PROBE_INTERVAL = 2.0
REWARD_CLICK_THROTTLE = 2.0
UPDATE_PROBE_INTERVAL = 2.0
UPDATE_CONFIRM_RETRY_INTERVAL = 5.0
# 更新期间不套用普通启动的短超时；用户仍可随时停止。
UPDATE_WAIT_SECONDS = 1800.0
# 游戏已在运行时，先观察一小段时间判断是否停在更新提示/登录标题，否则按原逻辑跳过启动。
EXISTING_WINDOW_GRACE_SECONDS = 8.0
CLICK_INTERVAL = 4.0
MAX_LOGIN_CLICKS = 3
WAIT_NOTICE_INTERVAL = 20.0
# 点击「开始旅程」后超过这段时间仍认不出主界面：再用 PrintWindow 画面兜底识别，
# 过更久仍认不出则保存诊断截图。
MAIN_FALLBACK_AFTER_SECONDS = 10.0
DIAG_SNAPSHOT_AFTER_SECONDS = 20.0

_FALLBACK_UPDATE_PATTERN = (
    r"需要更新.*游戏资源|游戏资源.*需要更新|检测到更新内容[，,]?游戏即将重启"
    r"|检测到游戏更新[，,]?(?:需要|请)重启游戏完成更新"
)
_UPDATE_PATTERNS: tuple[re.Pattern[str], ...] | None = None

_TEMPLATE_CACHE: dict[Path, np.ndarray | None] = {}


def _template(path: Path) -> np.ndarray | None:
    if path not in _TEMPLATE_CACHE:
        try:
            _TEMPLATE_CACHE[path] = cv2.imread(str(path))
        except Exception:
            _TEMPLATE_CACHE[path] = None
    return _TEMPLATE_CACHE[path]


def _template_score(frame: np.ndarray, path: Path, *, gray: bool = False) -> float:
    template = _template(path)
    if frame is None or template is None or template.size == 0:
        return 0.0
    if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
        return 0.0
    try:
        if gray:
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
    except cv2.error:
        return 0.0
    return float(result.max())


def _main_score(frame: np.ndarray | None) -> float:
    """家园光照会改变角色按钮的底色。与引擎 page_main 一致，按灰度复核右上角。"""
    if frame is None:
        return 0.0
    # 截图已归一到 1920×1080，给按钮 (1842, 32) 留出 HUD 偏移余量。
    region = frame[10:88, 1810:1900]
    score = _template_score(region, MAIN_TEMPLATE)
    if score >= MAIN_THRESHOLD:
        return score
    return max(score, _template_score(region, MAIN_TEMPLATE, gray=True))


def _template_center(
    frame: np.ndarray, path: Path, threshold: float
) -> tuple[float, float] | None:
    """返回模板命中的中心像素坐标，未达到阈值时返回 None。"""
    template = _template(path)
    if frame is None or template is None or template.size == 0:
        return None
    if template.shape[0] > frame.shape[0] or template.shape[1] > frame.shape[1]:
        return None
    try:
        result = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
    except cv2.error:
        return None
    _, max_val, _, max_loc = cv2.minMaxLoc(result)
    if max_val < threshold:
        return None
    height, width = template.shape[:2]
    return max_loc[0] + width / 2.0, max_loc[1] + height / 2.0


def _update_patterns() -> tuple[re.Pattern[str], ...]:
    """复用上游 login.json 的多语言「资源更新」提示文案正则。"""
    global _UPDATE_PATTERNS
    if _UPDATE_PATTERNS is not None:
        return _UPDATE_PATTERNS
    patterns: list[re.Pattern[str]] = []
    try:
        data = json.loads(LOGIN_LANG_FILE.read_text(encoding="utf-8"))
        for spec in (data.get("resource_update") or {}).values():
            pattern = str((spec or {}).get("pattern") or "").strip()
            if pattern:
                patterns.append(re.compile(pattern))
    except Exception:
        patterns = []
    if not patterns:
        patterns = [re.compile(_FALLBACK_UPDATE_PATTERN)]
    _UPDATE_PATTERNS = tuple(patterns)
    return _UPDATE_PATTERNS


def is_resource_update_text(text: str) -> bool:
    normalized = "".join(str(text or "").split())
    return bool(normalized) and any(
        pattern.search(normalized) for pattern in _update_patterns()
    )


def _crop_region(frame: np.ndarray, region: tuple[float, float, float, float]) -> np.ndarray:
    height, width = frame.shape[:2]
    left, top, right, bottom = region
    return frame[int(height * top):int(height * bottom), int(width * left):int(width * right)]


def body_update_text(frame: np.ndarray, ocr) -> str:
    """OCR 弹窗正文；只有正文明确是游戏资源更新时才允许点击「确定」。"""
    if frame is None or ocr is None:
        return ""
    try:
        texts = ocr.texts(_crop_region(frame, UPDATE_TEXT_REGION))
    except Exception:
        return ""
    return "".join(str(text) for text in (texts or ()))


def find_resource_update_prompt(
    frame: np.ndarray, ocr
) -> tuple[float, float, str] | None:
    """检测「需要更新游戏资源」提示，返回确认按钮中心像素坐标与正文。"""
    center = _template_center(frame, CONFIRM_TEMPLATE, CONFIRM_THRESHOLD)
    if center is None:
        return None
    text = body_update_text(frame, ocr)
    if not is_resource_update_text(text):
        return None
    return center[0], center[1], text


def _region_text(frame: np.ndarray, ocr, region: tuple[float, float, float, float]) -> str:
    if frame is None or ocr is None:
        return ""
    try:
        texts = ocr.texts(_crop_region(frame, region))
    except Exception:
        return ""
    return "".join(str(text) for text in (texts or ()))


def is_reward_overlay_text(title: str, hint: str) -> bool:
    title = "".join(str(title or "").split())
    hint = "".join(str(hint or "").split())
    return "获得" in title and ("点击下方空白处关闭" in hint or ("空白处" in hint and "关闭" in hint))


def find_reward_overlay(frame: np.ndarray, ocr) -> bool:
    """检测「获得」奖励弹窗：标题正文与底部关闭提示双重核对，避免误点加载画面。"""
    if frame is None or ocr is None:
        return False
    title = _region_text(frame, ocr, REWARD_TITLE_REGION)
    if "获得" not in "".join(title.split()):
        return False
    return is_reward_overlay_text(title, _region_text(frame, ocr, REWARD_HINT_REGION))


def _dismiss_reward_overlay(window: GameWindow, on_log: Callable[[str], None]) -> bool:
    if _click_norm(window, REWARD_CLICK[0], REWARD_CLICK[1], on_log, down_time=0.05):
        on_log("检测到「获得」奖励弹窗，已点击空白处关闭。")
        return True
    return False


def _focus_window(window: GameWindow) -> bool:
    try:
        if win32gui.IsIconic(window.hwnd):
            win32gui.ShowWindow(window.hwnd, win32con.SW_RESTORE)
            time.sleep(0.2)
        if win32gui.GetForegroundWindow() == window.hwnd:
            return True
        # 模拟一次 Alt 键松开，解除前台锁定后再置前。
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32gui.SetForegroundWindow(window.hwnd)
        time.sleep(0.25)
        return win32gui.GetForegroundWindow() == window.hwnd
    except Exception:
        return False


def _start_game(exe: str, on_log: Callable[[str], None]) -> bool:
    try:
        os.startfile(exe, "open", AP_LAUNCH_ARGS, str(Path(exe).parent))
        return True
    except Exception as exc:  # noqa: BLE001 - surfaced to the task log
        on_log(f"启动蓝色星原失败：{exc}")
        return False


def _click_norm(
    window: GameWindow,
    x_ratio: float,
    y_ratio: float,
    on_log: Callable[[str], None],
    down_time: float = 0.12,
) -> bool:
    if not _focus_window(window):
        on_log("提示：未能把蓝色星原窗口置前，仍尝试点击。")
    try:
        game_input = GameInput(window.hwnd, window.client_rect, use_foreground=True)
        game_input.click_norm(x_ratio, y_ratio, down_time=down_time)
        return True
    except Exception as exc:  # noqa: BLE001 - click failure is retried on the next frame
        on_log(f"点击蓝色星原窗口失败：{exc}")
        return False


def _click_start_journey(window: GameWindow, on_log: Callable[[str], None]) -> None:
    if _click_norm(window, LOGIN_CLICK[0], LOGIN_CLICK[1], on_log):
        on_log("已点击「开始旅程」，等待进入游戏…")


def _click_update_confirm(
    window: GameWindow,
    center: tuple[float, float],
    frame_shape,
    on_log: Callable[[str], None],
) -> bool:
    height, width = frame_shape[:2]
    if not width or not height:
        return False
    if _click_norm(
        window, center[0] / width, center[1] / height, on_log, down_time=0.05
    ):
        on_log("已点击「确定」，等待蓝色星原完成更新…")
        return True
    return False


def _save_wait_snapshot(frame, main_score: float, on_log: Callable[[str], None]) -> None:
    """等待主界面太久时保存一张当前画面，便于排查启动识别问题。"""
    try:
        from ..paths import LOG_DIR

        folder = LOG_DIR / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"ap_launcher_wait_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
        if cv2.imwrite(str(path), frame):
            on_log(
                f"等待主界面超过 {int(DIAG_SNAPSHOT_AFTER_SECONDS)} 秒，已保存当前画面：{path}"
                f"（主界面匹配 {main_score:.2f}）"
            )
    except Exception as exc:  # noqa: BLE001 - diagnostics are best effort
        on_log(f"保存等待画面失败：{exc}")


def _grab_frame(window: GameWindow, *, prefer_wgc: bool):
    """开一个一次性截图会话抓一帧后立即关闭，返回 BGR 画面或 None。

    与鸣潮启动器一致：不长期持有同一个 WGC 会话（游戏切场景/改窗口大小后旧会话
    可能停在旧画面或不再出帧）。全黑帧按无效处理，由调用方换另一种截图方式再试。
    """
    capture = None
    try:
        capture, _backend = create_capture(window, screen=SCREEN, prefer_wgc=prefer_wgc)
        frame = capture.grab()
    except Exception:
        frame = None
    finally:
        if capture is not None:
            try:
                capture.close()
            except Exception:
                pass
    if frame is None or not getattr(frame, "size", 0):
        return None
    if float(frame.mean()) < 2.0:
        return None
    return frame


def launch_ap(
    on_log: Callable[[str], None],
    stop_event: threading.Event,
    timeout: float = 240.0,
    *, on_update: Callable[[], None] | None = None,
    on_frame: Callable[[np.ndarray], None] | None = None,
) -> bool:
    """把蓝色星原带到主界面：启动游戏、确认资源更新、点击「开始旅程」。"""
    window = find_game_window("ap")
    already_running = window is not None
    deadline = time.monotonic() + max(60.0, float(timeout))
    if already_running:
        on_log("蓝色星原已在运行，正在检查游戏更新与登录状态…")
    else:
        exe = find_ap_game_exe()
        if not exe:
            on_log("未找到蓝色星原游戏程序，请在 config/game_paths.json 填写 ap 路径。")
            return False
        on_log(f"正在启动蓝色星原：{exe}")
        if not _start_game(exe, on_log):
            return False

        window = None
        last_notice = 0.0
        while time.monotonic() < deadline:
            if stop_event.is_set():
                on_log("已停止启动蓝色星原。")
                return False
            window = find_game_window("ap")
            if window is not None:
                break
            now = time.monotonic()
            if now - last_notice >= WAIT_NOTICE_INTERVAL:
                on_log("正在等待蓝色星原窗口出现…")
                last_notice = now
            stop_event.wait(0.5)
        if window is None:
            on_log("等待蓝色星原窗口超时，请确认游戏是否已启动。")
            return False
        on_log(f"蓝色星原窗口已出现：{window.title or 'AzurPromilia'}")

    title_seen = False
    first_click = last_click = last_probe = None
    login_clicks = 0
    previous_title = None
    last_notice = time.monotonic()
    update_started = False
    last_update_text = ""
    last_update_click = 0.0
    last_update_probe = None
    last_valid = None
    ocr = None
    ocr_error_logged = False
    existing_unknown_since = time.monotonic() if already_running else None
    diag_saved = False
    previous_thumb = None
    last_reward_probe = 0.0
    last_reward_click = 0.0

    def ensure_ocr():
        nonlocal ocr, ocr_error_logged
        if ocr is None and not ocr_error_logged:
            try:
                from ..ocr import TextRecognizer

                ocr = TextRecognizer()
            except Exception as exc:  # noqa: BLE001 - OCR is optional for launch
                ocr_error_logged = True
                on_log(f"提示：文字识别不可用，无法自动识别游戏更新或奖励弹窗：{exc}")
        return ocr

    while time.monotonic() < deadline:
        if stop_event.is_set():
            on_log("已停止启动蓝色星原。")
            return False
        current = find_game_window("ap")
        if current is None:
            if already_running and not update_started and not title_seen:
                on_log("蓝色星原窗口已关闭。")
                return False
            stop_event.wait(0.4)
            continue
        window = current
        # 每一轮都用新的截图会话现抓一帧（WGC，无效或全黑时换 PrintWindow）。
        frame = _grab_frame(window, prefer_wgc=True)
        primary = frame is not None
        if not primary:
            frame = _grab_frame(window, prefer_wgc=False)
        now = time.monotonic()
        if frame is not None and on_frame is not None:
            on_frame(frame)
        main_score = _main_score(frame)
        if frame is not None:
            last_valid = (frame, main_score, now, "首选" if primary else "备用")
        if frame is not None and main_score >= MAIN_THRESHOLD:
            on_log("蓝色星原已进入主界面，可以开始执行每日任务。")
            return True
        # 首次点击决定何时切换采集和保存诊断。重试不推迟这两个时刻。
        fallback = None
        elapsed = now - first_click if first_click is not None else 0.0
        if (first_click is not None and elapsed >= MAIN_FALLBACK_AFTER_SECONDS
                and (last_probe is None or now - last_probe >= CLICK_INTERVAL)):
            last_probe = now
            if primary:
                fallback = _grab_frame(window, prefer_wgc=False)
                if fallback is not None:
                    if on_frame is not None:
                        on_frame(fallback)
                    backup_score = _main_score(fallback)
                    last_valid = (fallback, backup_score, time.monotonic(), "备用")
                    if backup_score >= MAIN_THRESHOLD:
                        on_log("蓝色星原备用采集确认已进入主界面，可以开始执行每日任务。")
                        return True
        if stop_event.is_set():
            return False
        if first_click is not None and not diag_saved and elapsed >= DIAG_SNAPSHOT_AFTER_SECONDS:
            diag_saved = True
            if last_valid is not None:
                image, score, captured, source = last_valid
                on_log(f"蓝色星原等待主界面 {elapsed:.1f} 秒，已尝试进入 {login_clicks} 次。"
                       f"最近有效帧来自{source}采集，距今 {time.monotonic() - captured:.1f} 秒，主界面匹配 {score:.2f}。")
                _save_wait_snapshot(image, score, on_log)
        if frame is None:
            stop_event.wait(0.4)
            continue
        thumb = None
        if isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.size:
            try:
                thumb = cv2.resize(
                    cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA
                )
            except cv2.error:
                thumb = None
        still = (
            thumb is not None and previous_thumb is not None
            and float(cv2.absdiff(thumb, previous_thumb).mean()) < 1.5
        )
        previous_thumb = thumb

        # 每帧检查确认按钮，只有较慢的正文 OCR 需要限频。弹窗未核实时禁止点下层标题。
        confirm = _template_center(frame, CONFIRM_TEMPLATE, CONFIRM_THRESHOLD)
        if confirm is not None:
            if last_update_probe is not None and now - last_update_probe < UPDATE_PROBE_INTERVAL:
                stop_event.wait(0.4)
                continue
            last_update_probe = now
            detector = ensure_ocr()
            prompt = find_resource_update_prompt(frame, detector) if detector is not None else None
            if prompt is not None:
                center_x, center_y, body_text = prompt
                existing_unknown_since = None
                if not update_started:
                    deadline = max(deadline, time.monotonic() + UPDATE_WAIT_SECONDS)
                    if on_update is not None:
                        on_update()
                if not update_started or body_text != last_update_text:
                    update_started = True
                    last_update_text = body_text
                    on_log(f"检测到蓝色星原游戏更新提示：{body_text}")
                if (
                    last_update_click <= 0.0
                    or time.monotonic() - last_update_click >= UPDATE_CONFIRM_RETRY_INTERVAL
                ):
                    if not stop_event.is_set() and _click_update_confirm(
                        window, (center_x, center_y), frame.shape, on_log
                    ):
                        title_seen = False
                        first_click = last_click = last_probe = previous_title = None
                        login_clicks = 0
                        diag_saved = False
                    last_update_click = time.monotonic()
                stop_event.wait(0.4)
                continue

        if _template_score(frame, LOGIN_TEMPLATE) >= LOGIN_THRESHOLD:
            if not title_seen:
                on_log("检测到「开始旅程」标题界面，准备点击进入游戏。")
                title_seen = True
                existing_unknown_since = None
            # 旧帧、备用画面缺失或两路判断不同都只观察，不再次点击。
            retry = (
                login_clicks < MAX_LOGIN_CLICKS and fallback is not None
                and last_click is not None and now - last_click >= CLICK_INTERVAL
                and not np.array_equal(frame, previous_title)
                and _template_score(fallback, LOGIN_TEMPLATE) >= LOGIN_THRESHOLD
                and _template_center(fallback, CONFIRM_TEMPLATE, CONFIRM_THRESHOLD) is None
            )
            if (first_click is None or retry) and confirm is None and not stop_event.is_set():
                _click_start_journey(window, on_log)
                first_click = now if first_click is None else first_click
                last_click = now
                login_clicks += 1
                previous_title = frame.copy() if isinstance(frame, np.ndarray) else frame
                if login_clicks == MAX_LOGIN_CLICKS:
                    on_log("蓝色星原进入尝试次数已达上限，仅等待主界面确认。")
            stop_event.wait(0.4)
            continue

        # 进入游戏后可能弹出「获得」奖励弹窗挡住主界面：画面静止时限频 OCR 核对并点空白处关闭。
        if (
            still
            and (already_running or title_seen or first_click is not None)
            and now - last_reward_probe >= REWARD_PROBE_INTERVAL
            and now - last_reward_click >= REWARD_CLICK_THROTTLE
        ):
            detector = ensure_ocr()
            last_reward_probe = now
            if detector is not None:
                if find_reward_overlay(frame, detector):
                    if not stop_event.is_set() and _dismiss_reward_overlay(window, on_log):
                        last_reward_click = time.monotonic()
                        existing_unknown_since = None
                        previous_thumb = None
                        stop_event.wait(0.4)
                        continue

        if (
            existing_unknown_since is not None
            and not update_started
            and not title_seen
            and now - existing_unknown_since >= EXISTING_WINDOW_GRACE_SECONDS
        ):
            on_log("蓝色星原已在运行，跳过启动。")
            return True

        if now - last_notice >= WAIT_NOTICE_INTERVAL:
            if update_started:
                on_log(f"正在等待蓝色星原完成更新并进入登录界面…（主界面匹配 {main_score:.2f}）")
            else:
                on_log(f"正在等待蓝色星原登录界面出现…（主界面匹配 {main_score:.2f}）")
            last_notice = now
        stop_event.wait(0.4)
    if update_started:
        on_log("等待蓝色星原更新并进入主界面超时，请确认游戏是否已完成更新。")
    else:
        on_log("等待蓝色星原进入主界面超时，请确认游戏是否正常加载。")
    return False
