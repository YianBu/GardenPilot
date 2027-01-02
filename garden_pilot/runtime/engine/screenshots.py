"""Capture annotations and write engine evidence without blocking the task loop."""

from copy import copy
from dataclasses import dataclass
from datetime import datetime
import logging
import os
from pathlib import Path, PureWindowsPath
from queue import Full, Queue
import re
from tempfile import NamedTemporaryFile
from threading import Lock, RLock, Thread, current_thread
from time import monotonic, time

import cv2
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QObject

from gpcore.core.events import communicate
from gpcore.util.blur import apply_blur_areas, get_blur_algorithm


_log = logging.getLogger("gpcore.screenshot")
_EVIDENCE_NAME = re.compile(r"gp-\d{2}-\d{2}-\d{2}\.\d{6}.*(?:\.png|_boxes\.json)$", re.IGNORECASE)
_MAX_BYTES = 300 * 1024 * 1024
_MAX_AGE = 7 * 86400
_EXPIRED_AFTER = 4
_LIMIT = 16


def get_current_time_formatted():
    return datetime.now().strftime("%H-%M-%S.%f")


def _safe_name(name):
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")
    return clean[:120] or "截图"


def screenshot_file_stem(name=None):
    stamp = f"gp-{get_current_time_formatted()}"
    return stamp if not name else f"{stamp}_{_safe_name(name)}"


def _location(root, name):
    relative = PureWindowsPath(str(name or "截图"))
    if relative.root or relative.drive or ".." in relative.parts or not relative.name:
        raise ValueError("截图路径必须位于配置的截图目录内")
    root = Path(root).resolve()
    main = root.joinpath(*relative.parts[:-1]).resolve()
    if not main.is_relative_to(root):
        raise ValueError("截图目录不可指向配置目录以外的位置")
    return main, relative.name


def _default_font():
    windows = os.environ.get("WINDIR")
    if windows:
        for name in ("msyh.ttc", "msyh.ttf", "simsun.ttc", "arial.ttf"):
            try:
                return ImageFont.truetype(str(Path(windows) / "Fonts" / name), 30)
            except OSError:
                continue
    return ImageFont.load_default()


def _prune(root, *, clear=False):
    if not root or not Path(root).is_dir():
        return
    root = Path(root)
    captures = []
    for directory, folders, names in os.walk(root, followlinks=False):
        parent = Path(directory)
        folders[:] = [name for name in folders if not (parent / name).is_symlink()
                      and not (parent / name).is_junction()]
        for name in names:
            if not _EVIDENCE_NAME.fullmatch(name):
                continue
            path = parent / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                status = path.stat()
            except OSError:
                continue
            captures.append((status.st_mtime, status.st_size, path))
    size = sum(row[1] for row in captures)
    cutoff = time() - _MAX_AGE
    for modified, length, path in sorted(captures):
        if clear or modified < cutoff or size > _MAX_BYTES:
            try:
                path.unlink()
            except OSError:
                _log.debug("未能清理旧的运行截图", exc_info=True)
            else:
                size -= length


@dataclass(frozen=True)
class _Capture:
    frame: object
    boxes: dict
    folder: Path
    stem: str
    annotate: bool
    frame_box: object


