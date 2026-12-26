"""Theme persistence, live switches and contrast for harvest seals."""

import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QLabel

import garden_app
from garden_pilot.app_settings import AppSettings, load_settings, save_settings
from garden_pilot.themes import DEFAULT_THEME, STAMP_COLORS, THEMES
from garden_pilot.ui_art import glyph, set_symbol
from garden_pilot.ui_common import HarvestStamp
from garden_pilot.ui_landscapes import landscape
from garden_pilot.ui_settings.theme_panel import ThemePanel
from garden_pilot.ui_theme import GAME_SIGNAL, apply_theme, current_theme, game_signal, set_themed_style


def contrast(a, b):
    def luminance(value):
        channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(
            (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) * weight
            for c, weight in zip(channels, (0.2126, 0.7152, 0.0722))
        )
    low, high = sorted([luminance(a), luminance(b)])
    return (high + .05) / (low + .05)


class ThemeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_all_stamp_states_have_contrast(self):
        self.assertEqual(set(STAMP_COLORS), set(THEMES))
        for key, states in STAMP_COLORS.items():
            self.assertEqual(set(states), set(HarvestStamp.STATES))
            for state, (fill, rim, text) in states.items():
                with self.subTest(theme=key, state=state):
                    self.assertGreaterEqual(contrast(fill, text), 4.5)
                    self.assertGreaterEqual(contrast(fill, rim), 3)

    def test_harvest_motifs_change_shape_on_live_switch(self):
        self.addCleanup(apply_theme, DEFAULT_THEME)
        label = QLabel()
        self.addCleanup(label.deleteLater)
        expected = QLabel()
        self.addCleanup(expected.deleteLater)
        set_symbol(label, "harvest", 19)
        silhouettes = set()
        for key in THEMES:
            apply_theme(key)
            expected.setPixmap(glyph("harvest", 19))
            self.assertEqual(label.pixmap().toImage(), expected.pixmap().toImage())
            # Compare alpha only so a recoloured leaf cannot pass as a new motif.
            mark = glyph("harvest", 20, STAMP_COLORS[key]["done"][2])
            mask = mark.toImage().convertToFormat(QImage.Format_Alpha8)
            self.assertTrue(any(bytes(mask.bits())))
            silhouettes.add(bytes(mask.bits()))
        self.assertEqual(len(silhouettes), len(THEMES))

    def test_all_artwork_renders(self):
        for theme in THEMES.values():
            for part, size in (("preview", (320, 135)), ("rail", (198, 236)),
                               ("hills", (918, 136)), ("left", (94, 87)), ("right", (94, 87))):
                with self.subTest(theme=theme.key, part=part):
                    art = landscape(theme, part)
                    self.assertTrue(art.svg.isValid())
                    if part == "hills":
                        for layer in ("banner", "start", "end"):
                            self.assertTrue(art.svg.elementExists(layer))
                    surface = QImage(*size, QImage.Format_ARGB32_Premultiplied)
                    surface.fill(Qt.transparent)
                    with QPainter(surface) as painter:
                        art.render(painter)
                    self.assertTrue(any(bytes(surface.bits())))

    def test_old_and_unknown_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app_settings.json"
            for payload in ('{"close_action":"tray"}', '{"theme":"missing","close_action":"tray"}'):
                path.write_text(payload, encoding="utf-8")
                settings = load_settings(path)
                self.assertEqual(settings.theme, DEFAULT_THEME)
                self.assertEqual(settings.close_action, "tray")

    def test_switch_save_reset_and_failure(self):
        self.addCleanup(apply_theme, DEFAULT_THEME)
        panel = ThemePanel(DEFAULT_THEME)
        self.addCleanup(panel.deleteLater)
        panel.resize(920, 520)
        panel.show()
        owner = SimpleNamespace(
            settings_page=SimpleNamespace(theme_panel=panel),
            app_settings=AppSettings(close_action="tray", wake_for_plans=False),
            _run_hud=None,
        )
        panel.requested.connect(lambda key: garden_app.GardenWindow._change_theme(owner, key))
        label = QLabel()
        set_themed_style(label, "color: #1B4332;")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app_settings.json"
            with patch.object(garden_app, "save_app_settings", lambda s: save_settings(s, path)):
                for key in ("coast", "sakura", "amber", "moon", "orbit"):
                    panel.cards[key].click()
                    self.qt.processEvents()
                    self.assertFalse(panel.grab().isNull())
                    self.assertEqual(current_theme().key, key)
                    self.assertIn(THEMES[key].heading, label.styleSheet())
                    self.assertEqual(load_settings(path).theme, key)
                    self.assertFalse(load_settings(path).wake_for_plans)
                    for game, color in GAME_SIGNAL.items():
                        self.assertEqual(game_signal(game), color)
                with patch.object(garden_app, "save_app_settings", side_effect=OSError("只读")):
                    panel.cards["moon"].click()
                    self.assertTrue(panel.cards["orbit"].isChecked())
                    self.assertEqual(current_theme().key, "orbit")
                    self.assertIn("保存主题失败", panel.status.text())
                panel.reset.click()
                self.assertEqual(load_settings(path).theme, DEFAULT_THEME)
                self.assertEqual(label.styleSheet(), "color: #1B4332;")
        panel.hide()
