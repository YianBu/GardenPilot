"""测试页、事件取证、失败分类、离线回放与修复证据包的离线回归。"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from garden_pilot import evidence, failure_policy, replay, repair_agent, run_reports, test_center
from garden_pilot.child_session import RunLocation
from garden_pilot.test_spec import TestSpec


def _frame(value: int = 80, size=(640, 360)) -> np.ndarray:
    image = np.zeros((size[1], size[0], 3), np.uint8)
    image[:] = (value, min(255, value + 20), min(255, value + 40))
    return image


def _save_jpg(path: Path, frame: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buffer = cv2.imencode(".jpg", frame)
    assert ok
    path.write_bytes(buffer.tobytes())


class RegistryTests(unittest.TestCase):
    def test_test_specs_collected_from_modules(self):
        keys = [spec.key for spec in test_center.all_test_specs()]
        # 测试页只保留：蓝色星原一次性解锁往厄残影难度 + 白银之城历练入场核对。
        self.assertEqual(keys, ["ap_weekly_wange_unlock", "sp_training_preview"])
        for removed in (
            "ap_commission_preview",
            "ap_home_order_preview",
            "ap_claim_daily",
            "sp_coffee_preview",
            "sp_estate",
            "sp_mail",
            "sp_roam",
            "sp_detective",
            "nte_energy_probe",
        ):
            self.assertNotIn(removed, keys)
        groups = test_center.specs_by_game()
        self.assertEqual([group[0] for group in groups], ["ap", "sp"])
        resource = {spec.key: spec.resource for spec in test_center.all_test_specs()}
        self.assertIn("不消耗体力", resource["ap_weekly_wange_unlock"])
        self.assertIn("不消耗精力", resource["sp_training_preview"])

    def test_test_spec_is_lightweight_and_resolvable(self):
        spec = TestSpec(
            key="fake",
            game="sp",
            name="假测试",
            runner="garden_pilot.failure_policy:classify_failure",
        )
        from garden_pilot.test_spec import resolve_test_runner

        self.assertIs(resolve_test_runner(spec), failure_policy.classify_failure)
        with self.assertRaises(KeyError):
            test_center.get_test_spec("missing-key")


class FailurePolicyTests(unittest.TestCase):
    def test_blocked_steps_do_not_mask_failed_or_uncertain_actions(self):
        training = dict(name="历练", outcome="failed", error="快速移动后未确认历练入口或交互提示")
        estate = dict(name="城市地产", outcome="failed", error="点击前地产状态已变化，本次未点击。")
        mail = dict(name="邮件", outcome="blocked", error="未确认可继续的界面")
        pending = dict(name="奖励", outcome="uncertain", error="待核验")
        rows = [training, estate, dict(steps=[mail])]
        self.assertEqual(failure_policy.primary_failure(rows)["source"], "历练")
        self.assertEqual(failure_policy.primary_failure(rows[1:])["category"], "recognition")
        self.assertEqual(failure_policy.primary_failure([mail])["source"], "邮件")
        self.assertEqual(failure_policy.primary_failure([*rows, pending])["source"], "奖励")

    def test_categories(self):
        cases = {
            "用户停止": "cancelled",
            "结果不明，已保留待核记录": "uncertain",
            "入场前未确认精力与授权，未进入": "resource",
            "精力不足 30，未进入历练": "resource",
            "未找到白银之城窗口，请先启动游戏": "environment",
            "InputFocusError: 游戏窗口未处于前台": "environment",
            "白银之城-咖啡工坊未完成：检测到手动按键，停止活动输入（Space）": "manual",
            "启动器显示需要更新": "launch",
            "网络连接超时": "network",
            "等待操作超时": "timeout",
            "PageNotFoundError: Unknown page.": "recognition",
            "KeyError: 'x'": "code",
            "name 'REWARD_POPUP' is not defined": "code",
            "cannot import name 'hotel_turn_delta' from 'x'": "code",
            "完全看不懂的新错误": "unknown",
        }
        for message, expected in cases.items():
            decision = failure_policy.classify_failure(message)
            self.assertEqual(decision.category, expected, message)
            self.assertTrue(decision.next_step)
        self.assertEqual(
            failure_policy.classify_failure("随便", stopped=True).category, "cancelled"
        )
        # 识别/程序异常才建议交给修复 agent；资源不足与停止不交给它。
        self.assertTrue(failure_policy.classify_failure("KeyError: 'x'").needs_agent)
        self.assertFalse(failure_policy.classify_failure("已停止", stopped=True).needs_agent)
        self.assertFalse(failure_policy.classify_failure("体力不足").needs_agent)
        self.assertFalse(failure_policy.classify_failure("检测到手动按键，停止活动输入（Space）").needs_agent)

    def test_engine_step_rows(self):
        repeated = failure_policy.engine_step_rows("ap_daily", "每日", "ap", {
            "执行结果": {"success": ["委托每日"], "failed": ["委托每日"]},
            "结果 · 委托每日": "失败：未确认结算",
        })
        self.assertEqual([row["outcome"] for row in repeated], ["failed"])
        sp = failure_policy.engine_step_rows(
            "sp_daily",
            "白银之城每日",
            "sp",
            {
                "结果 · 历练": "已完成：停在入场前",
                "结果 · 邮件": "失败，未找到按钮",
                "结果 · 侦探行令": "已跳过：今日无可领",
            },
        )
        self.assertEqual([row["outcome"] for row in sp], ["success", "failed", "empty"])
        self.assertEqual(sp[0]["name"], "白银之城每日 · 历练")
        ap = failure_policy.engine_step_rows(
            "ap_daily",
            "蓝色星原每日",
            "ap",
            {
                "执行结果": {
                    "success": ["委托每日"],
                    "failed": ["邮件"],
                    "aborted": [],
                    "all": ["委托每日", "邮件"],
                }
            },
        )
        self.assertEqual([(row["name"], row["outcome"]) for row in ap], [
            ("蓝色星原每日 · 委托每日", "success"),
            ("蓝色星原每日 · 邮件", "failed"),
        ])

    def test_result_row_carries_classification(self):
        spec = test_center.get_test_spec("sp_training_preview")
        row = test_center.build_test_row(
            spec, "failed", "未找到白银之城窗口", datetime(2026, 12, 25, 12, 0, 0)
        )
        self.assertEqual(row["key"], "test:sp_training_preview")
        self.assertEqual(row["failure_class"], "environment")
        self.assertTrue(row["recovery"])
        self.assertEqual(row["outcome"], "failed")


class EvidenceTests(unittest.TestCase):
    def test_clip_ring_throttles_and_trims(self):
        ring = evidence.ClipRing(before=1.0, after=0.5, fps=4.0, size=(160, 90))
        pushed = [ring.push(_frame(i), now=i * 0.1) for i in range(30)]
        self.assertTrue(any(pushed))
        # 4 fps → 10 秒内最多约 4 帧/秒；且只保留 before+after+1 秒。
        frames = ring.snapshot()
        self.assertTrue(frames)
        self.assertLessEqual(len(frames), int((1.0 + 0.5 + 1.0) * 4) + 1)
        # 4 fps：最后一次推入在 2.7 秒；保留窗口内的最旧帧应已被裁掉。
        self.assertGreaterEqual(frames[-1][0], 2.7 - 1e-6)
        self.assertGreaterEqual(frames[0][0], 2.7 - (1.0 + 0.5 + 1.0) - 1e-6)
        decoded = cv2.imdecode(np.frombuffer(frames[-1][1], np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape, (90, 160, 3))
        self.assertEqual(ring.push(None, now=99.0), False)
        ring.clear()
        self.assertEqual(ring.frame_count, 0)

    def test_recorder_writes_clip_keyframes_and_index(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "evidence"
            value = [10]

            def source():
                value[0] = (value[0] + 7) % 200 + 20
                return _frame(value[0])

            recorder = evidence.EvidenceRecorder(
                root,
                label="测试：取证",
                game_key="sp",
                frame_source=source,
                before=0.5,
                after=0.25,
                fps=20.0,
                size=(320, 180),
            )
            recorder.start()
            time.sleep(0.45)
            self.assertTrue(recorder.note("错误", "示例失败", {"step": "历练"}))
            # 同名事件 1.5 秒内合并。
            self.assertFalse(recorder.note("错误", "示例失败", {"step": "历练"}))
            time.sleep(0.55)
            # 首次加载系统编码器可能较慢，此处需要核对完整视频。
            summary = recorder.stop(timeout=30)
            self.assertEqual(len(summary["events"]), 1)
            event = summary["events"][0]
            self.assertEqual(event["kind"], "错误")
            self.assertTrue(event["clip"].endswith("clip.mp4"))
            for role in ("before", "event", "after"):
                self.assertTrue((root / event["frames"][role]).is_file(), role)
            self.assertTrue((root / "e01" / "clip.mp4").is_file())
            index = json.loads((root / "evidence.json").read_text(encoding="utf-8"))
            self.assertEqual(index["events"][0]["context"], {"step": "历练"})
            self.assertEqual(index["schema"], 1)

    def test_recorder_respects_max_events(self):
        with tempfile.TemporaryDirectory() as td:
            recorder = evidence.EvidenceRecorder(
                Path(td) / "evidence",
                frame_source=None,
                before=0.5,
                after=0.0,
                fps=20.0,
                max_events=2,
            )
            recorder.start()
            self.assertTrue(recorder.note("错误", "一"))
            self.assertTrue(recorder.note("错误", "二"))
            self.assertFalse(recorder.note("错误", "三"))
            recorder.stop()
            self.assertEqual(len(recorder.events()), 2)
            # 无帧时不写短片，但仍保留事件记录。
            self.assertTrue(all(item["clip"] == "" for item in recorder.events()))

    def test_run_report_embeds_evidence_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "reports"
            root.mkdir()
            counter = [0]

            def source():
                counter[0] += 1
                return _frame((counter[0] * 11) % 200 + 20)

            with patch.object(run_reports, "REPORT_ROOT", root), patch.object(
                run_reports, "HISTORY_PATH", root / "history.json"
            ):
                recorder = run_reports.RunReportRecorder("测试：取证", [], ["sp"])
                recorder.start()
                ev = evidence.EvidenceRecorder(
                    recorder.folder / "evidence",
                    label="测试：取证",
                    game_key="sp",
                    frame_source=source,
                    before=0.4,
                    after=0.2,
                    fps=20.0,
                    size=(320, 180),
                )
                recorder.attach_evidence(ev)
                ev.start()
                time.sleep(0.35)
                recorder.add_issue("错误", "示例失败")
                time.sleep(0.45)
                report_path = recorder.finish("failed", "示例失败")
                html = Path(report_path).read_text(encoding="utf-8")
                self.assertIn("事件短片与关键帧", html)
                self.assertIn("evidence/e01/clip.mp4", html)
                self.assertIn("<video", html)
                history = json.loads((root / "history.json").read_text(encoding="utf-8"))
                entries = history.get("reports") if isinstance(history, dict) else history
                entry = entries[-1]
                self.assertEqual(entry["label"], "测试：取证")
                self.assertEqual(entry["evidence"][0]["kind"], "错误")
                self.assertEqual(entry["evidence"][0]["clip"], "e01/clip.mp4")


class ReplayTests(unittest.TestCase):
    def test_replay_report_and_golden(self):
        with tempfile.TemporaryDirectory() as td:
            report_dir = Path(td) / "report"
            _save_jpg(report_dir / "frames" / "frame_001.jpg", _frame(90))
            _save_jpg(report_dir / "frames" / "frame_002.jpg", _frame(150))
            report = replay.replay_report(report_dir)
            self.assertEqual(len(report["frames"]), 2)
            basic = report["frames"][0]["cases"]["basic"]
            self.assertEqual(basic["size"], [640, 360])
            self.assertFalse(basic["black"])
            golden = Path(td) / "golden.json"
            replay.write_golden(report, golden)
            ok, message = replay.compare_golden(report, golden)
            self.assertTrue(ok, message)
            _save_jpg(report_dir / "frames" / "frame_002.jpg", np.zeros((360, 640, 3), np.uint8))
            changed = replay.replay_report(report_dir)
            self.assertTrue(changed["frames"][1]["cases"]["basic"]["black"])
            ok, _message = replay.compare_golden(changed, golden)
            self.assertFalse(ok)

    def test_replay_cli_writes_json(self):
        with tempfile.TemporaryDirectory() as td:
            report_dir = Path(td) / "report"
            _save_jpg(report_dir / "frames" / "frame_001.jpg", _frame(90))
            out = Path(td) / "replay.json"
            status = replay.main([str(report_dir), "--json", str(out)])
            self.assertEqual(status, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(data["frames"]), 1)
            self.assertEqual(replay.main([str(report_dir), "--case", "nope"]), 2)


class RepairBundleTests(unittest.TestCase):
    def test_bundle_filters_nested_data_and_limits_sources_to_the_report(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(repair_agent, "REPORT_ROOT", root))
        report = root / "sample"
        (report / "evidence").mkdir(parents=True)
        (root / "other.jpg").write_bytes(b"unrelated")
        (root / "other.log").write_text("unrelated", encoding="utf-8")
        (root / "history.json").write_text(json.dumps([{
            "report_path": str(report / "report.html"), "log_path": str(root / "other.log")
        }]), encoding="utf-8")
        (report / "evidence/evidence.json").write_text(json.dumps({"events": [
            {"id": "e01", "frames": {"event": "../../other.jpg"}, "clip": "../other.mp4"},
            {"id": "../other", "frames": {}},
        ]}), encoding="utf-8")
        secret = "scx-123-" + "a" * 24
        (report / "report.json").write_text(json.dumps({
            "label": secret, "outcome": "failed", "results": [
                {"outcome": "failed", "name": "登录", "error": "超时", "action": secret},
                {"outcome": "failed", "steps": [
                    {"name": "领奖", "outcome": "uncertain", "error": "余额待核验",
                     "evidence": secret, "access_token": "private-value"}]},
            ],
        }), encoding="utf-8")
        bundle = repair_agent.collect_bundle(report)
        raw = (bundle / "bundle.json").read_text(encoding="utf-8")
        prompt = (bundle / "prompt.md").read_text(encoding="utf-8")
        for value in (secret, "private-value", "unrelated", "../other"):
            self.assertNotIn(value, raw + prompt)
        data = json.loads(raw)
        self.assertEqual(data["images"], [])
        self.assertEqual(data["failure"]["category"], "uncertain")
        self.assertEqual(data["failure"]["source"], "领奖")

    def test_log_tail_handles_utf8_cut_and_exact_line_boundary(self):
        from garden_pilot.diagnostic_text import read_log_tail
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "run.log"
        last = "完成\r\n".encode()
        path.write_bytes("中断\r\n".encode() + last)
        for extra in (0, 1, 4):
            self.assertEqual(read_log_tail(path, max_bytes=len(last) + extra), (["完成"], True))
        self.assertEqual(repair_agent._log_tail(path, 0), [])

    def test_bundle_redacts_secrets_and_classifies(self):
        with tempfile.TemporaryDirectory() as td:
            # repair_agent 的 _local_file 要求真实规范路径（拒绝短文件名/符号链接）。
            root = Path(td).resolve() / "reports"
            report_dir = root / "20261225-120000-abcdef-run"
            _save_jpg(report_dir / "frames" / "frame_001.jpg", _frame(80))
            (report_dir / "evidence" / "e01").mkdir(parents=True)
            (report_dir / "evidence" / "e01" / "frame_event.jpg").write_bytes(b"jpg")
            (report_dir / "evidence" / "evidence.json").write_text(
                json.dumps(
                    {
                        "events": [
                            {
                                "id": "e01",
                                "kind": "错误",
                                "message": "示例失败",
                                "at": "12:00:05",
                                "clip": "e01/clip.mp4",
                                "frames": {"event": "e01/frame_event.jpg"},
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (report_dir / "run.log").write_text(
                "12:00:00 KeyError: 'x' SCT12345678abcd 账号 123456789\n", encoding="utf-8"
            )
            (root / "history.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "20261225-120000-abcdef",
                            "label": "测试：示例",
                            "outcome": "failed",
                            "error": "KeyError: 'x' 联系 user@example.com",
                            "log_path": str(report_dir / "run.log"),
                            "report_path": str(report_dir / "report.html"),
                            "issues": [{"at": "12:00:00", "kind": "错误", "message": "示例失败"}],
                            "task_results": [
                                {
                                    "key": "test:sp_estate",
                                    "name": "城市地产 · 单项运行",
                                    "outcome": "failed",
                                    "evidence": "KeyError: 'x'",
                                    "error": "KeyError: 'x'",
                                    "safe": None,
                                }
                            ],
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with patch.object(repair_agent, "REPORT_ROOT", root):
                bundle_dir = repair_agent.collect_bundle(report_dir)
                bundle = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
                prompt = (bundle_dir / "prompt.md").read_text(encoding="utf-8")
            self.assertEqual(bundle["failure"]["category"], "code")
            self.assertIn("images/e01_event.jpg", bundle["images"])
            self.assertIn("evidence/e01/clip.mp4", bundle["clips"])
            self.assertNotIn("SCT12345678abcd", prompt)
            self.assertNotIn("user@example.com", prompt)
            self.assertNotIn("123456789", prompt)
            self.assertIn("[已脱敏]", prompt)
            self.assertIn("[failed] 城市地产 · 单项运行", prompt)


class TestCenterRunTests(unittest.TestCase):
    def test_run_test_spec_with_runner_and_stop(self):
        logs: list[str] = []

        def runner(spec, *, on_log, on_status, on_frame, stop_check, set_runner=None):
            on_log("hello")
            return {
                "ok": True,
                "stopped": False,
                "outcome": "success",
                "evidence": "完成了",
                "error": "",
                "info": {},
            }

        spec = TestSpec(key="fake", game="sp", name="假测试", runner=runner)
        outcome = test_center.run_test_spec(spec, on_log=logs.append)
        self.assertTrue(outcome["ok"])
        self.assertEqual(logs, ["hello"])
        stopped = test_center.run_test_spec(
            TestSpec(key="fake2", game="sp", name="假测试2", runner=runner),
            stop_check=lambda: True,
        )
        self.assertTrue(stopped["ok"])  # runner 自己的结果；TestRunWorker 会统一归一为 stopped

    def test_worker_emits_normalized_result(self):
        def runner(spec, *, on_log, on_status, on_frame, stop_check, set_runner=None):
            on_status("进行中")
            return {"ok": True, "stopped": False, "outcome": "success", "evidence": "核对通过", "info": {}}

        spec = TestSpec(key="fake", game="sp", name="假测试", runner=runner)
        # Keep this fake runner local regardless of the desktop user’s game settings.
        worker = test_center.TestRunWorker(spec, RunLocation(spec.game, remote=False))
        received: list[dict] = []
        statuses: list[str] = []
        worker.status.connect(statuses.append)
        worker.finished.connect(received.append)
        worker.run()
        self.assertEqual(statuses, ["运行中", "进行中"])
        self.assertEqual(len(received), 1)
        self.assertTrue(received[0]["ok"])
        row = received[0]["row"]
        self.assertEqual((row["key"], row["outcome"], row["evidence"]), ("test:fake", "success", "核对通过"))
        self.assertEqual(row["steps"], [])

    def test_engine_outcome_normalization(self):
        ok = test_center._engine_outcome(
            {"ok": True, "info": {"委托每日结算": "测试模式：停在开战前"}}
        )
        self.assertEqual((ok["ok"], ok["outcome"]), (True, "success"))
        self.assertIn("停在开战前", ok["evidence"])
        bad = test_center._engine_outcome(
            {"ok": False, "info": {"任务结果": "一键日常 · 未确认返回"}}
        )
        self.assertEqual(bad["outcome"], "failed")
        self.assertIn("未确认返回", bad["error"])
        stopped = test_center._engine_outcome({"ok": False, "stopped": True})
        self.assertEqual(stopped["outcome"], "stopped")


class VendorTestModeTests(unittest.TestCase):
    def test_ap_commission_preview_does_not_enter_battle(self):
        from garden_pilot.ap import engine_config

        engine_config.prepare_paths()
        from garden_pilot.ap.engine.tasks.onetime import commission_daily_task as commission

        class PreviewReplay(commission.CommissionDailyTask):
            commission_name = "银光闪闪"
            commission_type = "daily_material"

            def __init__(self):
                self.info = {}
                self.config = {commission.TEST_MODE_KEY: True}
                self.next_frame = lambda: np.zeros((1080, 1920, 3), np.uint8)
                self.ui_ensure = Mock(return_value=True)
                self._get_power = lambda: 129
                self._single_challenge_button = lambda frame: "btn"
                self.log_info = Mock()
                self.run_once = Mock(side_effect=AssertionError("不应进入战斗"))

        task = PreviewReplay()
        task.run()
        summary = task.info["委托每日结算"]
        self.assertEqual(task._garden_preview_receipt, "ap_commission_daily")
        self.assertIn("测试模式", summary)
        self.assertIn("体力 129/300", summary)
        self.assertIn("单次消耗 30", summary)
        self.assertIn("最高可领 3 倍", summary)
        self.assertIn("停在开战前（未消耗体力）", summary)
        task.run_once.assert_not_called()
        self.assertGreaterEqual(task.ui_ensure.call_count, 2)

    def test_ap_home_order_preview_is_retired(self):
        from garden_pilot.ap import engine_config

        self.assertNotIn("ap_home_order", engine_config.TASK_CLASSES)
        self.assertIn("ap_home_production", engine_config.TASK_CLASSES)
        with self.assertRaises(ModuleNotFoundError):
            __import__("garden_pilot.ap.engine.tasks.onetime.home_order_task")

    def test_order_board_preview_reads_rows_without_submitting(self):
        from garden_pilot.ap import engine_config

        engine_config.prepare_paths()
        from garden_pilot.ap.engine.home.orders.board import OrderBoard

        board = OrderBoard.__new__(OrderBoard)
        board.task = SimpleNamespace(ui_ensure=Mock(return_value=True))
        board.submission_started = False
        board._scroll_to_top = Mock()
        board._read_count = Mock(return_value=3)
        image = np.zeros((1080, 1920, 3), np.uint8)
        board._row = Mock(
            return_value=(
                image,
                [
                    SimpleNamespace(y=300, tier=1, ready=False),
                    SimpleNamespace(y=300, tier=2, ready=True),
                    SimpleNamespace(y=300, tier=1, ready=False),
                ],
            )
        )
        board._buttons = Mock(return_value=["材料不足", "提交订单", "材料不足"])
        board._submit = Mock(side_effect=AssertionError("只读扫描不能提交"))
        total, rows = board.preview()
        self.assertEqual(total, 3)
        self.assertEqual([row["button"] for row in rows], ["材料不足", "提交订单", "材料不足"])
        self.assertEqual([row["ready"] for row in rows], [False, True, False])
        board._buttons.assert_called_once_with(image, board._row.return_value[1])
        board._submit.assert_not_called()
        self.assertFalse(board.submission_started)

    def test_sp_training_weekly_preview_returns_without_battle(self):
        from garden_pilot.sp import engine_config

        engine_config.prepare_paths()
        from garden_pilot.sp.engine.daily_flow.contracts import ModuleStatus
        from garden_pilot.sp.engine.daily_flow.modules import daily_training, training_options, training_return, training_run

        dt = daily_training.DailyTraining("实战锻炼")
        task = SimpleNamespace(
            config={training_run.TARGET: "实战锻炼", training_run.ALLOW: True},
            info_set=Mock(),
            _daily_simple_confirmed=True,
            executor=SimpleNamespace(
                interaction=SimpleNamespace(
                    foreground_input=lambda: SimpleNamespace(
                        hwnd_window=SimpleNamespace(visible_monitors=[])
                    )
                )
            ),
        )
        gateway = SimpleNamespace(
            journal=SimpleNamespace(assert_clear=Mock()),
            expired=lambda: False,
        )
        lease = SimpleNamespace(assert_valid=Mock())
        preview = training_run.TrainingPreview("测试模式：实战锻炼 · 停在入场前（未消耗精力）")
        with patch.object(training_options, "selected", return_value="实战锻炼"), patch.object(
            training_run, "authorized", return_value=True
        ), patch.object(training_run, "run_training", side_effect=preview), patch.object(
            training_return, "back", return_value="world"
        ) as back:
            result = dt.run(task, lease, gateway)
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertTrue(result.returned_home)
        self.assertIn("停在入场前（未消耗精力）", result.note)
        task.info_set.assert_any_call("历练测试", str(preview))
        back.assert_called_once()
        self.assertEqual(dt.receipt.entered, False)
        self.assertEqual(dt.receipt.submitted, False)

    def test_sp_runtime_test_mode_config(self):
        from garden_pilot.sp.runtime import coffee_config, daily_unified_config
        from garden_pilot.sp.settings import TRAINING_DUNGEONS, SpSettings

        settings = SpSettings()
        settings.training_target = "日常筹备"
        settings.training_dungeons = {"日常筹备": "实战锻炼"}
        config = daily_unified_config(settings, "module:training", test_mode=True)
        self.assertTrue(config["测试模式（不消耗精力）"])
        self.assertEqual(config["日常筹备"], "实战锻炼")
        self.assertTrue(config["允许消耗精力领奖"])  # 仅用于通过入口核对，引擎在入场前停手
        self.assertIs(daily_unified_config(settings, "module:training")["测试模式（不消耗精力）"], False)
        coffee = coffee_config(settings, test_mode=True)
        self.assertEqual(coffee["领取次数"], 0)
        self.assertFalse(coffee["通关后进入下一关"])
        self.assertEqual(coffee_config(settings)["领取次数"], "自动（剩余行程≥单笔消耗）")


class ReportJsonTests(unittest.TestCase):
    def _record(self, root: Path):
        from garden_pilot import results as results_mod

        started = datetime(2026, 12, 25, 6, 0, 0)
        recorder = run_reports.RunReportRecorder("06:00 计划", [], ["sp"])
        recorder.start(capture=False)
        recorder.log("开始任务：白银之城每日")
        recorder.stage("日常启动")
        recorder.stage("日常启动")
        recorder.log("普通日志")
        recorder.log("错误：示例错误 x")
        step = results_mod.result(
            "sp_daily:step:0", "白银之城每日 · 历练", "failed", "入场前未确认精力",
            game="sp", started=started,
        )
        row = results_mod.result(
            "sp_daily", "白银之城每日", "failed", "未完成：历练",
            game="sp", started=started, failure_class="resource",
            recovery="资源不足，不要重复尝试", needs_agent=False, retryable=False,
            steps=[step], seconds=12,
        )
        recorder.results.append(row)
        record_path = recorder.finish("failed", "未完成：历练")
        return recorder, record_path

    def test_report_json_document_and_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "reports"
            root.mkdir()
            with patch.object(run_reports, "REPORT_ROOT", root), patch.object(
                run_reports, "HISTORY_PATH", root / "history.json"
            ):
                recorder, html_path = self._record(root)
                report_json = Path(html_path).parent / "report.json"
                self.assertTrue(report_json.is_file())
                doc = json.loads(report_json.read_text(encoding="utf-8"))
                self.assertEqual(doc["schema"], 2)
                self.assertEqual(doc["kind"], "run")
                self.assertEqual(doc["outcome"], "failed")
                self.assertEqual(doc["failure"]["category"], "resource")
                self.assertIn("不要重复尝试", doc["failure"]["recovery"])
                self.assertEqual(doc["metrics"]["step_rows"], 1)
                self.assertEqual(doc["metrics"]["issues"], 1)
                self.assertEqual(doc["artifacts"]["report_json"], "report.json")
                self.assertEqual(doc["results"][0]["seconds"], 12)
                self.assertEqual(doc["results"][0]["steps"][0]["outcome"], "failed")
                kinds = [item["kind"] for item in doc["timeline"]]
                self.assertIn("task_start", kinds)
                self.assertIn("stage", kinds)
                self.assertIn("issue", kinds)
                self.assertIn("result", kinds)
                self.assertIn("step", kinds)
                offsets = [item["offset_seconds"] for item in doc["timeline"]]
                self.assertEqual(offsets, sorted(offsets))
                # 相邻重复阶段只记一次。
                self.assertEqual(kinds.count("stage"), 1)
                html = Path(html_path).read_text(encoding="utf-8")
                self.assertIn("report.json", html)
                self.assertIn("阶段时间线", html)
                self.assertIn("失败分类", html)
                self.assertIn("白银之城每日 · 历练", html)
                history = json.loads((root / "history.json").read_text(encoding="utf-8"))
                entries = history.get("reports") if isinstance(history, dict) else history
                entry = entries[-1]
                self.assertEqual(entry["kind"], "run")
                self.assertEqual(entry["failure"]["category"], "resource")
                self.assertTrue(entry["report_json"].endswith("report.json"))
                self.assertGreater(entry["timeline_count"], 0)
                self.assertIsInstance(entry["duration_seconds"], int)

    def test_bundle_prefers_report_json(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "reports"
            root.mkdir()
            with patch.object(run_reports, "REPORT_ROOT", root), patch.object(
                run_reports, "HISTORY_PATH", root / "history.json"
            ):
                recorder, html_path = self._record(root)
            report_dir = Path(html_path).parent
            with patch.object(repair_agent, "REPORT_ROOT", root):
                bundle_dir = repair_agent.collect_bundle(report_dir)
                bundle = json.loads((bundle_dir / "bundle.json").read_text(encoding="utf-8"))
                prompt = (bundle_dir / "prompt.md").read_text(encoding="utf-8")
            self.assertEqual(bundle["kind"], "run")
            self.assertEqual(bundle["label"], "06:00 计划")
            self.assertEqual(bundle["failure"]["category"], "resource")
            self.assertTrue(bundle["timeline"])
            self.assertIn("阶段时间线", prompt)
            self.assertIn("白银之城每日", prompt)

    def test_result_seconds_and_notification_concise(self):
        from garden_pilot import notifications
        from garden_pilot.results import task_result

        row = task_result("sp_estate", "success", "已领取", seconds=7)
        self.assertEqual(row["seconds"], 7)
        title, desp = notifications.build_payload(
            {
                "label": "06:00 计划",
                "outcome": "failed",
                "task_results": [
                    {"name": "鸣潮每日", "outcome": "success", "game": "wuthering"},
                    {"name": "蓝色星原每日", "outcome": "failed", "game": "ap", "error": "委托每日未完成"},
                    {
                        "name": "蓝色星原每日 · 委托每日",
                        "outcome": "failed",
                        "game": "ap",
                        "key": "ap_daily:step:0",
                        "evidence": "委托目标已失效，请在每日任务页重新选择关卡",
                    },
                ],
                "issues": 2,
                "issue_items": [
                    {"at": "06:10:00", "kind": "警告", "message": "警告：一"},
                    {"at": "06:11:00", "kind": "警告", "message": "警告：二"},
                ],
            }
        )
        self.assertIn("运行失败", title)
        self.assertIn("蓝色星原每日 · 委托每日", title)
        self.assertIn("- 鸣潮：已完成", desp)
        self.assertIn("- 蓝色星原：蓝色星原每日 失败", desp)
        self.assertIn("- 蓝色星原每日 · 委托每日：委托目标已失效", desp)
        for unwanted in ("**任务**", "**开始**", "**用时**", "**问题**", "警告：一"):
            self.assertNotIn(unwanted, desp)


if __name__ == "__main__":
    unittest.main()
