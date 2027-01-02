"""离线回归测试：白银之城桌面标题自动进入不依赖子会话运行时。"""

import sys
import types
import unittest
import threading
from pathlib import Path
from unittest import mock

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from garden_pilot.sp import engine_config

engine_config.prepare_paths()

import garden_pilot.sp.engine.title_readonly as title_entry  # noqa: E402
from gpcore.task.TaskExecutor import TaskExecutor  # noqa: E402
from garden_pilot.sp.engine import launcher  # noqa: E402


def _daily_task():
    task = type("DailyUnifiedTask", (), {"__module__": "garden_pilot.sp.engine.tasks.DailyUnifiedTask"})()
    task.log_info = mock.Mock()
    return task


class TitleEntryRecognitionTest(unittest.TestCase):
    def test_black_frame_is_rejected_without_ocr(self):
        task = mock.Mock()
        task.executor.feature_set = None
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.assertFalse(title_entry.title_entry_snapshot(frame, task))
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
        self.assertTrue(title_entry.title_entry_snapshot(frame, task))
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
        executor.connected.return_value = True
        executor.interaction.capture.hwnd_window.hwnd = 4242
        task.executor = executor
        calls = []

        def original(exec_obj, is_trigger_task):
            calls.append((exec_obj, is_trigger_task))
            return "original"

        TaskExecutor._prepare_task_for_run = original
        with mock.patch.object(launcher, "enter_game") as enter_game, \
                mock.patch("garden_pilot.sp.engine.estate_live._request_focus") as focus:
            launcher.install_task_entry(already_running=True)
            installed = TaskExecutor._prepare_task_for_run
            self.assertIsNot(installed, original)
            installed(executor, False)
            enter_game.assert_called_once_with(executor.interaction, task, already_running=True)
            focus.assert_called_once_with(4242)
            self.assertIs(TaskExecutor._prepare_task_for_run, original)
            self.assertEqual(calls, [(executor, False)])

    def test_weekly_review_task_needs_title_entry(self):
        from garden_pilot.sp.engine.child_title import _task_needs_title_entry

        task = type("WeeklyReviewTask", (), {"__module__": "garden_pilot.sp.engine.tasks.WeeklyReviewTask"})()
        self.assertTrue(_task_needs_title_entry(task))


class UpdateRestartDialogTest(unittest.TestCase):
    @staticmethod
    def _box(name, x, y, width, height):
        return types.SimpleNamespace(name=name, x=x, y=y, width=width, height=height)

    def test_detects_update_complete_restart_prompt(self):
        boxes = [
            self._box("提示", 900, 370, 120, 40),
            self._box("更新已完成，请重新启动游戏", 710, 516, 500, 40),
            self._box("确认", 900, 690, 120, 44),
        ]
        self.assertEqual(title_entry.update_restart_target(boxes), (960, 712))

    def test_requires_update_text_and_single_confirm_button(self):
        body = self._box("更新已完成，请重新启动游戏", 710, 516, 500, 40)
        confirm = self._box("确认", 900, 690, 120, 44)
        self.assertIsNone(title_entry.update_restart_target(
            [body, self._box("取消", 900, 690, 120, 44)]))
        self.assertIsNone(title_entry.update_restart_target([body]))
        self.assertIsNone(title_entry.update_restart_target([confirm]))
        self.assertIsNone(title_entry.update_restart_target(
            [body, confirm, self._box("确认", 1000, 690, 120, 44)]))
        self.assertIsNone(title_entry.update_restart_target([]))


