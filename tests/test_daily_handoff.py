"""每日任务接续，临时目录隔离周记录，所有窗口和派单均模拟。"""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from garden_pilot import weekly
from garden_pilot.nte import energy
from garden_pilot.nte.settings import active_nte_extras
from garden_pilot.orchestration.plan import continues_same_game

CITY = "nte_city_delivery"


class WeeklyHandoff(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log_dir = patch.object(weekly, "LOG_DIR", Path(folder.name))
        log_dir.start()
        self.addCleanup(log_dir.stop)
        self.friday = datetime(2026, 12, 25, 7, 16)

    def actions(self, when):
        return active_nte_extras([CITY, energy.KEY], now=when)

    def test_cap_survives_restart_and_only_next_day_switches(self):
        fri = self.friday
        sat = fri + timedelta(days=1)
        sun = sat + timedelta(days=1)
        self.assertEqual(self.actions(sun), [CITY])
        energy.note_cap(fri)
        self.assertEqual(self.actions(fri), [CITY])
        self.assertEqual(self.actions(sat.replace(hour=4, minute=59)), [CITY])
        self.assertEqual(self.actions(sat.replace(hour=5, minute=0)), [energy.KEY])
        self.assertEqual(energy.note_cap(sat), fri.date())
        self.assertEqual(self.actions(sat), [energy.KEY])
        self.assertEqual(active_nte_extras([CITY, energy.KEY, "nte_volleyball"], now=sat),
                         [energy.KEY, "nte_volleyball"])
        weekly.mark_weekly_done(energy.KEY, sat)
        self.assertEqual(self.actions(sun), [])
        self.assertEqual(self.actions(sun + timedelta(days=1)), [CITY])

    def test_sunday_limit_expires_without_makeup(self):
        sun = self.friday + timedelta(days=2)
        energy.note_cap(sun)
        self.assertEqual(self.actions(sun), [CITY])
        mon = sun + timedelta(days=1)
        self.assertEqual(self.actions(mon), [CITY])
        self.assertIsNone(energy.defer(weekly.week_key(sun), now=mon))
        self.assertFalse(energy.ready(mon))
        self.assertTrue(energy.can_start(weekly.week_key(mon), mon, scheduled=False))

    def test_dispatch_message_only(self):
        from garden_pilot.nte.combat_runner import _prepare_path
        _prepare_path()
        from nte_combat.tasks.city_delivery.flow import has_weekly_cap
        self.assertFalse(has_weekly_cap([NS(name="预计消耗0"), NS(name="都市活力消耗 3~8")]))
        self.assertTrue(has_weekly_cap([NS(name="本周都市活力"), NS(name="消耗 已达上限")]))

    def test_game_library_is_not_a_launcher_root(self):
        from garden_pilot.session import _install_roots
        with TemporaryDirectory() as folder:
            game = Path(folder) / "Games" / "AzurPromilia"
            game.mkdir(parents=True)
            self.assertEqual(_install_roots(game, ("azurpromilia",)), [game])

    def test_client_boundary(self):
        self.assertTrue(continues_same_game(["ap_daily"], [("worker", ["ap_home_production"])]))
        self.assertFalse(continues_same_game(["ap_daily"], [("worker", ["sp_daily"])]))
        self.assertFalse(continues_same_game(["sp_daily"], []))
