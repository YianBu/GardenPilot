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
from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission_mod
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
        self.assertTrue(defaults.weekly_wange_in_daily)
        self.assertEqual(defaults.weekly_wange_start_day, "周五")
        self.assertEqual(defaults.weekly_wange_target, WANGE_STAGES[0])
        self.assertEqual(defaults.weekly_wange_difficulty, 0)
        self.assertFalse(defaults.weekly_wange_in_game_auto)
        self.assertFalse(defaults.weekly_wange_test_no_claim)
        self.assertTrue(defaults.weekly_crisis_in_daily)
        self.assertEqual(defaults.weekly_crisis_target, CRISIS_PERMANENT_BOSSES[0])
        self.assertEqual(defaults.weekly_crisis_limited_first, "拿它们热身")
        self.assertEqual(defaults.weekly_crisis_limited_second, "已确认目标")
        self.assertFalse(defaults.weekly_crisis_in_game_auto)
        self.assertFalse(defaults.commission_in_game_auto)
        self.assertFalse(defaults.weekly_crisis_test_no_claim)
        self.assertEqual(len(CRISIS_PERMANENT_BOSSES), 10)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ap.json"
            custom = ApSettings(
                weekly_wange_in_daily=False,
                weekly_wange_start_day="周一",
                weekly_wange_target="灾陨者",
                weekly_wange_difficulty=5,
                weekly_wange_in_game_auto=True,
                weekly_wange_test_no_claim=True,
                weekly_crisis_in_daily=False,
                weekly_crisis_target="……本来想捡海草",
                weekly_crisis_limited_first="限时甲",
                weekly_crisis_limited_second="限时乙",
                weekly_crisis_in_game_auto=True,
                weekly_crisis_test_no_claim=True,
                commission_in_game_auto=True,
            )
            save_settings(custom, path)
            loaded = load_settings(path, strict=True)
            self.assertEqual(loaded.weekly_crisis_limited_second, "限时乙")
            for name in (
                "weekly_wange_in_daily",
                "weekly_wange_start_day",
                "weekly_wange_target",
                "weekly_wange_difficulty",
                "weekly_wange_in_game_auto",
                "weekly_wange_test_no_claim",
                "weekly_crisis_in_daily",
                "weekly_crisis_target",
                "weekly_crisis_limited_first",
                "weekly_crisis_limited_second",
                "weekly_crisis_in_game_auto",
                "weekly_crisis_test_no_claim",
                "commission_in_game_auto",
            ):
                self.assertEqual(getattr(loaded, name), getattr(custom, name), name)

    def test_wange_trigger_matches_nte_pilgrimage_start_day(self):
        from garden_pilot.ap.settings import wange_runs_today

        # 与异环异象巡礼一致：从每周开始日运行到周日，更早的日期跳过。
        self.assertTrue(wange_runs_today("周五", 4))
        self.assertTrue(wange_runs_today("周五", 5))
        self.assertTrue(wange_runs_today("周五", 6))
        for weekday in range(4):
            self.assertFalse(wange_runs_today("周五", weekday))
        self.assertTrue(wange_runs_today("周一", 0))
        self.assertFalse(wange_runs_today("周日", 5))
        self.assertTrue(wange_runs_today("周日", 6))
        self.assertTrue(wange_runs_today("", 0))
        self.assertTrue(wange_runs_today("不存在", 0))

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
                '"weekly_wange_difficulty": 9, "weekly_wange_start_day": "周八", '
                '"weekly_wange_in_daily": "false", "weekly_crisis_limited_first": "  "}',
                encoding="utf-8",
            )
            loaded = load_settings(path)
            self.assertEqual(loaded.weekly_wange_target, "")
            self.assertEqual(loaded.weekly_crisis_target, "")
            self.assertEqual(loaded.weekly_wange_difficulty, 0)
            self.assertEqual(loaded.weekly_wange_start_day, "周五")
            self.assertFalse(loaded.weekly_wange_in_daily)
            self.assertTrue(loaded.weekly_crisis_in_daily)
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
            {
                key: value
                for key, value in unlock_configs["WeeklyWangeUnlockTask"].items()
                if not key.startswith("自动战斗")
            },
            {"使用游戏内自动战斗": False, "Exit After Task": False},
        )
        # 上游原版混用：开启「使用游戏内自动战斗」后各任务都交给游戏内 F1 托管；
        # 默认关闭时由脚本战斗，通关后开启游戏内自动战斗领取奖励。
        game_auto = task_configs(
            ApSettings(
                commission_in_game_auto=True,
                weekly_wange_in_game_auto=True,
                weekly_crisis_in_game_auto=True,
            )
        )
        self.assertTrue(game_auto["CommissionDailyTask"]["使用游戏内自动战斗"])
        self.assertTrue(game_auto["WeeklyWangeTask"]["使用游戏内自动战斗"])
        self.assertTrue(game_auto["WeeklyCrisisTask"]["使用游戏内自动战斗"])
        self.assertTrue(game_auto["WeeklyWangeUnlockTask"]["使用游戏内自动战斗"])
        self.assertFalse(game_auto["CommissionDailyTask"]["Exit After Task"])
        # 杂项页的自动战斗配置同样同步到周常（含解锁测试）任务的脚本战斗。
        self.assertEqual(
            unlock_configs["WeeklyWangeUnlockTask"]["自动战斗红条灵敏度"], 100
        )
        self.assertEqual(
            unlock_configs["WeeklyCrisisTask"]["自动战斗脱战红条灵敏度"], 70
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
                "周常结算": "测试模式：白费了阳光 · 异辉晶钥石 5/5 · 晶钥石 10/10 · 限时本 未配置 · "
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

    def test_module_integrates_weeklies_into_daily_flow(self):
        from garden_pilot.ap import settings as ap_settings_module
        from garden_pilot.ap.settings import daily_actions
        from garden_pilot.modules import REGISTRY
        from garden_pilot.modules.ap import AP_DAILY_KEYS, AP_TASKS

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
        specs = {spec.key: spec for spec in AP_TASKS}
        for key in ("ap_weekly_wange", "ap_weekly_crisis"):
            self.assertIn(key, AP_DAILY_KEYS)
            self.assertTrue(specs[key].weekly)
            self.assertIsNone(specs[key].weekly_day)
            self.assertEqual(specs[key].group, "每日任务")
        # 往厄残影是每日目标（排最前），危机讨伐是附加任务（排最后）。
        self.assertEqual(
            daily_actions(
                ["ap_weekly_wange", "ap_commission_daily", "ap_home_daily", "ap_weekly_crisis"]
            ),
            ["ap_weekly_wange", "ap_daily", "ap_home_daily", "ap_weekly_crisis"],
        )
        self.assertNotIn("ap_weekly_wange", [k for k, _n, _d in module.schedule_modules()])
        self.assertNotIn("ap_weekly_crisis", [k for k, _n, _d in module.schedule_modules()])
        original_loader = ap_settings_module.load_settings
        try:
            ap_settings_module.load_settings = lambda **kwargs: ApSettings(
                daily_tasks=["ap_commission_daily"],
                extra_tasks=["ap_home_daily", "ap_home_production"],
            )
            self.assertEqual(
                module.daily_actions(),
                ["ap_weekly_wange", "ap_daily", "ap_home_daily", "ap_home_production", "ap_weekly_crisis"],
            )
            self.assertEqual(
                module.daily_expansion("ap_daily"),
                ["ap_weekly_wange", "ap_home_daily", "ap_home_production", "ap_weekly_crisis"],
            )
            ap_settings_module.load_settings = lambda **kwargs: ApSettings(
                daily_tasks=[], extra_tasks=[], weekly_wange_in_daily=False, weekly_crisis_in_daily=False
            )
            self.assertEqual(module.daily_actions(), [])
            self.assertEqual(module.daily_expansion("ap_daily"), [])
        finally:
            ap_settings_module.load_settings = original_loader

    def test_wange_skips_before_start_day_without_launching_engine(self):
        from garden_pilot.ap import runtime

        logs = []
        with patch.object(runtime, "wange_runs_today", return_value=False), patch.object(
            runtime.engine_config, "build_engine_config", side_effect=AssertionError("不应启动引擎")
        ):
            result = runtime.run_ap_task("ap_weekly_wange", ApSettings(), on_log=logs.append)
        self.assertTrue(result["ok"])
        self.assertFalse(result["stopped"])
        self.assertEqual(result["info"]["周常结算"], "今天不在往厄残影运行日（周五 起），跳过")
        self.assertEqual(result["evidence"], "今天不在往厄残影运行日（周五 起），跳过")
        self.assertEqual(logs, ["今天不在往厄残影运行日（周五 起），跳过"])
        # 免消耗测试预览不受运行日限制。
        with patch.object(runtime, "wange_runs_today", return_value=False), patch.object(
            runtime.engine_config, "build_engine_config", side_effect=RuntimeError("reached engine")
        ), self.assertRaisesRegex(RuntimeError, "reached engine"):
            runtime.run_ap_task("ap_weekly_wange", ApSettings(), on_log=logs.append, test_mode=True)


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
    """往厄残影回放：按剩余次数与体力循环，每次领取固定消耗 40 体力（无多倍）。"""

    def __init__(self, remaining=(3, 2, 1, 0), powers=(214, 134, 54), cost=40, unchanged=False,
                 card_remaining=None):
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
        self._card_remaining = card_remaining
        self.ensured = []
        self.ui_ensure = lambda page: self.ensured.append(page) or True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
        self._select_wange_stage = lambda stage, timeout=24.0: True
        self._read_wange_cost = lambda: cost

    def _read_wange_card_remaining(self, timeout=8.0):
        if self._card_remaining is None:
            return None
        self._wange_remaining = self._card_remaining
        self._wange_total = 3
        return self._card_remaining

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
        self._multipliers.append(1)
        self._entry_power = self._power - self._wange_cost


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
        self.ensured: list = []
        self._stuck = stuck
        self._last_multiplier = 1
        self._last_boss = ""
        self.ui_ensure = self._fake_ensure
        self._read_crisis_counters = self._fake_counters
        self._select_crisis_boss = lambda name, timeout=20.0: True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))

    def _fake_ensure(self, page):
        self.ensured.append(page)
        return True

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
        self.runs: list[tuple[str, int]] = []
        self.ui_ensure = lambda page: True
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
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
        self.middle_clicks = []
        self.mouse_deltas = []
        self.logs = []
        self.visited = []
        self._objectives = list(objectives)
        self._frames = list(objectives)
        self.lang = SimpleNamespace(
            commission=SimpleNamespace(matchers_for_all_locales=lambda key: [])
        )
        self.box_of_screen = lambda *box: box
        self.is_loading_screen = lambda frame: False
        self._game_auto_combat_enabled = lambda frame: None
        self.loop = self._frame_loop
        self.active_time = lambda: 0.0
        self.sleep = lambda seconds: None
        self.find_button = lambda box, frame=None, thresholds=None: None
        self.find_one = lambda *args, **kwargs: None
        self.find_skip_story_button = lambda frame=None: None
        self.find_chest_marker = lambda frame: None
        self.send_key = lambda key, **kw: self.actions.append((key, kw.get("down_time")))
        self.middle_click = lambda **kw: self.middle_clicks.append(kw.get("name"))
        self.active_and_send_mouse_delta = lambda dx, dy: self.mouse_deltas.append((dx, dy))
        self.log_info = lambda message: self.logs.append(str(message))
        self.log_warning = lambda message: self.logs.append(str(message))
        self.ocr = self._fake_ocr

    def _frame_loop(self, timeout=0):
        for frame in self._frames:
            self.visited.append(frame)
            yield frame

    def _fake_ocr(self, box=None, frame=None, **kwargs):
        return [SimpleNamespace(name=frame)]


