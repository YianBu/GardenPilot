import math
import re
import time
import json
import os
from dataclasses import dataclass
from enum import Enum

import cv2
import numpy as np
from gpcore import Box, CannotFindException, TaskDisabledException, WaitFailedException

from nte_combat import text_white_color
from nte_combat.Labels import Labels
from nte_combat.tasks.BaseNTETask import BaseNTETask
from nte_combat.tasks.flow.scene_flow import SceneReplan, StepFailure, StepPolicy
from nte_combat.tasks.NTEOneTimeTask import NTEOneTimeTask
from nte_combat.ui.icons import task_icon
from nte_combat.utils import image_utils as iu
from garden_pilot.paths import LOG_DIR


@dataclass
class FishingSession:
    awaiting_result_round: int | None = None
    interrupted_control_round: int | None = None


class NavigationTrace:
    """Append-only JSONL trace of one fishing navigation run."""

    def __init__(self, label: str = "fishing") -> None:
        self.started = time.time()
        self.handle = None
        self.path = None
        try:
            folder = LOG_DIR / "fishing_nav"
            folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.path = folder / f"{label}-{stamp}-{os.getpid()}.jsonl"
            self.handle = self.path.open("a", encoding="utf-8")
        except Exception:
            self.handle = None

    def event(self, kind: str, **fields) -> None:
        if self.handle is None:
            return
        payload = {"type": kind, "t": round(time.time() - self.started, 3)}
        for key, value in fields.items():
            if isinstance(value, (int, float, str, bool)) or value is None:
                payload[key] = value
            else:
                payload[key] = str(value)
        try:
            self.handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.handle.flush()
        except Exception:
            pass

    def close(self, **fields) -> None:
        self.event("end", **fields)
        try:
            if self.handle is not None:
                self.handle.close()
        except Exception:
            pass


