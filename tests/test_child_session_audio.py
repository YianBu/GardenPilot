"""子会话默认静音：进程音频会话静音与管理器开关。"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from garden_pilot.child_session import audio, config


class _FakeVolume:
    def __init__(self, muted: bool):
        self.muted = bool(muted)
        self.writes: list[bool] = []

    def GetMute(self):
        return self.muted

    def SetMute(self, value, _context):
        self.muted = bool(value)
        self.writes.append(bool(value))


class _FakeCtl:
    def __init__(self, volume):
        self._volume = volume

    def QueryInterface(self, _cls):
        return self._volume


def _session(pid, volume, *, process=None):
    if process is None and pid is not None:
        process = SimpleNamespace(pid=pid)
    return SimpleNamespace(Process=process, _ctl=_FakeCtl(volume))


class ProcessMuteTests(unittest.TestCase):
    def test_mutes_only_matching_process_sessions(self):
        mine, other, unmuted = _FakeVolume(False), _FakeVolume(False), _FakeVolume(False)
        already = _FakeVolume(True)
        sessions = [
            _session(100, mine),
            _session(200, other),
            _session(100, unmuted, process=SimpleNamespace(pid=100)),
            _session(100, already),
            _session(None, _FakeVolume(False)),
        ]
        with patch("os.getpid", return_value=100):
            changed = audio.set_process_muted(True, sessions=sessions, volume_cls=object)
        self.assertEqual(changed, 2)
        self.assertTrue(mine.muted and unmuted.muted and already.muted)
        self.assertEqual(mine.writes, [True])
        self.assertEqual(unmuted.writes, [True])
        self.assertEqual(already.writes, [])
        self.assertFalse(other.muted)
        self.assertEqual(other.writes, [])

    def test_unmutes_only_when_muted(self):
        mine = _FakeVolume(True)
        other = _FakeVolume(True)
        with patch("os.getpid", return_value=100):
            changed = audio.set_process_muted(False, sessions=[_session(100, mine), _session(200, other)], volume_cls=object)
        self.assertEqual(changed, 1)
        self.assertFalse(mine.muted)
        self.assertTrue(other.muted)

    def test_broken_session_is_skipped(self):
        good = _FakeVolume(False)

        class Broken:
            Process = SimpleNamespace(pid=100)

            @property
            def _ctl(self):
                raise RuntimeError("gone")

        with patch("os.getpid", return_value=100):
            changed = audio.set_process_muted(
                True, sessions=[Broken(), _session(100, good)], volume_cls=object
            )
        self.assertEqual(changed, 1)
        self.assertTrue(good.muted)

    def test_injection_requires_both_arguments(self):
        with self.assertRaises(ValueError):
            audio.set_process_muted(True, sessions=[])


class ManagerMuteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def _manager(self, active: bool, settings: dict):
        from garden_pilot.child_session.manager import ChildSessionManager

        manager = ChildSessionManager()
        self.addCleanup(manager.deleteLater)
        manager._preview = SimpleNamespace(view=SimpleNamespace(session_active=active))
        return manager, patch.object(config, "load_settings", return_value=settings)

    def test_mutes_while_rdp_session_active_and_restores_after(self):
        manager, settings = self._manager(True, {"mute_audio": True})
        with settings, patch.object(audio, "set_process_muted", return_value=0) as mute:
            manager._sync_audio_mute()
            mute.assert_called_once_with(True)
            self.assertTrue(manager._audio_mute_applied)
            # 连接期间定时器反复核对，Windows 重建音频会话后仍会静音
            manager._sync_audio_mute()
            self.assertEqual(mute.call_count, 2)
            manager._preview.view.session_active = False
            manager._sync_audio_mute()
            mute.assert_called_with(False)
            self.assertFalse(manager._audio_mute_applied)
            # 已经恢复后不再反复枚举音频会话
            manager._sync_audio_mute()
            self.assertEqual(mute.call_count, 3)

    def test_disabled_setting_never_mutes(self):
        manager, settings = self._manager(True, {"mute_audio": False})
        with settings, patch.object(audio, "set_process_muted", return_value=0) as mute:
            manager._sync_audio_mute()
            mute.assert_not_called()
            self.assertFalse(manager._audio_mute_applied)

    def test_no_session_does_not_touch_audio(self):
        manager, settings = self._manager(False, {"mute_audio": True})
        with settings, patch.object(audio, "set_process_muted", return_value=0) as mute:
            manager._sync_audio_mute()
            mute.assert_not_called()


class MuteConfigTests(unittest.TestCase):
    def test_default_is_muted(self):
        self.assertTrue(config.DEFAULTS["mute_audio"])
        self.assertTrue(config._normalize({})["mute_audio"])
        # 旧配置没有该字段时按默认开启
        self.assertTrue(config._normalize({"elevate": False})["mute_audio"])

    def test_save_and_load_round_trip(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "child_session.json"
            saved = config.save_settings({"mute_audio": False}, path)
            self.assertFalse(saved["mute_audio"])
            self.assertFalse(config.load_settings(path)["mute_audio"])

    def test_invalid_value_is_rejected(self):
        with self.assertRaises(config.SettingsError):
            config.save_settings({"mute_audio": "yes"})


class MutePanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_panel_checkbox_defaults_on_and_saves(self):
        from garden_pilot import child_session
        from garden_pilot.ui_settings.child_session_panel import ChildSessionPanel

        settings = {"close_apps": [], "mute_audio": True}
        with patch.object(child_session, "load_settings", return_value=settings):
            panel = ChildSessionPanel()
        self.addCleanup(panel.deleteLater)
        self.assertTrue(panel.mute_audio_check.isChecked())
        self.assertTrue(panel.values()["mute_audio"])
        panel.mute_audio_check.setChecked(False)
        self.assertFalse(panel.values()["mute_audio"])
        panel.apply_settings({"mute_audio": True})
        self.assertTrue(panel.mute_audio_check.isChecked())


if __name__ == "__main__":
    unittest.main()
