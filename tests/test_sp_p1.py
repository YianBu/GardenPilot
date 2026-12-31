"""白银之城 P1（声望/成就旧记录归档、声望底纹过滤、旅馆暂停等待与入场精力、按键跟踪）离线回归。"""

from datetime import datetime
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
from garden_pilot.sp import engine_config

engine_config.prepare_paths()
from garden_pilot.sp.engine.daily_flow.modules import gift, hotel, hotel_reward, hotel_special, hotel_wait, key_watch, menu_rewards
from garden_pilot.sp.engine.daily_flow.modules.reward_ui import MENU
from garden_pilot.sp.engine.daily_flow.modules.menu_rewards import SECOND
from garden_pilot.sp.engine.daily_flow import checkpoint_identity


class MenuArchiveTests(unittest.TestCase):
    def record(self, tmp, entry):
        data = json.dumps(entry, ensure_ascii=False, indent=2).encode("utf8")
        path = Path(tmp) / "daily-pending-reputation.json"
        path.write_bytes(data)
        record = SimpleNamespace(archivable=True, digest=hashlib.sha256(data).hexdigest())
        return SimpleNamespace(path=path), record

    def entry(self, **changes):
        data = {
            "token": "t0", "module_id": "reputation", "action_id": "a1", "target_key": "rep_entry",
            "expected_page": MENU, "expected_effect": "等待界面回执",
            "created_at": datetime.now().astimezone().isoformat(), "uncertain": False,
        }
        data.update(changes)
        return data

    def test_only_unchanged_turn_record_is_archivable(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            journal, record = self.record(tmp, self.entry())
            self.assertEqual(menu_rewards.page_turn(journal, record, "reputation"), "rep_entry")
            # 领取动作、结果不明、页面不符都不自动归档。
            for changes in ({"target_key": "rep_claim"}, {"uncertain": True},
                            {"expected_page": "reward_reputation"}, {"module_id": "achievement"}):
                journal, record = self.record(tmp, self.entry(**changes))
                self.assertIsNone(menu_rewards.page_turn(journal, record, "reputation"), changes)
            # 手改过字节（摘要不符）也不归档。
            journal, record = self.record(tmp, self.entry())
            journal.path.write_bytes(journal.path.read_bytes() + b" ")
            self.assertIsNone(menu_rewards.page_turn(journal, record, "reputation"))
        self.assertIn((SECOND, "menu_back"), menu_rewards.TURNS["reputation"])
        self.assertTrue(issubclass(menu_rewards.MenuReturn, key_watch.KeyWatch))
        self.assertIs(gift.account_mark, checkpoint_identity.account_mark)

    def test_reputation_menu_level_ignores_dim_shading(self):
        crop = np.full((89, 160, 3), 100, np.uint8)
        crop[20:60, 40:120] = 230
        seen = {}

        def fake_level(image, task):
            seen["image"] = image
            return 43

        with patch.object(menu_rewards, "_level", side_effect=fake_level):
            self.assertEqual(menu_rewards._menu_level(crop, None), 43)
        image = seen["image"]
        self.assertEqual(int(image[:15, :15].max()), 0)
        self.assertGreaterEqual(int(image[30:50, 50:110].max()), 200)

    def test_hotel_pause_wait_and_entry_energy_kept(self):
        self.assertTrue(hasattr(hotel_wait, "PauseWait"))
        self.assertTrue(callable(getattr(hotel_special, "pause_quit_action", None)))
        self.assertTrue(callable(getattr(hotel_special, "pause_save_action", None)))
        self.assertTrue(callable(hotel_reward.entry_energy))
        self.assertTrue(callable(hotel.run_hotel))


if __name__ == "__main__":
    unittest.main()
