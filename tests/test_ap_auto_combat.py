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


class AutoCombatSettingsTests(unittest.TestCase):
    def test_settings_roundtrip_and_validation(self):
        from garden_pilot.ap.settings import ApSettings, SettingsError, load_settings, save_settings

        defaults = ApSettings()
        self.assertFalse(defaults.auto_combat_dodge)
        self.assertFalse(defaults.auto_combat_parry)
        self.assertTrue(defaults.auto_combat_detect_timer)
        self.assertEqual(defaults.auto_combat_sample_hz, 60)
        self.assertEqual(defaults.auto_combat_red_threshold, 100)
        self.assertEqual(defaults.auto_combat_bar_fill, 55)
        self.assertEqual(defaults.auto_combat_exit_red_threshold, 70)
        self.assertEqual(defaults.auto_combat_exit_bar_fill, 55)
        self.assertEqual(defaults.auto_combat_dodge_key, "lshift")
        self.assertEqual(defaults.auto_combat_parry_key, "mouse_right")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ap.json"
            save_settings(
                ApSettings(
                    auto_combat_dodge=True,
                    auto_combat_parry=True,
                    auto_combat_detect_timer=False,
                    auto_combat_sample_hz=90,
                    auto_combat_red_threshold=120,
                    auto_combat_bar_fill=70,
                    auto_combat_exit_red_threshold=80,
                    auto_combat_exit_bar_fill=65,
                    auto_combat_dodge_key=" space ",
                    auto_combat_parry_key="",
                ),
                path,
            )
            loaded = load_settings(path, strict=True)
            self.assertTrue(loaded.auto_combat_dodge and loaded.auto_combat_parry)
            self.assertFalse(loaded.auto_combat_detect_timer)
            self.assertEqual(loaded.auto_combat_sample_hz, 90)
            self.assertEqual(loaded.auto_combat_red_threshold, 120)
            self.assertEqual(loaded.auto_combat_bar_fill, 70)
            self.assertEqual(loaded.auto_combat_exit_red_threshold, 80)
            self.assertEqual(loaded.auto_combat_exit_bar_fill, 65)
            self.assertEqual(loaded.auto_combat_dodge_key, "space")
            self.assertEqual(loaded.auto_combat_parry_key, "mouse_right")
            # 阈值越界：严格模式报错，非严格模式回落默认值。
            path.write_text('{"auto_combat_sample_hz": 0}', encoding="utf-8")
            self.assertEqual(load_settings(path).auto_combat_sample_hz, 60)
            with self.assertRaises(SettingsError):
                load_settings(path, strict=True)
            path.write_text('{"auto_combat_red_threshold": 500}', encoding="utf-8")
            self.assertEqual(load_settings(path).auto_combat_red_threshold, 100)
            with self.assertRaises(SettingsError):
                load_settings(path, strict=True)
            path.write_text('{"auto_combat_bar_fill": 101}', encoding="utf-8")
            self.assertEqual(load_settings(path).auto_combat_bar_fill, 55)
            path.write_text('{"auto_combat_exit_red_threshold": 10}', encoding="utf-8")
            self.assertEqual(load_settings(path).auto_combat_exit_red_threshold, 70)
            path.write_text('{"auto_combat_exit_bar_fill": 20}', encoding="utf-8")
            self.assertEqual(load_settings(path).auto_combat_exit_bar_fill, 55)

    def test_runtime_maps_settings_to_combat_task_configs(self):
        from garden_pilot.ap import runtime
        from garden_pilot.ap.settings import ApSettings

        default = runtime.auto_combat_config(ApSettings())
        self.assertEqual(
            default,
            {
                "自动战斗红光闪避": False,
                "自动战斗黄光弹反": False,
                "自动战斗闪光采样频率": 60,
                "自动战斗红光闪避键": "lshift",
                "自动战斗黄光弹反键": "mouse_right",
                "自动战斗红条灵敏度": 100,
                "自动战斗红条填充要求": 55,
                "自动战斗倒计时检测": True,
                "自动战斗脱战红条灵敏度": 70,
                "自动战斗脱战红条填充要求": 55,
            },
        )
        configs = runtime.task_configs(ApSettings())
        for class_name in (
            "CommissionDailyTask",
            "WeeklyWangeTask",
            "WeeklyCrisisTask",
            "WeeklyWangeUnlockTask",
        ):
            for key, value in default.items():
                self.assertEqual(configs[class_name][key], value, (class_name, key))
        custom = runtime.auto_combat_config(
            ApSettings(
                auto_combat_dodge=True,
                auto_combat_parry=True,
                auto_combat_detect_timer=False,
                auto_combat_sample_hz=90,
                auto_combat_red_threshold=120,
                auto_combat_bar_fill=70,
                auto_combat_exit_red_threshold=80,
                auto_combat_exit_bar_fill=65,
                auto_combat_dodge_key="space",
                auto_combat_parry_key="mouse_left",
            )
        )
        self.assertEqual(custom["自动战斗红光闪避"], True)
        self.assertEqual(custom["自动战斗黄光弹反"], True)
        self.assertEqual(custom["自动战斗倒计时检测"], False)
        self.assertEqual(custom["自动战斗闪光采样频率"], 90)
        self.assertEqual(custom["自动战斗红光闪避键"], "space")
        self.assertEqual(custom["自动战斗黄光弹反键"], "mouse_left")
        self.assertEqual(custom["自动战斗红条灵敏度"], 120)
        self.assertEqual(custom["自动战斗红条填充要求"], 70)
        self.assertEqual(custom["自动战斗脱战红条灵敏度"], 80)
        self.assertEqual(custom["自动战斗脱战红条填充要求"], 65)

    def test_new_auto_combat_applies_configured_thresholds_and_flash_defense(self):
        from garden_pilot.ap.engine.combat.flash_defense import FlashDefenseSettings
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class ProbeTask(commission_mod.CommissionDailyTask):
            frame = "frame-1"

        task = object.__new__(ProbeTask)
        task.config = dict(commission_mod.AUTO_COMBAT_DEFAULTS)
        seen = []

        def fake_battle_visible(frame, bar_threshold=0.55, red_threshold=1.0, detect_timer=True):
            seen.append((frame, bar_threshold, red_threshold, detect_timer))
            return True

        with patch.object(commission_mod, "Combat") as combat_cls, patch.object(
            commission_mod, "battle_visible", fake_battle_visible
        ):
            combat_cls.return_value = "combat"
            self.assertEqual(task._new_auto_combat(), "combat")
            kwargs = combat_cls.call_args.kwargs
            self.assertTrue(kwargs["auto_lock_by_default"])
            self.assertTrue(kwargs["battle_visible"]())
            self.assertTrue(kwargs["keep_battle_visible"]())
            flash = kwargs["flash_settings"]()
            self.assertIsInstance(flash, FlashDefenseSettings)
            self.assertFalse(flash.enabled)
        self.assertEqual(
            seen,
            [("frame-1", 0.55, 1.0, True), ("frame-1", 0.55, 0.7, True)],
        )
        seen.clear()
        task.config = {
            **commission_mod.AUTO_COMBAT_DEFAULTS,
            "自动战斗红光闪避": True,
            "自动战斗黄光弹反": True,
            "自动战斗闪光采样频率": 90,
            "自动战斗红光闪避键": "space",
            "自动战斗黄光弹反键": "mouse_left",
            "自动战斗红条灵敏度": 120,
            "自动战斗红条填充要求": 70,
            "自动战斗脱战红条灵敏度": 80,
            "自动战斗脱战红条填充要求": 65,
            "自动战斗倒计时检测": False,
        }
        with patch.object(commission_mod, "Combat") as combat_cls, patch.object(
            commission_mod, "battle_visible", fake_battle_visible
        ):
            combat_cls.return_value = "combat"
            task._new_auto_combat()
            kwargs = combat_cls.call_args.kwargs
            self.assertTrue(kwargs["battle_visible"]())
            self.assertTrue(kwargs["keep_battle_visible"]())
            flash = kwargs["flash_settings"]()
            self.assertTrue(flash.enabled and flash.dodge_enabled and flash.parry_enabled)
            self.assertEqual(flash.sample_hz, 90)
            self.assertEqual((flash.dodge_key, flash.parry_key), ("space", "mouse_left"))
        self.assertEqual(
            seen,
            [("frame-1", 0.70, 1.2, False), ("frame-1", 0.65, 0.8, False)],
        )

    def test_out_of_range_auto_combat_config_falls_back_to_defaults(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class ProbeTask(commission_mod.CommissionDailyTask):
            pass

        task = object.__new__(ProbeTask)
        task.config = {
            "自动战斗红光闪避": "yes",
            "自动战斗黄光弹反": 1,
            "自动战斗闪光采样频率": 999,
            "自动战斗红条灵敏度": 10,
            "自动战斗红条填充要求": "x",
            "自动战斗脱战红条灵敏度": 500,
            "自动战斗脱战红条填充要求": 1,
            "自动战斗红光闪避键": "  ",
            "自动战斗黄光弹反键": "mouse_left",
            "自动战斗倒计时检测": 0,
        }
        options = task._auto_combat_options()
        self.assertEqual(options["自动战斗红光闪避"], False)
        self.assertEqual(options["自动战斗黄光弹反"], True)
        self.assertEqual(options["自动战斗闪光采样频率"], 120)
        self.assertEqual(options["自动战斗红条灵敏度"], 50)
        self.assertEqual(options["自动战斗红条填充要求"], 55)
        self.assertEqual(options["自动战斗脱战红条灵敏度"], 200)
        self.assertEqual(options["自动战斗脱战红条填充要求"], 30)
        self.assertEqual(options["自动战斗红光闪避键"], "lshift")
        self.assertEqual(options["自动战斗黄光弹反键"], "mouse_left")
        self.assertEqual(options["自动战斗倒计时检测"], False)

    def test_apply_task_config_reaches_onetime_tasks(self):
        class _Task:
            def __init__(self):
                self.config = {"自动战斗红光闪避": False}

        task = _Task()
        app = SimpleNamespace(
            task_executor=SimpleNamespace(onetime_tasks=[task], trigger_tasks=[])
        )
        engine_config.apply_task_config(app, {"_Task": {"自动战斗红光闪避": True}})
        self.assertTrue(task.config["自动战斗红光闪避"])


class CombatSwitchFallbackTests(unittest.TestCase):
    """切人超时不再中断整场战斗：退回当前角色继续输出，并限制连续失败次数。"""

    def _scheduler(self, combat):
        scheduler = DefaultScheduler.__new__(DefaultScheduler)
        scheduler.combat = combat
        scheduler._opening = False
        scheduler._switch_failures = 0
        scheduler._switching_blocked = False
        return scheduler

    def test_try_switch_blocks_after_consecutive_timeouts_and_resets_on_success(self):
        from garden_pilot.ap.engine.combat.combat import SwitchTimeoutException

        logs = []
        combat = SimpleNamespace(
            task=SimpleNamespace(
                logger=SimpleNamespace(warning=logs.append),
            ),
            switch_to=Mock(side_effect=SwitchTimeoutException("failed switch chars 甲 -> 乙")),
        )
        scheduler = self._scheduler(combat)
        target = SimpleNamespace()
        self.assertFalse(scheduler._try_switch(target))
        self.assertEqual(scheduler._switch_failures, 1)
        self.assertFalse(scheduler._switching_blocked)
        self.assertFalse(scheduler._try_switch(target))
        self.assertEqual(scheduler._switch_failures, 2)
        self.assertTrue(scheduler._switching_blocked)
        self.assertEqual(combat.switch_to.call_count, 2)
        # 达到上限后不再尝试切人，也不会每次等一个切人超时。
        self.assertFalse(scheduler._try_switch(target))
        self.assertEqual(combat.switch_to.call_count, 2)
        self.assertTrue(any("由当前在场角色继续战斗" in line for line in logs))
        self.assertTrue(any("本场不再切换角色" in line for line in logs))
        # 成功一次清零连续失败计数（新的调度器或本场未封禁时）。
        combat.switch_to = Mock(return_value=None)
        fresh = self._scheduler(combat)
        fresh._switch_failures = 1
        self.assertTrue(fresh._try_switch(target))
        self.assertEqual(fresh._switch_failures, 0)

    def test_other_switch_errors_still_propagate(self):
        combat = SimpleNamespace(
            task=SimpleNamespace(logger=SimpleNamespace(warning=Mock())),
            switch_to=Mock(side_effect=RuntimeError("boom")),
        )
        scheduler = self._scheduler(combat)
        with self.assertRaises(RuntimeError):
            scheduler._try_switch(SimpleNamespace())
        self.assertEqual(scheduler._switch_failures, 0)

    def test_opening_switch_failure_falls_back_to_current_character_perform(self):
        from garden_pilot.ap.engine.combat.combat import SwitchTimeoutException

        current = SimpleNamespace(perform=Mock(), preempt_on_parry=False, should_stay_on_field=lambda: False)
        opener = SimpleNamespace()
        combat = SimpleNamespace(
            task=SimpleNamespace(logger=SimpleNamespace(warning=Mock())),
            state=SimpleNamespace(active=True),
            flash_monitor=None,
            get_current_char=lambda: current,
            switch_to=Mock(side_effect=SwitchTimeoutException("failed switch chars")),
            sleep=Mock(),
        )
        scheduler = self._scheduler(combat)
        scheduler._opening = True
        scheduler.choose_opener = Mock(return_value=opener)
        scheduler.choose_switch_target = Mock(return_value=None)
        scheduler.step()
        self.assertFalse(scheduler._opening)
        combat.switch_to.assert_called_once_with(opener)
        current.perform.assert_called_once_with()
        self.assertTrue(combat.state.active)

    def test_repeated_switch_failures_still_perform_without_reentering(self):
        from garden_pilot.ap.engine.combat.combat import SwitchTimeoutException

        current = SimpleNamespace(perform=Mock(), preempt_on_parry=False, should_stay_on_field=lambda: False)
        target = SimpleNamespace()
        combat = SimpleNamespace(
            task=SimpleNamespace(logger=SimpleNamespace(warning=Mock())),
            state=SimpleNamespace(active=True),
            flash_monitor=None,
            get_current_char=lambda: current,
            switch_to=Mock(side_effect=SwitchTimeoutException("failed switch chars")),
            sleep=Mock(),
        )
        scheduler = self._scheduler(combat)
        scheduler.choose_switch_target = Mock(return_value=target)
        for _ in range(4):
            scheduler.step()
        # 每次调度都让当前角色行动；切人只尝试到上限（2 次），之后不再切人。
        self.assertEqual(current.perform.call_count, 4)
        self.assertEqual(combat.switch_to.call_count, 2)

    def test_switch_to_timeout_keeps_combat_active_and_reports_hud_char(self):
        from garden_pilot.ap.engine.combat.combat import SwitchTimeoutException

        frame = np.zeros((270, 480, 3), dtype=np.uint8)

        class SwitchTask(_FakeTask):
            def __init__(self):
                super().__init__()
                self.now = 0.0
                self.sent = []
                self.frame = frame
                self.in_sleep_check = False
                self.scene = None

            def active_time(self):
                return self.now

            def loop(self, time_out=10.0, yield_frame=True, raise_if_time_out=True):
                start = self.now
                while self.now - start < time_out:
                    self.now += 0.25
                    yield frame

            def send_key(self, key, down_time=0.02, interval=-1, after_sleep=0):
                self.sent.append(key)
                return True

        task = SwitchTask()
        team = SimpleNamespace(
            factory=_factory(),
            team_state=lambda image: (True, 0, 2),
            observe=lambda image: (),
        )
        combat = Combat(task, team_manager=team, battle_visible=lambda: True)
        combat.chars = [BaseChar(combat, 0, char_name="甲"), BaseChar(combat, 1, char_name="乙")]
        combat.state.reset_team(2)
        combat.state.current_index = 0
        combat.state.active = True
        combat._read_optional_hud = lambda image: None
        combat.remember_skill_cooldown = lambda *args, **kwargs: False
        combat.switch_char_time_out = 1.0
        target = combat.chars[1]
        with self.assertRaises(SwitchTimeoutException) as caught:
            combat.switch_to(target)
        self.assertIn("failed switch chars", str(caught.exception))
        self.assertIn("hud=", str(caught.exception))
        # 超时不再结束整场战斗：状态仍为战斗中、当前角色未变、按键已发出。
        self.assertTrue(combat.state.active)
        self.assertEqual(combat.state.current_index, 0)
        self.assertTrue(task.sent and set(task.sent) == {"2"})
        self.assertEqual(combat.state.slots[1].last_switch_in_time, -1.0)


class F1MixingTests(unittest.TestCase):
    """上游原版混用：解锁 F1 的副本走「脚本战斗 + 通关后 F1 托管领奖」或全程托管；
    未解锁（AUTO_UNAVAILABLE）副本始终走脚本战斗保底。"""

    def test_commission_run_once_dispatches_script_or_game_auto(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class Probe(commission_mod.CommissionDailyTask):
            def __init__(self, use_game_auto, initial_auto):
                self.config = {"选择委托": "银光闪闪", "使用游戏内自动战斗": use_game_auto}
                self.commission_types = {
                    name: group
                    for group, stages in commission_mod.COMMISSION_NAME_KEYS.items()
                    for name in stages
                }
                self.lang = SimpleNamespace(
                    commission=SimpleNamespace(matchers_for_all_locales=lambda key: [key])
                )
                self._initial_auto = initial_auto
                self.calls = []

            def _sub_task_cfg(self, key, default=None):
                return (self.config or {}).get(key, default)

            def _record_phase(self, name):
                pass

            def _enter_daily(self, page, names, group=None):
                return self._initial_auto

            def _fight_commission(self, *args, **kwargs):
                self.calls.append("fight")

            def _finish_commission(self, auto_confirmed, cost, *, event_names=None):
                self.calls.append(("finish", auto_confirmed, cost))

        cases = (
            # (使用游戏内自动战斗, 进本时 F1 状态, 预期调用)
            (False, False, ["fight", ("finish", False, 30)]),
            # 默认混用：脚本战斗（F1 开着会先关掉），通关后 finish 里按 F1 交给游戏托管领奖。
            (False, True, ["fight", ("finish", False, 30)]),
            (False, commission_mod.AUTO_UNAVAILABLE, ["fight", ("finish", False, 30)]),
            # 开启游戏内自动战斗：进本已开 F1 → 全程托管；F1 未开 → finish 里按 F1 开启托管。
            (True, True, [("finish", True, 30)]),
            (True, False, [("finish", False, 30)]),
            # 未解锁自动战斗的副本没有 F1：即使勾选也回落到脚本战斗。
            (True, commission_mod.AUTO_UNAVAILABLE, ["fight", ("finish", False, 30)]),
        )
        for use_game_auto, initial_auto, expected in cases:
            with self.subTest(use_game_auto=use_game_auto, initial_auto=initial_auto):
                task = Probe(use_game_auto, initial_auto)
                task.run_once()
                self.assertEqual(task.calls, expected)

    def test_wange_run_once_dispatches_script_or_game_auto(self):
        from garden_pilot.ap.engine.tasks.onetime import weekly_task as wk

        class Probe(wk.WeeklyWangeTask):
            def __init__(self, use_game_auto, initial_auto):
                self.config = {wk.WANGE_IN_GAME_AUTO_KEY: use_game_auto}
                self._wange_target = "暗焰兽"
                self._wange_cost = 40
                self._initial_auto = initial_auto
                self.calls = []

            def _record_phase(self, name):
                pass

            def _enter_weekly_battle(self, page, names, group=None):
                return self._initial_auto

            def _fight_commission(self, *args, **kwargs):
                self.calls.append("fight")

            def _finish_commission(self, auto_confirmed, cost, *, event_names=None):
                self.calls.append(("finish", auto_confirmed, cost))

        cases = (
            (False, False, ["fight", ("finish", False, 40)]),
            (False, True, ["fight", ("finish", False, 40)]),
            (False, wk.AUTO_UNAVAILABLE, ["fight", ("finish", False, 40)]),
            (True, True, [("finish", True, 40)]),
            (True, False, [("finish", False, 40)]),
            (True, wk.AUTO_UNAVAILABLE, ["fight", ("finish", False, 40)]),
        )
        for use_game_auto, initial_auto, expected in cases:
            with self.subTest(use_game_auto=use_game_auto, initial_auto=initial_auto):
                task = Probe(use_game_auto, initial_auto)
                task.run_once()
                self.assertEqual(task.calls, expected)

    def test_fight_turns_off_game_auto_before_script_combat(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        frames = ["on", "off", "done"]

        class FightReplay(commission_mod.CommissionDailyTask):
            def __init__(self):
                self.lang = SimpleNamespace(
                    commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
                )
                self.box_of_screen = lambda *box: box
                self.is_loading_screen = lambda frame: False
                self.loop = lambda timeout: iter(frames)
                self.active_time = lambda: 0.0
                self.sleep = lambda seconds: None
                self.find_one = lambda *args, **kwargs: None
                self.find_skip_story_button = lambda frame=None: None
                self.find_chest_marker = lambda frame: None
                self.actions = []
                self.logs = []
                self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))
                self.middle_click = lambda **kw: None
                self.active_and_send_mouse_delta = lambda dx, dy: None
                self.log_info = lambda message: self.logs.append(str(message))
                self.log_warning = lambda message: self.logs.append(str(message))
                self._game_auto_combat_enabled = lambda frame: {"on": True, "off": False}.get(frame)

            def _new_auto_combat(self):
                return SimpleNamespace(combat_once=lambda **kw: False, combat_end_condition=None)

            def ocr(self, box=None, frame=None, **kwargs):
                if box == commission_mod.CHEST_DIALOG_BUTTONS_BOX:
                    return []
                return [
                    SimpleNamespace(
                        name="打开宝箱，领取任务奖励" if frame == "done" else "前往调查 0/1"
                    )
                ]

        task = FightReplay()
        task._fight_commission()
        # 进本时 F1 开着：先按 F1 关闭交给脚本，再走脚本战斗流程（前往调查按 W）。
        self.assertEqual(task.actions, [("f1", None), ("w", 0.6)])

    def test_finish_commission_turns_on_f1_once_and_waits_for_result(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class FinishReplay(commission_mod.CommissionDailyTask):
            def __init__(self, frames):
                self.frames = list(frames)
                self.keys = []
                self.clicks = []
                self.approaches = 0
                self.box_of_screen = lambda *box: box
                self.loop = lambda timeout, **kw: iter(self.frames)
                self.is_loading_screen = lambda frame: frame == "loading"
                self._record_phase = lambda name: None
                self._handle_skip_animation = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: {"on": True, "off": False}.get(frame)
                self._chest_dialog_buttons = lambda frame: (None, None)
                self.find_button = (
                    lambda box, frame=None, thresholds=None: "return" if frame == "result" else None
                )
                self.click = lambda target: self.clicks.append(target)
                self.send_key = lambda key, **kw: self.keys.append(key)
                self.active_time = lambda: 0.0
                self.sleep = lambda seconds: None

            def _approach_chest(self, frame):
                self.approaches += 1
                return False

            def _back_on_commission_page(self, frame):
                return frame == "back"

        # 默认混用：通关后 finish 检测到 F1 未开 → 按一次 F1 开启托管；开箱动画里游戏自行关闭
        # 托管（auto_confirmed 已确认）后不再按 F1，只等结算页出现「返回」并回到列表页。
        task = FinishReplay(["off", "on", "off", "loading", "result", "back"])
        task._finish_commission(False, 30)
        self.assertEqual(task.keys, ["f1"])
        self.assertEqual(task.clicks, ["return"])
        self.assertEqual(task.approaches, 0)
        # 进本已确认开启（勾选游戏内自动战斗且初始 F1 为开）：全程只需等待，不按 F1。
        for frames in (
            ["off", "on", "off", "loading", "result", "back"],
            ["on", "on", "off", "loading", "result", "back"],
        ):
            with self.subTest(frames=frames):
                confirmed = FinishReplay(frames)
                confirmed._finish_commission(True, 30)
                self.assertEqual(confirmed.keys, [])
                self.assertEqual(confirmed.clicks, ["return"])


class ScriptSeekTimingTests(unittest.TestCase):
    def test_seek_actions_throttle_by_interval_and_keep_turning(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class Replay(commission_mod.CommissionDailyTask):
            def __init__(self):
                self._time = 0.0
                self.frames = ["击败敌人波次 0/2"] * 6
                self.actions = []
                self.middle_clicks = 0
                self.turns = []
                self.lang = SimpleNamespace(
                    commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
                )
                self.box_of_screen = lambda *box: box
                self.is_loading_screen = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: None
                self.find_one = lambda *args, **kwargs: None
                self.find_skip_story_button = lambda frame=None: None
                self.find_chest_marker = lambda frame: None
                self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))
                self.middle_click = self._middle
                self.active_and_send_mouse_delta = lambda dx, dy: self.turns.append((dx, dy))
                self.log_info = lambda message: None
                self.log_warning = lambda message: None

            def _middle(self, **kw):
                self.middle_clicks += 1

            def loop(self, timeout=0):
                for frame in self.frames:
                    yield frame
                    self._time += 1.0

            def active_time(self):
                return self._time

            def _new_auto_combat(self):
                return SimpleNamespace(combat_once=lambda **kw: False, combat_end_condition=None)

            def ocr(self, box=None, frame=None, **kwargs):
                if box == commission_mod.CHEST_DIALOG_BUTTONS_BOX:
                    return []
                return [SimpleNamespace(name=frame)]

        task = Replay()
        task._fight_commission()
        # 目标是击败敌人但画面里没有战斗证据：原地转动视角并尝试锁定，不盲目前进。
        # 帧间隔 1 秒：每帧转视角（间隔 0.4s），锁定按 1.5s 节流（t=0/2/4 秒各一次）。
        self.assertEqual(task.actions, [])
        self.assertEqual(task.middle_clicks, 3)
        self.assertEqual(len(task.turns), 6)
        self.assertTrue(all(delta == (commission_mod.SEEK_TURN_COUNTS, 0) for delta in task.turns))


class TargetIndicatorTests(unittest.TestCase):
    """屏幕外小怪的白色四角星方向指示（长尖角指向目标，上下各有一颗小点）。"""

    @staticmethod
    def _frame(name):
        import cv2

        path = Path(__file__).resolve().parent / "fixtures" / "vision" / name
        data = np.fromfile(str(path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
        assert image is not None, name
        return image

    def test_target_direction_indicator_left_right_and_blank(self):
        from garden_pilot.ap.engine.image.combat_hud import target_direction_indicator

        # 1080p 实机报告帧裁出的左侧指示（目标在左）：贴在左侧窄带内返回 -1。
        left = self._frame("ap_target_indicator_left.png")
        canvas = np.zeros((1080, 1920, 3), np.uint8)
        canvas[428:628, 82:282] = left
        self.assertEqual(target_direction_indicator(canvas), -1)
        # 960x540 报告帧裁出的右侧指示（目标在右）：按比例缩放到 1080p 判断返回 +1。
        right = self._frame("ap_target_indicator_right.png")
        small = np.zeros((540, 960, 3), np.uint8)
        small[188:328, 794:934] = right
        self.assertEqual(target_direction_indicator(small), 1)
        self.assertIsNone(target_direction_indicator(np.zeros((1080, 1920, 3), np.uint8)))
        # 贴到画面中间（非左右窄带）不算方向指示。
        middle = np.zeros((1080, 1920, 3), np.uint8)
        middle[428:628, 860:1060] = left
        self.assertIsNone(target_direction_indicator(middle))
        # 只有星体没有上下小点（场景里的白色星光）不算方向指示。
        dotted = left.copy()
        dotted[:36] = 0
        dotted[100:] = 0
        star_only = np.zeros((1080, 1920, 3), np.uint8)
        star_only[428:628, 82:282] = dotted
        self.assertIsNone(target_direction_indicator(star_only))

    def test_seek_turns_toward_indicator_direction(self):
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod

        class Replay(commission_mod.CommissionDailyTask):
            def __init__(self):
                self.lang = SimpleNamespace(
                    commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
                )
                self.box_of_screen = lambda *box: box
                self.is_loading_screen = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: None
                self.find_one = lambda *args, **kwargs: None
                self.find_skip_story_button = lambda frame=None: None
                self.find_chest_marker = lambda frame: None
                self.loop = lambda timeout: iter(["击败敌人波次 0/2"])
                self.active_time = lambda: 0.0
                self.actions = []
                self.turns = []
                self.logs = []
                self.middle_click = lambda **kw: None
                self.send_key = lambda key, **kw: self.actions.append(key)
                self.active_and_send_mouse_delta = lambda dx, dy: self.turns.append((dx, dy))
                self.log_info = lambda message: self.logs.append(str(message))
                self.log_warning = lambda message: self.logs.append(str(message))

            def _new_auto_combat(self):
                return SimpleNamespace(combat_once=lambda **kw: False, combat_end_condition=None)

            def ocr(self, box=None, frame=None, **kwargs):
                if box == commission_mod.CHEST_DIALOG_BUTTONS_BOX:
                    return []
                return [SimpleNamespace(name=frame)]

        for direction in (-1, 1):
            with self.subTest(direction=direction), patch.object(
                commission_mod, "target_direction_indicator", return_value=direction
            ):
                task = Replay()
                task._fight_commission()
                # 白色四角星指示在哪侧就朝哪侧转视角（引导转向间隔 0.25s 由节流覆盖）。
                self.assertEqual(task.actions, [])
                self.assertEqual(task.turns, [(direction * commission_mod.SEEK_TURN_COUNTS, 0)])
                self.assertTrue(any("按方向指示" in line for line in task.logs))


class FlashInputLatencyTests(unittest.TestCase):
    """闪光防御发键尽量不拖延：弹反走真实鼠标按键，战斗中央按键不移动/等待光标。"""

    def test_flash_parry_uses_real_mouse_tap_without_cursor_placement(self):
        from garden_pilot.ap.engine.combat.flash_defense import CombatFlashDefense, FlashDefenseSettings
        import garden_pilot.ap.engine.interaction.game_interaction as gi

        interaction = gi.GameInteraction.__new__(gi.GameInteraction)
        interaction.hwnd_window = SimpleNamespace(hwnd=1001, top_hwnd=0)
        calls = []
        task = SimpleNamespace(executor=SimpleNamespace(interaction=interaction))
        combat = SimpleNamespace(task=task)
        defense = CombatFlashDefense(combat, FlashDefenseSettings(enabled=True))
        with patch.object(gi, "require_foreground", return_value=True), patch.object(
            gi.ctypes.windll.user32, "mouse_event", side_effect=lambda *args: calls.append(args[0])
        ):
            self.assertTrue(defense._send_flash_input("mouse_right", None))
        self.assertEqual(calls, [0x0008, 0x0010])

    def test_center_gameplay_clicks_skip_cursor_placement_while_ui_clicks_keep_it(self):
        import threading

        import win32con

        import garden_pilot.ap.engine.interaction.game_interaction as gi

        interaction = gi.GameInteraction.__new__(gi.GameInteraction)
        interaction.hwnd_window = SimpleNamespace(hwnd=1001, top_hwnd=0)
        interaction._held_buttons = {}
        interaction._restore_position = None
        interaction._dynamic_target_hwnd = 0
        interaction.mouse_pos = (0, 0)
        interaction.input_lock = threading.RLock()
        interaction.try_activate = lambda force=False: None
        cursor_calls = []
        posts = []
        interaction._move_cursor_to = lambda *args, **kwargs: cursor_calls.append((args, kwargs))
        interaction.post = lambda message, wParam=0, lParam=0, hwnd=None: posts.append((message, wParam))
        interaction.update_mouse_pos = lambda x, y, activate=True: 0x2BC0012
        with patch.object(gi.win32gui, "GetClientRect", return_value=(0, 0, 1920, 1080)):
            # 不带坐标（屏幕中央，战斗普攻/弹反）：不移动光标，直接投递按下消息。
            self.assertTrue(interaction.mouse_down(key="right"))
            self.assertEqual(cursor_calls, [])
            self.assertEqual(
                posts,
                [(win32con.WM_MOUSEMOVE, 0), (win32con.WM_RBUTTONDOWN, win32con.MK_RBUTTON)],
            )
            interaction.mouse_up("right")
            self.assertEqual(cursor_calls, [])
            # 带坐标的界面点击仍走「先移动光标、稍等、再点击」的防拖拽流程。
            posts.clear()
            with patch.object(gi.time, "sleep"):
                self.assertTrue(interaction.mouse_down(30, 40))
                interaction.mouse_up("left")
            self.assertEqual(len(cursor_calls), 1)
            self.assertEqual(
                [message for message, _ in posts],
                [win32con.WM_MOUSEMOVE, win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP],
            )


if __name__ == "__main__":
    unittest.main()
