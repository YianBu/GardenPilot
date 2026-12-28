"""鸣潮 P1（F2 目标图鉴 / Boss 头像选择 / 标准融合）离线回归。"""
from pathlib import Path
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), *(str(ROOT / "garden_pilot" / n) for n in ("ww/engine", "runtime"))]
from gpcore.feature.Box import Box
from src.Labels import Labels
from src.task import boss_picker as picker
from src.task import guide_targets as guide
from src.task import standard_fusion


def _page(group, rows):
    """用图鉴模板拼出一页 F2 列表（不含游戏截图）。"""
    image = np.zeros((1080, 1920, 3), np.uint8)
    arrow = guide.template("boss_proceed")
    for number, y in rows.items():
        icon, title = guide.catalog(group)[number - 1]
        image[y - 54:y - 22, 888:1124] = title[:, :, None]
        image[y - 30:y + 30, 1790:1790 + arrow.shape[1]] = arrow
        if group == guide.TACET:
            for x, cy, offset in ((782, y - 29, 0), (819, y + 23, 40)):
                patch = icon[offset:offset + 56, offset:offset + 56, :3]
                image[cy - 24:cy + 24, x - 24:x + 24] = cv2.resize(patch, (48, 48))
    return image


class WwTargetCatalogTests(unittest.TestCase):
    def test_templates_match_labels(self):
        folder = ROOT / "garden_pilot" / "ww" / "engine" / "assets" / "templates"
        labels = [picker.Labels.boss_picker_field_01, picker.Labels.boss_picker_field_25,
                  picker.Labels.boss_picker_weekly_01, picker.Labels.boss_picker_weekly_12,
                  Labels.guide_discord, Labels.guide_nightmare, Labels.guide_tacet,
                  Labels.echo_fusion_discard, Labels.echo_fusion_minus]
        for label in labels:
            self.assertEqual(len(list(folder.glob(f"{label.value}_*.png"))), 1, label)

    def test_boss_catalog_and_selection(self):
        self.assertEqual(len(picker.catalog(picker.WEEKLY)), 12)
        self.assertEqual(len(picker.catalog(picker.FIELD)), 25)
        chosen = picker.selected({"Teleport to Boss": picker.FIELD, picker.IDS[picker.FIELD]: 1})
        self.assertEqual(chosen[0], picker.FIELD)
        self.assertEqual(chosen[2], "刻托")
        weekly = picker.selected({"Teleport to Boss": picker.WEEKLY, picker.IDS[picker.WEEKLY]: 4})
        self.assertEqual(weekly[2], "虚妄诞生之种")
        # 旧配置只写序数、没有新键时不启用头像目标，退回原有序号流程。
        self.assertIsNone(picker.selected({"Teleport to Boss": picker.FIELD, picker.KEYS[picker.FIELD]: 1}))
        self.assertIsNone(picker.profile({"Teleport to Boss": picker.FIELD, picker.KEYS[picker.FIELD]: 1}))
        with self.assertRaises(RuntimeError):
            picker.selected({"Teleport to Boss": picker.WEEKLY, picker.IDS[picker.WEEKLY]: 1000})

    def test_guide_rows_identify_titles_and_set_icons(self):
        for group, numbers in ((guide.NEST, (1, 3, 6)), (guide.NIGHT, (1, 3, 5)), (guide.TACET, (1, 8, 16, 22))):
            for number in numbers:
                with self.subTest(group=group, number=number):
                    frame = cv2.resize(_page(group, {number: 450}), (1280, 720))
                    self.assertEqual({number: 450}, guide.GuideRows(frame, group).rows)

    def test_tacet_number_matches_catalog_names(self):
        self.assertEqual(len(guide.NAMES[guide.TACET]), 22)
        self.assertEqual(guide.NAMES[guide.TACET][7], "加拉尔冠阶无音区")


class StandardFusionTests(unittest.TestCase):
    def test_state_requires_consistent_count_and_button(self):
        panel = [Box(1300, 860, 200, 44, name="材料（40/100）"), Box(1500, 930, 160, 40, name="融合次数:8"),
                 Box(1400, 1010, 200, 48, name="标准融合")]
        task = mock.Mock(ocr=mock.Mock(return_value=panel))
        qty, times, button = standard_fusion.state(task)
        self.assertEqual((qty, times), (40, 8))
        self.assertEqual(button.name, "标准融合")
        task.ocr.return_value = [Box(1300, 860, 200, 44, name="材料（40/100）"),
                                 Box(1500, 930, 160, 40, name="融合次数:7"),
                                 Box(1400, 1010, 200, 48, name="标准融合")]
        self.assertIsNone(standard_fusion.state(task))
        task.ocr.return_value = [Box(1300, 860, 200, 44, name="材料（0/100）"),
                                 Box(1500, 930, 160, 40, name="融合次数:0")]
        self.assertIsNone(standard_fusion.state(task))


if __name__ == "__main__":
    unittest.main()
