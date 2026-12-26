"""离线回归测试：白银之城桌面标题自动进入不依赖子会话运行时。"""

import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from garden_pilot.sp import engine_config

engine_config.prepare_paths()

import sp_engine.title_entry as title_entry  # noqa: E402
from gpcore.task.TaskExecutor import TaskExecutor  # noqa: E402
from sp_engine import launcher  # noqa: E402


def _daily_task():
    task = type("DailyUnifiedTask", (), {"__module__": "sp_engine.tasks.DailyUnifiedTask"})()
    task.log_info = mock.Mock()
    return task


class TitleEntryRecognitionTest(unittest.TestCase):
    def test_black_frame_is_rejected_without_ocr(self):
        task = mock.Mock()
        task.executor.feature_set = None
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.assertFalse(title_entry._title_entry_snapshot(frame, task))
        task.ocr.assert_not_called()

    def test_title_screen_ocr_is_accepted(self):
        row = np.linspace(16, 240, 1920, dtype=np.uint8)
        frame = np.broadcast_to(row[None, :, None], (1080, 1920, 3)).copy()
        task = mock.Mock()
        task.executor.feature_set = None
        task.ocr.return_value = [
            types.SimpleNamespace(name="公告", x=1760, width=120),
            types.SimpleNamespace(name="设置", x=1760, width=120),
            types.SimpleNamespace(name="批准文号：测试", x=100, width=220),
            types.SimpleNamespace(name="白银之城", x=700, width=300),
        ]
        self.assertTrue(title_entry._title_entry_snapshot(frame, task))
        task.ocr.assert_called_once()


class InstallTaskEntryTest(unittest.TestCase):
    def setUp(self):
        self.original = TaskExecutor._prepare_task_for_run

    def tearDown(self):
        TaskExecutor._prepare_task_for_run = self.original

    def test_install_and_restore_without_child_session_runtime(self):
        task = _daily_task()
        executor = mock.Mock()
        executor.current_task = task
        executor.interaction.capture.hwnd_window.hwnd = 4242
        task.executor = executor
        calls = []

        def original(exec_obj, is_trigger_task):
            calls.append((exec_obj, is_trigger_task))
            return "original"

        TaskExecutor._prepare_task_for_run = original
        windows = types.ModuleType("sp_engine.windows")
        windows.focus_game = mock.Mock(return_value=True)
        modules = {"sp_engine.child_session_runtime": None, "sp_engine.windows": windows}
        with mock.patch.dict(sys.modules, modules):
            launcher.install_task_entry(already_running=True)
            installed = TaskExecutor._prepare_task_for_run
            self.assertIsNot(installed, original)
            with mock.patch.object(launcher, "enter_game") as enter_game:
                installed(executor, False)
                enter_game.assert_called_once_with(executor.interaction, task, already_running=True)
            self.assertIs(TaskExecutor._prepare_task_for_run, original)
            windows.focus_game.assert_called_once_with(4242)
            self.assertEqual(calls, [(executor, False)])
