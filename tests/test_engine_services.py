"""Verify the replacement evidence and local diagnostic services without a game."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from garden_pilot.runtime.engine.scope import prepare_runtime
from garden_pilot.runtime.engine.worker import ExitEvent


class EngineServicesTests(TestCase):
    @classmethod
    def setUpClass(cls):
        prepare_runtime()

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def _writer(self, **config):
        from gpcore.core.screenshot import Screenshot

        stop = ExitEvent()
        screenshots = Screenshot(stop, False,
                                 config={"screenshots_folder": str(self.folder), "screenshot_retention": False, **config})
        self.addCleanup(screenshots.disconnect)
        return stop, screenshots

    def test_screenshot_preserves_owned_pixels_original_and_annotation(self):
        from gpcore import Box
        from garden_pilot.ap.engine.patches.screenshot_sidecar import serialize_boxes

        stop, screenshots = self._writer()
        frame = np.full((36, 48, 3), (10, 20, 30), np.uint8)
        screenshots.draw_box("target", [Box(3, 4, 12, 11, name="target")])
        self.assertEqual(serialize_boxes(screenshots.ui_dict)[0]["color"], [255, 60, 60, 255])
        self.assertTrue(screenshots.add_task(frame, self.folder, "battle/check", True))
        frame.fill(0)
        stop.set()
        screenshots.disconnect()
        files = list((self.folder / "battle").glob("*.png"))
        self.assertEqual(len(files), 2)
        with Image.open(next(p for p in files if p.stem.endswith("_original"))) as image:
            self.assertEqual(image.getpixel((3, 4)), (30, 20, 10))
        with Image.open(next(p for p in files if p.stem.endswith("_boxed"))) as image:
            self.assertEqual(image.getpixel((3, 4)), (255, 60, 60))

    def test_screenshot_does_not_escape_its_directory(self):
        _, screenshots = self._writer()
        frame = np.zeros((32, 32, 3), np.uint8)
        for filename in ("../escape", r"c:\other\shot", r"\\server\share\shot", "/rooted/shot"):
            with self.subTest(filename=filename), self.assertLogs("gpcore.screenshot", "WARNING"):
                self.assertFalse(screenshots.add_task(frame, self.folder, filename))
        self.assertEqual(screenshots.task_queue.qsize(), 0)

    def test_failed_screenshot_does_not_stop_writer(self):
        def processor(image):
            if image[0, 0, 0] == 0:
                raise ValueError("synthetic failure")
            return image

        _, screenshots = self._writer(screenshot_processor=processor)
        with self.assertLogs("gpcore.screenshot", "ERROR"):
            self.assertTrue(screenshots.add_task(np.zeros((20, 20, 3), np.uint8), self.folder, "bad"))
            self.assertTrue(screenshots.add_task(np.ones((20, 20, 3), np.uint8), self.folder, "good"))
            screenshots.disconnect()
        self.assertEqual(len(list(self.folder.glob("*_good_original.png"))), 1)
        self.assertFalse(list(self.folder.glob("*_bad_original.png")))

    def test_diagnostic_environment_disables_startup_retention(self):
        with (patch.dict("os.environ", {"GARDENPILOT_DISABLE_SCREENSHOT_RETENTION": "1"}),
              patch("garden_pilot.runtime.engine.screenshots._prune") as prune):
            _, screenshots = self._writer(screenshot_retention=True)
            screenshots.disconnect()
        prune.assert_not_called()

    def test_retention_keeps_unrelated_files_even_in_debug(self):
        from garden_pilot.runtime.engine.screenshots import _prune

        (self.folder / "user-screenshot.png").touch()
        (self.folder / "settings.json").touch()
        legacy = "10-15-20.123_diagnostic_original.png"
        (self.folder / legacy).touch()
        (self.folder / "gp-10-15-20.123456_diagnostic_original.png").touch()
        (self.folder / "gp-10-15-20.123456_diagnostic_original_boxes.json").touch()
        _prune(self.folder, clear=True)
        self.assertEqual({p.name for p in self.folder.iterdir()}, {legacy, "user-screenshot.png", "settings.json"})

    def test_local_replay_preserves_order_and_reports_invalid_images(self):
        from garden_pilot.runtime.engine.errors import CaptureException
        from gpcore.device.capture_methods.image import ImageCaptureMethod

        paths = [self.folder / name for name in ("第一张.png", "第二张.png")]
        for path, level in zip(paths, (11, 33)):
            ok, encoded = cv2.imencode(".png", np.full((24, 30), level, np.uint8))
            self.assertTrue(ok)
            path.write_bytes(encoded.tobytes())
        replay = ImageCaptureMethod(ExitEvent(), paths)
        self.assertEqual((replay.width, replay.height), (30, 24))
        self.assertEqual([int(replay.get_frame()[0, 0, 0]) for _ in range(3)], [33, 11, 11])
        damaged = self.folder / "坏图.png"
        damaged.write_bytes(b"invalid")
        replay.set_images([damaged])
        with self.assertRaisesRegex(CaptureException, "坏图"):
            replay.get_frame()

    def test_diagnostic_dump_and_clipboard_do_not_use_external_programs(self):
        from garden_pilot.runtime.engine.diagnostics import dump_thread_state, read_clipboard_text

        path = dump_thread_state(self.folder / "logs" / "thread_dumps.txt")
        self.assertIn("test_diagnostic_dump", path.read_text())
        with (patch("win32clipboard.OpenClipboard"), patch("win32clipboard.CloseClipboard") as close,
              patch("win32clipboard.IsClipboardFormatAvailable", return_value=True),
              patch("win32clipboard.GetClipboardData", return_value="本机文本")):
            self.assertEqual(read_clipboard_text(), "本机文本")
        close.assert_called_once_with()

    def test_legacy_model_download_is_rejected_before_opening_backend(self):
        from garden_pilot.runtime.engine.ocr import OcrError, OcrModels
        from gpcore.task.TaskExecutor import TaskExecutor

        fake = SimpleNamespace(_ocr_models=OcrModels({"lib": "onnxocr", "download_models": "legacy"}),
                               exit_event=ExitEvent())
        with patch("gpcore.task.TaskExecutor.create_backend") as backend:
            with self.assertRaisesRegex(OcrError, "自动下载已停用"):
                TaskExecutor._create_ocr_lib(fake, "default")
        backend.assert_not_called()

    def test_compatibility_imports_resolve_to_the_same_adapters(self):
        from gpcore.device.capture import CAPTURE_BUSY_WAIT, ImageCaptureMethod
        from gpcore.device.capture_methods.image import ImageCaptureMethod as CurrentReplay
        from gpcore.device.interaction import PostMessageInteraction
        from gpcore.device.intercation import PostMessageInteraction as LegacyPost
        from gpcore.util.collection import safe_get

        self.assertGreater(CAPTURE_BUSY_WAIT, 0)
        self.assertIs(CurrentReplay, ImageCaptureMethod)
        self.assertIs(LegacyPost, PostMessageInteraction)
        self.assertEqual(safe_get(["front", "back"], -1), "back")
        self.assertEqual(safe_get([], -1, "default"), "default")
