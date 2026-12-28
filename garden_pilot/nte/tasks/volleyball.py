"""异环（NTE）· 排球之星：完整的类原版排球流程。

完整流程位于 ``garden_pilot/nte/combat_vendor/nte_combat/tasks/VolleyballTask.py``，
包含发球、扣球、四传重置、经验刷取、三星通关，以及按两次球员点击执行的周赛。
"""

from __future__ import annotations

import threading
import time

import cv2
import numpy as np

from ..base import NteTask
from ...errors import StopRequested

WHITE = {"r": (244, 255), "g": (244, 255), "b": (244, 255)}
SPIKE_BLUE = {"r": (71, 100), "g": (155, 175), "b": (167, 187)}
SERVICE_UPPER = (0.947, 0.405, 0.965, 0.419)
SERVICE_LOWER = (0.947, 0.514, 0.965, 0.530)
SPIKE_BOX = (0.8562, 0.8500, 0.9137, 0.9243)
WEEKLY_LINE_HSV_LOW = (18, 140, 140)
WEEKLY_LINE_HSV_HIGH = (38, 255, 255)
WEEKLY_COURT_MIN_RATIO = 0.012

MODE_NAMES = {"wc": "自动周赛"}


class NteVolleyballTask(NteTask):
    key = "nte_volleyball"
    name = "异环-排球之星"
    group = "其他"
    mode_name = "自动周赛"
    requires_ocr = False
    requires_foreground = True

    def _in_match(self) -> bool:
        return (
            self.find("exit_1", threshold=0.7) is not None
            or self.find("exit_2", threshold=0.7) is not None
        )

    def _is_service(self) -> bool:
        return self.find_color_percentage(SERVICE_UPPER, WHITE) > self.find_color_percentage(
            SERVICE_LOWER, WHITE
        )

    def _is_spike(self) -> bool:
        return self.find_color_percentage(SPIKE_BOX, SPIKE_BLUE) > 0.06

    def run(self) -> None:
        """Delegate to the complete original volleyball task."""
        settings = self.settings
        test_mode = str(getattr(settings, "volleyball_mode", "wc")).lower() == "test"
        # Volleyball starts from the open world and opens 都市大亨 with F5.
        # Wait for the team bar (login/loading included) instead of
        # treating a not-yet-ready client as "no login needed".
        self.test_mode = test_mode
        if test_mode:
            self.log_info("排球测试模式：不等待大世界、不做赛前导航，直接执行比赛内操作")
        else:
            self.ensure_main()
        minutes = float(getattr(settings, "volleyball_minutes", 15.0))
        self.status(self.name)
        mode_name = getattr(self, "mode_name", MODE_NAMES["wc"])
        self.log_info(
            f"使用完整原版排球流程：{mode_name}，"
            f"运行 {minutes:g} 分钟"
        )
        from ..combat_runner import run_volleyball_task

        errors = []
        ok = run_volleyball_task(settings, self.log_info, self.stopped, on_error=errors.append)
        if self.stopped():
            self.status("已停止")
            return
        returned = None if test_mode else self._return_to_world()
        if not ok:
            self.status("失败")
            reason = errors[-1] if errors else "未收到比赛结果"
            if returned is not None:
                reason += "，已回到大世界" if returned else "，未确认返回大世界"
            raise RuntimeError(f"{self.name}未完成：{reason}")
        self.status("已完成")
        self.evidence = "测试模式，不计周常" if test_mode else "已确认冠军结算或激励金满额"
        self.log_info(f"{self.name}结束")

    def _return_to_world(self) -> bool:
        """排球结束后可能还停在比赛/菜单里，多按几次 ESC 回到大世界。"""
        # A completed weekly match can leave a court/cinematic view that still
        # exposes the HP bar.  Close the top layer once before trusting the
        # team check, so the task does not finish on the result screen.
        self._close_result_screen()
        self.press_foreground("esc", times=1, interval=0.3)
        self.sleep(1.2)
        for _ in range(6):
            if self._close_result_screen():
                continue
            if self.is_in_team():
                self.sleep(0.8)
                if self.is_in_team():
                    self.log_info("已回到大世界")
                    return True
            self.log_info(f"{self.name}结束，按 ESC 返回大世界")
            self.press_foreground("esc", times=1, interval=0.3)
            self.sleep(1.2)
        self.log_warning(f"{self.name}结束，但未确认回到大世界")
        return False

    def _close_result_screen(self) -> bool:
        """Weekly tournament results can use a generic top-right X close button."""
        try:
            box = self.find("volleyball_result_close", threshold=0.72)
        except Exception:
            box = None
        if box is None:
            return False
        self.log_info("关闭周常排球结算界面")
        self.click(box=box, after_sleep=2.0)
        self.sleep(0.8)
        return True


