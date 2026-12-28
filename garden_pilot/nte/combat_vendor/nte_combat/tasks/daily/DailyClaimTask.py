import cv2
import numpy as np
from gpcore import (
    Box,
    CannotFindException,
    TaskDisabledException,
    WaitFailedException,
)

from nte_combat.Labels import Labels
from nte_combat.tasks.BaseStaminaTask import BaseStaminaTask


# 探索指南任务卡片的领取按钮位于底部一行; 按钮是粉色胶囊, 高度远小于
# 选中卡片的粉色描边, 用宽高比与尺寸可以稳定区分.
ACTIVITY_CLAIM_ROW = (0.06, 0.70, 0.95, 0.87)
CLAIM_PILL_HSV = ((140, 55, 90), (175, 255, 255))


class DailyClaimTask(BaseStaminaTask):
    CONF_CLAIM_MAIL = "邮件"
    CONF_CLAIM_ACTIVITY = "活跃度奖励"
    CONF_CLAIM_BATTLE_PASS = "环期任务奖励"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常领取"
        self.description = "领取每日邮件和奖励"
        self.visible = False
        self.default_config.update(
            {
                self.CONF_CLAIM_MAIL: True,
                self.CONF_CLAIM_ACTIVITY: True,
                self.CONF_CLAIM_BATTLE_PASS: True,
            }
        )

    def run(self):
        super().run()
        try:
            if not self.do_run():
                raise RuntimeError("领取子项或返回大世界未确认")
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error("DailyClaimTask error", e)
            raise

    def do_run(self) -> bool:
        self.claim_results = {}
        tasks = {
            self.CONF_CLAIM_MAIL: self.claim_mail,
            self.CONF_CLAIM_ACTIVITY: self.claim_activity_rewards,
            self.CONF_CLAIM_BATTLE_PASS: self.claim_battle_pass_rewards,
        }
        for key, task in tasks.items():
            if not self.config.get(key, True):
                continue
            self.ensure_main(check_exit=True)
            try:
                self.claim_results[key] = task() is True
            except (CannotFindException, WaitFailedException) as error:
                self.log_error(f"领取失败: {key}", error)
                self.claim_results[key] = False
        # 停止或未知异常时不补按返回。
        returned = self._return_to_world()
        return returned and all(self.claim_results.values())

    def _return_to_world(self, attempts: int = 4) -> bool:
        for _ in range(attempts):
            if self.is_in_team():
                return True
            self.send_key("esc", after_sleep=0.8)
            self.next_frame()
        return self.is_in_team()

    def open_mail_panel(self):
        def action():
            self.openESCpanel()
            self.operate_click(*self.pos.panels.esc.mail)
            self.sleep(0.5)
            return self.wait_panel(Labels.mail_panel)

        self.log_info("正在打开邮件面板")
        result = self.retry_on_action(action, self.ensure_main)
        if not result:
            self.log_error("无法找到邮件面板", notify=True)
            raise CannotFindException("can't find mail panel")
        return result

    def claim_mail(self):
        self.log_info("正在领取邮件奖励")
        self.open_mail_panel()
        self.operate_click(0.1289, 0.9299)
        self.sleep(1)
        self.send_key("esc", after_sleep=0.8)
        return True

    def _claim_pills(self):
        """Return claimable pink reward pills in the activity task row."""
        frame = self.frame
        if frame is None:
            frame = self.next_frame()
        if frame is None:
            return []
        box = self.box_of_screen(*ACTIVITY_CLAIM_ROW)
        image = box.crop_frame(frame)
        if image is None or image.size == 0:
            return []
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array(CLAIM_PILL_HSV[0], dtype=np.uint8),
            np.array(CLAIM_PILL_HSV[1], dtype=np.uint8),
        )
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), dtype=np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        scale = max(0.5, self.width / 2560.0)
        min_width, max_width = 90 * scale, 420 * scale
        min_height, max_height = 36 * scale, 120 * scale
        pills = []
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            if not (min_width <= width <= max_width and min_height <= height <= max_height):
                continue
            if width / max(1, height) < 2.0:
                continue
            pills.append(Box(box.x + x, box.y + y, width, height, 1.0, "claim_pill"))
        return sorted(pills, key=lambda item: item.x)

    def claim_activity_rewards(self):
        self.log_info("正在领取活跃度奖励")
        self.open_f1_activity()

        self.set_daily_failure_reason(None)
        claimed = 0
        misses = 0
        for _ in range(12):
            self.next_frame()
            claim = self.find_one(Labels.f1_activity_mission, box=Labels.box_f1_activity_claim)
            pills = [claim] if claim else self._claim_pills()
            if not pills:
                # A claim animation or a short reward toast can hide the row
                # for a moment; only stop after several empty scans.
                misses += 1
                if misses >= 3:
                    break
                self.sleep(1.0)
                continue
            misses = 0
            self.operate_click(pills[0], after_sleep=0.9)
            claimed += 1

        # Claiming a task card adds activity points, which unlocks the gift
        # icons on the progress track above.  Claim those gifts afterwards,
        # rightmost first, until none are lit.
        milestones = 0
        misses = 0
        for _ in range(8):
            self.next_frame()
            icons = self.activity_reward_boxes()
            if not icons:
                misses += 1
                if misses >= 2:
                    break
                self.sleep(1.0)
                continue
            misses = 0
            target = icons[-1]
            # 动画很短时可能漏掉面板消失的那一帧，仍以回到面板后的领取标记为准。
            self.wait_until(
                lambda: not self.find_one(Labels.f1_activity_panel),
                pre_action=lambda: self.operate_click(target, interval=1),
                time_out=3,
            )
            self.sleep(0.5)
            self.wait_until(
                lambda: self.find_one(Labels.f1_activity_panel),
                pre_action=lambda: self.operate_click(target, interval=1),
                time_out=5, raise_if_not_found=True,
            )
            self.sleep(0.5)
            milestones += 1

        self.sleep(0.8)
        self.next_frame()
        confirmed = self.find_one(Labels.f1_activity_claimed, box=Labels.box_f1_activity_100)
        remaining = self._claim_pills()
        remaining_icons = self.activity_reward_boxes()
        self.sleep(0.3)
        self.send_key("esc", after_sleep=0.8)
        if not confirmed:
            reason = "100 活跃度奖励未确认领取"
            self.set_daily_failure_reason(reason)
            self.log_warning(reason)
            return False
        if remaining or remaining_icons:
            self.log_warning(
                f"活跃度奖励仍有 {len(remaining)} 项任务奖励、"
                f"{len(remaining_icons)} 个进度礼物未领取"
            )
            return False
        if milestones:
            self.log_info(f"已领取 {milestones} 个活跃度进度礼物")
        if claimed:
            self.log_info(f"已领取 {claimed} 项活跃度奖励")
        else:
            self.log_info("活跃度暂无可领取奖励")
        return True

    def activity_reward_boxes(self):
        """Return the bright milestone gift icons on the activity track.

        Locked icons are dark grey; an unlocked icon lights up.  Brightness
        is used instead of a white colour range so a golden glow is found too.
        """
        frame = self.frame
        if frame is None:
            return []
        box = self.get_box_by_name(Labels.box_f1_activity_reward)
        if box is None:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _, mask = cv2.threshold(gray, 170, 255, cv2.THRESH_BINARY)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        found = []
        for contour in contours:
            x, y, width, height = cv2.boundingRect(contour)
            if width < 20 or height < 20:
                continue
            if width > box.width * 0.2:
                continue
            if not 0.5 <= width / max(1, height) <= 2.0:
                continue
            center_x = x + width / 2
            center_y = y + height / 2
            # The gift icon sticks out slightly above the progress-track box.
            if not (
                box.x <= center_x <= box.x + box.width
                and box.y - box.height <= center_y <= box.y + box.height
            ):
                continue
            found.append(Box(x, y, width, height, 1.0, "activity_milestone"))
        found.sort(key=lambda item: item.x)
        if found:
            self.draw_boxes("activity_milestone", found)
        return found

    def get_activity_reward_box(self):
        boxes = self.activity_reward_boxes()
        return boxes[-1] if boxes else None

    def claim_battle_pass_rewards(self):
        def action():
            self.openF2panel()
            self.operate_click(*self.pos.panels.f2.mission)
            self.sleep(0.5)
            return self.wait_panel(Labels.f2_mission_panel)

        self.log_info("正在领取环期任务奖励")
        result = self.retry_on_action(action, self.ensure_main)
        if not result:
            self.log_error("无法找到环期任务面板")
            return False
        self.operate_click(0.8777, 0.8187)
        self.sleep(1)
        self.operate_click(0.0570, 0.2333)
        self.sleep(1)
        self.operate_click(0.6934, 0.8229)
        self.sleep(1)
        self.send_key("esc", after_sleep=0.8)
        return True
