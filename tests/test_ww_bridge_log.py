"""鸣潮桥接：启动阶段截图探测噪声不进入流程日志。"""

import unittest

from garden_pilot.ww.bridge import _wants_raw_log_line


class StartupProbeNoiseTests(unittest.TestCase):
    def test_transient_capture_probe_lines_are_dropped(self):
        lines = (
            "2026-12-28 08:12:16,907 ERROR ChildRunnerJob-run_engine start_controller:"
            "waiting for game to start error Selected capture method is not supported by the game or your system!",
            "2026-12-28 08:12:20,416 WARNING ChildRunnerJob-run_engine update:"
            "Windows Graphics Capture did not produce a frame within 1.5s",
            "2026-12-28 08:12:28,729 ERROR ChildRunnerJob-run_engine start_controller:"
            "time out try_capture_a_frame",
            "2026-12-28 08:12:28,729 ERROR ChildRunnerJob-run_engine start_controller:"
            "check_device_error: try_capture_a_frame returned None",
            "2026-12-28 08:12:28,729 ERROR ChildRunnerJob-run_engine start_controller:"
            "waiting for game to start error Capture failed, please check game window",
            "2026-12-28 09:21:08,357 ERROR TaskExecutor bitblt_utils:"
            "capture_by_bitblt exception: BitBlt failed",
            "2026-12-28 08:12:20,416 WARNING Dummy-6 windows_graphics:frame_arrived_callback exit_event.is_set() return",
        )
        for line in lines:
            with self.subTest(line=line):
                self.assertFalse(_wants_raw_log_line(line))

    def test_real_errors_and_warnings_still_surface(self):
        lines = (
            "2026-12-28 07:54:00,000 INFO TaskExecutor CultivationTask:阵亡后地图已打开，查找附近信标",
            "2026-12-28 07:58:37,339 ERROR TaskExecutor DailyTask:run_task_by_class "
            "<class 'src.task.GardenTask.GardenTask'> Traceback",
            "2026-12-28 07:54:28,737 WARNING TaskExecutor Suisui:Suisui concerto fill timed out",
            "2026-12-28 07:53:00,000 ERROR TaskExecutor start_controller:do_start exception: boom",
            "2026-12-28 07:53:00,000 INFO TaskExecutor process:try execute daily",
        )
        for line in lines:
            with self.subTest(line=line):
                self.assertTrue(_wants_raw_log_line(line))


if __name__ == "__main__":
    unittest.main()