class _CrisisSettlementReplay(wk.WeeklyCrisisTask):
    """危机讨伐领奖后结算页回放：MVP 展示页 → 战斗结算页 → 危机讨伐选择页。"""

    def __init__(self):
        self.config = {}
        self.info = {}
        self._active_boss = "白费了阳光"
        self.clicks = []
        self.approaches = 0
        self._frames = []
        self._time = 0.0
        self.box_of_screen = lambda *box: box
        self.is_loading_screen = lambda frame: False
        self._handle_skip_animation = lambda frame: False
        self._game_auto_combat_enabled = lambda frame: None
        self._record_phase = lambda name: None
        self.find_button = lambda box, frame=None, thresholds=None: None
        self.find_chest_marker = lambda frame: None
        self._chest_action = lambda frame, claim, cost, *, power=None: claim
        self._back_on_commission_page = lambda frame: frame == "page"
        self.click = lambda *args: self.clicks.append(args[0] if len(args) == 1 else args) or True
        self.active_time = lambda: self._time
        self.sleep = lambda seconds: None
        self.info_set = lambda *args: None
        self.ocr = lambda box=None, frame=None, **kw: []

    def _approach_chest(self, frame):
        self.approaches += 1
        return True


class _FakeCombat:
    def __init__(self, task, **kwargs):
        self.combat_end_condition = None

    def combat_once(self, *args, **kwargs):
        return False


