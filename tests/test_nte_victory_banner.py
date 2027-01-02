"""异环「挑战成功」粉色横幅作为战斗结束依据的离线回归。"""

import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "garden_pilot" / name) for name in ("nte/combat_vendor", "runtime", "nte")]

from nte_combat.combat.CombatCheck import CombatCheck, CombatDetectPolicy, CombatDetectState

BANNER_TEXT = "挑战成功"
END_MESSAGE = "检测到挑战成功横幅，判定战斗结束"


def frame_with_pink(rgb=(159, 57, 111), y0=0.19, y1=0.248, x0=0.34, x1=0.65):
    height, width = 1080, 1920
    frame = np.empty((height, width, 3), np.uint8)
    frame[:] = (110, 90, 60)
    frame[int(height * y0) : int(height * y1), int(width * x0) : int(width * x1)] = rgb[::-1]
    return frame


def combat_probe(frame, ocr_text=BANNER_TEXT, now=100.0):
    """Build a CombatCheck look-alike without running the task runtime."""
    probe = object.__new__(type("Probe", (CombatCheck,), {"frame": frame}))
    probe._victory_banner_ocr_at = float("-inf")
    probe.clock = SimpleNamespace(now=lambda: now)
    probe.box_of_screen = lambda *args, **kwargs: SimpleNamespace(args=args, kwargs=kwargs)
    probe.ocr = Mock(return_value=[] if ocr_text is None else [SimpleNamespace(name=ocr_text)])
    probe.log_info = Mock()
    probe.log_info_gated = Mock()
    probe.log_warning_gated = Mock()
    probe.log_debug_gated = Mock()
    probe._turn_on_retarget = False
    probe._in_combat = True
    probe._boss_fight = False
    probe._in_animation = False
    probe.freeze_durations = deque()
    probe.cds = {}
    probe.combat_detect_state = CombatDetectState()
    probe.combat_detect_policy = CombatDetectPolicy(miss_required=3, uncertain_seconds=2.0)
    probe.find_lv_future = None
    probe._lv_async = None
    probe.openvino_clear_cache = Mock()
    probe.scene = Mock()
    probe.scene.in_combat.return_value = None
    probe.scene.set_not_in_combat.return_value = False
    probe.scene.set_in_combat.return_value = True
    probe.get_current_char = Mock(return_value=SimpleNamespace(skip_combat_check=lambda: False))
    probe.on_combat_check = lambda: True
    probe.has_health_bar = Mock(return_value=False)
    probe.is_boss = Mock(return_value=False)
    probe.combat_end_condition = None
    probe.async_combat_detect = Mock()
    probe.target_enemy = Mock(return_value=True)
    probe.check_monthly_card = Mock(return_value=False)
    probe.sleep = Mock()
    probe.next_frame = Mock()
    probe._boss_or_combat_visible = Mock(return_value=False)
    return probe


class VictoryBannerPinkGateTests(unittest.TestCase):
    def test_pink_strip_ratio_separates_banner_from_background(self):
        self.assertGreater(
            CombatCheck._victory_banner_pink_ratio(frame_with_pink()),
            CombatCheck._VICTORY_BANNER_PINK_RATIO,
        )
        # Brighter glow measured in the 12-26 report frames.
        self.assertGreater(
            CombatCheck._victory_banner_pink_ratio(frame_with_pink((250, 98, 116))),
            CombatCheck._VICTORY_BANNER_PINK_RATIO,
        )
        # Red scenery, a narrow pink glare and a missing frame stay below the gate.
        self.assertEqual(CombatCheck._victory_banner_pink_ratio(frame_with_pink((220, 60, 60))), 0.0)
        glare = frame_with_pink(y0=0.20, y1=0.215, x0=0.33, x1=0.45)
        self.assertLess(
            CombatCheck._victory_banner_pink_ratio(glare),
            CombatCheck._VICTORY_BANNER_PINK_RATIO,
        )
        self.assertEqual(CombatCheck._victory_banner_pink_ratio(None), 0.0)


class VictoryBannerDetectionTests(unittest.TestCase):
    def test_requires_pink_band_and_ocr_text(self):
        probe = combat_probe(frame_with_pink())
        self.assertTrue(probe.victory_banner_visible())
        probe.ocr.assert_called_once()
        self.assertIn("box", probe.ocr.call_args.kwargs)

        # Same pink strip but the text is not the victory headline.
        other = combat_probe(frame_with_pink(), ocr_text="当前状态不可切换角色")
        self.assertFalse(other.victory_banner_visible())

        # No pink strip: OCR is not even attempted.
        plain = combat_probe(frame_with_pink((220, 60, 60)))
        self.assertFalse(plain.victory_banner_visible())
        plain.ocr.assert_not_called()

    def test_ocr_text_tolerates_spaces_and_ocr_errors(self):
        spaced = combat_probe(frame_with_pink(), ocr_text="挑战 成功")
        self.assertTrue(spaced.victory_banner_visible())

        broken = combat_probe(frame_with_pink())
        broken.ocr = Mock(side_effect=RuntimeError("ocr offline"))
        self.assertFalse(broken.victory_banner_visible())

    def test_ocr_is_throttled(self):
        now = [100.0]
        probe = combat_probe(frame_with_pink())
        probe.clock = SimpleNamespace(now=lambda: now[0])
        self.assertTrue(probe.victory_banner_visible())
        now[0] += 0.1
        self.assertFalse(probe.victory_banner_visible())
        self.assertEqual(probe.ocr.call_count, 1)
        now[0] += 0.25
        self.assertTrue(probe.victory_banner_visible())
        self.assertEqual(probe.ocr.call_count, 2)


class VictoryBannerCombatEndTests(unittest.TestCase):
    def test_active_combat_ends_immediately_on_banner(self):
        probe = combat_probe(frame_with_pink())
        self.assertFalse(probe._check_active_combat())
        self.assertFalse(probe._in_combat)
        probe.scene.set_not_in_combat.assert_called_once()
        probe.async_combat_detect.assert_not_called()
        probe.log_info.assert_called_once_with(END_MESSAGE)

    def test_active_combat_keeps_detecting_without_banner(self):
        probe = combat_probe(frame_with_pink((220, 60, 60)), ocr_text=None)
        from nte_combat.combat.CombatCheck import CombatDetectResult

        probe.async_combat_detect = Mock(return_value=CombatDetectResult(None, "pending"))
        self.assertTrue(probe._check_active_combat())
        probe.async_combat_detect.assert_called_once()
        probe.scene.set_not_in_combat.assert_not_called()

    def test_health_bar_still_wins_over_banner(self):
        probe = combat_probe(frame_with_pink())
        probe.has_health_bar = Mock(return_value=True)
        self.assertTrue(probe._check_active_combat())
        probe.ocr.assert_not_called()
        probe.scene.set_not_in_combat.assert_not_called()

    def test_recover_or_end_skips_retarget_and_grace_on_banner(self):
        probe = combat_probe(frame_with_pink())
        self.assertFalse(probe._recover_or_end_combat())
        self.assertFalse(probe._in_combat)
        probe.target_enemy.assert_not_called()
        probe.sleep.assert_not_called()
        probe.log_info.assert_called_once_with(END_MESSAGE)

    def test_recover_or_end_keeps_retarget_without_banner(self):
        probe = combat_probe(frame_with_pink((220, 60, 60)), ocr_text=None)
        probe.has_health_bar = Mock(return_value=False)
        self.assertTrue(probe._recover_or_end_combat())
        probe.target_enemy.assert_called_once()
        probe.log_info.assert_not_called()


if __name__ == "__main__":
    unittest.main()
