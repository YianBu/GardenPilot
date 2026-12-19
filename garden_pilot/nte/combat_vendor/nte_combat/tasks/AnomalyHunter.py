import re
import unicodedata
from difflib import SequenceMatcher

import cv2
import numpy as np

from gpcore import Box, WaitFailedException

from nte_combat.combat.BaseCombatTask import BaseCombatTask, TeamSurvivalStatus
from nte_combat.Labels import Labels
from nte_combat.tasks.BaseNTETask import BaseNTETask
from nte_combat.tasks.BaseStaminaTask import BaseStaminaTask
from nte_combat.ui.icons import task_icon


class _KeepRewardDungeonError(RuntimeError):
    pass


def normalize_hunter_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"[\s·.,，。:：\-_/]+", "", normalized)


def hunter_text_match_score(text: str, target: str) -> float:
    """Score OCR text against a boss name, tolerating one misread character."""
    candidate = normalize_hunter_text(text)
    wanted = normalize_hunter_text(target)
    if not candidate or not wanted:
        return 0.0
    if candidate == wanted:
        return 1.0
    if wanted in candidate or candidate in wanted:
        return min(len(candidate), len(wanted)) / max(len(candidate), len(wanted))
    return SequenceMatcher(None, candidate, wanted).ratio()


def pick_hunter_target_row(ocr_boxes, target: str, threshold: float = 0.5):
    """Return the OCR row box whose text best matches *target*."""
    rows: list[list] = []
    for box in sorted(ocr_boxes or [], key=lambda item: (item.y, item.x)):
        raw = normalize_hunter_text(getattr(box, "name", ""))
        text = "".join(re.findall(r"[\u4e00-\u9fff]+", raw))
        if not text:
            continue
        for row in rows:
            row_box, row_text = row
            overlap = min(
                row_box.y + row_box.height, box.y + box.height
            ) - max(row_box.y, box.y)
            if overlap >= 0.45 * min(row_box.height, box.height):
                x1 = min(row_box.x, box.x)
                y1 = min(row_box.y, box.y)
                x2 = max(row_box.x + row_box.width, box.x + box.width)
                y2 = max(row_box.y + row_box.height, box.y + box.height)
                merged = f"{row_text}{text}" if box.x >= row_box.x else f"{text}{row_text}"
                row[0] = Box(x1, y1, x2 - x1, y2 - y1, confidence=box.confidence, name=merged)
                row[1] = merged
                break
        else:
            rows.append([box, text])

    best_box = None
    best_score = 0.0
    for row_box, row_text in rows:
        score = hunter_text_match_score(row_text, target)
        if score > best_score:
            best_score = score
            best_box = row_box
    if best_score < threshold:
        return None
    return best_box


def pick_hunter_action_button(buttons, name_box, tolerance: float):
    """Choose the travel button on the same row as the matched boss name."""
    target_y = name_box.y + name_box.height / 2
    best = None
    best_distance = tolerance
    for button in buttons or []:
        center_y = button.y + button.height / 2
        distance = abs(center_y - target_y)
        if distance <= best_distance:
            best = button
            best_distance = distance
    return best