class _NoAutoEntryReplay(wk.WeeklyWangeTask):
    """进本时没有自动战斗选项的回放：单人挑战后看到关卡目标，等过图标宽限仍未出现即返回 AUTO_UNAVAILABLE。"""

    def __init__(self):
        self.config = {}
        self.clicks = []
        self.logs = []
        self._time = 0.0
        self._frames = ["detail", "dungeon", "dungeon", "dungeon"]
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
        self.loop = self._frame_loop
        self.active_time = lambda: self._time
        self.ocr = self._fake_ocr

    def _frame_loop(self, timeout=0):
        for frame in self._frames:
            yield frame
            self._time += 1.0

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
            with self.assertRaisesRegex(RuntimeError, "预期消耗 2 异辉晶钥石"):
                task.run()
        self.assertEqual(task.runs, [("限时甲", 2)])

    def test_crisis_run_does_not_open_active_page(self):
        from garden_pilot.ap.engine.data.page import page_active

        # 危机讨伐界面右上角直接显示异辉晶钥石与晶钥石，不再去周常活跃页领奖。
        self.assertFalse(hasattr(wk.WeeklyCrisisTask, "_claim_weekly_active"))
        task = CrisisReplay(blue=0, yellow=0)
        task.run()
        self.assertIn(wk.page_commission_crisis, task.ensured)
        self.assertNotIn(page_active, task.ensured)
        self.assertNotIn("周常活跃", task.info)
        self.assertFalse(any("周常活跃" in line for line in task.logs))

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
        task = self._dialog_replay(
            "是否开始挑战？", ["detail", "dialog", "dialog", "dungeon", "dungeon", "dungeon"]
        )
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

    def test_crisis_mvp_and_results_return_ocr_validation(self):
        task = _CrisisSettlementReplay()

        def ocr(box=None, frame=None, **kw):
            if frame == "mvp" and box == wk.CRISIS_MVP_BOX:
                return [SimpleNamespace(name="MVP")]
            if frame == "results":
                if box == wk.CRISIS_RESULTS_RETURN_BOX:
                    return [SimpleNamespace(name="返回", x=1650, y=920, width=60, height=30)]
                # 结算页的 MVP 在左侧，不在右上检测框内。
                if box == wk.CRISIS_MVP_BOX:
                    return [SimpleNamespace(name="完成委托")]
            return []

        task.ocr = ocr
        self.assertTrue(task._crisis_mvp_page("mvp"))
        self.assertFalse(task._crisis_mvp_page("results"))
        back = task._crisis_results_return("results")
        self.assertEqual(back.name, "返回")
        self.assertIsNone(task._crisis_results_return("mvp"))
        self.assertIsNone(task._crisis_results_return("unknown"))
        # 只有「返回」二字才视为结算页返回按钮。
        task.ocr = lambda box=None, frame=None, **kw: [SimpleNamespace(name="确认")]
        self.assertIsNone(task._crisis_results_return("results"))

    def test_finish_crisis_claims_then_clicks_mvp_blank_and_results_return(self):
        task = _CrisisSettlementReplay()
        task._frames = ["dialog", "mvp", "results", "page"]
        task.loop = lambda *args, **kwargs: iter(task._frames)
        task.find_button = lambda box, frame=None, thresholds=None: None

        def ocr(box=None, frame=None, **kw):
            if frame == "dialog" and box == wk.CHEST_DIALOG_BUTTONS_BOX:
                return [SimpleNamespace(name="领取结算")]
            if frame == "mvp" and box == wk.CRISIS_MVP_BOX:
                return [SimpleNamespace(name="MVP")]
            if frame == "results" and box == wk.CRISIS_RESULTS_RETURN_BOX:
                return [SimpleNamespace(name="返回", x=1650, y=920, width=60, height=30)]
            return []

        task.ocr = ocr
        task._finish_crisis(False, 3)
        names = [getattr(item, "name", item) for item in task.clicks]
        self.assertEqual(
            names,
            ["领取结算", wk.CRISIS_MVP_BLANK_POINT, "返回"],
        )
        # 领奖后不再走「朝宝箱走位」那套逻辑。
        self.assertEqual(task.approaches, 0)

    def test_finish_crisis_retries_mvp_blank_click_until_results_appear(self):
        task = _CrisisSettlementReplay()

        def frames():
            for at, frame in ((0.0, "dialog"), (0.5, "mvp"), (1.0, "mvp"), (2.0, "results"), (3.0, "page")):
                task._time = at
                yield frame

        task.loop = lambda *args, **kwargs: frames()

        def ocr(box=None, frame=None, **kw):
            if frame == "dialog" and box == wk.CHEST_DIALOG_BUTTONS_BOX:
                return [SimpleNamespace(name="领取结算")]
            if frame == "mvp" and box == wk.CRISIS_MVP_BOX:
                return [SimpleNamespace(name="MVP")]
            if frame == "results" and box == wk.CRISIS_RESULTS_RETURN_BOX:
                return [SimpleNamespace(name="返回", x=1650, y=920, width=60, height=30)]
            return []

        task.ocr = ocr
        task._finish_crisis(False, 3)
        names = [getattr(item, "name", item) for item in task.clicks]
        # 两次 MVP 帧之间间隔不足 1.5 秒时不重复点击空白处。
        self.assertEqual(names, ["领取结算", wk.CRISIS_MVP_BLANK_POINT, "返回"])


