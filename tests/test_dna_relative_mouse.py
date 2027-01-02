"""二重螺旋（DNA）· 本机和云游戏的相对鼠标移动回归。"""

import asyncio
import ctypes
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from garden_pilot.runtime.engine.scope import prepare_runtime


class RelativeMouseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prepare_runtime()

    def setUp(self):
        from garden_pilot.dna.engine.base_task import BaseDNATask

        self.sensitivity = {
            "Game Sensitivity Switch": True,
            "Aim X-axis sensitivity": 2,
            "Aim Y-axis sensitivity": 4,
        }
        self.task = SimpleNamespace(sensitivity_config=self.sensitivity, set_mouse_in_window=Mock())
        for name in ("calculate_sensitivity", "move_mouse_relative", "_move_mouse_delta"):
            setattr(self.task, name, getattr(BaseDNATask, name).__get__(self.task))
        self.task.hwnd = SimpleNamespace(
            hwnd=101, top_hwnd=0, hwnds=[], _identity=(9, 55),
            is_foreground=Mock(return_value=True), bring_to_front=Mock(),
        )
        self.task.executor = SimpleNamespace(interaction=SimpleNamespace(capture=object()))
        self.task.is_browser = Mock(return_value=False)

    def _mock_windows(self):
        from gpcore.device.interaction_methods import genshin, post_message

        owner = self.enterContext(patch.object(post_message, "window_owner", return_value=(9, 55)))
        self.enterContext(patch.object(post_message, "window_ready", return_value=True))

        def read_input(count, address, size):
            self.assertEqual(count, 1)
            self.assertEqual(size, ctypes.sizeof(genshin.INPUT))
            packet = ctypes.cast(address, ctypes.POINTER(genshin.INPUT)).contents
            return packet.type, packet.mi.dx, packet.mi.dy, packet.mi.dwFlags

        packets = []

        def send(count, address, size):
            packets.append(read_input(count, address, size))
            return 1

        api = self.enterContext(patch.object(genshin, "SendInput", side_effect=send))
        return owner, api, packets

    def _mock_browser(self):
        from gpcore.device.interaction_methods.browser import BrowserInteraction

        def run_in_loop(coro, **kwargs):
            return asyncio.run(coro)

        page = SimpleNamespace(is_closed=Mock(return_value=False),
                               mouse=SimpleNamespace(move=AsyncMock()))
        capture = SimpleNamespace(
            page=page, exit_event=Event(), _size=(100, 60),
            connected=Mock(return_value=True), page_ready=Mock(return_value=True),
            run_in_loop=run_in_loop,
        )
        self.task.executor.interaction = BrowserInteraction(capture)
        self.task.is_browser.return_value = True
        return capture, page

    def test_native_move_uses_scaled_delta_and_win32_packet(self):
        _, _, packets = self._mock_windows()
        self.assertTrue(self.task.move_mouse_relative(16, -12, use_aim_sensitivity=True))
        self.assertEqual(packets, [(0, 8, -3, 1)])
        self.task.hwnd.bring_to_front.assert_not_called()

    def test_native_move_rechecks_focus_after_activation(self):
        _, api, packets = self._mock_windows()
        window = self.task.hwnd
        window.is_foreground.return_value = False
        self.assertFalse(self.task.move_mouse_relative(16, -12, use_aim_sensitivity=True))
        window.bring_to_front.assert_called_once()
        api.assert_not_called()

        window.bring_to_front.side_effect = lambda: setattr(window.is_foreground, "return_value", True)
        self.assertTrue(self.task.move_mouse_relative(16, -12, use_aim_sensitivity=True))
        self.assertEqual(packets, [(0, 8, -3, 1)])

    def test_native_jitter_skips_recycled_window_and_missing_window(self):
        owner, api, _ = self._mock_windows()
        owner.return_value = (9, 77)
        self.assertFalse(self.task._move_mouse_delta(2, 3, keep_in_window=True))
        self.task.hwnd.bring_to_front.assert_not_called()
        self.task.set_mouse_in_window.assert_not_called()
        self.task.hwnd = None
        self.assertFalse(self.task._move_mouse_delta(2, 3))
        api.assert_not_called()

    def test_native_jitter_propagates_failed_send_input(self):
        _, api, _ = self._mock_windows()
        api.side_effect = None
        api.return_value = 0
        self.assertFalse(self.task._move_mouse_delta(2, 3, keep_in_window=True))
        self.task.set_mouse_in_window.assert_called_once()
        self.task.hwnd.bring_to_front.assert_not_called()

    def test_cloud_move_stays_inside_page_without_desktop_input(self):
        _, api, _ = self._mock_windows()
        _, page = self._mock_browser()
        self.task.executor.interaction.move(95, 2)
        self.assertTrue(self.task.move_mouse_relative(16, -12, use_aim_sensitivity=True))
        page.mouse.move.assert_awaited_with(99, 0)
        self.assertTrue(self.task._move_mouse_delta(-4, 5, keep_in_window=True))
        page.mouse.move.assert_awaited_with(95, 5)
        self.task.hwnd.bring_to_front.assert_not_called()
        self.task.set_mouse_in_window.assert_not_called()
        api.assert_not_called()

    def test_move_during_device_switch_skips_mismatched_input_adapter(self):
        from gpcore.device.interaction_methods.genshin import GenshinInteraction

        _, api, _ = self._mock_windows()
        _, page = self._mock_browser()
        self.task.is_browser.return_value = False
        self.assertFalse(self.task._move_mouse_delta(2, 3))
        self.task.executor.interaction = GenshinInteraction(object(), self.task.hwnd)
        self.task.is_browser.return_value = True
        self.assertFalse(self.task._move_mouse_delta(2, 3))
        page.mouse.move.assert_not_awaited()
        api.assert_not_called()

    def test_cloud_move_checks_page_again_on_browser_thread(self):
        from garden_pilot.runtime.engine.errors import CaptureException

        capture, page = self._mock_browser()
        capture.page_ready.side_effect = [True, False]
        with self.assertRaises(CaptureException):
            self.task._move_mouse_delta(2, 3)
        page.mouse.move.assert_not_awaited()

    def test_cloud_move_rejects_empty_viewport(self):
        from garden_pilot.runtime.engine.errors import CaptureException

        capture, page = self._mock_browser()
        capture._size = (0, 0)
        with self.assertRaises(CaptureException):
            self.task._move_mouse_delta(2, 3)
        page.mouse.move.assert_not_awaited()
