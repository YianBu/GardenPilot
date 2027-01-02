import threading
import time
import unittest
from unittest.mock import patch

import pywintypes

from garden_pilot import window


class TestWindow(unittest.TestCase):
    def test_unattended_session_without_windows_is_empty(self):
        with patch.object(window.win32gui, "EnumWindows",
                          side_effect=pywintypes.error(18, "EnumWindows", "no more files")):
            self.assertEqual(window._iter_windows(), [])

    def test_iter_windows_skips_own_pid_and_error(self):
        with patch.object(window, "win32gui") as gui, patch.object(
            window, "win32process"
        ) as proc, patch.object(window.os, "getpid", return_value=99):
            gui.EnumWindows.side_effect = lambda cb, arg: [cb(h, arg) for h in (10, 20, 30)]
            gui.IsWindow.return_value = True
            gui.IsWindowVisible.return_value = True
            proc.GetWindowThreadProcessId.side_effect = lambda h: (0, 99 if h == 10 else 100)
            gui.GetWindowText.side_effect = [
                pywintypes.error(1, "GetWindowText", "err"),
                "title30",
            ]
            gui.GetClassName.return_value = "cls"
            result = window._iter_windows()
            self.assertEqual(result, [(30, 100, "title30", "cls")])
            self.assertEqual([c.args[0] for c in gui.GetWindowText.call_args_list], [20, 30])

    def test_windows_snapshot_keeps_newer_cache(self):
        entered = threading.Event()
        release = threading.Event()
        timed_out = threading.Event()
        old = [(1, 2, "old", "c")]
        new = [(3, 4, "new", "c")]
        calls = {"worker": 0, "main": 0}

        def side_effect():
            if threading.current_thread().name == "worker":
                calls["worker"] += 1
                entered.set()
                if not release.wait(2.0):
                    timed_out.set()
                return old
            calls["main"] += 1
            return new

        with patch.object(window, "_windows_cache", None), patch.object(
            window, "_iter_windows", side_effect=side_effect
        ):
            def worker():
                window._windows_snapshot(force=True)

            t = threading.Thread(target=worker, name="worker")
            try:
                t.start()
                self.assertTrue(entered.wait(2.0))
                time.sleep(0.02)
                window._windows_snapshot(force=True)
            finally:
                release.set()
                t.join(2.0)
            self.assertFalse(t.is_alive())
            self.assertFalse(timed_out.is_set())
            self.assertEqual(window._windows_snapshot(), new)
            self.assertEqual(calls, {"worker": 1, "main": 1})

    def test_force_and_cached_lookup(self):
        first = [{"hwnd": 101}]
        second = [{"hwnd": 102}]
        third = [{"hwnd": 103}]
        with patch.object(window, "_windows_cache", None), \
                patch.object(window, "_iter_windows", side_effect=[first, second, third]) as scan:
            self.assertEqual(window._windows_snapshot(), first)
            self.assertEqual(window._windows_snapshot(), first)
            self.assertEqual(window._windows_snapshot(force=True), second)
            self.assertEqual(window._windows_snapshot(), second)
            self.assertEqual(scan.call_count, 2)
