"""离线检查子会话准备、实时进度和启动器恢复，不连接真实运行器。"""

import os
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pywintypes
import win32security
from PySide6.QtWidgets import QApplication

from garden_pilot import child_session
from garden_pilot.child_session import launcher, protocol, win_api
from garden_pilot.child_session.manager import ChildSessionManager
from garden_pilot.orchestration.hud import running_snapshot
from garden_pilot.orchestration.sequence import AutoSequence
from garden_pilot.orchestration.serial import Phase
from garden_pilot.run_hud import RunHud
from garden_pilot.themes import THEMES
from garden_pilot.ui_common import append_log_line
from garden_pilot.ui_flow import DailyFlowMixin
from garden_pilot.ui_progress import ProgressPanel
from garden_pilot.ww import launcher_start as ww


class ConnectionTests(unittest.TestCase):
    def sequence(self, remote=True):
        win = Mock(_step=None, _pending_closes=0, _plan_limits=None, _auto_release_pending=False)
        seq = AutoSequence(win)
        seq.build_auto_plans = Mock(return_value=[("engine", ["daily"]), ("worker", ["nte_routine"])])
        manager = Mock()
        with (patch.object(child_session, "dispatch_games", return_value={"nte": remote}),
              patch.object(child_session, "get_manager", return_value=manager)):
            seq.begin_sequence(["daily", "nte_routine"], False)
        return seq, manager

    def test_mixed_plan_waits_before_first_local_game(self):
        seq, manager = self.sequence()
        self.assertEqual(seq.run.phase, Phase.CONNECTING)
        seq.run_next_inner()
        self.assertFalse(seq.run.drain(0))
        self.assertEqual(len(seq.run.pending), 2)
        seq.win._run_next_auto_plan.assert_not_called()
        ready, _, _ = manager.prepare_plan.call_args.args
        ready(True, "")
        ready(True, "")
        self.assertEqual(seq.run.phase, Phase.READY)
        seq.win._run_next_auto_plan.assert_called_once()

    def test_local_plan_skips_connection(self):
        seq, manager = self.sequence(False)
        manager.prepare_plan.assert_not_called()
        seq.win._run_next_auto_plan.assert_called_once()

    def test_stop_discards_late_callback(self):
        seq, manager = self.sequence()
        ready, log, cancelled = manager.prepare_plan.call_args.args
        seq.end_run()
        self.assertTrue(cancelled())
        seq.win._append_schedule_log.reset_mock()
        log("过期")
        ready(True, "")
        seq.win._append_schedule_log.assert_not_called()
        seq.win._run_next_auto_plan.assert_not_called()

    def test_failed_connection_never_launches(self):
        seq, manager = self.sequence()
        manager.prepare_plan.call_args.args[0](False, "登录超时")
        self.assertTrue(seq.state._auto_run_failed)
        self.assertIn("登录超时", seq.state._auto_error)
        seq.win._finish_auto_sequence.assert_called_once()
        seq.win._run_next_auto_plan.assert_not_called()

    def test_old_or_inactive_session_cannot_pass_handshake(self):
        manager = Mock()
        manager._client.ping.return_value = dict(session=17, pid=31, build=protocol.BUILD_ID)
        for sid, state, expected in [(18, "Active", False), (17, "Disconnected", False), (17, "Active", True)]:
            with (patch.object(win_api, "child_session_id", return_value=sid),
                  patch.object(win_api, "session_state", return_value=state)):
                self.assertEqual(ChildSessionManager._ping_runner(manager), expected)

    def test_recheck_before_gui_starts_first_step(self):
        for sid, busy, build, expected in [(17, False, protocol.BUILD_ID, True),
                                           (18, False, protocol.BUILD_ID, False),
                                           (17, True, protocol.BUILD_ID, False),
                                           (17, False, "old", False)]:
            manager = Mock()
            manager.ensure_ready.return_value = (True, "")
            manager._runner_info = dict(session=17, busy=busy, build=build)
            ready = Mock()
            with (patch.object(threading, "Thread") as thread,
                  patch.object(win_api, "child_session_id", return_value=sid),
                  patch.object(win_api, "session_state", return_value="Active")):
                ChildSessionManager.prepare_plan(manager, ready, Mock(), lambda: False)
                thread.call_args.kwargs["target"]()
                manager._gui_call.emit.call_args.args[0]()
                self.assertEqual(ready.call_args.args[0], expected)

    def test_wait_for_user_and_desktop_before_start(self):
        host = Mock()
        host._ping_runner.side_effect = [False, False, True]
        with (patch.object(win_api, "child_session_id", return_value=17),
              patch.object(win_api, "session_user_sid", side_effect=[None, "sid", "sid"]),
              patch.object(launcher, "desktop_process_ids", side_effect=[[], [123]]),
              patch.object(launcher.host, "sync_runner_config"),
              patch.object(launcher, "launch_runner_in_session", return_value=(True, "")) as launch,
              patch("garden_pilot.child_session.manager.time.sleep") as sleep):
            self.assertEqual(ChildSessionManager._launch_runner_and_wait(host, 17, True), (True, ""))
            self.assertEqual(sleep.call_count, 2)
            launch.assert_called_once()

    def test_switched_session_and_cancel_never_start(self):
        host = Mock()
        host._ping_runner.return_value = False
        with (patch.object(win_api, "child_session_id", return_value=18),
              patch.object(launcher, "launch_runner_in_session") as launch):
            for stop in (True, False):
                ok, _ = ChildSessionManager._launch_runner_and_wait(host, 17, True, cancelled=lambda: stop)
                self.assertFalse(ok)
            launch.assert_not_called()

    def test_system_service_other_user_and_session_cannot_start(self):
        user = win32security.ConvertStringSidToSid("S-1-5-21-1-2-3-1001")
        for sid, session in (("S-1-5-18", 17), ("S-1-5-19", 17), ("S-1-5-20", 17),
                             ("S-1-5-21-1-2-3-1002", 17), ("S-1-5-21-1-2-3-1001", 18)):
            actual = win32security.ConvertStringSidToSid(sid)
            with (patch.object(win32security, "GetTokenInformation", side_effect=[session, (actual, 0)]),
                  patch.object(win_api, "session_user_sid", return_value=user),
                  patch.object(launcher, "_advapi32") as api):
                ok, _, _ = launcher._create_process_as_user(Mock(value=1), 17, "", "", True)
                self.assertFalse(ok)
                api.assert_not_called()
        with (patch.object(win32security, "GetTokenInformation", side_effect=[17, (user, 0)]),
              patch.object(win_api, "session_user_sid", return_value=user)):
            self.assertTrue(win_api.token_matches_session(1, 17))
        with patch.object(win32security, "GetTokenInformation", side_effect=pywintypes.error(5, "query", "")):
            self.assertFalse(win_api.token_matches_session(1, 17))


class DisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_repeats_preserve_previous_rows(self):
        panel = ProgressPanel()
        self.addCleanup(panel.deleteLater)
        panel.log.setPlainText("06:47:23 旧记录\n06:47:26 等待退出")
        for _ in range(20):
            append_log_line(panel.log, "加载启动器")
        self.assertEqual(panel.log.blockCount(), 3)
        self.assertEqual(panel.timeline.events[0][1], "加载启动器（×20）")
        self.assertEqual(panel.timeline.events[1][:2], ("06:47:26", "等待退出"))
        append_log_line(panel.log, "已启动")
        self.assertEqual(panel.log.blockCount(), 4)

    def test_hud_theme_switch_preserves_progress_and_header_controls(self):
        from garden_pilot.run_hud import HudRow
        from garden_pilot.ui_landscapes import landscape

        hud = RunHud()
        self.addCleanup(hud.deleteLater)
        hud.present(running=True, caption="running", title="二重螺旋每日",
                    rows=[HudRow("登录", state="running", timeline=True)])
        hud._started_at -= 36000
        hud._refresh_elapsed()
        started = hud._started_at
        for theme in THEMES.values():
            with (patch("garden_pilot.run_hud.current_theme", return_value=theme),
                  patch("garden_pilot.run_hud.landscape", wraps=landscape) as art):
                hud._apply_palette()
                hud.adjustSize()
                hud.grab()
                art.assert_called_with(theme, "preview")
                self.assertEqual(hud._started_at, started)
                self.assertEqual(hud._rows[0].glyph._state, "running")
                self.assertEqual(hud.title.geometry().center().y(), hud.stop_button.geometry().center().y())
                self.assertGreaterEqual(hud.title.width(), hud.title.fontMetrics().horizontalAdvance(hud.title.text()))
                self.assertGreater(hud.title.x(), 0)
                controls = (hud.title, hud.dot, hud.elapsed, hud.stop_button, hud.close_button)
                for left, right in zip(controls, controls[1:]):
                    self.assertLess(left.geometry().right(), right.x())
                self.assertFalse(hud.stop_button.isHidden())

    def test_hud_is_standalone_topmost_and_survives_main_window_minimize(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        from garden_pilot.run_hud import HudRow
        from garden_pilot.window_hud import HudWindowMixin

        class Host(HudWindowMixin):
            _run_hud = None

        host = Host()
        hud = host._ensure_run_hud()
        self.addCleanup(hud.deleteLater)
        self.assertIsNone(hud.parent())
        flags = hud.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(flags & Qt.WindowType.Tool)
        self.assertFalse(hud.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))

        main = QWidget()
        self.addCleanup(main.deleteLater)
        main.show()
        hud.present(running=True, caption="running", title="鸣潮每日",
                    rows=[HudRow("登录", state="running", timeline=True)])
        hud.reveal()
        main.showMinimized()
        self.qt.processEvents()
        self.assertTrue(hud.isVisible())
        main.close()
        hud.close()

    def test_hud_header_fade_has_no_seam_at_fractional_scaling(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QImage, QPainter
        from garden_pilot.run_hud import HudRow

        with patch("garden_pilot.ui_theme._active_theme", THEMES["sakura"]):
            hud = RunHud()
            self.addCleanup(hud.deleteLater)
            hud.present(running=True, caption="running", title="鸣潮每日",
                        rows=[HudRow("登录", state="running", timeline=True)])
            hud.adjustSize()
            self.qt.processEvents()
            hud.grab()  # 先触发布局，标题的 x 才有效
            self.qt.processEvents()
            right = hud.title.x()
            self.assertGreater(right, 0)
            hx, hy = 17, 11  # 头部在悬浮窗内的左上角（阴影边距 + 卡片边框）
            with patch("garden_pilot.run_hud.current_theme", return_value=THEMES["sakura"]):
                for dpr in (1.0, 1.25, 1.5, 1.75):
                    with self.subTest(dpr=dpr):
                        image = QImage(int(hud.width() * dpr), int(hud.height() * dpr),
                                       QImage.Format.Format_ARGB32_Premultiplied)
                        image.setDevicePixelRatio(dpr)
                        image.fill(Qt.GlobalColor.transparent)
                        painter = QPainter(image)
                        hud.render(painter, QPoint(0, 0))
                        painter.end()
                        # 标题左缘上一列应是渐变完的顶部底色，不能露出深色竖向分界线。
                        x = int((hx + right) * dpr) - 1
                        color = image.pixelColor(x, int((hy + 4) * dpr))
                        deviation = sum(
                            abs(a - b) for a, b in zip(color.getRgb()[:3], (255, 241, 240))
                        )
                        self.assertLess(deviation, 24)

    def test_hud_completed_mark_matches_game_library_on_theme_switch(self):
        from garden_pilot.run_hud import HudRow
        from garden_pilot.ui_art import glyph

        hud = RunHud()
        self.addCleanup(hud.deleteLater)
        hud.present(running=True, caption="running", title="异环每日", rows=[HudRow("登录", state="done", timeline=True)])
        mark = hud._rows[0].glyph
        for theme in THEMES.values():
            with (self.subTest(theme=theme.key), patch("garden_pilot.ui_theme._active_theme", theme),
                  patch("garden_pilot.ui_flow.glyph", wraps=glyph) as symbol):
                hud._apply_palette()
                self.assertEqual(mark.number, 1)
                mark.grab()
                symbol.assert_called_with("harvest", mark.width())

    def test_daily_timeline_preserves_numbers_details_and_clears_on_finish(self):
        from garden_pilot.run_hud import HudRow
        from garden_pilot.ui_flow import StepRow

        board = DailyFlowMixin()
        board.progress_game = "wuthering"
        board._run_step_keys = ["launch", "login", "farm"]
        board._step_states = {"launch": "failed"}
        board._step_widgets = {}
        for key, name, detail in [("launch", "游戏启动", "正在启动游戏并等待登录…"),
                                  ("login", "大世界", ""), ("farm", "体力副本", "凝素领域 · 序号 1")]:
            step = StepRow()
            self.addCleanup(step.deleteLater)
            step.update_step(name, board._step_states.get(key, "pending"), detail)
            board._step_widgets[key] = step
        state = SimpleNamespace(_parallel_run=None, ww_engine_worker=object(), _active_ww_engine_label="鸣潮每日",
                                active_ww_engine_status_label=None, _background_plan_name="", _auto_sequence_active=True,
                                _step=SimpleNamespace(mode="daily", daily_page=board))
        snap = running_snapshot(state)
        self.assertEqual(snap["title"], "鸣潮每日")
        hud = RunHud()
        self.addCleanup(hud.deleteLater)
        hud.present(running=True, caption="running", title=snap["title"], rows=snap["rows"])
        hud.adjustSize()
        hud.grab()
        first, second, third = hud._rows
        self.assertEqual([r.glyph.number for r in hud._rows], [1, 2, 3])
        self.assertEqual(first.property("state"), "failed")
        self.assertFalse(first._last)
        self.assertTrue(third._last)
        self.assertTrue(second.detail.isHidden())
        self.assertEqual(third.detail.text(), "凝素领域 · 序号 1")
        self.assertFalse(third.detail.isHidden())
        self.assertLess(second.height(), first.height())
        hud.present(running=False, caption="done", title=snap["title"],
                    rows=[HudRow("本次运行", "已完成", "done", "run")])
        self.assertEqual(first.glyph.number, 0)
        self.assertTrue(first._last)
        self.assertFalse(first.action.isHidden())
        self.assertTrue(second.isHidden() and third.isHidden())

    def test_hud_follows_running_board_and_has_one_stop(self):
        board = DailyFlowMixin()
        board.progress_game = "nte"
        board._run_step_keys = ["login", "play"]
        board._step_states = {"login": "done", "play": "running"}
        board._step_widgets = {k: SimpleNamespace(title=Mock(text=Mock(return_value=v)),
                                                 detail=Mock(text=Mock(return_value="")))
                               for k, v in (("login", "登录"), ("play", "排球之星"))}
        state = SimpleNamespace(_parallel_run=None, ww_engine_worker=None, nte_launch_worker=None,
                                worker=SimpleNamespace(task_keys=["nte_routine"], current_key="nte_routine"),
                                _active_step_target=board, _auto_sequence_active=True, _background_plan_name="")
        snap = running_snapshot(state)
        self.assertEqual(snap["title"], "异环每日")
        self.assertEqual([(r.title, r.state) for r in snap["rows"]], [("登录", "done"), ("排球之星", "running")])
        hud = RunHud()
        self.addCleanup(hud.deleteLater)
        clicked = Mock()
        hud.stop_requested.connect(clicked)
        for passive in (False, True, False):
            hud.present(running=True, caption="running", title=snap["title"], rows=snap["rows"],
                        passthrough=passive)
            self.assertEqual(hud.stop_button.isHidden(), passive)
            self.assertTrue(hud.footer.isHidden())
            self.assertTrue(all(r.detail.isHidden() and r.action.isHidden() for r in hud._rows))
        hud.stop_button.click()
        clicked.assert_called_once()
        board._step_states["play"] = "done"
        self.assertEqual(running_snapshot(state)["rows"][-1].state, "done")


class LauncherTests(unittest.TestCase):
    def simulate(self, detections, visible=True, on_update=None):
        stop = threading.Event()
        log, preview = Mock(), Mock()
        clock = [100.0]

        def advance(seconds):
            clock[0] += seconds

        stop.wait = advance
        window = SimpleNamespace(valid=True, title="库洛游戏", hwnd=10)
        with (patch.object(ww, "find_wuthering_kuro_launcher", return_value="launcher.exe"),
              patch.object(ww, "find_game_window", return_value=None),
              patch.object(ww, "find_launcher_window", return_value=window),
              patch.object(ww, "start_launcher_process", return_value=True) as wake,
              patch.object(ww, "_restore", return_value=visible),
              patch.object(ww, "_frame", return_value=SimpleNamespace(shape=(1080, 1920, 3))),
              patch.object(ww, "_click_point") as click,
              patch.object(ww, "TextRecognizer") as ocr,
              patch.object(ww, "time") as timer):
            timer.monotonic.side_effect = lambda: clock[0]
            timer.sleep.side_effect = advance
            if callable(detections):
                ocr.return_value.detections.side_effect = lambda _: detections(clock[0])
            else:
                ocr.return_value.detections.return_value = detections
            self.assertFalse(ww.launch_ww_via_launcher(log, stop, timeout=110, on_frame=preview,
                                                       on_update=on_update))
        return wake.call_count, click.call_count, preview.call_count, log.call_args.args[0]

    def test_empty_window_wakes_once(self):
        self.assertEqual(self.simulate([])[:3], (1, 0, 2))
        self.assertEqual(self.simulate([], False)[:3], (1, 0, 0))

    def test_update_once_then_start_after_normal_deadline(self):
        update = Mock()
        def buttons(now):
            text = "更新" if now < 115 else "校验中" if now < 215 else "进入游戏"
            return [(text, 1600, 950, 160, 44)]
        with patch.object(ww, "UPDATE_WAIT_SECONDS", 150):
            wake, clicks, frames, message = self.simulate(buttons, on_update=update)
        update.assert_called_once()
        self.assertEqual((wake, clicks), (0, 2))
        self.assertGreater(frames, 0)
        self.assertIn("点击进入游戏", message)

    def test_update_needs_unique_stable_button(self):
        button = ("更新", 1600, 950, 160, 44)
        with patch.object(ww, "UPDATE_WAIT_SECONDS", 120):
            for detections in ([button, button], [("更新公告", *button[1:])],
                               [button, ("正在下载", 1200, 960, 100, 30)],
                               lambda now: [button] if now == 100 else []):
                self.assertEqual(self.simulate(detections)[1], 0)

    def test_no_reopen_during_update_login_or_game_start(self):
        for label in ("正在更新", "账号登录", "进入游戏"):
            wake, click, _, _ = self.simulate([(label, 1600, 950, 160, 44)])
            self.assertEqual(wake, 0)
            self.assertEqual(click, int(label == "进入游戏"))
