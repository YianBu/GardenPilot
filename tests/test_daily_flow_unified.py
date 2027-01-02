"""每日页「执行流程」参照鸣潮统一的离线回归。

五个游戏的每日页流程都以「游戏启动 → 大世界」开头，运行中当前步骤显示固定说明
（启动 / 登录 / 刷取所选目标），不再把原始状态文本塞进步骤说明；空闲时在目标步骤
下方显示当前选择的配置；启动 / 登录阶段按逻辑日保存，进度条与步骤计数同步。
"""

import contextlib
import os
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from garden_pilot import daily_progress
from garden_pilot.selftest_kit import isolated_daily_progress, qt_app


class UnifiedDailyFlowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = qt_app()

    def setUp(self):
        ctx = isolated_daily_progress()
        self.addCleanup(ctx.__exit__, None, None, None)
        ctx.__enter__()

    # ------------------------------------------------------------ helpers
    def _done(self, game):
        return daily_progress.done_steps(game)

    def _row(self, page, key):
        widget = page._step_widgets[key]
        return widget.title.text(), page._step_states.get(key, "pending"), widget.detail.text()

    def _details(self, page):
        return [self._row(page, key)[2] for key in page._run_step_keys]

    def _make(self, name):
        """Construct one daily page with isolated settings so keys are deterministic."""
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        if name == "ww":
            from garden_pilot.ww import settings as ww_settings
            from garden_pilot.ww import daily_page as ww_daily_ui
            from garden_pilot.ww.daily_page import WwDailyPage

            stack.enter_context(patch.object(
                ww_daily_ui, "load_settings", lambda *a, **k: dict(ww_settings.DEFAULT_SETTINGS),
            ))
            stack.enter_context(patch.object(
                ww_settings, "should_check_weekly_garden", lambda *a, **k: False,
            ))
            return WwDailyPage()
        if name == "nte":
            from garden_pilot.nte.settings import NteSettings
            from garden_pilot.nte.ui import daily as nte_daily_ui

            stack.enter_context(patch.object(
                nte_daily_ui, "load_nte_settings",
                lambda: NteSettings(routine_steps=["domain", "coffee", "claim"], extra_tasks=[]),
            ))
            stack.enter_context(patch.object(nte_daily_ui, "save_nte_settings", lambda settings: None))
            return nte_daily_ui.NteDailyPage()
        if name == "dna":
            from garden_pilot.dna import settings as dna_settings
            from garden_pilot.dna.settings import DnaDailySettings
            from garden_pilot.dna.ui.run import DnaDailyRunPage

            stack.enter_context(patch.object(
                dna_settings, "load_settings",
                lambda *args, **kwargs: DnaDailySettings(targets=["避险"], extra_tasks=[]),
            ))
            stack.enter_context(patch.object(dna_settings, "load_daily_combat_config", lambda *a, **k: {}))
            stack.enter_context(patch.object(dna_settings, "save_settings", lambda *a, **k: None))
            stack.enter_context(patch.object(dna_settings, "save_daily_combat_config", lambda *a, **k: None))
            return DnaDailyRunPage()
        if name == "ap":
            from garden_pilot.ap import boss_rotation
            from garden_pilot.ap.settings import ApSettings
            from garden_pilot.ap.ui import daily as ap_daily_ui
            import tempfile
            from pathlib import Path

            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="gp_ap_flow_")))
            stack.enter_context(patch.object(boss_rotation, "STORE_PATH", temp / "ap_boss_rotation.json"))
            stack.enter_context(patch.object(ap_daily_ui, "load_settings", lambda *a, **k: ApSettings()))
            stack.enter_context(patch.object(ap_daily_ui, "save_settings", lambda *a, **k: None))
            return ap_daily_ui.ApDailyRunPage()
        if name == "sp":
            from garden_pilot.sp.settings import SpSettings
            from garden_pilot.sp.ui import daily as sp_daily_ui

            settings = SpSettings(
                training_by_goal=False,
                training_target="行装整顿",
                training_dungeons={"行装整顿": "狼王的狩猎"},
                extra_tasks=["sp_mail"],
                claim_reputation=True,
                claim_achievement=False,
                weekly_review_enabled=False,
                hotel_mode="off",
                roam_topup=False,
            )
            stack.enter_context(patch.object(sp_daily_ui, "load_settings", lambda *a, **k: settings))
            stack.enter_context(patch.object(sp_daily_ui, "save_settings", lambda *a, **k: None))
            stack.enter_context(patch("garden_pilot.weekly.weekly_due", lambda *a, **k: False))
            stack.enter_context(patch("garden_pilot.weekly.weekly_done", lambda *a, **k: True))
            return sp_daily_ui.SpDailyRunPage()
        raise AssertionError(name)

    # -------------------------------------------------------------- tests
    def test_every_daily_flow_starts_with_launch_and_login(self):
        for name in ("ww", "nte", "dna", "ap", "sp"):
            with self.subTest(page=name):
                page = self._make(name)
                self.addCleanup(page.deleteLater)
                self.assertEqual(page._run_step_keys[:2], ["launch", "login"])
                self.assertEqual(self._row(page, "launch")[:2], ("游戏启动", "pending"))
                self.assertEqual(self._row(page, "login")[:2], ("大世界", "pending"))
                self.assertIn("游戏启动", page.step_caption.text())
                page.set_running(True)
                self.assertEqual(
                    self._row(page, "launch"),
                    ("游戏启动", "running", "正在启动游戏并等待登录…"),
                )
                self.assertIn("第 1 / ", page.step_caption.text())
                self.assertIn("游戏启动", page.step_caption.text())
                steps = page.hud_steps()
                self.assertEqual([row[0] for row in steps[:2]], ["游戏启动", "大世界"])
                self.assertEqual(steps[0][1], "running")
                page.set_running(False)

    def test_launcher_completion_persists_launch_then_login_runs(self):
        cases = (
            ("nte", "nte", "正在启动异环…", "等待回到大世界", "异象界域", "domain", "异象界域"),
            ("ap", "ap", "正在检查蓝色星原更新并进入游戏…", "启动引擎", "委托每日",
             "ap_commission_daily", "每日委托"),
            ("sp", "sp", "正在启动白银之城…", "启动引擎", "当前模块：历练 · 按培养目标",
             "sp_training", "历练"),
        )
        for name, game, launcher, engine, work, work_key, work_title in cases:
            with self.subTest(page=name):
                page = self._make(name)
                self.addCleanup(page.deleteLater)
                page.set_running(True)
                page.set_status(launcher)
                self.assertEqual(page._step_states["launch"], "running")
                # 启动器线程结束：先退出运行态，再由「启动完成」收尾「游戏启动」。
                page.set_running(False)
                page.set_status("启动完成")
                self.assertEqual(page._step_states["launch"], "done")
                self.assertIn("launch", self._done(game))
                # 任务线程接管：恢复为已完成，停在大世界。
                page.set_running(True)
                self.assertEqual(page._step_states["launch"], "done")
                self.assertEqual(page._step_states["login"], "running")
                self.assertEqual(
                    self._row(page, "login"),
                    ("大世界", "running", "等待进入大世界"),
                )
                page.set_status(engine)
                self.assertEqual(page._step_states["login"], "running")
                page.set_status(work)
                self.assertEqual(page._step_states["login"], "done")
                self.assertEqual(page._step_states[work_key], "running")
                self.assertIn("login", self._done(game))
                self.assertEqual(self._row(page, work_key)[0], work_title)
                page.set_running(False)

    def test_running_step_shows_fixed_description_not_raw_status(self):
        dna = self._make("dna")
        self.addCleanup(dna.deleteLater)
        dna.set_running(True)
        dna.set_status("每日入口 避险 1/5")
        self.assertEqual(self._row(dna, "launch")[2], "正在启动游戏并等待登录…")
        dna.set_status("已进入大世界")
        self.assertEqual(self._row(dna, "login")[2], "等待进入大世界")
        dna.set_status("每日战斗 避险 1/5")
        self.assertEqual(self._row(dna, "battle")[2], "正在刷取：避险 · 3 轮")
        dna.set_status("每日领奖")
        self.assertEqual(self._row(dna, "claim")[2], "打开今日行程并领取全部奖励")
        dna.set_status("吟游诗集领奖")
        self.assertEqual(self._row(dna, "bard")[2], "领取吟游诗集的转述见闻与见闻报酬奖励")
        dna.set_status("协会领奖")
        self.assertEqual(self._row(dna, "guild")[2], "领取协会考察奖励与 1500 活跃礼物盒")
        for detail in self._details(dna):
            self.assertNotIn("避险 1/5", detail)
            self.assertNotIn("每日领奖", detail)
        dna.set_running(False)

        ap = self._make("ap")
        self.addCleanup(ap.deleteLater)
        ap.set_running(True)
        ap.set_status("启动引擎")
        self.assertEqual(self._row(ap, "login")[2], "等待进入大世界")
        ap.set_status("委托每日")
        ap.set_status("运行中")
        ap.set_status("正在检查订单材料")
        detail = self._row(ap, "ap_commission_daily")[2]
        self.assertTrue(detail.startswith("正在刷取："))
        self.assertNotIn("运行中", detail)
        self.assertNotIn("正在检查订单材料", detail)
        ap.set_running(False)

        sp = self._make("sp")
        self.addCleanup(sp.deleteLater)
        sp.set_running(True)
        sp.set_status("启动引擎")
        self.assertEqual(self._row(sp, "login")[2], "等待进入大世界")
        sp.set_status("当前模块：历练 · 按培养目标")
        self.assertEqual(self._row(sp, "sp_training")[2], "正在刷取：行装整顿 · 狼王的狩猎")
        sp.set_running(False)
        sp.set_status("运行失败")
        self.assertEqual(self._row(sp, "sp_training")[2], "执行失败")
        sp.apply_results([{"key": "sp_daily", "outcome": "failed", "evidence": "未读到体力"}])
        self.assertIn("未读到体力", self._row(sp, "sp_training")[2])

    def test_idle_flow_shows_selected_targets_like_wuthering(self):
        ww = self._make("ww")
        self.addCleanup(ww.deleteLater)
        self.assertEqual(self._row(ww, "farm")[2], "培养目标 · 按索拉指南自动刷取")

        nte = self._make("nte")
        self.addCleanup(nte.deleteLater)
        self.assertEqual(self._row(nte, "domain")[2], "经验与甲硬币 · 角色经验")
        nte.domain_type.setCurrentIndex(nte.domain_type.findData("skill"))
        nte.ability_id.setValue(3)
        nte._refresh_config_summary()
        self.assertEqual(self._row(nte, "domain")[2], "异能升级材料 · 序号 3")

        dna = self._make("dna")
        self.addCleanup(dna.deleteLater)
        self.assertEqual(self._row(dna, "battle")[2], "避险 · 3 轮")
        dna.options.target_checks["扼守"].setChecked(True)
        self.assertEqual(self._row(dna, "battle")[2], "扼守 · 3 轮")

        ap = self._make("ap")
        self.addCleanup(ap.deleteLater)
        self.assertEqual(self._row(ap, "ap_weekly_wange")[2], "暗焰兽 · 每周开始日 周五")
        self.assertEqual(self._row(ap, "ap_commission_daily")[2], "基础材料 · 银光闪闪")
        self.assertEqual(self._row(ap, "ap_weekly_crisis")[2], "常驻目标 · 白费了阳光")
        self.assertEqual(
            [self._row(ap, key)[0] for key in ap._run_step_keys],
            ["游戏启动", "大世界", "月卡", "往厄残影", "每日委托", "家园", "每日奖励", "家园制作", "危机讨伐"],
        )

        sp = self._make("sp")
        self.addCleanup(sp.deleteLater)
        self.assertEqual(
            [self._row(sp, key)[0] for key in sp._run_step_keys],
            ["游戏启动", "大世界", "月卡", "历练", "邮件", "声望奖励"],
        )
        self.assertEqual(self._row(sp, "sp_training")[2], "行装整顿 · 狼王的狩猎")

    def test_sp_live_progress_persists_only_launch_and_login(self):
        sp = self._make("sp")
        self.addCleanup(sp.deleteLater)
        sp.set_running(True)
        sp.set_status("启动引擎")
        sp.set_status("当前模块：历练 · 按培养目标")
        sp.set_status("已完成")
        sp.set_status("当前模块：邮件")
        sp.set_status("已完成")
        sp.set_running(False)
        sp.set_status("运行失败")
        self.assertEqual(set(self._done("sp")), {"launch", "login"})
        self.assertEqual(sp._step_states.get("sp_training"), "done")
        sp.apply_results([
            {"key": "sp_daily", "outcome": "success"},
            {"key": "sp_mail", "outcome": "success"},
        ])
        self.assertEqual(set(self._done("sp")), {"launch", "login", "sp_training", "sp_mail"})


    def test_monthly_card_is_optional_step(self):
        cases = (
            ("ww", "wuthering", "10:00:15 发现月卡提示，点击领取", "发现月卡提示，点击领取"),
            ("nte", "nte", "检测到月卡弹窗，正在自动领取", "检测到月卡弹窗，正在自动领取"),
            ("dna", "dna", "发现月卡提示，点击领取", "发现月卡提示，点击领取"),
            ("ap", "ap", "发现月卡提示，点击领取", "发现月卡提示，点击领取"),
            ("sp", "sp", "领取月卡", "领取月卡"),
        )
        advance = {
            "ww": lambda page: page.log_view.appendPlainText("10:00:20 打开每日任务"),
            "nte": lambda page: page.set_status("异象界域"),
            "dna": lambda page: page.set_status("每日战斗 避险 1/5"),
            "ap": lambda page: page.set_status("委托每日"),
            "sp": lambda page: page.set_status("当前模块：历练 · 按培养目标"),
        }
        for name, game, _log_line, marker in cases:
            with self.subTest(page=name, monthly="absent"):
                page = self._make(name)
                self.addCleanup(page.deleteLater)
                self.assertEqual(page._run_step_keys[2], "monthly")
                self.assertEqual(self._row(page, "monthly")[:2], ("月卡", "pending"))
                page.set_running(True)
                advance[name](page)
                row = self._row(page, "monthly")
                self.assertEqual(row[1:], ("skipped", "未出现月卡提示"))
                self.assertEqual(page._step_widgets["monthly"].glyph._state, "skipped")
                self.assertEqual(page._step_widgets["monthly"].glyph.number, 0)
                self.assertNotIn("monthly", self._done(game))
                required = len(page._run_step_keys) - 1
                self.assertIn(f"/ {required} ", page.flow_count.text())
                self.assertEqual(page.daily_flow_progress()[1], required)
                page.set_running(False)

            with self.subTest(page=name, monthly="present"):
                page = self._make(name)
                self.addCleanup(page.deleteLater)
                daily_progress.clear(game)
                page.set_running(True)
                if name == "ww":
                    page.log_view.appendPlainText(_log_line)
                else:
                    page.append_log(marker)
                self.assertEqual(self._row(page, "monthly")[:2], ("月卡", "done"))
                self.assertEqual(page._step_widgets["monthly"].glyph.number, 3)
                self.assertIn("monthly", self._done(game))
                self.assertIn(f"/ {len(page._run_step_keys)} ", page.flow_count.text())
                page.set_running(False)
                daily_progress.clear(game)

    def test_engine_monthly_log_translation(self):
        from garden_pilot.runtime.engine import headless as headless_engine
        from garden_pilot.dna import engine_runner

        ap_line = (
            "2026-12-31 06:00:00,000 INFO TaskExecutor ui_mixin:Page switch: "
            "page_small_month_card -> page_claim_popup via <function _click_box.<locals>.<lambda> at 0x1>"
        )
        self.assertEqual(headless_engine.simplify_engine_line(ap_line), "发现月卡提示，点击领取")
        self.assertIsNone(headless_engine.simplify_engine_line(
            "2026-12-31 06:00:00,000 INFO TaskExecutor ui_mixin:Page switch: "
            "page_main -> page_menu via <function _send_key.<locals>.<lambda> at 0x1>"
        ))
        dna_line = "2026-12-31 06:00:00,000 INFO TaskExecutor dna_engine:check_monthly_card Box(x=1, y=2), ret True"
        self.assertEqual(engine_runner.simplify_engine_line(dna_line), "发现月卡提示，点击领取")
        self.assertIsNone(engine_runner.simplify_engine_line(
            "2026-12-31 06:00:00,000 INFO TaskExecutor dna_engine:check_monthly_card None, ret False"
        ))

    def test_idle_restore_marks_unseen_monthly_skipped(self):
        page = self._make("sp")
        self.addCleanup(page.deleteLater)
        required = [key for key in page._run_step_keys if key != "monthly"]
        daily_progress.mark_done("sp", required)
        page._reset_flow_to_config()
        self.assertEqual(self._row(page, "monthly")[1:], ("skipped", "未出现月卡提示"))
        self.assertEqual(page.flow_count.text(), f"{len(required)} / {len(required)} 完成")
        self.assertEqual(page.step_caption.text(), f"今日已完成 {len(required)} / {len(required)} 步")
        self.assertEqual(page.daily_flow_progress()[:2], (len(required), len(required)))

        daily_progress.mark_done("sp", ["monthly"])
        page._reset_flow_to_config()
        self.assertEqual(self._row(page, "monthly")[:2], ("月卡", "done"))
        total = len(page._run_step_keys)
        self.assertEqual(page.daily_flow_progress()[:2], (total, total))


class FlowUnifiedHudTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = qt_app()

    def test_hud_running_snapshot_uses_unified_steps(self):
        from garden_pilot.orchestration.hud import running_snapshot
        from garden_pilot.sp.settings import SpSettings
        from garden_pilot.sp.ui import daily as sp_daily_ui

        ctx = isolated_daily_progress()
        self.addCleanup(ctx.__exit__, None, None, None)
        ctx.__enter__()
        settings = SpSettings(weekly_review_enabled=False, hotel_mode="off", extra_tasks=[])
        with patch.object(sp_daily_ui, "load_settings", lambda *a, **k: settings), \
                patch.object(sp_daily_ui, "save_settings", lambda *a, **k: None), \
                patch("garden_pilot.weekly.weekly_due", lambda *a, **k: False):
            page = sp_daily_ui.SpDailyRunPage()
        self.addCleanup(page.deleteLater)
        page.set_running(True)
        page.set_status("启动引擎")
        state = SimpleNamespace(
            ww_engine_worker=None, nte_launch_worker=None,
            worker=SimpleNamespace(task_keys=["sp_daily"], current_key="sp_daily"),
            _active_step_target=page, run_board=page, _auto_sequence_active=True,
            _background_plan_name="", _last_schedule_status="", _run_failed=False,
            _auto_run_failed=False,
        )
        snap = running_snapshot(state)
        self.assertEqual(snap["title"], "白银之城每日")
        rows = [(row.title, row.state, row.detail) for row in snap["rows"]]
        self.assertEqual(rows[0], ("游戏启动", "done", ""))
        self.assertEqual(rows[1], ("大世界", "running", "等待进入大世界"))
        self.assertTrue(all(row.timeline for row in snap["rows"]))
        page.set_running(False)
