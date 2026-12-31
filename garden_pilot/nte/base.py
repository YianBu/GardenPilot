"""异环（NTE）· 任务共享辅助。"""

from __future__ import annotations

import time
import re

import cv2
import numpy as np

from ..input import GameInput
from ..tasks.base import PilotTask, TextBox
from ..vision import Box, Matcher
from .settings import NteSettings, load_settings

STAMINA_REGION = (0.814, 0.029, 0.898, 0.083)
STAMINA_RE = re.compile(r"(?<!\d)(\d+)\s*/\s*(\d+)")
INTERAC_PINK = {"r": (190, 255), "g": (50, 110), "b": (100, 180)}

# The PC client uses a fixed 16:9 login screen: a gear icon in the top-right
# corner and the enter button at the bottom centre.  These are the same
# anchors the upstream Automatic Login task uses.
LOGIN_SETTING = "login_setting"
LOGIN_BUTTON = (0.499, 0.865)
LOGIN_REGION = (0.18, 0.70, 0.82, 0.99)
LOGIN_TEXTS = (
    "点击进入",
    "点击开始",
    "点击屏幕",
    "点击任意",
    "进入游戏",
    "开始游戏",
    "登录",
    "tap to start",
    "click to start",
    "touch to start",
    "enter game",
    "start game",
    "log in",
    "login",
)
# The title/loading screen can produce a faint health-bar match in its
# artwork.  Its version line and resource-check progress live in the bottom
# strip, so reject those frames before trusting ``is_in_team`` on a cold start.
STARTUP_REGION = (0.0, 0.86, 1.0, 1.0)
STARTUP_TEXTS = (
    "资源校验",
    "资源校驗",
    "版本",
    "开始游戏",
    "開始遊戲",
    "进入游戏",
    "进入遊戲",
    "点击进入",
    "更新中",
)
MONTHLY_CARD_BUTTON = (0.50, 0.89)
# Player HP sits at the bottom centre of the world HUD.  Searching the whole
# frame made the small title-screen version line look like the HP slash and
# sent a cold-start task into the world before the login finished.
TEAM_BAR_BOX = (0.40, 0.88, 0.62, 0.99)


def color_percentage(image: np.ndarray | None, color: dict) -> float:
    """Share of pixels inside the r/g/b ranges of *color* (0..1)."""
    if image is None or image.size == 0:
        return 0.0
    blue, green, red = cv2.split(image[:, :, :3])
    mask = (
        (red >= color["r"][0])
        & (red <= color["r"][1])
        & (green >= color["g"][0])
        & (green <= color["g"][1])
        & (blue >= color["b"][0])
        & (blue <= color["b"][1])
    )
    return float(mask.mean())


