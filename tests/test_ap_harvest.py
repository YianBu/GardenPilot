import unittest
from unittest import mock

from garden_pilot.ap import engine_config

engine_config.prepare_paths()

from garden_pilot.ap.engine.home import harvest  # noqa: E402

F = harvest.FeatureList
BUILDING, RANCH, KIBO, CLOSE = F.home_building_claim, F.home_ranch_claim, F.home_kibo_manage, F.home_claim_cross
REGION = (0.234, 0.352, 0.766, 0.685)
CANCEL_POS, CONFIRM_POS = (1920 * 0.345, 1080 * 0.612), (1920 * 0.655, 1080 * 0.612)


class Box:
    def __init__(self, name, x, y):
        self.name, self.center = name, lambda: (x, y)


class Frame:
    shape = (1080, 1920, 3)


def popup(confirms=(CONFIRM_POS,), omit=()):
    lines = (("上限已满", 960, 420), ("部分元素微粒存储上限已满，是否仍要领取?", 960, 520),
             ("只能领取未达到存储上限的元素微粒", 960, 580), ("取消", *CANCEL_POS))
    return [Box(*line) for line in lines if line[0] not in omit] + [Box("确认", x, y) for x, y in confirms]


def run(steps):
    state = {"now": steps[0][0], "feats": steps[0][1], "ocr": steps[0][2]}
    task = mock.Mock(safe_box=Box("safe", 0, 0))
    task.next_frame.return_value = Frame()
    task.ui_goto.return_value = True
    task.find_one.side_effect = lambda feature, frame=None: state["feats"].get(feature)
    task.ocr.side_effect = lambda *region, frame=None: state["ocr"]
    task.active_time.side_effect = lambda: state["now"]
    task.loop.side_effect = lambda duration: (
        (state.update(now=t, feats=f, ocr=o), Frame())[1] for t, f, o in steps[1:])
    task.state = state
    with mock.patch.object(harvest, "find_levelup_popup", return_value=None):
        harvest.claim_home(task)
    return task


K, B, R, C = Box("kibo", 20, 20), Box("building", 120, 120), Box("ranch", 220, 220), Box("close", 30, 30)
HOME, HOME2, HOME3 = {KIBO: K}, {KIBO: K, BUILDING: B}, {KIBO: K, BUILDING: B, RANCH: R}
START, CLAIM = (0.0, {}, []), (0.1, {KIBO: K, BUILDING: B}, [])
POPUP = popup(); PC = POPUP[-1]


class ClaimHomeTest(unittest.TestCase):
    def check(self, steps, expected_clicks, expected_ocr):
        task = run(steps)
        self.assertEqual([c.args[0] for c in task.click.call_args_list], expected_clicks)
        self.assertEqual([c.args for c in task.ocr.call_args_list], expected_ocr)
        return task

    def test_normal_stable_home(self):
        task = self.check([START, CLAIM, (0.6, {CLOSE: C}, []), (1.7, HOME, []), (2.8, HOME, [])], [B, C], [])
        self.assertEqual(task.ui_goto.call_args_list, [mock.call(harvest.page_home, interval=1.5)])
        self.assertEqual((task.state["now"], bool(task.sleep.call_args_list)), (2.8, True))

    def test_repeated_popup_frames_confirm_once(self):
        self.check([START, CLAIM, (0.2, {}, POPUP), (0.3, {}, POPUP), (0.4, {}, POPUP),
                    (0.5, {CLOSE: C}, []), (1.6, HOME, []), (2.7, HOME, [])], [B, PC, C], [REGION])

    def test_residual_popup_next_position(self):
        self.check([START, CLAIM, (0.2, {}, POPUP), (0.3, {}, POPUP), (0.8, {}, POPUP), (1.0, HOME3, []),
                    (6.1, HOME3, []), (6.2, {CLOSE: C}, []), (7.3, HOME, []), (8.4, HOME, [])],
                   [B, PC, R, C], [REGION])

    def test_popup_over_home_confirms_without_reclaim(self):
        self.check([START, (0.1, HOME2, []), (0.6, HOME2, POPUP), (0.7, HOME2, POPUP),
                    (0.8, {CLOSE: C}, []), (1.9, HOME, []), (3.0, HOME, [])], [B, PC, C], [REGION])

    def test_popup_without_pending_ignored(self):
        self.check([START, (0.1, HOME, []), (0.2, {}, POPUP), (0.3, {}, POPUP), (0.4, HOME, []),
                    (1.5, HOME, [])], [], [])

    def test_rejected_popups_throttled(self):
        other = [Box("是否继续?", 960, 520), Box("取消", *CANCEL_POS), Box("确认", *CONFIRM_POS)]
        cases = [other, popup(confirms=[CANCEL_POS]), popup(confirms=[(1920 * 0.85, 1080 * 0.612)]),
                 popup(confirms=[(1920 * 0.62, 1080 * 0.612), (1920 * 0.69, 1080 * 0.612)]),
                 popup(omit=("只能领取未达到存储上限的元素微粒",))]
        for boxes in cases:
            self.check([START, CLAIM] + [(round(0.2 + i * 0.1, 1), {}, boxes) for i in range(12)],
                       [B], [REGION] * 3)

    def test_rejected_with_consumption_text(self):
        for word in ("消耗", "购买", "付费", "兑换", "充值"):
            boxes = popup() + [Box(f"提示：本次将{word}道具", 960, 480)]
            self.check([START, CLAIM] + [(round(0.2 + i * 0.1, 1), {}, boxes) for i in range(12)],
                       [B], [REGION] * 3)

    def test_fullwidth_question_mark_and_comma_normalized(self):
        boxes = [Box("上限 已满", 960, 420),
                 Box("部分元素微粒存储上限已满,是否仍要领取？", 960, 520),
                 Box("只能领取未达到存储上限的元素微粒", 960, 580),
                 Box("取消", *CANCEL_POS), Box("确认", *CONFIRM_POS)]
        self.check([START, CLAIM, (0.2, {}, boxes), (0.3, {CLOSE: C}, []),
                    (1.4, HOME, []), (2.5, HOME, [])], [B, boxes[-1], C], [REGION])
