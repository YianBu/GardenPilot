"""队伍识别与固定方案切换的离线回归。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from threading import RLock
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / "garden_pilot"
sys.path[:0] = [str(ROOT / name) for name in ("nte/combat_vendor", "runtime", "nte")]
from nte_combat.char.custom.CustomCharDb import CustomCharDb
from nte_combat.char.custom.CustomCharManager import CustomCharManager
from nte_combat.combat.BaseCombatTask import BaseCombatTask


def preset(*ids):
    return {"slots": [{"char_id": c, "impl_id": i} for c, i in ids]}


class TeamSelectionTests(unittest.TestCase):
    def test_complete_unordered_lineup_best_coverage_then_first(self):
        manager = Mock()
        manager._db.has_impl_id.side_effect = lambda i: i != "deleted"
        manager.get_team_presets.return_value = [
            preset(("a", "1"), ("b", "deleted")),
            preset(("a", "2"), ("b", "3"), ("", "")),
            preset(("a", "4"), ("b", "5")),
        ]
        match = lambda ids: CustomCharManager.match_team_preset(manager, ids)
        self.assertEqual(match(["b", "a"]), {"a": "2", "b": "3"})
        for ids in ([], ["a"], ["a", ""], ["a", "a"], ["a", "c"]):
            self.assertEqual(match(ids), {})
        manager.get_team_presets.return_value = manager.get_team_presets.return_value[:1]
        self.assertEqual(match(["a", "b"]), {"a": "1"})

    def test_mode_switch_is_atomic_and_legacy_selection_still_works(self):
        db = object.__new__(CustomCharDb)
        db._lock = RLock()
        db._data = {"characters": {}, "team_presets": [
            dict(preset(("a", "1")), id="p", is_fixed=True)
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            db.db_path = str(Path(tmp) / "test.json")
            self.assertFalse(db.get_team_selection()["auto_match"])
            db.set_auto_match_team(True)
            saved = Path(db.db_path).read_bytes()
            self.assertTrue(json.loads(saved)["auto_match_team"])
            with patch("os.replace", side_effect=OSError("busy")), self.assertRaises(OSError):
                db.apply_team_preset("p", fixed=True)
            self.assertEqual(Path(db.db_path).read_bytes(), saved)
            self.assertEqual(db.get_team_selection(), {"auto_match": True, "fixed_slots": []})
            db.apply_team_preset("p", fixed=True)
            self.assertFalse(db.get_team_selection()["auto_match"])
            self.assertEqual(db.get_team_selection()["fixed_slots"][0]["char_id"], "a")

    def test_load_team_uses_one_frame_without_overwriting_defaults(self):
        task = Mock(chars=[], frame=object())
        manager = Mock()
        manager.get_team_selection.return_value = {"auto_match": True, "fixed_slots": []}
        manager.match_team_preset.return_value = {"b": "2"}
        module = sys.modules[BaseCombatTask.__module__]
        with patch.multiple(module, CustomCharManager=lambda: manager,
                            get_char_feature_by_pos=Mock(return_value=(None, 0, 0)),
                            identify_char=Mock(side_effect=[("b", 1), ("a", 1)]),
                            get_char_by_id=lambda *args, impl_id: impl_id):
            self.assertEqual(BaseCombatTask._load_team(task, 2), ["2", None])
            manager.match_team_preset.assert_called_once_with(["b", "a"])
            self.assertTrue(all(c.kwargs["frame"] is task.frame
                                for c in module.get_char_feature_by_pos.call_args_list))
            manager.get_team_selection.return_value = {
                "auto_match": False, "fixed_slots": preset(("", "3"))["slots"]}
            self.assertEqual(BaseCombatTask._load_team(task, 1), ["3"])
            self.assertEqual(module.get_char_feature_by_pos.call_count, 2)
            manager.apply_team_preset.assert_not_called()
