"""Keep unused upstream extras out of the embedded game engines."""

from pathlib import Path
import unittest

from garden_pilot.ap.engine_config import ONETIME_TASKS
from garden_pilot.tasks.registry import TASK_SPECS


ROOT = Path(__file__).resolve().parents[1] / "garden_pilot"


class RetiredFeatureTests(unittest.TestCase):
    def test_blue_game_minigames_are_gone_but_daily_treasure_stays(self):
        base = ROOT / "ap"
        triggers = base / "engine/tasks/trigger"
        for name in ("auto_minigame_task", "auto_rhythm_task", "auto_jenga_task", "auto_kibo_pair_task",
                     "treasure_unlock_task"):
            with self.subTest(name=name):
                self.assertFalse((triggers / f"{name}.py").exists())
                self.assertFalse(any(module.endswith(f".{name}") for module, _ in ONETIME_TASKS))
        self.assertFalse((base / "assets/lang/kibo_pair.json").is_file())
        self.assertTrue(any(spec.key == "ap_shiny_treasure" and spec.game == "ap" for spec in TASK_SPECS))

    def test_old_nte_summary_is_gone_but_daily_task_stays(self):
        base = ROOT / "nte/combat_vendor/nte_combat"
        daily = (base / "tasks/daily/DailyRoutineTask.py").read_text(encoding="utf8")
        self.assertNotIn("DAILY_RESULT_TEMPLATE", daily)
        self.assertNotIn("CONF_BOT_ON_FAILURE", daily)
        self.assertNotIn("log_bot_info", daily)
        self.assertIn("def _update_result_fields", daily)
        self.assertTrue({"nte_daily", "nte_claim_daily"} <= {spec.key for spec in TASK_SPECS if spec.game == "nte"})
