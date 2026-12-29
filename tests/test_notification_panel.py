"""Offline checks for the notification settings panel."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from garden_pilot.app_settings import AppSettings
from garden_pilot.notifications import SERVERCHAN_DOC_URL, ServerChanSettings
from garden_pilot.ui_settings.notification_panel import NotificationPanel


class NotificationPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def make_panel(self):
        panel = NotificationPanel(AppSettings(), ServerChanSettings())
        self.addCleanup(panel.deleteLater)
        return panel

    def test_doc_button_exists_with_doc_url(self):
        panel = self.make_panel()
        self.assertEqual(panel.serverchan_doc_button.text(), "Server酱使用文档")
        self.assertEqual(panel.serverchan_doc_button.toolTip(), SERVERCHAN_DOC_URL)
        self.assertEqual(SERVERCHAN_DOC_URL, "https://doc.max.ft07.com/")

    def test_doc_button_opens_documentation(self):
        panel = self.make_panel()
        opened = []
        with patch.object(NotificationPanel, "_open", side_effect=opened.append):
            panel.serverchan_doc_button.click()
        self.assertEqual(opened, [SERVERCHAN_DOC_URL])

    def test_doc_button_does_not_change_saved_values(self):
        panel = self.make_panel()
        before = dict(panel.values())
        with patch.object(NotificationPanel, "_open"):
            panel.serverchan_doc_button.click()
        self.assertEqual(panel.values(), before)


if __name__ == "__main__":
    unittest.main()
