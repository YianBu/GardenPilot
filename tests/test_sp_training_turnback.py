"""历练战后领奖：未确认领奖界面时按宝箱图标位置回头（离线）。"""

import types
import unittest
from pathlib import Path

import numpy as np

from garden_pilot.sp import engine_config

engine_config.prepare_paths()

from garden_pilot.runtime.engine.matching import FeatureSet  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules import training_run  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.training_reward_vision import observe_reward_marker  # noqa: E402
from garden_pilot.sp.engine.daily_flow.template_match import Feature, unique_hit  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]


def _view(page, marker=None, edge=None):
    return types.SimpleNamespace(page=page, reward_marker=marker, reward_edge=edge, reward_distance=None)


class TurnBackAngleTests(unittest.TestCase):
    def test_high_marker_turns_directly_toward_icon(self):
        # 宝箱标记本来就可能在高处：直接按图标方位小幅转视角，不当作在身后转 180°。
        angle, direction = training_run.turn_back_angle(_view("reward_walk", marker=(1080, 168)))
        self.assertGreater(angle, 3)
        self.assertLess(abs(angle), 30)
        self.assertEqual(direction, "right")
        angle, _ = training_run.turn_back_angle(_view("reward_walk", marker=(954, 168)))
        self.assertEqual(angle, 0.0)

    def test_marker_or_edge_turns_toward_icon(self):
        angle, direction = training_run.turn_back_angle(_view("reward_walk", marker=(1280, 400)))
        self.assertGreater(angle, 3)
        self.assertEqual(direction, "right")
        angle, direction = training_run.turn_back_angle(_view("reward_left_edge", edge=(220, 420)))
        self.assertLess(angle, -3)
        self.assertEqual(direction, "left")

    def test_missing_marker_chooses_search_direction_without_blind_turn(self):
        view = _view("reward_search_world")
        self.assertEqual(training_run.turn_back_angle(view), (0.0, "right"))
        self.assertEqual(training_run.turn_back_angle(view, right=False), (0.0, "left"))


class RewardMarkerRangeTests(unittest.TestCase):
    def _hit_factory(self, frame):
        features = FeatureSet(coco_json=None,
                              template_folder=str(_ROOT / "garden_pilot/sp/assets/templates"))
        features.check_size(frame)
        features.ensure_feature("sp_auto_training_mark")

        def hit(name, x, y, right, bottom, threshold):
            if name in ("hud_h", "hud_alt"):
                return x + 1, y + 1
            key = "sp_auto_" + name
            if not features.feature_exists(key):
                return None
            return unique_hit(frame, features, Feature(key, (x/1920, y/1080, right/1920, bottom/1080)), threshold)
        return features, hit

    def test_low_screen_chest_marker_is_tracked(self):
        frame = np.full((1080, 1920, 3), 70, np.uint8)
        features, hit = self._hit_factory(frame)
        template = features.feature_dict["sp_auto_training_mark"].mat
        h, w = template.shape[:2]
        frame[805:805+h, 1099:1099+w] = template
        view = observe_reward_marker(frame, hit, hit)
        self.assertEqual(view.page, "reward_walk")
        self.assertIsNotNone(view.reward_marker)
        self.assertLessEqual(abs(view.reward_marker[0] - (1099 + w // 2)), 6)
        self.assertLessEqual(abs(view.reward_marker[1] - (805 + h // 2)), 6)

    def test_plain_world_has_no_marker(self):
        frame = np.full((1080, 1920, 3), 70, np.uint8)
        _, hit = self._hit_factory(frame)
        view = observe_reward_marker(frame, hit, hit)
        self.assertEqual(view.page, "reward_world")
        self.assertIsNone(view.reward_marker)


if __name__ == "__main__":
    unittest.main()
