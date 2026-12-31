"""白银之城：主菜单「声望」入口识别（模板 + OCR 兜底）。"""

import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from garden_pilot.sp import engine_config

engine_config.prepare_paths()

from garden_pilot.sp.engine.daily_flow.modules import menu_rewards  # noqa: E402
from garden_pilot.sp.engine.daily_flow.modules.reward_types import MENU  # noqa: E402


def _box(name, x=10, y=10, width=30, height=30):
    return types.SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class ReputationPageTests(unittest.TestCase):
    def test_exit_rereads_current_row_without_authorizing_a_new_click(self):
        from garden_pilot.sp.engine.daily_flow.modules import reward_cycle as rc

        page, target = menu_rewards.page, menu_rewards.Target
        menu = page(MENU, (target("rep_entry", (960, 210)),), (44,))
        ready = page(menu_rewards.REPUTATION, (target("rep_claim", (1540, 990)),), ("ready", 44, 44, None))
        popup = menu_rewards.Snapshot(rc.OVERLAY, (target(rc.CLOSE, (960, 910)),))
        done = page(menu_rewards.REPUTATION, (target("rep_level", (1798, 698)),), ("done", 44, 44, 43))
        missing = page(menu_rewards.REPUTATION, payload=("done", 44, None, None))
        home = page(rc.HOME)
        for fresh, ok in [(missing, True), (ready, False), (popup, False),
                          (page(menu_rewards.REPUTATION, payload=("done", 45, None, None)), False),
                          (page(menu_rewards.REPUTATION, payload=("done", 44, 43, None)), False)]:
            with self.subTest(fresh=fresh):
                sent = []
                tail = [home, home] if ok else [menu_rewards.Snapshot()] * 10
                frames = iter([menu]*3 + [ready]*3 + [popup]*3 + [missing, done, fresh] + tail)
                def dispatch(plan, lease, *, target_ok, observe_fresh, **kwargs):
                    if not target_ok(*observe_fresh()):
                        raise RuntimeError(rc.PRESEND_REJECTED)
                    sent.append(plan.target_key)
                    return types.SimpleNamespace(token="token", dispatched=True)
                gateway = mock.Mock(dispatch=dispatch)
                gateway.journal.assert_clear = mock.Mock()
                lease = mock.Mock(assert_valid=mock.Mock())
                gateway.expired.return_value = gateway.journal.has_pending.return_value = False
                module = menu_rewards.ReputationModule(rc.Profile(execution_scope=rc.PC))
                result = module.execute(mock.Mock(), lease, gateway, mock.Mock(), lambda: next(frames))
                self.assertEqual(result.verified_actions, 1, result.note)
                self.assertEqual(result.returned_home, ok, result.note)
                self.assertEqual(sent, ["rep_entry", "rep_claim", rc.CLOSE] + ([rc.ESC] if ok else []))

    def test_reward_receipt_requires_overlay_and_two_consistent_done_states(self):
        from garden_pilot.sp.engine.daily_flow.modules import pc_cycle, reward_cycle
        from garden_pilot.sp.engine.daily_flow.modules.reward_types import FlowError, UnstableEvidence

        point = lambda key: menu_rewards.Target(key, (960, 210))
        menu = menu_rewards.page(MENU, (point("rep_entry"),), (44,))
        def rep(state, row, level=44):
            keys = (point("rep_claim"),) if state == "ready" else ((point("rep_level"),) if row else ())
            return menu_rewards.page(menu_rewards.REPUTATION, keys, (state, level, row, 43 if row else None))
        ready, done, missing = rep("ready", 44), rep("done", 44), rep("done", None)
        popup = menu_rewards.Snapshot(pc_cycle.OVERLAY, (point(pc_cycle.CLOSE),))
        home = menu_rewards.page(menu_rewards.HOME)
        for label, after, verified in [
            ("右栏间歇缺失", [popup, popup, missing, done, home, home], 1),
            ("右栏消失", [popup, popup, done, missing, home, home], 1),
            ("未见弹窗", [done, done, missing, missing], 0),
            ("弹窗闪现", [popup, done, done], 0),
            ("错误等级", [popup, popup, missing, rep("done", 43)], 0),
            ("当前等级变化", [popup, popup, missing, rep("done", None, 45)], 0),
            ("仍可领取", [popup, popup, done, ready, done], 0),
        ]:
            with self.subTest(label=label):
                stream = iter([ready, ready] + after)
                def stable(predicate, *, equal=None, **kw):
                    previous = None
                    for view in stream:
                        if not predicate(view):
                            previous = None
                            continue
                        if previous is not None and (equal(previous, view) if equal else previous == view):
                            return view
                        previous = view
                    raise UnstableEvidence()
                counts, gateway = reward_cycle.Counts(), mock.Mock()
                send = mock.Mock(return_value=types.SimpleNamespace(token="token", dispatched=True))
                task = mock.Mock()
                def run():
                    return pc_cycle.run_pc(menu_rewards.ReputationModule(), menu, task, gateway,
                                           counts, stable, send, mock.Mock())
                if verified:
                    self.assertTrue(run().returned_home)
                else:
                    with self.assertRaises(FlowError):
                        run()
                self.assertEqual((counts.actions, counts.verified), (1, verified))
                self.assertEqual(gateway.journal.confirm.call_count, 1 + verified)
                keys = [call.args[1] for call in send.call_args_list]
                phases = [call.args[0] for call in task._garden_phase.call_args_list]
                self.assertIn("声望领取与弹窗确认", phases)
                self.assertEqual("关闭弹窗与核验声望" in phases, pc_cycle.CLOSE in keys)
                self.assertEqual(keys.count("rep_claim"), 1)
                self.assertNotIn("rep_level", keys)

    def test_missing_row_after_reward_overlay_finishes_without_reclick(self):
        from garden_pilot.sp.engine.daily_flow.modules import pc_cycle, reward_cycle

        frame = np.full((1080, 1920, 3), 40, dtype=np.uint8)
        task = mock.Mock()
        words = {72: [_box("44")], 60: [_box("已领取", 120, 15, 78, 34)]}
        task.ocr.side_effect = lambda frame, **kw: words.get(frame.shape[0], [])
        hit = lambda name, *a: name == "rep_current"
        done = menu_rewards.read_reputation(frame, task, hit)
        self.assertEqual(done.payload, ("done", 44, None, None))
        self.assertEqual([t.key for t in done.targets], [menu_rewards.ESC])
        words[103] = [_box("44"), _box("43")]
        self.assertNotEqual(menu_rewards.read_reputation(frame, task, hit).page, menu_rewards.REPUTATION)
        del words[103]

        words[60] = [_box("领取", 140, 15, 40, 34)]
        frame[980:1000, 1464:1616] = 255
        self.assertIsNone(menu_rewards.read_reputation(frame, task, hit).target("rep_claim"))
        words[103] = [_box("44")]
        ready = menu_rewards.read_reputation(frame, task, hit)
        menu = menu_rewards.page(MENU, (menu_rewards.Target("rep_entry", (960, 210)),), (44,))
        popup = menu_rewards.Snapshot(pc_cycle.OVERLAY, (menu_rewards.Target(pc_cycle.CLOSE, (960, 910)),))
        home = menu_rewards.page(menu_rewards.HOME)

        for sequence, expected in [([ready, popup, done, home], 1), ([done, home], 0)]:
            frames = iter(sequence)
            def stable(predicate, **kw):
                view = next(frames)
                self.assertTrue(predicate(view), view)
                return view

            send = mock.Mock(return_value=types.SimpleNamespace(token="token", dispatched=True))
            counts = reward_cycle.Counts()
            result = pc_cycle.run_pc(menu_rewards.ReputationModule(), menu, task, mock.Mock(),
                                     counts, stable, send, mock.Mock())
            self.assertTrue(result.returned_home)
            self.assertEqual((counts.actions, counts.verified), (expected, expected))
            keys = [c.args[1] for c in send.call_args_list]
            self.assertEqual(keys.count("rep_claim"), expected)
            self.assertNotIn("rep_level", keys)

    def test_page_header_falls_back_to_ocr_when_template_misses(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        # 领取按钮两侧底色：亮 = 可领取
        frame[980:1000, 1464:1480] = 255
        frame[980:1000, 1600:1616] = 255

        def ocr(frame=None, **kwargs):
            height = frame.shape[0]
            if height == 70:  # 「当前声望等级」标题裁剪区 [125:195, 80:300]
                return [_box("当前声望等级", 10, 5, 150, 24)]
            if height == 72:  # 左上当前等级 [177:249, 103:206]
                return [_box("43", 10, 10, 50, 40)]
            if height == 103:  # 右侧选中等级 [552:655, 1734:1864]
                return [_box("43", 10, 10, 50, 40)]
            if height == 60:  # 领取按钮文字 [960:1020, 1380:1700]
                return [_box("领取", 140, 30, 40, 20)]
            return []

        task = mock.Mock()
        task.ocr.side_effect = ocr
        view = menu_rewards.read_reputation(frame, task, mock.Mock(return_value=None))
        self.assertEqual(view.page, menu_rewards.REPUTATION)
        self.assertEqual(view.target("rep_claim").point, (1540, 990))
        self.assertEqual(view.payload, ("ready", 43, 43, None))

    def test_reads_done_state_through_extra_noise_words(self):
        # 旧版只认唯一 OCR 框：实机画面多检出一个装饰字就整页认不出（reward_unknown）。
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frame[980:1000, 1464:1480] = 40  # 灰按钮 = 已领取
        frame[980:1000, 1600:1616] = 42

        def ocr(frame=None, **kwargs):
            height, width = frame.shape[0], frame.shape[1]
            if height == 70:
                return [_box("当前声望等级", 10, 5, 150, 24)]
            if height == 72:
                return [_box("43", 10, 10, 50, 40), _box("装饰字", 70, 10, 20, 20)]
            if (height, width) == (103, 130):
                return [_box("43", 10, 10, 50, 40)]
            if height == 60:
                return [_box("已领取", 120, 15, 78, 34), _box("·", 4, 4, 4, 4)]
            return []

        task = mock.Mock()
        task.ocr.side_effect = ocr
        view = menu_rewards.read_reputation(frame, task, mock.Mock(return_value=None))
        self.assertEqual(view.page, menu_rewards.REPUTATION)
        self.assertEqual(view.payload, ("done", 43, 43, None))
        self.assertIsNone(view.target("rep_claim"))
        task.info_set.assert_not_called()

    def test_unreadable_page_reports_stage_diagnostic(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task = mock.Mock()
        task.ocr.return_value = []
        view = menu_rewards.read_reputation(frame, task, mock.Mock(return_value=None))
        self.assertEqual(view.page, "reward_unknown")
        task.info_set.assert_called_once()
        self.assertEqual(task.info_set.call_args.args[0], "声望识别")
        task.ocr.assert_called_once()

    def test_partial_page_skips_selected_level_crops(self):
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        for level, expected in [([], 1), ([_box("43")], 2)]:
            task = mock.Mock()
            task.ocr.side_effect = lambda frame, **kw: level if frame.shape[0] == 72 else []
            view = menu_rewards.read_reputation(frame, task, mock.Mock(return_value=True))
            self.assertEqual(view.page, "reward_unknown")
            self.assertEqual(task.ocr.call_count, expected)


class ReputationEntryTests(unittest.TestCase):
    @staticmethod
    def frame():
        return np.zeros((1080, 1920, 3), dtype=np.uint8)

    def test_template_hit_enters_reputation(self):
        hit = mock.Mock(
            side_effect=lambda name, *args, **kwargs: (960, 280) if name == "rep_entry" else None
        )
        task = mock.Mock()
        task.ocr.return_value = [_box("43")]
        view = menu_rewards.read_menu(self.frame(), task, hit, "reputation", True)
        self.assertEqual(view.page, MENU)
        self.assertEqual(view.target("rep_entry").point, (960, 210))
        self.assertEqual(view.payload, (43,))

    def test_dynamic_menu_background_falls_back_to_ocr(self):
        def ocr(frame=None, **kwargs):
            if frame.shape[0] == 80:  # 「声望」标签裁剪区 [240:320, 880:1040]
                return [_box("声望", 30, 15, 80, 30)]
            return [_box("43", 20, 20, 40, 50)]

        task = mock.Mock()
        task.ocr.side_effect = ocr
        view = menu_rewards.read_menu(self.frame(), task, mock.Mock(return_value=None),
                                      "reputation", True)
        self.assertEqual(view.page, MENU)
        self.assertEqual(view.target("rep_entry").point, (960, 210))
        self.assertEqual(view.payload, (43,))

    def test_missing_entry_has_no_target(self):
        task = mock.Mock()
        task.ocr.return_value = [_box("43")]
        view = menu_rewards.read_menu(self.frame(), task, mock.Mock(return_value=None),
                                      "reputation", True)
        self.assertEqual(view.page, MENU)
        self.assertIsNone(view.target("rep_entry"))


if __name__ == "__main__":
    unittest.main()
