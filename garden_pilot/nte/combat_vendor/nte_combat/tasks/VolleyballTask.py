import time

import cv2
import numpy as np

from gpcore import CannotFindException, TaskDisabledException

from nte_combat.Labels import Labels
from nte_combat.tasks.NTEOneTimeTask import NTEOneTimeTask
from nte_combat.tasks.RecordTask import RecordTask
from nte_combat.tasks.trigger.SkipDialogTask import SkipDialogTask
from nte_combat.ui.icons import task_icon

INST = "从大世界或比赛界面开始均可，任务会自动进入周常联赛"
EN_INST = "Start from the open world or the match screen; the task enters the weekly match automatically"

RECORD_INS = (
    "记录点击球员的操作，分为两个步骤：\n1. 点击球员1\n2. 点击球员2\n\n※ 请勿点击[开始比赛]"
)

EN_RECORD_INS = (
    "The player click operation is recorded in two steps:\n"
    "1. Click on player 1\n"
    "2. Click on player 2\n\n"
    "※ Do not click [Start Match]"
)

RECORD_NOTIFICATION = (
    "未找到已录制的操作。在可以选择球员时将会出现录制提示\n请按照指引，仔细完成操作录制。"
)

EN_RECORD_NOTIFICATION = (
    "No recorded action found. A recording prompt will appear when you can select a player.\n"
    "Please follow the instructions carefully to complete the action recording."
)


