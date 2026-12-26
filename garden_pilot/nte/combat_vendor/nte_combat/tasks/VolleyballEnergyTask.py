"""Clear the open-world activity energy by replaying rookie volleyball.

The match itself is the upstream :class:`VolleyballTask.auto_play` loop.  This
task only replaces the pre-match navigation, the two-player selection, the
WIN/LOSE accounting and the stamina read-back.
"""

from __future__ import annotations

import math
import re
import time

import cv2
import numpy as np
from gpcore import CannotFindException, TaskDisabledException

from nte_combat.Labels import Labels
from nte_combat.tasks.VolleyballTask import VolleyballTask

ENERGY_PER_WIN = 40
DEFAULT_STAMINA_CAP = 700

# The first counter in the top bar of the world map.  The second counter is a
# different resource and must stay outside this crop.
STAMINA_BOX = (0.680, 0.025, 0.770, 0.080)
STAMINA_RE = re.compile(r"(?<!\d)(\d{1,4})\s*/\s*(\d{1,5})")

RESULT_TITLE_BOX = (0.680, 0.040, 0.995, 0.240)
INSUFFICIENT_BOX = (0.660, 0.340, 1.000, 0.520)

ROOKIE_TEXT_BOX = (0.120, 0.500, 0.360, 0.680)
WARMUP_TEXT_BOX = (0.045, 0.500, 0.210, 0.640)
STAGE01_TEXT_BOX = (0.010, 0.140, 0.280, 0.235)
PLAYERS_TITLE_BOX = (0.250, 0.090, 0.570, 0.170)
DIFFICULTY_TITLE_BOX = (0.030, 0.010, 0.200, 0.075)
STAGE_TITLE_BOX = (0.030, 0.010, 0.200, 0.075)
START_BUTTON_BOX = (0.780, 0.890, 0.970, 0.975)

# Avatar centres in the rookie player panel at 1920x1080: first row, first
# and second card.  The panel sits higher than the 2560x1440 reference crop.
PLAYER_POINTS = ((0.313, 0.210), (0.408, 0.210))
PLAYER_LABEL_BOX = (0.250, 0.090, 0.570, 0.300)
PLAYER_LABEL_OFFSET = (0.024, 0.050)
SELECTED_RING_INNER = 0.0583
SELECTED_RING_OUTER = 0.0681
# At 1920x1080 the pink selection ring covers only a few percent of the
# sampled annulus (0.03-0.07 in the reference capture); 0.12 rejected every
# real selection and caused the task to wait for a manual pick.
SELECTED_RING_RATIO = 0.02

# Right-side two-line interaction prompt at the rookie court (开始比赛 /
# 排球之星).  Narrow crop so other UI text cannot satisfy the fallback.
COURT_PROMPT_BOX = (0.578, 0.472, 0.755, 0.633)
COURT_PROMPT_START_TEXTS = ("开始比赛", "開始比賽")
COURT_PROMPT_ROOKIE_TEXTS = ("排球之星",)
COURT_OCR_INTERVAL = 2.0
TELEPORT_WAIT_TIMEOUT = 20.0
ROOKIE_PROGRESS_SCENES = ("difficulty", "stage", "players")


def stamina_target(stamina: int, per_win: int = ENERGY_PER_WIN) -> int:
    """Return how many wins are needed to consume *stamina*."""
    if per_win <= 0:
        raise ValueError("per_win must be positive")
    if stamina <= 0:
        return 0
    return math.ceil(stamina / per_win)


def parse_stamina_text(text: str) -> tuple[int, int] | None:
    """Parse ``current/cap`` from one OCR string, rejecting contradictory values."""
    if not text:
        return None
    cleaned = text.replace(" ", "").replace("／", "/").replace(",", "")
    match = STAMINA_RE.search(cleaned)
    if match is None:
        return None
    current, cap = int(match.group(1)), int(match.group(2))
    if cap < 50 or cap > 99999:
        return None
    if current > cap:
        return None
    return current, cap


def _upscale(image: np.ndarray) -> np.ndarray:
    return cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)


def _binarize(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY)
    mask = cv2.resize(mask, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    return cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)


class _BatchFinished(Exception):
    def __init__(self, completed: bool = False, unknown: bool = False) -> None:
        super().__init__("volleyball energy batch finished")
        self.completed = completed
        self.unknown = unknown


class _NeedRecovery(Exception):
    pass


