"""咖啡工坊火候滑条：实机帧上亮态按钮必须触发单次按住，暗态只等待。"""

import unittest
from types import SimpleNamespace

import numpy as np

from garden_pilot.sp import engine_config
from garden_pilot.sp.assets import ASSETS_DIR
from tests.vision_fixtures import load_frame

engine_config.prepare_paths()
from gpcore.feature.FeatureSet import FeatureSet  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules import coffee  # noqa: E402
from garden_pilot.sp.engine.daily_flow.template_match import Feature, unique_hit  # noqa: E402


class CoffeeHeatSliderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.features = FeatureSet(
            debug=False, coco_json=str(ASSETS_DIR / "__no_coco__.json"),
            default_horizontal_variance=.002, default_vertical_variance=.002, default_threshold=.8,
            template_folder=str(ASSETS_DIR / "templates"),
        )
        cls.features.check_size(np.zeros((1080, 1920, 3), np.uint8))

    def step(self, frame):
        def hit(name, x, y, r, b, threshold=.90):
            return unique_hit(frame, self.features,
                              Feature('sp_auto_' + name, (x/1920, y/1080, r/1920, b/1080)), threshold)
        task = SimpleNamespace(ocr=None, executor=None, info_set=lambda *args: None)
        return coffee.Player().step(frame, task, hit)

    def test_lit_heat_button_starts_single_hold(self):
        state = self.step(load_frame("sp_coffee_heat"))
        self.assertEqual((state.get("page"), state.get("keys"), state.get("seconds")),
                         ("brew", ("space",), .95))
        self.assertEqual(state.get("target_y"), 453)
        self.assertEqual(state.get("label"), "火候控制")

    def test_dark_heat_button_waits_without_keys(self):
        frame = load_frame("sp_coffee_heat").copy()
        frame[899:909, 1661:1671] = 120
        self.assertEqual(self.step(frame), {"page": "brew"})

    def test_heat_button_only_held_once_per_page(self):
        player = coffee.Player()
        frame = load_frame("sp_coffee_heat")
        task = SimpleNamespace(ocr=None, executor=None, info_set=lambda *args: None)

        def hit(name, x, y, r, b, threshold=.90):
            return unique_hit(frame, self.features,
                              Feature('sp_auto_' + name, (x/1920, y/1080, r/1920, b/1080)), threshold)
        self.assertEqual(player.step(frame, task, hit).get("keys"), ("space",))
        self.assertEqual(player.step(frame, task, hit), {"page": "brew"})


if __name__ == "__main__":
    unittest.main()
