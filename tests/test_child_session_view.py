"""子会话监控窗口的等比画面区。"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from garden_pilot.child_session.view import AspectBox, ChildSessionPreview


class PreviewAspectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_fit_rect_keeps_16_9_and_centers(self):
        box = AspectBox()
        self.assertEqual(box.fit_rect(1600, 900), (0, 0, 1600, 900))
        x, y, width, height = box.fit_rect(1200, 400)
        self.assertEqual((width, height, y), (711, 400, 0))
        self.assertEqual(x, (1200 - 711) // 2)
        x, y, width, height = box.fit_rect(1000, 900)
        self.assertEqual((width, height, x), (1000, 562, 0))
        self.assertEqual(y, (900 - 562) // 2)
        for size in ((940, 470), (940, 600), (500, 300), (320, 180)):
            _, _, width, height = box.fit_rect(*size)
            self.assertAlmostEqual(width / height, 16 / 9, places=2)

    def test_preview_view_stays_16_9_when_window_resized(self):
        preview = ChildSessionPreview()
        self.addCleanup(preview.deleteLater)
        self.addCleanup(preview.close)
        for size in ((980, 700), (960, 620), (640, 640), (1300, 720)):
            preview.resize(*size)
            preview.show()
            self.app.processEvents()
            geo = preview.view.geometry()
            self.assertAlmostEqual(geo.width() / geo.height(), 16 / 9, places=2)
            frame = preview.frame.rect()
            self.assertLessEqual(abs(geo.center().x() - frame.center().x()), 1)
            self.assertLessEqual(abs(geo.center().y() - frame.center().y()), 1)


if __name__ == "__main__":
    unittest.main()
