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

from sp_engine.daily_flow.modules import menu_rewards  # noqa: E402
from sp_engine.daily_flow.modules.reward_types import MENU  # noqa: E402


def _box(name, x=10, y=10, width=30, height=30):
    return types.SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class ReputationPageTests(unittest.TestCase):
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