class VolleyballTask(NTEOneTimeTask, RecordTask):
    CONF_MODE = "模式"
    CONF_REPEAT_RECEIVE_PASS = "复读接球/传球"
    MODE_EXP = "刷经验"
    MODE_AUTO = "自动闯关"
    MODE_SUP = "辅助扣发球"
    MODE_WC = "自动周赛"
    MODES = [MODE_EXP, MODE_AUTO, MODE_WC]
    CAMERA_PITCH_PX = 5600
    LANDING_HSV_LOW = (85, 120, 120)
    LANDING_HSV_HIGH = (115, 255, 255)
    WEEKLY_LINE_HSV_LOW = (18, 140, 140)
    WEEKLY_LINE_HSV_HIGH = (38, 255, 255)
    # The weekly arena keeps yellow court/seating lines; the rookie beach
    # court measured below 0.001, so this still separates the two.
    WEEKLY_COURT_MIN_RATIO = 0.012
    WC_PLAYER_CLICK_DOWN = 0.15
    WC_PLAYER_SETTLE = 1.2
    WC_PLAYER_RETRIES = 3
    # First-row cards 1/2 are 主控 and 队友.  Keep the third card and the
    # lower rows as fallbacks for accounts without the same first row.
    WC_PLAYER_FALLBACKS = (
        (0.617, 0.21),
        (0.707, 0.21),
        (0.779, 0.22),
        (0.617, 0.378),
        (0.707, 0.378),
        (0.779, 0.378),
        (0.617, 0.56),
    )
    # The two "选择球员" plus buttons are 200 px apart at 1920x1080.  A
    # single full-frame template search suppresses the second box as an
    # overlap, so check each team slot separately.
    WC_SLOT_BOXES = (
        (0.220, 0.570, 0.330, 0.720),
        (0.330, 0.570, 0.430, 0.720),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "排球之星"
        self.icon = task_icon("vball")
        self.group_name = "都市闲趣"
        self.group_icon = task_icon("city_fun")
        self.default_config.update(
            {
                self.CONF_MODE: self.MODE_EXP,
                self.CONF_REPEAT_RECEIVE_PASS: False,
            }
        )
        self.config_type.update(
            {
                self.CONF_MODE: {
                    "type": "drop_down",
                    "options": self.MODES,
                    "sub_configs": {
                        self.MODE_WC: [
                            self.CONF_REPEAT_RECEIVE_PASS,
                            self.CONF_RESET_RECORD,
                        ]
                    },
                }
            }
        )
        self.instructions = INST if self.is_chinese() else EN_INST
        self.sleep_check_interval = 0.2
        self._play_count = 0
        self._wc_next = False
        self._wc_select_attempts = 0
        self._camera_pitched = False
        self._far_view_ready = False
        self._far_view_attempted = False
        self._landing_seen = False
        self._move_keys: set[str] = set()
        self.RECORD_NOTIFICATION = (
            RECORD_NOTIFICATION if self.is_chinese() else EN_RECORD_NOTIFICATION
        )

    def show_notification(self):
        if self.config.get(self.CONF_MODE) == self.MODE_WC:
            super().show_notification()

    def run(self):
        super().run()
        try:
            self.do_run()
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error("VolleyballTask error", e)
            raise

    def do_run(self):
        try:
            if not self.config.get("测试模式", False):
                self.prepare_match()
            else:
                self.log_info("排球测试模式：跳过赛前导航，直接执行比赛内操作")
            return self.auto_play()
        finally:
            self._set_move_keys(set())

    # ------------------------------------------------------------ pre-match
    def prepare_match(self) -> None:
        """Navigate from the open world to the weekly-match court when needed.

        The weekly match is the only supported mode.  If the task is started
        on the match/lobby screen the navigation is skipped.
        """
        if self.find_exit() or self.find_one(Labels.volleyball_wc_start) or self.find_one(
            Labels.volleyball_empty_player
        ):
            self.log_info("已在排球比赛界面，跳过赛前导航")
            return
        if self.find_one(Labels.volleyball_start_prompt, threshold=0.7):
            if self._weekly_court_visual():
                self.log_info("已在周常排球场入口，直接开始比赛")
                self._start_match_prompt()
                return
            self.log_info("当前不是周常排球场，返回菜单重新进入周常联赛")

        self.log_info("赛前导航：F5 → 都市大亨 → 都市闲趣 → 排球之星 → 周常联赛 → 传送")
        self._goto_city_tycoon()
        self._goto_city_fun()
        self._goto_volleyball_tile()
        self._goto_weekly_match()
        self._goto_court()
        self._start_match_prompt()

    def _weekly_court_visual(self) -> bool:
        """Distinguish the weekly stadium from the rookie/energy court."""
        frame = self.frame if self.frame is not None else self.next_frame()
        if frame is None:
            return False
        height, width = frame.shape[:2]
        crop = frame[
            int(height * 0.10) : int(height * 0.98),
            int(width * 0.02) : int(width * 0.92),
        ]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array(self.WEEKLY_LINE_HSV_LOW, np.uint8),
            np.array(self.WEEKLY_LINE_HSV_HIGH, np.uint8),
        )
        ratio = float((mask > 0).mean())
        return ratio >= self.WEEKLY_COURT_MIN_RATIO

    def _esc_menu_visible(self) -> bool:
        # The phone menu hides the world HUD; this also prevents its icon
        # template from matching a similar icon in the open world.
        if self.is_in_team():
            return False
        box = self.get_box_by_name(Labels.box_all_esc_options)
        return self.find_one(Labels.esc_option, box=box, threshold=0.3) is not None

    def _open_esc_menu(self) -> None:
        if self.wait_until(self._esc_menu_visible, time_out=0.6):
            self.sleep(0.3)
            return
        for _ in range(4):
            self.send_key("esc", after_sleep=1.2)
            if self.wait_until(self._esc_menu_visible, time_out=3.5):
                self.sleep(0.8)
                return
        raise CannotFindException("未能打开 ESC 菜单")

    def _wait_feature(self, name, time_out=8.0, threshold=0.75, hvar=0.0, vvar=0.0):
        return self.wait_until(
            lambda: self.find_one(
                name,
                threshold=threshold,
                horizontal_variance=hvar,
                vertical_variance=vvar,
            ),
            time_out=time_out,
        )

    def _click_feature(self, name, after_sleep=1.5, threshold=0.75, hvar=0.0, vvar=0.0):
        feature = self.find_one(
            name,
            threshold=threshold,
            horizontal_variance=hvar,
            vertical_variance=vvar,
        )
        if feature is None:
            return False
        self.operate_click(feature, after_sleep=after_sleep)
        return True

    def _ocr_click(self, keyword: str, region, after_sleep=1.5) -> bool:
        """Fallback for animated backgrounds: click the OCR'd menu text."""
        box = self.box_of_screen(*region)
        for item in self.ocr(box=box) or []:
            if keyword in item.name:
                self.operate_click(item, after_sleep=after_sleep)
                return True
        return False

    def _in_city_tycoon(self) -> bool:
        """都市大亨界面特征：左上角 F5 面板图标或界面里的「都市闲趣」入口。"""
        if self.find_one(Labels.f5_panel, threshold=0.70) is not None:
            return True
        return (
            self.find_one(
                Labels.volleyball_menu_city_fun,
                threshold=0.68,
                horizontal_variance=0.01,
                vertical_variance=0.01,
            )
            is not None
        )

    def _open_city_tycoon_f5(self) -> bool:
        """在大世界按 F5 直接打开都市大亨界面。"""
        for _ in range(3):
            if self._in_city_tycoon():
                return True
            self.send_key("f5", after_sleep=1.5)
            if self.wait_until(self._in_city_tycoon, time_out=6.0):
                return True
        return self._in_city_tycoon()

    def _goto_city_tycoon(self) -> None:
        # 大世界按 F5 直接进入都市大亨；F5 未生效时再退回 ESC 菜单入口。
        if self._open_city_tycoon_f5():
            return
        self.log_warning("排球：F5 未打开都市大亨，改用 ESC 菜单入口")
        # The phone menu sits on top of the live scene, so the icon template
        # can pick up the character.  A fixed relative click is the fallback.
        for _ in range(3):
            self._open_esc_menu()
            if self._click_feature(
                Labels.volleyball_menu_city_tycoon,
                threshold=0.68,
                hvar=0.01,
                vvar=0.01,
            ) and self._wait_feature(Labels.volleyball_menu_city_fun, time_out=6, threshold=0.72):
                return
            if self._ocr_click("都市大亨", (0.66, 0.30, 0.99, 0.62), after_sleep=1.8):
                if self._wait_feature(Labels.volleyball_menu_city_fun, time_out=6, threshold=0.68):
                    return
            # The phone menu opens on its last page sometimes; nudge it.
            if self._esc_menu_visible():
                self.operate_click(0.8646, 0.4259, after_sleep=1.8)
                if self._wait_feature(
                    Labels.volleyball_menu_city_fun, time_out=6, threshold=0.68
                ):
                    return
                self.scroll_relative(0.87, 0.5, -5)
                self.sleep(0.5)
        raise CannotFindException("未能打开都市大亨")

    def _goto_city_fun(self) -> None:
        self.sleep(0.8)
        for _ in range(3):
            self._click_feature(
                Labels.volleyball_menu_city_fun,
                threshold=0.72,
                hvar=0.02,
                vvar=0.02,
            )
            if self._wait_feature(Labels.volleyball_city_fun_title, time_out=6):
                return
            self.operate_click(0.528, 0.411, after_sleep=1.8)
            if self._wait_feature(Labels.volleyball_city_fun_title, time_out=6):
                return
            if self._ocr_click("都市闲趣", (0.36, 0.28, 0.72, 0.55), after_sleep=1.8):
                if self._wait_feature(Labels.volleyball_city_fun_title, time_out=6):
                    return
        raise CannotFindException("未能打开都市闲趣")

    def _goto_volleyball_tile(self) -> None:
        # The activity list is long; scroll to the bottom and look for the
        # weekly-match tile there.
        self.sleep(0.8)
        for _ in range(8):
            if self._click_feature(
                Labels.volleyball_tile,
                threshold=0.72,
                hvar=0.01,
                vvar=0.02,
                after_sleep=1.8,
            ):
                if self._wait_feature(Labels.volleyball_weekly, time_out=6):
                    return
            self.scroll_relative(0.5, 0.55, -10)
            self.sleep(0.6)
        self.scroll_relative(0.5, 0.55, -20)
        self.sleep(0.8)
        if not self._ocr_click("排球之星", (0.30, 0.35, 0.75, 0.62), after_sleep=1.8):
            self.operate_click(0.5, 0.444, after_sleep=1.8)
        if self._wait_feature(Labels.volleyball_weekly, time_out=6):
            return
        raise CannotFindException("未能打开排球之星")

    def _goto_weekly_match(self) -> None:
        self.sleep(0.8)
        for _ in range(3):
            self._click_feature(
                Labels.volleyball_weekly, hvar=0.01, vvar=0.01, after_sleep=1.8
            )
            if self._wait_feature(Labels.volleyball_teleport, time_out=6):
                return
            if self._ocr_click("周常联赛", (0.42, 0.48, 0.68, 0.66), after_sleep=1.8):
                if self._wait_feature(Labels.volleyball_teleport, time_out=6):
                    return
        raise CannotFindException("未能打开周常联赛")

    def _goto_court(self) -> None:
        for _ in range(3):
            self._click_feature(
                Labels.volleyball_teleport, hvar=0.01, vvar=0.01, after_sleep=2.0
            )
            if self.wait_until(self.is_in_team, time_out=20):
                self.sleep(1.0)
                return
            self.operate_click(0.849, 0.898, after_sleep=2.0)
            if self.wait_until(self.is_in_team, time_out=20):
                self.sleep(1.0)
                return
            if self._ocr_click("传送", (0.68, 0.82, 1.0, 0.98), after_sleep=2.0):
                if self.wait_until(self.is_in_team, time_out=20):
                    self.sleep(1.0)
                    return
        raise CannotFindException("传送排球场地失败")

    def _match_started(self) -> bool:
        return bool(
            self.find_exit()
            or self.find_one(Labels.volleyball_wc_start)
            or self.find_one(Labels.volleyball_empty_player)
        )

    def _start_match_prompt(self) -> None:
        for _ in range(6):
            if self._match_started():
                return
            # 开始比赛优先用 F，点击提示作为兜底。
            self.send_key("f", after_sleep=1.5)
            if self.wait_until(self._match_started, time_out=1.5):
                return
            self._click_feature(
                Labels.volleyball_start_prompt,
                threshold=0.7,
                hvar=0.03,
                vvar=0.03,
                after_sleep=1.5,
            )
            if self.wait_until(self._match_started, time_out=1.5):
                return
        # The lobby may already be handled by auto_play; give it one last look.
        if not self._match_started():
            raise CannotFindException("未能开始排球比赛")

    def sleep_check(self):
        super().sleep_check()
        if self.check_monthly_card():
            self.handle_monthly_card()

    def _far_view_banner(self) -> bool:
        try:
            return bool(
                self.ocr(
                    0.15,
                    0.34,
                    0.85,
                    0.66,
                    match=re.compile("远视"),
                )
            )
        except TaskDisabledException:
            raise
        except Exception:
            return False

    def _far_view_visual(self) -> bool:
        """The fixed far view shows the long blue court boundary lines."""
        frame = self.frame if self.frame is not None else self.next_frame()
        if frame is None:
            return False
        height, width = frame.shape[:2]
        crop = frame[
            int(height * 0.08) : int(height * 0.95),
            int(width * 0.03) : int(width * 0.95),
        ]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        blue_mask = cv2.inRange(
            hsv,
            np.array(self.LANDING_HSV_LOW, np.uint8),
            np.array(self.LANDING_HSV_HIGH, np.uint8),
        )
        # The weekly stadium uses yellow court lines; the rookie/energy court
        # uses blue/cyan lines.  Accept either venue.
        yellow_mask = cv2.inRange(
            hsv,
            np.array(self.WEEKLY_LINE_HSV_LOW, np.uint8),
            np.array(self.WEEKLY_LINE_HSV_HIGH, np.uint8),
        )
        mask = cv2.bitwise_or(blue_mask, yellow_mask)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        lines = cv2.HoughLinesP(
            mask,
            1,
            np.pi / 180,
            threshold=35,
            minLineLength=int(width * 0.18),
            maxLineGap=20,
        )
        return lines is not None and len(lines) >= 2

    def _ensure_far_view(self) -> bool:
        """Toggle with Z slowly until the fixed far-view banner is seen."""
        self.bring_to_front(after_sleep=0.3)
        self.next_frame()
        if self._far_view_banner():
            self.log_info("当前已是主控固定远视角")
            return True
        # ``_far_view_visual`` matches the court lines in every camera mode,
        # so it must not be used to decide that the far view is already on.
        # One Z press is the manual near -> fixed-far switch.  Pressing twice
        # would toggle straight back when the banner OCR misses.
        for attempt in range(1, 2):
            if self.exit_is_set():
                return False
            self.log_info("切换到主控固定远视角")
            self.send_key("z", down_time=0.05, after_sleep=0.15)
            if self._far_view_banner():
                self.log_info("已确认主控固定远视角")
                return True
            deadline = time.time() + 1.2
            while time.time() < deadline:
                self.next_frame()
                if self._far_view_banner():
                    self.log_info("已确认主控固定远视角")
                    return True
                self.sleep(0.25)
            self.log_info("还没到固定远视角，继续切换")
        self.next_frame()
        if self._far_view_banner():
            self.log_info("已确认主控固定远视角")
            return True
        self.log_warning("多次切换后仍未确认固定远视角")
        self.screenshot("volleyball_far_view_missing")
        return False

    def _ensure_camera_pitch(self) -> None:
        if self._camera_pitched:
            return
        self.log_info("排球视角下压，准备观察落点")
        try:
            self.move_mouse_relative(0, self.CAMERA_PITCH_PX)
        except Exception as error:
            self.log_warning(f"排球视角下压失败：{error}")
        self.sleep(0.25)
        self._camera_pitched = True

    def _reset_camera_for_match(self) -> None:
        """Apply the far view and down pitch again for every new match."""
        self._camera_pitched = False
        self._far_view_attempted = False
        self._far_view_ready = False

    def _find_landing_dot(self):
        """Find the blue landing-point ring on the court."""
        frame = self.frame if self.frame is not None else self.next_frame()
        if frame is None:
            return None
        height, width = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array(self.LANDING_HSV_LOW, np.uint8),
            np.array(self.LANDING_HSV_HIGH, np.uint8),
        )
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best = None
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < 220 or area > width * height * 0.02:
                continue
            x, y, w, h = cv2.boundingRect(contour)
            if w < 18 or h < 18 or w > width * 0.2 or h > height * 0.25:
                continue
            aspect = w / max(1, h)
            if not 0.55 <= aspect <= 1.8:
                continue
            perimeter = cv2.arcLength(contour, True)
            if perimeter <= 0:
                continue
            circularity = 4 * np.pi * area / (perimeter * perimeter)
            extent = area / max(1, w * h)
            if circularity < 0.55 or extent < 0.45:
                continue
            cx = x + w / 2
            cy = y + h / 2
            # Ignore blue UI in the top strip and right-side key hints.
            if cy < height * 0.12 or cx > width * 0.95 or cy > height * 0.97:
                continue
            score = area * circularity * extent
            if best is None or score > best[0]:
                best = (score, cx, cy, w, h)
        if best is None:
            return None
        return best[1], best[2], best[3], best[4]

    def _set_move_keys(self, desired: set[str]) -> None:
        for key in self._move_keys - desired:
            self.send_key_up(key)
        for key in desired - self._move_keys:
            self.send_key_down(key)
        self._move_keys = set(desired)

    def _follow_landing_dot(self) -> None:
        dot = self._find_landing_dot()
        if dot is None:
            self._landing_seen = False
            self._set_move_keys(set())
            return
        cx, cy, _w, _h = dot
        if not self._landing_seen:
            self.log_info("发现排球蓝色落点，开始移动")
            self._landing_seen = True
        center_x = self.width * 0.5
        center_y = self.height * 0.62
        dx = cx - center_x
        dy = cy - center_y
        desired: set[str] = set()
        if abs(dx) >= self.width * 0.025:
            desired.add("d" if dx > 0 else "a")
        if abs(dy) >= self.height * 0.035:
            desired.add("s" if dy > 0 else "w")
        # Hold movement keys; J/K receive/pass presses stay independent.
        self._set_move_keys(desired)

    def auto_play(self):
        self._reset_camera_for_match()
        self._play_count = 0
        skip_task = self.get_task_by_class(SkipDialogTask)
        switch_key = False
        key = "j"
        in_game = True
        idle_since = None
        while True:
            self.next_frame()
            if self.find_exit():
                idle_since = None
                if not self._far_view_attempted:
                    # Switch the camera first; Z would undo a pitch applied
                    # before the switch.  Then pitch down for the landing dot.
                    self._far_view_ready = self._ensure_far_view()
                    self._ensure_camera_pitch()
                    self._far_view_attempted = True
                if not in_game:
                    self._wc_next = False
                    self.log_info("round begin")
                    in_game = True
                    self.wait_until(self.find_exit, settle_time=1, time_out=1.5)
                    if self.is_service():
                        self.log_info("is service")
                        self.send_key("j")
                        self.sleep(2.5)
                        self.send_key("k")
                    else:
                        self.log_info("not service")

                if self.is_spike():
                    self.log_info("in spike")
                    self.wait_until(lambda: not self.is_spike(), time_out=1)
                    self.sleep(0.6)
                    self.send_key("k")

                self._follow_landing_dot()
                key, switch_key = self.play_once(key, switch_key)
            else:
                if in_game:
                    self.log_info("round end")
                in_game = False
                self._set_move_keys(set())
                acted = self.handle_match_end()
                skip_task.check_skip()
                if acted:
                    idle_since = None
                elif idle_since is None:
                    idle_since = time.time()
                elif time.time() - idle_since >= 30:
                    self.log_info("周赛界面已结束，排球任务收尾")
                    self._set_move_keys(set())
                    return
            self.sleep(0.1)

    def play_once(self, key, switch_key):
        if (
            self.config.get(self.CONF_MODE) == self.MODE_WC
            and self.config.get(self.CONF_REPEAT_RECEIVE_PASS, False)
        ):
            # Weekly mode needs a continuous J/K rhythm.  The shared 4-press
            # burst pauses here and looked like the character was standing
            # still, especially while waiting for the landing marker.
            if self.send_key(key, down_time=0.05, interval=0.35):
                self._play_count += 1
                if self._play_count % 20 == 0:
                    self.log_info(f"复读接球/传球：{self._play_count} 次")
                return ("j" if switch_key else "k"), not switch_key
            return key, switch_key
        match (
            self.config.get(self.CONF_MODE),
            self.config.get(self.CONF_REPEAT_RECEIVE_PASS, False),
        ):
            case (self.MODE_EXP | self.MODE_AUTO, _) | (self.MODE_WC, True):
                if self._play_count >= 4:
                    if not self._landing_seen and not self._move_keys:
                        self.sleep(0.5)
                        self.send_key("a", down_time=0.1)
                        self.sleep(0.1)
                        self.send_key("s", down_time=0.1)
                    self._play_count = 0
                    return key, switch_key

                if self.send_key(key, interval=0.5):
                    self._play_count += 1
                    return ("j" if switch_key else "k"), not switch_key
        return key, switch_key

    def _empty_player_count(self) -> int:
        count = 0
        for index, region in enumerate(self.WC_SLOT_BOXES):
            try:
                box = self.box_of_screen(*region, name=f"weekly_slot_{index}")
                if self.find_one(
                    Labels.volleyball_empty_player, threshold=0.7, box=box
                ) is not None:
                    count += 1
            except Exception:
                continue
        return count

    def _select_weekly_players(self) -> bool:
        """Click both recorded player slots slowly and verify they filled."""
        operations = self.load_recorded_operations()
        recorded = [
            (float(operation["x"]), float(operation["y"]))
            for operation in operations
            if operation.get("type") == "click"
        ][:2]
        points: list[tuple[float, float]] = []
        for point in recorded + list(self.WC_PLAYER_FALLBACKS):
            if not (0.0 <= point[0] <= 1.0 and 0.0 <= point[1] <= 1.0):
                continue
            if any(
                abs(point[0] - seen[0]) < 0.03
                and abs(point[1] - seen[1]) < 0.03
                for seen in points
            ):
                continue
            points.append(point)
        if not points:
            self.log_warning("没有可用的周赛球员点击记录")
            return False

        for index in range(1, 3):
            before = self._empty_player_count()
            if before <= 0:
                break
            selected = False
            for attempt in range(1, min(len(points), self.WC_PLAYER_RETRIES * 2) + 1):
                # Each team slot prefers its matching recorded card first:
                # slot 1 -> card 1 (主控), slot 2 -> card 2 (队友), then the
                # remaining cards as fallbacks.
                x, y = points[(index - 1 + attempt - 1) % len(points)]
                self.log_info(f"选择周赛球员 {index}（第 {attempt} 次）")
                self.operate_click(
                    x,
                    y,
                    down_time=self.WC_PLAYER_CLICK_DOWN,
                    after_sleep=self.WC_PLAYER_SETTLE,
                )
                self.sleep(0.5)
                after = self._empty_player_count()
                if after < before:
                    selected = True
                    break
                self.log_warning(
                    f"周赛球员 {index} 选择未确认，空位 {after}/{before}"
                )
                self.sleep(0.5)
            if not selected:
                return False
        return self._empty_player_count() == 0

    def handle_match_end(self):
        acted = False
        box = None
        match self.config.get(self.CONF_MODE):
            case self.MODE_EXP:
                if box := self.find_one(Labels.volleyball_restart):
                    self.operate_click(box, after_sleep=0.5)
                    acted = True
            case self.MODE_AUTO:
                if box := self.find_one(Labels.volleyball_restart):
                    self.sleep(1)
                    boxes = self.find_feature(
                        Labels.volleyball_star,
                        box=self.get_box_by_name(Labels.box_volleyball_stars),
                    )
                    if len(boxes) == 3:
                        box = self.find_one(Labels.volleyball_next) or self.find_one(
                            Labels.volleyball_restart
                        )
                if box:
                    self.operate_click(box, after_sleep=0.5)
                    acted = True
            case self.MODE_WC:
                if box := self.find_one(Labels.volleyball_wc_next):
                    self._wc_next = True
                    self.operate_click(box, after_sleep=0.5)
                    self._reset_camera_for_match()
                    acted = True
                elif wc_start := self.find_one(
                    Labels.volleyball_wc_start, horizontal_variance=0.05, vertical_variance=0.05
                ):
                    if empty_player := self.find_one(Labels.volleyball_empty_player):
                        self._wc_select_attempts += 1
                        if self._wc_select_attempts > 6:
                            raise CannotFindException(
                                "未能选择周赛球员，请检查「周赛球员位置」或改用 2K 分辨率"
                            )
                        # The roster panel animates in; clicking a character
                        # immediately after opening it lands before the cards
                        # are interactive and leaves the slot empty.
                        self.operate_click(empty_player, after_sleep=1.5)
                        self.sleep(0.6)
                        if self._select_weekly_players():
                            self._wc_select_attempts = 0
                            self.operate_click(wc_start, after_sleep=1.0)
                            self._reset_camera_for_match()
                            acted = True
                        else:
                            self.log_warning("周赛球员尚未选满，未点击开始比赛")
                            acted = True
                    else:
                        self._wc_select_attempts = 0
                        # 选球员界面是普通 UI 按钮，仍用点击开始比赛；
                        # 球场入口的“开始比赛”提示才用 F。
                        self.operate_click(wc_start, after_sleep=1.0)
                        self._reset_camera_for_match()
                        acted = True
                elif self._wc_next:
                    self.click(0.9859, 0.9764, interval=1)
                    acted = True
        return acted

    def is_service(self):
        from nte_combat import text_white_color

        upper = self.box_of_screen(0.947, 0.405, 0.965, 0.419)
        lower = self.box_of_screen(0.947, 0.514, 0.965, 0.530)
        upper_white = self.calculate_color_percentage(text_white_color, upper)
        lower_white = self.calculate_color_percentage(text_white_color, lower)
        return upper_white > lower_white

    def is_spike(self):
        box = self.box_of_screen(0.8562, 0.8500, 0.9137, 0.9243, hcenter=True)
        return self.calculate_color_percentage(spike_bule_color, box) > 0.06


spike_bule_color = {
    "r": (71, 100),
    "g": (155, 175),
    "b": (167, 187),
}
