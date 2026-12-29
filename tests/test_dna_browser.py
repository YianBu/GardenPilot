"""二重螺旋（DNA）· 云游戏退出与内容区尺寸回归测试。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from garden_pilot.dna import engine_config, engine_main, settings
from gpcore.device.capture_methods import browser


class DailyReceiptTests(unittest.TestCase):
    def simulate(self, *after):
        from garden_pilot.dna.engine import daily
        cls = daily.DnaDailyClaimTask
        task = SimpleNamespace(click_ui_coord=Mock(), click_relative=Mock(), click_box_random=Mock(),
                               log_info=Mock(), info_set=Mock(), _open_menu=Mock())
        for method in ("_names", "_handle_blank", "_click_text", "_is_memo_page", "_verify_200"):
            setattr(task, method, getattr(cls, method).__get__(task))
        frames = iter([["全部领取"]] * 3 + list(after))
        task._refresh_texts = lambda: [SimpleNamespace(name=n) for n in next(frames, [])]
        tick = 0
        def advance(delay):
            nonlocal tick
            tick += delay
        task.sleep = advance
        clock = SimpleNamespace(time=lambda: tick, monotonic=lambda: tick)
        self.task = task
        with patch.object(daily, "time", clock):
            cls.run(task)

    def test_weak_or_network_prompt_never_confirms_or_resubmits(self):
        for text in ("点击任意处继续", "网络错误", "查看奖励一览说明", "确定"):
            with self.subTest(text=text), self.assertRaisesRegex(RuntimeError, "待核验"):
                self.simulate([text])
            self.assertTrue(self.task.claim_pending)
            self.task.info_set.assert_not_called()
            self.task.click_ui_coord.assert_called_once()
            self.task._open_menu.assert_not_called()

    def test_delayed_reward_and_already_claimed(self):
        for text in ("获得物品", "奖励一览", "200 档已领取"):
            self.simulate(["点击任意处继续"], [], [text, "点击空白处"])
            self.task.info_set.assert_called_once_with("daily_claimed", True)
            self.assertFalse(self.task.claim_pending)
            self.task.click_ui_coord.assert_called_once()


class DnaBrowserExitTests(unittest.TestCase):
    def run_daily(self, *, scheduled=False, exit_after=False, stop=False, fail=False):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.addCleanup(os.chdir, Path.cwd())
        status = root / "status.json"
        stop_file = root / "stop.flag"
        argv = ["engine", "--task", "dna_daily", "--status-file", str(status),
                "--stop-file", str(stop_file), "--frame-file", str(root / "frame.jpg")]
        if scheduled:
            argv.append("--close-on-finish")
        capture = SimpleNamespace(keep_browser_on_close=True)
        app = Mock(device_manager=SimpleNamespace(config={}, capture_method=capture))
        app.get_onetime_task.side_effect = lambda cls: SimpleNamespace(info={}, config={})
        app.quit.side_effect = lambda: setattr(app, "kept", capture.keep_browser_on_close)

        def run_task(app, task, *args):
            if getattr(task, "weekly_progress_check", False):
                if stop:
                    stop_file.touch()
                elif fail:
                    raise RuntimeError("迷津周检：没有走到迷津主界面")
                else:
                    task.info["迷津周常已核验"] = True
                    status.with_suffix(".ack").touch()
            elif hasattr(task, "forced_mode"):
                task.daily_mode = task.forced_mode
            elif hasattr(task, "daily_round_limit"):
                task.daily_done = True
            else:
                task.info.update(daily_claimed=True, bard_claimed=True, guild_claimed=True)

        self.enterContext(patch.object(sys, "argv", argv))
        self.enterContext(patch.object(engine_config, "ensure_home", return_value=root))
        self.enterContext(patch("gpcore.GPCore", return_value=app))
        self.enterContext(patch.object(engine_main, "_run_task_keep_runtime", run_task))
        self.enterContext(patch.object(engine_main, "weekly_due", return_value=True))
        self.enterContext(patch.object(settings, "load_mijin_task_config", return_value={}))
        self.enterContext(patch.object(settings, "load_settings",
                                       return_value=settings.DnaDailySettings(exit_after=exit_after)))
        with patch.object(engine_main.traceback, "print_exc"):
            code = engine_main.main()
        app.quit.assert_called_once()
        return code, json.loads(status.read_text(encoding="utf-8")), app.kept

    def test_scheduled_weekly_failure_closes_and_preserves_error(self):
        code, status, kept = self.run_daily(scheduled=True, fail=True)
        self.assertEqual((code, status["state"], kept), (2, "error", False))
        self.assertIn("迷津周检", status["error"])
        self.assertEqual(status["results"][-1]["outcome"], "uncertain")

    def test_exit_option_closes_on_failure(self):
        code, status, kept = self.run_daily(exit_after=True, fail=True)
        self.assertEqual((code, status["state"], kept), (2, "error", False))

    def test_stop_wins_over_schedule_and_exit_option(self):
        code, status, kept = self.run_daily(scheduled=True, exit_after=True, stop=True)
        self.assertEqual((code, status["state"], kept), (0, "stopped", True))

    def test_manual_without_exit_keeps_window(self):
        code, status, kept = self.run_daily()
        self.assertEqual((code, status["state"], kept), (0, "finished", True))

    def test_scheduled_success_closes(self):
        code, status, kept = self.run_daily(scheduled=True)
        self.assertEqual((code, status["state"], kept), (0, "finished", False))


class DnaViewportTests(unittest.TestCase):
    def setUp(self):
        self.gui = self.enterContext(patch.object(browser, "win32gui"))
        self.gui.IsIconic.return_value = False
        self.gui.GetWindowLong.return_value = 0
        self.gui.ClientToScreen.return_value = (100, 200)
        config = engine_config.build_config()["browser"]
        self.capture = SimpleNamespace(hwnd=42, config=config, _size=config["resolution"],
                                       get_viewport_rect=Mock())

    def geometry(self, width, height):
        # Edge 左右及下方各有 4 像素边框，上方工具栏高 127 像素。
        self.gui.GetWindowRect.return_value = (0, 0, width + 24, height + 139)
        self.gui.GetClientRect.return_value = (0, 0, width + 8, height + 131)
        self.capture.get_viewport_rect.return_value = (104, 327, 104 + width, 327 + height)
        return browser.BrowserCaptureMethod.update_window_geometry(self.capture)

    def test_resize_both_directions_including_thin_borders(self):
        for size in [(1876, 961), (1276, 571), (1597, 897)]:
            with self.subTest(size=size):
                self.gui.SetWindowPos.reset_mock()
                self.assertFalse(self.geometry(*size))
                self.gui.SetWindowPos.assert_called_once()
                self.assertEqual(self.gui.SetWindowPos.call_args.args[4:6], (1624, 1039))

    def test_correct_size_keeps_capture_origin(self):
        self.assertTrue(self.geometry(1600, 900))
        self.assertEqual((self.capture.x_offset, self.capture.y_offset), (4, 127))
        self.gui.SetWindowPos.assert_not_called()

    def test_minimized_window_is_left_alone(self):
        self.gui.IsIconic.return_value = True
        self.assertFalse(self.geometry(800, 600))
        self.gui.SetWindowPos.assert_not_called()
        self.gui.ShowWindow.assert_not_called()

    def test_unlocked_browser_is_not_shrunk(self):
        self.capture.config.pop("lock_viewport")
        self.assertTrue(self.geometry(1876, 961))
        self.gui.SetWindowPos.assert_not_called()
