"""事件取证：低帧率画面环形缓冲 + 失败现场的短片与关键帧。

测试页（以及后续按需开启的常规运行）在后台按 4 fps 左右抓取游戏窗口，只把最近
``before + after`` 秒的 640×360 JPEG 帧留在内存里。出现错误、警告、待核验或用户停止
等事件时，才把「事件前 + 事件后」写成一段 MP4 和动作前 / 事件时刻 / 超时三张关键帧，
并写入 ``evidence.json``。正常情况下不产生任何视频文件，开销只有低分辨率抓图。
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

DEFAULT_BEFORE = 8.0
DEFAULT_AFTER = 3.0
DEFAULT_FPS = 4.0
DEFAULT_SIZE = (640, 360)
DEFAULT_MAX_EVENTS = 6
DEFAULT_JPEG_QUALITY = 72
# 依次尝试：Windows Media Foundation 的 H.264（avc1，浏览器可播放且不依赖
# OpenH264 库）、OpenCV 默认后端、FFmpeg 的 mp4v（保底，任何环境都能写）。
_CLIP_ATTEMPTS: tuple[tuple[str, int], ...] = (
    ("avc1", getattr(cv2, "CAP_MSMF", cv2.CAP_ANY)),
    ("avc1", cv2.CAP_ANY),
    ("mp4v", cv2.CAP_FFMPEG),
    ("mp4v", cv2.CAP_ANY),
)


def _event_folder_name(index: int) -> str:
    return f"e{index:02d}"


class ClipRing:
    """线程安全的低分辨率帧环：按 ``fps`` 节流，只保留最近若干秒。"""

    def __init__(
        self,
        *,
        before: float = DEFAULT_BEFORE,
        after: float = DEFAULT_AFTER,
        fps: float = DEFAULT_FPS,
        size: tuple[int, int] = DEFAULT_SIZE,
        quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        self.before = max(0.5, float(before))
        self.after = max(0.0, float(after))
        self.fps = max(1.0, float(fps))
        self.size = (int(size[0]), int(size[1]))
        self.quality = int(quality)
        self._frames: deque[tuple[float, bytes]] = deque()
        self._last_at: float | None = None
        self._lock = threading.Lock()

    @property
    def keep_seconds(self) -> float:
        return self.before + self.after + 1.0

    @property
    def frame_count(self) -> int:
        with self._lock:
            return len(self._frames)

    def push(self, frame, now: float | None = None) -> bool:
        if frame is None:
            return False
        when = time.time() if now is None else float(now)
        with self._lock:
            if self._last_at is not None and when - self._last_at < (1.0 / self.fps) - 1e-6:
                return False
        try:
            image = np.asarray(frame)
            if image.ndim == 2:
                image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
            if image.ndim != 3 or image.shape[0] < 8 or image.shape[1] < 8:
                return False
            if image.shape[2] > 3:
                image = image[:, :, :3]
            if (image.shape[1], image.shape[0]) != self.size:
                image = cv2.resize(image, self.size, interpolation=cv2.INTER_AREA)
            ok, buffer = cv2.imencode(
                ".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), self.quality]
            )
            if not ok:
                return False
            data = buffer.tobytes()
        except Exception:
            return False
        with self._lock:
            self._last_at = when
            self._frames.append((when, data))
            cutoff = when - self.keep_seconds
            while self._frames and self._frames[0][0] < cutoff:
                self._frames.popleft()
        return True

    def snapshot(
        self, start: float | None = None, end: float | None = None
    ) -> list[tuple[float, bytes]]:
        with self._lock:
            frames = list(self._frames)
        return [
            (when, data)
            for when, data in frames
            if (start is None or when >= start) and (end is None or when <= end)
        ]

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
            self._last_at = None


def write_clip(
    path: str | Path,
    frames: list[tuple[float, bytes]],
    *,
    fps: float = DEFAULT_FPS,
) -> bool:
    """把按时间排序的 JPEG 帧写成 MP4；优先 H.264（avc1），失败回退 mp4v。"""
    if len(frames) < 2:
        return False
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    first = cv2.imdecode(np.frombuffer(frames[0][1], np.uint8), cv2.IMREAD_COLOR)
    if first is None:
        return False
    height, width = first.shape[:2]
    for codec, api in _CLIP_ATTEMPTS:
        writer = None
        try:
            try:
                writer = cv2.VideoWriter(
                    str(target), api, cv2.VideoWriter_fourcc(*codec), float(fps), (width, height)
                )
            except TypeError:
                writer = cv2.VideoWriter(
                    str(target), cv2.VideoWriter_fourcc(*codec), float(fps), (width, height)
                )
            if not writer.isOpened():
                writer.release()
                continue
            for _when, data in frames:
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if image is None:
                    continue
                if image.shape[:2] != (height, width):
                    image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
                writer.write(image)
            writer.release()
            writer = None
            if target.is_file() and target.stat().st_size > 0:
                return True
        except Exception:
            if writer is not None:
                try:
                    writer.release()
                except Exception:
                    pass
    try:
        target.unlink(missing_ok=True)
    except OSError:
        pass
    return False


def _nearest(
    frames: list[tuple[float, bytes]], target: float, fallback: int
) -> tuple[float, bytes] | None:
    if not frames:
        return None
    return min(frames, key=lambda item: abs(item[0] - target)) if fallback else frames[0]


class EvidenceRecorder:
    """后台环形取证器：``note()`` 触发事件短片与关键帧落盘。

    ``frame_source`` 是无参可调用对象，返回 BGR 帧或 None；``clock`` 与
    ``clip_writer`` 可注入，便于离线测试。
    """

    def __init__(
        self,
        root: str | Path,
        *,
        label: str = "",
        game_key: str = "",
        frame_source=None,
        before: float = DEFAULT_BEFORE,
        after: float = DEFAULT_AFTER,
        fps: float = DEFAULT_FPS,
        size: tuple[int, int] = DEFAULT_SIZE,
        max_events: int = DEFAULT_MAX_EVENTS,
        clock=time.time,
        clip_writer=write_clip,
    ) -> None:
        self.root = Path(root)
        self.label = str(label or "")
        self.game_key = str(game_key or "")
        self.frame_source = frame_source
        self.before = max(0.5, float(before))
        self.after = max(0.0, float(after))
        self.fps = max(1.0, float(fps))
        self.max_events = max(1, int(max_events))
        self._clock = clock
        self._clip_writer = clip_writer
        self.ring = ClipRing(before=self.before, after=self.after, fps=self.fps, size=size)
        self._lock = threading.RLock()
        self._pending: list[dict] = []
        self._accepted = 0
        self._events: list[dict] = []
        self._started = False
        self._stopped = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_epoch = 0.0
        self._started_text = ""
        self._last_note: dict[tuple[str, str], float] = {}

    # ---------------------------------------------------------------- control
    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stopped = False
            self._started_epoch = float(self._clock())
            self._started_text = time.strftime("%Y-%m-%d %H:%M:%S")
        self.root.mkdir(parents=True, exist_ok=True)
        self._write_index()
        self._thread = threading.Thread(
            target=self._loop, name="garden-evidence", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 6.0) -> dict:
        with self._lock:
            if not self._started or self._stopped:
                return self.summary()
            self._stopped = True
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
        # 超时后由采样线程完成编码和关闭，避免同时关闭帧源或覆盖较新的索引。
        return self.summary()

    def note(self, kind: str, message: str, context: dict | None = None) -> bool:
        """登记一个取证事件；同名事件 1.5 秒内合并，超过上限后忽略。"""
        text = str(message or "").strip()
        if not text:
            return False
        label = str(kind or "事件").strip() or "事件"
        now = float(self._clock())
        key = (label, text[:180])
        with self._lock:
            if not self._started or self._stopped:
                return False
            if self._accepted >= self.max_events:
                return False
            last = self._last_note.get(key)
            if last is not None and now - last < 1.5:
                return False
            self._accepted += 1
            self._last_note[key] = now
            self._pending.append(
                {
                    "kind": label,
                    "message": text[:600],
                    "at": now,
                    "context": dict(context or {}),
                }
            )
        return True

    # ------------------------------------------------------------------ loop
    def _loop(self) -> None:
        interval = 1.0 / self.fps
        try:
            while True:
                self._sample()
                self._flush(float(self._clock()), final=False)
                if self._stop.wait(interval):
                    break
            self._sample()
            self._flush(float(self._clock()), final=True)
        finally:
            close = getattr(self.frame_source, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

    def _sample(self) -> None:
        source = self.frame_source
        if source is None:
            return
        try:
            frame = source()
        except Exception:
            return
        if frame is not None:
            self.ring.push(frame, float(self._clock()))

    def _flush(self, now: float, *, final: bool = False) -> None:
        with self._lock:
            due = [
                item
                for item in self._pending
                if final or now >= item["at"] + self.after
            ]
            self._pending = [item for item in self._pending if item not in due]
        for item in due:
            self._write_event(item, now, final=final)

    def _write_event(self, item: dict, now: float, *, final: bool) -> None:
        at = float(item["at"])
        end = max(at, now if final else at + self.after)
        frames = self.ring.snapshot(at - self.before, end)
        with self._lock:
            index = len(self._events) + 1
            folder = _event_folder_name(index)
        event_dir = self.root / folder
        event_dir.mkdir(parents=True, exist_ok=True)
        keyframes: dict[str, str] = {}
        if frames:
            picks = {
                "before": _nearest(frames, at - min(0.5, self.before), 1),
                "event": _nearest(frames, at, 1),
                "after": _nearest(frames, frames[-1][0], 1),
            }
            for role, picked in picks.items():
                if picked is None:
                    continue
                name = f"frame_{role}.jpg"
                try:
                    (event_dir / name).write_bytes(picked[1])
                    keyframes[role] = f"{folder}/{name}"
                except OSError:
                    continue
        event = {
            "id": folder,
            "kind": item["kind"],
            "message": item["message"],
            "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)),
            "offset_seconds": round(max(0.0, at - self._started_epoch), 2),
            "frames": keyframes,
            "clip": "",
            "frame_times": [
                round(max(0.0, when - at), 2) for when, _data in frames
            ],
            "context": item.get("context") or {},
        }
        with self._lock:
            self._events.append(event)
        # 编码器首次加载耗时不确定。先发布可独立使用的关键帧，再补短片。
        self._write_index()
        if len(frames) >= 2:
            try:
                written = self._clip_writer(event_dir / "clip.mp4", frames, fps=self.fps)
            except Exception:
                return
            if written:
                with self._lock:
                    event["clip"] = f"{folder}/clip.mp4"
                self._write_index()

    # ----------------------------------------------------------------- output
    def _write_index(self) -> None:
        payload = {
            "schema": 1,
            "label": self.label,
            "game_key": self.game_key,
            "started_at": self._started_text,
            "before_seconds": self.before,
            "after_seconds": self.after,
            "fps": self.fps,
            "events": self.events(),
        }
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / "evidence.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    def events(self) -> list[dict]:
        with self._lock:
            return [json.loads(json.dumps(item, ensure_ascii=False)) for item in self._events]

    def summary(self) -> dict:
        events = self.events()
        return {
            "dir": str(self.root),
            "events": events,
            "clips": sum(1 for item in events if item.get("clip")),
            "index": str(self.root / "evidence.json"),
            "before": self.before,
            "after": self.after,
            "fps": self.fps,
        }


class WindowFrameSource:
    """按游戏 key 懒创建截图会话的帧源；窗口不存在时返回 None。

    子会话里鸣潮窗口用 WGC（windows_capture）可能一直拿到黑帧或超时，而同一
    进程里引擎自带的 WGC 正常。连续失败多次时切换到另一种
    截图方式（WGC ↔ PrintWindow）再试，避免整场报告没有画面证据。
    """

    FAILURES_BEFORE_SWITCH = 3

    def __init__(self, game_key: str, *, prefer_wgc: bool = True) -> None:
        self.game_key = str(game_key)
        self.prefer_wgc = bool(prefer_wgc)
        self.last_error = ''
        self._capture = None
        self._backend = ""
        self._hwnd = None
        self._game = None
        self._lock = threading.Lock()
        self._cached = None
        self._cached_at = 0.0
        self._failures = 0

    def __call__(self):
        from .capture import create_capture
        from .games import get_game
        from .window import find_game_window

        try:
            window = find_game_window(self.game_key)
        except Exception:
            window = None
        if window is None or not getattr(window, "valid", True):
            self.last_error = "未找到游戏窗口"
            self.close()
            return None
        if self._capture is None or self._hwnd != window.hwnd:
            self.close()
            try:
                self._game = get_game(self.game_key)
                capture, backend = create_capture(
                    window, self._game.screen, prefer_wgc=self.prefer_wgc
                )
            except Exception as exc:
                self.last_error = f"初始化截图失败（{type(exc).__name__}）"
                self.close()
                return None
            self._capture = capture
            self._backend = str(backend or "")
            self._hwnd = window.hwnd
            self._failures = 0
        capture = self._capture
        if capture is None:
            return None
        try:
            frame = capture.grab()
        except Exception as exc:
            self.last_error = f'截图失败（{type(exc).__name__}）'
            self.prefer_wgc = self._backend != "WGC"
            self.close()
            return None
        if (
            frame is None
            or getattr(frame, "size", 0) == 0
            or getattr(capture, "last_black_frame", False)
        ):
            self.last_error = "检测到黑帧" if getattr(capture, "last_black_frame", False) else "未收到有效画面"
            self._clear_cache()
            self._failures += 1
            if self._failures >= self.FAILURES_BEFORE_SWITCH:
                # 这种截图方式一直没给出有效画面：换另一种再试（WGC ↔ PrintWindow）。
                self.prefer_wgc = self._backend != "WGC"
                self.close()
            return None
        self.last_error = ""
        self._failures = 0
        with self._lock:
            if self._capture is capture:
                self._cached = frame
                self._cached_at = time.monotonic()
        return frame

    def latest_frame(self, max_age: float = 0.75):
        with self._lock:
            if self._cached is None:
                return None
            if time.monotonic() - self._cached_at > max_age:
                return None
            frame = self._cached
        return frame.copy()

    def _clear_cache(self) -> None:
        with self._lock:
            self._cached = None
            self._cached_at = 0.0

    def close(self) -> None:
        with self._lock:
            capture = self._capture
            self._capture = None
            self._hwnd = None
            self._cached = None
            self._cached_at = 0.0
        if capture is not None:
            try:
                capture.close()
            except Exception:
                pass


def now_text(epoch: float | None = None) -> str:
    return datetime.fromtimestamp(epoch if epoch is not None else time.time()).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
