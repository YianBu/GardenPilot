"""Offline regressions for module contracts, engine isolation and step timings."""

import json
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from garden_pilot import run_reports as reports
from garden_pilot.build_manifest import module_bundle_entries
from garden_pilot.diagnostics import collect_module_diagnostics
from garden_pilot.dna.tasks import DnaDailyTask
from garden_pilot.runtime.engine.scope import engine_scope, preparing_imports
from garden_pilot.modules import REGISTRY
from garden_pilot.modules.base import (
    BundleModule, DiagnosticModule, ExecutionModule, GameModule, PageModule, TaskCatalog,
)
from garden_pilot.run_timing import StepTiming, summarize
from garden_pilot.runtime.engine.headless import HeadlessEngineSession, run_headless_task


class ModuleTests(unittest.TestCase):
    def test_registered_capabilities(self):
        self.assertEqual(len(REGISTRY.modules), 5)
        for module in REGISTRY.modules:
            for capability in (TaskCatalog, ExecutionModule, PageModule, BundleModule,
                               DiagnosticModule, GameModule):
                with self.subTest(module=module.key, capability=capability):
                    self.assertIsInstance(module, capability)

    def test_narrow_consumers(self):
        bundle = SimpleNamespace(bundle_dirs=tuple, bundle_hidden_imports=lambda: ("pkg", "pkg"),
                                 bundle_collect_packages=tuple, bundle_pathex=tuple)
        self.assertEqual(module_bundle_entries([bundle]), ([], ["pkg"], [], []))
        diagnostic = SimpleNamespace(key="test", profile=SimpleNamespace(name="test"), selftest_path="",
                                     diagnostics=lambda: ["check"])
        self.assertIsInstance(diagnostic, DiagnosticModule)
        self.assertIsInstance(bundle, BundleModule)
        self.assertEqual(collect_module_diagnostics([diagnostic]), ["check"])
        self.assertEqual(collect_module_diagnostics([]), [])

    def test_close_option_belongs_to_each_dna_task(self):
        scheduled, manual = DnaDailyTask(None, None, on_log=Mock()), DnaDailyTask(None, None, on_log=Mock())
        scheduled.scheduled = True
        with patch("garden_pilot.dna.tasks.run_dna_task", return_value=True) as run:
            for task in (scheduled, manual, scheduled):
                task.run()
        self.assertEqual([c.kwargs["close_on_finish"] for c in run.call_args_list],
                         [True, False, True])