class UpdateRestartRuntimeTest(unittest.TestCase):
    def test_waits_for_old_window_and_relaunches_when_game_stays_closed(self):
        from garden_pilot.sp import runtime

        old = mock.Mock(hwnd=100)
        windows = iter([old, None, None])
        with (mock.patch.object(runtime, "find_game_window", side_effect=lambda *_: next(windows)),
              mock.patch.object(runtime.time, "sleep"),
              mock.patch("garden_pilot.sp.launcher.launch_sp", return_value=True) as launch):
            self.assertTrue(runtime._wait_after_update_restart(mock.Mock(), lambda: False, 100))
        launch.assert_called_once()

    def test_auto_restarted_new_window_is_reused_without_relaunch(self):
        from garden_pilot.sp import runtime

        old = mock.Mock(hwnd=100)
        new = mock.Mock(hwnd=200, client_rect=mock.Mock(return_value=(1920, 1080)))
        windows = iter([old, new, new, new])
        with (mock.patch.object(runtime, "find_game_window", side_effect=lambda *_: next(windows)),
              mock.patch.object(runtime.time, "sleep"),
              mock.patch("garden_pilot.sp.launcher.launch_sp", return_value=True) as launch):
            self.assertTrue(runtime._wait_after_update_restart(
                mock.Mock(), lambda: False, 100, settle=0.0))
        launch.assert_not_called()

    def test_unchanged_window_is_retried_after_timeout(self):
        from garden_pilot.sp import runtime

        old = mock.Mock(hwnd=100)
        with (mock.patch.object(runtime, "find_game_window", return_value=old),
              mock.patch.object(runtime.time, "sleep"),
              mock.patch("garden_pilot.sp.launcher.launch_sp", return_value=True) as launch):
            self.assertTrue(runtime._wait_after_update_restart(
                mock.Mock(), lambda: False, 100, timeout=0.05))
        launch.assert_not_called()


class LauncherGuardTests(unittest.TestCase):
    def test_focus_loss_before_mouse_down_rescans_button_without_relaunch(self):
        event = mock.Mock()
        event.is_set.return_value = event.wait.return_value = False
        ready = {"launcher_found": True, "hwnd": 1, "startable": True, "status": "开始游戏"}
        lost = {"invoked": False, "reason": "click failed: launcher window is not in front"}
        with (mock.patch.object(launcher, "game_running", return_value=False),
              mock.patch.object(launcher, "restore", return_value=False),
              mock.patch.object(launcher, "_launcher_control",
                                side_effect=[ready, lost, ready, {"invoked": True}]) as control):
            launcher.start_game(stop_event=event)
        self.assertEqual(control.call_args_list, [mock.call(), mock.call(invoke=True)] * 2)

    def test_click_with_uncertain_result_is_not_repeated(self):
        ready = {"launcher_found": True, "hwnd": 1, "startable": True}
        with (mock.patch.object(launcher, "game_running", return_value=False),
              mock.patch.object(launcher, "restore", return_value=False),
              mock.patch.object(launcher, "_launcher_control",
                                side_effect=[ready, {"reason": "launcher control timed out"}]) as control):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                launcher.start_game()
        self.assertEqual(control.call_count, 2)

    def test_other_session_blocks_launch_without_closing_process(self):
        from garden_pilot.sp import launcher as local
        process = types.SimpleNamespace(info={"name": "SilverPalaceLauncherCN.exe"}, pid=902)
        log = mock.Mock()
        with (mock.patch.object(local, "find_game_window", return_value=None),
              mock.patch("psutil.process_iter", return_value=[process]),
              mock.patch("garden_pilot.child_session.win_api.current_session_id", return_value=12),
              mock.patch("garden_pilot.child_session.win_api.process_session_id", return_value=1),
              mock.patch.object(launcher, "start_game") as start):
            self.assertFalse(local.launch_sp(log, threading.Event()))
        start.assert_not_called()
        self.assertIn("其他 Windows 会话 #1", log.call_args.args[0])

    def test_cancel_during_window_scan_never_invokes_button(self):
        event = threading.Event()
        def scan():
            event.set()
            return {"launcher_found": True, "hwnd": 1, "startable": True}
        with (mock.patch.object(launcher, "game_running", return_value=False),
              mock.patch.object(launcher, "_launcher_control", side_effect=scan) as control,
              mock.patch.object(launcher, "restore") as restore):
            launcher.start_game(stop_event=event)
        control.assert_called_once_with()
        restore.assert_not_called()
