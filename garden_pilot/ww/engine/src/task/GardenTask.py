import time

from gpcore import Logger, run_task
from config import config
from garden_pilot.ww.garden_logic import (
    DEFAULT_INACTIVITY_TIMEOUT,
    DEFAULT_MAX_RUNTIME_SECONDS,
    GARDEN_BACK_PAGE_CLICKS,
    GARDEN_BLESSING_CLICKS,
    GARDEN_ENTER_CLICK,
    GARDEN_MILESTONE_REGION,
    GARDEN_PROGRESS_REGION,
    GARDEN_SETTLEMENT_REGION,
    GARDEN_WEEKLY_PAGE_CLICKS,
    POINTS_PAIR_PATTERN,
    PRIORITY_FEATURES,
    SKIPPED_FEATURES,
    choose_best_garden_match,
    is_garden_settlement_done,
    garden_progress_needs_milestone,
    garden_weekly_progress,
    POINTS_TOTAL,
)
from src.Labels import Labels
from src.task.BaseWWTask import BaseWWTask
from src.task.WWOneTimeTask import WWOneTimeTask

logger = Logger.get_logger(__name__)


class GardenTask(WWOneTimeTask, BaseWWTask):
    GARDEN_TARGET_POINTS = POINTS_PAIR_PATTERN

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "🎡 自动周常乐园"
        self.group_name = 'Daily Activities'
        self.description = "Detect and click garden actions until the task is stopped."
        self.garden_features = [
            label.value for label in Labels
            if label.value.startswith("garden_")
        ]
        self.garden_priority_features = list(PRIORITY_FEATURES)

    @staticmethod
    def garden_watchdog_error(elapsed: float, idle: float):
        """与宿主 GardenRunner 同一套上限，避免认不出画面时无限空转。"""
        if DEFAULT_MAX_RUNTIME_SECONDS > 0 and elapsed > DEFAULT_MAX_RUNTIME_SECONDS:
            return f"周常乐园运行超过 {DEFAULT_MAX_RUNTIME_SECONDS:.0f} 秒上限，已停止"
        if DEFAULT_INACTIVITY_TIMEOUT > 0 and idle > DEFAULT_INACTIVITY_TIMEOUT:
            return f"周常乐园超过 {DEFAULT_INACTIVITY_TIMEOUT:.0f} 秒没有进度，已停止"
        return None

    def run(self):
        WWOneTimeTask.run(self)
        self.ensure_main()
        self.open_garden_weekly_page()
        if self.is_weekly_garden_completed():
            self.log_info(self.tr('Garden task completed; limit reached'), notify=True)
            return
        self.click(*GARDEN_ENTER_CLICK, after_sleep=1)
        started = time.monotonic()
        last_progress = started
        while True:
            self.sleep(0.02)
            now = time.monotonic()
            message = self.garden_watchdog_error(now - started, now - last_progress)
            if message:
                # 保留当时的画面，便于之后确认卡在什么界面。
                self.log_warning(message, screenshot=True)
                raise RuntimeError(message)
            target = self.find_best_garden_feature()
            self.sleep(0.05)
            if target:
                last_progress = time.monotonic()
                self.info_set("current task", target.name)
                if target.name == 'garden_get_skip':
                    self.sleep(1)
                    self.log_info(self.tr('click garden_get_confirm'))
                    if gold := self.find_one('garden_get_gold', horizontal_variance=0.9):
                        self.click(gold, after_sleep=1)
                    elif purple := self.find_one('garden_get_purple', horizontal_variance=0.9):
                        self.click(purple, after_sleep=1)
                    else:
                        self.click(0.5, 0.2, after_sleep=1)
                    self.click(self.get_box_by_name('garden_get_confirm_gray'), after_sleep=1)
                    continue
                elif target.name == 'garden_not_interested':
                    not_interested = self.find_feature('garden_not_interested', vertical_variance=0.4)
                    if not_interested:
                        self.click(not_interested[-1], after_sleep=1)
                    self.click(self.get_box_by_name('garden_not_interested_confirm'), after_sleep=1)
                    continue
                elif target.name == 'garden_start_game':
                    # At Garden Entrance, choose blessing1
                    self._choose_first_blessing()
                self.log_info(self.tr('click {name} {confidence:.3f}').format(name=target.name, confidence=target.confidence))
                self.click(target, after_sleep=1)
            else:
                garden_restart = self.find_one('a_garden_restart')
                garden_back = self.find_one('a_garden_back')
                if garden_restart and garden_back:
                    last_progress = time.monotonic()
                    # 避免因点击太快，导致[挑战失败]页面中点击[返回主页]失败
                    self.sleep(2)
                    texts = self.ocr(*GARDEN_SETTLEMENT_REGION)
                    self.log_info(self.tr('Garden finished: {texts}').format(texts=texts))
                    if self.is_garden_done(texts):
                        self.click(garden_back, after_sleep=1)
                        if self.wait_feature('garden_start_game', settle_time=1, time_out=5):
                            self.back(after_sleep=1)
                        if not self.wait_book('gray_book_quest', time_out=30):
                            raise RuntimeError("未返回乐园进度页，周积分待核验")
                        self.click(*GARDEN_BACK_PAGE_CLICKS[0], after_sleep=2)
                        self.click(*GARDEN_BACK_PAGE_CLICKS[1], after_sleep=1)
                        break
                    else:
                        self.click(garden_restart, after_sleep=1)
                self.sleep(0.05)
        if not self.is_weekly_garden_completed():
            raise RuntimeError(f"本周乐园进度 {self.last_points}/6000，尚未完成")
        self.log_info(self.tr('Garden task completed; limit reached'), notify=True)

    def open_garden_weekly_page(self):
        self.openF2Book('gray_book_quest')
        self.sleep(1)
        self.click(*GARDEN_WEEKLY_PAGE_CLICKS[0], after_sleep=1)
        self.click(*GARDEN_WEEKLY_PAGE_CLICKS[1], after_sleep=3)
        self.click(*GARDEN_WEEKLY_PAGE_CLICKS[2], after_sleep=2)

    def is_weekly_garden_completed(self):
        # 需要连续两帧独立截图得出同一读数；同帧内按需读取左下进度与右下里程碑。
        previous = None
        frame = self.frame
        for attempt in range(3):
            if attempt:
                self.sleep(0.5)
                frame = self.next_frame()
            if frame is None:
                previous = None
                continue
            texts = self.ocr(*GARDEN_PROGRESS_REGION, frame=frame)
            self.log_info(self.tr('Garden current: {current}').format(current=texts))
            if garden_progress_needs_milestone(texts):
                milestone = self.ocr(*GARDEN_MILESTONE_REGION, frame=frame)
                progress = garden_weekly_progress(texts, milestone)
            else:
                progress = garden_weekly_progress(texts)
            if progress is not None and progress == previous:
                self.last_points = progress
                return progress == POINTS_TOTAL
            previous = progress
        raise RuntimeError("乐园周积分读数待核验，已停止开局")

    def is_garden_done(self, texts):
        return is_garden_settlement_done(texts)

    def find_best_garden_feature(self):
        matches = []
        for feature_name in self.garden_features:
            if feature_name in SKIPPED_FEATURES:
                continue
            if not self.feature_exists(feature_name):
                continue
            if feature_name == 'garden_not_interested':
                matches.extend(self.find_feature(feature_name, vertical_variance=0.4))
            else:
                matches.extend(self.find_feature(feature_name))
        return choose_best_garden_match(matches)

    def _choose_first_blessing(self):
        """At Garden Entrance, choose first blessing"""
        for x, y in GARDEN_BLESSING_CLICKS:
            self.click(x, y, after_sleep=2)


if __name__ == "__main__":
    run_task(config, task=GardenTask, debug=True)
