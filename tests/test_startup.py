"""启动和再次打开主窗口的离线检查，不启动程序或注册系统任务。"""

import ctypes
from ctypes import wintypes
import sys
import unittest
from unittest.mock import Mock, patch

import garden_app
from garden_pilot import runlock, scheduler


class StartupTests(unittest.TestCase):
    def test_restart_clears_tray_flags(self):
        with (patch.object(sys, "argv", ["garden_app.py", "--tray", "--background", "--wait-instance"]),
              patch.object(garden_app, "QProcess") as process):
            process.startDetached.return_value = True, 99
            self.assertTrue(garden_app._launch_restarted_instance())
            args = process.startDetached.call_args.args[1]
            self.assertFalse(set(args) & {"--background", "--tray", "--wait-instance"})

    def test_second_launch_only_foregrounds_manual_requests(self):
        for args, expected in (([], 1), (["--tray"], 0), (["--background"], 0), (["--auto"], 0)):
            with (patch.object(sys, "argv", ["garden_app.py", *args]),
                  patch.object(garden_app, "_setup_runtime_logging"),
                  patch.object(garden_app, "_append_runtime_log"),
                  patch.object(garden_app, "SingleInstance") as instance):
                instance.return_value.acquire.return_value = False
                self.assertEqual(garden_app.main(), 0)
                self.assertEqual(instance.return_value.show_existing_window.call_count, expected)

    def test_show_message_restores_the_main_window(self):
        msg = wintypes.MSG()
        window = Mock()
        self.assertEqual(garden_app.GardenWindow.nativeEvent(
            window, b"windows_generic_MSG", ctypes.addressof(msg)
        ), (False, 0))
        window.show_main_window.assert_not_called()
        msg.message = runlock.SHOW_MAIN_WINDOW
        self.assertEqual(garden_app.GardenWindow.nativeEvent(
            window, b"windows_generic_MSG", ctypes.addressof(msg)
        ), (True, 1))
        window.show_main_window.assert_called_once_with()
        for minimized in (True, False):
            target = Mock()
            target.isMinimized.return_value = minimized
            garden_app.GardenWindow.show_main_window(target)
            self.assertEqual(target.showNormal.called, minimized)
            self.assertEqual(target.show.called, not minimized)
            target.raise_.assert_called_once_with()
            target.activateWindow.assert_called_once_with()

    def test_only_legacy_login_is_migrated(self):
        service = scheduler.TaskScheduler()
        service._folder = Mock()
        task = service._folder.return_value.GetTask.return_value
        task.Enabled = True
        task.Definition.Actions.Count = 1
        action = task.Definition.Actions.Item.return_value
        action.Path, leading, _ = scheduler.launch_parts()
        service.create_logon_task = Mock()
        for args in (leading, "--custom"):
            action.Arguments = args
            service.ensure_logon_task()
        service.create_logon_task.assert_not_called()
        action.Arguments = scheduler.background_arguments()
        service.ensure_logon_task()
        service.create_logon_task.assert_called_once_with()
