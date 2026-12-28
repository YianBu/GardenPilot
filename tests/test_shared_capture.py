import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.evidence import WindowFrameSource
from garden_pilot.run_reports import RunReportRecorder


class SharedCaptureTests(unittest.TestCase):
    def setUp(self):
        # 模拟窗口查找：固定返回合法窗口，绝不截真实屏幕
        self.enterContext(
            patch(
                "garden_pilot.window.find_game_window",
                return_value=SimpleNamespace(hwnd=1, valid=True),
            )
        )
        # 模拟截图会话：create_capture 返回 (capture, backend)
        self.capture = Mock(last_black_frame=False)
        self.capture.grab.return_value = np.full((40, 60, 3), 120, np.uint8)
        self.enterContext(
            patch(
                "garden_pilot.capture.create_capture",
                return_value=(self.capture, "fake"),
            )
        )
        self.source = WindowFrameSource("sp")

    def _make_report(self, evidence=True):
        report = RunReportRecorder.__new__(RunReportRecorder)
        report.game_keys = ["sp"]
        report._local_capture = True
        if evidence:
            report.evidence = SimpleNamespace(frame_source=self.source)
        else:
            report.evidence = None
        report._grab_capture = Mock(return_value=None)
        return report

    def test_report_sample_frame_uses_latest_frame_ten_times(self):
        frame = self.source()
        self.assertIsNotNone(frame)
        self.capture.grab.assert_called_once()

        report = self._make_report()
        samples = [report._sample_frame() for _ in range(10)]
        for s in samples:
            self.assertIsNotNone(s)
            self.assertEqual(s.shape, (40, 60, 3))
            self.assertEqual(s.dtype, np.uint8)
        # 仍然只有一次抓帧
        self.capture.grab.assert_called_once()

    def test_modified_copy_does_not_affect_original_frame(self):
        frame = self.source()
        self.assertIsNotNone(frame)

        report = self._make_report()
        sampled = report._sample_frame()
        self.assertIsNotNone(sampled)

        # 修改返回副本不应影响缓存中的原帧
        sampled[:] = 0
        self.assertTrue(np.all(frame == 120))

        again = report._sample_frame()
        self.assertTrue(np.all(again == 120))
        self.assertIsNot(frame, again)

        # 修改源帧本身也不影响下一次 latest_frame 的副本？
        # latest_frame 返回副本，修改副本不影响内部缓存
        copy = self.source.latest_frame()
        copy[:] = 0
        self.assertTrue(np.all(self.source.latest_frame() == 120))

    def test_sample_frame_dedup(self):
        with patch("garden_pilot.evidence.time.monotonic") as clock:
            clock.return_value = 50
            self.source()
            report = self._make_report()
            self.assertIsNotNone(report._sample_frame())
            clock.return_value = 51
            self.assertIsNone(report._sample_frame())
            report._grab_capture.assert_called_once()

    def test_sample_frame_mismatched_keys(self):
        self.source()
        report = self._make_report()
        report.game_keys = ["other"]
        self.assertIsNone(report._sample_frame())
        report._grab_capture.assert_called_once()

    def test_fallback_when_no_evidence(self):
        report = self._make_report(evidence=False)
        report._grab_capture = Mock(return_value="fallback")
        self.assertEqual(report._sample_frame(), "fallback")
        report._grab_capture.assert_called_once()

    def test_fallback_when_frame_source_raises(self):
        report = self._make_report()
        report.evidence = SimpleNamespace(
            frame_source=SimpleNamespace(
                game_key="sp",
                latest_frame=Mock(side_effect=RuntimeError("boom")),
            )
        )
        report._grab_capture = Mock(return_value="fallback")
        self.assertEqual(report._sample_frame(), "fallback")
        report._grab_capture.assert_called_once()

    def test_black_frame_clears_cache_and_returns_none(self):
        frame = self.source()
        self.assertIsNotNone(frame)
        self.assertIsNotNone(self.source.latest_frame())

        self.capture.last_black_frame = True
        self.capture.grab.return_value = np.full((40, 60, 3), 0, np.uint8)
        self.assertIsNone(self.source())
        self.assertIsNone(self.source.latest_frame())

        # 黑帧后缓存被清空，报告侧走回退
        report = self._make_report()
        report._grab_capture = Mock(return_value="fallback")
        self.assertEqual(report._sample_frame(), "fallback")

    def test_close_clears_cache_and_does_not_return_stale_frame(self):
        frame = self.source()
        self.assertIsNotNone(frame)
        self.assertIsNotNone(self.source.latest_frame())

        self.source.close()
        self.capture.close.assert_called_once()
        self.assertIsNone(self.source.latest_frame())

        report = self._make_report()
        report._grab_capture = Mock(return_value="fallback")
        self.assertEqual(report._sample_frame(), "fallback")

    def test_window_invalid_closes_and_returns_none(self):
        self.source()
        self.capture.close.reset_mock()
        with patch(
            "garden_pilot.window.find_game_window",
            return_value=SimpleNamespace(hwnd=1, valid=False),
        ):
            self.assertIsNone(self.source())
        self.capture.close.assert_called_once()
        self.assertIsNone(self.source.latest_frame())

    def test_never_valid_frames_switch_capture_backend(self):
        black = np.zeros((40, 60, 3), np.uint8)
        good = np.full((40, 60, 3), 120, np.uint8)
        calls = []

        def create(window, screen, prefer_wgc=True):
            calls.append(prefer_wgc)
            capture = Mock(last_black_frame=True if prefer_wgc else False)
            capture.grab.return_value = black if prefer_wgc else good
            return capture, ("WGC" if prefer_wgc else "PrintWindow")

        with patch("garden_pilot.capture.create_capture", side_effect=create):
            source = WindowFrameSource("wuthering")
            for _ in range(source.FAILURES_BEFORE_SWITCH):
                self.assertIsNone(source())
            self.assertEqual(calls, [True])
            frame = source()
            self.assertIsNotNone(frame)
            self.assertEqual(calls, [True, False])

    def test_transient_black_after_valid_frame_keeps_backend(self):
        self.assertIsNotNone(self.source())
        self.capture.last_black_frame = True
        for _ in range(self.source.FAILURES_BEFORE_SWITCH + 2):
            self.assertIsNone(self.source())
        self.assertTrue(self.source.prefer_wgc)

    def test_grab_returns_none_clears_cache(self):
        self.source()
        self.capture.grab.return_value = None
        self.assertIsNone(self.source())
        self.assertIsNone(self.source.latest_frame())

    def test_report_rejects_wrong_shape_frame(self):
        report = self._make_report()
        bad = np.zeros((40, 60), np.uint8)  # 2D，非 3 通道
        report.evidence = SimpleNamespace(
            frame_source=SimpleNamespace(
                game_key="sp",
                latest_frame=Mock(return_value=bad),
            )
        )
        report._grab_capture = Mock(return_value="fallback")
        self.assertEqual(report._sample_frame(), "fallback")
