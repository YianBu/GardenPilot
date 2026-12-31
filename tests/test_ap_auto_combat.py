"""蓝色星原脚本自动战斗：ok-ap 战斗方案优先级、调度与冷却优化的离线回归。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from garden_pilot.ap import engine_config

engine_config.prepare_paths()

from garden_pilot.ap.engine.char import BASE_CHAR_NAME
from garden_pilot.ap.engine.char.base_char import BaseChar, SwitchPriority
from garden_pilot.ap.engine.combat import registry
from garden_pilot.ap.engine.combat.combat import Combat, CombatTeamError
from garden_pilot.ap.engine.combat.default_scheduler import DefaultScheduler
from garden_pilot.ap.engine.combat.team_manager import TeamSlot

PLAN_SOURCE = """\
from garden_pilot.ap.engine.combat.default_scheduler import DefaultScheduler


def _matches(names):
    return __MATCH__


META = {
    "name": __NAME__,
    "scheduler": DefaultScheduler,
    "chars": (None, None, None),
    "matches_team": _matches,
}
"""


def _write_plan(root: Path, key: str, match: str = "False", name: str | None = None) -> None:
    folder = root / key
    folder.mkdir(parents=True, exist_ok=True)
    source = PLAN_SOURCE.replace("__MATCH__", match).replace("__NAME__", repr(name or f"方案{key}"))
    (folder / "meta.py").write_text(source, encoding="utf-8")


class _FakeTask:
    def __init__(self) -> None:
        self.logger = SimpleNamespace(info=Mock(), debug=Mock(), warning=Mock(), error=Mock())
        self.executor = SimpleNamespace(ocr_lib=lambda: None)

    def tr(self, text: str) -> str:
        return text

    def active_time(self) -> float:
        return 0.0


def _factory() -> SimpleNamespace:
    return SimpleNamespace(
        resolve_name=lambda name: name,
        get_spec=lambda name: None,
        name_for_behavior=lambda cls: getattr(cls, "__name__", str(cls)),
    )


class PlanPriorityTests(unittest.TestCase):
    def test_priority_list_edit_operations_and_legacy_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with patch.object(registry, "COMBAT_DIR", root):
                self.assertEqual(registry.selected_plans(), ())
                for key in ("甲", "乙", "丙"):
                    _write_plan(root, key)
                self.assertEqual(registry.select_plans(["甲", "乙"]), ("甲", "乙"))
                self.assertEqual(registry.selected_plans(), ("甲", "乙"))
                registry.append_selected_plan("丙")
                self.assertEqual(registry.selected_plans(), ("甲", "乙", "丙"))
                registry.move_selected_plan("丙", -1)
                self.assertEqual(registry.selected_plans(), ("甲", "丙", "乙"))
                self.assertTrue(registry.remove_selected_plan("丙"))
                self.assertEqual(registry.selected_plans(), ("甲", "乙"))
                self.assertFalse(registry.remove_selected_plan("不存在"))
                with self.assertRaises(ValueError):
                    registry.select_plans(["甲", "甲"])
                with self.assertRaises(FileNotFoundError):
                    registry.append_selected_plan("不存在")
                # 旧版单选配置仍可读取，「default」只在没有对应目录时视为内置方案。
                (root / "selected.json").write_text(json.dumps({"plan": "甲"}), encoding="utf-8")
                self.assertEqual(registry.selected_plans(), ("甲",))
                (root / "selected.json").write_text(json.dumps({"plan": "default"}), encoding="utf-8")
                self.assertEqual(registry.selected_plans(), ())
                (root / "selected.json").write_text(json.dumps({"plans": ["甲", ""]}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    registry.selected_plans()

    def test_combat_applies_first_matching_plan_and_falls_back(self):
        task = _FakeTask()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _write_plan(root, "first", match="names[0] == '乙'", name="方案一")
            _write_plan(root, "second", match="'乙' in names", name="方案二")

            def team(*names):
                slot_list = tuple(TeamSlot(char_name=name) for name in names)
                return SimpleNamespace(factory=_factory(), observe=lambda frame: slot_list)

            with patch.object(registry, "COMBAT_DIR", root):
                registry.select_plans(["first", "second"])
                combat = Combat(task, team_manager=team("乙", "丙", "丁"))
                slots = combat._load_selected_plan(None, 3)
                self.assertEqual([slot.char_name for slot in slots], ["乙", "丙", "丁"])
                self.assertEqual(combat.plan_key, "first")
                self.assertEqual(combat.meta["name"], "方案一")

                combat = Combat(task, team_manager=team("甲", "乙", "丁"))
                combat._load_selected_plan(None, 3)
                self.assertEqual(combat.plan_key, "second")
                self.assertEqual(combat.meta["name"], "方案二")

                # 全部不匹配时使用内置默认方案。
                combat = Combat(task, team_manager=team("甲", "丙", "丁"))
                combat._load_selected_plan(None, 3)
                self.assertEqual(combat.plan_key, "")
                self.assertEqual(combat.meta["name"], "默认战斗方案")

                # 三名队员均为「默认」时停止，不能静默用默认方案开打。
                combat = Combat(task, team_manager=team(BASE_CHAR_NAME, BASE_CHAR_NAME, BASE_CHAR_NAME))
                with self.assertRaises(CombatTeamError):
                    combat._load_selected_plan(None, 3)

    def test_validate_meta_rejects_invalid_matches_team(self):
        with self.assertRaises(TypeError):
            registry.validate_meta(
                {"scheduler": DefaultScheduler, "chars": (None, None, None), "matches_team": 1},
                object(),
            )


class SwitchOptimizationTests(unittest.TestCase):
    def _char(self, index: int, priority: int, last_in: float = 0.0):
        return SimpleNamespace(
            index=index,
            defer_opening=False,
            get_switch_priority=lambda current_char=None: priority,
            last_switch_in_time=last_in,
            should_stay_on_field=lambda: False,
        )

    def test_scheduler_prefers_ready_char_when_cooldown_penalty_outweighs_priority(self):
        current = self._char(0, SwitchPriority.NORMAL)
        waiting = self._char(1, SwitchPriority.HIGH + 40)
        ready = self._char(2, SwitchPriority.HIGH - 20)
        combat = SimpleNamespace(
            chars=[current, waiting, ready],
            on_switch_cooldown=lambda char: bool(char.index == 1),
            switch_cooldown_remaining=lambda char: 1.2 if char.index == 1 else 0.0,
        )
        scheduler = DefaultScheduler.__new__(DefaultScheduler)
        scheduler.combat = combat
        chosen = scheduler._pick_switch_target(current, skip_deferred=False)
        self.assertIs(chosen, ready)
        # 冷却只剩 0.1 秒时高优先级角色仍值得等待。
        combat.switch_cooldown_remaining = lambda char: 0.1 if char.index == 1 else 0.0
        chosen = scheduler._pick_switch_target(current, skip_deferred=False)
        self.assertIs(chosen, waiting)
        self.assertEqual(DefaultScheduler.SWITCH_COOLDOWN_PENALTY, 60.0)

    def test_base_char_skips_turn_while_skill_cooldown_blocks(self):
        blocked = SimpleNamespace(combat=SimpleNamespace(skill_cooldown_blocks_turn=lambda char: True))
        blocked.get_switch_priority = BaseChar.get_switch_priority.__get__(blocked, SimpleNamespace)
        self.assertEqual(blocked.get_switch_priority(), SwitchPriority.NO)
        ready = SimpleNamespace(combat=SimpleNamespace(skill_cooldown_blocks_turn=lambda char: False))
        ready.get_switch_priority = BaseChar.get_switch_priority.__get__(ready, SimpleNamespace)
        self.assertEqual(ready.get_switch_priority(), SwitchPriority.NORMAL)


class SkillCooldownTests(unittest.TestCase):
    def test_unreadable_cooldown_keeps_longer_value_and_reports_retry(self):
        task = _FakeTask()
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        ocr = Mock()
        ocr.ocr.side_effect = [[[("?", 0.40)]], [[("18", 0.95)]]]
        task.executor.ocr_lib = lambda: ocr
        team_manager = SimpleNamespace(
            factory=_factory(),
            team_state=lambda image: (True, 0, 1),
            observe=lambda image: (),
        )
        combat = Combat(task, team_manager=team_manager)
        char = SimpleNamespace(index=0, char_name="甲")
        combat.chars = [char]
        combat.state.reset_team(1)
        combat.state.hud_visible = True
        combat.state.timers.set(("skill_cd", 0, "e"), 12.0)
        crop = np.zeros((24, 24, 3), dtype=np.uint8)
        with (
            patch("garden_pilot.ap.engine.combat.combat.skill_e_cooldown_crop", return_value=crop),
            patch("garden_pilot.ap.engine.combat.combat.skill_ready", return_value=False),
        ):
            self.assertFalse(combat.remember_skill_cooldown(char, frame=frame))
            self.assertGreater(combat.state.timers.remaining(("skill_cd", 0, "e")), 10.0)
            self.assertTrue(combat.remember_skill_cooldown(char, frame=frame))
            self.assertAlmostEqual(combat.state.timers.remaining(("skill_cd", 0, "e")), 18.0, places=3)


if __name__ == "__main__":
    unittest.main()
