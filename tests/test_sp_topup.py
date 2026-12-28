"""足迹补满的授权、排程和读回验证。"""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from garden_pilot.sp import engine_config, runtime, settings

engine_config.prepare_paths()
from sp_engine.daily_flow import roam_runner as runner, roam_topup as top, extras
from sp_engine.daily_flow.contracts import ModuleStatus
from sp_engine.tasks.DailyUnifiedTask import DailyUnifiedTask


def options(**kwargs):
    target = next(iter(settings.TRAINING_DUNGEONS))
    return settings.SpSettings(roam_topup=True, training_target=target,
                               training_dungeons={target: settings.TRAINING_DUNGEONS[target][0]}, **kwargs)


class TopupTests(unittest.TestCase):
    def test_only_roam_can_spend_and_only_with_permission(self):
        cfg = runtime.daily_unified_config
        self.assertFalse(top.enabled(cfg(settings.SpSettings(), 'module:roam')))
        self.assertEqual(top.allowed(cfg(options(), 'module:roam')), {top.WOLF})
        opts = options(roam_energy=True, roam_idle=True, roam_hotel=True)
        for mode in ('daily', 'module:estate', 'module:training'):
            self.assertFalse(top.allowed(cfg(opts, mode)))
        self.assertFalse(top.allowed(cfg(opts, 'module:roam', test_mode=True)))
        config = cfg(opts, 'module:roam')
        self.assertEqual(top.allowed(config), set(top.LABELS))
        self.assertEqual(top.preview(config), (150, 20))
        self.assertFalse(config['自动历练'])
        for missing in (1, 30, 60, 127, 150):
            plan, reason = runner.training_config(config, missing)
            self.assertFalse(reason)
            self.assertLessEqual(plan[runner.training.BUDGET], 150)
            self.assertEqual(plan[runner.energy_refill.LIMIT], 0)
        self.assertIsNone(runner.training_config(config, 151)[0])
        opts.training_dungeons.clear()
        self.assertNotIn(top.ENERGY, top.allowed(cfg(opts, 'module:roam')))
        opts.extra_tasks.clear()
        self.assertFalse(top.allowed(cfg(opts, 'module:roam')))

    def test_daily_order_and_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sp.json'
            settings.save_settings(options(roam_idle=True), path)
            loaded = settings.load_settings(path, strict=True)
            self.assertTrue(loaded.roam_idle)
            self.assertFalse(loaded.roam_energy)
            self.assertEqual(settings.daily_actions(loaded)[-1], 'sp_roam')
            loaded.roam_topup = False
            self.assertLess(settings.daily_actions(loaded).index('sp_roam'),
                            settings.daily_actions(loaded).index('sp_reputation'))

    def test_dependencies_and_free_overrides(self):
        import importlib
        executor = MagicMock()
        executor.onetime_tasks = [getattr(importlib.import_module(path), name)(executor, MagicMock())
                                  for path, name in engine_config.ONETIME_TASKS]
        daily = next(task for task in executor.onetime_tasks if isinstance(task, DailyUnifiedTask))
        for key in (top.WOLF, top.IDLE, top.HOTEL):
            self.assertIsNotNone(extras.task_of(daily, top.LABELS[key]))
        self.assertFalse(runner.OVERRIDES[top.HOTEL][runner.hotel_special.CFG_CLAIM_REWARD])
        self.assertFalse(runner.OVERRIDES[top.HOTEL][runner.hotel_perks.CFG_PERKS])
        self.assertEqual(runner.OVERRIDES[top.WOLF][runner.street_hunt.CLAIMS], 0)

    def test_progress_must_advance_before_another_attempt(self):
        for stop in ('pending', 'expired', 'withdraw', 'stalled', 'complete'):
            with self.subTest(stop=stop):
                config = runtime.daily_unified_config(options(roam_idle=True), 'module:roam')
                daily = Mock(config=config.copy(), shared_budget=None, _started_extras=set())
                daily.executor.onetime_tasks = []
                gateway = Mock()
                gateway.expired.return_value = stop == 'expired'
                gateway.journal.for_module.return_value.has_pending.return_value = stop == 'pending'
                job = runner.Topup(daily, config, gateway)
                report = SimpleNamespace(modules=[SimpleNamespace(module_id='roam', status=ModuleStatus.COMPLETED)],
                                         pending=False, round_stopped=False, overall_status='completed', notes=[])
                job.total = 80
                job.steps = {key: top.Step(key, 1, 20) for key in (top.WOLF, top.IDLE)}
                job.extra = Mock(return_value='')
                if stop == 'withdraw':
                    daily.config[top.ENABLED_KEY] = False
                if stop == 'complete':
                    daily.claim_again.side_effect = lambda *a, **kw: setattr(job, 'total', 100)
                job.run(report)
                if stop in ('pending', 'withdraw', 'expired'):
                    job.extra.assert_not_called()
                else:
                    job.extra.assert_called_once()
                    self.assertEqual(job.extra.call_args.args[1], top.WOLF)
                    daily.claim_again.assert_called_once()
                    self.assertIn('没有变化' if stop == 'stalled' else '80 → 100', report.notes[-1])

    def test_controls_save_and_hide(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from garden_pilot.sp.ui import daily
        app = QApplication.instance() or QApplication([])
        with patch.object(daily, 'load_settings', return_value=settings.SpSettings()), \
                patch.object(daily, 'save_settings') as save:
            widget = daily.SpDailyOptions()
            self.assertTrue(widget.roam_methods.isHidden())
            widget.roam_topup.setChecked(True)
            self.assertFalse(widget.roam_methods.isHidden())
            self.assertFalse(save.call_args.args[0].roam_energy)
            widget.roam_checks['roam_idle'].setChecked(True)
            self.assertTrue(save.call_args.args[0].roam_idle)
            widget.task_checks['sp_roam'].setChecked(False)
            self.assertTrue(widget.roam_methods.isHidden())
            widget.close()
            app.processEvents()
