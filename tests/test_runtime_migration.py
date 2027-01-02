"""Shared runtime integration and failure paths, without a game or a live browser."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "garden_pilot" / "runtime"


class RuntimeMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from garden_pilot.runtime.engine.scope import prepare_runtime
        prepare_runtime()

    def test_task_registration_templates_and_executor_failure(self):
        # Config loaders rely on mutually exclusive import aliases and process-wide services.
        for game in ("ww", "nte", "ap", "sp", "dna"):
            with self.subTest(game=game), tempfile.TemporaryDirectory() as folder:
                result = subprocess.run(
                    [sys.executable, str(Path(__file__).resolve()), game],
                    cwd=folder, capture_output=True, encoding="utf8", errors="replace", timeout=70,
                    env={**os.environ, "PYTHONUTF8": "1", "QT_QPA_PLATFORM": "offscreen",
                         "GARDENPILOT_AP_LANGUAGE": "zh_CN"},
                )
                self.assertEqual(result.returncode, 0, result.stdout[-1000:] + result.stderr[-2400:])

    def test_bad_template_is_not_silently_used(self):
        from gpcore.feature.FeatureSet import TemplateFormatError, read_feature_crops
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "按钮_1920x1080_5_6.png").write_bytes(b"truncated")
            with self.assertRaises(TemplateFormatError):
                read_feature_crops(folder, 1920, 1080)

    def test_selected_wgc_uses_windows_graphics_capture(self):
        from gpcore.device.capture_methods import update
        with patch.object(update, "get_win_graphics_capture", return_value=object()) as probe:
            result = update.update_capture_method({"capture_method": ["BitBlt", "WGC"]}, None, 42,
                                                   selected_method="WGC")
        self.assertIs(result, probe.return_value)
        probe.assert_called_once_with(None, 42, None)

    def test_window_owner_race_fails_closed(self):
        from garden_pilot.runtime.engine import window_frames

        with (patch.object(window_frames.win32gui, "IsWindow", return_value=True),
              patch.object(window_frames.win32process, "GetWindowThreadProcessId",
                           side_effect=window_frames.pywintypes.error(1400, "GetWindowThreadProcessId", "gone"))):
            self.assertIsNone(window_frames.window_owner(42))

    def test_unavailable_selected_window_never_picks_an_unfiltered_window(self):
        from garden_pilot.runtime.engine import win32 as win

        with (patch.object(win, "_windows", return_value=[42, 99]),
              patch.object(win.win32gui, "IsWindow", return_value=True),
              patch.object(win.win32gui, "IsWindowVisible", return_value=True),
              patch.object(win.win32gui, "GetWindowText",
                           side_effect=[win.pywintypes.error(1400, "GetWindowText", "gone"), "Other"]),
              patch.object(win.win32gui, "GetClassName", return_value="Window"),
              patch.object(win, "get_exe_by_hwnd") as get_exe):
            self.assertEqual(win.find_hwnd(None, None, 0, 0, selected_hwnd=42)[1], 0)
        get_exe.assert_not_called()

    def test_window_discovery_preserves_image_path_when_cmdline_is_denied(self):
        from garden_pilot.runtime.engine import win32 as win

        name = "SilverPalaceClient-Win64-Shipping.exe"
        path = rf"C:\Games\SilverPalace\{name}"
        process = Mock()
        process.exe.return_value = path
        process.cmdline.side_effect = win.psutil.AccessDenied(pid=7)
        with (patch.object(win.psutil, "Process", return_value=process),
              patch.object(win.win32process, "GetWindowThreadProcessId", return_value=(17, 7)),
              patch.object(win, "_windows", return_value=[42]),
              patch.object(win, "get_window_bounds", return_value=(0, 0, 1920, 1080, 1920, 1080, 1)),
              patch.object(win.win32gui, "IsWindow", return_value=True),
              patch.object(win.win32gui, "IsWindowVisible", return_value=True),
              patch.object(win.win32gui, "GetWindowText", return_value="Silver Palace"),
              patch.object(win.win32gui, "GetClassName", return_value="UnrealWindow")):
            self.assertEqual(win.find_hwnd(None, [name], 1920, 1080, class_name="UnrealWindow")[1:3],
                             (42, path))
            process.cmdline.assert_not_called()
            self.assertEqual(win.get_exe_by_hwnd(42), (name, path, ()))
            self.assertEqual(win.find_hwnd(None, [name], 1920, 1080, player_id=5)[1], 0)

    def test_wgc_timestamp_belongs_to_the_returned_frame(self):
        from gpcore.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod

        method = WindowsGraphicsCaptureMethod(SimpleNamespace(app_exit_event=None))
        route = (42, (5, 7), (42,), False)
        stream = Mock()
        frame = np.zeros((32, 32, 3), np.uint8)
        method._stream, method._route = stream, route
        stream.grab.side_effect = [(frame, 12.75), None, (frame, 18.5)]
        with (patch.object(method, "start_or_stop", return_value=True),
              patch.object(method, "_target", side_effect=[route[:3], (42, (6, 8), (42,))]),
              patch.object(method, "crop_image", return_value=frame)):
            self.assertIsNotNone(method.get_frame(.1))
            self.assertEqual(method.frame_timestamp, 12.75)
            self.assertIsNone(method.get_frame(.1))
            self.assertIsNone(method.frame_timestamp)
            self.assertIsNone(method.get_frame(.1))
            self.assertIsNone(method.frame_timestamp)

    def test_stop_during_wgc_probe_does_not_reopen_or_fall_back(self):
        from threading import Event
        from gpcore.device.capture_methods import update

        stop = Event()
        hwnd = object()
        method = Mock()

        def cancel(*args):
            stop.set()
            return method

        with (patch.object(update, "get_win_graphics_capture", side_effect=cancel) as probe,
              patch.object(update, "get_capture") as fallback):
            config = {"capture_method": ["WGC", "BitBlt_RenderFull"]}
            self.assertIsNone(update.update_capture_method(config, None, hwnd, exit_event=stop))
        probe.assert_called_once()
        fallback.assert_not_called()
        method.close.assert_called_once()

    def test_bitblt_fallback_is_explicit_and_never_accepts_reused_handle(self):
        from gpcore.device.capture_methods import bitblt

        win = SimpleNamespace(hwnd=42, exists=True, _identity=(5, 7), get_capture_origin=lambda: (3, 4),
                              real_width=32, real_height=24)
        method = bitblt.BitBltCaptureMethod(win)
        method.print_window = method.allow_plain_fallback = True
        frame = np.zeros((24, 32, 3), np.uint8)
        for owner, expected in [((5, 7), True), ((6, 8), False)]:
            with (patch.object(bitblt, "window_owner", side_effect=[(5, 7), owner]),
                  patch.object(bitblt.win32gui, "GetWindowRect", return_value=(0, 0, 50, 40)),
                  patch.object(bitblt, "capture_by_bitblt", side_effect=[None, frame]) as grab):
                result = method.do_get_frame()
            self.assertEqual(result is frame, expected)
            self.assertEqual([call.args[-1] for call in grab.call_args_list], [True, False])

    def test_background_input_rejects_a_recycled_hwnd(self):
        from gpcore.device.interaction_methods import post_message

        window = SimpleNamespace(hwnd=42, top_hwnd=0, _identity=(5, 7), hwnds=())
        interaction = post_message.PostMessageInteraction(None, window)
        with (patch.object(post_message, "window_owner", return_value=(5, 8)),
              patch.object(post_message, "window_ready", return_value=True),
              patch.object(post_message.win32gui, "PostMessage") as send):
            self.assertFalse(interaction.post(post_message.win32con.WM_MOUSEMOVE))
        send.assert_not_called()

    def test_background_drag_accepts_legacy_void_move_but_stops_on_false(self):
        from gpcore.device.interaction_methods.post_message import PostMessageInteraction

        for move_result, expected, calls in [(None, True, 2), (False, False, 1)]:
            move = Mock(return_value=move_result)
            up = Mock()
            interaction = SimpleNamespace(mouse_down=Mock(return_value=None), move=move, mouse_up=up)
            with patch("gpcore.device.interaction_methods.post_message.time.sleep"):
                result = PostMessageInteraction.swipe(interaction, 0, 0, 8, 4, duration=32)
            self.assertIs(result, expected)
            self.assertEqual(move.call_count, calls)
            up.assert_called_once_with()

    def test_drop_releases_button_on_focus_loss(self):
        from garden_pilot.sp.engine.compat_interaction.drag import perform_drag
        up = Mock()
        with self.assertRaises(RuntimeError):
            perform_drag(1, 2, 5, 6, 0.1, down=Mock(), up=up, sleep=Mock(),
                         move_held=Mock(side_effect=RuntimeError("focus lost")))
        up.assert_called_once_with(1, 2)

    def test_unrelated_browser_port_rejected(self):
        from gpcore.device.capture_methods import browser_session as session
        endpoint = SimpleNamespace(laddr=SimpleNamespace(ip="127.0.0.1", port=19333),
                                   pid=100, status=session.psutil.CONN_LISTEN)
        with (patch.object(session.psutil, "net_connections", return_value=[endpoint]),
              patch.object(session.psutil, "Process") as process):
            process.return_value.name.return_value = "msedge.exe"
            process.return_value.cmdline.return_value = ["--user-data-dir=other"]
            with self.assertRaises(RuntimeError):
                session.listener_pid(19333, Path("game"))

    def test_manual_stop_detaches_and_normal_close_only_closes_game_tab(self):
        from gpcore.device.capture_methods.browser import BrowserCaptureMethod
        for keep in (True, False):
            page = Mock(close=AsyncMock(), is_closed=Mock(return_value=False))
            stop = AsyncMock()
            context = Mock()
            capture = SimpleNamespace(page=page, remote=Mock(), browser=context,
                                      playwright=Mock(stop=stop), keep_browser_on_close=keep)
            asyncio.run(BrowserCaptureMethod._close_async(capture))
            self.assertEqual(page.close.await_count, int(not keep))
            context.close.assert_not_called()
            stop.assert_awaited_once()

    def test_config_failure_preserves_memory_and_original(self):
        from gpcore.util.config import Config
        with tempfile.TemporaryDirectory() as folder:
            settings = Config("values", {"enabled": False}, folder)
            with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                settings["enabled"] = True
            self.assertFalse(settings["enabled"])
            self.assertFalse(Config("values", {"enabled": False}, folder)["enabled"])

    def test_source_inventory_and_license(self):
        folder = RUNTIME / "licenses"
        manifest = json.loads((folder / "sources.json").read_text(encoding="utf8"))
        self.assertEqual(manifest["license"], "AGPL-3.0-only")
        license_file = folder / "LICENSE.txt"
        license_hash = hashlib.sha256(license_file.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        self.assertEqual(manifest["license_sha256"], license_hash)
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", license_file.read_text(encoding="utf8"))
        prefixes = ("garden_pilot/runtime/gpcore/", "garden_pilot/runtime/engine/")
        files = {
            file.relative_to(ROOT).as_posix()
            for package in ("gpcore", "engine") for file in (RUNTIME / package).rglob("*.py")
        }
        self.assertEqual(files, {key for key in manifest["files"] if key.startswith(prefixes)})
        self.assertEqual(set(manifest), {"files", "license", "license_sha256"})
        for path, record in manifest["files"].items():
            self.assertEqual(record["origin"], "GardenPilot", path)
            data = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(data).hexdigest(), record["sha256"], path)
        notice = (folder / "NOTICE.md").read_text(encoding="utf8")
        self.assertIn("自主实现", notice)
        self.assertNotIn("发行包", notice)


def _probe(game):
    """Run one engine in its own interpreter with test-only device adapters."""
    from importlib import import_module
    from unittest.mock import MagicMock, Mock

    sys.path.insert(0, str(ROOT))
    from garden_pilot import paths
    from garden_pilot.runtime.engine.scope import prepare_runtime

    prepare_runtime()
    import gpcore
    from gpcore.core.events import communicate
    from gpcore.device.DeviceManager import DeviceManager
    from gpcore.task.TaskExecutor import TaskExecutor

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        paths.CONFIG_DIR = root / "config"
        paths.LOG_DIR = root / "logs"
        paths.LOG_DIR.mkdir()
        if game == "ww":
            from garden_pilot.ww import bridge
            sys.path.insert(0, str(bridge.ENGINE_DIR))
            config = bridge._engine_config()
        elif game == "nte":
            from garden_pilot.nte.combat_runner import build_config
            config = build_config()
        else:
            module = import_module(f"garden_pilot.{game}.engine_config")
            build = module.build_config if game == "dna" else module.build_engine_config
            config = build()
        config.update(
            check_mutex=False, disable_console_log=True, config_folder=str(paths.CONFIG_DIR),
            screenshots_folder=str(root / "screenshots"), click_screenshots_folder=None,
            screenshot_retention=False, log_file=str(root / "engine.log"),
            error_log_file=str(root / "error.log"),
        )
        with (patch.object(TaskExecutor, "init_default_ocr"),
              patch.object(DeviceManager, "refresh"), patch("gpcore.device.DeviceManager.HwndWindow")):
            app = gpcore.GPCore(config)
            try:
                executor = app.task_executor
                tasks = executor.onetime_tasks + executor.trigger_tasks
                expected = len(config.get("onetime_tasks", ())) + len(config.get("trigger_tasks", ()))
                assert expected > 0 and len(tasks) == expected, (game, expected, len(tasks))
                for task in tasks:
                    assert app.get_task(type(task))[0] is task, (game, type(task))
                assert app.app.tr("测试")
                assert "Notification" not in app.global_config.config_options
                if game == "nte":
                    with patch.object(communicate.notification, "emit") as emit:
                        executor.onetime_tasks[0].log_info("任务提示", notify=True)
                    emit.assert_called_once()
                    assert emit.call_args.args[0] == "任务提示" and emit.call_args.args[3] is True
                feature = app.feature_set
                assert feature is not None, game
                frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
                assert feature.check_size(frame), (feature.coco_json, feature.template_folder)
                # Use a real game template and feed a synthetic frame with a known match.
                names = list(feature._crops)
                if not names:
                    labels = json.loads(Path(feature.coco_json).read_text(encoding="utf-8-sig"))
                    names = [row["name"] for row in labels["categories"]]
                for label in names[:24]:
                    packed = feature.get_feature_by_name(frame, label)
                    if packed is None:
                        continue
                    patch_pixels = packed.mat
                    if (patch_pixels.ndim != 3 or patch_pixels.shape[2] != 3
                            or packed.width > 500 or packed.height > 500
                            or not np.ptp(patch_pixels.astype(np.float32), axis=(0, 1)).any()):
                        continue
                    frame[12:12 + packed.height, 16:16 + packed.width] = patch_pixels
                    from gpcore.feature.Box import Box
                    region = Box(16, 12, packed.width, packed.height)
                    matches = feature.find_feature(frame, label, box=region, threshold=.98, limit=1)
                    if matches:
                        assert (matches[0].x, matches[0].y) == (16, 12), (game, label)
                        break
                else:
                    raise AssertionError(f"{game} 的真实模板没有在合成画面上返回匹配")
                app.start_runtime()
                app.device_manager.refresh.assert_called_once()
                manager = app.device_manager
                task = executor.onetime_tasks[1 if game == "dna" else 0]
                manager.capture_method = MagicMock()
                manager.capture_method.get_frame.return_value = np.zeros((1080, 1920, 3), dtype=np.uint8)
                manager.interaction = MagicMock()
                for entry in tasks:
                    entry._enabled = False
                    entry.enable_after_start = False
                start = app.app.start_controller
                start.start_exe = False
                def read_screen():
                    detected = task.ocr(box=Box(20, 40, 100, 60), frame=frame, match="GP-PROBE")
                    assert len(detected) == 1, game
                    assert (detected[0].x, detected[0].y) == (23, 44), (game, detected)
                    if game == "dna":
                        raise RuntimeError("probe")

                reader = Mock()
                reader.ocr.return_value = [[[[[3, 4], [23, 4], [23, 14], [3, 14]], ("GP-PROBE", .99)]]]
                with (patch.object(manager, "get_preferred_device", return_value={"device": "fake"}),
                      patch.object(manager, "do_refresh"),
                      patch.object(start, "check_gpu_driver_post_processing"),
                      patch.object(executor, "ocr_lib", return_value=reader),
                      patch.object(task, "run", side_effect=read_screen) as run,
                      patch("gpcore.task.TaskExecutor.prevent_sleeping")):
                    app.run_task(task)
                    run.assert_called_once()
                    assert task.info.get("Error") == ("probe" if game == "dna" else None), task.info
                    assert not executor.thread.is_alive()
            finally:
                app.quit()
                app.quit()
                assert not communicate.screenshot._handlers
                assert not communicate.quit._handlers


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] in {"ww", "nte", "ap", "sp", "dna"}:
        _probe(sys.argv.pop())
    else:
        unittest.main()
