"""鸣潮 4C 图鉴设置与一次性融合确认。"""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from garden_pilot.modules.ww import WwModule
from garden_pilot.ww import bridge, settings
from garden_pilot.ww.engine.src.task.boss_catalog import FIELD, WEEKLY, IDS


class EchoSettingsTests(unittest.TestCase):
    def test_config_clears_previous_group_and_legacy_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, 'CONFIG_DIR', Path(tmp)):
            for key, mode, number in [('field:11', FIELD, 11), ('weekly:12', WEEKLY, 12), ('', FIELD, 0)]:
                settings.prepare_configs(dict(settings.DEFAULT_SETTINGS, farm_4c=True, fourc_target=key,
                                               fourc_count=3, check_garden=False))
                cfg = json.loads((Path(tmp) / 'FarmEchoTask.json').read_text('utf8'))
                self.assertEqual(cfg['Teleport to Boss'], mode)
                self.assertEqual(cfg['Repeat Farm Count'], 3)
                self.assertEqual(cfg[IDS[mode]], number)
                self.assertEqual(sum(cfg[k] for k in IDS.values()), number)
        with self.assertRaises(settings.SettingsError):
            settings.fourc_config({'fourc_target': 'field:999'})

    def test_direct_and_scheduled_requests_are_blocked(self):
        module = WwModule()
        self.assertFalse(module.allows_scheduled('ww_fusion', None))
        self.assertTrue(module.allows_scheduled('daily', None))
        with patch.object(settings, 'load_settings', return_value=settings.DEFAULT_SETTINGS):
            with self.assertRaises(ValueError):
                module.engine_executor(Mock(_auto_sequence_active=True), ['ww_fusion'])
        with patch.object(bridge, 'find_game_window', return_value=None) as find:
            args = {'_confirmed_standard_fusion': True}
            for _ in range(2):
                self.assertFalse(bridge.run_engine('ww_fusion', args, Mock(), threading.Event()))
            find.assert_called_once()
            self.assertFalse(args)

    def test_icons_selections_and_confirmation_dialog(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication, QMessageBox
        from PySide6.QtCore import QTimer, QEvent
        from garden_pilot.ww import daily_page
        app = QApplication.instance() or QApplication([])
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(daily_page, 'save_settings') as save:
            page = daily_page.WwDailyPage()
            self.assertEqual(page.fourc_target.count(), 38)
            for index in range(1, 38):
                self.assertFalse(page.fourc_target.itemIcon(index).isNull())
            page.fourc_target.setCurrentIndex(page.fourc_target.findData('weekly:2'))
            self.assertEqual(save.call_args.args[0]['fourc_target'], 'weekly:2')
            received = []
            page.fusion_requested.connect(lambda: received.append(True))
            disabled = []

            def respond(accept):
                dialog = app.activeModalWidget()
                if not isinstance(dialog, QMessageBox):
                    if dialog:
                        dialog.reject()
                    return
                start = next(b for b in dialog.buttons() if b.text() == '开始融合')
                disabled.append(not start.isEnabled())
                if accept:
                    dialog.checkBox().setChecked(True)
                    start.click()
                else:
                    dialog.reject()

            for accept in (False, True):
                QTimer.singleShot(0, lambda: respond(accept))
                page.fusion_button.click()
                self.assertEqual(len(received), int(accept))
            self.assertEqual(disabled, [True, True])
            self.assertNotIn('_confirmed_standard_fusion', page.settings())
            page.close()
            page.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
