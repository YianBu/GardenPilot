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
        self.prepare_match()
        return self.auto_play()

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
            self.log_info("已在排球场入口，直接开始比赛")
            self._start_match_prompt()
            return

        self.log_info("赛前导航：ESC → 都市大亨 → 都市闲趣 → 排球之星 → 周常联赛 → 传送")
        self._goto_city_tycoon()
        self._goto_city_fun()
        self._goto_volleyball_tile()
        self._goto_weekly_match()
        self._goto_court()
        self._start_match_prompt()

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

    def _goto_city_tycoon(self) -> None:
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

    def auto_play(self):
        self._play_count = 0
        skip_task = self.get_task_by_class(SkipDialogTask)
        switch_key = False
        key = "j"
        in_game = True
        while True:
            if self.find_exit():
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

                key, switch_key = self.play_once(key, switch_key)
            else:
                if in_game:
                    self.log_info("round end")
                in_game = False
                self.handle_match_end()
                skip_task.check_skip()
            self.sleep(0.1)

    def play_once(self, key, switch_key):
        match (
            self.config.get(self.CONF_MODE),
            self.config.get(self.CONF_REPEAT_RECEIVE_PASS, False),
        ):
            case (self.MODE_EXP | self.MODE_AUTO, _) | (self.MODE_WC, True):
                if self._play_count >= 4:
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

    def handle_match_end(self):
        match self.config.get(self.CONF_MODE):
            case self.MODE_EXP:
                if box := self.find_one(Labels.volleyball_restart):
                    self.operate_click(box, after_sleep=0.5)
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
            case self.MODE_WC:
                if box := self.find_one(Labels.volleyball_wc_next):
                    self._wc_next = True
                    self.operate_click(box, after_sleep=0.5)
                elif wc_start := self.find_one(
                    Labels.volleyball_wc_start, horizontal_variance=0.05, vertical_variance=0.05
                ):
                    if empty_player := self.find_one(Labels.volleyball_empty_player):
                        self.operate_click(empty_player, after_sleep=1)
                        record_instruction = RECORD_INS if self.is_chinese() else EN_RECORD_INS
                        self.record_or_replay_operations(
                            2, instruction_text=record_instruction, include_scroll=False
                        )
                        self.sleep(1)
                    # 选球员界面是普通 UI 按钮，仍用点击开始比赛；
                    # 球场入口的“开始比赛”提示才用 F。
                    self.operate_click(wc_start, after_sleep=0.5)
                elif self._wc_next:
                    self.click(0.9859, 0.9764, interval=1)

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
