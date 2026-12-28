import re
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
    CONF_AUTO_CHASE = "自动追球"
    MODE_EXP = "刷经验"
    MODE_AUTO = "自动闯关"
    MODE_SUP = "辅助扣发球"
    MODE_WC = "自动周赛"
    MODES = [MODE_EXP, MODE_AUTO, MODE_WC]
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
    # 「选择参赛球员」周赛选人面板（右上角会滑入/滚动的列表窗口）。
    # 面板里每个头像下方都有一行「Lv.xx」，用 OCR 读这些标签反推头像位置；
    # 已选中的那个头像上方带「主控」标签，点它不会换人，要跳过。
    ROSTER_PANEL_BOX = (0.55, 0.09, 0.87, 0.93)
    ROSTER_TITLE_TEXTS = ("选择参赛球员", "選擇參賽球員")
    ROSTER_LEVEL_RE = re.compile(r"[Ll][Vv]\s*\.?\s*\d+")
    ROSTER_MAIN_TAG = ("主控",)
    # 头像圆心在 Lv 标签中心正上方约 0.056H（1920x1080 实测 60px）。
    ROSTER_AVATAR_OFFSET_Y = 0.056
    ROSTER_CLICK_DOWN = 0.18
    ROSTER_MAX_CLICKS = 5
    # 「大亨计划激励金 当前/上限」显示在两处：都市闲趣面板顶栏、周赛「获得冠军」
    # 结算界面右下角。左右数字相等（如 1,150,000/1,150,000）说明本周激励金已打满。
    TYCOON_REWARD_BOXES = ((0.32, 0.06, 0.72, 0.22), (0.72, 0.84, 0.99, 0.99))
    TYCOON_REWARD_LABEL = ("激励金", "激勵金")
    TYCOON_REWARD_RATIO_RE = re.compile(
        r"(\d[\d,，]*)\s*[/／]\s*(\d[\d,，]*)"
    )
    CHAMPION_BOX = (0.28, 0.22, 0.68, 0.52)
    CHAMPION_TEXTS = ("获得冠军", "獲得冠軍")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "排球之星"
        self.icon = task_icon("vball")
        self.group_name = "都市闲趣"
        self.group_icon = task_icon("city_fun")
        self.default_config.update(
            {
                self.CONF_MODE: self.MODE_EXP,
                self.CONF_AUTO_CHASE: True,
            }
        )
        self.config_description[self.CONF_AUTO_CHASE] = (
            "自动调整视角并移动到落点接球/传球。关闭后周赛只自动发球和扣球，"
            "刷经验和自动闯关仍会自动接球/传球。"
        )
        self.config_type.update(
            {
                self.CONF_MODE: {
                    "type": "drop_down",
                    "options": self.MODES,
                    "sub_configs": {
                        self.MODE_WC: [
                            self.CONF_AUTO_CHASE,
                            self.CONF_RESET_RECORD,
                        ]
                    },
                }
            }
        )
        self.instructions = INST if self.is_chinese() else EN_INST
        self.sleep_check_interval = 0.2
        self._wc_next = False
        self._wc_completed = False
        self.round_progress = (0, "")
        self._wc_complete_checked_at = 0.0
        self._wc_select_attempts = 0
        self._player_view_selected = False
        self._reset_camera_for_match()
        self._receive_key = "j"
        self._move_keys: set[str] = set()
        self.RECORD_NOTIFICATION = (
            RECORD_NOTIFICATION if self.is_chinese() else EN_RECORD_NOTIFICATION
        )

    def show_notification(self):
        if self.config.get(self.CONF_MODE) == self.MODE_WC:
            super().show_notification()

    def run(self):
        super().run()
        self._player_view_selected = False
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
                if self._wc_completed:
                    self.log_info("周常排球之星已完成，跳过比赛执行")
                    return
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
        if self._check_weekly_completed("赛前"):
            return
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
        if self._check_weekly_completed("都市闲趣"):
            return
        self._goto_volleyball_tile()
        if self._check_weekly_completed("排球之星"):
            return
        self._goto_weekly_match()
        if self._check_weekly_completed("周常联赛"):
            return
        self._goto_court()
        if self._check_weekly_completed("球场"):
            return
        self._start_match_prompt()

    def _ocr_items(self, region):
        try:
            box = self.box_of_screen(*region, name="volleyball_ocr")
            return self.ocr(box=box) or []
        except TaskDisabledException:
            raise
        except Exception:
            return []

    @classmethod
    def _parse_reward_ratio(cls, text):
        cleaned = str(text).replace(" ", "").replace("，", ",")
        match = cls.TYCOON_REWARD_RATIO_RE.search(cleaned)
        if not match:
            return None
        try:
            return (
                int(match.group(1).replace(",", "")),
                int(match.group(2).replace(",", "")),
            )
        except ValueError:
            return None

    def _tycoon_reward_ratio(self):
        """OCR「大亨计划激励金 当前/上限」，读不到返回 None。"""
        for region in self.TYCOON_REWARD_BOXES:
            items = self._ocr_items(region)
            if not items:
                continue
            ratios = [
                (item, ratio)
                for item in items
                if (ratio := self._parse_reward_ratio(item.name)) is not None
            ]
            labels = [
                item
                for item in items
                if any(text in str(item.name) for text in self.TYCOON_REWARD_LABEL)
            ]
            if not labels:
                if ratios:
                    return ratios[0][1]
                continue
            band = self.height * 0.05
            for label in labels:
                lx, ly = label.center()
                best = None
                for item, ratio in ratios:
                    ix, iy = item.center()
                    if abs(iy - ly) > band:
                        continue
                    gap = abs(ix - lx)
                    if best is None or gap < best[0]:
                        best = (gap, ratio)
                if best is not None:
                    return best[1]
                # 数字被 OCR 拆成多段（如「1,150,000/」+「1,150,000」）时拼接再找。
                row = sorted(
                    (
                        it
                        for it in items
                        if abs(it.center()[1] - ly) <= band and it not in labels
                    ),
                    key=lambda it: it.center()[0],
                )
                ratio = self._parse_reward_ratio(
                    " ".join(str(it.name) for it in row)
                )
                if ratio is not None:
                    return ratio
        return None

    def _champion_screen(self) -> bool:
        items = self._ocr_items(self.CHAMPION_BOX)
        return any(
            any(text in str(item.name).replace(" ", "") for text in self.CHAMPION_TEXTS)
            for item in items
        )

    def _check_weekly_completed(self, stage: str) -> bool:
        """周常排球之星是否已完成：见到「获得冠军」结算，或大亨计划激励金打满。

        激励金显示为「当前/上限」，左右相等（如 1,150,000/1,150,000）即本周
        上限已领满，再进周常联赛只会弹出「获得冠军」结算页，无法再开赛；以前
        继续按 F 找开始按钮最终报「未能开始排球比赛」。这里判定完成后由
        do_run 直接以成功结束任务。
        """
        if self._wc_completed:
            return True
        if self._champion_screen():
            self._wc_completed = True
            self.log_info(
                f"{stage}：检测到「获得冠军」结算界面，周常排球之星已完成，不再继续执行"
            )
            return True
        ratio = self._tycoon_reward_ratio()
        if ratio is not None and ratio[1] > 0 and ratio[0] >= ratio[1]:
            self._wc_completed = True
            self.log_info(
                f"{stage}：大亨计划激励金已打满（{ratio[0]:,}/{ratio[1]:,}），"
                "判定周常排球之星已完成，不再继续执行"
            )
            return True
        return False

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
        if self._check_weekly_completed("排球之星"):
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
            if self._check_weekly_completed("周常联赛"):
                return
            if self._ocr_click("周常联赛", (0.42, 0.48, 0.68, 0.66), after_sleep=1.8):
                if self._wait_feature(Labels.volleyball_teleport, time_out=6):
                    return
        if self._check_weekly_completed("周常联赛"):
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
            if self._check_weekly_completed("球场"):
                return
            self.operate_click(0.849, 0.898, after_sleep=2.0)
            if self.wait_until(self.is_in_team, time_out=20):
                self.sleep(1.0)
                return
            if self._check_weekly_completed("球场"):
                return
            if self._ocr_click("传送", (0.68, 0.82, 1.0, 0.98), after_sleep=2.0):
                if self.wait_until(self.is_in_team, time_out=20):
                    self.sleep(1.0)
                    return
        if self._check_weekly_completed("球场"):
            return
        raise CannotFindException("传送排球场地失败")

    def _match_started(self) -> bool:
        return bool(
            self.find_exit()
            or self.find_one(Labels.volleyball_wc_start)
            or self.find_one(Labels.volleyball_empty_player)
        )

    STAGE_PAGE_BOX = (0.08, 0.27, 0.48, 0.58)

    def _stage_entry_prompt(self):
        """周常「赛程进度」页：返回可点的「小组赛」OCR 框；不在该页返回 None。

        周常球场按 F 打开的是赛程进度页（小组赛 → 冠军赛），它不是选球员界面，
        也不匹配任何球场提示模板；以前只等 _match_started() 的模板，连按 F/点提示
        把这页开了又关，最后报「未能开始排球比赛」。这里认到就点「小组赛」进入。
        """
        try:
            boxes = self.ocr(box=self.box_of_screen(*self.STAGE_PAGE_BOX)) or []
        except TaskDisabledException:
            raise
        except Exception:
            return None
        title = any(
            "赛程进度" in str(box.name) or "賽程進度" in str(box.name)
            for box in boxes
        )
        entry = next(
            (
                box
                for box in boxes
                if "小组赛" in str(box.name) or "小組賽" in str(box.name)
            ),
            None,
        )
        if not title and entry is None:
            return None
        return entry

    def _start_match_prompt(self) -> None:
        for _ in range(6):
            if self._check_weekly_completed("开始比赛"):
                return
            if self._match_started():
                return
            entry = self._stage_entry_prompt()
            if entry is not None:
                # 赛程进度页：点「小组赛」进入周赛，别再按 F（会把该页关掉）。
                self.log_info("周赛：赛程进度页，点击「小组赛」")
                self.operate_click(entry, after_sleep=2.0)
                if self.wait_until(self._match_started, time_out=10.0):
                    return
                continue
            # 开始比赛优先用 F，点击提示作为兜底。
            self.send_key("f", after_sleep=1.5)
            if self.wait_until(self._match_started, time_out=2.0):
                return
            if self._check_weekly_completed("开始比赛"):
                return
            if self._stage_entry_prompt() is not None:
                continue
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
        if self._check_weekly_completed("开始比赛"):
            return
        if not self._match_started():
            raise CannotFindException("未能开始排球比赛")

    def sleep_check(self):
        super().sleep_check()
        if self.check_monthly_card():
            self.handle_monthly_card()

    def _reset_camera_for_match(self) -> None:
        """连赛保留远视角，只重新下压镜头。清活力重入 auto_play 也沿用同一选择。"""
        self._camera_attempts = 0
        self._camera_ready = False
        self._next_camera_attempt = 0.0

    # ------------------------------------------------- upstream auto chase
    def auto_chase_enabled(self) -> bool:
        return self.config.get(self.CONF_MODE) in self.MODES and bool(
            self.config.get(self.CONF_AUTO_CHASE, True)
        )

    def repeat_receive_pass(self, interval: float) -> None:
        if self.send_key(self._receive_key, interval=interval, action_name="volleyball_hit"):
            self._receive_key = "k" if self._receive_key == "j" else "j"

    def prepare_overhead_view(self) -> bool:
        if not self._player_view_selected:
            self._player_view_selected = self.select_player_view()
        # 切换后右侧鼠标提示可能暂时消失。回到比赛画面就可以压镜头，
        # 不能因为提示缺失一直跳过移动，也不能在过场或结算页移动。
        self.next_frame()
        if not self._player_view_selected or not self.find_exit() or self.exit_is_set():
            return False
        if not self.move_mouse_relative(0, 4800):
            self.log_warning("排球下压镜头输入未成功")
            return False
        self.sleep(0.25)
        self.log_info("排球已发送下压镜头操作")
        return True

    def select_player_view(self) -> bool:
        self.next_frame()
        if self.exit_is_set() or not self.find_exit():
            return False
        # 主控和主控远共用鼠标图标，不能靠图标有无循环按 Z。
        items = self._ocr_items((0.25, 0.10, 1.0, 0.88))
        for item in items:
            text = "".join(str(item.name).split()).replace("（", "").replace("(", "")
            if "主控远" in text or "远视角" in text:
                self.log_info("排球已在远视角，保留当前视角")
                return True
        if self.exit_is_set():
            return False
        return self.send_key("z", after_sleep=0.5)

    def _adjust_match_camera(self) -> None:
        if self._camera_ready or self._camera_attempts >= 3 or not self.auto_chase_enabled():
            return
        if time.monotonic() < self._next_camera_attempt:
            return
        self._camera_attempts += 1
        if self._camera_attempts == 1:
            self.sleep(0.5)
        self._camera_ready = self.prepare_overhead_view()
        if not self._camera_ready:
            self._next_camera_attempt = time.monotonic() + 3
            self.log_warning(f"排球视角调整未完成（{self._camera_attempts}/3），继续落点搜索")

    def find_landing(self):
        return self.find_one(
            Labels.volleyball_land_mark,
            target_height=360,
            box=self.box_of_screen(0.2, 0, 0.8, 1, hcenter=True),
            threshold=0.78,
        )

    def landing_directions(self, mark):
        # 俯视时角色脚下的绿圈位于屏幕中心, 按落点大小留出停步范围。
        x, y = mark.center()
        dx, dy = x - self.width / 2, y - self.height / 2
        directions = set()
        if abs(dx) > mark.width:
            directions.add("d" if dx > 0 else "a")
        if abs(dy) > mark.height:
            directions.add("s" if dy > 0 else "w")
        return directions

    def track_landing(self) -> bool:
        mark = self.find_landing()
        if not mark:
            return False

        held = set()
        try:
            while mark:
                directions = self.landing_directions(mark)
                for key in held - directions:
                    self.send_key_up(key)
                    held.remove(key)
                if not directions:
                    self.repeat_receive_pass(interval=0.15)
                    break
                for key in directions - held:
                    self.send_key_down(key)
                    held.add(key)

                # 持续按住仍需移动的方向, 画面中断时及时松键。
                if self.executor.next_frame(time_out=0.15) is None:
                    break
                if not self.find_exit() or self.is_spike():
                    break
                mark = self.find_landing()
        finally:
            # 任务停止后 send_key_up 可能被 executor 的取消检查拦截。
            for key in held:
                self.executor.interaction.send_key_up(key)
        return True

    def _set_move_keys(self, desired: set[str]) -> None:
        for key in self._move_keys - desired:
            self.send_key_up(key)
        for key in desired - self._move_keys:
            self.send_key_down(key)
        self._move_keys = set(desired)

    def auto_play(self):
        self._reset_camera_for_match()
        self._receive_key = "j"
        skip_task = self.get_task_by_class(SkipDialogTask)
        in_game = True
        idle_since = None
        while True:
            self.next_frame()
            if self.find_exit():
                idle_since = None
                self._adjust_match_camera()
                if not in_game:
                    self._wc_next = False
                    self.round_progress = (self.round_progress[0] + 1, "回合开始")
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

                self.play_once()
            else:
                if in_game:
                    self.round_progress = (self.round_progress[0], "回合结束")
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

    def play_once(self):
        if self.auto_chase_enabled():
            if self.track_landing():
                return
        elif self.config.get(self.CONF_MODE) not in (self.MODE_EXP, self.MODE_AUTO):
            return
        self.repeat_receive_pass(interval=0.5)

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

    def _roster_ocr(self):
        """OCR 周赛选人面板，返回 (是否看到面板, Lv 标签列表, 主控标签列表)。"""
        try:
            box = self.box_of_screen(*self.ROSTER_PANEL_BOX, name="weekly_roster")
            items = self.ocr(box=box) or []
        except TaskDisabledException:
            raise
        except Exception:
            return False, [], []
        levels = []
        mains = []
        titled = False
        for item in items:
            name = str(item.name).replace(" ", "")
            if any(text in name for text in self.ROSTER_TITLE_TEXTS):
                titled = True
            if self.ROSTER_LEVEL_RE.search(name):
                levels.append(item)
            if any(tag in name for tag in self.ROSTER_MAIN_TAG):
                mains.append(item)
        return titled or bool(levels), levels, mains

    def _wait_roster_settled(self, time_out: float = 5.0) -> None:
        """等选人面板停稳：连续两次 OCR 到的 Lv 标签位置一致（列表不再滑动）。

        面板是滑入/滚动的窗口，动画期间头像位置一直在变，固定坐标点击会点在
        空处被吞掉；先等位置稳定再读位置。
        """
        deadline = time.time() + time_out
        previous = None
        while time.time() < deadline:
            if self.exit_is_set():
                return
            _panel, levels, _mains = self._roster_ocr()
            signature = tuple(
                (
                    round(item.center()[0] / self.width, 3),
                    round(item.center()[1] / self.height, 3),
                )
                for item in levels
            )
            if signature and signature == previous:
                return
            previous = signature
            self.sleep(0.3)

    def _weekly_player_candidates(self, levels, mains):
        """由 Lv 标签反推头像点击点；跳过已标「主控」的头像（点它不会换人）。"""
        tag_points = [
            (item.x + item.width / 2, item.y + item.height / 2) for item in mains
        ]
        ordered = sorted(
            levels,
            key=lambda b: (round(b.center()[1] / (self.height * 0.05)), b.center()[0]),
        )
        candidates = []
        for item in ordered:
            cx, cy = item.center()
            avatar_y = cy - self.height * self.ROSTER_AVATAR_OFFSET_Y
            if any(
                abs(tag_x - cx) < self.width * 0.045
                and 0 < avatar_y - tag_y < self.height * 0.16
                for tag_x, tag_y in tag_points
            ):
                continue
            candidates.append((cx / self.width, avatar_y / self.height))
        return candidates

    def _select_weekly_players(self) -> bool:
        """把两个周赛球员空位都选上，每次点击都确认空位真的减少。

        「选择参赛球员」是右上角会滑入/滚动的列表窗口（滑动窗口）：以前用固定
        坐标点击，常点在动画中的空处，或点到已选「主控」的头像（点了不换人），
        日志里就是反复「选择未确认，空位 2/2」。现在：先等面板停稳，再从当前帧
        OCR 每个头像的 Lv 标签反推头像位置并跳过「主控」，点一个确认一个、失败
        就重新读位置换下一个；OCR 读不到时才退回旧的固定点位（并排除已试过的）。
        """
        operations = self.load_recorded_operations()
        recorded = [
            (float(operation["x"]), float(operation["y"]))
            for operation in operations
            if operation.get("type") == "click"
        ][:2]
        fallback: list[tuple[float, float]] = []
        for point in recorded + list(self.WC_PLAYER_FALLBACKS):
            if not (0.0 <= point[0] <= 1.0 and 0.0 <= point[1] <= 1.0):
                continue
            if any(
                abs(point[0] - seen[0]) < 0.03
                and abs(point[1] - seen[1]) < 0.03
                for seen in fallback
            ):
                continue
            fallback.append(point)

        def near(point, seen):
            return any(
                abs(point[0] - other[0]) < 0.03 and abs(point[1] - other[1]) < 0.03
                for other in seen
            )

        for index in range(1, 3):
            before = self._empty_player_count()
            if before <= 0:
                break
            tried: list[tuple[float, float]] = []
            selected = False
            for attempt in range(1, self.ROSTER_MAX_CLICKS + 1):
                if self.exit_is_set():
                    return False
                self._wait_roster_settled()
                _has_panel, levels, mains = self._roster_ocr()
                if levels:
                    candidates = self._weekly_player_candidates(levels, mains)
                else:
                    candidates = list(fallback)
                point = next(
                    (item for item in candidates if not near(item, tried)), None
                )
                if point is None:
                    break
                tried.append(point)
                x, y = point
                self.log_info(
                    f"选择周赛球员 {index}（第 {attempt} 次：{x:.3f}, {y:.3f}）"
                )
                self.operate_click(
                    x,
                    y,
                    down_time=self.ROSTER_CLICK_DOWN,
                    after_sleep=1.2,
                )
                self.sleep(0.4)
                after = self._empty_player_count()
                if after < before:
                    selected = True
                    break
                self.log_warning(
                    f"周赛球员 {index} 选择未确认，空位 {after}/{before}"
                )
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
                        # The roster panel slides in; clicking a character
                        # immediately after opening it lands before the cards
                        # are interactive and leaves the slot empty.
                        self.log_info("打开选人面板，选择周赛球员")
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
                    if time.time() - self._wc_complete_checked_at >= 1.5:
                        self._wc_complete_checked_at = time.time()
                        if self._check_weekly_completed("对局结束"):
                            return acted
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