class FishingTask(NTEOneTimeTask, BaseNTETask):
    CONF_CONTROL_MODE = "控条模式"
    CONF_TAP_MULTIPLIER = "点按时长倍率"
    CONF_AUTO_BUY_BAIT = "自动补饵卖鱼"

    MODE_HOLD = "长按"
    MODE_TAP = "点按"

    ENTER_SCENE_TIMEOUT = 5
    MENU_ACTION_TIMEOUT = 10
    RETURN_READY_TIMEOUT = 60
    CONTROL_TIMEOUT = 30
    STALLED_BAIT_SECONDS = 5
    BAR_CONFIRM_SECONDS = 0.25
    MAX_SELL_BATCHES = 40

    class FishingStep(Enum):
        ENTER = "enter"
        CAST = "cast"
        WAIT_BITE = "wait_bite"
        CONTROL = "control"
        RESULT = "result"
        OPEN_SELL = "open_sell"
        SELL = "sell"
        FISH_HOLD = "fish_hold"
        OPEN_BAIT = "open_bait"
        BUY_BAIT = "buy_bait"
        CONFIRM_BAIT = "confirm_bait"
        RESULT_CLOSE = "result_close"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动钓鱼"
        self.description = "自动进入钓鱼区、跟随追踪图标到钓点并完成多轮钓鱼"
        self.icon = task_icon("fish")
        self.group_name = "都市闲趣"
        self.group_icon = task_icon("city_fun")
        self.add_rounds_config()
        self.default_config.update(
            {
                self.CONF_CONTROL_MODE: self.MODE_HOLD,
                self.CONF_TAP_MULTIPLIER: 1.0,
                self.CONF_AUTO_BUY_BAIT: True,
            }
        )
        self.config_description.update(
            {
                self.CONF_CONTROL_MODE: f"{self.MODE_HOLD}：平滑流畅, 易过冲\n"
                f"{self.MODE_TAP}: 安全较慢, 防过冲",
                self.CONF_TAP_MULTIPLIER: "点按模式专用。用于微调每次按键的持续时间",
                self.CONF_AUTO_BUY_BAIT: "抛竿失败时，补充默认鱼饵并出售鱼获后重试",
            }
        )
        self.config_type.update(
            {
                self.CONF_CONTROL_MODE: {
                    "type": "drop_down",
                    "options": [self.MODE_HOLD, self.MODE_TAP],
                    "sub_configs": {
                        self.MODE_TAP: self.CONF_TAP_MULTIPLIER,
                    },
                },
            }
        )
        self._morph_kernel = np.ones((3, 3), dtype=np.uint8)
        self._last_direction = None
        self._bar_active_key = None
        self._bar_candidate_since = None
        self._fishing_session: FishingSession | None = None
        self.add_exit_after_config()
        self._configure_scene_flow()

    def _configure_scene_flow(self):
        flow = self.scene_flow
        step = self.FishingStep
        return_to_ready = flow.transition(
            lambda: self.send_key("esc"),
            interval=2,
            timeout=self.RETURN_READY_TIMEOUT,
        )
        flow.guard(step.ENTER, self.is_in_team, self._enter_fishing_from_interaction, priority=100)
        flow.guard(
            step.RESULT_CLOSE,
            self._catch_result_visible,
            lambda: self._close_catch_result(count=True),
            priority=200,
        )
        flow.step(
            step.CAST,
            self.is_ready_to_cast,
            self._cast,
            next=(step.CAST, step.WAIT_BITE, step.CONTROL, step.RESULT),
            policy=StepPolicy(max_attempts=4, interval=2),
            on_failure=self._route_cast_failure,
        )
        flow.step(
            step.WAIT_BITE,
            self.is_waiting_bite,
            self._wait_bite,
            next=(step.WAIT_BITE, step.CONTROL, step.RESULT, step.CAST),
            policy=StepPolicy(interval=2),
        )
        flow.step(
            step.CONTROL,
            self.is_playing_fish,
            self._control,
            next=(step.CONTROL, step.RESULT, step.CAST),
            policy=StepPolicy(max_attempts=1),
            on_failure=self._route_control_failure,
        )
        flow.step(
            step.RESULT,
            self.has_success_overlay,
            self._collect_result,
            next=(step.CAST,),
        )
        flow.step(
            step.OPEN_SELL,
            self.is_ready_to_cast,
            self._open_sell_menu,
            next=(step.SELL,),
            policy=StepPolicy(max_attempts=3, interval=2),
            on_failure=self._route_restock_failure,
        )
        flow.step(
            step.SELL,
            self.is_sell_menu,
            self._sell,
            next=(step.FISH_HOLD,),
            policy=StepPolicy(max_attempts=3, interval=2),
            on_failure=self._route_restock_failure,
        )
        flow.step(
            step.FISH_HOLD,
            self.is_fish_hold,
            self._close_fish_hold,
            next=(step.OPEN_BAIT,),
            policy=StepPolicy(max_attempts=3, interval=2),
            transition=return_to_ready,
            on_failure=self._route_restock_failure,
        )
        flow.step(
            step.OPEN_BAIT,
            self.is_ready_to_cast,
            self._open_bait_menu,
            next=(step.BUY_BAIT, step.CAST),
            policy=StepPolicy(max_attempts=3, interval=2),
            on_failure=self._route_restock_failure,
        )
        flow.step(
            step.BUY_BAIT,
            self.is_bait_shop,
            self._buy_bait,
            next=(step.CONFIRM_BAIT,),
            policy=StepPolicy(max_attempts=3, interval=2),
            transition=return_to_ready,
            on_failure=self._route_restock_failure,
        )
        flow.step(
            step.CONFIRM_BAIT,
            self.is_ready_to_cast,
            self._confirm_bait,
            next=(step.CAST,),
            policy=StepPolicy(max_attempts=3, interval=2),
            on_failure=self._route_restock_failure,
        )
        flow.recovery(self._recover_fishing_scene, interval=2, max_attempts=180, timeout=360)

    def run(self):
        super().run()
        try:
            self.reset_runtime_state()
            self._publish_config_info()
            self.prepare_fishing_spot()
            self._run_fishing_flow()
            for _ in range(self.MAX_SELL_BATCHES):
                stamina = self._sell_and_check_stamina()
                if stamina is None:
                    self.log_warning("卖鱼后没有读到体力，结束任务")
                    break
                if stamina <= 0:
                    self.log_info("体力已清空（0/700），钓鱼结束")
                    break
                self.log_info(f"体力还剩 {stamina}，继续下一批钓鱼")
                self.sleep(1.0)
                self._run_fishing_flow()
            else:
                self.log_warning("卖鱼批次达到上限，结束任务")
            return True
        except TaskDisabledException:
            raise
        except Exception as e:
            self.screenshot("fishing_unexpected_exception")
            self.log_error("FishingTask error", e)
            raise

    # ------------------------------------------------------------ pre-match
    def prepare_fishing_spot(self) -> None:
        """Navigate from the open world to the fishing spot before casting.

        Teleport/loading times vary, so every stage waits for a visual anchor
        instead of sleeping for a fixed duration.
        """
        if self._fishing_prep_panel_visible():
            # 人已经站在钓点，准备好界面开着：直接点开始钓鱼。
            self.log_info("已在钓鱼准备界面，直接点击开始钓鱼")
            self._click_start_fishing()
            self.sleep(1.5)
            return
        if self._fishing_interface_visible():
            self.log_info("已在钓鱼点或钓鱼界面，跳过赛前导航")
            return
        if self.find_exit():
            # 排球任务跑完可能还停在排球/异环场景，先退回大世界再导航。
            # 必须放在钓鱼界面检测之后：钓鱼界面左上角也可能匹配到 exit 图标。
            self.log_info("检测到还在排球/异环场景，先退出到大世界")
            self.exit_anomaly()

        self.log_info(
            "赛前导航：ESC → 都市大亨 → 都市闲趣 → 粉爪大劫案 → 电话亭 → 传送"
            " → M 地图 → 钓鱼点 → 追踪 → 时间系统调到夜晚"
        )
        try:
            if not self.is_in_team():
                # Do not send ESC here: a fishing prep/menu panel may look
                # like an unknown screen and ESC would leave the fishing spot.
                self.ensure_main(esc=False, time_out=60)
            self._goto_city_tycoon()
            self._goto_city_fun()
            self._goto_pink_paw_heist()
            self._select_phone_booth()
            self._teleport_to_phone_booth()
            self._open_map_and_track()
            self._set_night_time()
            self._follow_fishing_track()
        except Exception as error:  # noqa: BLE001 - surface a clear navigation error
            self.log_error(f"钓鱼赛前导航失败：{error}")
            try:
                # Never send ESC here: the user may already be on a fishing
                # screen that the world detector does not understand.
                self.ensure_main(esc=False, time_out=10)
            except Exception:
                pass
            raise

    # -------------------------------------------------------------- night time
    @staticmethod
    def _clock_minutes(text: str):
        values = []
        for hour, minute in re.findall(r"(\d{1,2})[:：](\d{2})", text):
            hour, minute = int(hour), int(minute)
            if hour <= 24 and minute <= 59:
                values.append((hour % 24) * 60 + minute)
        return values

    @staticmethod
    def _is_night_clock(minutes) -> bool:
        return minutes is not None and (minutes >= 19 * 60 or minutes < 2 * 60)

    def _read_time_preview(self):
        """读取时间面板上的“当前 > 目标”时间，返回分钟数列表。"""
        try:
            results = self.ocr(
                0.425, 0.45, 0.59, 0.505, match=re.compile(r"\d{1,2}[:：]\d{2}")
            )
        except TaskDisabledException:
            raise
        except Exception:
            return []
        values = []
        for item in results or []:
            values.extend(self._clock_minutes(item.name))
        return values

    def _find_time_knob(self):
        """找时间圆盘上的黄色滑块。"""
        frame = self.frame
        if frame is None:
            return None
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(
            hsv, np.array((18, 140, 170), np.uint8), np.array((40, 255, 255), np.uint8)
        )
        count, _, stats, centroids = cv2.connectedComponentsWithStats(yellow, 8)
        best = None
        for index in range(1, count):
            area = int(stats[index, 4])
            width = int(stats[index, 2])
            height = int(stats[index, 3])
            if area < 600 or width < 36 or height < 36:
                continue
            if not 0.7 <= width / max(1, height) <= 1.4:
                continue
            if best is None or area > best[2]:
                best = (float(centroids[index][0]), float(centroids[index][1]), area)
        return best

    def _is_time_knob_at_night(self) -> bool:
        """The dial's bottom sector is 0:00; use geometry when OCR is unreliable."""
        knob = self._find_time_knob()
        if knob is None:
            return False
        center_x = self.width * 0.4996
        center_y = self.height * 0.4722
        dx = knob[0] - center_x
        dy = knob[1] - center_y
        if dy <= 0:
            return False
        radius = math.hypot(dx, dy)
        return radius > self.height * 0.08 and abs(dx) <= radius * 0.75

    def _drag_time_knob_to_night(self) -> bool:
        """把黄色滑块沿圆盘拖到底部 0:00（在 19:00~02:00 区间内）。"""
        centers = (
            (self.width * 0.4996, self.height * 0.4722),
            (self.width * 0.5, self.height * 0.5),
        )
        for center_x, center_y in centers:
            knob = self._find_time_knob()
            if knob is None:
                return False
            radius = math.hypot(knob[0] - center_x, knob[1] - center_y)
            if radius < self.height * 0.1:
                radius = self.height * 0.223
            start = math.atan2(knob[1] - center_y, knob[0] - center_x)
            end = math.pi / 2  # 圆盘底部 = 0:00
            sweep = end - start
            # 游戏里滑块只能顺时针拖动。
            while sweep <= 0:
                sweep += 2 * math.pi
            if abs(sweep) < 0.02:
                continue
            self.log_info(
                f"时间滑块：从 {math.degrees(start):.0f}° "
                f"顺时针拖 {math.degrees(sweep):.0f}°"
            )
            before = knob
            self.mouse_down(int(knob[0]), int(knob[1]))
            self.sleep(0.2)  # 按住滑块再开始拖
            moved = False
            try:
                steps = 72
                for index in range(1, steps + 1):
                    angle = start + sweep * index / steps
                    point = (
                        int(center_x + radius * math.cos(angle)),
                        int(center_y + radius * math.sin(angle)),
                    )
                    try:
                        self.executor.interaction.move(point[0], point[1], 1)
                    except TypeError:
                        self.executor.interaction.move(
                            point[0], point[1], down_btn=1
                        )
                    self.sleep(0.02)
                    if index == 12:
                        # 前 0.24 秒应该已经能看到滑块离开原位；
                        # 没动说明圆心不对，松开换一个圆心。
                        self.next_frame()
                        now = self._find_time_knob()
                        if now is None or math.hypot(
                            now[0] - before[0], now[1] - before[1]
                        ) < 4:
                            break
                        moved = True
            finally:
                self.mouse_up()
            self.sleep(0.4)
            self.next_frame()
            after = self._find_time_knob()
            if moved or (
                after is not None
                and math.hypot(after[0] - before[0], after[1] - before[1]) >= 4
            ):
                return True
        return False

    def _close_panels_to_world(self) -> bool:
        for attempt in range(5):
            if self.wait_until(self._is_world_ready, time_out=1.2):
                return True
            if attempt == 2 and self._find_time_knob() is not None:
                # 时间面板有时不响应 ESC，点右上角关闭。
                self.operate_click(0.961, 0.056, after_sleep=1.2)
                continue
            self.send_key("esc", after_sleep=1.2)
        return self.wait_until(self._is_world_ready, time_out=2)

    def _fishing_prep_panel_visible(self) -> bool:
        """识别“钓鱼准备”面板（标题文字）。"""
        try:
            results = self.ocr(
                0.55, 0.02, 1.0, 0.98, match=re.compile("钓鱼准备|开始钓鱼")
            )
        except TaskDisabledException:
            raise
        except Exception:
            return False
        return bool(results)

    def _fishing_spot_ready(self) -> bool:
        """Fishing-spot idle UI: R/Q/E/F icons and the 溜鱼 hints, no bar yet."""
        now = time.time()
        if now < getattr(self, "_spot_ready_until", 0.0):
            return bool(getattr(self, "_spot_ready_value", False))
        value = False
        try:
            if (
                not self.is_valid_bar_state(self.detect_fishing_bar_state())
                and not self.has_fish_start()
                and not self.has_fish_bait()
                and self.ocr(0.85, 0.45, 1.0, 0.75, match=re.compile("溜鱼"))
            ):
                value = True
        except TaskDisabledException:
            raise
        except Exception:
            value = False
        self._spot_ready_value = value
        self._spot_ready_until = now + 1.0
        return value

    def _fishing_interface_visible(self) -> bool:
        """Broad check for any fishing-related screen before sending ESC."""
        if self.is_valid_bar_state(self.detect_fishing_bar_state()):
            return True
        if self._fishing_spot_ready():
            return True
        if self.find_interac():
            return True
        for label in (
            Labels.fish_start,
            Labels.fish_bait,
            Labels.fish_sell,
            Labels.fish_hold,
            Labels.fish_shop,
            Labels.fish_sucess,
            Labels.fishing_spot,
            Labels.fishing_panel_market,
            Labels.fishing_booth_panel,
            Labels.map_zoom_in,
        ):
            try:
                if self.find_one(label) is not None:
                    return True
            except Exception:
                continue
        try:
            if self.ocr(
                0.0,
                0.0,
                1.0,
                0.35,
                match=re.compile(
                    "钓鱼|鱼饵|归流鱼舱|海上钓客|选择鱼饵|溜鱼|开始钓鱼"
                ),
            ):
                return True
        except TaskDisabledException:
            raise
        except Exception:
            pass
        return False

    def _click_start_fishing(self) -> bool:
        """点击面板右下角的“开始钓鱼”。"""
        clicked = False
        try:
            results = self.ocr(
                box=self.box_of_screen(0.60, 0.82, 0.99, 0.95),
                match=re.compile("开始钓鱼"),
            )
            if results:
                self.operate_click(results[0], after_sleep=1.5)
                clicked = True
        except TaskDisabledException:
            raise
        except Exception:
            clicked = False
        if not clicked:
            # Panel button centre measured from the 1920x1080 fishing-prep UI.
            self.operate_click(0.84, 0.91, after_sleep=1.5)
        self.log_info("已点击开始钓鱼")
        return True

    def _fishing_prompt_visible(self) -> bool:
        """世界里的“F 钓鱼”提示条：粉色长条 + 白色“钓鱼”文字。"""
        frame = self.frame
        if frame is None:
            return False
        height, width = frame.shape[:2]
        x0 = int(width * 0.26)
        x1 = int(width * 0.92)
        y0 = int(height * 0.40)
        y1 = int(height * 0.72)
        crop = frame[y0:y1, x0:x1]
        if crop.size == 0:
            return False
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array((160, 90, 80), np.uint8),
            np.array((174, 190, 235), np.uint8),
        )
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        for index in range(1, count):
            bar_width = int(stats[index, 2])
            bar_height = int(stats[index, 3])
            area = int(stats[index, 4])
            if (
                bar_width < width * 0.05
                or bar_height < 26
                or bar_width / max(bar_height, 1) < 3.0
                or area < 2500
            ):
                continue
            candidate = Box(
                x0 + int(stats[index, 0]) - 12,
                y0 + int(stats[index, 1]) - 8,
                bar_width + 24,
                bar_height + 16,
                name="fishing_prompt",
            )
            try:
                texts = self.ocr(box=candidate) or []
            except TaskDisabledException:
                raise
            except Exception:
                return True
            if any("钓鱼" in item.name for item in texts):
                return True
        return False

    def _current_ui_state(self) -> str:
        """Identify the screen we are actually looking at before acting."""
        self.next_frame()
        if self._esc_menu_visible():
            return "esc"
        # Require the panel's time text before treating a yellow blob as the
        # time knob; the phone menu also contains yellow icons.
        if self._read_time_preview():
            return "time"
        if self.find_one(Labels.map_zoom_in) is not None:
            return "map"
        if self._fishing_prep_panel_visible():
            return "fishing_prep"
        if self._is_world_ready():
            return "world"
        if self.find_exit():
            return "other_scene"
        return "unknown"

    def _time_panel_visible(self) -> bool:
        self.next_frame()
        return bool(self._read_time_preview())

    def _find_time_menu_item(self):
        try:
            results = self.ocr(
                0.55, 0.0, 1.0, 1.0, match=re.compile("时间系统|时间")
            )
        except TaskDisabledException:
            raise
        except Exception:
            return None
        return max(results, key=lambda item: item.width * item.height, default=None)

    def _open_time_panel(self, attempts: int = 3) -> bool:
        """Reach the time panel by reading the menu, not by blind coordinates."""
        for _ in range(max(1, attempts)):
            if self.exit_is_set():
                raise TaskDisabledException("钓鱼任务已停止")
            state = self._current_ui_state()
            if state == "time":
                return True
            if state == "world":
                try:
                    self._open_esc_menu()
                except CannotFindException as error:
                    self.log_warning(f"打开 ESC 菜单失败：{error}")
                    self._back_to_world_for_time_retry()
                    continue
                state = "esc"
            elif state == "other_scene":
                self.log_info("当前在异环/排球场景，先退出到大世界")
                self.exit_anomaly()
                continue
            elif state in ("map", "fishing_prep", "unknown"):
                self.send_key("esc", after_sleep=1.2)
                continue

            item = self._find_time_menu_item()
            if item is None:
                # The phone menu is a carousel; scroll it instead of clicking
                # a fixed point that may be interpreted as a drag.
                for direction in (-5, 5, -5):
                    self.scroll_relative(0.88, 0.5, direction)
                    self.sleep(0.8)
                    item = self._find_time_menu_item()
                    if item is not None:
                        break
            if item is None:
                self.log_warning("ESC 菜单里没有找到时间系统，回大世界重试")
                self._back_to_world_for_time_retry()
                continue

            self.operate_click(item, after_sleep=1.6)
            deadline = time.time() + 8.0
            while time.time() < deadline:
                self.next_frame()
                if self._time_panel_visible():
                    return True
                self.sleep(0.2)
            self.log_warning("点击时间系统后没有出现时间面板，回大世界重试")
            self._back_to_world_for_time_retry()
        return False

    def _set_night_time(self, attempts: int = 3) -> None:
        """Reach the time panel from wherever we are, then drag it to night.

        A failed step usually means a map, menu or the time panel is already
        open.  Re-read the current screen and continue from there instead of
        sending the same ESC/click sequence again and again.
        """
        last_error = None
        for attempt in range(1, max(1, attempts) + 1):
            if self.exit_is_set():
                raise TaskDisabledException("钓鱼任务已停止")
            if not self._open_time_panel():
                last_error = CannotFindException("无法打开时间系统面板")
                self.log_warning(
                    f"调整夜晚时间：第 {attempt}/{attempts} 次没能进入时间面板"
                )
                continue

            # The time panel is open; adjust it now.
            times = self._read_time_preview()
            target = times[-1] if times else None
            dragged = False
            for _ in range(4):
                if self._is_night_clock(target) or self._is_time_knob_at_night():
                    break
                if not self._drag_time_knob_to_night():
                    break
                dragged = True
                self.sleep(0.5)
                self.next_frame()
                times = self._read_time_preview()
                target = times[-1] if times else None
            night_ready = self._is_night_clock(target) or self._is_time_knob_at_night()
            if not night_ready:
                last_error = CannotFindException(
                    f"时间没有调到夜晚（当前 {target}），不继续钓鱼"
                )
                self.log_warning(str(last_error))
                self._close_panels_to_world()
                continue
            # 滑完必须点右下角确认，时间才会真正生效；
            # 面板里可能留着上次未确认的夜间目标，这种也一并确认。
            if not self._ocr_click(
                "确认", (0.80, 0.90, 0.99, 0.98), after_sleep=1.5
            ):
                self.operate_click(0.906, 0.944, after_sleep=1.5)
            self.log_info("已点击时间面板右下角确认")
            if target is None:
                self.log_info("时间滑块已到圆盘底部（0:00 附近）")
            else:
                self.log_info(
                    f"已把游戏时间调整到 {target // 60:02d}:{target % 60:02d}"
                )
            self._close_panels_to_world()
            return
        raise CannotFindException(
            f"调整夜晚时间失败：{last_error or '无法进入时间面板'}"
        )

    def _esc_menu_visible(self) -> bool:
        # The phone menu hides the world HUD; this also prevents the menu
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
        if self.find_exit():
            self.log_info("ESC 菜单没有出现，先退出当前异环/排球场景")
            self.exit_anomaly()
            for _ in range(2):
                self.send_key("esc", after_sleep=1.2)
                if self.wait_until(self._esc_menu_visible, time_out=3):
                    self.sleep(0.8)
                    return
        raise CannotFindException("未能打开 ESC 菜单")

    def _wait_feature(self, name, time_out=8.0, threshold=0.75, hvar=0.0, vvar=0.0, box=None):
        return self.wait_until(
            lambda: self.find_one(
                name,
                box=box,
                threshold=threshold,
                horizontal_variance=hvar,
                vertical_variance=vvar,
            ),
            time_out=time_out,
        )

    def _click_feature(self, name, after_sleep=1.5, threshold=0.75, hvar=0.0, vvar=0.0, box=None):
        feature = self.find_one(
            name,
            box=box,
            threshold=threshold,
            horizontal_variance=hvar,
            vertical_variance=vvar,
        )
        if feature is None:
            return False
        self.operate_click(feature, after_sleep=after_sleep)
        return True

    def _ocr_click(self, keyword: str, region, after_sleep=1.5) -> bool:
        box = self.box_of_screen(*region)
        try:
            results = self.ocr(box=box) or []
        except Exception:
            return False
        for item in results:
            if keyword in item.name:
                self.operate_click(item, after_sleep=after_sleep)
                return True
        return False

    def _goto_city_tycoon(self) -> None:
        for _ in range(3):
            self._open_esc_menu()
            if self._click_feature(
                Labels.volleyball_menu_city_tycoon,
                threshold=0.68,
                hvar=0.01,
                vvar=0.01,
            ) and self._wait_feature(
                Labels.volleyball_menu_city_fun, time_out=6, threshold=0.72
            ):
                return
            if self._ocr_click("都市大亨", (0.66, 0.30, 0.99, 0.62), after_sleep=1.8):
                if self._wait_feature(
                    Labels.volleyball_menu_city_fun, time_out=6, threshold=0.68
                ):
                    return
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

    def _goto_pink_paw_heist(self) -> None:
        # The activity grid may remember the last scroll position; go to top.
        for _ in range(4):
            self.scroll_relative(0.5, 0.55, 20)
            self.sleep(0.3)
        self.sleep(0.8)
        for _ in range(3):
            self._click_feature(
                Labels.fishing_tile,
                threshold=0.72,
                hvar=0.02,
                vvar=0.03,
            )
            if self._wait_feature(
                Labels.volleyball_teleport, time_out=8, threshold=0.7
            ) or self._wait_feature(Labels.map_zoom_in, time_out=2, threshold=0.7):
                return
            self.operate_click(0.5516, 0.7722, after_sleep=1.8)
            if self._wait_feature(
                Labels.volleyball_teleport, time_out=8, threshold=0.7
            ) or self._wait_feature(Labels.map_zoom_in, time_out=2, threshold=0.7):
                return
            if self._ocr_click("粉爪大劫案", (0.45, 0.70, 0.68, 0.83), after_sleep=1.8):
                if self._wait_feature(
                    Labels.volleyball_teleport, time_out=8, threshold=0.7
                ):
                    return
        raise CannotFindException("未能打开粉爪大劫案")

    def _phone_booth_panel_visible(self) -> bool:
        if self.find_one(Labels.fishing_booth_panel, threshold=0.7) is not None:
            return True
        try:
            box = self.box_of_screen(0.72, 0.05, 0.99, 0.13)
            return any("电话亭" in item.name for item in self.ocr(box=box) or [])
        except Exception:
            return False

    def _select_phone_booth(self) -> None:
        # The marked phone booth sits in the left column of the map.
        map_box = self.box_of_screen(0.0, 0.55, 0.20, 0.80)
        for _ in range(3):
            self._click_feature(
                Labels.fishing_booth,
                threshold=0.68,
                hvar=0.03,
                vvar=0.03,
                box=map_box,
            )
            if self.wait_until(self._phone_booth_panel_visible, time_out=2.0):
                return
            self.operate_click(0.031, 0.681, after_sleep=1.2)
            if self.wait_until(self._phone_booth_panel_visible, time_out=2.0):
                return
        raise CannotFindException("未能选中电话亭传送点")

    def _teleport_to_phone_booth(self) -> None:
        for _ in range(3):
            self._click_feature(
                Labels.volleyball_teleport, hvar=0.01, vvar=0.01, after_sleep=1.0
            )
            # 传送会有读条；先等过地图关闭的瞬间，再用稳定判定等大世界。
            self.sleep(2.5)
            if self.wait_until(self._is_world_ready, time_out=45, settle_time=1.5):
                self.sleep(1.0)
                return
            self.operate_click(0.849, 0.898, after_sleep=1.0)
            self.sleep(2.5)
            if self.wait_until(self._is_world_ready, time_out=45, settle_time=1.5):
                self.sleep(1.0)
                return
        raise CannotFindException("传送到电话亭失败")

    def _is_world_ready(self) -> bool:
        """Map/panel must be closed and the world HUD visible."""
        if self.find_one(Labels.map_zoom_in) is not None:
            return False
        if self.find_one(Labels.fishing_panel_market) is not None:
            return False
        if self.find_one(Labels.volleyball_teleport) is not None:
            return False
        if self.find_one(Labels.fishing_booth_panel) is not None:
            return False
        return self.is_in_team() is not None

    def _open_map_and_track(self) -> None:
        opened = False
        for _ in range(3):
            self.next_frame()
            if self.find_one(Labels.map_zoom_in) is not None:
                opened = True
                break
            if self._find_time_knob() is not None or self._esc_menu_visible():
                # Another panel is covering the world; close it before M.
                self.send_key("esc", after_sleep=1.2)
                continue
            self.send_key("m", after_sleep=1.2)
            if self._wait_feature(Labels.map_zoom_in, time_out=4, threshold=0.7):
                opened = True
                break
            self.sleep(0.5)
        if not opened:
            raise CannotFindException("M 键没有打开地图")
        self.sleep(0.8)
        spot = None
        for _ in range(3):
            spot = self.find_one(
                Labels.fishing_spot,
                threshold=0.66,
                horizontal_variance=0.05,
                vertical_variance=0.05,
            )
            if spot is not None:
                break
            self.sleep(0.5)
        if spot is not None:
            self.operate_click(spot, after_sleep=1.5)
        else:
            self.operate_click(0.4375, 0.5972, after_sleep=1.5)
        if self._wait_feature(Labels.fishing_panel_market, time_out=6, threshold=0.7) is None:
            raise CannotFindException("没有打开钓鱼点详情")

        text = ""
        try:
            box = self.box_of_screen(0.73, 0.855, 0.855, 0.915)
            text = "".join(item.name for item in self.ocr(box=box) or [])
        except Exception:
            text = ""
        if "取消" in text:
            self.log_info("钓鱼点已在追踪状态")
        elif "追踪" in text:
            self.operate_click(0.792, 0.884, after_sleep=1.5)
            self.log_info("已点击追踪钓鱼点")
        else:
            self.log_warning(f"未能识别追踪按钮状态：{text!r}")

        # 地图详情 → 地图 → ESC 手机菜单（图1）→ 大世界。
        # 追踪后按 ESC 的层数不固定，直接按到大世界 HUD 恢复为止；
        # 中间经过手机菜单也没关系，下一次 ESC 会把它关掉。
        for _ in range(8):
            if self.wait_until(self._is_world_ready, time_out=1.8):
                return
            self.send_key("esc", after_sleep=1.5)
        if not self.wait_until(self._is_world_ready, time_out=5):
            raise CannotFindException("关闭地图后未回到大世界")

    def _find_fishing_track(self, scales=None):
        feature = self.get_feature_by_name(Labels.fishing_track)
        frame = self.frame
        if feature is None or frame is None:
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(gray, 220, 255, cv2.THRESH_BINARY)
        height, width = binary.shape[:2]
        # The minimap in the top-left also draws the tracked fish; ignore it.
        binary[: int(height * 0.26), : int(width * 0.17)] = 0
        if scales is None:
            scales = (0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0, 1.1)
        best = None
        best_conf = 0.0
        best_scale = None
        for scale in scales:
            template = cv2.resize(feature.mat, None, fx=scale, fy=scale)
            if template.shape[0] < 8 or template.shape[1] < 8:
                continue
            tpl_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
            _, tpl_binary = cv2.threshold(tpl_gray, 220, 255, cv2.THRESH_BINARY)
            result = cv2.matchTemplate(binary, tpl_binary, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if max_val > best_conf:
                best_conf = float(max_val)
                best_scale = round(scale, 2)
                best = Box(
                    max_loc[0],
                    max_loc[1],
                    template.shape[1],
                    template.shape[0],
                    best_conf,
                    Labels.fishing_track,
                )
        if best is None or best_conf < 0.68:
            return None
        self._track_scale = best_scale
        return best

    def _read_track_distance(self, icon):
        """读追踪图标上方的距离数字（米）。按 Shift 前现读，不做定时缓存。"""
        if icon is None:
            return None
        x = max(0, icon.x - 90)
        y = max(0, icon.y - 80)
        width = min(self.width - x, icon.width + 180)
        height = min(self.height - y, icon.height + 105)
        if width <= 0 or height <= 0:
            return None
        box = Box(x, y, width, height, name="track_distance")
        try:
            results = self.ocr(box=box, match=re.compile(r"\d+\s*[mM米]"))
        except TaskDisabledException:
            raise
        except Exception:
            results = []
        for item in results or []:
            match = re.search(r"(\d+)\s*[mM米]", item.name)
            if match:
                return int(match.group(1))
        return None

    def _tracking_marker_offset(self):
        """小地图上追踪红点的偏移量（像素）；追踪结束后返回 None。"""
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        crop = frame[0 : int(height * 0.265), 0 : int(width * 0.165)]
        if crop.size == 0:
            return None
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(
            hsv, np.array((160, 100, 100), np.uint8), np.array((179, 255, 255), np.uint8)
        ) | cv2.inRange(
            hsv, np.array((0, 100, 100), np.uint8), np.array((10, 255, 255), np.uint8)
        )
        # 只看小地图圆盘内部，避免任务栏/提示红点干扰。
        circle_mask = np.zeros(red.shape, np.uint8)
        circle_height, circle_width = red.shape[:2]
        radius = int(min(circle_height, circle_width) * 0.38)
        # 小地图圆盘中心固定在左上角 UI 里，实测约为裁剪区域的 (0.498, 0.480)。
        center_x = circle_width * 0.498
        center_y = circle_height * 0.480
        cv2.circle(circle_mask, (int(center_x), int(center_y)), radius, 255, -1)
        red = cv2.bitwise_and(red, circle_mask)
        count = int(red.sum() / 255)
        if count < 40:
            return None
        ys, xs = np.nonzero(red)
        return (float(xs.mean() - center_x), float(ys.mean() - center_y), count)

    def _tracking_marker_active(self) -> bool:
        """The minimap keeps the red tracking marker while tracking is active."""
        marker = self._tracking_marker_offset()
        return marker is not None and marker[2] >= 120

    def _minimap_gray(self):
        frame = self.frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        crop = frame[0 : int(height * 0.265), 0 : int(width * 0.165)]
        if crop.size == 0:
            return None
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (80, 80), interpolation=cv2.INTER_AREA)

    def _rescan_fishing_track(self) -> bool:
        """小范围转动视角，把被建筑/树木挡住的追踪图标找回来。"""
        move = getattr(self.executor.interaction, "move_mouse_relative", None)
        if move is None:
            return False
        scales = None
        if self._track_scale is not None:
            base = self._track_scale
            scales = tuple(
                round(value, 2)
                for value in (base - 0.1, base - 0.05, base, base + 0.05, base + 0.1)
                if 0.55 <= value <= 1.25
            )
        for index, (dx, dy) in enumerate(((80, 0), (-170, 0), (170, 0), (0, 90), (0, -90))):
            move(dx, dy)
            self.sleep(0.12)
            self.next_frame()
            if self._find_fishing_track(scales) is not None:
                return True
            if index == 0 and self._find_fishing_track() is not None:
                return True
        return False

    def _follow_fishing_track(self) -> None:
        self._track_scale = None
        trace = NavigationTrace("fishing")
        trace.event("start", screen_w=self.width, screen_h=self.height)
        if self._fishing_prompt_visible():
            self.log_info("已出现钓鱼交互提示，无需移动")
            trace.close(success=True, reason="prompt_already_visible")
            return
        if not self.bring_to_front(after_sleep=0.5):
            self.log_warning("无法把游戏窗口置前，鼠标转向可能无效")
        icon = None
        # 第一次锁定通常要转半圈，先大步转，别一点点挪。
        for step in (420, 420, 420, 300, 300, 300):
            icon = self._find_fishing_track()
            if icon is not None:
                break
            if hasattr(self.executor.interaction, "move_mouse_relative"):
                self.executor.interaction.move_mouse_relative(step, 0)
            self.sleep(0.18)
        if icon is None:
            self.log_warning("没有看到钓鱼跟踪图标，直接尝试交互")
            trace.close(success=False, reason="no_track_icon")
            return
        trace.event(
            "initial_icon",
            x=icon.x,
            y=icon.y,
            width=icon.width,
            height=icon.height,
        )
        deadline = self.clock.now() + 180
        walking = False
        sprinting = False
        walk_started = 0.0
        last_shift_at = 0.0
        misses = 0
        last_dx = 0.0
        last_mini = None
        blocked_since = 0.0
        strafe_side = 0
        sprint_locked = False

        def stop_move():
            nonlocal walking, sprinting
            # Release Shift before W: Shift alone makes the character dodge.
            was_moving = walking or sprinting
            if sprinting:
                self.send_key_up("shift")
                sprinting = False
            if walking:
                self.send_key_up("w")
                walking = False
            if was_moving:
                trace.event("move_stop")

        def ensure_walking():
            nonlocal walking, walk_started, last_shift_at
            if not walking:
                self.send_key_down("w")
                walking = True
                walk_started = self.clock.now()
                last_shift_at = 0.0
                trace.event("move_start")

        def avoid_obstacle():
            nonlocal strafe_side
            # 撞到障碍时小幅跳/侧移，换条线继续走
            trace.event("avoid", side=strafe_side, dx=last_dx)
            self.send_key("space", down_time=0.05)
            self.sleep(0.1)
            key = "a" if strafe_side % 2 == 0 else "d"
            self.send_key(key, down_time=0.2)
            self.sleep(0.1)
            strafe_side += 1

        def _arrive_impl():
            """追踪消失后保持视角不变，只短距离前探/换线找 F。"""
            stop_move()
            self.sleep(0.2)
            self.next_frame()
            if self._fishing_prompt_visible() or self.find_interac():
                self.log_info("已出现钓鱼交互提示")
                return True

            # 不再转动视角：追踪消失时镜头通常还对着终点，旋转反而会把
            # 方向带偏。保持当前朝向，只做短距离前探和左右换线。
            for attempt in range(3):
                self.send_key("space", down_time=0.05)
                self.sleep(0.1)
                side = "a" if attempt % 2 == 0 else "d"
                self.send_key_down(side)
                try:
                    self.sleep(0.28)
                finally:
                    self.send_key_up(side)
                self.send_key_down("w")
                try:
                    self.sleep(0.3)
                finally:
                    self.send_key_up("w")
                self.sleep(0.12)
                if self._fishing_prompt_visible() or self.find_interac():
                    self.log_info("绕开障碍后已到达钓鱼点交互范围")
                    return True
                # 这一侧被挡住就换另一侧再试。
                other = "d" if side == "a" else "a"
                self.send_key_down(other)
                try:
                    self.sleep(0.56)
                finally:
                    self.send_key_up(other)
                self.send_key_down("w")
                try:
                    self.sleep(0.3)
                finally:
                    self.send_key_up("w")
                self.sleep(0.12)
                if self._fishing_prompt_visible() or self.find_interac():
                    self.log_info("绕开障碍后已到达钓鱼点交互范围")
                    return True
                # 退回一点，下一轮重新试。
                self.send_key_down("s")
                try:
                    self.sleep(0.2)
                finally:
                    self.send_key_up("s")
                self.sleep(0.1)
            stop_move()
            self.log_warning(
                f"终点附近未找到钓鱼交互，停止移动（最后方向 dx={last_dx:.0f}）"
            )
            self.screenshot("fishing_arrive_failed")
            return False

        def arrive():
            trace.event("arrive_start", last_dx=last_dx)
            try:
                ok = _arrive_impl()
            except Exception:
                trace.event("arrive_exception")
                raise
            trace.event("arrive_result", success=bool(ok), last_dx=last_dx)
            return ok

        try:
            while self.clock.now() < deadline:
                self.next_frame()
                scales = None
                if self._track_scale is not None:
                    base = self._track_scale
                    scales = tuple(
                        round(value, 2)
                        for value in (base - 0.1, base - 0.05, base, base + 0.05, base + 0.1)
                        if 0.55 <= value <= 1.25
                    )
                icon = self._find_fishing_track(scales)
                if icon is None and scales is not None:
                    icon = self._find_fishing_track()
                if icon is None:
                    misses += 1
                    # 图标丢失就先松开 W，绝不闷头继续跑。
                    stop_move()
                    if self._fishing_prompt_visible():
                        self.log_info("已出现钓鱼交互提示")
                        return
                    if misses < 2:
                        self.sleep(0.1)
                        continue
                    if misses == 2:
                        self.log_info(
                            f"追踪图标消失：最后方向 dx={last_dx:.0f}，开始到点确认"
                        )
                        trace.event("track_lost", last_dx=last_dx, misses=misses)
                        self.screenshot("fishing_track_lost")
                    marker = self._tracking_marker_offset()
                    at_target = (
                        marker is not None
                        and abs(marker[0]) <= 10
                        and abs(marker[1]) <= 10
                    )
                    if at_target:
                        # 追踪红点已经压到人物身上：判定点在椅子正前方，原地找 F。
                        if arrive():
                            return
                        self.log_info("追踪结束，正在等待钓鱼交互")
                        return
                    if marker is None:
                        # 追踪结束：再确认一次图标是不是真的没了，然后原地找 F。
                        self.sleep(0.25)
                        self.next_frame()
                        if self._find_fishing_track(scales) is not None:
                            misses = 0
                            continue
                        if arrive():
                            return
                        self.log_info("追踪结束，正在等待钓鱼交互")
                        return
                    if misses >= 3 and misses % 3 == 0 and self._rescan_fishing_track():
                        misses = 0
                        continue
                    if misses <= 12:
                        # 图标被建筑挡住时只小步靠近，避免像之前那样冲过头。
                        self.send_key_down("w")
                        try:
                            self.sleep(0.12)
                        finally:
                            self.send_key_up("w")
                        self.sleep(0.15)
                        continue
                    if arrive():
                        return
                    self.log_info("追踪结束，正在等待钓鱼交互")
                    return
                misses = 0
                center_x = icon.x + icon.width / 2
                dx = center_x - self.width / 2
                last_dx = dx
                trace.event(
                    "tick",
                    icon_cx=center_x,
                    icon_cy=icon.y + icon.height / 2,
                    dx=dx,
                    scale=self._track_scale,
                )
                close = self._track_scale is not None and self._track_scale >= 1.0
                if abs(dx) > 60:
                    stop_move()
                    last_mini = None
                    blocked_since = 0.0
                    if close:
                        step = int(max(-80, min(80, dx * 0.1)))
                    elif abs(dx) > 240:
                        step = int(max(-200, min(200, dx * 0.3)))
                    else:
                        step = int(max(-100, min(100, dx * 0.15)))
                    if step and hasattr(self.executor.interaction, "move_mouse_relative"):
                        trace.event("turn", step=step, dx=dx)
                        self.executor.interaction.move_mouse_relative(step, 0)
                    self.sleep(0.05)
                else:
                    marker = self._tracking_marker_offset()
                    marker_distance = (
                        math.hypot(marker[0], marker[1]) if marker is not None else None
                    )
                    near = (
                        marker_distance is not None
                        and abs(marker[0]) <= 12
                        and abs(marker[1]) <= 12
                    )
                    if near:
                        # 已经很近：先松开 Shift，再短按 W 后立刻确认，避免冲刺冲过头。
                        stop_move()
                        self.send_key_down("w")
                        try:
                            self.sleep(0.1)
                        finally:
                            self.send_key_up("w")
                        self.sleep(0.1)
                        if self._fishing_prompt_visible():
                            self.log_info("已出现钓鱼交互提示")
                            return
                        if self.find_interac():
                            self.log_info("已到达钓鱼点交互范围")
                            return
                        continue
                    ensure_walking()
                    # 按 Shift 之前现读一次图标上的距离（不做定时缓存）：
                    # >15m 才冲刺，读不到时用小地图红点 32px 兜底。
                    if self.clock.now() - walk_started > 0.25:
                        if not sprinting and not sprint_locked:
                            distance = self._read_track_distance(icon)
                            if distance is not None:
                                far = distance > 15
                            else:
                                far = marker_distance is not None and marker_distance > 32
                            if far:
                                self.send_key_down("shift")
                                sprinting = True
                                last_shift_at = self.clock.now()
                            else:
                                # 进入最后 15m 后不再冲刺，也不再重复读距离。
                                sprint_locked = True
                        elif sprinting and self.clock.now() - last_shift_at >= 2.0:
                            distance = self._read_track_distance(icon)
                            if distance is not None:
                                far = distance > 15
                            else:
                                far = marker_distance is not None and marker_distance > 32
                            if far:
                                self.send_key_up("shift")
                                self.sleep(0.03)
                                self.send_key_down("shift")
                                last_shift_at = self.clock.now()
                            else:
                                self.send_key_up("shift")
                                sprinting = False
                                sprint_locked = True
                    # 小地图画面长时间不动 = 角色被障碍物卡住，跳一下并侧移换线。
                    mini = self._minimap_gray()
                    if mini is not None and last_mini is not None:
                        diff = float(cv2.absdiff(mini, last_mini).mean())
                        if diff < 3.0:
                            if blocked_since == 0:
                                blocked_since = self.clock.now()
                            elif self.clock.now() - blocked_since >= 2.0:
                                avoid_obstacle()
                                blocked_since = 0.0
                                last_mini = None
                        else:
                            blocked_since = 0.0
                    last_mini = mini
                    self.sleep(0.12)
        finally:
            stop_move()
            self._track_scale = None
            try:
                at_prompt = bool(
                    self._fishing_prompt_visible() or self.find_interac()
                )
            except Exception:
                at_prompt = False
            trace.close(
                success=at_prompt,
                last_dx=last_dx,
                misses=misses,
            )
        self.log_warning("跟随钓鱼跟踪图标超时，尝试交互")

    def _run_fishing_flow(self):
        self.start_rounds()
        session = FishingSession()
        self._fishing_session = session

        try:
            if not self.scene_flow.run(
                lambda: not self.has_remaining_rounds(),
                start=self.FishingStep.CAST,
                poll_interval=0.1,
            ):
                raise WaitFailedException("无法恢复钓鱼流程")
        finally:
            self._fishing_session = None
        self.info_set("当前阶段", "任务结束")
        self.finish_rounds()

    def _cast(self):
        if not self.begin_round():
            return
        self._set_stage("抛竿")
        self.send_key("f", interval=2, action_name="cast_rod_f")

    def _open_sell_menu(self):
        self._set_stage("打开卖鱼界面")
        self.wait_strict(
            self.is_sell_menu,
            pre_action=lambda: self.send_key("q", interval=2, action_name="open_fish_sell"),
            time_out=self.MENU_ACTION_TIMEOUT,
        )

    def _sell(self):
        self._set_stage("卖鱼")
        self.wait_strict(
            self.is_fish_hold,
            pre_action=lambda: self.operate_click(
                0.076,
                0.386,
                interval=2,
                action_name="open_fish_hold",
            ),
            time_out=self.MENU_ACTION_TIMEOUT,
        )

    def _close_fish_hold(self):
        self._set_stage("鱼舱")
        if self.find_one(Labels.fish_one_click_sell):
            if not self.wait_click_confirm(
                lambda: self.operate_click(0.556, 0.898, interval=2),
                raise_if_not_found=False,
            ):
                self.log_info("一键出售未完成，可能当前鱼获不可出售，跳过出售")
        else:
            self.log_info("鱼舱内没有可出售鱼获，跳过出售")

    # ------------------------------------------------------- sell and stamina
    def _fishing_menu_visible(self) -> bool:
        try:
            return bool(self.ocr(0.0, 0.0, 0.22, 0.10, match=re.compile("海上钓客")))
        except TaskDisabledException:
            raise
        except Exception:
            return False

    def _fish_hold_visible(self) -> bool:
        try:
            return bool(self.ocr(0.12, 0.17, 0.40, 0.30, match=re.compile("归流鱼舱")))
        except TaskDisabledException:
            raise
        except Exception:
            return False

    def _read_fishing_stamina(self):
        """读右上角体力数字，返回当前值（0 表示已清空）。"""
        for _ in range(3):
            try:
                results = self.ocr(
                    0.68, 0.02, 0.93, 0.10, match=re.compile(r"\d+\s*/\s*\d+")
                )
            except TaskDisabledException:
                raise
            except Exception:
                results = []
            for item in results or []:
                match = re.search(r"(\d+)\s*/\s*(\d+)", item.name)
                if match:
                    return int(match.group(1))
            self.sleep(0.4)
        return None

    def _click_text(self, text, region, fallback=None, time_out=6.0) -> bool:
        pattern = re.compile(text)
        waited = 0.0
        while waited <= time_out:
            try:
                results = self.ocr(box=self.box_of_screen(*region), match=pattern)
            except TaskDisabledException:
                raise
            except Exception:
                results = []
            if results:
                self.operate_click(results[0], after_sleep=1.0)
                return True
            self.sleep(0.4)
            waited += 0.4
        if fallback is not None:
            self.operate_click(fallback[0], fallback[1], after_sleep=1.0)
            return True
        return False

    def _open_fishing_menu(self) -> bool:
        if self._fishing_menu_visible():
            return True
        for _ in range(3):
            self.send_key("q", after_sleep=1.2)
            if self.wait_until(self._fishing_menu_visible, time_out=4):
                return True
        return False

    def _open_fish_hold(self) -> bool:
        if self._fish_hold_visible():
            return True
        button = self.find_one(Labels.fish_hold, threshold=0.7)
        if button is not None:
            self.operate_click(button, after_sleep=1.2)
        else:
            self.operate_click(0.057, 0.384, after_sleep=1.2)
        return self.wait_until(self._fish_hold_visible, time_out=6)

    def _sell_all_fish(self) -> bool:
        self._set_stage("出售鱼获")
        if not self._click_text(
            "一键出售", (0.40, 0.88, 0.72, 0.98), fallback=(0.565, 0.942), time_out=5
        ):
            self.log_info("没有找到一键出售按钮，可能鱼舱为空")
            return False
        if not self._click_text(
            "确认", (0.45, 0.58, 0.72, 0.72), fallback=(0.609, 0.648), time_out=6
        ):
            self.log_warning("没有找到出售确认按钮")
        sold = False
        for _ in range(8):
            try:
                if self.ocr(
                    box=self.box_of_screen(0.28, 0.50, 0.50, 0.63),
                    match=re.compile("出售成功"),
                ):
                    sold = True
                    break
            except TaskDisabledException:
                raise
            except Exception:
                pass
            self.sleep(0.4)
        if sold:
            # “点击空白区域关闭”
            self.operate_click(0.50, 0.05, after_sleep=1.0)
        return sold

    def _sell_and_check_stamina(self):
        self._set_stage("卖鱼并检查体力")
        if not self._open_fishing_menu():
            self.log_warning("Q 没有打开钓鱼菜单")
            return None
        if not self._open_fish_hold():
            self.log_warning("没有进入归流鱼舱")
            return None
        self._sell_all_fish()
        stamina = self._read_fishing_stamina()
        if stamina is not None:
            self.log_info(f"当前钓鱼体力：{stamina}")
        else:
            self.log_warning("没有识别到右上角体力")
        for _ in range(3):
            self.send_key("esc", after_sleep=1.2)
            if not self._fishing_menu_visible():
                break
        if stamina is None or stamina > 0:
            self.wait_until(self.is_ready_to_cast, time_out=8)
        return stamina

    def _open_bait_menu(self):
        self._set_stage("打开鱼饵界面")
        self.wait_click_confirm(lambda: self.send_key("e", interval=2))
        self.wait_strict(self._detect_bait_interface, time_out=10)

    def _buy_bait(self):
        self._set_stage("购买鱼饵")
        self.wait_strict(
            lambda: self.find_one(Labels.default_fish_bait_big),
            pre_action=self._click_default_bait,
            time_out=10,
        )

        def buy_action():
            self.operate_click(0.9520, 0.8812)
            self.sleep(1)
            self.operate_click(0.8715, 0.9542)
            self.sleep(1)

        self.wait_click_confirm(buy_action)

    def _confirm_bait(self):
        self._set_stage("确认鱼饵")
        self.wait_click_confirm(lambda: self.send_key("e", interval=2))

    def _wait_bite(self):
        self._set_stage("等待咬钩")
        if not self.has_remaining_rounds():
            return
        self.send_key("f", interval=2, action_name="bite_f")

    def _control(self):
        session = self._require_fishing_session()
        self._record_missing_result_before_next_control(session)
        self._set_stage("控条")
        self.log_info("进入溜鱼状态")
        try:
            ok = self.control_until_finish()
        except SceneReplan:
            session.interrupted_control_round = self.current_round
            raise
        if not ok:
            self.log_warning("钓鱼条提前消失，本次控条作废并重新抛竿")
            raise WaitFailedException("钓鱼条提前消失")
        session.awaiting_result_round = self.current_round
        session.interrupted_control_round = None

    def _collect_result(self):
        session = self._require_fishing_session()
        self._set_stage("结算成功")
        if self._completed_control_round(session):
            self.add_success()
            self.log_round_info("钓鱼成功")
            self._clear_completed_control(session)
            self._close_catch_result()

    def _record_missing_result_before_next_control(self, session: FishingSession):
        if not session.awaiting_result_round:
            return
        self.add_failed("下一轮控条前未检测到成功面板")
        self._clear_completed_control(session)

    def _require_fishing_session(self) -> FishingSession:
        if self._fishing_session is None:
            raise RuntimeError("Fishing flow action requires an active session")
        return self._fishing_session

    def _route_cast_failure(self, _failure: StepFailure) -> FishingStep:
        session = self._require_fishing_session()
        if self.config.get(self.CONF_AUTO_BUY_BAIT, True):
            self.log_warning("未检测到进入抛竿状态，开始买饵补货")
            return self.FishingStep.OPEN_SELL
        self._capture_cast_failure_info()
        self.add_failed("未检测到进入抛竿状态")
        self._clear_completed_control(session)
        return self.FishingStep.CAST

    def _route_control_failure(self, _failure: StepFailure) -> FishingStep:
        session = self._require_fishing_session()
        self.add_failed("溜鱼状态失败")
        self._clear_completed_control(session)
        return self.FishingStep.CAST

    def _route_restock_failure(self, _failure: StepFailure) -> FishingStep:
        session = self._require_fishing_session()
        self.log_warning("补货流程失败，结束当前轮次")
        self.add_failed("补货流程失败")
        self._clear_completed_control(session)
        return self.FishingStep.CAST

    @staticmethod
    def _completed_control_round(session: FishingSession) -> int | None:
        return session.awaiting_result_round or session.interrupted_control_round

    @staticmethod
    def _clear_completed_control(session: FishingSession):
        session.awaiting_result_round = None
        session.interrupted_control_round = None

    def control_until_finish(self):
        check_timer = self.clock.timer(timeout=1)
        timer = self.clock.timer(timeout=self.CONTROL_TIMEOUT)
        bait_visible_since = self.clock.UNSET
        bar_missing_since = None
        try:
            while not timer.expired():
                state = self.detect_fishing_bar_state()
                if self.is_valid_bar_state(state):
                    bar_missing_since = None
                    self.apply_bar_control(state)
                else:
                    self._clear_bar_key_if_hold_mode()
                    now = self.clock.now()
                    if bar_missing_since is None:
                        bar_missing_since = now
                    elif now - bar_missing_since >= 3.0:
                        if self.has_success_overlay():
                            return True
                        if self.has_fish_start():
                            return False
                        self.log_warning("钓鱼条已消失超过 3 秒")
                        return False

                if check_timer.expired():
                    self.scene_flow.safe_point()
                    if self.has_success_overlay():
                        return True
                    if self.has_fish_start():
                        if not bait_visible_since:
                            bait_visible_since = self.clock.now()
                        elif self.clock.now() - bait_visible_since > self.STALLED_BAIT_SECONDS:
                            return False
                    else:
                        bait_visible_since = self.clock.UNSET

                self.sleep(0.01)
                if timer.expired():
                    self.log_warning("溜鱼状态超时")
                    raise WaitFailedException()
        finally:
            self._clear_bar_key_if_hold_mode()

    def _recover_fishing_scene(self):
        self._clear_bar_key_if_hold_mode()
        if self._fishing_interface_visible():
            self.log_info("已在钓鱼界面，跳过 ESC 恢复")
            return
        self._set_stage("恢复钓鱼界面")
        self.send_key("esc")

    def _enter_fishing_from_interaction(self):
        self._set_stage("寻找钓鱼交互点")
        self.wait_strict(self.find_interac, time_out=self.ENTER_SCENE_TIMEOUT)

        confirm_box = self.box_of_screen(0.927, 0.827, 0.975, 0.912)
        start_button = self.wait_strict(
            lambda: self.find_confirm(box=confirm_box),
            post_action=lambda: self.send_key("f", interval=2),
        )

        def click_extra_confirm():
            extra_confirm_box = self.box_of_screen(0.656, 0.618, 0.700, 0.699)
            if button := self.find_confirm(box=extra_confirm_box):
                self.operate_click(button, action_name="extra_confirm", interval=2)

        self.wait_strict(
            self.has_fish_start,
            pre_action=lambda: self.operate_click(
                start_button,
                action_name="start_fish",
                interval=2,
            ),
            post_action=click_extra_confirm,
            time_out=30,
        )

    def _detect_bait_interface(self):
        if self.has_fish_start():
            return "fish_start"
        if self.find_one(Labels.fish_shop):
            return "fish_shop"
        return None

    def _click_default_bait(self):
        bait_box = self.box_of_screen(0.025, 0.118, 0.344, 0.516)
        box = self.find_one(Labels.default_fish_bait, box=bait_box, threshold=0.8)
        if box:
            self.operate_click(box, interval=1)
            return True
        return False

    def wait_click_confirm(
        self,
        pre_action=None,
        range=None,
        on_found=None,
        time_out=10,
        settle_time=1.0,
        raise_if_not_found=True,
    ):
        confirm_range = (0.641, 0.610, 0.713, 0.698) if range is None else range
        return super().wait_click_confirm(
            pre_action=pre_action,
            range=confirm_range,
            on_found=on_found,
            time_out=time_out,
            settle_time=settle_time,
            raise_if_not_found=raise_if_not_found,
        )

    def wait_strict(
        self,
        condition,
        time_out=0,
        pre_action=None,
        post_action=None,
    ):
        return self.wait_until(
            condition,
            time_out=time_out,
            pre_action=pre_action,
            post_action=post_action,
            settle_time=1,
            raise_if_not_found=True,
        )

    def _capture_cast_failure_info(self):
        self.send_key("f")
        text = self.ocr(0.4090, 0.4778, 0.5914, 0.5188, frame=self.frame)
        self.log_error("未检测到进入抛竿状态", notify=True)
        if text:
            self.log_warning(f"检测到文字: {text}")

    def apply_bar_control(self, state: dict):
        mode = self.config.get(self.CONF_CONTROL_MODE, self.MODE_HOLD)
        if mode == self.MODE_TAP:
            self.apply_bar_control_discrete(state)
        else:
            self.apply_bar_control_hold(state)

    def apply_bar_control_hold(self, state: dict):
        pointer_center, pointer_width, zone_center, _ = self._bar_metrics(state)
        error = pointer_center - zone_center
        abs_error = abs(error)
        deadzone = max(2, int(pointer_width * 3))

        if abs_error <= deadzone:
            self._set_bar_key(None)
            self.log_debug_gated(
                f"指针已锁定中心: pointer={pointer_center}, target={zone_center}",
                interval=2,
            )
            return

        key = "d" if error < 0 else "a"
        self._set_bar_key(key)

    def apply_bar_control_discrete(self, state: dict):
        pointer_center, _, zone_center, zone_width = self._bar_metrics(state)
        dist_from_center = pointer_center - zone_center
        abs_dist = abs(dist_from_center)

        if abs_dist <= max(2, int(zone_width * 0.08)):
            self.log_debug_gated(
                f"指针已锁定中心: pointer={pointer_center}, target={zone_center}",
                interval=2,
            )
            return

        key = "d" if dist_from_center < 0 else "a"
        ratio = min(1.0, abs_dist / (zone_width / 2))
        curve = ratio * ratio * (3 - 2 * ratio)
        hold = 0.01 + curve * 0.18

        if key != self._last_direction:
            hold *= 0.6
        self._last_direction = key

        multiplier = float(self.config.get(self.CONF_TAP_MULTIPLIER, 1.0))
        hold = min(0.2, max(0.01, hold * multiplier))
        self.send_key(key, down_time=hold)

    def _set_bar_key(self, key):
        if key == self._bar_active_key:
            return

        if self._bar_active_key is not None:
            self.send_key_up(self._bar_active_key)
            self._bar_active_key = None

        if key is not None:
            self.send_key_down(key)
            self._bar_active_key = key

    def _clear_bar_key_if_hold_mode(self):
        if self.config.get(self.CONF_CONTROL_MODE, self.MODE_HOLD) == self.MODE_HOLD:
            self._set_bar_key(None)

    def _bar_metrics(self, state: dict):
        return (
            int(state["pointer_center"]),
            max(1, int(state["pointer_width"])),
            int(state["zone_center"]),
            max(1, int(state["zone_width"])),
        )

    def is_valid_bar_state(self, state):
        if state is None:
            return False
        zone_left = int(state.get("zone_left", 0))
        zone_right = int(state.get("zone_right", 0))
        pointer_center = int(state.get("pointer_center", -1))
        pointer_width = int(state.get("pointer_width", -1))
        image_width = max(1, int(state.get("image_width", 1)))
        zone_width = max(0, int(state.get("zone_width", zone_right - zone_left)))
        ratio = zone_width / image_width
        if not (0.05 <= ratio <= 0.55):
            return False
        if not (0 <= pointer_center < image_width):
            return False
        if pointer_width < 0:
            return False

        edge_zone = zone_left <= 1 or zone_right >= image_width - 2
        if edge_zone and abs(pointer_center - int((zone_left + zone_right) / 2)) > int(
            image_width * 0.38
        ):
            return False
        return True

    def detect_fishing_bar_state(self):
        box = self.box_of_screen(0.3164, 0.0646, 0.6875, 0.0743, name="fishing_bar")
        image = box.crop_frame(self.frame)
        if image is None or image.size == 0:
            return None

        green_mask = iu.filter_by_hsv(
            image, iu.HSVRange((50, 150, 160), (160, 220, 255)), return_mask=True
        )
        yellow_mask = iu.filter_by_hsv(
            image, iu.HSVRange((20, 60, 195), (55, 200, 255)), return_mask=True
        )

        green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_OPEN, self._morph_kernel)
        green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, self._morph_kernel)
        yellow_mask = cv2.morphologyEx(yellow_mask, cv2.MORPH_OPEN, self._morph_kernel)
        yellow_mask = cv2.morphologyEx(yellow_mask, cv2.MORPH_CLOSE, self._morph_kernel)

        pointer_center, pointer_width = self._detect_pointer_center(yellow_mask)
        zone = self._detect_control_zone(green_mask)
        if zone is None:
            return None

        zone_left, zone_right = zone
        zone_width = zone_right - zone_left
        return {
            "zone_left": zone_left,
            "zone_right": zone_right,
            "zone_center": zone_left + zone_width // 2,
            "zone_width": zone_width,
            "image_width": int(image.shape[1]),
            "pointer_center": pointer_center,
            "pointer_width": pointer_width,
            "in_zone": zone_left <= pointer_center <= zone_right,
        }

    def _detect_pointer_center(self, yellow_mask):
        yellow_contours, _ = cv2.findContours(
            yellow_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        if not yellow_contours:
            return -1, -1
        yellow_max_contour = max(yellow_contours, key=cv2.contourArea)
        px, _, pw, _ = cv2.boundingRect(yellow_max_contour)
        return px + pw // 2, pw

    @staticmethod
    def _detect_control_zone(green_mask):
        green_contours, _ = cv2.findContours(green_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in green_contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w >= 5 and h >= 5:
                candidates.append((x, y, w, h, w * h))
        if not candidates:
            return None

        candidates.sort(key=lambda item: item[4], reverse=True)
        top_candidates = sorted(candidates[:2], key=lambda item: item[0])

        zone_left = top_candidates[0][0]
        if len(top_candidates) == 1:
            zone_right = top_candidates[0][0] + top_candidates[0][2]
        else:
            zone_right = max(
                top_candidates[0][0] + top_candidates[0][2],
                top_candidates[1][0] + top_candidates[1][2],
            )
        return zone_left, zone_right

    def is_playing_fish(self):
        is_fishing_ui_hidden = not self.has_fish_bait() and not self.has_fish_start()
        has_valid_control_bar = self.is_valid_bar_state(
            self.detect_fishing_bar_state()
        )
        if not (is_fishing_ui_hidden and has_valid_control_bar):
            self._bar_candidate_since = None
            return False
        now = self.clock.now()
        if self._bar_candidate_since is None:
            self._bar_candidate_since = now
        # A single transition frame can look like a fishing bar.  Require the
        # bar to stay valid for a short moment before entering the control flow.
        return now - self._bar_candidate_since >= self.BAR_CONFIRM_SECONDS

    def is_ready_to_cast(self):
        return (
            self.has_fish_bait() and self.has_fish_start()
        ) or self._fishing_spot_ready()

    def is_waiting_bite(self):
        return not self.has_fish_bait() and self.has_fish_start()

    def is_sell_menu(self):
        return self.find_one(Labels.fish_sell) is not None

    def is_fish_hold(self):
        return self.find_one(Labels.fish_hold) is not None

    def is_bait_shop(self):
        return self.find_one(Labels.fish_shop) is not None

    def _catch_result_visible(self, force: bool = False) -> bool:
        """The catch-result card (fish weight / click blank to close)."""
        now = time.time()
        if not force and now < getattr(self, "_catch_result_until", 0.0):
            return bool(getattr(self, "_catch_result_value", False))
        value = bool(self.has_success_overlay())
        if not value:
            try:
                value = bool(
                    self.ocr(
                        0.28,
                        0.80,
                        0.72,
                        0.98,
                        match=re.compile("点击空白区域关闭|垂钓等级|落日波纹"),
                    )
                )
            except TaskDisabledException:
                raise
            except Exception:
                value = False
        self._catch_result_value = value
        self._catch_result_until = now + 0.5
        return value

    def _close_catch_result(self, count: bool = False) -> bool:
        if count:
            session = self._fishing_session
            if session is not None and session.awaiting_result_round:
                self.add_success()
                self.log_round_info("钓鱼成功")
                self._clear_completed_control(session)
        for x, y in ((0.20, 0.50), (0.80, 0.50), (0.50, 0.95)):
            self.operate_click(x, y, after_sleep=1.0)
            if not self._catch_result_visible(force=True):
                self._catch_result_until = 0.0
                return True
        self._catch_result_until = 0.0
        return False

    def has_success_overlay(self):
        return self.find_one(Labels.fish_sucess)

    def has_fish_start(self):
        def frame_process(img):
            return iu.create_color_mask(img, text_white_color)

        return self.find_one(Labels.fish_start, frame_processor=frame_process)

    def has_fish_bait(self):
        def frame_process(img):
            return iu.create_color_mask(img, text_white_color)

        return self.find_one(Labels.fish_bait, frame_processor=frame_process)

    def reset_runtime_state(self):
        self._set_bar_key(None)
        self._last_direction = None
        self._bar_active_key = None
        self._bar_candidate_since = None

    def _publish_config_info(self):
        self.info_set("控条模式", self.config.get(self.CONF_CONTROL_MODE, self.MODE_HOLD))
        self.info_set(
            "自动补饵卖鱼",
            "开启" if self.config.get(self.CONF_AUTO_BUY_BAIT, True) else "关闭",
        )
        self.info_set("当前阶段", "")

    def _set_stage(self, stage: str):
        if self.info_get("当前阶段") != stage:
            self.info_set("当前阶段", stage)