def crop_ratio(frame: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray:
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = box
    left = max(0, min(width, round(x1 * width)))
    top = max(0, min(height, round(y1 * height)))
    right = max(left + 1, min(width, round(x2 * width)))
    bottom = max(top + 1, min(height, round(y2 * height)))
    return frame[top:bottom, left:right]


class NteTask(PilotTask):
    """A task that drives the NTE client through its 16:9 UI."""

    game = "nte"
    requires_foreground = False
    # Template names this task cannot work without; checked once at start so a
    # missing asset shows up in the log instead of failing silently.
    required_templates: tuple[str, ...] = ()

    def __init__(
        self,
        capture,
        game_input,
        ocr=None,
        templates=None,
        settings: NteSettings | None = None,
        **kwargs,
    ) -> None:
        super().__init__(capture, game_input, ocr=ocr, **kwargs)
        self.templates = templates
        self.settings = settings or load_settings()
        self._matcher = Matcher(templates) if templates is not None else None
        self._missing_template_warned: set[str] = set()
        missing = [
            name
            for name in self.required_templates
            if self.templates is not None and name not in self.templates
        ]
        if missing:
            self.log_warning("缺少异环任务模板：" + "、".join(missing))
            self._missing_template_warned.update(missing)
        self._foreground = None
        self._last_login_notice = 0.0
        self._login_active = False
        self._monthly_card_failures = 0
        self._monthly_card_block_until = 0.0

    # ---------------------------------------------------------------- input
    def press(self, key: str, times: int = 1, interval: float = 0.12) -> None:
        self.check_stop()
        self.input.press(key, times=times, interval=interval)

    def press_foreground(self, key: str, times: int = 1, interval: float = 0.12) -> None:
        """Send a real key press; menus may ignore background messages."""
        self.check_stop()
        self.foreground_input().press(key, times=times, interval=interval)

    def hold(self, key: str, seconds: float) -> None:
        self.input.hold(key, seconds, stop=self.stopped)

    def click_ratio(self, x: float, y: float, after_sleep: float = 0.0) -> None:
        self.check_stop()
        self.input.click_norm(x, y, after_sleep=after_sleep)

    def click_region_center(
        self, box: tuple[float, float, float, float], after_sleep: float = 0.0
    ) -> None:
        x = (box[0] + box[2]) / 2
        y = (box[1] + box[3]) / 2
        self.click_ratio(x, y, after_sleep=after_sleep)

    def wheel(self, notches: int) -> None:
        width, height = self.width, self.height
        self.input.scroll_px(width // 2, height // 2, notches)

    def middle_click(self, after_sleep: float = 0.2) -> None:
        self.input.middle_click_norm(0.5, 0.5, after_sleep=after_sleep)

    def scroll_at(self, x: float, y: float, notches: int) -> None:
        self.input.scroll_norm(x, y, notches)

    def foreground_input(self) -> GameInput:
        """Real cursor/keyboard input used for the login screen.

        The client ignores window messages while it is still on the login
        screen, so the automatic login path always uses foreground input even
        when the selected task normally runs in the background.
        """
        if self.input.use_foreground:
            return self.input
        if self._foreground is None:
            self._foreground = GameInput(
                self.input.hwnd,
                self.input.client_size,
                use_foreground=True,
            )
        return self._foreground

    def click_foreground(
        self, x: float, y: float, after_sleep: float = 0.0
    ) -> None:
        self.check_stop()
        self.foreground_input().click_norm(
            x, y, down_time=0.15, after_sleep=after_sleep
        )

    # ----------------------------------------------------------------- text
    def require_ocr(self) -> None:
        if self.recognizer is None:
            raise RuntimeError("该任务需要 OCR，请在运行设置中启用 OCR")

    def texts(self, region=None) -> list[TextBox]:
        return self.ocr_region(*(region or (0.0, 0.0, 1.0, 1.0)))

    def find_text(self, *keywords: str, region=None) -> TextBox | None:
        if not keywords:
            return None
        for box in self.texts(region):
            if any(keyword in box.name for keyword in keywords):
                return box
        return None

    def has_text(self, *keywords: str, region=None) -> bool:
        return self.find_text(*keywords, region=region) is not None

    def click_text(self, *keywords: str, region=None, after_sleep: float = 0.6) -> bool:
        box = self.find_text(*keywords, region=region)
        if box is None:
            return False
        self.log_info(f"点击「{box.name}」")
        self.click(box=box, after_sleep=after_sleep)
        return True

    # ------------------------------------------------------------- pictures
    def _warn_missing_template(self, name: str) -> None:
        if name in self._missing_template_warned:
            return
        self._missing_template_warned.add(name)
        self.log_warning(f"缺少异环模板：{name}（后续不再重复提示）")

    def find(
        self,
        name: str,
        threshold: float = 0.72,
        box: tuple[float, float, float, float] | None = None,
        x_variance: float = 0.002,
        y_variance: float = 0.002,
    ) -> Box | None:
        if self._matcher is None or name not in self.templates:
            if self._matcher is not None and name not in self.templates:
                self._warn_missing_template(name)
            return None
        frame = self.frame if self.frame is not None else self.next_frame()
        if box is not None:
            result = self._matcher.find(
                name, frame, threshold=threshold, region=box, limit=1
            )
        else:
            result = self._matcher.find(
                name,
                frame,
                threshold=threshold,
                horizontal_variance=x_variance,
                vertical_variance=y_variance,
                limit=1,
            )
        return result if isinstance(result, Box) else None

    def find_many(
        self,
        name: str,
        box: tuple[float, float, float, float] | None = None,
        threshold: float = 0.72,
        y_variance: float = 0.002,
    ) -> list[Box]:
        if self._matcher is None or name not in self.templates:
            if self._matcher is not None and name not in self.templates:
                self._warn_missing_template(name)
            return []
        frame = self.frame if self.frame is not None else self.next_frame()
        result = self._matcher.find(
            name,
            frame,
            threshold=threshold,
            region=box,
            vertical_variance=y_variance,
            limit=0,
        )
        if isinstance(result, Box):
            return [result]
        return list(result or [])

    def template_ratios(self, name: str) -> tuple[float, float, float, float] | None:
        """Return a template's authored area as screen ratios."""
        if self.templates is None or name not in self.templates:
            return None
        meta = self.templates.meta(name)
        width = max(1, self.templates.screen_width)
        height = max(1, self.templates.screen_height)
        return (
            meta.x / width,
            meta.y / height,
            (meta.x + meta.width) / width,
            (meta.y + meta.height) / height,
        )

    def find_click(
        self,
        name: str,
        box: tuple[float, float, float, float] | None = None,
        threshold: float = 0.72,
        after_sleep: float = 0.4,
    ) -> bool:
        found = self.find(name, threshold=threshold, box=box)
        if found is None:
            return False
        self.click(box=found, after_sleep=after_sleep)
        return True

    def wait_for(
        self,
        name: str,
        time_out: float = 5.0,
        box: tuple[float, float, float, float] | None = None,
        threshold: float = 0.72,
        interval: float = 0.25,
    ) -> Box | None:
        deadline = time.time() + max(0.0, time_out)
        while True:
            self.check_stop()
            self.next_frame()
            found = self.find(name, threshold=threshold, box=box)
            if found is not None:
                return found
            if time.time() >= deadline:
                return None
            self.sleep(interval)

    def wait_gone(
        self,
        name: str,
        time_out: float = 5.0,
        box: tuple[float, float, float, float] | None = None,
        threshold: float = 0.72,
    ) -> bool:
        deadline = time.time() + max(0.0, time_out)
        while True:
            self.check_stop()
            self.next_frame()
            if self.find(name, threshold=threshold, box=box) is None:
                return True
            if time.time() >= deadline:
                return False
            self.sleep(0.25)

    def frame_crop(self, box: tuple[float, float, float, float]) -> np.ndarray | None:
        frame = self.frame if self.frame is not None else self.next_frame()
        if frame is None:
            return None
        return crop_ratio(frame, box)

    def find_color_percentage(
        self, box: tuple[float, float, float, float], color: dict
    ) -> float:
        return color_percentage(self.frame_crop(box), color)

    def find_color_regions(
        self,
        color: dict,
        box: tuple[float, float, float, float] | None = None,
        min_area: float = 0.002,
    ) -> list[Box]:
        """Find connected colour blobs and return them in frame coordinates."""
        area = box or (0.0, 0.0, 1.0, 1.0)
        crop = self.frame_crop(area)
        if crop is None or crop.size == 0:
            return []
        blue, green, red = cv2.split(crop[:, :, :3])
        mask = (
            (red >= color["r"][0])
            & (red <= color["r"][1])
            & (green >= color["g"][0])
            & (green <= color["g"][1])
            & (blue >= color["b"][0])
            & (blue <= color["b"][1])
        ).astype(np.uint8) * 255
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return []
        height, width = self.height, self.width
        offset_x, offset_y = round(area[0] * width), round(area[1] * height)
        limit = max(4, int(crop.shape[0] * crop.shape[1] * min_area))
        found = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w * h >= limit:
                found.append(Box(offset_x + x, offset_y + y, w, h, 1.0, "color_region"))
        return found

    # ------------------------------------------------------------ game state
    def frame_ready(self) -> bool:
        """Reject blank frames while the game is still starting up."""
        return (
            self.frame is not None
            and bool(self.frame.size)
            and float(self.frame.mean()) >= 2.0
        )

    def wait_for_stable_resolution(
        self, stable_seconds: float = 2.0, time_out: float = 20.0
    ) -> tuple[int, int] | None:
        """Wait until the client size stops changing.

        Remote-desktop and display-mode switches resize the game window while
        it is running.  Starting template matching or replaying normalised
        clicks during that resize makes the UI land in the wrong place.
        """
        deadline = time.time() + max(0.0, time_out)
        last: tuple[int, int] | None = None
        stable_since = time.time()
        while time.time() < deadline:
            self.check_stop()
            if self.refresh_quiet():
                size = (self.width, self.height)
                if size != last:
                    last = size
                    stable_since = time.time()
                elif time.time() - stable_since >= stable_seconds:
                    self.log_info(f"游戏画面分辨率已稳定：{size[0]}x{size[1]}")
                    return size
            else:
                last = None
            self.sleep(0.3)
        if last is not None:
            self.log_warning(f"游戏画面分辨率仍在变化，当前 {last[0]}x{last[1]}")
        return None

    def refresh_quiet(self) -> bool:
        """Grab a frame without logging every failed attempt."""
        try:
            frame = self.capture.grab()
        except Exception:
            return False
        if frame is None:
            return False
        self.frame = frame
        self.height, self.width = frame.shape[:2]
        self.emit_preview()
        return True

    def is_login_screen(self) -> bool:
        """Return True while the account login screen is showing.

        The gear icon is the stable anchor on the login screen.  A slightly
        wider search and an OCR fallback keep the flow automatic when the
        icon is dimmed during the transition or the client uses another
        locale.
        """
        if self.templates is not None and LOGIN_SETTING in self.templates:
            if (
                self.find(
                    LOGIN_SETTING,
                    threshold=0.72,
                    x_variance=0.02,
                    y_variance=0.02,
                )
                is not None
            ):
                return True
        if self.recognizer is not None:
            for box in self.texts(LOGIN_REGION):
                compact = box.name.replace(" ", "").lower()
                if any(keyword in compact for keyword in LOGIN_TEXTS):
                    return True
        return False

    def startup_screen_text(self) -> str:
        """Return OCR text from the title/loading strip under the world HUD."""
        if self.recognizer is None:
            return ""
        return "".join(
            box.name for box in self.texts(STARTUP_REGION)
        ).replace(" ", "")

    def is_startup_screen(self) -> bool:
        """True while the client is still on the title, update or check screen."""
        text = self.startup_screen_text()
        return any(keyword in text for keyword in STARTUP_TEXTS)

    def safe_to_continue(self) -> bool:
        return self.refresh_quiet() and self.frame_ready() and self.confirm_world()

    def confirm_world(self, *, fast_only=False) -> bool:
        """热切换时连续三帧强匹配可提前返回；冷登录和弱匹配保留原观察窗口。"""
        score = self.team_match_score()
        if score < .50:
            return False
        if self.is_login_screen() or self.is_startup_screen():
            return False
        if fast_only and (self._phone_menu_visible() or self.find("reward_popup", threshold=.72) is not None):
            return False
        size = self.width, self.height
        delay = 1.2
        if not self._login_active and score >= .70:
            for _ in range(2):
                self.sleep(.25)
                delay -= .25
                previous = self.frame
                if fast_only:
                    if not self.refresh_quiet() or self.frame is previous:
                        return False
                else:
                    self.next_frame()
                if ((self.width, self.height) != size or not self.frame_ready()
                        or self.is_login_screen() or self.is_startup_screen()
                        or self._phone_menu_visible() or self.find("reward_popup", threshold=.72) is not None):
                    return False
                score = self.team_match_score()
                if score < .50:
                    return False
                if score < .70:
                    break
            else:
                return True
        if fast_only:
            return False
        self.sleep(delay)
        self.next_frame()
        return (
            (self.width, self.height) == size
            and self.frame_ready()
            and self.is_in_team()
            and not self.is_login_screen()
            and not self.is_startup_screen()
            and not self._phone_menu_visible()
            and self.find("reward_popup", threshold=.72) is None
        )

    def handle_monthly_card(self) -> bool:
        """Dismiss/claim the monthly-card popup like the upstream task."""
        if self.is_in_team():
            return False
        now = time.time()
        if now < self._monthly_card_block_until:
            return False
        if self.find("monthly_card", threshold=0.72) is None:
            return False
        self.log_info("检测到月卡弹窗，正在自动领取")
        deadline = time.time() + 15.0
        claim_presses = 0
        esc_presses = 0
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            card_visible = self.find("monthly_card", threshold=0.72) is not None
            reward_visible = self.find("reward_popup", threshold=0.72) is not None
            # Handle the reward panel before the underlying monthly-card page;
            # otherwise clicking the page again can reopen the same panel
            # forever while the page remains visible.
            if reward_visible:
                if esc_presses >= 4:
                    break
                self.press_foreground("esc")
                esc_presses += 1
                self.sleep(1.2)
                continue
            if card_visible:
                if claim_presses < 2:
                    self.click_foreground(*MONTHLY_CARD_BUTTON, after_sleep=1.5)
                    claim_presses += 1
                    continue
                if esc_presses < 4:
                    self.press_foreground("esc")
                    esc_presses += 1
                    self.sleep(1.2)
                    continue
                break
            # Both overlays are gone; give the UI a moment to settle.
            self.sleep(1.0)
            self.next_frame()
            if self.find("monthly_card", threshold=0.72) is None:
                self._monthly_card_failures = 0
                self._monthly_card_block_until = 0.0
                self.log_info("月卡领取完成")
                return True
        self._monthly_card_failures += 1
        self._monthly_card_block_until = time.time() + 30.0
        self.log_warning(
            f"月卡弹窗 {self._monthly_card_failures} 次未关闭，暂停 30 秒后再试"
        )
        return False

    def handle_login_prompt(self) -> bool:
        """Handle the login screen or a monthly-card popup when present."""
        if self.handle_monthly_card():
            return True
        if not self.is_login_screen():
            return False
        now = time.time()
        if now - self._last_login_notice >= 15.0:
            self.log_info("检测到异环登录界面，正在自动进入游戏")
            self._last_login_notice = now
        self._login_active = True
        self.click_foreground(*LOGIN_BUTTON, after_sleep=3.0)
        return True

    def dismiss_obtained_popup(self) -> bool:
        """Close the "获得物品" overlay that hides the world HUD.

        Escape does not dismiss this panel; the game asks for a click on the
        empty area around it.  While it stays open the health bar is hidden,
        so the world check would otherwise wait until its timeout.
        """
        if self.find("reward_popup", threshold=0.72) is None:
            return False
        self.log_info("关闭获得物品弹窗")
        for attempt in range(3):
            if attempt == 0:
                self.click_ratio(0.5, 0.76, after_sleep=0.8)
            else:
                self.click_foreground(0.5, 0.76, after_sleep=0.8)
            self.next_frame()
            if self.find("reward_popup", threshold=0.72) is None:
                return True
        self.log_warning("获得物品弹窗未能关闭，继续等待")
        return False

    def ensure_login_if_needed(self, time_out: float = 600.0) -> bool:
        """Log in when the client is on the login screen.

        Unlike :meth:`ensure_main` this never presses Escape, so it is safe to
        call before a task that starts inside a minigame screen.  It returns
        ``False`` immediately when the client is not logging in, letting the
        caller continue with its normal scene detection.
        """
        self.check_stop()
        ready_deadline = time.time() + 30.0
        while time.time() < ready_deadline:
            if self.refresh_quiet() and self.frame_ready():
                break
            self.sleep(1.0)
        else:
            return False
        if (
            self.is_in_team()
            and not self.is_startup_screen()
            and not self.is_login_screen()
        ):
            if self._login_active:
                self._login_active = False
                self.log_info("异环自动登录完成，已进入大世界")
            return True
        if not self.is_login_screen() and not self.handle_monthly_card():
            return False

        deadline = time.time() + max(30.0, time_out)
        while time.time() < deadline:
            self.check_stop()
            if not self.refresh_quiet() or not self.frame_ready():
                self.sleep(1.0)
                continue
            if (
                self.is_in_team()
                and not self.is_startup_screen()
                and not self.is_login_screen()
            ):
                if self._login_active:
                    self._login_active = False
                    self.log_info("异环自动登录完成，已进入大世界")
                return True
            if self.handle_login_prompt():
                continue
            self.sleep(1.0)
        raise RuntimeError("自动登录超时，请检查异环客户端是否停在登录界面")

    def is_in_team(self) -> bool:
        # 同一区域只需匹配一次，取最大分数与原来允许的最低分比较。
        return self.team_match_score() >= .50

    def team_match_score(self) -> float:
        """Best available health-bar score within the team HUD."""
        found = self.find("health_bar_slash", threshold=0.0, box=TEAM_BAR_BOX)
        return float(found.confidence) if found is not None else 0.0

    def find_confirm(self, box: tuple[float, float, float, float] | None = None) -> Box | None:
        for name in ("confirm_btn_1", "confirm_btn_2"):
            found = self.find(name, threshold=0.7, box=box)
            if found is not None:
                return found
        return None

    def wait_click_confirm(
        self,
        pre_action=None,
        box: tuple[float, float, float, float] = (0.641, 0.61, 0.713, 0.698),
        time_out: float = 10.0,
        settle_time: float = 1.0,
        raise_if_not_found: bool = True,
    ) -> bool:
        deadline = time.time() + max(0.0, time_out)
        while True:
            self.check_stop()
            if pre_action is not None:
                pre_action()
                pre_action = None
            self.next_frame()
            button = self.find_confirm(box=box)
            if button is not None:
                self.click(box=button, after_sleep=settle_time)
                return True
            if time.time() >= deadline:
                if raise_if_not_found:
                    raise RuntimeError("等待确认按钮超时")
                return False
            self.sleep(0.25)

    def _phone_menu_visible(self) -> bool:
        # The animated phone can briefly resemble the HP slash. Require the
        # menu header as well as a phone icon or multiple menu labels.
        if self.recognizer is None or not self.has_text(
            "猎人等级", "獵人等級", region=(0.32, 0.05, 0.68, 0.16)
        ):
            return False
        if self.find("esc_option", threshold=0.55, box=(0.72, 0.63, 0.97, 0.93)):
            return True
        text = "".join(box.name for box in self.texts((0.73, 0.41, 0.97, 0.78)))
        return sum(word in text for word in ("商城", "角色", "公告", "羁遇", "编队", "好友", "时间系统")) >= 2

    def ensure_main(self, time_out: float = 600.0) -> None:
        tick = time.monotonic()
        previous_size = self.__dict__.pop("_verified_world_size", None)
        try:
            # 同一任务内再次回到世界，只有尺寸未变、三张独立画面都通过强匹配才跳过尺寸等待。
            if previous_size and not self._login_active and time_out >= .5:
                self.check_stop()
                previous = self.frame
                if (self.refresh_quiet() and self.frame is not previous
                        and (self.width, self.height) == previous_size and self.frame_ready()
                        and self.confirm_world(fast_only=True)):
                    self._verified_world_size = previous_size
                    return
            self._wait_for_world(time_out)
            self._verified_world_size = self.width, self.height
        finally:
            self.__dict__.setdefault("timings", []).append({
                "phase": "等待大世界", "ms": round((time.monotonic() - tick) * 1000, 3),
            })

    def _wait_for_world(self, time_out: float) -> None:
        """Wait for the world, logging in automatically when necessary.

        The timeout covers a cold launch: the client needs to reach the login
        screen, accept the saved account and load the open world.  Pressing
        Escape is only used once the login screen is gone so it cannot open a
        settings dialog over the login button.
        """
        # 冷启动可能迟于原来的 20 秒尺寸检查，仍保留调用方提供的加载预算。
        size = self.wait_for_stable_resolution(time_out=max(20.0, time_out))
        if size is None:
            raise RuntimeError("异环窗口尺寸未稳定，已停止等待大世界")
        self.status("等待回到大世界")
        deadline = time.time() + max(2.0, time_out)
        # Give the client a few seconds to render the login screen or finish
        # its initial load before sending Escape.
        last_esc = time.time() + 5.0
        last_notice = 0.0
        esc_attempts = 0
        esc_pause_logged = False
        menu_closes = 0
        next_menu_check = 0.0
        suspect_menu = False
        while time.time() < deadline:
            self.check_stop()
            if not self.refresh_quiet() or not self.frame_ready():
                now = time.time()
                if now - last_notice >= 15.0:
                    self.log_info("正在等待异环窗口画面…")
                    last_notice = now
                self.sleep(1.0)
                continue
            if (self.width, self.height) != size:
                size = self.wait_for_stable_resolution(time_out=min(20, max(0, deadline - time.time())))
                if size is None:
                    raise RuntimeError("异环窗口尺寸变化后未稳定，未发送输入")
                continue
            if self.dismiss_obtained_popup():
                continue
            now = time.time()
            if (esc_attempts or self._login_active or suspect_menu) and now >= next_menu_check:
                next_menu_check = now + 2.0
                if self._phone_menu_visible() and not self.is_startup_screen() and not self.is_login_screen():
                    if menu_closes < 2 and now - last_esc >= 1.5:
                        self.log_info("识别到手机菜单，按 Esc 返回大世界")
                        self.press_foreground("esc")
                        last_esc = time.time()
                        menu_closes += 1
                        # No blind Esc after this one: the HUD fades in slowly.
                        esc_attempts = 6
                        esc_pause_logged = True
                    self.sleep(1.5)
                    continue
            if self.is_in_team():
                if self.confirm_world():
                    if self._login_active:
                        self._login_active = False
                        self.log_info("异环自动登录完成，已进入大世界")
                    return
                suspect_menu = True
                if (self.width, self.height) != size:
                    continue
                if self.is_startup_screen() or self.is_login_screen():
                    # A cold launch can briefly match the health bar on the
                    # title artwork.  Keep waiting (and press the login button
                    # once it appears) instead of starting the task early.
                    if self.handle_login_prompt():
                        continue
                    now = time.time()
                    if now - last_notice >= 15.0:
                        last_notice = now
                        self.log_info("正在等待异环登录与资源校验完成…")
                    self.sleep(1.0)
                    continue
                continue
            if self.handle_login_prompt():
                continue
            if self.is_startup_screen():
                # Resource check and title screens ignore Escape; keep the
                # client focused and wait for the login button instead of
                # opening a settings dialog over the loading screen.
                now = time.time()
                if now - last_notice >= 15.0:
                    last_notice = now
                    self.log_info("正在等待异环登录与资源校验完成…")
                self.sleep(1.0)
                continue
            now = time.time()
            if esc_attempts >= 6 and now - last_notice >= 15.0:
                last_notice = now
                self.log_info(
                    f"等待大世界：队伍栏匹配 {self.team_match_score():.2f}"
                )
            if esc_attempts < 6 and time.time() - last_esc >= 2.0:
                # Try background Escape first; it is enough for most menus and
                # does not steal focus from another window.  Fall back to a
                # real key press only when the first attempts are ignored.
                if esc_attempts < 2:
                    self.press("esc")
                else:
                    self.press_foreground("esc")
                esc_attempts += 1
                last_esc = time.time()
            elif esc_attempts >= 6 and not esc_pause_logged:
                esc_pause_logged = True
                self.log_warning(
                    "连续 Esc 后仍未识别到队伍栏或登录界面，已暂停发送 Esc，"
                    "继续等待画面变化。"
                )
                self.screenshot("nte_wait_world")
            self.sleep(0.6)
        self.check_stop()
        raise RuntimeError("未检测到队伍栏，请先进入大世界并保持游戏窗口可见")

    def wait_in_team(self, time_out: float = 300.0, interval: float = 0.5) -> bool:
        deadline = time.time() + max(2.0, time_out)
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.is_in_team():
                return True
            self.sleep(interval)
        return False

    # ------------------------------------------------------------ navigation
    def open_esc_panel(self, time_out: float = 5.0, attempts: int = 3) -> bool:
        """Open the Escape menu, retrying when the first press is swallowed.

        Menus opened right after a previous task often ignore the first
        foreground Escape.  Pressing again also closes any stale panel that
        was left behind, so each attempt starts from a predictable state.
        """
        for attempt in range(max(1, attempts)):
            self.check_stop()
            self.press_foreground("esc")
            self.sleep(1.0)
            if self.wait_for("esc_option", time_out=time_out, threshold=0.3) is not None:
                return True
            if attempt + 1 < attempts:
                self.log_info("菜单未出现，重新按 Esc")
                self.sleep(0.5)
        return False

    def open_panel(self, key: str, panel: str, time_out: float = 6.0) -> bool:
        self.ensure_main()
        self.press(key)
        self.sleep(1.0)
        return self.wait_for(panel, time_out=time_out) is not None

    def open_map(self, zoom: str = "mid") -> bool:
        deadline = time.time() + 30
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.find("map_zoom_in", threshold=0.7) is not None:
                break
            self.press("m")
            self.sleep(2.0)
        else:
            return False
        self.sleep(1.0)
        if zoom == "max":
            self.click_ratio(0.050, 0.372, after_sleep=0.5)
        elif zoom == "mid":
            self.click_ratio(0.050, 0.526, after_sleep=0.5)
        elif zoom == "low":
            self.click_ratio(0.050, 0.590, after_sleep=0.5)
        return True

    def click_travel(self, time_out: float = 10.0) -> bool:
        button = self.find_travel_button()
        deadline = time.time() + max(1.0, time_out)
        while button is None and time.time() < deadline:
            self.check_stop()
            self.next_frame()
            button = self.find_travel_button()
            if button is None:
                self.sleep(0.2)
        if button is None:
            self.log_warning("地图上没有找到传送按钮")
            self.screenshot("map_travel_missing")
            return False
        deadline = time.time() + 20
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.find_travel_button() is None:
                return True
            self.click(box=button, after_sleep=0.4)
            self.sleep(1.6)
            button = self.find_travel_button() or button
        self.log_warning("点击传送后按钮仍未消失")
        self.screenshot("map_travel_stuck")
        return False

    def find_travel_button(self):
        """Match the map travel button using the same expanded region as upstream."""
        if self.templates is None or "teleport" not in self.templates:
            return None
        template = self.templates.get("teleport")
        width, height = self.width, self.height
        box_width = template.width
        expanded_width = box_width - (template.x - round(0.99 * width))
        y_offset = -box_width * 0.2
        region = (
            template.x / width,
            (template.y + y_offset) / height,
            (template.x + expanded_width) / width,
            (template.y + template.height) / height,
        )
        return self.find("teleport", threshold=0.7, box=region)

    def map_teleport(
        self,
        box: tuple[float, float, float, float],
        zoom: str = "low",
        time_out: float = 5.0,
    ) -> bool:
        if not self.open_map(zoom=zoom):
            return False
        point = None
        deadline = time.time() + max(1.0, time_out)
        while time.time() < deadline and point is None:
            self.next_frame()
            for name in ("map_big_teleport", "map_small_teleport"):
                point = self.find(name, threshold=0.7, box=box)
                if point is not None:
                    break
            if point is None:
                self.sleep(0.3)
        if point is None:
            return False
        self.click(box=point, after_sleep=1.0)
        if not self.click_travel():
            return False
        return self.wait_in_team()

    def open_f1_domain(self) -> bool:
        for _attempt in range(3):
            if self._open_f1_domain_once():
                return True
            self.ensure_main()
        return False

    def _open_f1_domain_once(self) -> bool:
        if not self.open_panel("f1", "f1_panel"):
            self.log_warning("无法打开 F1 面板")
            return False
        self.sleep(0.5)
        entry = self._find_f1_domain_entry()
        if entry is None:
            self.log_warning("F1 面板中未匹配到副本入口")
            return False
        x, y = entry
        self.click_ratio(x / self.width, y / self.height, after_sleep=0.8)
        deadline = time.time() + 10
        while time.time() < deadline:
            self.check_stop()
            self.next_frame()
            if self.find(
                "stamina_icon",
                threshold=0.8,
                x_variance=0.1,
                y_variance=0.025,
            ) is not None:
                return True
            self.sleep(0.25)
        self.log_warning("进入副本页后未识别到体力图标")
        self.screenshot("f1_domain_missing")
        return False

    def _find_f1_domain_entry(self) -> tuple[int, int] | None:
        """Match the binarized F1 domain icon like the upstream task."""
        if self.templates is None or "f1_domain" not in self.templates:
            return None
        frame = self.frame if self.frame is not None else self.next_frame()
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = (
            round(0.031641 * width),
            round(0.129861 * height),
            round(0.080469 * width),
            round(0.874306 * height),
        )
        area = frame[max(0, y1) : min(height, y2), max(0, x1) : min(width, x2)]
        template = self.templates.get("f1_domain").image
        if area.size == 0 or template.size == 0:
            return None
        gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        for invert in (False, True):
            flag = cv2.THRESH_BINARY_INV if invert else cv2.THRESH_BINARY
            _, mask = cv2.threshold(gray, 20, 255, flag)
            binary = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)
            if binary.shape[0] > area.shape[0] or binary.shape[1] > area.shape[1]:
                continue
            result = cv2.matchTemplate(area, binary, cv2.TM_CCOEFF_NORMED)
            np.nan_to_num(result, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
            _, score, _, location = cv2.minMaxLoc(result)
            if score >= 0.8:
                return (
                    x1 + location[0] + template.shape[1] // 2,
                    y1 + location[1] + template.shape[0] // 2,
                )
        return None

    def find_interactable(self) -> Box | None:
        region = self._interactable_region()
        pink = self.find_color_regions(INTERAC_PINK, box=region, min_area=0.002)
        if pink:
            return max(pink, key=lambda item: item.width * item.height)
        return self.find("interactable", threshold=0.45, box=region)

    def _interactable_region(self) -> tuple[float, float, float, float]:
        if self.templates is None or "interactable" not in self.templates:
            return (0.0, 0.0, 1.0, 1.0)
        template = self.templates.get("interactable")
        width, height = self.width, self.height
        return (
            (template.x - template.width * 0.3) / width,
            (template.y - template.height * 2.5) / height,
            (template.x + template.width * 1.3) / width,
            (template.y + template.height * 3.5) / height,
        )

    def send_interact(self) -> bool:
        if self.find_interactable() is None:
            return False
        self.press("f")
        self.sleep(0.6)
        return True

    # ----------------------------------------------------------------- misc
    def minutes_left(self, started: float, minutes: float) -> bool:
        return time.time() - started < max(0.0, minutes) * 60

    def get_stamina(self) -> int:
        """Read the current stamina value from the domain page."""
        if self.recognizer is None:
            self.log_warning("未启用 OCR，无法识别体力")
            return -1
        self.next_frame()
        found = -1
        for box in self.ocr_region(*STAMINA_REGION):
            text = box.name.replace(" ", "")
            match = STAMINA_RE.search(text)
            if match:
                found = int(match.group(1))
        if found < 0:
            self.log_warning("未能识读体力数值")
        return found


class NteDailyStep(NteTask):
    """A daily action that can also run on its own."""

    def run_step(self) -> bool:
        raise NotImplementedError

    def run(self) -> None:
        self.ensure_main()
        self.status(self.name)
        ok = self.run_step()
        self.status("已完成" if ok else "失败")
        if not ok:
            raise RuntimeError(f"{self.name}未完成")
