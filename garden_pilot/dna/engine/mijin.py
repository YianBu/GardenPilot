from .ui_icons import FluentIcon
import re
import time

from gpcore import Logger, TaskDisabledException
from .ui_defs import COORD, REF_HEIGHT, REF_WIDTH
from .one_time import DNAOneTimeTask
from .base_combat import BaseCombatTask
from .commissions import CommissionsTask
from .menu_nav import DnaMenuNavigationMixin, ocr_label
from .char_rotation import rotations_for
from .char_rotation_mixin import CharacterRotationMixin

logger = Logger.get_logger(__name__)


# 自定义序列的配置项与默认值
CUSTOM_SEQUENCE_KEY = "自定义序列"
DEFAULT_CUSTOM_SEQUENCE = "长按战技:1, 战技:1, 终结技:1"
# 一轮最多打多久（秒）：超了就主动退本、重开一轮（「超时时间」配置的默认值）
ROUND_TIMEOUT_SECONDS = 180
# 进本之后、放技能序列之前先稳多久（默认值，可在「进本等待(秒)」里改）：
# 进关动画/落地收尾期间按键会被吃掉
# 默认 0 秒：开局那 1 秒交给「挂机模式 = 开局向前走」的走位占掉（见 __init__）
MISSION_SETTLE_DEFAULT = 0.0
MISSION_SETTLE_KEY = "进本等待(秒)"

# ---- 迷津各页面的文案 ----
# 整屏 OCR 后按子串判断。这几句在各自页面上唯一、互不重叠，所以就是最省事的界面判据。
TEXT_ENTER = "坠入深渊"            # 模式首页 -> 进本（点它开始一轮）
TEXT_START = "开始探索"            # 难度选择页 -> 开始探索
TEXT_ESC_EXIT = "退出结算"         # 局内 ESC 菜单 -> 退出结算（优先按这几个字点）
# 同一套 ESC 菜单的其它按钮：万一「退出结算」这四个字没被 OCR 认出来，
# 靠这几个字也能判定"菜单开了"，再去点「退出结算」的位置（固定坐标兜底）。
TEXT_ESC_MENU = ("继续游戏", "角色技能", "暂离")
TEXT_CONFIRM_TITLE = "退出委托"    # 「退出委托」二次确认弹窗
TEXT_CONFIRM_HINT = "是否结束当前探索并结算"
# 道具弹窗 / 「确定」之后的过场 / 结算页 / 获得物品：点空白处关闭。
# 云游戏实拍里文案可能是「点击空白处关闭」或「点击空白区域关闭」，两者都要认。
TEXT_CLOSE_HINTS = (
    "点击空白处关闭",
    "点击空白区域关闭",
    "点击空白处",
    "点击空白区域",
    "点击任意处",
    "点击屏幕",
)
TEXT_CLOSE_HINT = TEXT_CLOSE_HINTS[0]  # 兼容旧引用
# 打完一关：「获得烛芯」的弹窗就是打完一关那一刻；弹窗点掉之后目标栏会变成
# 「前往下一层深渊」，两个都当判据（弹窗是短命的，只看它容易漏）。
# 进本画面上也会出现「前往下一层深渊」，所以真正的闸门是下面的
# WAVE_DONE_MIN_ROUND_SECONDS + 已经放过技能序列（见 wave_done_now）。
TEXT_WAVE_DONE = ("获得烛芯", "前往下一层深渊")
# 阵亡界面（中间偏下那颗「复苏」按钮）：出现就说明这一把死了
TEXT_REVIVE = "复苏"
# 检测到阵亡后等多久再退本
REVIVE_EXIT_DELAY = 1.0
# 结算页的收益列：「时之纺线」这四个字（用它认出结算页，再读它正上方那个数字）
TEXT_SPINLINE = "时之纺线"
# 每周奖励：主界面左上礼物 -> 本周行迹 -> 全部领取 -> 奖励弹窗点空白关闭
TEXT_WEEK_TRAIL = "本周行迹"
TEXT_GIFT_HOME = "坠入深渊"
REWARD_GIFT_COORD = (111, 300)
# 本周行迹页右下「全部领取」按钮（OCR 读不到文字时的兜底坐标，1600x900 基准）
REWARD_CLAIM_ALL_COORD = (1292, 718)
TEXT_CLAIM_ALL = "全部领取"
# 迷津主界面独有字样：右下「坠入深渊」按钮 / 左侧「命运纺锤」入口。
# 不能拿「迷津」当判据——歧路足音菜单页、活动页都有「迷津」两字，会误点。
TEXT_MIJIN_MAIN = ("坠入深渊", "命运纺锤")
# 点礼物后等「本周行迹」出现的时间；超时才重试点击（云游戏点击可能被吞）。
REWARD_PANEL_WAIT = 2.5
REWARD_GIFT_MAX_TRIES = 5
# 点过「全部领取」后等奖励弹窗出现的时间；超时且按钮还在才重点。
REWARD_AFTER_CLAIM_WAIT = 4.0
REWARD_ALL_MAX_TRIES = 3
# 领奖阶段认不出页面时，静默等待多久再按 ESC 回退（不盲点空白，避免误点菜单）。
REWARD_UNKNOWN_ESC_AFTER = 10.0
# 打完一关至少要等进本这么久才认（一波怎么都要打几十秒）：防止进本过渡画面上的
# 零碎文字触发误判。另外还必须已经进本放过技能序列（sequence_done）。
WAVE_DONE_MIN_ROUND_SECONDS = 3.0

