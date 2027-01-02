"""Exercise the shared device routing with simulated Windows and browser backends."""

from importlib import import_module
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from garden_pilot.runtime.engine.errors import CaptureException
from garden_pilot.runtime.engine.scope import prepare_runtime


class DeviceRoutingTests(unittest.TestCase):
    def setUp(self):
        prepare_runtime()
        self.api = import_module("gpcore.device.DeviceManager")
        self.folder = self.enterContext(TemporaryDirectory())
        config = self.api.Config
        self.settings = config("devices", {}, self.folder)
        self.enterContext(patch.object(self.api, "Config", side_effect=lambda n, d: config(n, d, self.folder)))
        self.handler = self.enterContext(patch.object(self.api, "Handler")).return_value
        self.window = Mock(hwnd=42, exists=True, _identity=(1, 2), exe_full_path="game.exe")
        self.watcher = self.enterContext(patch.object(self.api, "HwndWindow", return_value=self.window))
        self.find = self.enterContext(patch.object(self.api, "find_hwnd", return_value=(
            "Game", 42, "game.exe", 0, 0, 1920, 1080, [],
        )))
        self.enterContext(patch.dict(self.api._INPUTS, PostMessage=Mock()))
        self.capture = Mock(connected=Mock(return_value=True))
        self.choose_capture = self.enterContext(patch.object(self.api, "update_capture_method", return_value=self.capture))

    def make_device(self, **extra):
        config = {"windows": {"title": "Game", "exe": "game.exe", "capture_method": ["WGC", "BitBlt"],
                             "interaction": "PostMessage"}, "supported_resolution": {"ratio": "16:9"}}
        device = self.api.DeviceManager(config | extra)
        self.addCleanup(device.close)
        return device

    def test_old_android_route_migrates_to_windows_and_binds_once(self):
        for old in ("adb", "ipc", "emulator"):
            with self.subTest(old=old):
                self.settings.update(capture=old, preferred="legacy-device", selected_hwnd=99,
                                     selected_exe="legacy-launcher.exe", pc_full_path="legacy-launcher.exe")
                manager = self.make_device()
                self.assertEqual(manager.get_preferred_capture(), "windows")
                self.assertEqual(manager.config["preferred"], "")
                self.assertEqual(manager.config["selected_hwnd"], 0)
                self.assertEqual(manager.config["selected_exe"], "")
                self.assertEqual(manager.config["pc_full_path"], "")
                self.assertAlmostEqual(manager.supported_ratio, 16 / 9)
                self.choose_capture.reset_mock()
                self.assertTrue(manager.do_refresh(True))
                self.assertTrue(manager.do_refresh(True))
                self.choose_capture.assert_called_once()
                self.assertEqual(manager.get_preferred_device()["real_hwnd"], 42)
                manager.close()

    def test_cloud_only_does_not_construct_or_search_native_game_windows(self):
        self.settings.update(capture="browser", preferred="browser")
        options = {"url": "https://example.invalid/game", "resolution": (1600, 900)}
        with (patch.object(self.api.BrowserCaptureMethod, "connected", return_value=True),
              patch.object(self.api.BrowserCaptureMethod, "start_browser") as open_browser):
            manager = self.make_device(windows=None, browser=options)
            self.assertTrue(manager.do_refresh())
            self.assertEqual(manager.get_preferred_device()["resolution"], "1600x900")
            self.assertEqual(manager.get_preferred_device()["device"], "browser")
            manager.close()
        self.watcher.assert_not_called()
        self.find.assert_not_called()
        open_browser.assert_not_called()

    def test_browser_option_keeps_desktop_route_and_heals_stale_cloud_default(self):
        options = {"url": "https://example.invalid/game", "resolution": (1600, 900)}
        manager = self.make_device(browser=options)
        self.assertEqual(manager.get_preferred_capture(), "windows")
        manager.close()
        # A file written by the old automatic browser default has no explicit
        # choice recorded and must return to the game window route.
        self.settings.update(capture="browser", preferred="browser")
        manager = self.make_device(browser=options)
        self.assertEqual(manager.get_preferred_capture(), "windows")
        self.assertEqual(manager.config["preferred"], "")
        manager.close()
        # An explicit switch to cloud capture stays selected afterwards.
        self.settings.update(capture="browser", preferred="browser", chosen="browser")
        with patch.object(self.api.BrowserCaptureMethod, "connected", return_value=True), \
                patch.object(self.api.BrowserCaptureMethod, "start_browser"):
            manager = self.make_device(browser=options)
            self.assertEqual(manager.get_preferred_capture(), "browser")
            manager.close()

    def test_unknown_route_or_failed_target_keeps_existing_capture(self):
        manager = self.make_device()
        self.assertTrue(manager.do_refresh())
        original_input = manager.interaction
        original_config = dict(manager.config)
        with self.assertRaisesRegex(CaptureException, "仅支持"):
            manager.update_capture({"adb": {}})
        with self.assertRaisesRegex(CaptureException, "仅支持"):
            manager.set_capture("ipc")
        # Window lookup may suggest a different valid window, but an explicit HWND cannot silently fall back.
        with self.assertRaisesRegex(CaptureException, "无法找到"):
            manager.ensure_capture({"windows": {"selected_hwnd": 99}})
        self.assertEqual(dict(manager.config), original_config)
        self.assertIs(manager.capture_method, self.capture)
        self.assertIs(manager.interaction, original_input)
        self.capture.close.assert_not_called()

    def test_closed_window_releases_input_before_capture(self):
        manager = self.make_device()
        self.assertTrue(manager.do_refresh())
        order = []
        manager.interaction.on_destroy.side_effect = lambda: order.append("input")
        self.capture.close.side_effect = lambda: order.append("capture")
        self.find.return_value = (None, 0, None, 0, 0, 0, 0, [])
        self.window.hwnd, self.window.exists, self.window._identity = 0, False, None
        self.assertFalse(manager.do_refresh())
        self.assertIsNone(manager.capture_method)
        self.assertEqual(order, ["input", "capture"])

    def test_only_bound_window_can_be_stopped(self):
        manager = self.make_device()
        with (patch.object(self.api, "window_owner", side_effect=[(2, 3), (1, 2)]),
              patch.object(self.api, "kill_exe") as stop):
            manager.stop_hwnd()
            stop.assert_not_called()
            manager.stop_hwnd()
            stop.assert_called_once_with(abs_path="game.exe")
