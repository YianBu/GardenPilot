"""离线检查引擎包、资源归属和可选译文。"""

import hashlib
import io
import os
import sys
import unittest
from unittest.mock import patch

from garden_pilot.ap import assets as ap, engine_config as ap_config, translations
from garden_pilot.build_manifest import module_bundle_entries
from garden_pilot.sp import assets as sp, engine_config as sp_config


class InternalEngines(unittest.TestCase):
    def test_task_packages_and_resources(self):
        data, _, _, _ = module_bundle_entries()
        targets = {dest for _, dest in data}
        for key, assets, config in (("ap", ap, ap_config), ("sp", sp, sp_config)):
            config.prepare_paths()
            prefix = f"garden_pilot.{key}.engine."
            for name in config.TASK_CLASSES:
                task = config.load_task_class(name)
                self.assertTrue(task.__module__.startswith(prefix), task)
            for folder in ("engine", "assets", "i18n/zh_CN", "licenses"):
                self.assertIn(f"garden_pilot/{key}/{folder}", targets)
            self.assertNotIn(str(assets.ENGINE_SOURCE_DIR), sys.path)
            self.assertNotIn(str(assets.PACKAGE_DIR / "vendor"), sys.path)
            self.assertTrue((assets.LICENSES_DIR / "NOTICE.md").is_file())
        self.assertTrue((ap.LICENSES_DIR / "home-optimization" / "LICENSE").is_file())
        self.assertNotIn("garden_pilot/ap/i18n", targets)

    def test_locales_are_isolated_and_default_is_offline(self):
        ap_config.prepare_paths()
        from gpcore.core.translation import get_translations

        with patch("urllib.request.urlopen") as fetch:
            for value in ("", "zh_CN", "unknown"):
                with patch.dict(os.environ, GARDENPILOT_AP_LANGUAGE=value):
                    source = "Allow battle plans to detect game sounds. Takes effect when the next fight starts."
                    self.assertIn("游戏音效", translations.load_catalog().gettext(source))
            self.assertEqual(get_translations("zh_CN", sp.I18N_DIR).gettext("ReadOnly"), "只读")
            fetch.assert_not_called()

    def test_optional_catalog_verified_before_use_and_cached_only_in_memory(self):
        data = (sp.I18N_DIR / "zh_CN" / "LC_MESSAGES" / "gardenpilot.mo").read_bytes()
        spec = ("1" * 40, len(data), hashlib.sha256(data).hexdigest())
        translations._remote_catalog.cache_clear()
        self.addCleanup(translations._remote_catalog.cache_clear)
        with (patch.dict(translations.CATALOGS, en_US=spec),
              patch.dict(os.environ, GARDENPILOT_AP_LANGUAGE="en-US"),
              patch.object(translations, "load_proxy", return_value=""),
              patch("urllib.request.urlopen", side_effect=[
                  TimeoutError(), io.BytesIO(data + b"x"), io.BytesIO(bytes(len(data))), io.BytesIO(data),
              ]) as fetch):
            for _ in range(3):
                self.assertEqual(translations.load_catalog().gettext("ReadOnly"), "ReadOnly")
            for _ in range(2):
                self.assertEqual(translations.load_catalog().gettext("ReadOnly"), "只读")
            self.assertEqual(fetch.call_count, 4)

    def test_detail_matching_filters_positions_but_preserves_rival_icons(self):
        import numpy as np
        from garden_pilot.ap.engine.image import home_grid as grid

        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        focus = grid.Cell(313, 250, (1,))
        positions = [(313, 253), (432, 250), (313, 383)]
        with (patch.object(grid, "_gallery", return_value=([[1], [2]], np.eye(2, dtype=np.float32))),
              patch.object(grid, "_vector", return_value=np.array([0, 1], dtype=np.float32)) as vector,
              patch.object(grid, "BACKPACK_ITEMS", {2: unittest.mock.Mock(rarity=1, grade=0)})):
            cells = grid.match_cells(frame, 31, positions, None, focus=focus)
            self.assertEqual(cells, [grid.Cell(313, 253, (2,))])
            self.assertEqual(grid.match_cells(frame, 31, [(313, 254)], None, focus=focus), [])
            vector.assert_called_once()