class _FakeListing:
    def __init__(self, match=None, box=None):
        self._results = list(BossSelectReplay.listing_hits)

    def detect(self, frame):
        return self._results.pop(0) if self._results else None


class _AttachRequiredListing:
    """模拟真实 OcrDetector：未 attach 宿主时 detect 直接抛错（选本崩溃回归）。"""

    def __init__(self, match=None, box=None):
        self._task = None
        self._results = list(BossSelectReplay.listing_hits)

    def attach(self, task):
        self._task = task
        return self

    def detect(self, frame):
        if self._task is None:
            raise RuntimeError("OcrDetector 未绑定任务宿主")
        return self._results.pop(0) if self._results else None


class WeeklyFlowTests(unittest.TestCase):
    def test_wange_runs_until_remaining_or_power_exhausted(self):
        task = WangeReplay()
        task.run()
        self.assertEqual(task.runs, 3)
        self.assertEqual(task._multipliers, [1, 1, 1])
        summary = task.info["周常结算"]
        self.assertIn("往厄残影 · 双翼之舞", summary)
        self.assertIn("已结算 3 场", summary)
        self.assertNotIn("倍", summary)
        self.assertIn("剩余体力 14", summary)
        self.assertIn("本周剩余次数 0/3", summary)
        self.assertEqual(task.logs[-1], summary)
        self.assertTrue(any("单次消耗 40 体力（无多倍）" in line for line in task.logs))

    def test_wange_stops_when_power_below_cost(self):
        task = WangeReplay(remaining=(3, 2), powers=(54, 14), cost=40)
        task.run()
        self.assertEqual(task.runs, 1)
        self.assertEqual(task._multipliers, [1])
        summary = task.info["周常结算"]
        self.assertIn("已结算 1 场", summary)
        self.assertNotIn("倍", summary)
        self.assertIn("剩余体力 14", summary)
        self.assertIn("本周剩余次数 2/3", summary)

    def test_wange_skips_directly_when_card_remaining_zero(self):
        task = WangeReplay(card_remaining=0)
        task.run()
        self.assertEqual(task.runs, 0)
        summary = task.info["周常结算"]
        self.assertIn("往厄残影 · 双翼之舞", summary)
        self.assertIn("已结算 0 场", summary)
        self.assertIn("本周剩余次数 0/3", summary)
        self.assertIn("跳过", summary)
        self.assertEqual(task.logs[-1], summary)
        # 未进入详情页，直接回到主界面。
        self.assertIn(wk.page_commission, task.ensured)
        self.assertNotIn(wk.page_commission_wange, task.ensured)
        self.assertEqual(task.ensured[-1], wk.page_main)

    def test_wange_card_remaining_reads_fraction_and_missing_is_none(self):
        task = WangeReplay()
        task.box_of_screen = lambda *box: box
        task.is_loading_screen = lambda frame: False
        task.loop = lambda timeout, raise_if_time_out=False: iter(["frame"])
        task.ocr = lambda box, frame=None, **kw: [SimpleNamespace(name="本周到余：2/3")]
        self.assertEqual(
            wk.WeeklyWangeTask._read_wange_card_remaining(task), 2
        )
        self.assertEqual((task._wange_remaining, task._wange_total), (2, 3))
        task.loop = lambda timeout, raise_if_time_out=False: iter(["blank"])
        task.ocr = lambda box, frame=None, **kw: []
        self.assertIsNone(wk.WeeklyWangeTask._read_wange_card_remaining(task))

    def test_wange_claim_is_fixed_single_cost_without_multiplier(self):
        task = WangeReplay()
        task._wange_cost = 40
        self.assertEqual(task._claim_multiplier(276, 40), 1)
        self.assertEqual(task._claim_multiplier(120, 40), 1)
        self.assertEqual(task._claim_info_text(1, 40), "消耗 40 体力（无多倍）")
        dialog = SimpleNamespace(no_claim="no", claim="claim")
        task._chest_dialog_buttons = lambda frame: (dialog.no_claim, dialog.claim)
        task._read_power = lambda frame, bounds: 276
        self.assertEqual(task._chest_action("frame", dialog.claim, 40, power=276), dialog.claim)
        self.assertIsNone(task._chest_action("frame", dialog.claim, 40, power=20))
        task._chest_dialog_buttons = lambda frame: (None, None)
        self.assertIsNone(task._chest_action("frame", dialog.claim, 40, power=276))

    def test_wange_finish_commission_clicks_claim_without_multiplier_selector(self):
        class WangeClaimReplay(wk.WeeklyWangeTask):
            def __init__(self):
                self.config = {}
                self.info = {}
                self.clicks = []
                self._time = 0.0
                self._entry_power = 276
                self._multipliers = []
                self._pending_claim = None
                self._pending_stage = ""
                self._frames = ["chest", "chest_done", "page"]
                self.box_of_screen = lambda *box: box
                self.is_loading_screen = lambda frame: False
                self._handle_skip_animation = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: None
                self._record_phase = lambda name: None
                self.find_button = lambda box, frame=None, thresholds=None: None
                self._approach_chest = lambda frame: None
                self._chest_dialog_buttons = (
                    lambda frame: ("no", "claim") if frame == "chest" else (None, None)
                )
                self._read_power = lambda frame, bounds: 276 if frame == "chest" else None
                self._back_on_commission_page = lambda frame: frame == "page"
                self.click = lambda target: self.clicks.append(target) or True
                self.active_time = lambda: self._time
                self.sleep = lambda seconds: None
                self.log_info = lambda message: None
                self.log_warning = lambda message: None
                self.info_set = lambda key, value: self.info.__setitem__(key, value)
                self.ocr = lambda box=None, frame=None, **kw: []

            def loop(self, timeout=0):
                for frame in self._frames:
                    yield frame
                    self._time += 1.0

        task = WangeClaimReplay()
        task.queue_context = SimpleNamespace(pending_review="")
        task._finish_commission(False, 40)
        self.assertEqual(task.clicks, ["claim"])
        self.assertEqual(task._pending_claim, (276, 1, 40))
        self.assertEqual(task.info["委托领取"], "消耗 40 体力（无多倍）")
        self.assertEqual(task.info["领取前体力"], 276)
        self.assertEqual(task.queue_context.pending_review, "")
        # 固定单次领取不核对扣费差额：领奖后读一次体力即记为 1 场，读到的体力异常也不报待核验。
        task._record_balance(236)
        self.assertEqual(task._multipliers, [1])
        self.assertIsNone(task._pending_claim)
        task._pending_claim = (276, 1, 40)
        task._record_balance(196)
        self.assertEqual(task._multipliers, [1, 1])
        self.assertIsNone(task._pending_claim)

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
        self.assertEqual(task.runs, [("白费了阳光", 3), ("白费了阳光", 3), ("白费了阳光", 3)])
        self.assertEqual(task.yellow, 1)
        summary = task.info["周常结算"]
        self.assertIn("常驻 白费了阳光 3 场（3倍）", summary)
        self.assertIn("晶钥石剩 1", summary)
        self.assertIn("异辉晶钥石剩 5", summary)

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
        self.assertIn("异辉晶钥石剩 0", summary)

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
        self.assertIn("异辉晶钥石剩 0", summary)

    def test_crisis_skips_limited_when_blue_insufficient(self):
        task = CrisisReplay(limited=("限时甲", "限时乙"), blue=4, yellow=2)
        with patch.object(wk, "crisis_limited_multipliers", return_value=(3, 2)):
            task.run()
        self.assertEqual(task.runs, [("限时甲", 3)])
        self.assertTrue(any("异辉晶钥石不足 2 枚" in line for line in task.logs))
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
        self.assertEqual(task.fought, 1)
        self.assertEqual(task.declined, 1)
        summary = task.info["周常结算"]
        self.assertTrue(summary.startswith("测试模式（不领取奖励）：危机讨伐 · 常驻 白费了阳光"))
        self.assertIn("已战斗并选择不领取结算", summary)
        self.assertIn("晶钥石 10→10", summary)
        self.assertIn("异辉晶钥石 5→5", summary)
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
        # 用必须 attach 的假列表：选本直接 detect 前要先 _resolve_detector 绑定任务宿主。
        with patch.object(wk, "OcrDetector", _AttachRequiredListing):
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

    def test_finish_crisis_walks_to_chest_and_claims_from_dialog(self):
        """脚本战斗没有自动战斗选项：先走位开箱；弹窗按 OCR 文字领取，不点被误判的「返回」。"""

        class FinishReplay(wk.WeeklyCrisisTask):
            def __init__(self):
                self._active_boss = "卷土重来"
                self.info = {}
                self.clicks = []
                self.approach = 0
                self.loop = lambda seconds, **kw: iter(
                    ["field", "field", "dialog", "dialog", "loading", "mvp", "results", "page"]
                )
                self.is_loading_screen = lambda frame: frame == "loading"
                self._handle_skip_animation = lambda frame: False
                self._game_auto_combat_enabled = lambda frame: None
                self._record_phase = lambda name: None
                self.box_of_screen = lambda *box: box
                self.ocr = lambda box=None, frame=None, **kw: (
                    [SimpleNamespace(name="不领取结算"), SimpleNamespace(name="领取结算")]
                    if frame == "dialog" and box == wk.CHEST_DIALOG_BUTTONS_BOX else
                    [SimpleNamespace(name="MVP")]
                    if frame == "mvp" and box == wk.CRISIS_MVP_BOX else
                    [SimpleNamespace(name="返回", x=1650, y=920, width=60, height=30)]
                    if frame == "results" and box == wk.CRISIS_RESULTS_RETURN_BOX else []
                )
                # 宝箱弹窗下方暗背景的「返回」误判不应被点击。
                self.find_button = lambda box, *, frame, thresholds: (
                    "false-return" if box == wk.COMMISSION_RETURN_BOX and frame == "dialog" else None
                )
                self.find_chest_marker = lambda frame: None
                self._approach_chest = self._fake_approach
                self._chest_action = lambda frame, claim, cost, power=None: claim
                self._back_on_commission_page = lambda frame: frame == "page"
                self.click = lambda *args: self.clicks.append(args[0] if len(args) == 1 else args) or True
                self.active_time = lambda: 0.0
                self.sleep = lambda seconds: None
                self.info_set = lambda *args: None

            def _fake_approach(self, frame):
                self.approach += 1
                return True

        task = FinishReplay()
        wk.WeeklyCrisisTask._finish_crisis(task, False, 3)
        self.assertEqual(task.approach, 2)
        names = [getattr(call, "name", call) for call in task.clicks]
        self.assertEqual(names, ["领取结算", wk.CRISIS_MVP_BLANK_POINT, "返回"])
        self.assertEqual(task._pending_stage, "卷土重来")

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

    def test_approach_chest_turns_marker_to_center_before_walking(self):
        from garden_pilot.ap.engine.tasks.onetime.commission_daily_task import (
            CHEST_MARKER_MOVE_DURATION,
            CHEST_TURN_MAX_COUNTS,
            CHEST_TURN_MIN_COUNTS,
            CommissionDailyTask,
        )

        # 标记偏左/偏右：先原地转视角把标记对到屏幕中间，不再按 W+A / W+D 斜着往前走。
        left = self._chest_replay((0.35, 0.45))
        self.assertTrue(CommissionDailyTask._approach_chest(left, None))
        self.assertEqual(left.moves, [])
        self.assertEqual(len(left.looks), 1)
        self.assertLess(left.looks[0], 0)
        self.assertGreaterEqual(abs(left.looks[0]), CHEST_TURN_MIN_COUNTS)
        self.assertLessEqual(abs(left.looks[0]), CHEST_TURN_MAX_COUNTS)
        right = self._chest_replay((0.62, 0.45))
        CommissionDailyTask._approach_chest(right, None)
        self.assertEqual(right.moves, [])
        self.assertGreater(right.looks[0], 0)
        # 偏离越多，单步转得越多（比例步幅，且有上限）。
        far = self._chest_replay((0.20, 0.45))
        CommissionDailyTask._approach_chest(far, None)
        self.assertGreater(abs(far.looks[0]), abs(left.looks[0]))
        self.assertLessEqual(abs(far.looks[0]), CHEST_TURN_MAX_COUNTS)
        # 标记已在屏幕中间：按 W 直走靠近宝箱。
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
        moves_before = len(task.moves)
        task.marker = None  # 绕路后宝箱跑到画面外（上次在左侧）
        task._chest_last_marker_x = 0.30
        task._chest_marker_seen_at = task._time
        task._chest_move_at = -1.0
        self.assertTrue(CommissionDailyTask._approach_chest(task, None))
        # 标记不在画面里时原地朝它消失的方向转视角找回来，不盲走。
        self.assertEqual(len(task.moves), moves_before)
        self.assertLess(task.looks[-1], 0)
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
        # 视角转到宝箱出现在画面里之后：先按偏离幅度把标记转到中间，居中后才直走。
        left.marker = (0.80, 0.40)
        left._chest_move_at = -1.0
        looks_before = len(left.looks)
        CommissionDailyTask._approach_chest(left, None)
        self.assertEqual(left.moves, [])
        self.assertEqual(len(left.looks), looks_before + 1)
        self.assertGreater(left.looks[-1], 0)
        left.marker = (0.50, 0.40)
        left._chest_move_at = -1.0
        CommissionDailyTask._approach_chest(left, None)
        self.assertEqual(left.moves[-1][1], ("w",))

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
        # 整场战斗左上角都显示「击败当前敌人」和「完成委托」，不能当作胜利条件提前脱战；
        # 画面里没有战斗证据（小怪在屏幕外 / 下一波还没靠近）时转动视角（有白色方向指示时
        # 朝指示方向）并尝试锁定找敌人，不再原地站桩或盲目前进。
        task = _NoAutoFightReplay(["击败当前敌人", "完成委托", "击败当前敌人"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [])
        self.assertEqual(task.middle_clicks, ["seek target"])
        self.assertEqual(task.mouse_deltas, [(commission_mod.SEEK_TURN_COUNTS, 0)])
        self.assertTrue(any("寻找敌人" in line for line in task.logs))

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
        self.assertEqual(task.visited, ["击败当前敌人", "field"])
        task = MarkerFight(["击败当前敌人", "field", "never"])
        task.find_chest_marker = lambda frame: None
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.visited, ["击败当前敌人", "field"])

    def test_fight_investigate_complete_without_combat_is_not_victory(self):
        # 刚走到调查点目标短暂显示「前往调查 1/1」：还没打过战斗，不能当成已通关。
        task = _NoAutoFightReplay(["前往调查 1/1", "前往调查 1/1"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", return_value=_FakeCombat(None)):
            task._fight_commission()
        self.assertEqual(task.actions, [("w", 0.6), ("w", 0.6)])
        self.assertEqual(task.visited, ["前往调查 1/1", "前往调查 1/1"])
        # 打过一场后目标回到「前往调查 1/1」则按原逻辑结束战斗交给结算阶段。
        class OnceCombat:
            def __init__(self):
                self.combat_end_condition = None
                self.results = [True]

            def combat_once(self, *args, **kwargs):
                return self.results.pop(0) if self.results else False

        fought = _NoAutoFightReplay(["击败当前敌人", "前往调查 1/1", "never"])
        with patch.object(wk.WeeklyWangeTask, "_new_auto_combat", side_effect=lambda: OnceCombat()):
            fought._fight_commission()
        self.assertEqual(fought.visited, ["击败当前敌人", "前往调查 1/1"])
        self.assertEqual(fought.actions, [])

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

    def test_enter_battle_waits_grace_for_late_auto_option_icon(self):
        # 刚进本时右上角 F1 图标可能比左上角目标文字晚淡入：宽限期内等到图标就按开/关返回，
        # 不再误判成未通关副本（已通关的危机讨伐第二场仍能识别自动战斗选项）。
        class LateAutoEntry(_NoAutoEntryReplay):
            def __init__(self, level):
                super().__init__()
                self._frames = ["detail", "dungeon"] * 5
                self._level = level
                self._game_auto_combat_enabled = self._late_enabled

            def _late_enabled(self, frame):
                if frame != "dungeon":
                    return None
                return self._level if self._time >= 1.5 else None

        for level in (True, False):
            with self.subTest(level=level), patch.object(wk, "OcrDetector", _FakeListing):
                task = LateAutoEntry(level)
                result = task._enter_weekly_battle(
                    wk.page_commission_crisis, ["白费了阳光"], None
                )
                self.assertIs(result, level)
                self.assertFalse(any("未检测到自动战斗选项" in line for line in task.logs))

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