# 局内判据：左下角的角色等级 LV.xx（难度选择页的 Lv.30~80 在右上列表、ESC 菜单里的
# LV.80 在中部，都不在左下角这个区域里）
LV_PATTERN = re.compile(r"^[Ll][Vv]\s*\.?\s*\d+$")
LV_MAX_X_RATIO = 0.2      # 框左边要落在屏宽左侧 20% 以内
LV_MIN_BOTTOM_RATIO = 0.9  # 框底要落在屏高下面 10% 以内

# 整屏 OCR 的节流间隔（秒）：OCR 本身比这慢时以 OCR 为准
OCR_INTERVAL = 0.5

# ---- 从大世界走进迷津入口 ----
# 大世界判据在 DnaMenuNavigationMixin.is_open_world()：右上角那排图标里的音乐图标
# 模板（局内同位置是别的按钮）；迷津局内也有左下角 Lv.xx，光看等级会误把大世界当局内。
TEXT_MIJIN_NAV = "歧路足音"       # 最上层页签
TEXT_MIJIN_GO = "前往"             # 图6 迷津卡片右下角


class AutoMijinTask(DnaMenuNavigationMixin, CharacterRotationMixin, DNAOneTimeTask, CommissionsTask,
                    BaseCombatTask):
    weekly_progress_check = False

    character_config_key = "使用角色"
    """全自动「迷津」（肉鸽模式）。

    一轮的流程（按用户给的实拍图）：
      模式首页「坠入深渊」-> 难度选择页「开始探索」-> 进本（默认先开局向前走 1 秒）后放一次角色技能序列
      -> 道具弹窗点空白处关闭 -> 打完一波按 ESC -> 菜单点「退出结算」
      -> 二次确认点「确定」-> 再点一次空白处关闭 -> 结算页点空白处关闭 -> 回到模式首页

    兜底：一轮打超过「超时时间」秒还没结束，就主动退本重开（走同一套退出流程）。
    「点击空白处关闭」不止一屏（结算、道具弹窗，以及点完「确定」之后还会再出一屏），
    所以这条判据是"见到就点"，连续几屏都会一屏一次地被接住。

    技能不走「全局技能计时器」，而是按「使用角色」选中的角色序列释放（一轮只放一次）。
    界面判据全部用整屏 OCR 的文案（见上面的 TEXT_*），点击坐标放在 src/dna_ui/Defs.py 的 COORD。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = "icons/tasks/auto_mijin.svg"
        self.name = "自动迷津"
        self.description = "全自动"
        self.group_name = "活动"
        self.group_icon = FluentIcon.GAME

        # 一轮打太久的兜底：超时就主动退本、重开一轮。
        # 放在最前面，界面上这一项就排在「挂机模式」之前（配置顺序 = default_config 的插入顺序）
        self.default_config.update({"超时时间": ROUND_TIMEOUT_SECONDS})
        self.config_description.update({"超时时间": "超时后将重启任务（0 = 不限制）"})
        self.default_config.update({"轮次": 5})
        self.config_description.update({"轮次": "打满多少局后停止（默认 5，0 = 不限制）"})

        self.setup_mission_start_config()
        # 肉鸽里没有站在原地的空间，去掉「随机游走」这条用不上的配置
        self.default_config.pop("随机游走", None)
        self.config_description.pop("随机游走", None)

        # 默认「开局向前走」1 秒：进本就按住 W 走一下，正好把进关动画那段
        # 「按键会被吃掉」的时间占掉，所以「进本等待(秒)」默认给 0
        self.default_config.update({"挂机模式": "开局向前走", "开局向前走": 1.0})

        # 进本后等几秒再放技能（进关动画期间按键会被吃掉）
        self.default_config.update({MISSION_SETTLE_KEY: MISSION_SETTLE_DEFAULT})
        self.config_description.update({
            MISSION_SETTLE_KEY: "进本后等几秒再放技能（进关动画期间按键会被吃掉）",
        })

        # 角色手法：每个角色一套自己的技能序列，和「全局技能设定」无关
        self.rotation_table = {"止流": rotations_for("mijin")["止流"]}
        self.default_config.update({
            "使用角色": "止流",
            CUSTOM_SEQUENCE_KEY: DEFAULT_CUSTOM_SEQUENCE,
        })
        self.config_type["使用角色"] = {
            "type": "drop_down",
            "options": ["止流"],
        }
        self.config_description.update({
            "使用角色": "选择角色后按该角色的手法释放技能，不走全局技能计时器",
            CUSTOM_SEQUENCE_KEY: "每一步写成「技能:等待秒数」，逗号分隔。例：长按战技:1, 战技:1, 终结技:1",
        })

        # 云游戏实拍帧糊、模板分低，识别弹窗会有假阴性，给足重试轮次
        self.action_timeout = 20
        self.screen_boxes = []
        self.screen_texts = []
        self.next_ocr = 0.0
        self.pending_esc = False
        self.round_start_time = 0.0
        self.next_timeout_esc = 0.0
        self.sequence_settled = False
        self.total_spinline = 0
        self.settlement_counted = False
        # 每周领奖状态
        self.reward_claim_pending = False
        self.reward_gift_clicked = False
        self.reward_gift_attempts = 0
        self.reward_gift_clicked_at = 0.0
        self.reward_all_clicked = False
        self.reward_popup_closed = False
        self.reward_all_attempts = 0
        self.reward_all_clicked_at = 0.0
        self.reward_unknown_since = 0.0
        self.reward_last_esc = 0.0
        # 从大世界走回迷津入口：ESC 开菜单的冷却
        self._last_world_esc = 0

    def run(self):
        DNAOneTimeTask.run(self)
        # 收益按「一次运行」累计：任务停下来（重新开始）就从 0 起
        self.total_spinline = 0
        self.mijin_rounds = 0
        self.mijin_done = False
        self.reward_claim_pending = False
        self.reward_gift_clicked = False
        self.reward_gift_attempts = 0
        self.reward_gift_clicked_at = 0.0
        self.reward_all_clicked = False
        self.reward_popup_closed = False
        self.reward_all_attempts = 0
        self.reward_all_clicked_at = 0.0
        self.reward_unknown_since = 0.0
        self.reward_last_esc = 0.0
        self.move_mouse_to_safe_position(save_current_pos=False)
        self.set_check_monthly_card()
        # 每次开跑重新按当前「使用角色」取序列，改了配置不用重启程序
        self.setup_character()
        try:
            self.info_set("迷津周常已核验", False)
            full = self.weekly_progress_check and self.mijin_weekly_complete()
            if full:
                self.log_info("本周迷津进度已满，只复核本周行迹")
                self.reward_claim_pending = True
            self.do_run()
            if self.weekly_progress_check:
                if not self.mijin_done or not self.reward_all_clicked:
                    raise RuntimeError("迷津行迹奖励未核验")
                if not full and not self.mijin_weekly_complete():
                    progress = self.info.get("迷津周进度", "未读清")
                    raise RuntimeError(f"本次迷津轮次结束，周进度 {progress}，留待下次检查")
                self.info_set("迷津周常已核验", True)
        except TaskDisabledException:
            pass
        except Exception as e:
            logger.error("AutoMijinTask error", e)
            raise
        finally:
            # 任务停止：收益显示清 0（下次运行重新累计）
            self.total_spinline = 0
            self.info_set("累计时之纺线", 0)

    def record_phase(self, name):
        """宿主运行时注入计时回调，独立运行无需采样。"""

    def do_run(self):
        """主循环：读一次屏，按当前页面推进；认不出就等下一轮再读。"""
        if not self.reward_claim_pending:
            self.load_char()
            self.reset_round_state()
        while True:
            if self.reward_claim_pending:
                self.record_phase("迷津行迹奖励")
                if self.handle_reward_claim():
                    return
                self.sleep(0.2, reset_scene=False)
                continue
            if self.mijin_done:
                self.log_info("已打满迷津轮次，停止任务")
                return
            self.update_screen_text()
            if self.find_text(TEXT_ENTER):
                self.record_phase("迷津进场")
                self.handle_enter()
            elif self.find_text(TEXT_START):
                self.record_phase("迷津进场")
                self.handle_start()
            elif self.find_text(TEXT_ESC_EXIT) or self.find_any(TEXT_ESC_MENU):
                self.handle_esc_exit()
            elif self.find_text(TEXT_CONFIRM_TITLE) or self.find_text(TEXT_CONFIRM_HINT):
                self.handle_exit_confirm()
            elif self.find_text(TEXT_REVIVE):
                self.handle_death()
            elif self.wave_done_now():
                self.record_phase("迷津结算")
                self.handle_wave_cleared()
            elif self.pending_esc:
                # 「获得烛芯」弹窗刚点掉，补上那一脚 ESC
                self.press_esc()
            elif self.find_text(TEXT_SPINLINE):
                self.record_phase("迷津结算")
                self.handle_settlement()
            elif self.find_close_hint_box() is not None:
                self.handle_close_popup()
            elif self.round_timed_out():
                self.handle_timeout()
            elif self.in_mijin_mission() and self.is_open_world():
                # 大世界也有左下角 Lv.xx（还没进迷津）：先走进口，别在城里放技能
                self.handle_entry_navigation()
            elif self.in_mijin_mission():
                self.handle_in_mission()
            else:
                self.handle_entry_navigation()
            self.sleep(0.1, reset_scene=False)

    def mijin_weekly_complete(self):
        """仅在迷津入口连续两帧读到同一周进度时使用。"""
        self.record_phase("迷津进度核对")
        # 每日领奖结束后可能停在今日行程页，先退回大世界/主菜单。
        for _ in range(4):
            self.update_screen_text()
            if (self.find_text(TEXT_ENTER) or self._on_commission_page()
                    or self._mijin_go_box() is not None
                    or self.is_open_world() or self.scan_main_menu()[0]):
                break
            self.send_key("esc", down_time=0.12)
            self.sleep(1.0)
        deadline = time.time() + 120
        while time.time() < deadline:
            self.update_screen_text()
            if self.find_text(TEXT_ENTER):
                break
            if self.in_mijin_mission() and not self.is_open_world():
                raise RuntimeError("迷津周检：当前已在局内，无法读取周进度")
            self.handle_entry_navigation()
            self.sleep(0.5)
        else:
            if self._on_commission_page():
                raise RuntimeError("迷津周检：停留在历练委托页，未能切换到歧路足音")
            if self._mijin_go_box() is not None:
                raise RuntimeError("迷津周检：已找到迷津卡片，点击前往后未进入主界面")
            raise RuntimeError("迷津周检：没有走到迷津主界面")

        previous = None
        for _ in range(4):
            self.sleep(0.4)
            boxes = self.ocr(frame=self.next_frame()) or []
            if not any(TEXT_ENTER in box.name for box in boxes):
                previous = None
                continue
            values = set()
            for box in boxes:
                # 1600×900 内容区。排除顶部资源栏和底部操作提示。
                if not 80 <= box.y < 825:
                    continue
                match = re.search(r"(?<!\d)(\d{1,5})\s*[/／]\s*36000(?!\d)", box.name.replace(",", ""))
                if match and int(match[1]) <= 36000:
                    values.add(int(match[1]))
            current = values.pop() if len(values) == 1 else None
            if current is not None and current == previous:
                self.info_set("迷津周进度", f"{current}/36000")
                return current == 36000
            previous = current
        raise RuntimeError("未能核验迷津周进度，保留上次读数")

    # ------------------------------------------------------------------
    # 各页面
    # ------------------------------------------------------------------

    def handle_enter(self):
        """模式首页：点「坠入深渊」，一轮从这里开始。"""
        self.reset_round_state()
        self.log_info("进本：点击「坠入深渊」")
        self.click_text(COORD.MIJIN_ENTER, "mijin_enter", TEXT_ENTER)

    def handle_start(self):
        """难度选择页：点「开始探索」。"""
        self.log_info("点击「开始探索」")
        self.click_text(COORD.MIJIN_START_EXPLORE, "mijin_start", TEXT_START)

    def handle_in_mission(self):
        """局内：先按「挂机模式」处理一次位置（默认开局向前走 1 秒），再按角色手法放技能。"""
        if not getattr(self, "_mission_started", False):
            self.record_phase("迷津入场移动")
        if not self.move_on_begin():
            return
        if not self.has_character_rotation():
            self.log_info("没有可用的止流角色循环，跳过技能释放")
            return
        self.settle_before_sequence()
        self.record_phase("迷津战斗")
        self.play_character_sequence()

    def mission_settle(self):
        """「进本等待(秒)」配置：进本后等几秒再放技能。"""
        try:
            return max(0.0, float(self.config.get(MISSION_SETTLE_KEY, MISSION_SETTLE_DEFAULT)))
        except (TypeError, ValueError):
            return MISSION_SETTLE_DEFAULT

    def settle_before_sequence(self):
        """进本后先等「进本等待(秒)」秒再放序列（一轮只等一次）。"""
        if self.sequence_settled:
            return
        self.sequence_settled = True
        settle = self.mission_settle()
        self.log_info("进本稳定 %.1f 秒后开始放技能" % settle)
        self.sleep(settle)

    def round_timeout(self):
        """「超时时间」配置：一轮最多打多少秒。"""
        try:
            return max(0, int(self.config.get("超时时间", ROUND_TIMEOUT_SECONDS)))
        except (TypeError, ValueError):
            return ROUND_TIMEOUT_SECONDS

    def round_timed_out(self):
        """这一轮是不是打太久了（只在已经进本放过技能、还没退出这一轮时为真）。"""
        if not self.sequence_done or not self.round_start_time:
            return False
        timeout = self.round_timeout()
        return bool(timeout) and time.time() - self.round_start_time >= timeout

    def handle_timeout(self):
        """超时兜底：主动退本重开（走和"打完一关"一样的退出流程）。

        云游戏丢点击时那一脚 ESC 可能没生效，所以每 5 秒重试一次，直到这一轮真的结束。
        """
        now = time.time()
        if now < self.next_timeout_esc:
            return
        self.next_timeout_esc = now + 5.0
        self.log_info("本轮已打 %d 秒（超时时间 %d 秒），主动退本重开"
                      % (now - self.round_start_time, self.round_timeout()))
        self.press_esc()
    def wave_done_now(self):
        """打完一关：整屏出现「获得烛芯」，且这一轮确实已经进本开打了一段时间。"""
        if not self.sequence_done or not self.find_any(TEXT_WAVE_DONE):
            return False
        if self.round_start_time and time.time() - self.round_start_time < WAVE_DONE_MIN_ROUND_SECONDS:
            return False
        return True

    def handle_wave_cleared(self):
        """打完一关：弹窗还在就先点「点击空白处关闭」，关掉之后再按 ESC 打开局内菜单。"""
        if self.find_close_hint_box() is not None:
            # 弹窗（「获得烛芯」）挡住了后面的界面，先点掉；ESC 留到弹窗没了再按
            self.pending_esc = True
            self.handle_close_popup()
            return
        self.press_esc()

    def esc_menu_open(self):
        """局内 ESC 菜单是否已经打开（整屏 OCR 认「退出结算」或菜单里的按钮）。"""
        self.update_screen_text()
        return self.find_text(TEXT_ESC_EXIT) or self.find_any(TEXT_ESC_MENU)

    def press_esc(self):
        self.pending_esc = False
        self.log_info("打完一关，按 ESC 打开菜单")
        # 走 BaseDNATask 的统一 ESC 兜底：第一次没反应会点画面取焦点再重试
        self.press_esc_until(self.esc_menu_open, time_out=5)
        self.next_ocr = 0.0

    def handle_esc_exit(self):
        """局内菜单：点「退出结算」。"""
        self.log_info("点击「退出结算」")
        self.click_text(COORD.MIJIN_ESC_EXIT, "mijin_esc_exit", TEXT_ESC_EXIT)

    def handle_exit_confirm(self):
        """「退出委托」二次确认弹窗：点「确定」。"""
        self.log_info("点击「确定」")
        self.click_text(COORD.MIJIN_EXIT_CONFIRM, "mijin_exit_confirm", "确定")

    def find_close_hint_box(self):
        """找「点击空白处/空白区域关闭」提示；没认出来返回 None。"""
        return self.find_box(*TEXT_CLOSE_HINTS)

    def handle_close_popup(self):
        """弹窗/结算页：优先点 OCR 到的空白关闭提示，否则点左边缘空白兜底。"""
        box = self.find_close_hint_box()
        if box is not None:
            self.log_info("点「%s」" % box.name.strip())
            self._click_detected(box, name="mijin_close", after_sleep=0.8)
        else:
            self.log_info("点空白处关闭弹窗")
            self.click_ui_coord(COORD.MIJIN_CLOSE_POPUP, name="mijin_close",
                                after_sleep=0.8)
        self.next_ocr = 0.0

    def handle_death(self):
        """阵亡：等 REVIVE_EXIT_DELAY 秒后主动退本重开（走和打完一关一样的退出流程）。"""
        self.log_info("检测到阵亡（复苏界面），%.1f 秒后退本重开" % REVIVE_EXIT_DELAY)
        self.sleep(REVIVE_EXIT_DELAY)
        self.press_esc()

    def handle_settlement(self):
        """结算页：读这次拿到的时之纺线，累加成本次运行的收益，然后点空白处关闭。"""
        if not self.settlement_counted:
            self.settlement_counted = True
            gained = self.read_spinline()
            if gained is not None:
                self.total_spinline += gained
                self.log_info("本轮收益：时之纺线 +%d，本次运行累计 %d"
                              % (gained, self.total_spinline))
                self.info_set("累计时之纺线", self.total_spinline)
            else:
                self.log_info("结算页没读到「时之纺线」的数字，这一把不计数")
            self.mijin_rounds += 1
            self.info_set("迷津轮次", f"{self.mijin_rounds}/{self.mijin_round_limit()}")
            self.log_info("迷津轮次：%d/%d" % (self.mijin_rounds, self.mijin_round_limit()))
            if self.mijin_round_limit() > 0 and self.mijin_rounds >= self.mijin_round_limit():
                self.reward_claim_pending = True
                self.reward_gift_clicked = False
                self.reward_gift_attempts = 0
                self.reward_gift_clicked_at = 0.0
                self.reward_all_clicked = False
                self.reward_popup_closed = False
                self.reward_all_attempts = 0
                self.reward_all_clicked_at = 0.0
                self.reward_unknown_since = 0.0
                self.reward_last_esc = 0.0
                self.log_info("迷津轮次已打满，准备领取每周奖励")
        self.handle_close_popup()

    def handle_reward_claim(self):
        """打满轮次后的周常领奖：主界面礼物 -> 本周行迹 -> 全部领取 -> 关闭奖励弹窗。

        领奖阶段只在真正认出的界面上操作：认不出就等（过场/加载）或导航回迷津主界面，
        不盲点空白——盲点会误点歧路足音/活动页的左侧菜单，也会把刚打开的本周行迹页关掉。
        """
        self.update_screen_text()
        now = time.time()

        # 「全部领取」点过、奖励弹窗也关掉了：领奖完成。
        if self.reward_all_clicked and self.reward_popup_closed:
            self.log_info("迷津每周奖励领取完成")
            self.mijin_done = True
            return True

        # 获得物品/提示弹窗：只有 OCR 真的看到关闭提示才点（兼容「点击空白区域关闭」）。
        if self.find_close_hint_box() is not None or self.find_text("获得物品"):
            self.handle_close_popup()
            if self.reward_all_clicked:
                self.reward_popup_closed = True
                self.log_info("迷津领奖：已关闭奖励弹窗")
            self.reward_unknown_since = 0.0
            return False

        if self.find_text(TEXT_SPINLINE):
            # 结算页还没关掉，先关它（不会重复计数）
            self.handle_settlement()
            self.reward_unknown_since = 0.0
            return False

        if self.is_week_trail_page():
            self.reward_unknown_since = 0.0
            return self._handle_week_trail_page(now)

        if self.is_mijin_main():
            self.reward_unknown_since = 0.0
            if self.reward_all_clicked:
                raise RuntimeError("迷津领奖返回主界面，未确认到账")
            return self._click_reward_gift(now)

        if self.reward_all_clicked and now - self.reward_all_clicked_at >= REWARD_AFTER_CLAIM_WAIT + 2.0:
            raise RuntimeError("本周行迹领取后未确认到账")
        self._reward_return_to_main(now)
        return False

    def is_mijin_main(self):
        """迷津主界面：右下「坠入深渊」或左侧「命运纺锤」；不能拿「迷津」当判据（歧路足音菜单页也有）。"""
        return self.find_any(TEXT_MIJIN_MAIN)

    def is_week_trail_page(self):
        """本周行迹奖励页：标题「本周行迹」或页面上的「全部领取」按钮。"""
        return (self.find_text(TEXT_WEEK_TRAIL)
                or self.find_text("行迹")
                or self.find_box(TEXT_CLAIM_ALL) is not None)

    def _handle_week_trail_page(self, now):
        """本周行迹页：点「全部领取」，奖励弹窗由 handle_reward_claim 的关闭分支接住。"""
        box = self.find_box(TEXT_CLAIM_ALL)
        if self.reward_all_clicked:
            if box is None and time.time() - self.reward_all_clicked_at >= 1.5:
                # 按钮已经消失（全部领完会变灰/空条）：本轮领奖完成。
                self.log_info("迷津领奖：本周行迹已无可领取奖励")
                self.mijin_done = True
                return True
            if box is not None and time.time() - self.reward_all_clicked_at >= REWARD_AFTER_CLAIM_WAIT:
                raise RuntimeError("本周行迹已点击领取，未确认结果，不重复点击")
            self.sleep(0.3)
            return False

        self.reward_all_clicked = True
        self.reward_all_attempts = 1
        self.reward_all_clicked_at = now
        if box is not None:
            self._click_detected(box, name="mijin_claim_all", after_sleep=1.5)
            self.log_info("本周行迹：点击全部领取（第 1 次）")
        else:
            self.click_ui_coord(REWARD_CLAIM_ALL_COORD, name="mijin_claim_all",
                                after_sleep=1.5)
            self.log_info("本周行迹：点击全部领取（第 1 次，坐标兜底）")
        self.next_ocr = 0.0
        return False

    def _click_reward_gift(self, now):
        """迷津主界面：点左上角礼物打开本周行迹；点完等一会再重试，不盲点别处。"""
        if now - self.reward_gift_clicked_at < REWARD_PANEL_WAIT:
            self.sleep(0.3)
            return False
        if self.reward_gift_attempts >= REWARD_GIFT_MAX_TRIES:
            raise RuntimeError("未打开本周行迹，迷津奖励待核验")
        self.reward_gift_attempts += 1
        self.reward_gift_clicked = True
        self.reward_gift_clicked_at = time.time()
        self.log_info("迷津主界面：点击左上角礼物（第 %d 次）"
                      % self.reward_gift_attempts)
        self.click_ui_coord(REWARD_GIFT_COORD, name="mijin_reward_gift", after_sleep=1.2)
        self.next_ocr = 0.0
        return False

    def _reward_return_to_main(self, now):
        """领奖阶段认不出页面：走通用导航回迷津主界面；长时间没进展再按 ESC 回退。"""
        if not self.reward_unknown_since:
            self.reward_unknown_since = now
        if self.handle_entry_navigation():
            # 导航动作刚做过，给页面切换留时间，重置静默计时
            self.reward_unknown_since = time.time()
            return
        if (now - self.reward_unknown_since >= REWARD_UNKNOWN_ESC_AFTER
                and now - self.reward_last_esc >= 5.0):
            self.reward_last_esc = now
            self.reward_unknown_since = now
            self.log_info("迷津领奖：未识别到页面，按 ESC 返回上一层")
            self.release_pointer_lock()
            self.release_modifiers()
            self.send_key("esc", after_sleep=1.0)
            self.next_ocr = 0.0
            return
        self.sleep(0.3)

    def mijin_round_limit(self):
        try:
            return max(0, int(self.config.get("轮次", 5)))
        except (TypeError, ValueError):
            return 5

    def read_spinline(self):
        """读结算页「时之纺线」那一列的数字；读不到返回 None。"""
        texts = self.ocr(box=self.screen_box('MIJIN_SPINLINE'), frame=self.frame,
                         match=re.compile(r"\d+"))
        if not texts:
            return None
        matched = re.search(r"\d+", texts[0].name)
        return int(matched.group()) if matched else None

    def click_text(self, fallback_coord, name, *needles):
        """点 OCR 到的这串文字本身（框内随机点）；没认出来再退回固定坐标。"""
        box = self.find_box(*needles)
        if box is not None:
            self._click_detected(box, name=name, after_sleep=0.5)
        else:
            self.click_ui_coord(fallback_coord, name=name, after_sleep=0.5)
        self.next_ocr = 0.0

    # ------------------------------------------------------------------
    # 界面文案判据（整屏 OCR）
    # ------------------------------------------------------------------

    def update_screen_text(self):
        """按 OCR_INTERVAL 节流做一次整屏 OCR，结果缓存给本轮所有判断用。"""
        now = time.time()
        if now < self.next_ocr:
            return
        frame = self.frame
        if frame is getattr(self, "_screen_ocr_frame", None) and self.screen_boxes:
            self.next_ocr = now + OCR_INTERVAL
            return
        boxes = self.ocr(frame=frame)
        self._screen_ocr_frame = frame
        self.screen_boxes = list(boxes) if boxes else []
        self.screen_texts = [box.name for box in self.screen_boxes]
        self.next_ocr = time.time() + OCR_INTERVAL

    def find_text(self, needle):
        return self.find_box(needle) is not None

    def find_any(self, needles):
        return any(self.find_text(needle) for needle in needles)

    def find_box(self, *needles):
        """返回第一个名字里含任一关键字的 OCR 框（返回 None 表示这屏没认出来）。"""
        for box in self.screen_boxes:
            for needle in needles:
                if needle in box.name:
                    return box
        return None

    # ------------------------------------------------------------------
    # 从大世界走进迷津入口
    # ------------------------------------------------------------------

    def _on_commission_page(self):
        """用同一帧的历练顶栏和委托子页签确认页面，不依赖被网络信息遮挡的文字。

        OCR 可能把快捷键并进「历练」（历练Q），或把相邻顶栏连读成「日委托」，
        所以顶栏用包含关系匹配；再用同帧的委托子页签交叉确认，避免在其它含
        「历练」字样的页面误触发。
        """
        header = []
        tabs = []
        scale_y = REF_HEIGHT / self.height
        for box in self.screen_boxes:
            y = box.center()[1] * scale_y
            label = ocr_label(box.name)
            if y < 50:
                header.append(label)
            elif 110 <= y <= 170:
                tabs.append(label)
        has_header = (any("历练" in name for name in header)
                      and any("委托" in name for name in header))
        sub_tabs = sum(
            1 for tab in ("夜航手册", "委托密函", "悬赏委托")
            if any(tab in name for name in tabs)
        )
        return has_header and sub_tabs >= 2

    def _mijin_go_box(self):
        """页签被遮挡时，仍可用迷津卡片及其按钮位置确认入口。"""
        buttons = [box for box in self.screen_boxes if box.name.strip(" >›》") == TEXT_MIJIN_GO]
        if not buttons:
            return None
        nav_visible = self.find_text(TEXT_MIJIN_NAV)
        if nav_visible and len(buttons) == 1:
            return buttons[0]
        if not nav_visible and not self.find_text("迷津"):
            return None
        target_x, target_y = COORD.MIJIN_GO

        def distance(box):
            x, y = box.center()
            dx = abs(x * REF_WIDTH / self.width - target_x)
            dy = abs(y * REF_HEIGHT / self.height - target_y)
            return max(dx / 120, dy / 65)

        nearest = min(buttons, key=distance)
        if distance(nearest) <= 1:
            return nearest
        return None

    def handle_entry_navigation(self):
        """大世界 --ESC--> 主菜单 --历练--> 委托页 --歧路足音--> 图6 --前往--> 迷津入口。

        返回 True 表示这一步做了导航动作；False 表示当前画面没有可做的动作。
        """
        self.record_phase("迷津寻路")
        go = self._mijin_go_box()
        if go is not None:
            self.log_info("歧路足音页：点「前往」进迷津")
            self._click_detected(go, name="mijin_go", after_sleep=1.0)
            self.next_ocr = 0.0
            return True
        if self._on_commission_page():
            self.log_info("已确认历练委托页，点击「歧路足音」页签下沿")
            self.click_ui_coord(COORD.MIJIN_NAV_TAB, name="mijin_nav", after_sleep=1.0)
            self.next_ocr = 0.0
            return True
        top = self.find_top_nav_tab(TEXT_MIJIN_NAV)
        if top is not None:
            self.log_info("菜单：点最上面的「歧路足音」")
            self.click_box_random(top, after_sleep=1.0)
            return True
        is_menu, li_li = self.scan_main_menu()
        if is_menu and li_li is not None:
            self.log_info("大世界菜单：点「历练」")
            self.click_box_random(li_li, after_sleep=1.2)
            return True
        if self.is_open_world():
            return bool(self.press_esc_to_main_menu())
        self.sleep(0.3)
        return False

    def reset_round_state(self):
        """一轮的状态：开局处理跑过没、技能序列放过没。"""
        self._mission_started = False
        self.sequence_done = False
        self.pending_esc = False
        self.round_start_time = 0.0
        self.next_timeout_esc = 0.0
        self.sequence_settled = False
        self.settlement_counted = False
        self.step_index = 0

    def in_mijin_mission(self):
        """局内判据：左下角出现角色等级 LV.xx。"""
        width, height = self.width, self.height
        for box in self.screen_boxes:
            if not LV_PATTERN.match(box.name.strip()):
                continue
            if box.x < width * LV_MAX_X_RATIO and box.y + box.height > height * LV_MIN_BOTTOM_RATIO:
                return True
        return False

    # ------------------------------------------------------------------
    # 角色手法（不走全局技能计时器，按「使用角色」的序列释放）
    # ------------------------------------------------------------------

    def advance_failed(self):
        """「自动前进到开战」在这里超时：这个模式没到结算页就不该主动放弃，继续挂机。"""
        self.log_info("自动前进到开战超时，不再前进，继续挂机")
        return True


class DnaMijinWeeklyTask(AutoMijinTask):
    """随每日检查本周进度，已满时只核验行迹奖励。"""

    weekly_progress_check = True
