"""子会话「在子会话中关闭」名单：默认值、输入解析与设置面板读写。"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from garden_pilot import child_session
from garden_pilot.child_session import config


class CloseAppsConfigTests(unittest.TestCase):
    def test_defaults_include_magpie_and_memreduct(self):
        defaults = [name.lower() for name in config.DEFAULT_CLOSE_APPS]
        self.assertIn("magpie.exe", defaults)
        self.assertIn("memreduct.exe", defaults)
        self.assertEqual(config.DEFAULTS["close_apps"], list(config.DEFAULT_CLOSE_APPS))

    def test_parse_splits_on_commas_and_normalizes_names(self):
        text = "Magpie, memreduct.exe，QQ.exe、magpie.EXE; C:\\Tools\\note.exe\n"
        self.assertEqual(
            config.parse_close_apps(text),
            ["Magpie.exe", "memreduct.exe", "QQ.exe", "note.exe"],
        )

    def test_parse_blank_text_closes_nothing(self):
        self.assertEqual(config.parse_close_apps(""), [])
        self.assertEqual(config.parse_close_apps("  , ，、 ; \n"), [])

    def test_format_round_trip(self):
        names = ["Magpie.exe", "memreduct.exe", "Telegram.exe"]
        self.assertEqual(config.format_close_apps(names), "Magpie.exe, memreduct.exe, Telegram.exe")
        self.assertEqual(
            config.parse_close_apps(config.format_close_apps(names)),
            names,
        )

    def test_save_and_load_close_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "child_session.json"
            saved = config.save_settings(
                {"close_apps": ["magpie", "memreduct.exe", "Magpie.exe"]}, path
            )
            self.assertEqual(saved["close_apps"], ["magpie.exe", "memreduct.exe"])
            self.assertEqual(
                config.load_settings(path)["close_apps"], ["magpie.exe", "memreduct.exe"]
            )
            # 清空名单是有效配置，不能回退到默认名单
            cleared = config.save_settings({"close_apps": []}, path)
            self.assertEqual(cleared["close_apps"], [])
            self.assertEqual(config.load_settings(path)["close_apps"], [])


class StartupAppCleanupTests(unittest.TestCase):
    def test_sweeps_only_configured_processes_in_the_child_session(self):
        from garden_pilot.child_session import startup_apps

        def process(pid, name):
            return Mock(pid=pid, info={"name": name})

        magpie = process(42, "MAGPIE.EXE")
        main_desktop = process(43, "Magpie.exe")
        game = process(44, "SilverPalace.exe")
        delayed = process(45, "MemReduct.exe")
        cleanup = startup_apps.StartupAppCleanup(8, Mock())
        with (patch.object(startup_apps.config, "load_settings", side_effect=[
            {"close_apps": ["Magpie.exe", "memreduct.exe"]},
            {"close_apps": ["Magpie.exe", "memreduct.exe"]},
            {"close_apps": []},
        ]), patch("psutil.process_iter", side_effect=[
            [magpie, main_desktop, game], [delayed],
        ]) as iterate, patch.object(startup_apps.os, "getpid", return_value=99),
            patch.object(startup_apps.win_api, "process_session_id", side_effect={42: 8, 43: 1, 45: 8}.get)):
            cleanup.sweep()
            cleanup.sweep()
            cleanup.sweep()

        magpie.kill.assert_called_once()
        delayed.kill.assert_called_once()
        main_desktop.kill.assert_not_called()
        game.kill.assert_not_called()
        self.assertEqual(iterate.call_count, 2)

    def test_closes_only_explicit_error_dialogs_from_reporter_pids(self):
        import win32con
        from garden_pilot.child_session import startup_apps

        titles = {10: "Magpie.exe - 应用程序错误", 11: "SilverPalace.exe - 应用程序错误",
                  12: "Magpie.exe - 应用程序错误", 13: "Mem Reduct has stopped working"}
        pids = {10: 42, 11: 42, 12: 43, 13: 42}

        def enumerate_windows(callback, param):
            for hwnd in titles:
                callback(hwnd, param)

        cleanup = startup_apps.StartupAppCleanup(8, Mock())
        with (patch("win32gui.EnumWindows", side_effect=enumerate_windows),
              patch("win32gui.IsWindowVisible", return_value=True),
              patch("win32gui.GetClassName", return_value="#32770"),
              patch("win32gui.GetWindowText", side_effect=titles.get),
              patch("win32process.GetWindowThreadProcessId", side_effect=lambda hwnd: (1, pids[hwnd])),
              patch("win32gui.PostMessage") as post):
            cleanup._close_error_dialogs({"magpie.exe", "memreduct.exe"}, {42})

        self.assertEqual([call.args for call in post.call_args_list], [
            (10, win32con.WM_CLOSE, 0, 0), (13, win32con.WM_CLOSE, 0, 0),
        ])


class CloseAppsPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _panel(self):
        settings = config.load_settings()
        with patch.object(child_session, "load_settings", return_value=settings):
            from garden_pilot.ui_settings.child_session_panel import ChildSessionPanel

            panel = ChildSessionPanel()
        self.addCleanup(panel.deleteLater)
        return panel

    def test_panel_shows_saved_list_and_parses_edits(self):
        panel = self._panel()
        self.assertEqual(
            panel.close_apps_edit.text(),
            config.format_close_apps(config.load_settings()["close_apps"]),
        )
        panel.close_apps_edit.setText("Magpie, MemReduct.exe，qq.exe")
        self.assertEqual(
            panel.values()["close_apps"],
            ["Magpie.exe", "MemReduct.exe", "qq.exe"],
        )
        panel.close_apps_edit.setText("")
        self.assertEqual(panel.values()["close_apps"], [])

    def test_apply_settings_updates_edit(self):
        panel = self._panel()
        panel.apply_settings({"close_apps": ["Magpie.exe", "memreduct.exe"]})
        self.assertEqual(panel.close_apps_edit.text(), "Magpie.exe, memreduct.exe")
        self.assertEqual(panel.values()["close_apps"], ["Magpie.exe", "memreduct.exe"])


if __name__ == "__main__":
    unittest.main()
