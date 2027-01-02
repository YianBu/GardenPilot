"""Shared engine dispatch and settings contracts without a real game window."""

import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from garden_pilot.runtime.engine.dispatch import EngineDispatch
from garden_pilot.runtime.engine.errors import CaptureException, ExecutorBusyException
from garden_pilot.runtime.engine.settings import Config, ConfigOption, GlobalConfig
from garden_pilot.runtime.engine.start import EngineStart
from garden_pilot.runtime.engine.worker import ExitEvent, Handler
from garden_pilot.settings_io import SettingsError


class ConfigStoreTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.folder = Path(temp)
        self.path = self.folder / "task.json"

    def test_reopening_fills_defaults_without_erasing_settings_from_another_version(self):
        previous = b'{"speed":2,"plugin":{"name":"older"}}'
        self.path.write_bytes(previous)
        config = Config("task", {"speed": 1, "enabled": False}, self.folder)
        self.assertEqual(config, {"speed": 2, "enabled": False, "plugin": {"name": "older"}})
        self.assertEqual(self.path.read_bytes(), previous)
        config.update(speed=5, enabled=True)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8")),
                         {"speed": 5, "enabled": True, "plugin": {"name": "older"}})

    def test_invalid_document_preserves_original(self):
        for corrupted in (b"{bad", b"[]", b"\xff"):
            with self.subTest(data=corrupted):
                self.path.write_bytes(corrupted)
                with self.assertRaises(SettingsError):
                    Config("task", {"enabled": False}, self.folder)
                self.assertEqual(self.path.read_bytes(), corrupted)

    def test_every_mutation_rolls_back_when_replace_fails(self):
        config = Config("task", {"speed": 1, "enabled": False}, self.folder)
        config["speed"] = 2
        original = self.path.read_bytes()
        operations = (
            lambda: config.update(speed=4, enabled=True),
            lambda: config.__delitem__("speed"),
            lambda: config.pop("speed"),
            config.popitem, config.clear, config.reset_to_default,
            lambda: config.setdefault("extra", 2),
            lambda: config.__ior__({"enabled": True}),
        )
        for operation in operations:
            with self.subTest(operation=operation), patch.object(Path, "replace", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    operation()
                self.assertEqual(config, {"speed": 2, "enabled": False})
                self.assertEqual(self.path.read_bytes(), original)
                self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_validation_rejection_and_default_values_are_independent(self):
        default = {"positions": [], "speed": 1}
        first = Config("task", default, self.folder, lambda k, v: (k != "speed" or v > 0, "无效速度"))
        second = Config("another", default, self.folder)
        first["positions"].append([100, 200])
        self.assertEqual(first.get_default("positions"), [])
        self.assertEqual(second["positions"], [])
        with patch.object(Config, "validation_notice", Mock()) as notice:
            first["speed"] = -2
            notice.assert_called_once_with("无效速度")
        self.assertEqual(first["speed"], 1)

    def test_registry_retains_the_folder_of_each_instance(self):
        option = ConfigOption("options", {"speed": 1})
        with patch.object(Config, "config_folder", str(self.folder / "ap")):
            first = GlobalConfig()
        with patch.object(Config, "config_folder", str(self.folder / "sp")):
            second = GlobalConfig([option])
        first.get_config(option)["speed"] = 9
        self.assertEqual(second.get_config("options")["speed"], 1)
        self.assertIs(first.get_config("speed"), first.get_config(option))
        self.assertTrue((self.folder / "ap" / "options.json").is_file())


class WorkerTests(unittest.TestCase):
    def test_fifo_replacement_and_shutdown(self):
        exit_event = ExitEvent()
        worker = Handler(exit_event, "WorkerTest")
        self.addCleanup(worker.join, 1)
        self.addCleanup(exit_event.set)
        gate = Event()
        entered = Event()
        calls = Queue()

        def first():
            entered.set()
            gate.wait(2)

        callback = lambda: calls.put("replacement")
        self.assertTrue(worker.post(first))
        self.assertTrue(entered.wait(1))
        self.addCleanup(gate.set)
        self.assertFalse(worker.post(first, skip_if_running=True))
        worker.post(callback, delay=30)
        worker.post(lambda: calls.put("normal"))
        worker.post(callback, remove_existing=True)
        gate.set()
        self.assertEqual([calls.get(timeout=2), calls.get(timeout=2)], ["normal", "replacement"])
        worker.post(lambda: calls.put("too late"), delay=10)
        exit_event.set()
        worker.join(1)
        self.assertFalse(worker.thread.is_alive())
        self.assertTrue(calls.empty())
        self.assertFalse(worker.post(callback))


class _Engine(EngineDispatch):
    def __init__(self):
        self.exit_event = ExitEvent()
        self.config = {"exit_after_delay": 0, "exit_after_stop_delay": 0}
        self.basic_options = {"Trigger Interval": 1}
        self.debug_mode = False
        self.events = Mock()
        self.keep_awake = Mock()
        self.interaction = Mock()
        self.device_manager = Mock()
        self._frame = None
        self._last_frame_time = 0
        self.reset_scene = Mock()
        self._release_executor_media = Mock()
        self._prepare_task_for_run = Mock()
        self._init_dispatch(self.events, self.keep_awake)
        self.finished = Event()

    def _finish_task(self, task, is_trigger_task):
        super()._finish_task(task, is_trigger_task)
        self.finished.set()


def _task(name, work=lambda: None):
    task = SimpleNamespace(name=name, config={}, running=False, enabled=True,
                           paused=False, exit_after_task=False, needs_frame=False,
                           sleep_check_interval=-1, info={}, run=Mock(side_effect=work),
                           on_destroy=Mock())
    task.disable = lambda: setattr(task, "enabled", False)
    task.info_set = lambda key, value: task.info.__setitem__(key, value)
    return task


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.dispatch = _Engine()

        def finish():
            self.dispatch.stop()
            self.dispatch.wait_until_done()
            self.dispatch.destroy()

        self.addCleanup(finish)

    def test_fifo_beats_configuration_order_and_skips_cancelled_entry(self):
        dispatch = self.dispatch
        order = Queue()
        first, second, cancelled = [_task(name, lambda n=name: order.put(n)) for name in ("a", "b", "c")]
        dispatch.onetime_tasks = [first, second, cancelled]
        for task in [second, cancelled, first, second]:
            dispatch.enqueue_onetime_task(task)
        cancelled.disable()
        dispatch.start()
        self.assertEqual([order.get(timeout=1), order.get(timeout=1)], ["b", "a"])
        cancelled.run.assert_not_called()

    def test_error_survives_cleanup_and_does_not_emit_success(self):
        dispatch = self.dispatch
        a = _task("capture error")
        dispatch.onetime_tasks = [a]
        dispatch._prepare_task_for_run.side_effect = CaptureException("没收到游戏画面")
        with self.assertLogs('gpcore.dispatch', level='ERROR'):
            dispatch.start()
            self.assertTrue(dispatch.finished.wait(1))
        self.assertEqual(a.info["Error"], "没收到游戏画面")
        self.assertFalse(a.running)
        self.assertIsNone(dispatch.current_task)
        a.run.assert_not_called()
        dispatch.events.capture_error.emit.assert_called_once()
        dispatch.events.task_done.emit.assert_not_called()

    def test_stop_during_task_prevents_success_and_exit_game(self):
        dispatch = self.dispatch
        entered = Event()
        release = Event()
        self.addCleanup(release.set)

        def run():
            entered.set()
            release.wait(2)

        task = _task("stopped", run)
        task.exit_after_task = True
        dispatch.onetime_tasks = [task]
        dispatch.start()
        self.assertTrue(entered.wait(1))
        self.assertTrue(dispatch.stop_current_task())
        release.set()
        self.assertTrue(dispatch.finished.wait(1))
        dispatch.events.task_done.emit.assert_not_called()
        dispatch.device_manager.stop_hwnd.assert_not_called()
        self.assertIsNone(dispatch.current_task)
        self.assertEqual(dispatch.keep_awake.call_args_list[0].args, (True,))
        self.assertEqual(dispatch.keep_awake.call_args_list[-1].args, (False,))

    def test_stop_during_trigger_preparation_discards_the_frame(self):
        dispatch = self.dispatch
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        trigger = _task("trigger")
        trigger.trigger_interval = 0
        trigger.should_trigger = lambda: True
        trigger.needs_frame = True
        dispatch.trigger_tasks = [trigger]

        def capture(_is_trigger):
            entered.set()
            release.wait(2)
            dispatch._frame = object()

        dispatch._prepare_task_for_run.side_effect = capture
        dispatch.start()
        self.assertTrue(entered.wait(1))
        dispatch.stop()
        release.set()
        self.assertTrue(dispatch.finished.wait(1))
        trigger.run.assert_not_called()
        dispatch.events.task_done.emit.assert_not_called()

    def test_callback_can_run_while_task_queue_is_paused_and_reports_failure(self):
        dispatch = self.dispatch

        def probe():
            dispatch.check_enabled()
            return dispatch.is_executor_thread()

        job = dispatch.submit(probe, name="probe")
        self.assertTrue(job.future.result(1))
        self.assertTrue(dispatch.paused)
        failure = dispatch.submit(Mock(side_effect=ValueError("bad callback")))
        with self.assertRaisesRegex(ValueError, "bad callback"):
            failure.future.result(1)
        self.assertEqual(dispatch.submit(lambda: 7).future.result(1), 7)

    def test_shutdown_cancels_waiting_callbacks(self):
        dispatch = self.dispatch
        active = Event()
        release = Event()
        self.addCleanup(release.set)

        def slow_callback():
            active.set()
            release.wait(2)

        dispatch.submit(slow_callback)
        self.assertTrue(active.wait(1))
        never = Mock()
        pending = dispatch.submit(never)
        dispatch.stop()
        release.set()
        dispatch.wait_until_done()
        self.assertTrue(pending.future.cancelled())
        never.assert_not_called()
        with self.assertRaises(ExecutorBusyException):
            dispatch.submit(never)

    def test_trigger_runs_once_before_newly_queued_task_takes_priority(self):
        dispatch = self.dispatch
        order = Queue()
        next_task = _task("queued", lambda: order.put("queued"))
        next_task.enabled = False

        def trigger():
            order.put("trigger")
            next_task.enabled = True
            dispatch.enqueue_onetime_task(next_task)
            repeating.disable()

        repeating = _task("trigger", trigger)
        repeating.trigger_interval = 0
        repeating.should_trigger = lambda: True
        dispatch.onetime_tasks = [next_task]
        dispatch.trigger_tasks = [repeating]
        dispatch.start()
        self.assertEqual([order.get(timeout=1), order.get(timeout=1)], ["trigger", "queued"])


class _Starter(EngineStart):
    start_timeout = 1
    start_exe = True
    start_device = Mock(return_value=True)
    check_gpu_driver_post_processing = Mock()
    tr = staticmethod(str)

    def _mark_task_enabled(self, task):
        self._runtime.executor.accepted.append(task)


class StartRequestTests(unittest.TestCase):
    def setUp(self):
        self.starter = _Starter()
        self.executor = Mock(current_task=None, accepted=[], onetime_tasks=[])
        self.executor.get_all_tasks.return_value = []
        self.device = Mock()
        self.starter._init_start_requests(SimpleNamespace(executor=self.executor, device_manager=self.device),
                                          Mock(), ExitEvent())
        self.addCleanup(self.starter.handler.join, 1)
        self.addCleanup(self.starter.exit_event.set)

    def test_cancel_while_refreshing_never_admits_the_job(self):
        entered = Event()
        release = Event()
        self.addCleanup(release.set)
        self.device.do_refresh.side_effect = lambda *args: (entered.set(), release.wait(1))
        task = Mock(enabled=False, paused=False, exit_after_task=False)
        self.assertTrue(self.starter.start(task))
        self.assertTrue(entered.wait(1))
        self.assertTrue(self.starter.is_task_pending(task))
        self.starter.cancel_start()
        release.set()
        drained = Event()
        self.starter.handler.post(drained.set)
        self.assertTrue(drained.wait(1))
        self.assertEqual(self.executor.accepted, [])
        self.executor.start.assert_not_called()

    def test_cancel_then_requeue_same_task_keeps_only_the_new_request(self):
        entered, release, drained = Event(), Event(), Event()
        task = Mock(enabled=False, exit_after_task=False)
        self.starter.handler.post(lambda: (entered.set(), release.wait(1)))
        self.addCleanup(release.set)
        self.assertTrue(entered.wait(1))
        self.starter.start(task)
        self.starter.cancel_task(task)
        self.starter.start(task, exit_after=True)
        self.starter.handler.post(drained.set)
        release.set()
        self.assertTrue(drained.wait(1))
        self.assertEqual(self.executor.accepted, [task])
        self.assertTrue(task.exit_after_task)
        self.assertFalse(self.starter.starting)


if __name__ == "__main__":
    unittest.main()