class NteVolleyballEnergyTask(NteVolleyballTask):
    """Play rookie volleyball until the open-world energy counter reaches 0."""

    key = "nte_volleyball_energy"
    name = "异环-排球清活力"
    mode_name = "清活力"
    requires_ocr = True
    COURT_BOX = (0.55, 0.44, 0.84, 0.64)

    def run(self) -> None:
        from ..combat_runner import run_volleyball_energy_task
        from ..launcher import close_nte_session, launch_nte

        from ...weekly import week_key
        from .. import energy
        from ..settings import load_settings

        self._owned_capture = None
        scheduled = getattr(self, "scheduled", False)
        week = getattr(self, "run_week", week_key())
        balance = None
        progressed = False
        self.failure_state = "uncertain"
        self.status(self.name)

        def allowed():
            return not self.stopped() and energy.can_start(week, scheduled=scheduled)

        def enabled():
            return not scheduled or energy.KEY in load_settings().extra_tasks

        def observe(value):
            nonlocal balance, progressed, deadline
            if balance is not None and value < balance:
                progressed = True
                deadline = time.monotonic() + 600
            balance = value

        stop_event = threading.Event()

        def watch_stop():
            while not stop_event.wait(0.25):
                if not allowed() or not enabled():
                    stop_event.set()

        threading.Thread(target=watch_stop, daemon=True).start()
        reason = "未能核验活力"
        try:
            for attempt in range(2):
                self.check_stop()
                if not allowed() or not enabled():
                    reason = "功能关闭或已到刷新保护时间，取消开局"
                    break
                try:
                    if attempt:
                        self.log_info("排球清活力：本轮仅重启一次，重入后复读地图")
                        if not close_nte_session(self.log_info):
                            reason = "未能关闭旧客户端"
                            break
                        if not allowed() or not launch_nte(self.log_info, stop_event, timeout=300):
                            reason = "未能重新启动客户端"
                            break
                        if not self._wait_for_window():
                            reason = "未能重新绑定窗口"
                            break
                    self._prepare_client(180)
                    if not self.safe_to_continue():
                        reason = "未确认返回大世界，未打开地图"
                        break
                    deadline = time.monotonic() + 600

                    def can_start():
                        return not stop_event.is_set() and allowed() and time.monotonic() < deadline

                    result = run_volleyball_energy_task(
                        self.settings, self.log_info, lambda: not can_start(),
                        probe_only=False, can_start=can_start, progress=observe,
                    )
                except StopRequested:
                    raise
                except Exception as error:
                    reason = str(error)
                    break
                self.check_stop()
                reason = result.get("reason") or result.get("error") or "未确认清空"
                if result.get("completed") and week == week_key():
                    self.evidence = reason
                    self.status("已完成")
                    energy.cancel()
                    return
                if not (result.get("need_relaunch") or time.monotonic() >= deadline):
                    break
            self.check_stop()
            if scheduled and allowed() and enabled():
                due = energy.defer(week, reason=reason, balance=balance, progress=progressed)
                if due:
                    self.log_info(f"清活力待核验，最早 {due:%H:%M} 空闲时复查")
            raise RuntimeError(reason)
        finally:
            stop_event.set()
            if self.stopped() or (scheduled and not enabled()):
                energy.cancel()
            if self._owned_capture is not None:
                self._owned_capture.close()

    def _rebind_window(self) -> bool:
        """Refresh capture/input after the client was closed and relaunched."""
        from ...capture import create_capture
        from ...child_session import in_runner
        from ...games import get_game
        from ...window import find_game_window

        try:
            window = find_game_window("nte")
            if window is None:
                return False
            current = getattr(self.capture, "window", None)
            if current is not None and getattr(current, "hwnd", None) == window.hwnd:
                self.input.hwnd = window.hwnd
                self.input.client_size = window.client_rect
                self.input.use_foreground = True
                self._foreground = None
                self.frame = None
                return True
            capture, backend = create_capture(
                window, screen=get_game("nte").screen, prefer_wgc=not in_runner()
            )
            if self._owned_capture is not None:
                try:
                    self._owned_capture.close()
                except Exception:
                    pass
            self._owned_capture = capture
            self.capture = capture
            # Keep the same GameInput object: the shared task runner may hand
            # it to the next task in the same game group.
            self.input.hwnd = window.hwnd
            self.input.client_size = window.client_rect
            self.input.use_foreground = True
            self._foreground = None
            self.frame = None
            self.log_info(f"排球清活力：重新绑定异环窗口（{backend}）")
            return True
        except Exception as error:  # noqa: BLE001 - retry on the next poll
            self.log_info(f"排球清活力：重新绑定窗口失败：{error}")
            return False

    def _wait_for_window(self, timeout: float = 120.0) -> bool:
        deadline = time.time() + max(5.0, timeout)
        while time.time() < deadline:
            if self.stopped():
                return False
            if self._rebind_window():
                return True
            self.sleep(2.0)
        return False

    def _at_court(self) -> bool:
        return (
            self.find(
                "volleyball_start_prompt",
                threshold=0.70,
                box=self.COURT_BOX,
            )
            is not None
        )

    def _at_rookie_court(self) -> bool:
        """The weekly stadium also shows 开始比赛, so check its court lines."""
        return self._at_court() and not self._weekly_court_visual()

    def _weekly_court_visual(self) -> bool:
        """The weekly arena keeps yellow court/seating lines."""
        frame = self.frame
        if frame is None or not frame.size:
            return False
        height, width = frame.shape[:2]
        crop = frame[
            int(height * 0.10) : int(height * 0.98),
            int(width * 0.02) : int(width * 0.92),
        ]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array(WEEKLY_LINE_HSV_LOW, np.uint8),
            np.array(WEEKLY_LINE_HSV_HIGH, np.uint8),
        )
        return float((mask > 0).mean()) >= WEEKLY_COURT_MIN_RATIO

    def _prepare_client(self, time_out: float = 600) -> None:
        """Log in when needed and wait for the open world before starting."""
        if not self.refresh_quiet():
            self.ensure_main(time_out)
            return
        if self.is_login_screen():
            self.ensure_main(time_out)
            return
        if self._at_rookie_court() or self.is_in_team():
            return
        if self._close_result_screen():
            self.sleep(1.5)
            if not self.refresh_quiet():
                return
            if self._at_rookie_court() or self.is_in_team():
                return
        if self._in_match():
            # A running match is left to the engine, which can finish it.
            return
        self.log_info("排球清活力：启动前等待进入大世界…")
        self.ensure_main(time_out)