class VolleyballEnergyTask(VolleyballTask):
    """Repeatedly play 热身时间 01 until the first stamina counter is empty."""

    CLICK_DOWN_TIME = 0.22
    CLICK_SETTLE = 1.0

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "排球之星（清活力）"
        self._start_stamina: int | None = None
        self._cap = DEFAULT_STAMINA_CAP
        self._target = 0
        self._wins = 0
        self._losses = 0
        self._batch = 1
        self._no_progress = 0
        self._done = False
        self._completed = False
        self._recover_streak = 0
        self._action_until = 0.0
        self._pending_finish = False
        self._pending_completed = False
        self._court_ocr_miss_at = 0.0
        self.probe_only = False
        self.can_start = lambda: True
        self.energy_progress = None

    def _observe_balance(self, balance):
        self.info_set("EnergyBalance", balance)
        if self.energy_progress:
            self.energy_progress(balance)

    # ------------------------------------------------------------------ run
    def do_run(self):
        self.config[self.CONF_MODE] = self.MODE_WC
        try:
            while not self.exit_is_set() and not self._done:
                try:
                    if not self.can_start():
                        self.info_set("EnergyReason", "停止开局，等待下次核验")
                        return
                    self._cycle()
                except _BatchFinished as finished:
                    self._safe_finish_batch(finished)
                except TaskDisabledException:
                    raise
                except _NeedRecovery as error:
                    self.log_warning(f"排球清活力：{error}")
                    self.screenshot("volleyball_energy_recover")
                    self._recover_streak += 1
                    if self._recover_streak >= 5:
                        self._signal_relaunch(
                            f"连续 {self._recover_streak} 次恢复未回到球场：{error}"
                        )
                        continue
                    if not self._recover_to_world():
                        self._signal_relaunch(str(error))
                    elif self._pending_finish:
                        completed = self._pending_completed
                        self._pending_finish = False
                        self._pending_completed = False
                        self._safe_finish_batch(_BatchFinished(completed=completed))
                except Exception as error:  # noqa: BLE001 - keep the task alive
                    self.log_warning(f"排球清活力流程异常：{error}")
                    self.screenshot("volleyball_energy_error")
                    self._recover_streak += 1
                    if self._recover_streak >= 5:
                        self._signal_relaunch(
                            f"连续 {self._recover_streak} 次流程异常：{error}"
                        )
                        continue
                    if not self._recover_to_world():
                        self._signal_relaunch(str(error))
                finally:
                    self._set_move_keys(set())
        finally:
            self._set_move_keys(set())
        if self._completed:
            self.info_set("EnergyCompleted", True)

    def _cycle(self) -> None:
        if self.next_frame() is None:
            raise _NeedRecovery("游戏画面不可用")

        if self._result_state() is not None:
            self.handle_match_end()
            return

        scene = self._scene()
        if scene == "match":
            self._play_match()
            return
        if self._start_stamina is None:
            if scene not in ("world", "court"):
                self._signal_relaunch("未确认大世界或新秀球场，取消开局")
                return
            self._prepare_batch(initial=True)
            if self._done:
                return
            if not self._ensure_court():
                raise _NeedRecovery("未能到达排球场")

        if self._target and self._wins >= self._target:
            self._safe_finish_batch(_BatchFinished())
            return

        if not self._advance_to_players():
            raise _NeedRecovery("未能进入球员选择")
        if not self._in_match():
            self._select_players_and_start()
        self._play_match()

    # ----------------------------------------------------------- scene state
    def _in_players(self) -> bool:
        if (
            self.find_one(
                Labels.volleyball_energy_players,
                threshold=0.85,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            is not None
        ):
            return True
        return "选择参赛球员" in self._ocr_text(PLAYERS_TITLE_BOX)

    def _in_weekly_players(self) -> bool:
        """The weekly 小组赛 roster uses the same title but a different panel."""
        return "小组赛" in self._ocr_text((0.010, 0.030, 0.260, 0.180))

    def _in_stage(self) -> bool:
        if (
            self.find_one(
                Labels.volleyball_energy_stage,
                threshold=0.88,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            is not None
        ):
            return True
        return "选择关卡" in self._ocr_text(STAGE_TITLE_BOX)

    def _in_difficulty(self) -> bool:
        if (
            self.find_one(
                Labels.volleyball_energy_difficulty,
                threshold=0.88,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            is not None
        ):
            return True
        return "选择难度" in self._ocr_text(DIFFICULTY_TITLE_BOX)

    def _in_lobby(self) -> bool:
        return (
            self.find_one(
                Labels.volleyball_weekly,
                threshold=0.75,
                horizontal_variance=0.01,
                vertical_variance=0.01,
            )
            is not None
        )

    def _rookie_map_box(self):
        return self.find_one(
            Labels.volleyball_teleport,
            threshold=0.78,
            horizontal_variance=0.01,
            vertical_variance=0.01,
        )

    def _in_rookie_map(self) -> bool:
        return self._rookie_map_box() is not None

    def _rookie_court_ocr(self) -> bool:
        """Narrow two-line OCR fallback for the rookie court prompt.

        Only misses are throttled; a hit is re-read on the next frame so it
        cannot be reused after the scene changes.
        """
        now = time.time()
        if now - self._court_ocr_miss_at < COURT_OCR_INTERVAL:
            return False
        if self._weekly_court_visual():
            return False
        text = self._ocr_text(COURT_PROMPT_BOX)
        hit = any(line in text for line in COURT_PROMPT_START_TEXTS) and any(
            line in text for line in COURT_PROMPT_ROOKIE_TEXTS
        )
        if not hit:
            self._court_ocr_miss_at = now
        return hit

    def _at_court(self) -> bool:
        if (
            self.find_one(
                Labels.volleyball_start_prompt,
                threshold=0.70,
                horizontal_variance=0.02,
                vertical_variance=0.02,
            )
            is not None
        ):
            return True
        return self._rookie_court_ocr()

    def _at_weekly_court(self) -> bool:
        """The weekly stadium shares the start prompt but uses yellow lines."""
        return self._at_court() and self._weekly_court_visual()

    def _at_rookie_court(self) -> bool:
        return self._at_court() and not self._weekly_court_visual()

    def _rookie_progress_scene(self) -> str | None:
        """Cheap template check for a rookie page the teleport may land on."""
        if self.find_one(
            Labels.volleyball_energy_players,
            threshold=0.85,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            return None if self._in_weekly_players() else "players"
        if self.find_one(
            Labels.volleyball_energy_difficulty,
            threshold=0.88,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            return "difficulty"
        if self.find_one(
            Labels.volleyball_energy_stage,
            threshold=0.88,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            if self._in_players():
                return None if self._in_weekly_players() else "players"
            return "stage"
        return None

    def _teleport_wait_done(self) -> bool:
        if self._at_rookie_court():
            return True
        return self._rookie_progress_scene() is not None

    def _in_match(self) -> bool:
        return self.find_exit() is not None

    def _scene(self) -> str:
        # Do the cheap template checks first.  The old order ran the OCR
        # fallback for the player title, difficulty title and stage title on
        # every world/lobby frame, which made navigation noticeably slower.
        if self.find_one(
            Labels.volleyball_energy_players,
            threshold=0.85,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            if self._in_weekly_players():
                return "weekly_players"
            return "players"
        if self.find_one(
            Labels.volleyball_energy_difficulty,
            threshold=0.88,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            return "difficulty"
        if self.find_one(
            Labels.volleyball_energy_stage,
            threshold=0.88,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        ) is not None:
            # The roster panel opens over the stage screen; check its title
            # before accepting the stage background.
            if self._in_players():
                if self._in_weekly_players():
                    return "weekly_players"
                return "players"
            return "stage"
        if self._in_match():
            return "match"
        if self._in_rookie_map():
            return "map"
        if self._in_lobby():
            return "lobby"
        if self._at_court():
            return "weekly" if self._weekly_court_visual() else "court"
        if self.is_in_team():
            return "world"
        # OCR fallbacks only when no template state matched (for example a
        # slightly different UI scale or the weekly 小组赛 roster).
        if self._in_players():
            if self._in_weekly_players():
                return "weekly_players"
            return "players"
        if self._in_weekly_players():
            return "weekly_players"
        if self._in_difficulty():
            return "difficulty"
        if self._in_stage():
            return "stage"
        return "unknown"

    # ------------------------------------------------------------- navigation
    def _advance_to_players(self) -> bool:
        for _ in range(10):
            if self.next_frame() is None:
                return False
            scene = self._scene()
            if scene == "weekly_players":
                # This is the weekly 小组赛 roster, not 新秀赛事.  Leave it and
                # re-enter from 都市大亨 instead of selecting the wrong team.
                self.log_warning("排球清活力：误入周常小组赛，返回新秀赛事")
                self.send_key("esc", after_sleep=1.5)
                if not self._navigate_from_world():
                    return False
                continue
            if scene in ("players", "match"):
                return True
            if scene == "difficulty":
                if not self._click_warmup():
                    return False
            elif scene == "stage":
                if not self._click_stage01():
                    return False
            elif scene == "court":
                if not self._press_start_prompt():
                    # F may have opened the weekly 小组赛 roster if the court
                    # colour check missed; loop so the weekly-panel guard can
                    # send us back to 新秀赛事 on the next frame.
                    continue
            elif scene == "weekly":
                # The previous 排球之星 task can leave us on the weekly
                # stadium; go back through 都市大亨 and enter 新秀赛事 instead
                # of starting a weekly match by pressing F here.
                if not self._navigate_from_world():
                    return False
            elif scene == "map":
                if not self._click_teleport():
                    return False
            elif scene == "lobby":
                if not self._click_rookie():
                    return False
            elif scene == "world":
                if not self._navigate_from_world():
                    return False
            else:
                self.send_key("esc", after_sleep=1.2)
        return self._in_match() or (
            self._in_players() and not self._in_weekly_players()
        )

    def _ensure_court(self) -> bool:
        for _ in range(5):
            if self.exit_is_set():
                return False
            if self._at_rookie_court():
                return True
            scene = self._scene()
            if scene in ROOKIE_PROGRESS_SCENES and not (
                scene == "players" and self._in_weekly_players()
            ):
                self.log_info(
                    "排球清活力：已在新秀赛事页面，跳过球场检查并交由推进流程继续"
                )
                return True
            if scene == "map":
                if self._click_teleport():
                    return True
                continue
            elif scene == "lobby":
                if self._click_rookie():
                    continue
            elif scene == "world":
                if self._navigate_from_world():
                    continue
            elif scene == "weekly":
                if self._navigate_from_world():
                    continue
            elif scene == "match":
                return False
            self.send_key("esc", after_sleep=1.2)
        return self._at_rookie_court()

    def _navigate_from_world(self) -> bool:
        try:
            self._goto_city_tycoon()
            self._goto_city_fun()
            self._goto_volleyball_tile()
            return True
        except TaskDisabledException:
            raise
        except CannotFindException as error:
            self.log_warning(f"排球清活力：赛前导航失败：{error}")
            return False

    def _click_rookie(self) -> bool:
        for _ in range(5):
            item = self._ocr_find("新秀赛事|新秀賽事", ROOKIE_TEXT_BOX)
            if item is not None:
                self.operate_click(item, after_sleep=2.0, down_time=self.CLICK_DOWN_TIME)
            else:
                self.operate_click(
                    0.145,
                    0.420,
                    after_sleep=2.0,
                    down_time=self.CLICK_DOWN_TIME,
                )
            if self.wait_until(self._in_rookie_map, time_out=8.0):
                return True
        return False

    def _click_teleport(self) -> bool:
        for _ in range(5):
            if self.exit_is_set():
                return False
            box = self._rookie_map_box()
            if box is None:
                self.log_warning("排球清活力：未确认新秀赛事地图，取消点击传送")
                return False
            self._court_ocr_miss_at = 0.0
            self.operate_click(box, after_sleep=2.0, down_time=self.CLICK_DOWN_TIME)
            if self.wait_until(self._teleport_wait_done, time_out=TELEPORT_WAIT_TIMEOUT):
                if self._at_rookie_court():
                    self.sleep(1.0)
                else:
                    self.log_info(
                        "排球清活力：传送后已进入新秀赛事页面，交由推进流程继续"
                    )
                return True
        return False

    def _press_start_prompt(self) -> bool:
        for _ in range(5):
            if self._in_difficulty():
                return True
            self.send_key("f", after_sleep=1.5)
            if self.wait_until(self._in_difficulty, time_out=4.0):
                return True
            prompt = self.find_one(Labels.volleyball_start_prompt, threshold=0.70)
            if prompt is not None:
                self.operate_click(prompt, after_sleep=1.5, down_time=self.CLICK_DOWN_TIME)
                if self.wait_until(self._in_difficulty, time_out=4.0):
                    return True
        return False

    def _click_warmup(self) -> bool:
        self.log_info("排球清活力：选择难度「热身时间」")
        # F opens 选择难度 with a short slide/fade.  The title is detected
        # before the difficulty cards accept clicks, so the first click used
        # to be swallowed; wait for the card animation to settle first.
        self.sleep(2.0)
        for _ in range(5):
            # The difficulty title sits below the clickable artwork.  Clicking
            # the OCR label alone does nothing, so target the card's centre.
            self.operate_click(
                0.174,
                0.440,
                after_sleep=1.8,
                down_time=self.CLICK_DOWN_TIME,
            )
            if self.wait_until(self._in_stage, time_out=8.0):
                return True
            self.sleep(0.8)
            # Fallback for a shifted layout: click just above the label.
            item = self._ocr_find("热身时间|熱身時間", WARMUP_TEXT_BOX)
            if item is not None:
                self.operate_click(
                    item.x + item.width // 2,
                    max(1, item.y - int(self.height * 0.17)),
                    after_sleep=1.8,
                    down_time=self.CLICK_DOWN_TIME,
                )
                if self.wait_until(self._in_stage, time_out=8.0):
                    return True
                self.sleep(0.8)
            self.operate_click(
                0.115,
                0.420,
                after_sleep=1.8,
                down_time=self.CLICK_DOWN_TIME,
            )
            if self.wait_until(self._in_stage, time_out=8.0):
                return True
        return False

    def _click_stage01(self) -> bool:
        self.log_info("排球清活力：选择关卡「热身时间 01」")
        for attempt in range(5):
            item = self._ocr_find("热身时间\\s*0?1|熱身時間\\s*0?1", STAGE01_TEXT_BOX)
            if item is not None:
                self.operate_click(item, after_sleep=1.2, down_time=self.CLICK_DOWN_TIME)
            else:
                self.operate_click(
                    0.100,
                    0.245,
                    after_sleep=1.2,
                    down_time=self.CLICK_DOWN_TIME,
                )
            if self._in_players():
                return True
            # The stage card only selects the stage; the bottom-right
            # 开始比赛 button is what opens the roster.  Click it on every
            # attempt so the first card click is not treated as a failure.
            if self._click_start_button(wait_players=8.0):
                return True
            if self.wait_until(self._in_players, time_out=2.0):
                return True
        return False

    # --------------------------------------------------------------- stamina
    def _prepare_batch(self, initial: bool = False) -> None:
        value = self._read_stamina_map()
        if value is None:
            self.info_set("EnergyReason", "地图活力读数待核验，未开赛")
            self._done = True
            return

        self._start_stamina, self._cap = value
        self._observe_balance(self._start_stamina)
        self._target = min(3, stamina_target(self._start_stamina))
        self._wins = 0
        self._losses = 0
        self.log_info(
            f"排球清活力：开始活力 {self._start_stamina}/{self._cap}，"
            f"目标 {self._target} 场，预计消耗 {self._target * ENERGY_PER_WIN}"
        )
        if self._target == 0:
            self._completed = True
            self._done = True
            self.info_set("EnergyCompleted", True)
            self.info_set("EnergyReason", "开始活力为 0")
            self.log_info("排球清活力：开始活力已经是 0/上限，直接完成")

        elif self.probe_only:
            self.info_set("EnergyReason", "余额已核验，延后开赛")
            self._done = True

    def _read_stamina_map(self, tries: int = 3) -> tuple[int, int] | None:
        for _ in range(max(1, tries)):
            if not self.can_start() or not self._open_map():
                return None
            previous = None
            for _ in range(4):
                if self.next_frame() is None or not self.find_one(Labels.map_zoom_in, threshold=0.70):
                    return None
                value = self._ocr_stamina()
                if value is not None and value == previous:
                    return value if self._close_map() else None
                previous = value
                self.sleep(0.6)
            if not self._close_map():
                return None
        return None

    def _open_map(self) -> bool:
        for _ in range(3):
            self.send_key("m", after_sleep=1.6)
            if self.wait_until(
                lambda: self.find_one(Labels.map_zoom_in, threshold=0.70),
                time_out=4.0,
            ):
                return True
            # If M was swallowed in the open world, don't press ESC: that
            # opens the phone menu and blocks the next M (the old flow spent
            # two 6-second timeouts before the map finally opened).  Only
            # close when we are clearly no longer standing in the world.
            if not self._at_rookie_court() and not self.is_in_team():
                self.send_key("esc", after_sleep=1.0)
        return False

    def _close_map(self) -> bool:
        for _ in range(3):
            self.send_key("esc", after_sleep=1.2)
            if self.wait_until(self._back_at_court, time_out=6.0):
                return True
        return False

    def _back_at_court(self) -> bool:
        if self._in_match():
            return False
        if self.find_one(Labels.map_zoom_in, threshold=0.70) is not None:
            return False
        if self._at_weekly_court():
            return False
        return bool(self._at_rookie_court() or self.is_in_team())

    def _ocr_stamina(self) -> tuple[int, int] | None:
        box = self.box_of_screen(*STAMINA_BOX, name="volleyball_energy_stamina")
        for processor in (None, _upscale, _binarize):
            try:
                items = self.ocr(box=box, frame_processor=processor)
            except TaskDisabledException:
                raise
            except Exception as error:  # noqa: BLE001 - retry with another filter
                self.log_warning(f"排球清活力：活力 OCR 失败：{error}")
                continue
            text = "".join(item.name for item in items)
            value = parse_stamina_text(text)
            if value is not None and value[1] == DEFAULT_STAMINA_CAP:
                self.log_info(f"排球清活力：读图活力 {value[0]}/{value[1]}")
                return value
        return None

    # --------------------------------------------------------------- players
    def _select_players_and_start(self) -> None:
        # The roster panel animates in.  Clicking the cards too early is
        # swallowed, which previously left the cursor on the stage card and
        # looked like the task was "dragging the stage" forever.
        self.sleep(1.0)
        selected = False
        for attempt in range(1, 4):
            if not self._in_players():
                if self._in_match():
                    return
                raise _NeedRecovery("球员选择浮窗已消失")
            if (
                self._select_player(0)
                and self._select_player(1)
                and self._player_selected(0)
                and self._player_selected(1)
            ):
                selected = True
                break
            self.log_warning(f"排球清活力：球员选择第 {attempt}/3 次未确认高亮")
            # The game already fills a default two-player team.  If the
            # highlight check keeps failing, try the start button instead of
            # leaving the task waiting for a manual pick.
            if attempt >= 2:
                self._click_start_button()
                if self.wait_until(self._in_match, time_out=15.0):
                    self.log_info("排球清活力：沿用默认球员开始比赛")
                    self._recover_streak = 0
                    self._reset_camera_for_match()
                    return
            self.sleep(1.0)
        if not selected and not self._in_match():
            self._click_start_button()
            if self.wait_until(self._in_match, time_out=15.0):
                self.log_info("排球清活力：沿用默认球员开始比赛")
                self._recover_streak = 0
                self._reset_camera_for_match()
                return
            raise _NeedRecovery("未能选中第一排前两名球员")

        for attempt in range(1, 6):
            if self._click_start_button(wait_players=0):
                if self.wait_until(self._in_match, time_out=30.0):
                    self.log_info("排球清活力：开始比赛，进入比赛画面")
                    self._recover_streak = 0
                    self._reset_camera_for_match()
                    return
            self.log_warning(f"排球清活力：开始比赛第 {attempt}/5 次未进入比赛")
            if (
                self._in_players()
                and self._player_selected(0)
                and self._player_selected(1)
            ):
                continue
        raise _NeedRecovery("点击开始比赛后未进入比赛")

    def _select_player(self, index: int) -> bool:
        if self._player_selected(index):
            return True
        self.operate_click(
            *PLAYER_POINTS[index],
            after_sleep=self.CLICK_SETTLE,
            down_time=self.CLICK_DOWN_TIME,
        )
        if self.wait_until(lambda: self._player_selected(index), time_out=4.0):
            return True
        label_point = self._player_label_point(index)
        if label_point is None:
            return False
        self.operate_click(
            *label_point,
            after_sleep=self.CLICK_SETTLE,
            down_time=self.CLICK_DOWN_TIME,
        )
        return bool(
            self.wait_until(lambda: self._player_selected(index), time_out=4.0)
        )

    def _player_label_point(self, index: int) -> tuple[float, float] | None:
        pattern = "主控|主控" if index == 0 else "队友|隊友"
        item = self._ocr_find(pattern, PLAYER_LABEL_BOX)
        if item is None:
            return None
        x = item.x + item.width / 2 + self.width * PLAYER_LABEL_OFFSET[0]
        y = item.y + item.height / 2 + self.height * PLAYER_LABEL_OFFSET[1]
        return x / self.width, y / self.height

    def _player_selected(self, index: int) -> bool:
        frame = self.next_frame()
        if frame is None:
            return False
        height, width = frame.shape[:2]
        cx = int(width * PLAYER_POINTS[index][0])
        cy = int(height * PLAYER_POINTS[index][1])
        inner = max(3, int(height * SELECTED_RING_INNER))
        outer = max(inner + 2, int(height * SELECTED_RING_OUTER))
        span = outer + 12
        y1, y2 = max(0, cy - span), min(height, cy + span)
        x1, x2 = max(0, cx - span), min(width, cx + span)
        crop = frame[y1:y2, x1:x2]
        if crop.size == 0:
            return False
        blue, green, red = cv2.split(crop[:, :, :3])
        mask = (
            (red > 210)
            & (green > 30)
            & (green < 150)
            & (blue > 90)
            & (blue < 220)
            & ((red.astype(np.int16) - green.astype(np.int16)) > 60)
        )
        yy, xx = np.ogrid[-(cy - y1) : y2 - cy, -(cx - x1) : x2 - cx]
        distance = np.sqrt(xx * xx + yy * yy)
        ring = (distance >= inner) & (distance <= outer)
        if not ring.any():
            return False
        return float(mask[ring].mean()) >= SELECTED_RING_RATIO

    def _click_start_button(self, wait_players: float = 0.0) -> bool:
        item = self._ocr_find("开始比赛|開始比賽", START_BUTTON_BOX)
        if not self.can_start() or self._start_stamina is None or self.probe_only:
            raise _NeedRecovery("未获准开局")
        if item is not None:
            self.operate_click(item, after_sleep=1.2, down_time=self.CLICK_DOWN_TIME)
        else:
            self.operate_click(
                0.870, 0.935, after_sleep=1.2, down_time=self.CLICK_DOWN_TIME
            )
        if wait_players > 0:
            return bool(self.wait_until(self._in_players, time_out=wait_players))
        return True

    # ------------------------------------------------------------------ match
    def _play_match(self) -> None:
        self._set_move_keys(set())
        try:
            self.auto_play()
        finally:
            self._set_move_keys(set())
        if not self._done:
            raise _NeedRecovery("比赛阶段长时间没有进展")

    # ---------------------------------------------------------------- result
    def _result_state(self) -> str | None:
        restart = self.find_one(
            Labels.volleyball_restart,
            threshold=0.80,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        )
        leave = self.find_one(
            Labels.volleyball_result_leave,
            threshold=0.80,
            horizontal_variance=0.005,
            vertical_variance=0.005,
        )
        # The rookie result always has both 重新开始 and 离开 on the left.  The
        # weekly result uses a top-right X instead, so requiring both buttons
        # keeps this task from clicking weekly-result controls by mistake.
        if restart is None or leave is None:
            return None
        title = self._ocr_text(RESULT_TITLE_BOX).upper()
        if re.search(r"W[I1]N", title):
            return "WIN"
        if re.search(r"L[O0]S", title):
            return "LOSE"
        if (
            self.find_one(
                Labels.volleyball_next,
                threshold=0.80,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            is not None
        ):
            return "WIN"
        return "UNKNOWN"

    def handle_match_end(self):
        if time.time() < self._action_until:
            return True
        state = self._result_state()
        if state is None:
            return False
        self._recover_streak = 0

        if self._has_insufficient_energy():
            self._wins += 1
            self.log_info(
                f"排球清活力：第 {self._wins} 场结算出现「都市活力不足」，活力已清空"
            )
            self._pending_finish = True
            self._pending_completed = True
            self._leave_result()
            raise _BatchFinished(completed=True)

        if state == "WIN":
            self._losses = 0
            self._wins += 1
            remaining = max(0, (self._start_stamina or 0) - self._wins * ENERGY_PER_WIN)
            self.log_info(
                f"排球清活力：第 {self._wins} 场 WIN（累计失败 {self._losses}，"
                f"预计剩余 {remaining}）"
            )
        elif state == "LOSE":
            self._losses += 1
            self.log_info(
                f"排球清活力：第 {self._wins} 场后 LOSE（连续失败 {self._losses}，不扣活力）"
            )
        else:
            self.log_warning("排球清活力：结算未识别 WIN/LOSE，按安全策略离开后读图")
            self._pending_finish = True
            self._pending_completed = False
            self._leave_result()
            raise _BatchFinished(unknown=True)

        if self._wins >= self._target or self._losses >= 3 or not self.can_start():
            self.log_info(
                f"排球清活力：本批胜利 {self._wins}/{self._target}，离开结算并读图验证"
            )
            self._pending_finish = True
            self._pending_completed = False
            self._leave_result()
            raise _BatchFinished()

        self._restart_result()
        return True

    def _restart_result(self) -> None:
        for attempt in range(1, 6):
            box = self.find_one(
                Labels.volleyball_restart,
                threshold=0.80,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            if box is not None:
                if not self.can_start() or self._start_stamina is None or self.probe_only:
                    self._leave_result()
                    raise _BatchFinished()
                self.operate_click(box, after_sleep=1.2, down_time=self.CLICK_DOWN_TIME)
                self._action_until = time.time() + 3.0
                if self.wait_until(self._in_match, time_out=25.0):
                    self.log_info("排球清活力：已点击重新开始，进入下一场")
                    self._reset_camera_for_match()
                    return
            elif self._in_match():
                return
            self.log_warning(f"排球清活力：重新开始 {attempt}/5 未生效")
            self.sleep(0.8)
        raise _NeedRecovery("无法点击重新开始")

    def _leave_result(self) -> None:
        for attempt in range(1, 6):
            box = self.find_one(
                Labels.volleyball_result_leave,
                threshold=0.80,
                horizontal_variance=0.005,
                vertical_variance=0.005,
            )
            if box is None:
                box = self._ocr_find("离开|離開", (0.010, 0.850, 0.130, 0.965))
            if box is not None:
                self.operate_click(box, after_sleep=2.0, down_time=self.CLICK_DOWN_TIME)
            else:
                self.send_key("esc", after_sleep=1.2)
            self._action_until = time.time() + 3.0
            if self.wait_until(self._back_at_court, time_out=10.0):
                self.log_info("排球清活力：已离开结算，回到球场")
                return
            self.log_warning(f"排球清活力：离开结算 {attempt}/5 未生效")
        raise _NeedRecovery("无法离开结算界面")

    def _has_insufficient_energy(self) -> bool:
        text = self._ocr_text(INSUFFICIENT_BOX)
        return "都市活力不足" in text.replace(" ", "")

    def _finish_batch(self, finished: _BatchFinished) -> None:
        self._pending_finish = False
        self._pending_completed = False
        # The leave-result transition can still swallow M for a moment; a
        # short settle avoids two 6-second map-open timeouts per batch.
        self.sleep(1.2)
        if finished.unknown:
            self.log_info("排球清活力：本批结算结果未知，按结束读图重新计算")
        if finished.completed:
            self._completed = True
            self._done = True
            self.info_set("EnergyCompleted", True)
            self.info_set("EnergyReason", "结算出现活力不足")
            self.log_info("排球清活力：结算出现活力不足，目标完成")
            self._log_end_stamina(best_effort=True)
            return

        value = self._read_end_stamina()
        if value is None:
            self._signal_relaunch("结束活力连续读取失败")
            return
        end, cap = value
        self._observe_balance(end)
        consumed = max(0, (self._start_stamina or 0) - end)
        self.log_info(f"排球清活力：结束活力 {end}/{cap}，本批实际消耗 {consumed}")
        if end <= 0:
            self._completed = True
            self._done = True
            self.info_set("EnergyCompleted", True)
            self.info_set("EnergyReason", "读图确认活力为 0")
            self.log_info("排球清活力：读图确认活力已清空")
            return

        start = self._start_stamina or 0
        if end >= start:
            self._no_progress += 1
            self.log_warning(
                f"排球清活力：本批实际活力没有下降（{start} -> {end}），"
                f"连续 {self._no_progress}/2 批"
            )
            if self._no_progress >= 2:
                self._signal_relaunch("连续 2 批实际活力未下降")
                return
        else:
            self._no_progress = 0

        self._batch += 1
        self._start_stamina = end
        self._cap = cap
        self._target = min(3, stamina_target(end))
        self._wins = 0
        self._losses = 0
        self.log_info(
            f"排球清活力：仍有 {end}/{cap}，自动开始第 {self._batch} 批，"
            f"目标 {self._target} 场"
        )

    def _safe_finish_batch(self, finished: _BatchFinished) -> None:
        try:
            self._finish_batch(finished)
        except TaskDisabledException:
            raise
        except Exception as error:  # noqa: BLE001 - a bad read must not end the task
            self.log_warning(f"排球清活力：批次收尾异常：{error}")
            self.screenshot("volleyball_energy_batch")
            if not self._recover_to_world():
                self._signal_relaunch(str(error))

    def _read_end_stamina(self) -> tuple[int, int] | None:
        return self._read_stamina_map()

    def _log_end_stamina(self, best_effort: bool = False) -> None:
        if best_effort:
            value = self._read_stamina_map(tries=1)
        else:
            value = self._read_end_stamina()
        if value is None:
            self.log_info("排球清活力：未能读取结束活力，按结算「活力不足」判定清空")
            return
        end, cap = value
        self._observe_balance(end)
        consumed = max(0, (self._start_stamina or 0) - end)
        self.log_info(f"排球清活力：结束活力 {end}/{cap}，实际消耗 {consumed}")

    # --------------------------------------------------------------- recovery
    def _recover_to_world(self) -> bool:
        try:
            for _ in range(8):
                if self.exit_is_set():
                    return False
                if self._back_at_court():
                    return True
                if self._result_state() is not None:
                    try:
                        self._leave_result()
                    except _NeedRecovery:
                        pass
                    continue
                if self._in_match():
                    self.send_key("esc", after_sleep=1.2)
                    item = self._ocr_find("离开|離開|退出", (0.30, 0.38, 0.70, 0.78))
                    if item is not None:
                        self.operate_click(
                            item, after_sleep=2.0, down_time=self.CLICK_DOWN_TIME
                        )
                else:
                    self.send_key("esc", after_sleep=1.2)
            return self._back_at_court()
        except TaskDisabledException:
            raise
        except Exception as error:  # noqa: BLE001 - recovery must not raise
            self.log_warning(f"排球清活力：恢复流程异常：{error}")
            return False

    def _signal_relaunch(self, reason: str) -> None:
        self.log_warning(f"排球清活力：{reason}，升级到重新拉起异环后继续")
        self.info_set("EnergyNeedRelaunch", True)
        self.info_set("EnergyReason", reason)
        self._done = True

    # ------------------------------------------------------------------ OCR
    def _ocr_text(self, region) -> str:
        box = self.box_of_screen(*region)
        try:
            items = self.ocr(box=box)
        except TaskDisabledException:
            raise
        except Exception as error:  # noqa: BLE001 - OCR failures are recoverable
            self.log_warning(f"排球清活力：OCR 失败：{error}")
            return ""
        return "".join(item.name for item in items).replace(" ", "")

    def _ocr_find(self, pattern, region):
        expression = re.compile(pattern)
        box = self.box_of_screen(*region)
        try:
            items = self.ocr(box=box)
        except TaskDisabledException:
            raise
        except Exception as error:  # noqa: BLE001 - OCR failures are recoverable
            self.log_warning(f"排球清活力：OCR 失败：{error}")
            return None
        for item in items:
            if expression.search(item.name.replace(" ", "")):
                return item
        return None
