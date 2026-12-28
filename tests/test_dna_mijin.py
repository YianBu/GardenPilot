"""二重螺旋（DNA）· 迷津入口与周检回放。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from garden_pilot.dna import engine_main  # 加载子进程使用的共享运行时路径
from garden_pilot.dna.engine.menu_nav import ocr_label
from garden_pilot.dna.engine.mijin import AutoMijinTask
from gpcore import Box


def label(name, x, y):
    return Box(x - 20, y - 10, 40, 20, name=name)


def commission_page(obscured, training="历练", commission="委托"):
    # 两次超时原图的整屏 OCR。网络浮层覆盖了歧路足音页签；
    # 实际 OCR 会把快捷键并进「历练」（历练Q）或把相邻顶栏连读（日委托）。
    return [label(training, 115, 25), label(commission, 490, 25), label(obscured, 880, 25),
            label("夜航手册", 465, 140), label("委托密函", 710, 140),
            label("悬赏委托", 960, 140)]


class MijinNavigationTests(unittest.TestCase):
    def setUp(self):
        task = self.task = AutoMijinTask.__new__(AutoMijinTask)
        task._executor = SimpleNamespace(method=SimpleNamespace(width=1600, height=900))
        task.log_info = Mock()
        task.sleep = Mock()
        task.send_key = Mock()
        task.click_box_random = Mock()
        task.click_ui_coord = Mock()
        task.find_top_nav_tab = Mock(return_value=None)
        task.is_open_world = Mock(return_value=False)
        task.scan_main_menu = Mock(return_value=(False, None))

    def test_obscured_tab_clicks_below_network_overlay(self):
        for text in ("政路定音", "政路定管", ""):
            for training, commission in (("历练", "委托"), ("历练Q", "日委托"),
                                         ("历练Q", "委托")):
                with self.subTest(text=text, training=training, commission=commission):
                    self.task.screen_boxes = commission_page(
                        text, training=training, commission=commission)
                    self.task.click_ui_coord.reset_mock()
                    self.assertTrue(self.task.handle_entry_navigation())
                    self.task.click_ui_coord.assert_called_once_with(
                        (880, 36), name="mijin_nav", after_sleep=1.0)

    def test_commission_page_needs_matching_sub_tabs(self):
        for boxes in (
            [label("历练经验获取", 115, 25), label("委托", 490, 25),
             label("委托密函", 710, 140)],
            [label("历练Q", 115, 25), label("委托", 490, 25),
             label("夜航手册", 465, 140)],
        ):
            self.task.screen_boxes = boxes
            self.assertFalse(self.task._on_commission_page())
        self.assertEqual(ocr_label("历练Q"), "历练")
        self.assertEqual(ocr_label("历练经验获取"), "历练经验获取")

    def test_unrelated_page_cannot_trigger_fallback(self):
        for boxes in (commission_page("")[2:], commission_page("")[:4],
                      [label("今日行程", 285, 25), label("前往", 888, 590)],
                      [label("迷津", 200, 215), label("前往", 1510, 590)]):
            self.task.screen_boxes = boxes
            self.assertFalse(self.task.handle_entry_navigation())
        self.task.click_ui_coord.assert_not_called()
        self.task.click_box_random.assert_not_called()

    def test_visible_tab_still_works_on_other_pages(self):
        self.task.screen_boxes = [label("今日行程", 285, 25)]
        tab = label("歧路足音", 880, 25)
        self.task.find_top_nav_tab.return_value = tab
        self.assertTrue(self.task.handle_entry_navigation())
        self.task.click_box_random.assert_called_once_with(tab, after_sleep=1.0)

    def test_weekly_check_navigates_and_verifies_two_frames(self):
        task = self.task
        go = label("前往", 890, 590)
        card = [label("迷津", 720, 195), label("前往", 300, 590), go]
        main = [label("坠入深渊", 1458, 740), label("33414/36000", 230, 300)]
        pages = iter([commission_page("政路定管"), commission_page("政路定管"), card, main])
        task.update_screen_text = lambda: setattr(task, "screen_boxes", next(pages))
        task.ocr = Mock(return_value=main)
        task.next_frame = Mock()
        task.info_set = Mock()
        self.assertFalse(task.mijin_weekly_complete())
        task.send_key.assert_not_called()
        task.click_ui_coord.assert_called_once()
        task.click_box_random.assert_called_once()
        self.assertIs(task.click_box_random.call_args.args[0], go)
        self.assertEqual(task.next_frame.call_count, 2)
        task.info_set.assert_called_once_with("迷津周进度", "33414/36000")

    def test_world_level_does_not_mean_already_in_mission(self):
        task = self.task
        main = [label("坠入深渊", 1458, 740), label("36000/36000", 230, 300)]
        world = [label("Lv.80", 60, 875)]
        pages = iter([world, world, main])
        task.update_screen_text = lambda: setattr(task, "screen_boxes", next(pages))
        task.is_open_world.return_value = True
        task.press_esc_to_main_menu = Mock(return_value=True)
        task.ocr = Mock(return_value=main)
        task.next_frame = Mock()
        task.info_set = Mock()
        self.assertTrue(task.mijin_weekly_complete())
        task.press_esc_to_main_menu.assert_called_once()
