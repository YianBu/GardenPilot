"""鸣潮 4C 图鉴设置、杂项页手动融合确认与执行器页面绑定。"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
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
        self.assertTrue(module.allows_scheduled('ww_daily', None))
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
        from garden_pilot.ww import daily_page, misc_page
        app = QApplication.instance() or QApplication([])
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(daily_page, 'save_settings') as save:
            page = daily_page.WwDailyPage()
            self.assertEqual(page.fourc_target.count(), 38)
            for index in range(1, 38):
                self.assertFalse(page.fourc_target.itemIcon(index).isNull())
            page.fourc_target.setCurrentIndex(page.fourc_target.findData('weekly:2'))
            self.assertEqual(save.call_args.args[0]['fourc_target'], 'weekly:2')
            # 手动标准融合已移到杂项页：每日页不再有该入口，也不会写入确认标记。
            self.assertFalse(hasattr(page, 'fusion_button'))
            self.assertNotIn('_confirmed_standard_fusion', page.settings())
            page.close()
            page.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()

        misc = misc_page.WwMiscPage()
        self.assertEqual(misc.SECTION_TITLE, '杂项')
        self.assertEqual(misc.run_button.text(), '运行任务')
        self.assertEqual(misc.run_button.objectName(), 'start')
        self.assertEqual(misc.settings_title.text(), '说明')
        self.assertTrue(misc.reset_button.isHidden())
        received = []
        misc.run_requested.connect(lambda _page: received.append(True))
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

        for accept, trigger in (
            (False, lambda: misc.run_button.click()),
            (True, lambda: misc.run_button.click()),
            (True, lambda: misc.rows['ww_fusion'].play.click()),
        ):
            QTimer.singleShot(0, lambda accept=accept: respond(accept))
            trigger()
        self.assertEqual(len(received), 2)
        self.assertEqual(disabled, [True, True, True])
        misc.set_running(True)
        self.assertEqual(misc.run_button.text(), '运行中…')
        self.assertFalse(misc.run_button.isEnabled())
        self.assertTrue(misc.stop_button.isEnabled())
        self.assertEqual(misc.rows['ww_fusion'].play.text(), '●')
        misc.run_button.click()
        misc.rows['ww_fusion'].play.click()
        self.assertEqual(len(received), 2)
        misc.set_running(False)
        misc.close()
        misc.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()

    def test_fusion_executor_binds_misc_page_and_needs_fresh_confirmation(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from garden_pilot.ww import daily_page
        from garden_pilot.ww.ui import WwPage

        app = QApplication.instance() or QApplication([])
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(settings, 'should_check_weekly_garden', return_value=False):
            page = WwPage()
        self.addCleanup(page.deleteLater)
        module = WwModule()
        window = SimpleNamespace(
            ww_page=page,
            _auto_sequence_active=False,
            _background_run_active=False,
            _run_location=None,
        )
        with patch.object(settings, 'load_settings', return_value=dict(settings.DEFAULT_SETTINGS)), \
                patch('garden_pilot.child_session.bound_location', return_value=None), \
                patch('garden_pilot.child_session.enabled_for', return_value=False), \
                patch('garden_pilot.window.find_game_window', return_value=object()):
            with self.assertRaises(ValueError):
                module.engine_executor(window, ['ww_fusion'])
            page.misc._fusion_confirmed = True
            executor = module.engine_executor(window, ['ww_fusion'])
            self.assertIs(executor.daily_page, page.misc)
            self.assertFalse(page.misc._fusion_confirmed)
            self.assertEqual(executor.settings, {'_confirmed_standard_fusion': True})
            with self.assertRaises(ValueError):
                module.engine_executor(window, ['ww_fusion'])

    def test_engine_run_state_syncs_daily_and_misc_controls(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from garden_pilot.ww import daily_page
        from garden_pilot.ww.runtime import set_ww_daily_ui_running
        from garden_pilot.ww.ui import WwPage

        app = QApplication.instance() or QApplication([])
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(settings, 'should_check_weekly_garden', return_value=False):
            page = WwPage()
        self.addCleanup(page.deleteLater)
        owner = SimpleNamespace(
            ww_page=page, boards={}, _refresh_run_indicators=lambda: None,
        )

        set_ww_daily_ui_running(owner, page.daily, True)
        self.assertFalse(page.daily.run_button.isEnabled())
        self.assertEqual(page.daily.run_button.text(), '运行中…')
        self.assertTrue(page.daily.stop_button.isEnabled())
        self.assertFalse(page.misc.run_button.isEnabled())
        self.assertEqual(page.misc.run_button.text(), '运行任务')
        self.assertFalse(page.misc.rows['ww_fusion'].play.isEnabled())
        set_ww_daily_ui_running(owner, page.daily, False)
        self.assertTrue(page.daily.run_button.isEnabled())
        self.assertEqual(page.daily.run_button.text(), '运行任务')
        self.assertFalse(page.daily.stop_button.isEnabled())
        self.assertTrue(page.misc.run_button.isEnabled())
        self.assertTrue(page.misc.rows['ww_fusion'].play.isEnabled())

        set_ww_daily_ui_running(owner, page.misc, True)
        self.assertFalse(page.daily.run_button.isEnabled())
        self.assertEqual(page.daily.run_button.text(), '运行任务')
        self.assertFalse(page.misc.run_button.isEnabled())
        self.assertEqual(page.misc.run_button.text(), '运行中…')
        self.assertTrue(page.misc.stop_button.isEnabled())
        self.assertFalse(page.misc.rows['ww_fusion'].play.isEnabled())
        self.assertEqual(page.misc.rows['ww_fusion'].play.text(), '●')
        set_ww_daily_ui_running(owner, page.misc, False)
        self.assertTrue(page.daily.run_button.isEnabled())
        self.assertTrue(page.misc.run_button.isEnabled())
        self.assertEqual(page.misc.run_button.text(), '运行任务')
        self.assertFalse(page.misc.stop_button.isEnabled())
        self.assertTrue(page.misc.rows['ww_fusion'].play.isEnabled())
        self.assertEqual(page.misc.rows['ww_fusion'].play.text(), '▶')

    def test_misc_page_build_page_wiring_runs_only_after_confirm(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtCore import QTimer, QEvent
        from PySide6.QtWidgets import QApplication, QMessageBox
        from garden_pilot.ww import daily_page

        app = QApplication.instance() or QApplication([])
        events = []

        class Window:
            def __init__(self):
                self.page = None
                self.running = False

            def _any_run_active(self):
                return self.running

            def start_engine(self, keys):
                events.append(('start_engine', list(keys), self.page.misc._fusion_confirmed))

            def start_ww_daily(self):
                events.append(('start_ww_daily',))

            def stop_ww_engine(self):
                events.append(('stop_ww_engine',))

            def start(self, *args, **kwargs):
                events.append(('weekly_start',))

            def stop(self, *args, **kwargs):
                events.append(('weekly_stop',))

            def snapshot(self, *args, **kwargs):
                events.append(('weekly_snapshot',))

        module = WwModule()
        window = Window()
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(settings, 'should_check_weekly_garden', return_value=False):
            page = module.build_page(window)
        window.page = page
        self.addCleanup(page.deleteLater)

        self.assertEqual([b.text() for b in page.tab_buttons], ['日常任务', '周常任务', '杂项'])
        self.assertIs(page.misc, page.stack.widget(2))
        self.assertEqual(page.misc.run_button.objectName(), 'start')
        self.assertEqual(page.misc.run_button.text(), '运行任务')
        self.assertEqual(page.misc.stop_button.text(), '停止')
        daily_buttons = [b.text() for b in page.daily.findChildren(type(page.misc.run_button))]
        self.assertNotIn('手动标准融合…', daily_buttons)
        self.assertTrue({'运行任务', '停止'} <= set(daily_buttons))

        def respond(accept):
            dialog = app.activeModalWidget()
            if not isinstance(dialog, QMessageBox):
                if dialog:
                    dialog.reject()
                return
            start = next(b for b in dialog.buttons() if b.text() == '开始融合')
            if accept:
                dialog.checkBox().setChecked(True)
                start.click()
            else:
                dialog.reject()

        # 取消确认：不启动引擎。
        QTimer.singleShot(0, lambda: respond(False))
        page.misc.run_button.click()
        self.assertEqual(events, [])
        # 已确认：build_page 设置的临时确认标记在 start_engine 调用期间为 True，随后复位。
        QTimer.singleShot(0, lambda: respond(True))
        page.misc.run_button.click()
        self.assertEqual(events, [('start_engine', ['ww_fusion'], True)])
        self.assertFalse(page.misc._fusion_confirmed)
        # 运行中再次点击入口：被禁用且不会弹窗或重复启动。
        events.clear()
        page.misc.set_running(True)
        page.misc.run_button.click()
        self.assertEqual(events, [])
        page.misc.set_running(False)

        # 停止与其它入口信号接线。
        page.misc.stop_requested.emit(page.misc)
        page.daily.run_button.click()
        page.weekly.run_requested.emit(page.weekly)
        page.weekly.stop_requested.emit(page.weekly)
        page.weekly.snapshot_requested.emit(page.weekly)
        self.assertEqual(
            events,
            [('stop_ww_engine',), ('start_ww_daily',), ('weekly_start',), ('weekly_stop',),
             ('weekly_snapshot',)],
        )
        page.close()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()

    def test_fusion_executor_writes_status_and_log_to_misc_page(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtWidgets import QApplication
        from garden_pilot.ww import daily_page
        from garden_pilot.ww.runtime import WwEngineExecutor
        from garden_pilot.ww.ui import WwPage

        app = QApplication.instance() or QApplication([])
        with patch.object(daily_page, 'load_settings', side_effect=lambda: dict(settings.DEFAULT_SETTINGS)), \
                patch.object(settings, 'should_check_weekly_garden', return_value=False):
            page = WwPage()
        self.addCleanup(page.deleteLater)
        owner = SimpleNamespace(
            ww_page=page,
            boards={},
            logs_page=Mock(),
            _write_auto_log=lambda message: None,
            _append_schedule_log=lambda message: None,
            _refresh_run_indicators=lambda: None,
        )
        executor = WwEngineExecutor(
            owner, 'ww_fusion', {'_confirmed_standard_fusion': True}, daily_page=page.misc,
        )
        self.assertIs(executor.log_view, page.misc.log_view)
        self.assertIs(executor.status_label, page.misc.status_label)

        executor.set_ui_running(True)
        self.assertEqual(page.misc.run_button.text(), '运行中…')
        self.assertFalse(page.misc.run_button.isEnabled())
        self.assertTrue(page.misc.stop_button.isEnabled())
        self.assertEqual(page.misc.rows['ww_fusion'].play.text(), '●')
        self.assertFalse(page.misc.rows['ww_fusion'].play.isEnabled())
        self.assertFalse(page.daily.run_button.isEnabled())

        executor.log_message('手动标准融合已结束。')
        self.assertIn('手动标准融合已结束。', page.misc.log_view.toPlainText())
        executor.set_status_text('已完成')
        self.assertEqual(page.misc.status_label.text(), '已完成')
        self.assertEqual(page.misc.status_label.toolTip(), '已完成')
        self.assertTrue(page.misc.status_label.styleSheet())

        executor.set_ui_running(False)
        self.assertEqual(page.misc.run_button.text(), '运行任务')
        self.assertTrue(page.misc.run_button.isEnabled())
        self.assertFalse(page.misc.stop_button.isEnabled())
        self.assertTrue(page.misc.rows['ww_fusion'].play.isEnabled())
        self.assertEqual(page.misc.rows['ww_fusion'].play.text(), '▶')
        self.assertTrue(page.daily.run_button.isEnabled())
