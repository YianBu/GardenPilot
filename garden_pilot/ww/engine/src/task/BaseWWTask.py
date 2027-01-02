import math
import re
import time
from datetime import datetime, timedelta
from typing import List

import numpy as np

from gpcore import BaseTask, Logger, find_boxes_by_name, og, find_color_rectangles, mask_white, Box
from gpcore import CannotFindException
from gpcore.core.events import communicate
from gpcore.task.exceptions import WaitFailedException
import cv2

from src.Labels import Labels
from src.game_launcher import wait_for_update_restart
from src.scene.WWScene import WWScene

logger = Logger.get_logger(__name__)
number_re = re.compile(r'(\d+)')
REWARD_TEXT = re.compile(r'(?:领取(?:奖励)?|領取(?:獎勵)?|Claim(?:\s+Rewards?)?)', re.I)
stamina_re = re.compile(r'(\d+)/(\d+)')
LOGIN_TEXTS = ["登录", re.compile('Log|点击连接|Click to Connect', re.IGNORECASE), '登入']
# OCR auto_simplify can turn 連線 and 連接 into 联线 and 联接.
CONNECT_TEXT = re.compile(r'點擊連線|點擊連接|点击连接|点击联[线接]|Click\s+to\s+Connect', re.IGNORECASE)
LOGIN_CLICK_SETTLE_TIME = 4  # seconds; keep below AutoLoginTask trigger_interval (5) so triggers don't overlap
LOGIN_TIMEOUT = 600
UPDATE_PROGRESS = re.compile(
    r'正在(?:下[载載]|校[验驗]|[验驗][证證]|解[压壓]|更新|编译着色器|編譯著色器)|'
    r'Downloading|Verifying (?:game files|resources)|Updating resources|Compiling shaders', re.IGNORECASE)
UPDATE_ERROR = re.compile(
    r'(?:下[载載]|更新|校[验驗]|[验驗][证證]|网络|網路).{0,12}(?:失[败敗]|错误|錯誤|异常|異常|超[时時])|'
    r'(?:download|update|verification|network|connection).{0,20}(?:failed|error|timed out)|'
    r'failed to (?:download|update|verify)', re.IGNORECASE)
UPDATE_RESTART = re.compile(r'游戏即将重启|遊戲即將重啟|game (?:will|is about to) restart', re.IGNORECASE)
UPDATE_CONFIRM = re.compile(r'^(确认|確認|确定|確定|Confirm|OK)$', re.IGNORECASE)
RECHALLENGE_TEXT = re.compile(r'^\s*(?:重新挑战|重新挑戰|再次挑战|再次挑戰|Rechallenge)\s*$', re.IGNORECASE)
CONTINUE_PROMPT_PATTERN = re.compile(
    r'点击(?:任意)?空白处(?:继续|关闭)|點擊(?:任意)?空白處(?:繼續|關閉)|'
    r'(?:click|tap)\s+(?:anywhere|(?:the\s+)?blank\s+(?:area|space))\s+to\s+(?:continue|close)|'
    r'(?:click|tap)\s+to\s+continue',
    re.IGNORECASE,
)
# 云游戏网页弹窗, 如 【云服务错误：1020】检测到您已长时间未进行操作，已和服务器断开连接。
# 1020 弹窗按钮是"退出游戏", 4012 只有"确定"; 两者都会回到云游戏首页。
CLOUD_DISCONNECT_TEXTS = re.compile(r'云服务错误|服务器断开|断开连接')
CLOUD_EXIT_GAME_TEXTS = re.compile(r'^(退出游戏|确定)$')
CLOUD_RELOGIN_TIMEOUT = 600
NOTIFICATION_RED = {'r': (150, 255), 'g': (0, 100), 'b': (0, 150)}
f_white_color = {
    'r': (235, 255),  # Red range
    'g': (235, 255),  # Green range
    'b': (235, 255)  # Blue range
}
processed_feature = False
WIDE_MODE_UI_SCALE = 0.75
# 编队界面的判据。team_close 是可交互按钮, 鼠标悬停时会放大变形, 匹配分数掉到 0.62;
# team_start_challenge 在同一帧不随悬停变化, 且下一步本来就要点它。
TEAM_SCREEN_FEATURES = ('team_start_challenge', 'team_close')
BOOK_SCROLL_X = 0.973
BOOK_SCROLL_BOTTOM = 0.8806
BOOK_VISIBLE_ROWS = 4
FIELD_BOSS_COUNT = 25


def _dim_reward_key(frame, key):
    """子会话画面白点被压低时，按同帧白点核对 F 键底色和深色笔画。"""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or key.confidence < .90:
        return False
    crop = frame[key.y:key.y + key.height, key.x:key.x + key.width, :3]
    if not crop.size:
        return False
    white = np.percentile(frame[::8, ::8, :3].min(axis=2), 99.9)
    if not 110 <= white <= 180:
        return False
    low, high = crop.min(axis=2), crop.max(axis=2)
    return (((low >= white * .90) & (high - low <= 12)).mean() >= .5
            and (high < white * .60).mean() >= .05)


def _login_window(task):
    manager = task.executor.device_manager
    device = manager.get_preferred_device()
    if device and device['device'] == 'windows' and manager.hwnd_window:
        return manager.hwnd_window.capture_target_signature[0]


def _resume_login(task, old_hwnd):
    task._update_hwnd = None
    if not wait_for_update_restart(task, old_hwnd):
        _login_timeout(task, True)
    task._update_seen = True


def _login_timeout(task, login_screen_visible):
    # 嵌套的 DailyTask 与外层定时任务共用执行器, 由外层报告失败并先保存截图再退出。
    active_task = task.executor.current_task
    if active_task is not None and active_task.exit_after_task:
        task.executor.submit(communicate.quit.emit, name='quit after login timeout')
    if login_screen_visible:
        raise CannotFindException(task.tr('Timed out on the game login screen.'))