class Screenshot(QObject):
    """Per-engine screenshot writer with the existing event and sidecar hooks."""

    def __init__(self, exit_event, debug, *, config=None, global_config=None):
        super().__init__()
        from gpcore import og

        self._config = config if config is not None else (og.config or {})
        self._global_config = global_config if global_config is not None else getattr(og, "global_config", None)
        self.exit_event = exit_event
        self.debug = debug
        self.ui_dict = {}
        self._boxes_lock = RLock()
        self._submit_lock = Lock()
        self._closed = False
        self._font = None
        self.color_map = {
            "red": (255, 60, 60, 255), "green": (60, 255, 60, 255), "blue": (60, 60, 255, 255),
        }
        folder = self._config.get("screenshots_folder")
        click_folder = self._config.get("click_screenshots_folder")
        self.screenshot_folder = str(Path(folder or "screenshots").resolve())
        self.click_screenshot_folder = str(Path(click_folder).resolve()) if click_folder else None
        self.screenshot_folder_configured = bool(folder)
        self._retention_enabled = (os.environ.get("GARDENPILOT_DISABLE_SCREENSHOT_RETENTION") != "1"
                                   and self._config.get("screenshot_retention", True))
        self.task_queue = Queue(maxsize=_LIMIT)
        self._signals = ((communicate.draw_box, self.draw_box), (communicate.clear_box, self.clear_box),
                         (communicate.screenshot, self.screenshot))
        for signal, callback in self._signals:
            signal.connect(callback)
        self.thread = Thread(target=self._worker, name="EngineScreenshots", daemon=True)
        exit_event.bind_stop(self)
        self.thread.start()

    def disconnect(self):
        for signal, callback in self._signals:
            signal.disconnect(callback)
        self._signals = ()
        self.stop()
        self.exit_event.unbind_stop(self)
        if self.thread is not current_thread() and self.thread.is_alive():
            self.thread.join(timeout=2)

    def stop(self):
        with self._submit_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.task_queue.put_nowait(None)
            except Full:
                # The worker will drain the accepted jobs and observe the closed flag.
                pass

    def screenshot(self, frame, name, show_box, frame_box):
        if frame is not None:
            self.add_task(frame, self.screenshot_folder, name, show_box, frame_box)

    def clear_box(self):
        with self._boxes_lock:
            self.ui_dict.clear()

    def remove_expired(self):
        cutoff = monotonic() - _EXPIRED_AFTER
        with self._boxes_lock:
            for key, (_, timestamp, _) in tuple(self.ui_dict.items()):
                if timestamp < cutoff:
                    self.ui_dict.pop(key, None)

    def draw_box(self, key=None, boxes=None, color="red", frame=None, debug=True):
        if boxes is None:
            return
        if hasattr(boxes, "x") and hasattr(boxes, "y"):
            boxes = [boxes]
        boxes = tuple(boxes[:100])
        if not boxes:
            return
        timestamp = monotonic()
        tone = self.color_map.get(color, self.color_map["red"])
        with self._boxes_lock:
            self.remove_expired()
            label = key or boxes[0].name
            if label:
                self.ui_dict[label] = ([copy(box) for box in boxes], timestamp, tone)
            else:
                for box in boxes:
                    self.ui_dict[box.name] = ([copy(box)], timestamp, tone)
        if self.click_screenshot_folder and frame is not None:
            self.add_task(frame, self.click_screenshot_folder, key)

    def add_task(self, frame, folder, name=None, show_box=False, frame_box=None):
        if frame is None or not folder:
            return False
        try:
            destination, label = _location(folder, name)
        except (ValueError, OSError):
            _log.warning("忽略无效的运行截图路径")
            return False
        with self._submit_lock:
            if self._closed or self.exit_event.is_set() or self.task_queue.full():
                return False
            with self._boxes_lock:
                self.remove_expired()
                annotations = self.ui_dict.copy() if show_box else {}
            job = _Capture(frame.copy(), annotations, destination, screenshot_file_stem(label), bool(show_box), copy(frame_box))
            self.task_queue.put_nowait(job)
            return True

    def _worker(self):
        try:
            roots = [self.screenshot_folder]
            if self.click_screenshot_folder:
                roots.append(self.click_screenshot_folder)
            for folder in dict.fromkeys(roots):
                Path(folder).mkdir(parents=True, exist_ok=True)
                if not self.exit_event.is_set() and self._retention_enabled:
                    temporary_capture = self.debug and self.screenshot_folder_configured and folder == self.screenshot_folder
                    _prune(folder, clear=temporary_capture)
        except OSError:
            _log.debug("运行截图清理失败", exc_info=True)
        while not (self._closed and self.task_queue.empty()):
            job = self.task_queue.get()
            try:
                if job is None:
                    return
                self.generate_screen_shot(job.frame, job.boxes, job.folder, job.stem, job.annotate, job.frame_box)
            except Exception:
                _log.exception("保存运行截图失败，继续处理下一张")
            finally:
                self.task_queue.task_done()

    def to_pil_image(self, frame, processor=None):
        if frame is None or not frame.size:
            return None
        image = apply_blur_areas(frame, self._config.get("blur_area"), get_blur_algorithm(self._global_config))
        process = processor if processor is not None else self._config.get("screenshot_processor")
        if callable(process):
            image = process(image.copy())
        if image is None or not image.size:
            return None
        mode = cv2.COLOR_GRAY2RGB if image.ndim == 2 else cv2.COLOR_BGR2RGB
        return Image.fromarray(cv2.cvtColor(image, mode))

    def generate_screen_shot(self, frame, ui_dict, folder, name, show_box, frame_box, processor=None):
        if not folder:
            return None
        image = self.to_pil_image(frame, processor=processor)
        if image is None:
            return None
        stem = _safe_name(name)[:110]
        original = self.save_pil_image(stem + "_original", folder, image)
        if show_box and ui_dict:
            offset_x, offset_y = (-frame_box.x, -frame_box.y) if frame_box is not None else (0, 0)
            draw = ImageDraw.Draw(image)
            if self._font is None:
                self._font = _default_font()
            for key, (boxes, _, tone) in ui_dict.items():
                color = (tone.getRgb() if hasattr(tone, "getRgb") else tuple(tone))[:3]
                for box in boxes:
                    if box.width <= 0 or box.height <= 0:
                        continue
                    x, y = box.x + offset_x, box.y + offset_y
                    draw.rectangle((x, y, x + box.width, y + box.height), outline=color, width=2)
                    label = str(box.name or key or "")
                    if box.confidence > 0:
                        label += f"_{round(box.confidence * 100)}"
                    draw.multiline_text((x, y + box.height + 8), label, fill=color, font=self._font,
                                        stroke_width=1, stroke_fill="black")
            self.save_pil_image(stem + "_boxed", folder, image)
        return original

    @staticmethod
    def save_pil_image(name, folder, pil_image):
        destination = Path(folder) / (_safe_name(name) + ".png")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=destination.parent, prefix=".gp-shot-", delete=False) as output:
            temporary = Path(output.name)
        try:
            pil_image.save(temporary, format="PNG")
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        return str(destination)
