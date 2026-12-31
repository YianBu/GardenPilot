"""蓝色星原周常（往厄残影 / 危机讨伐）离线回归。"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from garden_pilot.ap import engine_config
from garden_pilot.ap.settings import (
    CRISIS_PERMANENT_BOSSES,
    WANGE_STAGES,
    ApSettings,
    load_settings,
    save_settings,
)
from tests.test_ap_commission import EnterDailyReplay

engine_config.prepare_paths()

import cv2
import numpy as np
from gpcore.feature.Box import Box

from garden_pilot.ap.engine.image.button_detector import ButtonDetector
from garden_pilot.ap.engine.tasks.onetime import weekly_task as wk

VISION_DIR = Path(__file__).resolve().parent / "fixtures" / "vision"


def _fixture(name: str) -> np.ndarray:
    data = np.fromfile(str(VISION_DIR / name), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    assert image is not None, name
    return image


def _paste(image: np.ndarray, x: int, y: int) -> np.ndarray:
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[y : y + image.shape[0], x : x + image.shape[1]] = image
    return frame


class WeeklySettingsTests(unittest.TestCase):
    def test_defaults_and_roundtrip(self):
        defaults = ApSettings()
        self.assertEqual(defaults.weekly_wange_target, WANGE_STAGES[0])
        self.assertEqual(defaults.weekly_wange_difficulty, 0)
        self.assertFalse(hasattr(defaults, "weekly_wange_in_game_auto"))
        self.assertFalse(defaults.weekly_wange_test_no_claim)
        self.assertEqual(defaults.weekly_crisis_target, CRISIS_PERMANENT_BOSSES[0])
        self.assertEqual(defaults.weekly_crisis_limited_first, "拿它们热身")
        self.assertEqual(defaults.weekly_crisis_limited_second, "已确认目标")
        self.assertFalse(hasattr(defaults, "weekly_crisis_in_game_auto"))
        self.assertFalse(defaults.weekly_crisis_test_no_claim)
        self.assertEqual(len(CRISIS_PERMANENT_BOSSES), 10)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ap.json"
            custom = ApSettings(
                weekly_wange_target="灾陨者",
                weekly_wange_difficulty=5,
                weekly_wange_test_no_claim=True,
                weekly_crisis_target="……本来想捡海草",
                weekly_crisis_limited_first="限时甲",
                weekly_crisis_limited_second="限时乙",
                weekly_crisis_test_no_claim=True,
            )
            save_settings(custom, path)
            loaded = load_settings(path, strict=True)
            self.assertEqual(loaded.weekly_crisis_limited_second, "限时乙")
            for name in (
                "weekly_wange_target",
                "weekly_wange_difficulty",
                "weekly_wange_test_no_claim",
                "weekly_crisis_target",
                "weekly_crisis_limited_first",
                "weekly_crisis_limited_second",
                "weekly_crisis_test_no_claim",
            ):
                self.assertEqual(getattr(loaded, name), getattr(custom, name), name)

    def test_limited_multipliers_alternate_by_week(self):
        from garden_pilot.ap.settings import crisis_limited_multipliers

        # 基准周 2026-12-28（周一）为 3+2，下一周 2+3，再下一周回到 3+2；05:00 前仍算上一逻辑日。
        self.assertEqual(crisis_limited_multipliers(datetime(2026, 12, 28, 5, 0)), (3, 2))
        self.assertEqual(crisis_limited_multipliers(datetime(2026, 12, 31, 12, 0)), (3, 2))
        self.assertEqual(crisis_limited_multipliers(datetime(2027, 1, 4, 4, 59)), (3, 2))
        self.assertEqual(crisis_limited_multipliers(datetime(2027, 1, 4, 5, 0)), (2, 3))
        self.assertEqual(crisis_limited_multipliers(datetime(2027, 1, 10, 23, 59)), (2, 3))
        self.assertEqual(crisis_limited_multipliers(datetime(2027, 1, 11, 5, 0)), (3, 2))

    def test_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ap.json"
            path.write_text(
                '{"weekly_wange_target": "不存在", "weekly_crisis_target": "银光闪闪", '
                '"weekly_wange_difficulty": 9, "weekly_crisis_limited_first": "  "}',
                encoding="utf-8",
            )
            loaded = load_settings(path)
            self.assertEqual(loaded.weekly_wange_target, "")
            self.assertEqual(loaded.weekly_crisis_target, "")
            self.assertEqual(loaded.weekly_wange_difficulty, 0)
            self.assertEqual(loaded.weekly_crisis_limited_first, "")
            path.write_text('{"weekly_wange_difficulty": "VI"}', encoding="utf-8")
            self.assertEqual(load_settings(path).weekly_wange_difficulty, 0)

    def test_engine_constants_match_settings(self):
        self.assertEqual(tuple(wk.WANGE_STAGES), tuple(WANGE_STAGES))
        self.assertEqual(tuple(wk.CRISIS_PERMANENT), tuple(CRISIS_PERMANENT_BOSSES))
        self.assertEqual(tuple(wk.CRISIS_LIMITED_DEFAULT_NAMES), ("拿它们热身", "已确认目标"))
        self.assertEqual(wk.CRISIS_LIMITED_MULTIPLIERS, (("限时目标一", 3), ("限时目标二", 2)))
        self.assertEqual(wk.WeeklyCrisisTask.sub_task_default_config["限时目标一"], "拿它们热身")
        self.assertEqual(wk.WeeklyCrisisTask.sub_task_default_config["限时目标二"], "已确认目标")
        self.assertEqual(wk.WeeklyCrisisTask.sub_task_default_config["测试模式（不领取奖励）"], False)
        self.assertEqual(wk.WeeklyWangeTask.sub_task_default_config["测试模式（不领取奖励）"], False)
        self.assertEqual(wk.WEEKLY_NO_CLAIM_TEST_KEY, "测试模式（不领取奖励）")
        self.assertEqual(wk.WANGE_TIERS, 6)


class WeeklyRuntimeTests(unittest.TestCase):
    def test_task_configs_and_registry(self):
        from garden_pilot.ap.runtime import task_configs

        configs = task_configs(
            ApSettings(
                weekly_wange_target="双翼之舞",
                weekly_wange_difficulty=6,
                weekly_crisis_target="太烫了，但我想吃",
                weekly_crisis_limited_first="限时甲",
                weekly_crisis_limited_second="限时乙",
            ),
            test_mode=True,
        )
        self.assertEqual(configs["WeeklyWangeTask"]["选择副本"], "双翼之舞")
        self.assertEqual(configs["WeeklyWangeTask"]["委托难度"], 6)
        self.assertFalse(configs["WeeklyWangeTask"]["使用游戏内自动战斗"])
        self.assertTrue(configs["WeeklyWangeTask"]["测试模式（不消耗体力）"])
        self.assertFalse(configs["WeeklyWangeTask"]["测试模式（不领取奖励）"])
        self.assertFalse(configs["WeeklyWangeTask"]["Exit After Task"])
        self.assertEqual(configs["WeeklyCrisisTask"]["常驻目标"], "太烫了，但我想吃")
        self.assertEqual(configs["WeeklyCrisisTask"]["限时目标一"], "限时甲")
        self.assertEqual(configs["WeeklyCrisisTask"]["限时目标二"], "限时乙")
        self.assertFalse(configs["WeeklyCrisisTask"]["使用游戏内自动战斗"])
        self.assertTrue(configs["WeeklyCrisisTask"]["测试模式（不消耗道具）"])
        self.assertFalse(configs["WeeklyCrisisTask"]["测试模式（不领取奖励）"])
        self.assertFalse(configs["WeeklyCrisisTask"]["Exit After Task"])
        no_claim_configs = task_configs(
            ApSettings(
                weekly_wange_test_no_claim=True,
                weekly_crisis_test_no_claim=True,
            )
        )
        self.assertTrue(no_claim_configs["WeeklyWangeTask"]["测试模式（不领取奖励）"])
        self.assertTrue(no_claim_configs["WeeklyCrisisTask"]["测试模式（不领取奖励）"])
        unlock_configs = task_configs(ApSettings())
        self.assertEqual(
            unlock_configs["WeeklyWangeUnlockTask"],
            {"使用游戏内自动战斗": False, "Exit After Task": False},
        )
        defaults = task_configs(ApSettings())
        self.assertFalse(defaults["WeeklyWangeTask"]["测试模式（不消耗体力）"])
        self.assertFalse(defaults["WeeklyCrisisTask"]["测试模式（不消耗道具）"])
        self.assertEqual(defaults["WeeklyCrisisTask"]["限时目标一"], "拿它们热身")
        self.assertEqual(defaults["WeeklyCrisisTask"]["限时目标二"], "已确认目标")
        # 测试模式（不消耗）只对支持预览的任务开放。
        for key in ("ap_weekly_wange", "ap_weekly_crisis"):
            self.assertIn(key, engine_config.TASK_CLASSES)
        self.assertEqual(
            engine_config.TASK_CLASSES["ap_weekly_wange"][1:],
            ("WeeklyWangeTask", "往厄残影"),
        )
        self.assertEqual(
            engine_config.TASK_CLASSES["ap_weekly_crisis"][1:],
            ("WeeklyCrisisTask", "危机讨伐"),
        )

    def test_preview_receipts_and_evidence(self):
        from garden_pilot.ap.runtime import _task_outcome

        wange = {
            "ok": True,
            "preview_receipt": "ap_weekly_wange",
            "info": {
                "周常结算": "测试模式：暗焰兽 · 当前难度 IV · 本周剩余次数 3/3 · 体力 214/300 · "
                "单次消耗 40 · 单人挑战按钮已识别 · 停在开战前（未消耗体力）"
            },
        }
        result = _task_outcome("ap_weekly_wange", wange, test_mode=True)
        self.assertTrue(result["ok"])
        self.assertIn("测试模式", result["evidence"])
        crisis = {
            "ok": True,
            "preview_receipt": "ap_weekly_crisis",
            "info": {
                "周常结算": "测试模式：白费了阳光 · 蓝石 5/5 · 晶钥石 10/10 · 限时本 未配置 · "
                "常驻目标已选中 · 单人挑战按钮已识别 · 停在开战前（未消耗道具）"
            },
        }
        result = _task_outcome("ap_weekly_crisis", crisis, test_mode=True)
        self.assertTrue(result["ok"])
        self.assertIn("停在开战前（未消耗道具）", result["evidence"])
        crisis["preview_receipt"] = None
        self.assertFalse(_task_outcome("ap_weekly_crisis", crisis, test_mode=True)["ok"])
        # 正常运行的证据取周常结算。
        normal = {"ok": True, "info": {"周常结算": "危机讨伐 · 常驻 白费了阳光 3 场（3倍）"}}
        self.assertIn("白费了阳光", _task_outcome("ap_weekly_crisis", normal)["evidence"])

    def test_module_specs_are_independent_weekly(self):
        from garden_pilot.modules import REGISTRY

        module = REGISTRY.get("ap")
        self.assertEqual(module.task_class("ap_weekly_wange").key, "ap_weekly_wange")
        self.assertEqual(module.task_class("ap_weekly_crisis").key, "ap_weekly_crisis")
        ap_tests = {spec.key: spec for spec in module.test_specs()}
        self.assertEqual(set(ap_tests), {"ap_weekly_wange_unlock"})
        spec = ap_tests["ap_weekly_wange_unlock"]
        self.assertEqual(spec.game, "ap")
        self.assertEqual(spec.task_key, "ap_weekly_wange_unlock")
        self.assertEqual(spec.runner, "garden_pilot.test_center:run_ap_engine_test")
        self.assertIn("不消耗体力", spec.resource)
        self.assertTrue(module.task_specs()[-1].weekly)
        self.assertIsNone(module.task_specs()[-1].weekly_day)
        self.assertNotIn("ap_weekly_wange", [k for k, _n, _d in module.schedule_modules()])
        self.assertNotIn("ap_weekly_crisis", [k for k, _n, _d in module.schedule_modules()])


class WeeklyVisionTests(unittest.TestCase):
    def test_wange_selected_difficulty(self):
        bar = _fixture("ap_weekly_wange_bar.png")
        frame = _paste(bar, 1380, 330)
        detect = wk.WeeklyWangeTask.selected_difficulty
        self.assertEqual(detect(frame, wk.WANGE_GROUP), 4)
        self.assertIsNone(detect(np.zeros((1080, 1920, 3), np.uint8), wk.WANGE_GROUP))
        self.assertIsNone(detect(None, wk.WANGE_GROUP))
        # 非往厄残影分组走原委托难度识别（空白帧返回 None，不抛异常）。
        self.assertIsNone(detect(frame, "daily_boss"))

    def test_buttons_detected(self):
        crisis_frame = _paste(_fixture("ap_weekly_crisis_solo.png"), 1410, 845)
        x1, y1, x2, y2 = [
            round(value * size) for value, size in zip(wk.CRISIS_SOLO_BOX, (1920, 1080, 1920, 1080))
        ]
        result = ButtonDetector(wk.CRISIS_SOLO_BUTTON).analyze(
            crisis_frame, Box(x1, y1, x2 - x1, y2 - y1)
        )
        self.assertTrue(result.matched, result.failed)
        wange_frame = _paste(_fixture("ap_weekly_wange_solo.png"), 1620, 880)
        x1, y1, x2, y2 = [
            round(value * size) for value, size in zip(wk.WANGE_SOLO_BOX, (1920, 1080, 1920, 1080))
        ]
        result = ButtonDetector(wk.WANGE_SOLO_BUTTON).analyze(
            wange_frame, Box(x1, y1, x2 - x1, y2 - y1)
        )
        self.assertTrue(result.matched, result.failed)
        blank = np.zeros((1080, 1920, 3), np.uint8)
        self.assertFalse(
            ButtonDetector(wk.WANGE_SOLO_BUTTON)
            .analyze(blank, Box(x1, y1, x2 - x1, y2 - y1))
            .matched
        )

    def test_chest_marker_detected(self):
        marker = _fixture("ap_chest_marker.png")
        frame = np.full((540, 960, 3), 170, np.uint8)
        frame[397:457, 308:368] = marker
        pos = wk.CommissionDailyTask.find_chest_marker(frame)
        self.assertIsNotNone(pos)
        self.assertAlmostEqual(pos[0], (308 + 29.6) / 960, delta=0.03)
        self.assertAlmostEqual(pos[1], (397 + 29.9) / 540, delta=0.03)
        # 1920x1080 画面（内部缩到 960x540 后模板匹配）同样能识别。
        big = np.full((1080, 1920, 3), 170, np.uint8)
        big_marker = cv2.resize(marker, (120, 120), interpolation=cv2.INTER_CUBIC)
        big[794:914, 616:736] = big_marker
        big_pos = wk.CommissionDailyTask.find_chest_marker(big)
        self.assertIsNotNone(big_pos)
        self.assertAlmostEqual(big_pos[0], pos[0], delta=0.03)
        self.assertAlmostEqual(big_pos[1], pos[1], delta=0.03)
        # 暗色场地（紫色草地）也能识别。
        dark = np.full((540, 960, 3), (90, 70, 110), np.uint8)
        dark_marker = _fixture("ap_chest_marker_dark.png")
        dark[339:399, 187:247] = dark_marker
        dark_pos = wk.CommissionDailyTask.find_chest_marker(dark)
        self.assertIsNotNone(dark_pos)
        self.assertAlmostEqual(dark_pos[0], (187 + 29.5) / 960, delta=0.03)
        self.assertAlmostEqual(dark_pos[1], (339 + 29.5) / 540, delta=0.03)
        blank = np.full((540, 960, 3), 170, np.uint8)
        self.assertIsNone(wk.CommissionDailyTask.find_chest_marker(blank))
        self.assertIsNone(wk.CommissionDailyTask.find_chest_marker(None))

    def test_locked_difficulty_tiers_detected(self):
        frame = _paste(_fixture("ap_weekly_wange_bar.png"), 1380, 330)
        self.assertEqual(wk.WeeklyWangeTask.locked_difficulty_tiers(frame), [5, 6])
        self.assertEqual(wk.WeeklyWangeTask.selected_difficulty(frame, wk.WANGE_GROUP), 4)
        blank = np.zeros((1080, 1920, 3), np.uint8)
        self.assertEqual(wk.WeeklyWangeTask.locked_difficulty_tiers(blank), [])
        self.assertEqual(wk.WeeklyWangeTask.locked_difficulty_tiers(None), [])

    def test_no_claim_button_detected(self):
        frame = _paste(_fixture("ap_weekly_no_claim.png"), 975, 715)
        x1, y1, x2, y2 = [
            round(value * size) for value, size in zip(wk.CHEST_NO_CLAIM_BOX, (1920, 1080, 1920, 1080))
        ]
        result = ButtonDetector(wk.CHEST_NO_CLAIM_BUTTON).analyze(frame, Box(x1, y1, x2 - x1, y2 - y1))
        self.assertTrue(result.matched, result.failed)
        self.assertFalse(
            ButtonDetector(wk.CHEST_NO_CLAIM_BUTTON)
            .analyze(np.zeros((1080, 1920, 3), np.uint8), Box(x1, y1, x2 - x1, y2 - y1))
            .matched
        )

    def test_name_matchers_accept_default_limited_names(self):
        for name in ("拿它们热身", "已确认目标"):
            pattern = wk._name_matchers(name)[0]
            self.assertIsNotNone(pattern.match(name))
            self.assertIsNotNone(pattern.match(name + "…"))
            self.assertIsNotNone(pattern.match(name + "……"))
        self.assertIsNone(wk._name_matchers("拿它们热身")[0].match("拿蝶练手"))

    def test_name_matchers_accept_ocr_punctuation(self):
        for name in CRISIS_PERMANENT_BOSSES:
            pattern = wk._name_matchers(name)[0]
            variants = [name, name + "…", name + "……", "…" + name]
            if "，" in name:
                variants.append(name.replace("，", ","))
                variants.append(name.replace("，", ""))
            for text in variants:
                self.assertIsNotNone(pattern.match(text), (name, text))
        pattern = wk._name_matchers("……本来想捡海草")[0]
        self.assertIsNone(pattern.match("卷土重来"))

    def test_crisis_counter_ocr(self):
        from garden_pilot.ocr import TextRecognizer

        frame = _paste(_fixture("ap_weekly_crisis_counters.png"), 1340, 10)
        reader = TextRecognizer()

        def recognize(box, frame):
            left, top, right, bottom = [round(v * d) for v, d in zip(box, (1920, 1080) * 2)]
            return [
                Box(left + x, top + y, w, h, name=name)
                for name, x, y, w, h in reader.detections(frame[top:bottom, left:right])
            ]

        task = SimpleNamespace(
            width=1920,
            height=1080,
            box_of_screen=lambda *box: box,
            ocr=recognize,
            is_loading_screen=lambda current: False,
            loop=lambda timeout, raise_if_time_out=None: [frame, frame],
            _on_crisis_page=lambda current: True,
        )
        self.assertEqual(wk.WeeklyCrisisTask._read_crisis_counters(task), (0, 5))


class WangeReplay(wk.WeeklyWangeTask):
    """往厄残影回放：按剩余次数与体力循环，领取倍率随体力。"""

    def __init__(self, remaining=(3, 2, 1, 0), powers=(214, 134, 54), cost=40, unchanged=False):
        self.config = {
            wk.WANGE_TARGET_KEY: "双翼之舞",
            wk.DIFFICULTY_KEY: 4,
            wk.WANGE_IN_GAME_AUTO_KEY: False,
        }
        self.info = {}
        self.logs = []
        self.runs = 0
        self._remaining = iter(remaining)
        self._powers = iter(powers)
        self._power = 0
        self._wange_cost = cost
        self._unchanged = unchanged
        self.ui_ensure = lambda page: True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
        self._select_wange_stage = lambda stage, timeout=24.0: True
        self._read_wange_cost = lambda: cost

    def _read_wange_remaining(self, timeout=20.0):
        value = next(self._remaining)
        self._wange_remaining = value
        self._wange_total = 3
        return value

    def _wait_wange_remaining(self, previous, timeout=20.0):
        if self._unchanged:
            return None
        value = previous - 1
        self._wange_remaining = value
        return value

    def _get_power(self):
        self._power = next(self._powers)
        self._entry_power = self._power
        return self._power

    def run_once(self, previous=None):
        self.runs += 1
        multiplier = min(3, self._power // self._wange_cost)
        self._multipliers.append(multiplier)
        self._entry_power = self._power - multiplier * self._wange_cost


class CrisisReplay(wk.WeeklyCrisisTask):
    """危机讨伐回放：限时本与常驻本按道具数量循环。"""

    def __init__(self, target="白费了阳光", limited=("", ""), blue=5, yellow=10, stuck=False):
        self.config = {
            wk.CRISIS_TARGET_KEY: target,
            wk.CRISIS_LIMITED_ONE_KEY: limited[0],
            wk.CRISIS_LIMITED_TWO_KEY: limited[1],
            wk.CRISIS_IN_GAME_AUTO_KEY: False,
        }
        self.info = {}
        self.logs = []
        self.blue = blue
        self.yellow = yellow
        self.runs: list[tuple[str, int]] = []
        self.claimed_weekly = 0
        self._stuck = stuck
        self._last_multiplier = 1
        self._last_boss = ""
        self.ui_ensure = lambda page: True
        self._claim_weekly_active = self._fake_claim
        self._read_crisis_counters = self._fake_counters
        self._select_crisis_boss = lambda name, timeout=20.0: True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))

    def _fake_claim(self):
        self.claimed_weekly += 1

    def _run_crisis_boss(self, name, use_game_auto, multiplier):
        self.runs.append((name, multiplier))
        self._last_multiplier = multiplier
        self._last_boss = name

    def _fake_counters(self, timeout=20.0, *, previous=None):
        if previous is not None:
            if self._stuck:
                raise RuntimeError("道具数量未减少")
            if self._last_boss == self.config[wk.CRISIS_TARGET_KEY]:
                self.yellow -= wk.CRISIS_PERMANENT_COST
            else:
                self.blue -= self._last_multiplier
        return self.blue, self.yellow


class WangeNoClaimReplay(wk.WeeklyWangeTask):
    """往厄残影「不领取奖励」测试回放。"""

    def __init__(self, remaining=3, power=214, cost=40, remaining_after=3, power_after=214):
        self.config = {
            wk.WANGE_TARGET_KEY: "双翼之舞",
            wk.DIFFICULTY_KEY: 4,
            wk.WEEKLY_NO_CLAIM_TEST_KEY: True,
        }
        self.info = {}
        self.logs = []
        self.fought = 0
        self.declined = 0
        self._remaining = remaining
        self._power = power
        self._cost = cost
        self._remaining_after = remaining_after
        self._power_after = power_after
        self.ui_ensure = lambda page: True
        self._select_wange_stage = lambda stage, timeout=24.0: True
        self._read_wange_cost = lambda: cost
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))

    def _read_wange_remaining(self, timeout=20.0):
        return self._remaining

    def _get_power(self):
        self._entry_power = self._power
        return self._power

    def _enter_weekly_battle(self, page, names, group=None):
        return False

    def _fight_commission(self, *args, **kwargs):
        self.fought += 1

    def _decline_reward(self, auto_confirmed):
        self.declined += 1
        return True

    def _wait_wange_remaining_equal(self, before, timeout=20.0):
        return self._remaining_after

    def _wait_wange_power_unchanged(self, before, timeout=20.0):
        return self._power_after


class CrisisNoClaimReplay(wk.WeeklyCrisisTask):
    """危机讨伐「不领取奖励」测试回放。"""

    def __init__(self, blue=5, yellow=10):
        self.config = {
            wk.CRISIS_TARGET_KEY: "白费了阳光",
            wk.WEEKLY_NO_CLAIM_TEST_KEY: True,
        }
        self.info = {}
        self.logs = []
        self.blue = blue
        self.yellow = yellow
        self.fought = 0
        self.declined = 0
        self.claimed_weekly = 0
        self.runs: list[tuple[str, int]] = []
        self.ui_ensure = lambda page: True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
        self._claim_weekly_active = lambda: setattr(self, "claimed_weekly", self.claimed_weekly + 1)
        self._read_crisis_counters = lambda timeout=20.0: (self.blue, self.yellow)
        self._select_crisis_boss = lambda name, timeout=20.0: True
        self._enter_weekly_battle = lambda page, names, group=None: False
        self._fight_commission = lambda *args, **kwargs: setattr(self, "fought", self.fought + 1)
        self._decline_reward = lambda auto_confirmed: setattr(self, "declined", self.declined + 1) or True

    def _wait_crisis_counter_unchanged(self, bounds, before, timeout=20.0):
        return self.blue if bounds == wk.CRISIS_BLUE_BOX else self.yellow


class BossSelectReplay(wk.WeeklyCrisisTask):
    """选本回放：标题已匹配 / 列表直接命中 / 沉底后滚动命中。"""

    listing_hits: list = []

    def __init__(self, title_match=False):
        self._title = title_match
        self.scroll_calls = 0
        self.clicks = []
        self._time = 0.0
        self.box_of_screen = lambda *box: box
        self.ocr = lambda match=None, box=None, frame=None: [object()] if self._title else []
        self.is_loading_screen = lambda frame: False
        self._handle_bond_level_up = lambda frame: False
        self._on_crisis_page = lambda frame: True
        self.active_time = lambda: self._time
        self.loop = lambda timeout, raise_if_time_out=False: iter(range(2))
        self.click = lambda target: self.clicks.append(target)

    def detect_with_scroll(self, **kwargs):
        self.scroll_calls += 1
        return "scrolled-hit"


class UnlockReplay(wk.WeeklyWangeUnlockTask):
    """往厄残影解锁难度回放：按各副本锁定档位逐档清场（不领取结算）。"""

    def __init__(self, locks_by_stage, *, progress=True, vi_complete=()):
        self.config = {wk.WANGE_IN_GAME_AUTO_KEY: False}
        self.info = {}
        self.logs = []
        self._locks = {stage: list(levels) for stage, levels in locks_by_stage.items()}
        self._vi_stars = {
            stage: [True, True, True] if stage in vi_complete else [False, False, False]
            for stage in locks_by_stage
        }
        self._progress = progress
        self._stage = wk.WANGE_STAGES[0]
        self.selected = 0
        self.played: list[tuple[str, int]] = []
        self.selected_levels: list[tuple[str, int]] = []
        self.power = 214
        self.remaining = 3
        self.ui_ensure = lambda page: True
        self.next_frame = lambda: None
        self.sleep = lambda seconds: None
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
        self._read_wange_cost = lambda: 40

    def _select_wange_stage(self, stage, timeout=24.0):
        self._stage = stage
        return True

    def _read_wange_remaining(self, timeout=20.0):
        return self.remaining

    def _read_wange_power(self, frame=None):
        return self.power

    def _read_locked_tiers(self, timeout=12.0):
        return list(self._locks[self._stage])

    def _select_difficulty(self, level, timeout=15.0):
        self.selected = level
        self.selected_levels.append((self._stage, level))
        return True

    def _read_star_conditions(self, timeout=6.0):
        return list(self._vi_stars[self._stage])

    def _fight_unlock_round(self, stage, use_game_auto):
        self.played.append((stage, self.selected))
        if self.selected == wk.WANGE_TIERS:
            self._vi_stars[stage] = [True, True, True]
        elif self._progress and self._locks[stage]:
            self._locks[stage].pop(0)


class _NoAutoFightReplay(wk.WeeklyWangeTask):
    """没有自动战斗选项（未通关副本）时的脚本战斗回放。"""

    def __init__(self, objectives):
        self.config = {}
        self.actions = []
        self._objectives = list(objectives)
        self._frames = list(objectives)
        self.lang = SimpleNamespace(
            commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
        )
        self.box_of_screen = lambda *box: box
        self.is_loading_screen = lambda frame: False
        self._game_auto_combat_enabled = lambda frame: None
        self.loop = lambda timeout: iter(self._frames)
        self.active_time = lambda: 0.0
        self.sleep = lambda seconds: None
        self.find_button = lambda box, frame=None, thresholds=None: None
        self.find_one = lambda *args, **kwargs: None
        self.find_skip_story_button = lambda frame=None: None
        self.find_chest_marker = lambda frame: None
        self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))
        self.ocr = self._fake_ocr

    def _fake_ocr(self, box=None, frame=None, **kwargs):
        return [SimpleNamespace(name=frame)]


class _FakeCombat:
    def __init__(self, task, **kwargs):
        self.combat_end_condition = None

    def combat_once(self, *args, **kwargs):
        return False


class _NoAutoEntryReplay(wk.WeeklyWangeTask):
    """进本时没有自动战斗选项的回放：单人挑战后看到关卡目标即返回 AUTO_UNAVAILABLE。"""

    def __init__(self):
        self.config = {}
        self.clicks = []
        self.logs = []
        self._time = 0.0
        self._frames = ["detail", "dungeon"]
        self.box_of_screen = lambda *box: box
        self.ui_ensure = lambda page: True
        self.is_loading_screen = lambda frame: False
        self._handle_bond_level_up = lambda frame: False
        self._game_auto_combat_enabled = lambda frame: None
        self._difficulty_target = lambda group: 0
        self._difficulty_tier_count = lambda group: 6
        self._single_challenge_button = lambda frame: "solo" if frame == "detail" else None
        self.find_button = lambda box, frame=None, thresholds=None: None
        self.find_one = lambda *args, **kwargs: None
        self.find_skip_story_button = lambda frame=None: None
        self._ui_page_appear_in_frame = lambda page, frame=None: False
        self.confirm_dialog_action = lambda frame: None
        self.click = lambda target: self.clicks.append(target)
        self.log_info = lambda message: self.logs.append(str(message))
        self.loop = lambda timeout: iter(self._frames)
        self.active_time = lambda: self._time
        self.ocr = self._fake_ocr

    def _fake_ocr(self, match=None, box=None, frame=None, **kwargs):
        if match is not None:
            return [object()] if frame == "detail" else []
        if frame == "dungeon":
            return [SimpleNamespace(name="前往调查0/1")]
        return []


class WeeklySafetyTests(unittest.TestCase):
    def _counter_replay(self, frames, limited=("", "")):
        task = CrisisReplay(limited=limited)
        del task._read_crisis_counters
        task.queue_context = SimpleNamespace(pending_review="")
        task.box_of_screen = lambda *box: box
        task.is_loading_screen = lambda frame: False
        task._on_crisis_page = lambda frame: True
        task.ocr = lambda box, frame: [SimpleNamespace(name=frame[0 if box == wk.CRISIS_BLUE_BOX else 1])]
        readings = iter(frames)
        task.loop = lambda *args, **kwargs: readings
        def fight(name, use_game_auto, multiplier):
            task.runs.append((name, multiplier))
            task.queue_context.pending_review = "领取待核验"
        task._run_crisis_boss = fight
        return task

    def test_crisis_wrong_debit_does_not_repeat_or_report_success(self):
        for limited, after in (
            (False, ("5/5", "4/10")), (False, ("5/5", "1/10")),
            (False, ("4/5", "2/10")), (True, ("4/5", "5/10")),
            (True, ("2/5", "4/10")),
        ):
            with self.subTest(limited=limited, after=after):
                task = self._counter_replay([("5/5", "5/10")] * 2 + [after] * 2,
                                            ("限时甲", "") if limited else ("", ""))
                with patch.object(wk, "crisis_limited_multipliers", return_value=(3, 2)):
                    with self.assertRaisesRegex(RuntimeError, "待核验"):
                        task.run()
                self.assertEqual(len(task.runs), 1)
                self.assertEqual(task._multipliers, [])
                self.assertTrue(task.queue_context.pending_review)
                self.assertNotIn("周常结算", task.info)

    def test_crisis_rejects_corrupt_or_mixed_frames_before_fight(self):
        task = self._counter_replay([("6/5", "5/10"), ("5/5", "5/5"),
                                     ("5/5", ""), ("", "5/10"), ("5/5", "5/10")])
        with self.assertRaisesRegex(RuntimeError, "未能识别"):
            task.run()
        self.assertFalse(task.runs)

    def test_crisis_waits_for_stable_pair_and_clears_review_after_correct_debit(self):
        task = self._counter_replay([("5/5", "5/10")] * 3 + [("5/5", "4/10"), None]
                                    + [("5/5", "2/10")] * 2)
        task.run()
        self.assertEqual(task._multipliers, [3])
        self.assertEqual(task.queue_context.pending_review, "")

    def test_crisis_unchanged_balance_and_single_frame_do_not_confirm(self):
        for final in ([], [("5/5", "2/10")], [("5/5", "2/5")] * 2):
            with self.subTest(final=final):
                task = self._counter_replay([("5/5", "5/10")] * 4 + final)
                with self.assertRaisesRegex(RuntimeError, "待核验"):
                    task.run()
                self.assertEqual(len(task.runs), 1)
                self.assertTrue(task.queue_context.pending_review)
                self.assertFalse(task._multipliers)

    def test_crisis_two_stone_week_rejects_three_stone_debit(self):
        task = self._counter_replay([("5/5", "5/10")] * 2 + [("2/5", "5/10")] * 2, ("限时甲", ""))
        with patch.object(wk, "crisis_limited_multipliers", return_value=(2, 3)):
            with self.assertRaisesRegex(RuntimeError, "预期消耗 2 蓝石"):
                task.run()
        self.assertEqual(task.runs, [("限时甲", 2)])

    def test_active_timeout_and_rejected_click_never_report_claimed(self):
        for frames in ([None, None], ["claim"], ["empty", None, "empty"]):
            with self.subTest(frames=frames):
                task = self._active_replay(frames)
                task.click = lambda target: False
                with self.assertRaisesRegex(RuntimeError, "周常活跃"):
                    task.run()
                self.assertFalse(task.runs)
                self.assertFalse(any("已领取" in line for line in task.logs))

    def _active_replay(self, frames):
        task = CrisisReplay(blue=0, yellow=0)
        del task._claim_weekly_active
        task.loop = lambda *args, **kwargs: iter(frames)
        task.is_loading_screen = lambda frame: False
        task.active_time = iter(range(0, 12, 2)).__next__
        task.box_of_screen = lambda *box: box
        task.sleep = lambda seconds: None
        task.click = lambda button: True
        task.handle_claim_popup = lambda frame: frame == "popup"
        task.find_one = lambda feature, frame, **kw: (
            feature == wk.FeatureList.active_weekly_check or
            (feature == wk.FeatureList.active_weekly_claim_task and frame == "claim")
        )
        return task

    def test_active_empty_and_clicked_have_distinct_results(self):
        for frames, expected in ((["empty", "empty"], "无可领奖励"),
                                 (["claim", "empty", "empty"], "未看到领奖回执"),
                                 (["claim", "popup", "empty", "empty"], "已领取")):
            task = self._active_replay(frames)
            task.run()
            self.assertIn(expected, task.info["周常活跃"])

    def _dialog_replay(self, text, frames, *, dialog_text=(), return_frames=()):
        task = _NoAutoEntryReplay()
        task._frames = list(frames)
        task.find_confirm_button = lambda frame: "confirm" if frame == "dialog" else None
        task._resolve_confirm_target = lambda frame: ("confirm", "confirm") if frame == "dialog" else None
        original_ocr = task.ocr

        def ocr(box=None, frame=None, **kw):
            if frame == "dialog":
                return [SimpleNamespace(name=text)]
            if frame in dialog_text and box == wk.CHEST_DIALOG_BUTTONS_BOX:
                return [SimpleNamespace(name="不领取结算", x=990, y=725, width=220, height=50)]
            if frame in return_frames and box == wk.COMMISSION_RETURN_BOX:
                return [SimpleNamespace(name="返回", x=1250, y=920, width=60, height=30)]
            return original_ocr(box=box, frame=frame, **kw)

        task.ocr = ocr
        task.loop = lambda *args, **kwargs: iter(task._frames)
        task.active_time = iter(range(1000)).__next__
        task._back_on_commission_page = lambda frame: frame == "returned"
        task._record_phase = lambda name: None
        task.info_set = lambda *args: None
        task.find_button = lambda box, frame=None, thresholds=None: "decline" if frame == "reward" else None
        task.send_key = lambda key, **kw: None
        task.move_keys = lambda keys, duration: None
        task.find_chest_marker = lambda frame: None
        task.sleep = lambda seconds: None
        return task

    def test_entry_rejects_unrelated_ambiguous_and_unrequested_dialogs(self):
        for frames, text in ((["dialog"], "是否开始挑战？"), (["detail", "dialog"], ""),
                             (["detail", "dialog"], "是否消耗晶钥石购买挑战次数？"),
                             (["detail", "dialog"], "确认放弃领取奖励？")):
            task = self._dialog_replay(text, frames)
            with self.subTest(text=text), patch.object(wk, "OcrDetector", _FakeListing):
                with self.assertRaisesRegex(RuntimeError, "弹窗"):
                    task._enter_weekly_battle(wk.page_commission_wange, ["暗焰兽"], wk.WANGE_GROUP)
                self.assertNotIn("confirm", task.clicks)

    def test_expected_entry_dialog_only_confirmed_once(self):
        task = self._dialog_replay("是否开始挑战？", ["detail", "dialog", "dialog", "dungeon"])
        with patch.object(wk, "OcrDetector", _FakeListing):
            result = task._enter_weekly_battle(wk.page_commission_wange, ["暗焰兽"], wk.WANGE_GROUP)
        self.assertIs(result, wk.AUTO_UNAVAILABLE)
        self.assertEqual(task.clicks, ["solo", "confirm"])

    def test_ambiguous_button_and_rejected_click_stop(self):
        for action in ("ambiguous", "confirm"):
            task = self._dialog_replay("是否开始挑战？", ["dialog"])
            task._resolve_confirm_target = lambda frame: (action, "confirm")
            task.click = lambda target: False
            with self.subTest(action=action), self.assertRaisesRegex(RuntimeError, "弹窗"):
                task._weekly_dialog("dialog", "入场", "")

    def test_story_prompt_uses_confirm_without_changing_checkbox(self):
        task = self._dialog_replay("是否跳过当前剧情？", ["dialog"])
        task._resolve_confirm_target = lambda frame: ("checkbox", "remember")
        self.assertEqual(task._weekly_dialog("dialog", "", ""), "跳过剧情")
        self.assertEqual(task.clicks, ["confirm"])

    def test_skip_animation_cannot_confirm_other_popups_during_battle(self):
        task = self._dialog_replay("是否消耗体力？", ["dialog"])
        task.find_one = lambda *args, **kw: SimpleNamespace(name=wk.FeatureList.dialog_remember_check)
        with self.assertRaisesRegex(RuntimeError, "跳过剧情"):
            task._handle_skip_animation("dialog")
        self.assertFalse(task.clicks)

    def test_decline_rejects_positive_claim_even_with_skip_checkbox(self):
        task = self._dialog_replay("确认领取奖励？", ["reward", "dialog"])
        task.find_one = lambda feature, frame, **kw: (
            SimpleNamespace(name=wk.FeatureList.dialog_remember_check) if frame == "dialog" else None
        )
        with self.assertRaisesRegex(RuntimeError, "弹窗"):
            task._decline_reward(False)
        self.assertEqual(task.clicks, [])

    def test_decline_does_not_click_button_shape_without_dialog_text(self):
        # 按钮检测器在过渡画面误报（frame == "reward"），但 OCR 没读到「不领取结算」：不点击。
        task = self._dialog_replay("", ["reward", "field"])
        self.assertFalse(task._decline_reward(False))
        self.assertEqual(task.clicks, [])

    def test_decline_clicks_no_claim_then_returns_from_battle_results(self):
        frames = ["field", "chest", "cutscene", "results", "returned"]
        task = self._dialog_replay("", frames, dialog_text=("chest",), return_frames=("results",))
        self.assertTrue(task._decline_reward(False))
        names = [getattr(target, "name", target) for target in task.clicks]
        self.assertEqual(names, ["不领取结算", "返回"])

    def test_chest_dialog_and_return_ocr_validation(self):
        task = _NoAutoEntryReplay()

        def ocr(box=None, frame=None, **kw):
            if box == wk.CHEST_DIALOG_BUTTONS_BOX:
                return [
                    SimpleNamespace(name="X"),
                    SimpleNamespace(name="不领取结算", x=990, y=725, width=220, height=50),
                    SimpleNamespace(name="领取结算", x=1270, y=725, width=200, height=50),
                ]
            if box == wk.COMMISSION_RETURN_BOX:
                return [SimpleNamespace(name="返回", x=1250, y=920, width=60, height=30)]
            return []

        task.ocr = ocr
        no_claim, claim = task._chest_dialog_buttons("frame")
        self.assertEqual((no_claim.name, claim.name), ("不领取结算", "领取结算"))
        self.assertEqual((no_claim.x, no_claim.y), (990, 725))
        back = task._battle_results_return("frame")
        self.assertEqual(back.name, "返回")
        # 只有提示框的关闭叉、没有按钮文字时不算打开宝箱弹窗。
        task.ocr = lambda box=None, frame=None, **kw: (
            [SimpleNamespace(name="X")] if box == wk.CHEST_DIALOG_BUTTONS_BOX else []
        )
        self.assertEqual(task._chest_dialog_buttons("frame"), (None, None))
        self.assertIsNone(task._battle_results_return("frame"))


class _FakeListing:
    def __init__(self, match=None, box=None):
        self._results = list(BossSelectReplay.listing_hits)

    def detect(self, frame):
        return self._results.pop(0) if self._results else None


class WeeklyFlowTests(unittest.TestCase):
    def test_wange_runs_until_remaining_or_power_exhausted(self):
        task = WangeReplay()
        task.run()
        self.assertEqual(task.runs, 3)
        self.assertEqual(task._multipliers, [3, 3, 1])
        summary = task.info["周常结算"]
        self.assertIn("往厄残影 · 双翼之舞", summary)
        self.assertIn("已结算 3 场（3倍、3倍、1倍）", summary)
        self.assertIn("剩余体力 14", summary)
        self.assertIn("本周剩余次数 0/3", summary)
        self.assertEqual(task.logs[-1], summary)

    def test_wange_stops_when_power_below_cost(self):
        task = WangeReplay(remaining=(3, 2), powers=(54, 14), cost=40)
        task.run()
        self.assertEqual(task.runs, 1)
        self.assertEqual(task._multipliers, [1])
        summary = task.info["周常结算"]
        self.assertIn("已结算 1 场（1倍）", summary)
        self.assertIn("剩余体力 14", summary)
        self.assertIn("本周剩余次数 2/3", summary)

    def test_wange_stops_when_remaining_not_decreased(self):
        task = WangeReplay(remaining=(3,), powers=(214,), unchanged=True)
        task.run()
        self.assertEqual(task.runs, 1)
        self.assertTrue(any("剩余次数没有减少" in line for line in task.logs))

    def test_wange_difficulty_target_and_click(self):
        task = WangeReplay()
        self.assertEqual(task._difficulty_tier_count(wk.WANGE_GROUP), 6)
        self.assertEqual(task._difficulty_target(wk.WANGE_GROUP), 4)
        task.config[wk.DIFFICULTY_KEY] = 0
        self.assertEqual(task._difficulty_target(wk.WANGE_GROUP), 0)
        task.config[wk.DIFFICULTY_KEY] = True
        self.assertEqual(task._difficulty_target(wk.WANGE_GROUP), 0)
        task.config[wk.DIFFICULTY_KEY] = 9
        self.assertEqual(task._difficulty_target(wk.WANGE_GROUP), 6)
        clicks = []
        task.click = lambda *args: clicks.append(args)
        task._click_difficulty(6, 2)
        self.assertEqual(clicks, [(wk.WANGE_DIFFICULTY_CENTERS[1], wk.WANGE_DIFFICULTY_Y)])
        # 每日委托分组仍走原委托难度逻辑与点击位置。
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission

        enter = EnterDailyReplay(2, [1], ["detail"])
        self.assertEqual(enter._difficulty_tier_count("daily_material"), 6)
        enter._click_difficulty(6, 2)
        self.assertEqual(
            enter.clicks,
            [(commission.COMMISSION_DIFFICULTY_CENTERS[6][1], commission.COMMISSION_DIFFICULTY_Y)],
        )

    def test_crisis_permanent_repeats_three_times_at_ten_stones(self):
        task = CrisisReplay(blue=5, yellow=10)
        task.run()
        self.assertEqual(task.claimed_weekly, 1)
        self.assertEqual(task.runs, [("白费了阳光", 3), ("白费了阳光", 3), ("白费了阳光", 3)])
        self.assertEqual(task.yellow, 1)
        summary = task.info["周常结算"]
        self.assertIn("常驻 白费了阳光 3 场（3倍）", summary)
        self.assertIn("晶钥石剩 1", summary)
        self.assertIn("蓝石剩 5", summary)

    def test_crisis_limited_and_permanent(self):
        task = CrisisReplay(limited=("限时甲", "限时乙"), blue=5, yellow=4)
        with patch.object(wk, "crisis_limited_multipliers", return_value=(3, 2)):
            task.run()
        self.assertEqual(
            task.runs,
            [("限时甲", 3), ("限时乙", 2), ("白费了阳光", 3)],
        )
        self.assertEqual(task.blue, 0)
        self.assertEqual(task.yellow, 1)
        summary = task.info["周常结算"]
        self.assertIn("限时 限时甲 1 场（3倍）", summary)
        self.assertIn("限时 限时乙 1 场（2倍）", summary)
        self.assertIn("晶钥石剩 1", summary)
        self.assertIn("蓝石剩 0", summary)

    def test_crisis_limited_multipliers_swap_next_week(self):
        task = CrisisReplay(limited=("拿它们热身", "已确认目标"), blue=5, yellow=2)
        with patch.object(wk, "crisis_limited_multipliers", return_value=(2, 3)):
            task.run()
        self.assertEqual(
            task.runs,
            [("拿它们热身", 2), ("已确认目标", 3)],
        )
        self.assertEqual(task.blue, 0)
        self.assertEqual(task.yellow, 2)
        summary = task.info["周常结算"]
        self.assertIn("限时 拿它们热身 1 场（2倍）", summary)
        self.assertIn("限时 已确认目标 1 场（3倍）", summary)
        self.assertIn("蓝石剩 0", summary)

    def test_crisis_skips_limited_when_blue_insufficient(self):
        task = CrisisReplay(limited=("限时甲", "限时乙"), blue=4, yellow=2)
        with patch.object(wk, "crisis_limited_multipliers", return_value=(3, 2)):
            task.run()
        self.assertEqual(task.runs, [("限时甲", 3)])
        self.assertTrue(any("蓝石不足 2 枚" in line for line in task.logs))
        self.assertIn("限时 限时甲 1 场（3倍）", task.info["周常结算"])

    def test_crisis_no_runs_when_stones_low(self):
        task = CrisisReplay(blue=0, yellow=2)
        task.run()
        self.assertEqual(task.runs, [])
        self.assertIn("未挑战", task.info["周常结算"])

    def test_crisis_counter_not_decreased_raises(self):
        task = CrisisReplay(blue=0, yellow=10, stuck=True)
        with self.assertRaisesRegex(RuntimeError, "未减少"):
            task.run()

    def test_wange_no_claim_test_option(self):
        task = WangeNoClaimReplay()
        task.run()
        self.assertEqual(task.fought, 1)
        self.assertEqual(task.declined, 1)
        summary = task.info["周常结算"]
        self.assertTrue(summary.startswith("测试模式（不领取奖励）：往厄残影 · 双翼之舞"))
        self.assertIn("难度 IV", summary)
        self.assertIn("已战斗并选择不领取结算", summary)
        self.assertIn("体力 214→214", summary)
        self.assertIn("本周剩余次数 3→3", summary)
        self.assertIn("未消耗，已核对", summary)
        # 体力不足时不会进入战斗。
        low = WangeNoClaimReplay(power=30, cost=40)
        with self.assertRaisesRegex(RuntimeError, "不足以进入"):
            low.run()
        self.assertEqual(low.fought, 0)

    def test_wange_no_claim_detects_unexpected_consumption(self):
        fake = SimpleNamespace(
            loop=lambda timeout, raise_if_time_out=False: iter([object(), object()]),
            is_loading_screen=lambda frame: False,
            _on_wange_page=lambda frame: True,
            box_of_screen=lambda *box: box,
            ocr=lambda box=None, frame=None: [SimpleNamespace(name="2/3")],
        )
        with self.assertRaisesRegex(RuntimeError, "不应减少"):
            wk.WeeklyWangeTask._wait_wange_remaining_equal(fake, 3)
        fake_power = SimpleNamespace(
            loop=lambda timeout, raise_if_time_out=False: iter([object(), object()]),
            is_loading_screen=lambda frame: False,
            _on_wange_page=lambda frame: True,
            _read_wange_power=lambda frame: 174,
        )
        with self.assertRaisesRegex(RuntimeError, "不应扣除"):
            wk.WeeklyWangeTask._wait_wange_power_unchanged(fake_power, 214)

    def test_crisis_no_claim_test_option(self):
        task = CrisisNoClaimReplay(blue=5, yellow=10)
        task.run()
        self.assertEqual(task.claimed_weekly, 0)
        self.assertEqual(task.fought, 1)
        self.assertEqual(task.declined, 1)
        summary = task.info["周常结算"]
        self.assertTrue(summary.startswith("测试模式（不领取奖励）：危机讨伐 · 常驻 白费了阳光"))
        self.assertIn("已战斗并选择不领取结算", summary)
        self.assertIn("晶钥石 10→10", summary)
        self.assertIn("蓝石 5→5", summary)
        self.assertIn("未消耗，已核对", summary)
        self.assertEqual(task.runs, [])

    def test_crisis_no_claim_detects_unexpected_consumption(self):
        fake = SimpleNamespace(
            loop=lambda timeout, raise_if_time_out=False: iter([object(), object()]),
            is_loading_screen=lambda frame: False,
            _on_crisis_page=lambda frame: True,
            box_of_screen=lambda *box: box,
            ocr=lambda box=None, frame=None: [SimpleNamespace(name="7/10")],
        )
        with self.assertRaisesRegex(RuntimeError, "不应变化"):
            wk.WeeklyCrisisTask._wait_crisis_counter_unchanged(fake, wk.CRISIS_YELLOW_BOX, 10)

    def test_select_crisis_boss_scrolls_when_row_moved(self):
        with patch.object(wk, "OcrDetector", _FakeListing):
            BossSelectReplay.listing_hits = []
            task = BossSelectReplay()
            self.assertFalse(task._select_crisis_boss("卷土重来", timeout=1.0))
            self.assertEqual(task.scroll_calls, 1)
            self.assertEqual(task.clicks, ["scrolled-hit"])
            # 列表直接命中时不触发滚动。
            BossSelectReplay.listing_hits = ["row-hit"]
            task = BossSelectReplay()
            self.assertFalse(task._select_crisis_boss("卷土重来", timeout=1.0))
            self.assertEqual(task.scroll_calls, 0)
            self.assertEqual(task.clicks, ["row-hit"])
        # 右侧标题已经显示目标时直接返回。
        task = BossSelectReplay(title_match=True)
        self.assertTrue(task._select_crisis_boss("卷土重来", timeout=1.0))
        self.assertEqual(task.scroll_calls, 0)

    def test_wange_unlock_all_three_stages_to_vi(self):
        task = UnlockReplay(
            {
                "暗焰兽": [5, 6],
                "双翼之舞": [],
                "灾陨者": [4, 5, 6],
            }
        )
        task.run()
        self.assertEqual(
            task.played,
            [
                ("暗焰兽", 4),
                ("暗焰兽", 5),
                ("暗焰兽", 6),
                ("双翼之舞", 6),
                ("灾陨者", 3),
                ("灾陨者", 4),
                ("灾陨者", 5),
                ("灾陨者", 6),
            ],
        )
        self.assertEqual(task.selected_levels[-1], ("灾陨者", 6))
        self.assertTrue(all(not locks for locks in task._locks.values()))
        self.assertTrue(all(all(stars) for stars in task._vi_stars.values()))
        summary = task.info["周常结算"]
        self.assertTrue(summary.startswith("测试模式（解锁难度）："))
        self.assertIn("暗焰兽 从 IV 逐档到 VI（不领取结算 3 场：IV、V、VI；VI 三颗星已亮）", summary)
        self.assertIn("双翼之舞 VI 打了一场不领取结算；VI 三颗星已亮", summary)
        self.assertIn("灾陨者 从 III 逐档到 VI（不领取结算 4 场：III、IV、V、VI；VI 三颗星已亮）", summary)
        self.assertIn("体力 214→214", summary)
        self.assertIn("本周剩余次数 3→3", summary)
        self.assertIn("未消耗，已核对", summary)
        self.assertEqual(task.info["测试结果"], summary)

    def test_wange_unlock_skips_vi_when_already_complete(self):
        task = UnlockReplay(
            {"暗焰兽": [], "双翼之舞": [], "灾陨者": []},
            vi_complete=wk.WANGE_STAGES,
        )
        task.run()
        self.assertEqual(task.played, [])
        summary = task.info["周常结算"]
        for stage in wk.WANGE_STAGES:
            self.assertIn(f"{stage} 已解锁且 VI 已完成（三颗星已亮），无需再打", summary)

    def test_star_conditions_lit_detection(self):
        frame = np.full((1080, 1920, 3), (236, 238, 236), np.uint8)
        self.assertEqual(wk.WeeklyWangeTask.star_conditions_lit(frame), [False, False, False])
        for cx_f, cy_f in wk.WANGE_STAR_CENTERS:
            cx, cy = int(round(cx_f * 1920)), int(round(cy_f * 1080))
            cv2.circle(frame, (cx, cy), 7, (150, 150, 150), -1)
        self.assertEqual(wk.WeeklyWangeTask.star_conditions_lit(frame), [False, False, False])
        cx, cy = int(round(wk.WANGE_STAR_CENTERS[0][0] * 1920)), int(
            round(wk.WANGE_STAR_CENTERS[0][1] * 1080)
        )
        cv2.circle(frame, (cx, cy), 7, (50, 180, 240), -1)
        self.assertEqual(wk.WeeklyWangeTask.star_conditions_lit(frame), [True, False, False])

    def test_wange_unlock_stops_when_next_tier_does_not_unlock(self):
        task = UnlockReplay({"暗焰兽": [6], "双翼之舞": [], "灾陨者": []}, progress=False)
        with self.assertRaisesRegex(RuntimeError, "仍未解锁下一档"):
            task.run()
        self.assertEqual(task.played, [("暗焰兽", 5)])

    def _chest_replay(self, marker, distances=()):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import CommissionDailyTask

        class ChestReplay(CommissionDailyTask):
            def __init__(self, marker):
                self.marker = marker
                self.actions = []
                self.moves = []
                self.looks = []
                self._time = 0.0
                self._distances = list(distances)
                self.box_of_screen = lambda *box: box

            def active_time(self):
                return self._time

            def find_chest_marker(self, frame):
                return self.marker

            def send_key(self, key, **kw):
                self.actions.append(("key", key))

            def active_and_send_mouse_delta(self, dx=0, dy=0, **kw):
                self.looks.append(dx)
                return True

            def move_keys(self, keys, duration):
                self.actions.append(("move", tuple(keys), duration))
                self.moves.append((self._time, tuple(keys), duration))
                self._time += duration

            def ocr(self, box=None, frame=None, **kw):
                if self._distances:
                    value = self._distances.pop(0)
                    return [SimpleNamespace(name=value)] if value is not None else []
                return []

        return ChestReplay(marker)

    def test_approach_chest_steers_toward_marker(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_MARKER_MOVE_DURATION,
            CommissionDailyTask,
        )

        left = self._chest_replay((0.35, 0.45))
        self.assertTrue(CommissionDailyTask._approach_chest(left, None))
        self.assertIn(("move", ("w", "a"), CHEST_MARKER_MOVE_DURATION), left.actions)
        right = self._chest_replay((0.62, 0.45))
        CommissionDailyTask._approach_chest(right, None)
        self.assertIn(("move", ("w", "d"), CHEST_MARKER_MOVE_DURATION), right.actions)
        center = self._chest_replay((0.5, 0.45))
        CommissionDailyTask._approach_chest(center, None)
        self.assertIn(("move", ("w",), CHEST_MARKER_MOVE_DURATION), center.actions)
        none = self._chest_replay(None)
        self.assertFalse(CommissionDailyTask._approach_chest(none, None))
        self.assertIn(("key", "f"), none.actions)

    def test_approach_chest_detours_when_distance_stalls(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_DETOUR_MOVE_DURATION,
            CHEST_MARKER_MOVE_DURATION,
            CommissionDailyTask,
        )

        task = self._chest_replay((0.50, 0.45))
        task.ocr = lambda box=None, frame=None, **kw: [SimpleNamespace(name="34n")]
        for _ in range(45):
            task._chest_move_at = -1.0
            CommissionDailyTask._approach_chest(task, None)
        self.assertEqual(task.moves[0][1], ("w",))
        self.assertEqual(task.moves[0][2], CHEST_MARKER_MOVE_DURATION)
        detours = [(keys, dur) for _, keys, dur in task.moves if dur == CHEST_DETOUR_MOVE_DURATION]
        self.assertTrue(detours)
        # 先向右（W+D）绕路；同一侧连续三次仍没靠近后改向左（W+A）。
        self.assertEqual(detours[0], (("w", "d"), CHEST_DETOUR_MOVE_DURATION))
        self.assertIn((("w", "a"), CHEST_DETOUR_MOVE_DURATION), detours)
        self.assertIn(("key", "f"), task.actions)

    def test_approach_chest_keeps_straight_while_distance_decreases(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_MARKER_MOVE_DURATION,
            CommissionDailyTask,
        )

        values = iter(range(60, 0, -1))
        task = self._chest_replay((0.50, 0.45))
        task.ocr = lambda box=None, frame=None, **kw: [SimpleNamespace(name=f"{next(values)}m")]
        for _ in range(15):
            task._chest_move_at = -1.0
            CommissionDailyTask._approach_chest(task, None)
        self.assertTrue(task.moves)
        self.assertTrue(
            all(keys == ("w",) and duration == CHEST_MARKER_MOVE_DURATION for _, keys, duration in task.moves)
        )

    def test_approach_chest_turns_back_when_marker_leaves_view(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CommissionDailyTask,
        )

        task = self._chest_replay((0.50, 0.45))
        CommissionDailyTask._approach_chest(task, None)
        task.marker = None  # 绕路后宝箱跑到画面外（上次在左侧）
        task._chest_last_marker_x = 0.30
        task._chest_marker_seen_at = task._time
        task._chest_move_at = -1.0
        self.assertTrue(CommissionDailyTask._approach_chest(task, None))
        self.assertEqual(task.moves[-1][1], ("w", "a"))
        task._chest_marker_seen_at = task._time - 20.0
        task._chest_move_at = -1.0
        self.assertFalse(CommissionDailyTask._approach_chest(task, None))

    def test_approach_chest_rotates_camera_when_marker_offscreen(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_CAMERA_TURN_COUNTS,
            CommissionDailyTask,
        )

        # 屏幕底部的方向指示（目标在身后）：原地只用鼠标调视角，不按 WASD 朝空气墙跑。
        left = self._chest_replay((0.24, 0.69))
        for _ in range(3):
            left._chest_move_at = -1.0
            self.assertTrue(CommissionDailyTask._approach_chest(left, None))
            left._time += 0.3
        self.assertEqual(left.moves, [])
        self.assertEqual(left.looks, [-CHEST_CAMERA_TURN_COUNTS] * 3)
        right = self._chest_replay((0.55, 0.82))
        for _ in range(3):
            right._chest_move_at = -1.0
            CommissionDailyTask._approach_chest(right, None)
            right._time += 0.3
        self.assertEqual(right.moves, [])
        self.assertEqual(right.looks, [CHEST_CAMERA_TURN_COUNTS] * 3)
        # 左右边缘的方向指示同样只调视角。
        edge = self._chest_replay((0.03, 0.45))
        CommissionDailyTask._approach_chest(edge, None)
        self.assertEqual(edge.looks, [-CHEST_CAMERA_TURN_COUNTS])
        self.assertEqual(edge.moves, [])
        edge_right = self._chest_replay((0.97, 0.45))
        CommissionDailyTask._approach_chest(edge_right, None)
        self.assertEqual(edge_right.looks, [CHEST_CAMERA_TURN_COUNTS])
        self.assertEqual(edge_right.moves, [])
        # 视角转到宝箱出现在画面里之后恢复正常走位。
        left.marker = (0.80, 0.40)
        left._chest_move_at = -1.0
        CommissionDailyTask._approach_chest(left, None)
        self.assertEqual(left.moves[-1][1], ("w", "d"))

    def test_approach_chest_falls_back_to_keyboard_turn_when_camera_stalls(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_CAMERA_TURN_COUNTS,
            CommissionDailyTask,
        )

        # 鼠标调视角后标记一直不动（未生效）：约 4 秒后退回键盘转身（偏左 → W+D）。
        task = self._chest_replay((0.24, 0.69))
        for _ in range(12):
            task._chest_move_at = -1.0
            CommissionDailyTask._approach_chest(task, None)
            task._time += 0.5
        self.assertIn(-CHEST_CAMERA_TURN_COUNTS, task.looks)
        self.assertIn(("w", "d"), [keys for _, keys, _ in task.moves])
        # 标记回到画面内（目标在前方）：清掉键盘转身状态，恢复正常走位。
        task.marker = (0.50, 0.45)
        task._chest_move_at = -1.0
        CommissionDailyTask._approach_chest(task, None)
        self.assertEqual(task.moves[-1][1], ("w",))
        look_count = len(task.looks)
        task.marker = (0.55, 0.82)
        task._chest_move_at = -1.0
        CommissionDailyTask._approach_chest(task, None)
        self.assertEqual(len(task.looks), look_count + 1)

    def test_skip_animation_clicks_once_and_debounces(self):
        from garden_pilot.ap.engine.data.feature_list import FeatureList
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import CommissionDailyTask

        class SkipReplay(CommissionDailyTask):
            def __init__(self):
                self.clicks = []
                self.logs = []
                self._time = 1.0

            def active_time(self):
                return self._time

            def find_one(self, feature, **kw):
                return SimpleNamespace(name="skip") if feature == FeatureList.skip_dialog else None

            def find_skip_story_button(self, frame=None):
                return None

            def box_of_screen(self, *box):
                return box

            def click(self, target):
                self.clicks.append(target)
                return True

            def log_info(self, message):
                self.logs.append(str(message))

        task = SkipReplay()
        self.assertTrue(CommissionDailyTask._handle_skip_animation(task, object()))
        self.assertEqual(len(task.clicks), 1)
        self.assertTrue(CommissionDailyTask._handle_skip_animation(task, object()))
        self.assertEqual(len(task.clicks), 1)
        task._time += 1.0
        self.assertTrue(CommissionDailyTask._handle_skip_animation(task, object()))
        self.assertEqual(len(task.clicks), 2)
        self.assertTrue(any("跳过剧情动画" in line for line in task.logs))

    def test_fight_script_without_auto_combat_option_walks_and_finishes(self):
        task = _NoAutoFightReplay(["前往调查 0/1", "宝箱"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [("w", 0.6)])
        self.assertNotIn(("f1", None), task.actions)

    def test_fight_does_not_finish_on_battle_objective_text(self):
        # 整场战斗左上角都显示「击败当前敌人」和「完成委托」，不能当作胜利条件提前脱战。
        task = _NoAutoFightReplay(["击败当前敌人", "完成委托", "击败当前敌人"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [])

    def test_fight_returns_when_chest_marker_or_reward_objective_appears(self):
        class MarkerFight(_NoAutoFightReplay):
            def find_chest_marker(self, frame):
                return (0.82, 0.44) if frame == "field" else None

            def _fake_ocr(self, box=None, frame=None, **kwargs):
                if frame == "field":
                    return [SimpleNamespace(name="打开宝箱，领取任务奖励")]
                return [SimpleNamespace(name="击败当前敌人")]

        task = MarkerFight(["击败当前敌人", "field", "never"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [])
        task = MarkerFight(["击败当前敌人", "field", "never"])
        task.find_chest_marker = lambda frame: None
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [])

    def test_enter_battle_returns_unavailable_without_auto_option(self):
        with patch.object(wk, "OcrDetector", _FakeListing):
            task = _NoAutoEntryReplay()
            result = task._enter_weekly_battle(
                wk.page_commission_wange, ["暗焰兽"], wk.WANGE_GROUP
            )
        self.assertIs(result, wk.AUTO_UNAVAILABLE)
        self.assertEqual(task.clicks, ["solo"])
        self.assertTrue(any("脚本战斗" in line for line in task.logs))
        # 自动战斗选项存在时仍按原逻辑返回开/关状态。
        self.assertTrue(task._auto_confirmed(True, True))
        self.assertFalse(task._auto_confirmed(True, wk.AUTO_UNAVAILABLE))
        self.assertTrue(task._need_script_fight(False, False))
        self.assertTrue(task._need_script_fight(True, wk.AUTO_UNAVAILABLE))
        self.assertFalse(task._need_script_fight(True, False))

    def test_wange_unlock_detects_unexpected_consumption(self):
        task = UnlockReplay({"暗焰兽": [], "双翼之舞": [], "灾陨者": []})
        task.remaining = 2
        # 开始时与本轮结束后都返回 2，不触发异常；用子类在奔跑后把次数降为 0 验证核验。
        class ConsumeReplay(UnlockReplay):
            def _read_wange_remaining(self, timeout=20.0):
                self._calls = getattr(self, "_calls", 0) + 1
                return 3 if self._calls == 1 else 0

        with self.assertRaisesRegex(RuntimeError, "不应减少"):
            ConsumeReplay({"暗焰兽": [], "双翼之舞": [], "灾陨者": []}).run()


class WeeklyPageGraphTests(unittest.TestCase):
    def test_weekly_routes_registered(self):
        from garden_pilot.ap.engine.data.page import (
            Page,
            page_commission,
            page_commission_crisis,
            page_commission_star,
            page_commission_wange,
            page_main,
        )

        Page.init_connection(page_commission_crisis)
        self.assertIs(page_commission_crisis.parent, None)
        self.assertIs(page_commission_star.parent, page_commission_crisis)
        self.assertIs(page_commission.parent, page_commission_star)
        self.assertIs(page_main.parent, page_commission)
        Page.init_connection(page_commission_wange)
        self.assertIs(page_commission.parent, page_commission_wange)
        self.assertIs(page_main.parent, page_commission)
        # 星协集会 → 地区委托 的反向链接使用底部页签点击。
        self.assertIn(page_commission, page_commission_star.links)
        self.assertIn(page_main, page_commission_star.links)
        Page.init_connection(page_main)
        self.assertIs(page_commission.parent, page_main)
        self.assertIs(page_commission_wange.parent, page_commission)
        self.assertIs(page_commission_crisis.parent, page_commission_star)


if __name__ == "__main__":
    unittest.main()