class BaseWWTask(BaseTask):
    map_zoomed = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.monthly_card_config = self.get_global_config('Monthly Card Config')
        self.char_config = self.get_global_config('Character Config')
        self.key_config = self.get_global_config('Game Hotkey')  # 游戏热键配置
        self.next_monthly_card_start = 0
        self.login_screen_visible = False
        self.scene: WWScene | None = None

    @property
    def logged_in(self):
        return og.my_app.logged_in

    @logged_in.setter
    def logged_in(self, value):
        og.my_app.logged_in = value

    def is_open_world_auto_combat(self):
        from src.task.AutoCombatTask import AutoCombatTask
        from src.task.TacetTask import TacetTask
        from src.task.DailyTask import DailyTask
        if isinstance(self, AutoCombatTask):
            if not self.in_realm():
                return True
        elif isinstance(self, (TacetTask, DailyTask)):
            return True
        return False

    def zoom_map(self, esc=True):
        if not self.map_zoomed:
            self.log_info(self.tr('zoom map to max'))
            self.map_zoomed = True
            self.send_key('m', after_sleep=1)
            self.click_relative(0.94, 0.33, after_sleep=0.5)
            if esc:
                self.send_key('esc', after_sleep=1)

    def validate(self, key, value):
        message = self.validate_config(key, value)
        if message:
            return False, message
        else:
            return True, None

    def absorb_echo_text(self, ignore_config=False):
        if self.game_lang == 'zh_CN' or self.game_lang == 'en_US' or self.game_lang == 'zh_TW':
            return re.compile(r'(吸收|Absorb)')
        else:
            return None

    @property
    def absorb_echo_feature(self):
        return self.get_feature_by_lang('absorb')

    def get_feature_by_lang(self, feature):
        lang_feature = feature + '_' + self.game_lang
        if self.feature_exists(lang_feature):
            return lang_feature
        else:
            return None

    def set_check_monthly_card(self, next_day=False):
        if self.monthly_card_config.get('Check Monthly Card'):
            now = datetime.now()
            hour = self.monthly_card_config.get('Monthly Card Time')
            # Calculate the next 4 o'clock in the morning
            next_four_am = now.replace(hour=hour, minute=0, second=0, microsecond=0)
            if now >= next_four_am or next_day:
                next_four_am += timedelta(days=1)
            next_monthly_card_start_date_time = next_four_am - timedelta(seconds=30)
            # Subtract 1 minute from the next 4 o'clock in the morning
            self.next_monthly_card_start = next_monthly_card_start_date_time.timestamp()
            logger.info('set next monthly card start time to {}'.format(next_monthly_card_start_date_time))
        else:
            self.next_monthly_card_start = 0

    @property
    def f_search_box(self):
        f_search_box = self.get_box_by_name('pick_up_f_hcenter_vcenter')
        f_search_box = f_search_box.copy(x_offset=-f_search_box.width * 0.3,
                                         width_offset=f_search_box.width * 0.65,
                                         height_offset=f_search_box.height * 6.5,
                                         y_offset=-f_search_box.height * 5,
                                         name='search_dialog')
        return f_search_box

    def find_f_with_claim_text(self):
        if not self.find_f_with_text():
            return None
        anchor = None
        scrolled = False

        def ready():
            nonlocal anchor, scrolled
            f = self.find_f_with_text()
            if not f:
                anchor = None
                return None
            dim = self.calculate_color_percentage(f_white_color, f) < 0.5
            if dim and not _dim_reward_key(self.frame, f):
                anchor = None
                return None
            # 下方的领取选项只能用于切换，必须在新画面确认它已经对齐 F 键。
            region = f.copy(x_offset=f.width * 4.6, width_offset=f.width * 10,
                            y_offset=-f.height, height_offset=f.height * 4.5, name='reward_prompt')
            hits = self.ocr(box=region)
            x, y = f.center()
            row = [hit for hit in hits if abs(hit.center()[1] - y) <= f.height * .75]
            if dim and (len(row) != 1 or row[0].name.strip() not in ("领取奖励", "領取獎勵", "Claim Rewards")):
                anchor = None
                return None
            if len(row) != 1 or not REWARD_TEXT.fullmatch(row[0].name.strip()):
                anchor = None
                if not scrolled and any(hit.center()[1] > y + f.height and
                                        REWARD_TEXT.fullmatch(hit.name.strip()) for hit in hits):
                    self.scroll_relative(0.5, 0.5, 1)
                    scrolled = True
                return None
            if anchor and (anchor[0] != row[0].name or abs(anchor[1] - x) > f.width * .25
                           or abs(anchor[2] - y) > f.height * .25):
                anchor = None
                return None
            anchor = row[0].name, x, y
            return f

        return self.wait_until(ready, time_out=2, settle_time=.18)

    def find_f_with_text(self, target_text=None):
        f = self.find_one(Labels.pick_up_f_hcenter_vcenter, box=self.f_search_box, threshold=0.8)
        if not f:
            return None
        if not target_text:
            return f

        start = time.time()
        percent = 0.0
        while time.time() - start < 1:
            percent = self.calculate_color_percentage(f_white_color, f)
            if percent > 0.5:
                break
            self.next_frame()
            self.log_debug(f'f white color percent: {percent} wait')
        if percent < 0.5:
            return None

        if target_text:
            search_text_box = f.copy(x_offset=f.width * 5.2, width_offset=f.width * 6, height_offset=4.5 * f.height,
                                     y_offset=-0.8 * f.height, name='search_text_box')
            text = self.ocr(box=search_text_box, match=target_text)
            logger.debug(f'found f with text {text}, target_text {target_text}')
            if text:
                if text[0].y > search_text_box.y + f.height * 1:
                    logger.debug(f'found f with text {text} below, target_text {target_text}')
                    self.scroll_relative(0.5, 0.5, 1)
                return f
        else:
            return f

    def has_target(self):
        return False

    def walk_to_yolo_echo(self, time_out=8, update_function=None, echo_threshold=0.5):
        last_direction = None
        start = time.time()
        no_echo_start = 0
        while time.time() - start < time_out:
            self.next_frame()
            if self.pick_f():
                self.log_debug('pick echo success')
                self._stop_last_direction(last_direction)
                return True
            if self.in_combat():
                self.log_debug('pick echo has_target return fail')
                self._stop_last_direction(last_direction)
                return False
            echos = self.find_echos(threshold=echo_threshold)
            if not echos:
                if no_echo_start == 0:
                    no_echo_start = time.time()
                elif time.time() - no_echo_start > 3:
                    self.log_debug(f'walk front to_echo, no echos found, break')
                    break
                next_direction = 'w'
            else:
                no_echo_start = 0
                echo = echos[0]
                center_distance = echo.center()[0] - self.width_of_screen(0.5)
                threshold = 0.05 if not last_direction else 0.15
                if abs(center_distance) < self.height_of_screen(threshold):
                    if echo.y + echo.height > self.height_of_screen(0.65):
                        next_direction = 's'
                    else:
                        next_direction = 'w'
                elif center_distance > 0:
                    next_direction = 'd'
                else:
                    next_direction = 'a'
            last_direction = self._walk_direction(last_direction, next_direction)
            if update_function is not None:
                update_function()
        self._stop_last_direction(last_direction)

    def _walk_direction(self, last_direction, next_direction):
        if next_direction != last_direction:
            self._stop_last_direction(last_direction)
            if next_direction:
                self.send_key_down(next_direction)
        return next_direction

    def _stop_last_direction(self, last_direction):
        if last_direction:
            self.send_key_up(last_direction)
            self.sleep(0.01)
        return None

    def walk_to_box(self, find_function, time_out=30, end_condition=None, y_offset=0.05, x_threshold=0.07,
                    use_hook=False):
        deadline = time.monotonic() + time_out
        while (remaining := deadline - time.monotonic()) > 0:
            if ended := self.do_walk_to_box(find_function, time_out=remaining,
                                            end_condition=end_condition, y_offset=y_offset,
                                            x_threshold=x_threshold, use_hook=use_hook):
                return ended

    def do_walk_to_box(self, find_function, time_out=30, end_condition=None, y_offset=0.05, x_threshold=0.07,
                       use_hook=False):
        deadline = time.monotonic() + time_out
        if find_function:
            self.wait_until(lambda: (not end_condition or end_condition()) or find_function(), raise_if_not_found=True,
                            time_out=time_out)
        last_direction = None
        ended = False
        running = False
        last_target = None
        centered = False
        try:
            while time.monotonic() < deadline:
                if self.next_frame() is None or time.monotonic() >= deadline:
                    break
                if end_condition:
                    ended = end_condition()
                    if ended:
                        logger.info(f'do_walk_to_box ended {ended}')
                        break
                treasure_icon = find_function()
                if isinstance(treasure_icon, list):
                    if len(treasure_icon) > 0:
                        treasure_icon = treasure_icon[0]
                    else:
                        treasure_icon = None
                if treasure_icon:
                    last_target = treasure_icon
                if last_target is None:
                    next_direction = self.opposite_direction(last_direction)
                    self.log_info(self.tr('find_function not found, change to opposite direction'))
                else:
                    x, y = last_target.center()
                    y = max(0, y - self.height_of_screen(y_offset))
                    x_abs = abs(x - self.width_of_screen(0.5))
                    threshold = 0.04 if not last_direction else x_threshold
                    centered = centered or x_abs <= self.width_of_screen(threshold)
                    if not centered:
                        if x > self.width_of_screen(0.5):
                            next_direction = 'd'
                        else:
                            next_direction = 'a'
                    else:
                        if last_direction == 's':
                            center = 0.45
                        elif last_direction == 'w':
                            center = 0.6
                        else:
                            center = 0.5
                        if y > self.height_of_screen(center):
                            next_direction = 's'
                        else:
                            next_direction = 'w'
                if next_direction != last_direction:
                    if last_direction:
                        self.send_key_up(last_direction)
                        self.sleep(0.001)
                    last_direction = next_direction
                    if next_direction:
                        self.send_key_down(next_direction)
                if running:
                    if not self.find_one('on_the_wall', threshold=0.7):
                        self.log_info(self.tr('not on the wall, stop running'))
                        self.mouse_up(key='right')
                        running = False
                else:
                    if next_direction == 'w' and self.find_one('on_the_wall', threshold=0.7):
                        self.log_info(self.tr('on the wall, start running'))
                        running = True
                        self.mouse_down(key='right')
                        self.sleep(0.1)
                if use_hook and next_direction == 'w':
                    if self.find_one('tool_teleport', 0.75):
                        self.send_key(self.key_config['Tool Key'])
                        self.sleep(3)
                        continue
        finally:
            try:
                if last_direction:
                    self.send_key_up(last_direction)
            finally:
                if running:
                    self.mouse_up(key='right')
        if not end_condition:
            return last_direction is not None
        else:
            return ended

    def opposite_direction(self, direction):
        if direction == 'w':
            return 's'
        elif direction == 's':
            return 'w'
        elif direction == 'a':
            return 'd'
        elif direction == 'd':
            return 'a'
        else:
            return 'w'

    def get_direction(self, location_x, location_y, screen_width, screen_height, centered, current_direction):
        """
        Determines the direction ('w', 'a', 's', 'd') closest to the screen center.
        Args:
            location_x: The x-coordinate of the point.
            location_y: The y-coordinate of the point.
            screen_width: The width of the screen.
            screen_height: The height of the screen.
        Returns:
            A string "w", "a", "s", or "d".
        """
        if screen_width <= 0 or screen_height <= 0:
            # Handle invalid dimensions, default based on horizontal position
            return "a" if location_x < screen_width / 2 else "d"
        center_x = screen_width / 2
        center_y = screen_height / 2
        # Calculate vector from point towards the center
        delta_x = center_x - location_x
        delta_y = center_y - location_y
        # Determine dominant direction based on vector magnitude
        direction = None
        if (abs(delta_x) > abs(delta_y) or (not current_direction and abs(delta_x) > 0.05 * screen_height)
                or abs(delta_x) > 0.15 * screen_height):
            # More horizontal movement needed
            return "a" if delta_x > 0 else "d"

            # More vertical movement needed (or equal)
        return "w" if delta_y > 0 else "s"

    def find_treasure_icon(self):
        box = self.box_of_screen(0.03, 0.1, 0.97, 0.81, hcenter=True, vcenter=True)
        # Downscaling blurs the thin icon when it starts on odd pixels (0.79 instead of 0.99 at 1440p),
        # and a still scene never changes that. Check at full size before reporting it missing.
        return (self.find_one('treasure_icon', box=box, threshold=0.8, target_height=720)
                or self.find_one('treasure_icon', box=box, threshold=0.8))

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=False, down_time=0.01, after_sleep=0,
              key="left"):
        if x == -1 and y == -1:
            x = self.width_of_screen(0.5)
            y = self.height_of_screen(0.5)
            move = False
            down_time = 0.01
        else:
            down_time = 0.2
        return super().click(x, y, move_back, name, interval, move=move, down_time=down_time, after_sleep=after_sleep,
                             key=key)

    def check_for_monthly_card(self):
        if not getattr(self, 'in_sleep_check', False) and self.should_check_monthly_card():
            start = time.time()
            logger.info(f'check_for_monthly_card start check')
            if self.in_combat():
                logger.info(f'check_for_monthly_card in combat return')
                return time.time() - start
            if self.in_team_and_world():
                logger.info(f'check_for_monthly_card in team send sleep until monthly card popup')
                monthly_card = self.wait_until(self.handle_monthly_card, time_out=120, raise_if_not_found=False)
                logger.info(f'wait monthly card end {monthly_card}')
                cost = time.time() - start
                return cost
        return 0

    def in_realm(self):
        return bool(not getattr(self, 'treat_as_not_in_realm', False)
                    and self.find_one('illusive_realm_exit', threshold=0.7, frame_processor=convert_bw)
                    and self.in_team()[0]
                    and not self.find_one('world_earth_icon', threshold=0.55, frame_processor=convert_bw))

    def in_world(self):
        return bool(self.find_one('world_earth_icon', threshold=0.55, frame_processor=convert_bw)
                    and self.in_team()[0]
                    and not self.find_one('illusive_realm_exit', threshold=0.7, frame_processor=convert_bw))

    def in_illusive_realm(self):
        return self.find_one('new_realm_4') and self.in_realm() and self.find_one('illusive_realm_menu', threshold=0.6)

    def walk_until_f(self, direction='w', time_out=1, raise_if_not_found=True, backward_time=0, target_text=None,
                     check_combat=False, running=False):
        logger.info(f'walk_until_f direction {direction} target_text: {target_text}')
        if not self.find_f_with_text(target_text=target_text):
            # 视角朝前
            self.middle_click(after_sleep=0.2)
            if backward_time > 0:
                if self.send_key_and_wait_f('s', raise_if_not_found, backward_time, target_text=target_text,
                                            running=running, check_combat=check_combat):
                    logger.info('walk backward found f')
                    return True
            if self.send_key_and_wait_f(direction, raise_if_not_found, time_out, target_text=target_text,
                                        running=running, check_combat=check_combat):
                logger.info('walk forward found f')
                return True
            return False
        else:
            return True

    def get_stamina(self):
        boxes = self.wait_ocr(0.49, 0.0, 0.92, 0.10, raise_if_not_found=False,
                              match=[number_re, stamina_re])
        if not boxes:
            self.screenshot('stamina_error')
            return -1, -1, -1
        current = 0
        back_up = 0
        for box in boxes:
            if match := stamina_re.search(box.name):
                current = int(match.group(1))
            elif match := number_re.search(box.name):
                back_up = int(match.group(1))
        self.info_set('current_stamina', current)
        self.info_set('back_up_stamina', back_up)
        return current, back_up, current + back_up

    def use_stamina(self, once=60, must_use=0):
        self.sleep(1)
        current, back_up, total = self.get_stamina()
        if current >= once * 2:
            used = once * 2
            use_double = True
            logger.info(f"当前体力大于等于双倍, {current} >= {once * 2}")
        elif must_use > once and total >= once * 2:
            used = once * 2
            use_double = True
            logger.info(f"当前加备用大于日常剩余所需, 使用双倍, {must_use} >= {once} and {total} >= {once * 2}")
        else:
            used = once
            use_double = False
            logger.info(f"使用单倍体力")
        if use_double:
            btn = self.click_dialog_right_button()
        else:
            btn = self.click_dialog_left_button()
        if self.wait_feature('gem_add_stamina', horizontal_variance=0.4, vertical_variance=0.05,
                             time_out=1, settle_time=0.3):  # 看是否需要使用备用体力
            self.click_relative(0.70, 0.71, hcenter=True, after_sleep=1)  # 点击确认
            self.click_relative(0.70, 0.71, hcenter=True, after_sleep=1)
            self.back(after_sleep=1)
            self.click(btn, after_sleep=1)

        current -= used
        must_use -= used
        total -= used
        if total < once:
            logger.info(f"current stamina: {current} not enough to continue")
            can_continue = False
        elif must_use <= 0 and current < once:
            can_continue = False
            logger.info(f"current stamina: {current} must_use completed, no need to use back_up")
        else:
            can_continue = True
        return can_continue, used

    def send_key_and_wait_f(self, direction, raise_if_not_found, time_out, running=False, target_text=None,
                            check_combat=False):
        if time_out <= 0:
            return
        self.send_key_down(direction)
        if running:
            self.sleep(0.1)
            self.mouse_down(key='right')
        f_found = self.wait_until(
            lambda: self.find_f_with_text(target_text=target_text) or (check_combat and self.in_combat()),
            time_out=time_out,
            raise_if_not_found=False)
        self.send_key_up(direction)
        if running:
            self.sleep(0.1)
            self.mouse_up(key='right')
        if not f_found:
            if raise_if_not_found:
                raise CannotFindException(self.tr('cant find the f to enter'))
            else:
                logger.warning(f"can't find the f to enter")
                return False
        return f_found

    def run_until(self, condiction, direction, time_out, raise_if_not_found=False, running=False, target=False,
                  post_walk=0):
        if time_out <= 0:
            return
        self.send_key_down(direction)
        if running:
            self.sleep(0.1)
            logger.debug(f'run_until condiction {condiction} direction {direction}')
            self.mouse_down(key='right')
        start = time.time()
        result = None
        while time.time() - start < time_out:
            if result := condiction():
                break
            if target:
                self.middle_click(interval=0.5)
            self.sleep(0.02)
        if result and post_walk:
            self.sleep(post_walk)
        self.send_key_up(direction)
        if running:
            self.sleep(0.1)
            self.mouse_up(key='right')

        if raise_if_not_found and not result:
            raise Exception(self.tr('wait condition failed while walking'))
        return result

    def is_moving(self):
        return False

    def handle_claim_button(self):
        while self.wait_until(self.has_claim, raise_if_not_found=False, time_out=1.5):
            self.sleep(0.5)
            self.send_key('esc')
            self.sleep(0.5)
            logger.info(f"handle_claim_button found a claim reward")
            return True

    def wait_rechallenge_button(self, region, time_out):
        """结算页只允许唯一且停稳的重新挑战按钮，排除过渡动画中的漂移。"""
        anchor = None

        def ready():
            nonlocal anchor
            hits = self.ocr(*region, match=RECHALLENGE_TEXT)
            if not hits or len(hits) != 1:
                anchor = None
                return None
            button = hits[0]
            x, y = button.center()
            if (not anchor or anchor[0] != button.name or abs(anchor[1] - x) > self.width * .005
                    or abs(anchor[2] - y) > self.height * .005):
                anchor = button.name, x, y
                return None
            return button

        button = self.wait_until(ready, time_out=time_out, settle_time=.25, raise_if_not_found=False)
        if not button:
            raise RuntimeError("未确认重新挑战按钮，停止刷取")
        return button

    def has_claim_stamina(self):
        return not self.in_team()[0] and self.find_one('claim_stamina_sign')

    def has_claim(self):
        return not self.in_team()[0] and self.find_one('claim_cancel_button_hcenter_vcenter', horizontal_variance=0.05,
                                                       vertical_variance=0.1, threshold=0.8)

    def test_absorb(self):
        # self.set_image('tests/images/absorb.png')
        image = cv2.imread('tests/images/absorb.png')
        result = self.executor.ocr_lib(image, use_det=True, use_cls=False, use_rec=True)
        self.logger.info(f'ocr_result {result}')

    def find_echos(self, threshold=0.3):
        """
        Main function to load ONNX model, perform inference, draw bounding boxes, and display the output image.

        Args:
            onnx_model (str): Path to the ONNX model.
            input_image (ndarray): Path to the input image.

        Returns:
            list: List of dictionaries containing detection information such as class_id, class_name, confidence, etc.
        """
        # Load the ONNX model
        ret = og.my_app.yolo_detect(self.frame, threshold=threshold, label=0)

        for box in ret:
            box.y += box.height * 1 / 3
            box.height = 1
        self.draw_boxes("echo", ret)
        return ret

    def yolo_find_all(self, threshold=0.3):
        """
        Main function to load ONNX model, perform inference, draw bounding boxes, and display the output image.

        Args:
            onnx_model (str): Path to the ONNX model.
            input_image (ndarray): Path to the input image.

        Returns:
            list: List of dictionaries containing detection information such as class_id, class_name, confidence, etc.
        """
        # Load the ONNX model
        boxes = og.my_app.yolo_detect(self.frame, threshold=threshold, label=-1)
        ret = sorted(boxes, key=lambda detection: detection.confidence, reverse=True)
        return ret

    def pick_echo(self):
        if self.find_f_with_text(target_text=self.absorb_echo_text()):
            self.send_key('f')
            if not self.handle_claim_button():
                self.log_debug('found a echo picked')
                return True

    def pick_f(self, handle_claim=True):
        if self.find_one('pick_up_f_hcenter_vcenter', box=self.f_search_box, threshold=0.8):
            self.send_key('f', after_sleep=1)
            if not handle_claim:
                return True
            if not self.handle_claim_button():
                self.log_debug('found a echo picked')
                return True

    def is_pick_f(self):
        f = self.find_one('pick_up_f_hcenter_vcenter', box=self.f_search_box,
                          threshold=0.8)
        if not f:
            return False
        dialog_search = f.copy(x_offset=f.width * 3, width_offset=f.width * 1.8, height_offset=f.height * 2,
                               y_offset=-f.height,
                               name='search_dialog')
        dialog_3_dots = self.find_feature('dialog_3_dots', box=dialog_search,
                                          threshold=0.6)
        return bool(dialog_3_dots)

    def walk_to_treasure(self, send_f=True, raise_if_not_found=True):
        self.log_info(self.tr('start walk_to_treasure'))
        # 先松开移动键再做 OCR，避免识别期间跑出交互范围。按 F 仍由调用者负责。
        deadline = time.monotonic() + 60
        resume_until = 0

        def nearby():
            return time.monotonic() >= resume_until and self.find_f_with_text()

        while (remaining := deadline - time.monotonic()) > 0:
            if not self.walk_to_box(self.find_treasure_icon, time_out=min(30, remaining), end_condition=nearby):
                continue
            if self.find_f_with_claim_text():
                return True
            if self.game_lang == 'unknown_lang' and self.wait_until(
                    self.find_f_with_text, time_out=2, settle_time=.3):
                return True
            # 路过其他交互点时，仅在有宝箱指引时继续短距离寻路。
            if self.find_treasure_icon():
                resume_until = time.monotonic() + .4
        if raise_if_not_found:
            raise WaitFailedException("接近宝箱超时，未能连续确认 F 键与同排领取奖励提示")
        return False

    def yolo_find_echo(self, use_color=False, turn=True, update_function=None, time_out=8, threshold=0.5):
        max_echo_count = 0
        if self.pick_echo():
            self.sleep(0.5)
            return True, True
        front_box = self.box_of_screen(0.35, 0.35, 0.65, 0.53, hcenter=True)
        color_threshold = 0.02
        for i in range(4):
            if turn:
                self.center_camera()
            echos = self.find_echos(threshold=threshold)
            max_echo_count = max(max_echo_count, len(echos))
            self.log_debug(f'max_echo_count {max_echo_count}')
            if echos:
                self.log_info(self.tr('yolo found echo {echos}').format(echos=echos))
                # return self.walk_to_box(self.find_echos, time_out=15, end_condition=self.pick_echo), max_echo_count > 1
                return self.walk_to_yolo_echo(update_function=update_function, time_out=time_out), max_echo_count > 1
            if use_color:
                color_percent = self.calculate_color_percentage(echo_color, front_box)
                self.log_debug(f'pick_echo color_percent:{color_percent}')
                if color_percent > color_threshold:
                    # if self.debug:
                    #     self.screenshot('echo_color_picked')
                    self.log_debug(f'found color_percent {color_percent} > {color_threshold}, walk now')
                    # return self.walk_to_box(self.find_echos, time_out=15, end_condition=self.pick_echo), max_echo_count > 1
                    return self.walk_to_yolo_echo(update_function=update_function), max_echo_count > 1
            if not turn and i == 0:
                return False, max_echo_count > 1
            self.send_key('a', down_time=0.05)
            self.sleep(0.5)

        self.center_camera()
        return False, max_echo_count > 1

    def center_camera(self):
        self.click(0.5, 0.5, down_time=0.2, key='middle')
        self.sleep(1)

    def turn_direction(self, direction):
        if direction != 'w':
            self.send_key(direction, down_time=0.05, after_sleep=0.5)
        self.center_camera()

    def walk_find_echo(self, backward_time=1, time_out=3):
        if self.walk_until_f(time_out=time_out, backward_time=backward_time, target_text=self.absorb_echo_text(),
                             raise_if_not_found=False, check_combat=True):  # find and pick echo
            logger.debug(f'farm echo found echo move forward walk_until_f to find echo')
            return self.pick_f()

    def incr_drop(self, dropped):
        if dropped:
            self.info['Echo Count'] = self.info.get('Echo Count', 0) + 1
            self.info['Echo per Hour'] = round(
                self.info.get('Echo Count', 0) / max(time.time() - self.start_time, 1) * 3600)

    def should_check_monthly_card(self):
        if self.next_monthly_card_start > 0:
            if 0 < time.time() - self.next_monthly_card_start < 120:
                return True
        return False

    def sleep(self, timeout):
        return super().sleep(timeout - self.check_for_monthly_card())

    def wait_in_team_and_world(self, time_out=10, raise_if_not_found=True, esc=False):
        success = self.wait_until(self.in_team_and_world, time_out=time_out, raise_if_not_found=raise_if_not_found,
                                  post_action=lambda: self.back(after_sleep=2) if esc else None)
        if success:
            self.sleep(0.5)
        return success

    def esc_world_confirm(self, send_esc=True):
        if send_esc:
            self.send_key('esc', after_sleep=1)
        self.click_dialog_right_button()
        self.wait_in_team_and_world(time_out=120)

    def click_dialog_right_button(self, *, after_sleep=2):
        confirm = self.find_one([
            Labels.confirm_btn_hcenter_vcenter,
            Labels.confirm_btn_highlight_hcenter_vcenter,
        ])
        if not confirm:
            raise CannotFindException(self.tr("can't find dialog right button"))
        self.click(confirm, after_sleep=after_sleep)
        return confirm

    def esc_cancel(self, send_esc=True):
        if send_esc:
            self.send_key('esc', after_sleep=1)
        self.click_dialog_left_button()
        self.wait_in_team_and_world(time_out=120)

    def click_dialog_left_button(self, *, after_sleep=2) -> Box:
        cancel = self.find_one([
            Labels.cancel_button_hcenter_vcenter,
            Labels.cancel_button_highlight_hcenter_vcenter,
        ])
        if not cancel:
            raise CannotFindException(self.tr("can't find dialog left button"))
        self.click(cancel, after_sleep=after_sleep)
        return cancel

    def ensure_main(self, esc=True, time_out=30):
        self.info_set('current task', f'wait main esc={esc}')
        self.login_screen_visible = False
        self._update_hwnd = None
        self._remote_config_retries = 0
        if not self.logged_in:
            time_out = LOGIN_TIMEOUT
        # 遇到更新画面就结束本轮等待并重新计时, 更新结束后登录仍有完整时限。
        while True:
            self._update_seen = False
            if not self.wait_until(lambda: self.is_main(esc=esc) or self._update_seen,
                                   time_out=time_out, raise_if_not_found=False):
                if not self.logged_in:
                    _login_timeout(self, self.login_screen_visible)
                raise Exception(self.tr('Please start in game world and in team!'))
            if not self._update_seen:
                break
        self.sleep(0.5)
        self.info_set('current task', f'in main esc={esc}')

    def is_main(self, esc=True):
        # 更新也可能不做确认弹窗直接关闭客户端。
        old_hwnd = getattr(self, '_update_hwnd', None)
        if old_hwnd and not self.logged_in and _login_window(self) != old_hwnd:
            _resume_login(self, old_hwnd)
            return False
        if self.in_team_and_world():
            self.logged_in = True
            if self.in_realm():
                self.esc_world_confirm()
            return True
        if self.wait_login() or self.login_screen_visible:
            return False
        if self.handle_monthly_card():
            return False
        if self.handle_cloud_disconnect():
            return self.in_team_and_world()
        if esc:
            self.log_debug('main esc')
            self.back(after_sleep=2)
            return False

    def find_cloud_disconnect(self):
        """云游戏断线弹窗: 返回 '退出游戏' 按钮, 否则 None。"""
        if not self.is_browser():
            return None
        texts = self.ocr(box=self.box_of_screen(0.2, 0.25, 0.8, 0.75, hcenter=True, vcenter=True),
                         name='cloud_disconnect', log=self.debug)
        if not self.find_boxes(texts, match=CLOUD_DISCONNECT_TEXTS):
            return None
        return self.find_boxes(texts, match=CLOUD_EXIT_GAME_TEXTS) or None

    def handle_cloud_disconnect(self):
        """云游戏断线(如长时间无操作的 1020/4012 错误)后退出到云游戏首页, 再点进入游戏重新登录。"""
        exit_game = self.find_cloud_disconnect()
        if not exit_game:
            return False
        self.log_info(self.tr('Cloud game disconnected, re-entering the game'), notify=True)
        self.click(exit_game[0], after_sleep=3)
        self.logged_in = False
        # wait_login 在云游戏首页点击"进入游戏", 进游戏后处理登录/月卡, 回到大世界后返回 True
        self.wait_until(self.wait_login, time_out=CLOUD_RELOGIN_TIMEOUT, raise_if_not_found=True,
                        settle_time=1)
        return True

    def _retry_remote_config(self, texts):
        message = ''.join(''.join(box.name.split()) for box in texts)
        if '获取远程配置失败' not in message:
            return False
        self.login_screen_visible = True
        retries = getattr(self, '_remote_config_retries', 0)
        buttons = [box for box in texts if box.name.strip() == '重试'
                   and .52 < box.center()[0] / self.width < .82
                   and .50 < box.center()[1] / self.height < .78]
        if retries >= 2 or len(buttons) != 1:
            self.screenshot('remote_config_failed')
            raise CannotFindException('获取远程配置失败，请检查网络连接后重启鸣潮客户端')
        self._remote_config_retries = retries + 1
        self.log_info(f'获取远程配置失败，重试连接（{retries + 1}/2）')
        self.click(buttons[0], after_sleep=5)
        return True

    def wait_login(self):
        self.login_screen_visible = False
        if not self.logged_in:
            if not getattr(self, '_login_front_done', False):
                self.ensure_in_front()
                self._login_front_done = True
            if not getattr(self, '_login_wait_started', None):
                self._login_wait_started = time.time()
            elif (
                time.time() - self._login_wait_started > 30
                and not getattr(self, '_login_stuck_dumped', False)
            ):
                self.screenshot('login_stuck')
                self._login_stuck_dumped = True
            if self.in_team_and_world():
                self.logged_in = True
                return True
            self.handle_monthly_card()
            if login_close := self.find_one('login_close', horizontal_variance=0.15, vertical_variance=0.1):
                self.click(login_close, after_sleep=1)
                self.log_info(self.tr('Close the notice!'))
                return False
            texts = self.ocr(log=self.debug)
            if self._retry_remote_config(texts):
                return False
            if close := self.find_boxes(texts, match=re.compile(r'^(关闭|取消|知道了)$')):
                self.click(close[0], after_sleep=1)
                self.log_info(self.tr('关闭登录弹窗'))
                return False

            if self.find_boxes(texts, match=UPDATE_RESTART):
                self.login_screen_visible = True
                confirm = self.find_boxes(texts, match=UPDATE_CONFIRM)
                if not confirm:
                    return False
                self.log_info(self.tr('Game update completed; the game will restart'))
                old_hwnd = _login_window(self)
                if self.click(confirm) and old_hwnd:
                    _resume_login(self, old_hwnd)
                return False
            # 错误弹窗下方可能仍显示下载进度条。
            if self.find_boxes(texts, match=UPDATE_ERROR):
                self.login_screen_visible = True
                self.sleep(3)
                return False
            if progress := self.find_boxes(texts, match=UPDATE_PROGRESS):
                self.login_screen_visible = True
                now = time.monotonic()
                if now >= getattr(self, '_next_update_log', 0):
                    logger.info(f'Waiting for game update: {progress[0].name}')
                    self._next_update_log = now + 60
                self._update_seen = True
                self._update_hwnd = _login_window(self)
                self.sleep(3)
                return False

            login_box = self.box_of_screen(0.3, 0.3, 0.7, 0.7, hcenter=True, vcenter=True)
            if login := self.find_boxes(texts,
                                        boundary=login_box,
                                        match=LOGIN_TEXTS):
                self.login_screen_visible = True
                if not self.find_boxes(texts, boundary=login_box, match="+86"):
                    # the game may be auto logging in with saved credentials, wait and
                    # confirm the login button is still there before clicking (#1356)
                    self.sleep(LOGIN_CLICK_SETTLE_TIME)
                    texts = self.ocr(log=self.debug)
                    login = self.find_boxes(texts, boundary=login_box,
                                            match=LOGIN_TEXTS)
                    self.login_screen_visible = bool(login)
                    if login and not self.find_boxes(texts, boundary=login_box,
                                                     match="+86"):
                        self.click(login, after_sleep=1)
                        self.log_info(self.tr('Click the Login button!'))
                return False
            if agree := self.find_boxes(texts, boundary=login_box, match="同意"):
                self.log_debug(f'found agree {agree}')
                if self.find_boxes(texts, boundary=login_box, match=re.compile("隐私")):
                    self.click(agree, after_sleep=1)
                    self.log_info(self.tr('Click the Agree button!'))
                return False

            if start := self.find_boxes(texts, boundary='bottom_right', match=["开始游戏", re.compile("进入游戏")]):
                if not self.find_boxes(texts, boundary='bottom_right', match=LOGIN_TEXTS):
                    self.click(start)
                    self.log_info(self.tr('Click Start Game! {start}').format(start=start))
                    return False
            if switch_login := self.find_one(Labels.switch_account, vertical_variance=0.1, threshold=0.7):
                if boxes := self.find_boxes(texts, boundary=self.box_of_screen(0.37, 0.63, 0.63, 0.99, hcenter=True,
                                                                               vcenter=True)):
                    if not getattr(self, '_login_screen_dumped', False):
                        self.screenshot('login_screen')
                        self._login_screen_dumped = True
                    if self.find_boxes(boxes, match=re.compile(r'小月卡|月卡|Lunite', re.IGNORECASE)):
                        if not getattr(self, '_login_monthly_card_dumped', False):
                            self.screenshot('login_monthly_card_popup')
                            self._login_monthly_card_dumped = True
                        self.log_info(self.tr('检测到月卡弹窗，按 Esc 关闭'))
                        self.send_key('esc', after_sleep=1)
                        return False
                    self._login_click_count = getattr(self, '_login_click_count', 0) + 1
                    if self._login_click_count % 2 == 0:
                        self.log_info(self.tr('登录点击未生效，按 Esc 关闭弹窗'))
                        self.send_key('esc', after_sleep=1)
                        return False
                    self.login_screen_visible = bool(self.find_boxes(boxes, match=CONNECT_TEXT))
                    # The side template may also match a HUD icon. Never click unrelated lower text.
                    if not self.login_screen_visible:
                        return False
                    self.log_info(self.tr('wait_login {switch_login} {boxes}').format(switch_login=switch_login, boxes=boxes))
                    self.click_relative(0.503, 0.926, hcenter=True, vcenter=True, after_sleep=3)
                    return False
                self.log_info(self.tr('登录界面未找到登录按钮，按 Esc 关闭弹窗'))
                self.send_key('esc', after_sleep=1)
                return False

    def in_team_and_world(self):
        return self.in_team()[
            0]  # and self.find_one(f'gray_book_button', threshold=0.7, canny_lower=50, canny_higher=150)

    def get_angle_between(self, my_angle, angle):
        if my_angle > angle:
            to_turn = angle - my_angle
        else:
            to_turn = -(my_angle - angle)
        if to_turn > 180:
            to_turn -= 360
        elif to_turn < -180:
            to_turn += 360
        return to_turn

    def get_my_angle(self):
        return self.rotate_arrow_and_find()[0]

    def rotate_arrow_and_find(self):
        arrow_template = self.get_feature_by_name('arrow')
        original_mat = arrow_template.mat
        max_conf = 0
        max_angle = 0
        max_target = None
        max_mat = None
        (h, w) = arrow_template.mat.shape[:2]
        # self.log_debug(f'turn_east h:{h} w:{w}')
        center = (w // 2, h // 2)
        target_box = self.get_box_by_name('arrow')
        # if self.debug:
        #     self.screenshot('arrow_original', original_ mat)
        for angle in range(0, 360):
            # Rotate the template image
            rotation_matrix = cv2.getRotationMatrix2D(center, -angle, 1.0)
            template = cv2.warpAffine(original_mat, rotation_matrix, (w, h))
            # mask = np.where(np.all(template == [0, 0, 0], axis=2), 0, 255).astype(np.uint8)

            target = self.find_one(box=target_box,
                                   template=template, threshold=0.01)
            # if self.debug and angle % 90 == 0:
            #     self.screenshot(f'arrow_rotated_{angle}', arrow_template.mat)
            if target and target.confidence > max_conf:
                max_conf = target.confidence
                max_angle = angle
                max_target = target
                # max_mat = template
        # arrow_template.mat = original_mat
        # arrow_template.mask = None
        # if self.debug and max_mat is not None:
        #     self.screenshot('max_mat',frame=max_mat)
        # self.log_debug(f'turn_east max_conf: {max_conf} {max_angle}')
        return max_angle, max_target

    def get_mini_map_turn_angle(self, feature, threshold=0.72, x_offset=0, y_offset=0):
        box = self.get_box_by_name('box_minimap')
        target = self.find_one(feature, box=box, threshold=threshold)
        if not target:
            self.log_info(self.tr('Can not find {feature} on minimap').format(feature=feature))
            return None
        else:
            self.log_debug(f'found {box} on minimap')
        target.x += target.width * x_offset
        target.y += target.height * y_offset
        direction_angle = calculate_angle_clockwise(box, target)
        my_angle = self.get_my_angle()
        to_turn = self.get_angle_between(my_angle, direction_angle)
        self.log_info(self.tr('angle: {my_angle}, to_turn: {to_turn}').format(my_angle=my_angle, to_turn=to_turn))
        return to_turn

    def _stop_movement(self, current_direction):
        """Releases keys and mouse to stop character movement."""
        if current_direction is not None:
            self.mouse_up(key='right')
            self.send_key_up(current_direction)

    def _navigate_based_on_angle(self, angle, current_direction, current_adjust):
        """
        Core navigation logic to adjust movement based on a target angle.
        This contains the shared logic from the original functions.

        Returns a tuple: (new_direction, new_adjust, should_continue)
        - new_direction: The updated movement direction ('w', 'a', 's', 'd').
        - new_adjust: The updated adjustment state.
        - should_continue: A boolean indicating if the calling loop should `continue`.
        """
        # 1. Handle minor adjustments if already moving forward
        if current_direction == 'w':
            if 10 <= angle <= 80:
                minor_adjust = 'd'
            elif -80 <= angle <= -10:
                minor_adjust = 'a'
            else:
                minor_adjust = None

            if minor_adjust:
                self.send_key_down(minor_adjust)
                self.sleep(0.1)
                self.middle_click(down_time=0.1)
                self.send_key_up(minor_adjust)
                self.sleep(0.01)
                # Tell the caller to continue to the next loop iteration
                return current_direction, current_adjust, True

        # 2. Clean up any previous adjustments
        if current_adjust:
            self.send_key_up(current_adjust)
            current_adjust = None

        # 3. Determine the major new direction based on the angle
        if -45 <= angle <= 45:
            new_direction = 'w'
        elif 45 < angle <= 135:
            new_direction = 'd'
        elif -135 < angle <= -45:
            new_direction = 'a'
        else:
            new_direction = 's'

        # 4. Change direction if needed
        if current_direction != new_direction:
            self.log_info(self.tr('changed direction {angle} {current_direction} -> {new_direction}').format(angle=angle, current_direction=current_direction, new_direction=new_direction))
            if current_direction:
                self.mouse_up(key='right')
                self.send_key_up(current_direction)
                self.wait_until(self.in_combat, time_out=0.2)
            self.turn_direction(new_direction)
            self.send_key_down('w')
            self.wait_until(self.in_combat, time_out=0.2)
            self.mouse_down(key='right')
            current_direction = 'w'  # After turning, we always move forward
            self.wait_until(self.in_combat, time_out=1)

        return current_direction, current_adjust, False

    def in_team(self):
        c1 = self.find_one('char_1_text',
                           threshold=0.8)
        c2 = self.find_one('char_2_text',
                           threshold=0.8)
        c3 = self.find_one('char_3_text',
                           threshold=0.8)
        arr = [c1, c2, c3]
        # logger.debug(f'in_team check {arr}')
        current = -1
        exist_count = 0
        for i in range(len(arr)):
            if arr[i] is None:
                if current == -1:
                    current = i
            else:
                exist_count += 1
        # 4.0 起当前登场角色也显示按键数字徽标，三格全亮不代表不在队伍界面。
        if exist_count == 2 or exist_count == 1 or exist_count == 3:
            self.logged_in = True
            if exist_count == 3:
                # 缺少的数字不再能标出当前角色，交给探测逻辑；探测不到返回 -1。
                return True, self.detect_active_char_index(), 3
            return True, current, exist_count + 1
        else:
            return False, -1, exist_count + 1

    def detect_active_char_index(self):
        """Return the index of the on-field character, or -1 when it cannot be told."""
        return -1


        # Function to check if a component forms a ring

    def _monthly_card_text_target(self):
        """新版「月相观测卡」等月卡弹窗的美术与旧模板不同，按底部领取提示文字兜底识别。"""
        texts = self.ocr(box=self.box_of_screen(0.25, 0.72, 0.75, 0.95), log=False)
        return self.find_boxes(texts, match=re.compile(r'月相观测卡|点击领取(?:今日)?(?:小)?月卡')) or None

    def find_monthly_card(self):
        # Mail screens can match this template at scores up to 0.72.
        found = self.find_one('monthly_card', threshold=0.75, horizontal_variance=0.05, vertical_variance=0.05)
        return found if found is not None else self._monthly_card_text_target()

    def handle_monthly_card(self):
        monthly_card = self.find_monthly_card()
        # self.screenshot('monthly_card1')
        if monthly_card is not None:
            # self.screenshot('monthly_card1')
            self.log_info(self.tr('monthly_card found click'))
            if not getattr(self, '_monthly_card_dumped', False):
                self.screenshot('monthly_card_popup')
                self._monthly_card_dumped = True
            self.click_relative(0.50, 0.89)
            self.sleep(2)
            # self.screenshot('monthly_card2')
            self.click_relative(0.50, 0.89)
            self.sleep(2)
            self.wait_until(self.in_team_and_world, time_out=10,
                            post_action=lambda: self.click_relative(0.50, 0.89, after_sleep=1))
            # self.screenshot('monthly_card3')
            for _ in range(3):
                if self.in_team_and_world():
                    break
                self.log_info(self.tr('月卡弹窗仍未关闭，按 Esc 继续'))
                self.send_key('esc', after_sleep=1)
            self.set_check_monthly_card(next_day=True)
        # logger.debug(f'check_monthly_card {monthly_card}')
        return monthly_card is not None

    @property
    def game_lang(self):
        if '鸣潮' in self.hwnd_title or self.is_browser():
            return 'zh_CN'
        elif 'Wuthering' in self.hwnd_title:
            return 'en_US'
        elif '鳴潮' in self.hwnd_title:
            return 'zh_TW'
        return 'unknown_lang'

    def claim_mail(self, only_if_new=False):
        self.info_set('current task', 'claim mail')
        self.back(after_sleep=1.5)
        # 新终端在旧邮件按钮位置放了时钟。信封是实心白色底, 时钟是空心的。
        for x in (0.573, 0.64):
            base = self.box_of_screen(x - 0.01, 0.962, x + 0.01, 0.972)
            if self.calculate_color_percentage(f_white_color, base) < 0.65:
                continue
            # 没有附件时「全部领取」仍可点击。
            badge = self.box_of_screen(x + 0.011, 0.93, x + 0.02, 0.945)
            if only_if_new and self.calculate_color_percentage(NOTIFICATION_RED, badge) < 0.12:
                break
            self.click(x, 0.958, after_sleep=1.2)
            # 旁边的按钮会删除已读邮件。必须先识别到准确的标签且按钮为高亮。
            buttons = self.ocr(0.03, 0.87, 0.21, 0.96, log=False, match=re.compile(
                r'^(全部[领領]取|一[键鍵][领領]取|Claim\s*All|Collect\s*All|一括受取|すべて受け取る|'
                r'모두\s*받기|Reclamar todo)$', re.I))
            if len(buttons) == 1 and self.calculate_color_percentage(
                    f_white_color, self.box_of_screen(0.07, 0.91, 0.086, 0.925)) > 0.6:
                self.click(buttons[0], after_sleep=1.5)
            break
        self.ensure_main(time_out=20)

    def open_esc_menu(self):
        self.send_key_down('alt')
        self.sleep(0.05)
        self.click_relative(0.95, 0.04)
        self.send_key_up('alt')
        self.sleep(0.5)

    def open_boss_book(self, name, after_sleep=2):
        self.log_info(self.tr('open_boss_book {name}').format(name=name))
        x = 0.24
        self.sleep(0.4)
        if name == 'ningsu':
            y = 0.4
        elif name == 'moni':
            y = 0.3
        elif name == 'qiangdi':
            y = 0.49
        elif name == 'wuyin':
            y = 0.73
        elif name == 'zhange':
            y = 0.61
        elif name == 'canxiang':
            y = 0.83
        elif name == 'mengyan':
            self.click_relative(0.356, 0.882, after_sleep=after_sleep)
            y = 0.86
        else:
            raise Exception(self.tr('unknown_lang {name}').format(name=name))
        self.click_relative(x, y, after_sleep=after_sleep, name=name)

    def openF2Book(self, feature="gray_book_all_monsters", *, select_tab=True):
        if hasattr(self, 'reset_to_false'):
            self.reset_to_false('opening book')
        self.ensure_main()
        book_key = self.key_config.get('Guidebook Key', self.key_config.get('索拉指南', 'f2'))
        self.log_info(self.tr('click {book_key} to open the book').format(book_key=book_key))
        if self.in_team_and_world():
            self.send_key(book_key)
            self.log_info(self.tr('send {book_key} key to open').format(book_key=book_key))
            # 轮询等待指南界面盖住队伍栏，通常不到 1 秒，最多等到原来的 4 秒。
            deadline = time.time() + 3.5
            while time.time() < deadline and self.in_team_and_world():
                self.sleep(0.15)
        if self.in_team_and_world():
            self.log_info(self.tr('send f2 key mouse key to open the book'))
            self.send_key_down('alt')
            self.sleep(0.05)
            self.click_relative(0.77, 0.05)
            self.sleep(0.02)
            self.send_key_up('alt')
            self.sleep(4)
        gray_book_boss = self.wait_book(feature)
        if not gray_book_boss:
            self.log_error(self.tr("can't find gray_book_boss, make sure f2 is the hotkey for book"), notify=True)
            raise Exception(self.tr("can't find gray_book_boss, make sure f2 is the hotkey for book"))
        self.sleep(0.5)
        if select_tab:
            self.click_box(gray_book_boss, after_sleep=1.2)
        return gray_book_boss

    def click_traval_button(self):
        for feature_name in ['fast_travel_custom', 'gray_teleport', 'remove_custom']:
            if self.find_one(feature_name, threshold=0.7):
                self.sleep(0.5)
                feature = self.find_one(feature_name, threshold=0.7)
                if not feature:
                    continue
                self.click(feature, after_sleep=1)
                if feature.name == 'fast_travel_custom':
                    if confirm := self.wait_feature(
                            ['confirm_btn_hcenter_vcenter', 'confirm_btn_highlight_hcenter_vcenter'],
                            raise_if_not_found=False,
                            threshold=0.6,
                            time_out=2):
                        self.click(0.49, 0.55, after_sleep=0.5)  # 点击不再提醒
                        self.click(confirm, after_sleep=0.5)
                        self.click_confirm()
                if feature.name != 'remove_custom':
                    self.wait_click_skip_dialog_confirm()
                return True

    def click_confirm(self, timeout=1):
        return self.wait_click_feature(
            ['confirm_btn_hcenter_vcenter', 'confirm_btn_highlight_hcenter_vcenter'],
            relative_x=-1, raise_if_not_found=False,
            threshold=0.6,
            time_out=timeout)

    def click_skip_dialog_confirm(self):
        skip_dialog_confirm = self.find_one(
            ['confirm_btn_hcenter_vcenter', 'confirm_btn_highlight_hcenter_vcenter'],
            horizontal_variance=0.1,
            vertical_variance=0.1,
        )
        if not skip_dialog_confirm:
            return False

        skip_dialog_check = self.find_one(
            'skip_dialog_check',
            horizontal_variance=0.1,
            vertical_variance=0.1,
        )
        if not skip_dialog_check:
            check_feature = self.get_feature_by_name('skip_dialog_check')
            wide_check_template = cv2.resize(
                check_feature.mat,
                (0, 0),
                fx=WIDE_MODE_UI_SCALE,
                fy=WIDE_MODE_UI_SCALE,
                interpolation=cv2.INTER_AREA,
            )
            skip_dialog_check = self.find_one(
                'skip_dialog_check',
                box=self.box_of_screen(0.35, 0.45, 0.55, 0.65),
                template=wide_check_template,
            )
        if not skip_dialog_check:
            return False

        logger.info('confirm dialog exists, click confirm')
        self.sleep(0.5)
        self.click(skip_dialog_check)
        self.sleep(0.5)
        self.click(skip_dialog_confirm)
        self.sleep(0.2)
        return True

    def wait_click_skip_dialog_confirm(self, time_out=2):
        return self.wait_until(
            self.click_skip_dialog_confirm,
            time_out=time_out,
            raise_if_not_found=False,
        )

    def click_team_challenge(self):
        self.wait_click_feature('team_start_challenge', raise_if_not_found=True, click_after_delay=0.5, after_sleep=1)
        self.wait_click_skip_dialog_confirm()

    def wait_click_travel(self):
        self.wait_until(self.click_traval_button, raise_if_not_found=True, time_out=10)

    def wait_book(self, feature="gray_book_all_monsters", time_out=3):
        gray_book_boss = self.wait_until(
            lambda: self.find_one(feature, box='box_gray_book',
                                  threshold=0.3),
            time_out=time_out, settle_time=1)
        logger.info(f'found gray_book_boss {gray_book_boss}')
        # if self.debug:
        #     self.screenshot(feature)
        return gray_book_boss

    def check_main(self):
        if not self.in_team()[0]:
            self.click_relative(0, 0)
            self.send_key('esc')
            self.sleep(1)
            if not self.in_team()[0]:
                raise Exception(self.tr('must be in game world and in teams'))
        return True

    def _find_book_scroll_top(self):
        box = self.box_of_screen(0.969, 0.191, 0.978, 0.271, name="bar")
        self.draw_boxes(boxes=box, color="blue")
        min_width = self.width_of_screen(5 / 2560)
        min_height = self.height_of_screen(10 / 1440)
        boxes = find_color_rectangles(self.frame, book_bar_color, min_width, min_height, threshold=0.8, box=box)
        if not boxes:
            return 424 / 2160
        bar = boxes[0]
        self.draw_boxes(boxes=bar, color="red")
        return bar.y / self.height

    def _field_boss_target(self, serial_number):
        # F2 4.0.1, normalized to 1080p. Section breaks add ~68px to the
        # usual 153px pitch. A track click aligns the near edge of the thumb.
        headers = sum(serial_number >= row for row in (2, 3, 5, 9, 16, 17))
        row_y = 357 + (serial_number - 1) * 153 + headers * 68

        def locate(frame):
            # None means this layout cannot use thumb-based navigation.
            # A pair of nulls means a recognized but ambiguous target.
            if frame is None:
                return None
            height, width = frame.shape[:2]
            if abs(width / height - 16 / 9) > .02:
                return None
            track = cv2.resize(frame[:, :, :3], (1920, 1080))[214:951, 1867:1871]
            bright = np.flatnonzero(track.min(axis=2).mean(axis=1) > 165)
            if not 120 <= len(bright) <= 129 or bright[-1] - bright[0] > len(bright) + 3:
                return None
            # Moving the thumb ~612px scrolls the list ~3555px.
            expected = row_y - bright[0] * 5.81
            if 240 <= expected <= 950:
                buttons = self.find_feature('boss_proceed', box=self.box_of_screen(.9113, .217, .9613, .881),
                                            threshold=.8, frame=frame)
                matches = [b for b in buttons if abs((b.y + b.height / 2) * 1080 / height - expected) < 53]
                if len(matches) == 1:
                    return matches[0], None
                if len(matches) > 1:
                    return None, None
            edge = bright[-1] if expected > 590 else bright[0]
            return None, float(np.clip(214 + edge + (expected - 590) / 5.81, 216, 950))

        frame = self.frame
        initial = locate(frame)
        if initial is None:
            # The original page is still intact, so normal paging is safe.
            return None
        button, destination = initial
        if destination is not None:
            self.click(BOOK_SCROLL_X, destination / 1080, move=True, after_sleep=.5)
            frame = self.frame
            button, _ = locate(frame) or (None, None)
        if button is not None:
            fresh = self.next_frame()
            confirmed, _ = locate(fresh) or (None, None)
            if confirmed is not None and frame.shape == fresh.shape and abs(button.y - confirmed.y) <= 3:
                return confirmed
        raise Exception(self.tr("can't find boss_proceed after scroll"))

    def _book_proceed_buttons(self, frame=None):
        buttons = self.find_feature('boss_proceed', box=self.box_of_screen(0.9113, 0.229, 0.9613, 0.861),
                                    threshold=0.8, frame=frame)
        return sorted(buttons, key=lambda button: button.y)

    def _first_scroll_target(self, serial_number, scroll_y, item_h):
        # The first scroll can leave row four at the bottom, or expose a row
        # beyond the requested one. Track the last visible title across frames.
        frame = self.frame
        if frame is None:
            return None
        buttons = self._book_proceed_buttons(frame)
        centers = [b.y + b.height // 2 for b in buttons]
        gaps = np.diff(centers)
        if serial_number == BOOK_VISIBLE_ROWS and len(buttons) == BOOK_VISIBLE_ROWS - 1:
            # F2 can show three rows separated by section headers. At 1080p
            # adjacent centers are ~153 or ~220 px apart. Reject missed rows.
            height = frame.shape[0]
            if not (0.31 <= centers[0] / height <= 0.40 and
                    np.all((gaps >= height * 0.13) & (gaps <= height * 0.215))):
                return None
            pitch = height * 0.17
        else:
            if len(buttons) < BOOK_VISIBLE_ROWS:
                return None
            pitch = float(np.median(gaps))
            if pitch < frame.shape[0] * 0.08 or np.any(abs(gaps - pitch) > pitch * 0.2):
                return None
        if serial_number <= len(buttons):
            return buttons[serial_number - 1]

        height, width = frame.shape[:2]
        left, right = int(width * 0.39), int(width * 0.68)
        radius = int(pitch * 0.32)
        anchor = centers[-1]
        title = frame[anchor - radius:anchor + radius, left:right].copy()
        for adjustment in (0, 0.55, 1.1):
            self.click(BOOK_SCROLL_X, min(scroll_y + adjustment * item_h, BOOK_SCROLL_BOTTOM), after_sleep=1)
            frame = self.frame
            if frame is None or frame.shape[:2] != (height, width):
                return None
            top = int(height * 0.19)
            strip = frame[top:anchor + radius, left:right]
            scores = cv2.matchTemplate(strip, title, cv2.TM_CCOEFF_NORMED)[:, 0]
            peak = int(scores.argmax())
            other_rows = np.abs(np.arange(len(scores)) - peak) > pitch / 2
            if scores[peak] < 0.8 or np.any(scores[other_rows] > scores[peak] - 0.05):
                return None
            expected = top + peak + radius + (serial_number - len(buttons)) * pitch
            matches = [b for b in self._book_proceed_buttons(frame)
                       if abs(b.y + b.height // 2 - expected) < pitch * 0.25]
            if len(matches) == 1:
                return matches[0]
        return None

    def click_on_book_target(self, serial_number: int, total_number: int, structure: list[int] = None):
        def get_cross_count(structure, sn):
            current_sum = 0
            cross_count = 0
            for s in structure:
                current_sum += s
                if sn > current_sum:
                    cross_count += 1
                else:
                    break
            return cross_count

        self.sleep(0.5)
        if not 1 <= serial_number <= total_number:
            raise IndexError(self.tr('Index out of range, max is {total_number}').format(total_number=total_number))
        header_h = 0.028  # calibrated header height (~40px @1440), replaces separator=0.01
        bar_top = self._find_book_scroll_top()
        cross = get_cross_count(structure, serial_number) if structure else 0
        headers = len(structure) - 1 if structure else 0
        item_h = (BOOK_SCROLL_BOTTOM - bar_top - headers * header_h) / total_number
        scroll_y = min(bar_top + item_h * serial_number + cross * header_h, BOOK_SCROLL_BOTTOM)
        target = None
        if structure is None and total_number == FIELD_BOSS_COUNT:
            target = self._field_boss_target(serial_number)
        if target is None and serial_number <= BOOK_VISIBLE_ROWS:
            buttons = self._book_proceed_buttons()
            if serial_number <= len(buttons):
                target = buttons[serial_number - 1]
        # If row four is below the fold, the last button after scrolling
        # can already belong to row five. Track the previous title instead.
        fourth_below_fold = serial_number == BOOK_VISIBLE_ROWS and not structure and target is None
        if target is None and (fourth_below_fold or (BOOK_VISIBLE_ROWS < serial_number <= BOOK_VISIBLE_ROWS + 2 and not cross)):
            target = self._first_scroll_target(serial_number, scroll_y, item_h)
            if target is None:
                raise Exception(self.tr("can't find boss_proceed after scroll"))
        if target is None:
            self.click(BOOK_SCROLL_X, scroll_y, after_sleep=1)
            buttons = self._book_proceed_buttons()
            if (serial_number > BOOK_VISIBLE_ROWS and structure and len(buttons) in (3, 4)
                    and buttons[-1].y / self.height < 0.73):
                self.click(BOOK_SCROLL_X, min(scroll_y + item_h * 0.55, BOOK_SCROLL_BOTTOM), after_sleep=1)
                buttons = self._book_proceed_buttons()
            if not buttons:
                raise Exception(self.tr("can't find boss_proceed"))
            target = buttons[-1]
        self.draw_boxes(boxes=target, color="red")
        self.click(target, after_sleep=1)
        return self._wait_book_destination(serial_number, structure)

    def _wait_book_destination(self, serial_number, structure):
        feature = self.wait_feature(['fast_travel_custom', 'gray_teleport', 'remove_custom', *TEAM_SCREEN_FEATURES],
                                    time_out=10, settle_time=0.5, raise_if_not_found=True)
        return feature.name in TEAM_SCREEN_FEATURES

    def change_time_to_night(self):
        logger.info('change time to night')
        self.send_key("esc")
        self.sleep(1)
        self.click_relative(0.71, 0.96)
        self.sleep(2)
        self.click_relative(0.19, 0.14)
        self.sleep(1)

        # 调整时间到晚上
        for _ in range(3):
            self.click_relative(0.82, 0.53)
            self.sleep(1)

        self.click_relative(0.52, 0.90)
        self.sleep(6)
        self.send_key("esc")
        self.sleep(1)
        self.send_key("esc")
        self.sleep(1)

    def jump(self, after_sleep=0.01):
        self.send_key(self.key_config.get('Jump Key'), after_sleep=after_sleep)


book_bar_color = {
    "r": (190, 255),
    "g": (190, 255),
    "b": (190, 255),
}

echo_color = {
    'r': (200, 255),  # Red range
    'g': (150, 220),  # Green range
    'b': (130, 170)  # Blue range
}


def calculate_angle_clockwise(box1, box2):
    """
    Calculates angle (radians) from horizontal right to line (x1,y1)->(x2,y2).
    Positive clockwise, negative counter-clockwise.
    """
    x1, y1 = box1.center()
    x2, y2 = box2.center()
    dx = x2 - x1
    dy = y2 - y1
    # math.atan2(dy, dx) gives angle from positive x-axis, positive CCW.
    # Negate for positive CW convention.

    degree = math.degrees(math.atan2(dy, dx))
    if degree < 0:
        degree += 360
    return degree


lower_white_none_inclusive = np.array([240, 240, 240], dtype=np.uint8)
# 技能图标冷却时整体压暗, CD 数字从纯白降到约 137 灰度(半透明白)。
# 近白阈值(240)会把它们和背景一起抹掉, 于是 CD 读成 0、技能被误判为可用而空按。
# 120 既能取到这种灰白数字, 实测又不会把普通暗背景误判成文字。
lower_dim_text = np.array([120, 120, 120], dtype=np.uint8)
black = np.array([0, 0, 0], dtype=np.uint8)


def isolate_white_text_to_black(cv_image):
    """
    Converts pixels in the near-white range (244-255) to black,
    and all others to white.
    Args:
        cv_image: Input image (NumPy array, BGR).
    Returns:
        Black and white image (NumPy array), where matches are black.
    """
    match_mask = cv2.inRange(cv_image, black, lower_white_none_inclusive)
    output_image = cv2.cvtColor(match_mask, cv2.COLOR_GRAY2BGR)

    return output_image


def isolate_dim_text_to_black(cv_image):
    """CD 数字处于"冷却暗态"时的前处理。

    技能图标冷却时会被整体压暗, 数字化成约 137 灰度的半透明白;
    近白阈值(240)会把它们和背景一起抹掉, 于是 CD 读成 0、技能被误判为可用。
    这里把 >120 的像素当文字, 只用于近白阈值一个数字都读不到的情况。
    """
    match_mask = cv2.inRange(cv_image, black, lower_dim_text)
    output_image = cv2.cvtColor(match_mask, cv2.COLOR_GRAY2BGR)

    return output_image


def convert_bw(cv_image):
    # 子会话中世界/副本图标的白色有时只有 137。按图标区域的近白峰值
    # 缩放原阈值，保留暗场下限，避免把加载画面的噪点当成笔画。
    white = cv_image.min(axis=2)
    threshold = max(120, round(244 * int(white.max()) / 255))
    match_mask = cv2.inRange(white, threshold, 255)
    output_image = cv2.cvtColor(match_mask, cv2.COLOR_GRAY2BGR)
    return output_image


lower_icon_white = np.array([210, 210, 210], dtype=np.uint8)
upper_icon_white = np.array([255, 255, 255], dtype=np.uint8)


def convert_dialog_icon(cv_image):
    match_mask = cv2.inRange(cv_image, lower_icon_white, upper_icon_white)
    output_image = cv2.cvtColor(match_mask, cv2.COLOR_GRAY2BGR)
    return output_image


def isolate_gua_strokes(image):
    """
    Keeps the white strokes of Buling's hexagram glyphs (卦象 艮/震) and drops the colored halo behind them.

    A pixel's minimum channel is only high when the pixel is close to white, and the top-hat keeps thin
    bright strokes while removing the smooth glow, so plain and highlighted glyphs look the same.

    Args:
        image (np.array): The input BGR image from OpenCV.

    Returns:
        np.array: Single channel 8-bit stroke map.
    """
    gray = image.min(axis=2) if image.ndim == 3 else image
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    return cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)


def binarize_for_matching(image, threshold=244):
    """
    Converts a colored image to a binary image based on a brightness threshold.

    The rule is: pixels with a value of 240-255 become pure white (255),
    and all other pixels become pure black (0).

    Args:
        image (np.array): The input BGR image from OpenCV.

    Returns:
        np.array: The resulting binary image (single channel, 8-bit).
    """
    # Convert the image to grayscale for a single brightness value per pixel.
    # This is more robust than checking individual R, G, B channels.

    gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    # Apply the binary threshold.
    # Pixels > 239 will be set to 255 (white).
    # Pixels <= 239 will be set to 0 (black).
    # cv2.THRESH_BINARY is the type of thresholding we want.
    _, binary_image = cv2.threshold(gray_image, threshold, 255, cv2.THRESH_BINARY)
    return binary_image