class AnomalyHunter(BaseStaminaTask, BaseCombatTask):
    # --- 配置项键名 ---
    CONF_HUNTER_TARGET = "追猎目标"
    CONF_KEEP_DUNGEON = "领奖失败时留在副本"

    # --- 追猎目标选项 ---
    TARGET_SOUND_KING = "音霸魔王"
    TARGET_HEADLESS_RIDER = "无首铁驭"
    TARGET_SERENITY = "塞润尼缇"
    TARGET_BLACK_BOOK = "黑之书"
    TARGET_SEA_PRISONER = "海囚"
    TARGET_NEST_BIRD = "围巢鸟"
    TARGET_SPOTTED_BUTTERFLY = "斑蝶"

    WALK_METHOD = {
        TARGET_HEADLESS_RIDER: [["w", 0.5], ["w", "d"]],
        TARGET_SPOTTED_BUTTERFLY: [["s"]],
    }

    HUNTER_TARGETS = [
        TARGET_SOUND_KING,
        TARGET_HEADLESS_RIDER,
        TARGET_SERENITY,
        TARGET_BLACK_BOOK,
        TARGET_SEA_PRISONER,
        TARGET_NEST_BIRD,
        TARGET_SPOTTED_BUTTERFLY,
    ]

    DEFAULT_TREASURE_FEATURES = [
        Labels.boss_treasure,
    ]
    BOSS_TREASURE_THRESHOLD = 0.7
    BOSS_TREASURE_ONCE_SEARCH_TIME = 2
    BOSS_TREASURE_WALK_TIMEOUT = 15

    TASK_COST = 60
    MAX_CONSECUTIVE_FAILURES = 3
    HUNTER_TRAVEL_X = 0.867
    HUNTER_NAME_REGION = (0.22, 0.20, 0.50, 0.94)
    HUNTER_ACTION_REGION = (0.78, 0.20, 0.99, 0.95)
    HUNTER_LIST_REGION = (0.22, 0.21, 0.95, 0.89)
    HUNTER_SCROLL_X = 0.5
    HUNTER_SCROLL_Y = 0.5
    HUNTER_SCROLL_STEP = -8
    HUNTER_SCROLL_UP_STEP = 8
    HUNTER_MAX_SCROLLS = 16
    HUNTER_LIST_READY_TIMEOUT = 6.0
    HUNTER_SCROLL_CHANGE_TIMEOUT = 1.5
    HUNTER_SCROLL_SETTLE_TIMEOUT = 2.5
    HUNTER_SCROLL_SETTLE_STEP = 0.18
    HUNTER_STATIC_MAE = 1.0
    HUNTER_BUTTON_THRESHOLD = 0.62
    HUNTER_NAME_MATCH_THRESHOLD = 0.5
    HUNTER_ACTION_Y_TOLERANCE = 0.09
    HUNTER_NAME_TO_BUTTON_OFFSET = 0.026

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "异象追猎"
        self.description = "自动进行异象追猎任务"
        self.icon = task_icon("anomaly_hunt")
        self.group_name = "体力本"
        self.group_icon = task_icon("stam")
        self.setup_config(self)

    @classmethod
    def setup_config(cls, instance: "BaseNTETask", daily=False):
        """初始化异象追猎配置。"""
        if daily:
            cls.setup_daily_stamina_config(instance, reward_cost=cls.TASK_COST)
            
        instance.default_config.update(
            {
                cls.CONF_HUNTER_TARGET: cls.TARGET_SOUND_KING,
            }
        )

        instance.config_type.update(
            {
                cls.CONF_HUNTER_TARGET: {
                    "type": "drop_down",
                    "options": cls.HUNTER_TARGETS,
                }
            }
        )
        if not daily:
            instance.add_claim_reward_count_config()
            instance.default_config[cls.CONF_KEEP_DUNGEON] = False
            instance.config_description[cls.CONF_KEEP_DUNGEON] = "领奖失败时停留在副本并通知"

    def run(self):
        super().run()
        exit_anomaly = True
        try:
            self.do_run()
        except _KeepRewardDungeonError:
            exit_anomaly = False
            raise
        finally:
            if exit_anomaly:
                self.exit_anomaly()

    def do_run(self) -> bool | None:
        target = self.normalize_target(
            self.config.get(self.CONF_HUNTER_TARGET, self.TARGET_SOUND_KING)
        )
        target_idx = self.get_target_idx(target)
        self.info_set("追猎目标", target)
        self.log_info(f"开始异象追猎任务: {target}, 目标索引: {target_idx}")

        self.ensure_main()
        stamina_target = self.resolve_stamina_target()
        if stamina_target == 0:
            return None

        self.open_hunter_page()

        self.sleep(0.5)

        stamina = self.get_stamina()

        if stamina < self.TASK_COST:
            self.log_warning("体力不足，退出异象追猎任务", notify=True)
            return False

        stamina_units = stamina // self.TASK_COST
        if stamina_target is not None:
            target_units = (stamina_target + self.TASK_COST - 1) // self.TASK_COST
            stamina_units = min(stamina_units, target_units)
            self.info_set("体力消耗目标", stamina_target)
        reward_count = self.config.get(self.CONF_CLAIM_REWARD_COUNT, 0)
        if reward_count > 0:
            stamina_units = min(stamina_units, reward_count)

        if stamina_units <= 0:
            self.log_warning("没有可执行的异象追猎目标，退出任务", notify=True)
            return False

        self.info_set("计划次数", stamina_units)
        success_count = 0
        failed_count = 0
        consecutive_failures = 0
        attempt_count = 0
        ret = True
        while success_count < stamina_units:
            attempt_count += 1
            self.info_set("当前目标", target)
            self.info_set("当前次数", f"{success_count + 1} / {stamina_units}")
            self.info_set("尝试次数", attempt_count)
            self.log_info(f"准备挑战异象追猎目标: {target}")

            self.start_hunter_attempt(target, target_idx, reopen_page=attempt_count > 1)
            self.wait_in_team(settle_time=0.25)

            if self.do_combat_and_claim():
                success_count += 1
                consecutive_failures = 0
            else:
                failed_count += 1
                consecutive_failures += 1
                self.log_warning(
                    f"异象追猎连续失败 {consecutive_failures}/{self.MAX_CONSECUTIVE_FAILURES}"
                )

            self.exit_anomaly()

            if consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                self.log_warning("连续失败已达上限，将传送最近的电话亭传送点", notify=True)
                ret = False
                break

        self.log_info("异象追猎任务完成，尝试传送到最近的电话亭")
        self.sleep(0.5)
        self.click_nearest_map_teleport()
        self.sleep(0.5)
        self.ensure_main()
        self.log_warning(
            f"异象追猎执行结果: 成功次数: {success_count},"
            f"失败次数: {failed_count}，共计消耗体力: {success_count * self.TASK_COST}"
        )
        return ret

    def start_hunter_attempt(self, target: str, target_idx: int, reopen_page=False):
        if reopen_page:
            self.open_hunter_page()
        self.travel_to_hunter_target(target, target_idx)
        self.enter_hunter(target)

    def open_hunter_page(self):
        self.ensure_main()
        self.log_info("打开F1面板并切换至异象追猎页签")
        self.open_f1_domain()
        self.sleep(0.5)
        self.operate_click(*self.pos.panels.f1.domain.hunter)
        self.sleep(0.5)

    def normalize_target(self, target: str) -> str:
        if target not in self.HUNTER_TARGETS:
            self.log_warning(f"未知追猎目标: {target}，默认执行第一个目标")
            return self.TARGET_SOUND_KING
        return target

    def get_target_idx(self, target: str):
        target = self.normalize_target(target)
        return self.HUNTER_TARGETS.index(target)

    def travel_to_hunter_target(self, target: str, target_idx: int):
        self.log_info(f"正在选择第 {target_idx} 个异象追猎目标并前往传送: {target}")
        button = self.locate_hunter_target_button(target)
        if button is None:
            visible = self._hunter_visible_names() or "未识别到"
            raise WaitFailedException(
                f"异象追猎列表中没有找到目标: {target}（当前可见: {visible}）"
            )
        _, button_y = button.center()
        self.log_info(f"找到异象追猎目标 {target} 的前往按钮: Y={button_y}/{self.height}")
        self.operate_click(self.HUNTER_TRAVEL_X, button_y / max(1, self.height))
        self.click_traval_button(find_time_out=30)
        self.wait_in_team(time_out=300)

    def _hunter_name_box(self) -> Box:
        return self.box_of_screen(*self.HUNTER_NAME_REGION)

    def _hunter_action_box(self) -> Box:
        return self.box_of_screen(*self.HUNTER_ACTION_REGION)

    def _hunter_list_box(self) -> Box:
        return self.box_of_screen(*self.HUNTER_LIST_REGION)

    def _recognize_hunter_rows(self):
        return self.ocr(box=self._hunter_name_box()) or []

    def _hunter_target_visible(self, rows) -> bool:
        return any(
            hunter_text_match_score(getattr(box, "name", ""), target)
            >= self.HUNTER_NAME_MATCH_THRESHOLD
            for box in rows
            for target in self.HUNTER_TARGETS
        )

    def _hunter_visible_names(self) -> str:
        names = []
        for box in self._recognize_hunter_rows():
            raw = normalize_hunter_text(getattr(box, "name", ""))
            name = "".join(re.findall(r"[\u4e00-\u9fff]+", raw))
            if name and name not in names:
                names.append(name)
        return "、".join(names)

    def _hunter_action_buttons(self):
        try:
            buttons = self.find_feature(
                Labels.teleport,
                box=self._hunter_action_box(),
                threshold=self.HUNTER_BUTTON_THRESHOLD,
                limit=0,
            )
        except Exception:
            return []
        return list(buttons or [])

    def find_hunter_target_button(self, target: str, ocr_boxes=None) -> Box | None:
        if ocr_boxes is None:
            ocr_boxes = self._recognize_hunter_rows()
        name_box = pick_hunter_target_row(
            ocr_boxes, target, self.HUNTER_NAME_MATCH_THRESHOLD
        )
        if name_box is None:
            return None
        button = pick_hunter_action_button(
            self._hunter_action_buttons(),
            name_box,
            self.height * self.HUNTER_ACTION_Y_TOLERANCE,
        )
        if button is not None:
            return button
        center_y = name_box.y + name_box.height / 2
        if self.height * 0.24 <= center_y <= self.height * 0.86:
            button_y = center_y - self.height * self.HUNTER_NAME_TO_BUTTON_OFFSET
            half = max(8, round(self.height * 0.02))
            return Box(
                round(self.HUNTER_TRAVEL_X * self.width),
                round(button_y - half),
                max(16, round(self.width * 0.08)),
                half * 2,
                name=f"hunter_travel_fallback_{target}",
            )
        return None

    def _hunter_list_sample(self, snap_box: Box, frame=None):
        frame = self.frame if frame is None else frame
        if frame is None:
            return None
        crop = snap_box.crop_frame(frame)
        if crop is None or crop.size == 0:
            return None
        small = cv2.resize(crop, (80, 40), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
        return gray.astype(np.float32)

    def _hunter_sample_static(self, previous, current) -> bool:
        if previous is None or current is None or previous.shape != current.shape:
            return False
        return float(np.abs(previous - current).mean()) <= self.HUNTER_STATIC_MAE

    def _scroll_hunter_list_once(self, count: int) -> bool:
        snap_box = self._hunter_list_box()
        before = self._hunter_list_sample(snap_box)
        if before is None:
            return False
        self.operate(
            lambda: self.scroll_relative(
                self.HUNTER_SCROLL_X, self.HUNTER_SCROLL_Y, count
            ),
            block=True,
            restore_cursor=False,
        )
        timer = self.clock.timer(timeout=self.HUNTER_SCROLL_CHANGE_TIMEOUT)
        changed = False
        while not timer.expired():
            self.sleep(0.15)
            current = self._hunter_list_sample(snap_box)
            if not self._hunter_sample_static(before, current):
                changed = True
                break
        if not changed:
            return False
        previous = self._hunter_list_sample(snap_box)
        stable = 0
        settle_timer = self.clock.timer(timeout=self.HUNTER_SCROLL_SETTLE_TIMEOUT)
        while not settle_timer.expired():
            self.sleep(self.HUNTER_SCROLL_SETTLE_STEP)
            current = self._hunter_list_sample(snap_box)
            if self._hunter_sample_static(previous, current):
                stable += 1
                if stable >= 2:
                    break
            else:
                stable = 0
                previous = current
        return True

    def _scroll_hunter_list(self, count: int) -> bool:
        if self._scroll_hunter_list_once(count):
            return True
        retry_count = int(count * 1.5) if count else count
        return self._scroll_hunter_list_once(retry_count or count)

    def _reset_hunter_list_scroll(self):
        for _ in range(self.HUNTER_MAX_SCROLLS):
            if not self._scroll_hunter_list(self.HUNTER_SCROLL_UP_STEP):
                return

    def locate_hunter_target_button(self, target: str) -> Box | None:
        timer = self.clock.timer(timeout=self.HUNTER_LIST_READY_TIMEOUT)
        while True:
            rows = self._recognize_hunter_rows()
            if self._hunter_target_visible(rows):
                break
            if timer.expired():
                break
            self.sleep(0.25)

        self._reset_hunter_list_scroll()
        for step in range(self.HUNTER_MAX_SCROLLS + 1):
            button = self.find_hunter_target_button(target)
            if button is not None:
                return button
            if step >= self.HUNTER_MAX_SCROLLS:
                break
            if not self._scroll_hunter_list(self.HUNTER_SCROLL_STEP):
                break
        return self.find_hunter_target_button(target)

    def enter_hunter(self, target: str):
        self.sleep(3)
        self.walk_until_interac_or_combat(script=self.WALK_METHOD.get(target, ["w"]))
        if self.is_in_team() and self.find_interac():
            self.wait_until(
                lambda: not self.is_in_team(),
                pre_action=lambda: self.send_interac(handle_claim=False),
                time_out=5,
                raise_if_not_found=False,
            )

    def walk_until_interac_or_combat(
        self, script=[["w"]], time_out=10, run=False, raise_if_not_found=False
    ):
        def cond():
            return self.find_interac() or self.in_combat()

        if cond():
            return True
        direction = script[-1]
        ret = False
        try:
            self.middle_click(after_sleep=0.2)
            for step in script[:-1]:
                key = step[0]
                down_time = step[1]
                if isinstance(key, str) and isinstance(down_time, float):
                    self.send_key(key, down_time=down_time)
                    self.sleep(0.1)
            for key in direction:
                self.send_key_down(key)
            if run:
                self.sleep(0.1)
                self.send_key("lshift")
            ret = bool(
                self.wait_until(
                    cond,
                    time_out=time_out,
                    raise_if_not_found=raise_if_not_found,
                )
            )
        finally:
            for key in direction:
                self.send_key_up(key)
        return ret

    def find_boss_treasure(self):
        for feature_name in self.DEFAULT_TREASURE_FEATURES:
            mat = self.get_feature_by_name(feature_name).mat
            mat = cv2.cvtColor(mat, cv2.COLOR_BGR2GRAY)
            mat_h, mat_w = mat.shape[:2]
            start_scale = 1.0
            template = mat
            for scale in np.arange(start_scale, 0.8, -0.1):
                if scale < start_scale:
                    template = cv2.resize(
                        mat,
                        (int(mat_w * scale), int(mat_h * scale)),
                        interpolation=cv2.INTER_NEAREST,
                    )
                if result := self.find_one(
                    feature_name=feature_name,
                    template=template,
                    box=self.pos.screen.main_viewport.to_box(),
                    threshold=self.BOSS_TREASURE_THRESHOLD,
                    frame_processor=lambda frame: cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY),
                ):
                    return result

    def rotate_and_find_treasure(self):
        return self.rotate_and_find(self.find_boss_treasure, self.is_boss)

    def walk_to_boss_treasure(self):
        if self.rotate_and_find_treasure():
            self.log_warning("前往BOSS宝箱中")
            if self.walk_to_box(
                self.find_boss_treasure,
                time_out=self.BOSS_TREASURE_WALK_TIMEOUT,
                end_condition=self.find_interac,
                y_offset=0.1,
                x_threshold=0.15,
            ):
                return True
            self.log_warning("前往BOSS宝箱超时, 判定为失败")
        return False

    def is_claim_btn_ready(self):
        return self.find_confirm(
            box=self.pos.screen.main_viewport.to_box(),
            threshold=0.7,
        )

    def exit_reward_interaction(self):
        self.send_key("esc")
        self.sleep(1)
        self.operate_click(0.609, 0.659, after_sleep=2)

    def do_combat_and_claim(self):
        self.log_info("战斗前检查是否有上次未领取的BOSS宝箱")
        if self.rotate_and_find_treasure():
            self.log_info("发现BOSS宝箱, 跳过战斗")
        else:
            self.log_info("未发现BOSS宝箱, 调用战斗模块")
            if self.walk_until_combat(run=True, delay=1):
                if self.combat_once(retarget_turn=False) is TeamSurvivalStatus.WIPED:
                    self.log_warning("检测到团灭")
                    self.operate_click(0.5008, 0.7757)
                    self.wait_in_team(time_out=60)
                    return False
            else:
                return False

        self.log_info("调用领取BOSS宝箱模块")

        if not self.walk_to_boss_treasure():
            return self._handle_claim_failure()

        self.log_info("正在领取交互中")

        if self.wait_until(
            self.is_claim_btn_ready,
            pre_action=lambda: self.send_interac(handle_claim=False),
            raise_if_not_found=False,
            time_out=5,
        ):
            self.log_info("发现奖励领取页面，领取奖励")
            if self.wait_until(
                self.is_in_team,
                pre_action=lambda: self.operate_click(0.609, 0.659, after_sleep=2),
            ):
                return True
        return self._handle_claim_failure()

    def _handle_claim_failure(self):
        if not self.config.get(self.CONF_KEEP_DUNGEON):
            return
        raise _KeepRewardDungeonError("领奖失败已留在当前副本, 请确认并手动领取")