class EngineTests(unittest.TestCase):
    def test_failure_restores_only_managed_aliases_and_original_objects(self):
        argv, path = sys.argv, sys.path
        args, paths = list(argv), list(path)
        old = object()
        with patch.dict(sys.modules, {"src.test_saved": old}), patch.object(sys, "stdout", None):
            with self.assertRaisesRegex(ValueError, "startup"):
                with engine_scope(lambda: False) as acquired:
                    self.assertTrue(acquired)
                    sys.argv.append("extra")
                    sys.argv = ["other"]
                    sys.stdout = Mock()
                    sys.path.insert(0, "engine")
                    sys.path = []
                    del sys.modules["src.test_saved"]
                    sys.modules.update({"src.test_added": old, "unrelated_module": old})
                    raise ValueError("startup")
            self.assertIsNone(sys.stdout)
            self.assertIs(sys.modules["src.test_saved"], old)
            self.assertNotIn("src.test_added", sys.modules)
            self.assertIs(sys.modules["unrelated_module"], old)
        self.assertIs(sys.argv, argv)
        self.assertEqual(sys.argv, args)
        self.assertIs(sys.path, path)
        self.assertEqual(sys.path, paths)
        with engine_scope(lambda: False) as acquired:
            self.assertTrue(acquired)

    def test_nested_entry_denied_and_wait_cancelled_without_mutation(self):
        waiting, stop = threading.Event(), threading.Event()

        def cancelled():
            waiting.set()
            return stop.is_set()

        def attempt(timeout):
            with engine_scope(cancelled, timeout=timeout) as acquired:
                return acquired

        with ThreadPoolExecutor(1) as pool, engine_scope(lambda: False):
            with preparing_imports(), self.assertRaises(RuntimeError), engine_scope(lambda: False):
                self.fail("nested entry")
            with self.assertRaises(RuntimeError):
                pool.submit(self._prepare).result(timeout=2)
            self.assertFalse(pool.submit(attempt, 0.01).result(timeout=2))
            waiting.clear()
            future = pool.submit(attempt, 5)
            self.assertTrue(waiting.wait(1))
            stop.set()
            self.assertFalse(future.result(timeout=2))

    @staticmethod
    def _prepare():
        with preparing_imports():
            pass

    def test_busy_main_thread_does_not_enter_or_wait_for_engine(self):
        from garden_pilot.ap.runtime import run_ap_task

        ready, release = threading.Event(), threading.Event()

        def hold():
            with engine_scope(lambda: False):
                ready.set()
                release.wait(3)

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(hold)
            try:
                self.assertTrue(ready.wait(1))
                log = Mock()
                with patch("garden_pilot.ap.runtime.engine_config.prepare_paths",
                           side_effect=AssertionError("unexpected startup")):
                    result = run_ap_task("test", on_log=log)
                self.assertFalse(result["ok"])
                self.assertFalse(result["stopped"])
                self.assertIn("其他引擎", result["error"])
                log.assert_called_once_with(result["error"])
                self.assertFalse(future.done())
            finally:
                release.set()
            future.result(timeout=1)

    def test_pre_cancel_preserves_public_result_formats(self):
        from garden_pilot.ap.runtime import run_ap_task
        from garden_pilot.sp.runtime import run_sp_task
        from garden_pilot.nte import combat_runner
        from garden_pilot.ww import bridge

        stop = threading.Event()
        stop.set()
        log = Mock()
        with patch.object(bridge, "prepare_configs") as configs, \
                patch.object(combat_runner, "_prepare_path") as prepare:
            self.assertFalse(bridge.run_engine("ww_daily", {}, log, stop))
            self.assertFalse(combat_runner.run_fishing_task(None, log, stop.is_set))
            result = combat_runner.run_volleyball_energy_task(None, log, stop.is_set)
            self.assertTrue(result["stopped"])
            self.assertFalse(result["need_relaunch"])
            configs.assert_not_called()
            prepare.assert_not_called()
        for run in (run_ap_task, run_sp_task):
            self.assertEqual(run("test", on_log=log, stop_requested=stop.is_set),
                             dict(ok=False, stopped=True, error="", info={}))
        log.assert_not_called()

    def test_ww_configuration_failure_restores_import_paths(self):
        from garden_pilot.ww import bridge

        before = sys.path[:]
        with patch.object(bridge, "prepare_configs", side_effect=ValueError("config")):
            with self.assertRaisesRegex(ValueError, "config"):
                bridge.run_engine("ww_daily", {}, Mock(), threading.Event())
        self.assertEqual(sys.path, before)

    def test_startup_failure_restores_streams(self):
        state = (sys.argv, sys.stdout, sys.stderr)
        core = SimpleNamespace(GPCore=Mock(side_effect=RuntimeError("startup")))
        with patch.dict(sys.modules, {"gpcore": core}), self.assertRaisesRegex(RuntimeError, "startup"):
            HeadlessEngineSession({}).open()
        self.assertEqual((sys.argv, sys.stdout, sys.stderr), state)

    def test_cancel_during_initialization_never_runs_task(self):
        for stage in ("open", "prepare", "capture"):
            with self.subTest(stage=stage), tempfile.TemporaryDirectory() as folder:
                stop = threading.Event()
                app = Mock()
                app.get_task.return_value = [Mock()]
                prepare = Mock()
                core = Mock()
                core.GPCore.return_value = app
                if stage == "open":
                    core.GPCore.side_effect = lambda cfg: (stop.set(), app)[1]
                elif stage == "prepare":
                    prepare.side_effect = lambda *_: stop.set()
                else:
                    app.start_runtime.side_effect = stop.set
                with patch.dict(sys.modules, {"gpcore": core}):
                    result = run_headless_task(
                        label="test", task_class=object, config={}, prepare=prepare, on_log=Mock(),
                        stop_requested=stop.is_set, log_path=Path(folder) / "test.log",
                    )
                self.assertTrue(result["stopped"])
                app.run_task.assert_not_called()
                app.quit.assert_called_once_with()
                if stage != "capture":
                    app.start_runtime.assert_not_called()

    def test_execution_deadline_and_normal_exit_each_quit_once(self):
        from garden_pilot.runtime.engine.control import RunControl, StopReason

        for expired in (False, True):
            with self.subTest(expired=expired):
                state = (sys.argv, sys.stdout, sys.stderr)
                app = Mock()
                app.exit_event = threading.Event()
                app.quit.side_effect = RuntimeError("quit")
                session = HeadlessEngineSession({}, entry="test")
                ticks = [0]
                control = RunControl(lambda: False, max_seconds=1, clock=lambda: ticks[0])
                causes = []

                def run(_task):
                    if expired:
                        ticks[0] = 2
                        self.assertTrue(app.exit_event.wait(2))

                app.run_task.side_effect = run
                with patch.dict(sys.modules, {"gpcore": SimpleNamespace(GPCore=lambda cfg: app)}):
                    try:
                        self.assertIs(session.open(), app)
                        self.assertEqual(sys.argv, ["test"])
                        reason = session.execute(object(), control, on_stop=causes.append)
                    finally:
                        session.close()
                    session.close()
                self.assertEqual(reason, StopReason.DEADLINE if expired else None)
                self.assertEqual(causes, [StopReason.DEADLINE] if expired else [])
                self.assertTrue(all(not thread.is_alive() for thread in session._threads))
                app.quit.assert_called_once_with()
                self.assertEqual((sys.argv, sys.stdout, sys.stderr), state)

    def test_session_waits_for_engine_worker_before_returning_a_result(self):
        from garden_pilot.runtime.engine.control import RunControl

        exiting = threading.Event()
        release = threading.Event()
        done = threading.Event()
        task_thread = threading.Thread(target=release.wait)
        task_thread.start()
        app = Mock()
        app.exit_event = exiting
        app.task_executor.thread = task_thread
        app.run_task.side_effect = lambda _task: exiting.set()
        session = HeadlessEngineSession({})
        session.app = app

        def execute():
            try:
                session.execute(object(), RunControl(lambda: False))
            finally:
                done.set()

        execution = threading.Thread(target=execute)
        execution.start()
        try:
            self.assertTrue(exiting.wait(1))
            self.assertFalse(done.is_set())
        finally:
            release.set()
            execution.join(2)
            task_thread.join(2)
            session.close()
        self.assertTrue(done.is_set())

    def test_capture_already_connected_can_start_without_a_scene(self):
        from garden_pilot.runtime.engine.headless import _wait_capture_ready

        executor = SimpleNamespace(connected=lambda: True, scene=None)
        device = SimpleNamespace(capture_method=Mock(), refresh=Mock())
        self.assertTrue(_wait_capture_ready(SimpleNamespace(task_executor=executor, device_manager=device),
                                            lambda: False, timeout=0))
        device.capture_method.get_frame.assert_called_once_with()
        device.refresh.assert_not_called()

        executor.scene = Mock()
        self.assertTrue(_wait_capture_ready(SimpleNamespace(task_executor=executor, device_manager=device),
                                            lambda: False, timeout=0))
        executor.scene.set_game_capture_ready.assert_called_once_with(True)

        executor.connected = lambda: False
        self.assertFalse(_wait_capture_ready(SimpleNamespace(task_executor=executor, device_manager=device),
                                             lambda: False, timeout=0))


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_retries_accumulate_and_absent_phases_are_omitted(self):
        timing = StepTiming(clock=iter([10, 11, 13, 14, 15]).__next__)
        timing.enter("resource_wait", since=7)
        timing.enter("close")
        timing.enter("resource_wait")
        timing.enter("launch")
        timing.enter()
        self.assertEqual(timing.milliseconds(), dict(resource_wait=5000, close=2000, launch=1000))

    def test_report_writes_readable_timings_without_capture(self):
        with patch.multiple(reports, REPORT_ROOT=self.root, HISTORY_PATH=self.root / "history.json",
                            _HISTORY_CACHE={"key": None, "entries": []}):
            recorder = reports.RunReportRecorder("test", ["nte_daily"], ["nte"])
            recorder.start(capture=False)
            recorder.timing.enter("execution")
            recorder.finish("success")
            rows = summarize(self.root)
            self.assertEqual({r["phase"] for r in rows}, {"execution", "report_write"})
            self.assertTrue(all(r["samples"] == 1 and r["median_ms"] >= 0 for r in rows))
            self.assertFalse((recorder.folder / "timings.json.tmp").exists())

    def test_sidecar_failure_does_not_change_the_report(self):
        with patch.multiple(reports, REPORT_ROOT=self.root, HISTORY_PATH=self.root / "history.json",
                            _HISTORY_CACHE={"key": None, "entries": []}), \
                patch.object(reports, "append_runtime_log"), \
                patch.object(StepTiming, "save", side_effect=OSError("disk")):
            recorder = reports.RunReportRecorder("test", ["nte_daily"], ["nte"])
            recorder.start(capture=False)
            recorder.finish("success")
            self.assertTrue(recorder.report_path.is_file())
            report = json.loads(recorder.json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["outcome"], "success")
            self.assertEqual(summarize(self.root), [])

    def test_median_nearest_rank_separation_and_invalid_rows(self):
        for i in range(1, 23):
            folder = self.root / str(i)
            folder.mkdir()
            report = dict(kind="test", outcome="success", task_keys=["a", "b"],
                          run_location={"desktop": "child" if i == 21 else "main"})
            (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
            data = dict(schema=1, phases_ms=dict(execution=i, close=-1, launch=True))
            (folder / "timings.json").write_text(json.dumps(data) if i != 22 else "{", encoding="utf-8")
        rows = summarize(self.root)
        self.assertEqual(len(rows), 2)
        child, main = rows
        self.assertEqual(child["samples"], 1)
        self.assertEqual((main["samples"], main["median_ms"], main["p95_ms"]), (20, 10.5, 19))
