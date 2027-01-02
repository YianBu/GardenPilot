"""ui/Defs.py — 界面判据与点击坐标的唯一出处。

1. label 只回答"我在哪个界面"，命中后点哪里一律走 `COORD` 固定坐标。
2. 判据只在**自己的流程位置**被调用，不要求在任何页面都能区分。
3. 坐标以 1600x900 为基准，运行期由框架按实际分辨率缩放。

用法：
    box = self.find_ui(Ui.RESET_CONFIRM_OK)        # 找判据（返回 Box 或 None）
    self.click_ui_coord(COORD.RESET_TRANSPORT_OK)  # 按坐标点
"""

REF_WIDTH = 1600
REF_HEIGHT = 900


class Ui:
    """界面判据 label 名。"""
    START_SCREEN_START = 'start_screen_start_btn'
    START_SCREEN_START_2 = 'start_screen_start_btn2'
    MANUAL_SELECT_NOT_USE = 'manual_select_not_use'
    ACTION_DIALOG_RETREAT = 'action_dialog_retreat'
    ACTION_DIALOG_CONTINUE = 'action_dialog_continue'
    ACTION_DIALOG_CONTINUE_2 = 'action_dialog_continue2'
    LETTER_SELECT_NOT_USE = 'letter_select_not_use'
    LETTER_REWARD_CONFIRM = 'letter_reward_confirm'
    ESC_MENU_SETTINGS = 'esc_menu_settings'
    ESC_MENU_GIVEUP_17 = 'syr_esc_giveup_17'
    RESET_CONFIRM_OK = 'reset_confirm_ok'
    RESULT_AGAIN_BTN = 'result_again_btn'
    OPEN_WORLD_TOP_UI = 'open_world_top_ui'

# label -> (搜索框 (x0,y0,x1,y1), 判据界面名, 说明)
# 搜索框覆盖该判据在所有应命中截图上的实测位置（含内容多一行导致的整体位移）。
DISCRIMINATORS = {
    Ui.START_SCREEN_START: (
        (1262, 780, 1322, 850), 'start_screen',
        '开始/选择密函 按钮左侧 ◯ 图标 -> 开始界面（6 个入口共用，含"多一行内容"的 10px 下移）'),
    Ui.START_SCREEN_START_2: (
        (948, 781, 996, 837), 'start_screen',
        '另一套开始界面布局的 ◯ 图标（x963,y796）-> 开始界面；图标与 START_SCREEN_START 同一个，只是位置不同'),
    Ui.MANUAL_SELECT_NOT_USE: (
        (497, 362, 590, 456), 'manual_select',
        '委托手册弹窗第 1 槽 ⊘ 图标 -> 委托手册弹窗（双按钮/单按钮两套布局都有）'),
    Ui.ACTION_DIALOG_RETREAT: (
        (486, 592, 560, 645), 'action_dialog',
        '「撤离」绿色门形图标 -> 行动抉择弹窗（3 个模式共用同一布局）'),
    Ui.ACTION_DIALOG_CONTINUE: (
        (998, 594, 1075, 650), 'action_dialog',
        '「继续挑战」金色 ◯ 图标 -> 行动抉择弹窗（常规布局：探险 / 扼守 / 密函）'),
    Ui.ACTION_DIALOG_CONTINUE_2: (
        (999, 535, 1073, 588), 'action_dialog',
        '「继续挑战」金色 ◯ 图标 -> 行动抉择弹窗（灾厄模式那套，比常规布局上移 59px；'
        '单独一条标注方便版本更新后核对 UI 变化）'),
    Ui.LETTER_SELECT_NOT_USE: (
        (720, 340, 810, 465), 'letter_select',
        '卡牌矩阵第 1 格 ⊘ 图标 -> 密函选择（两套布局位置相同，是主判据）'),
    Ui.LETTER_REWARD_CONFIRM: (
        (665, 720, 730, 775), 'letter_reward',
        '「确认选择」按钮左侧 ◯ 图标 -> 密函奖励'),
    Ui.ESC_MENU_SETTINGS: (
        (1129, 780, 1215, 850), 'esc_menu',
        '「设置」齿轮图标 -> 局内 ESC 菜单（右下 4 按钮之一）'),
    Ui.ESC_MENU_GIVEUP_17: (
        (1390, 820, 1540, 875), 'esc_menu',
        '1.7 局内菜单右下角的「放弃挑战」文字 -> 新版 ESC 菜单（比齿轮模板稳，云帧糊时也不漏）'),
    Ui.RESET_CONFIRM_OK: (
        (815, 495, 875, 560), 'reset_confirm',
        '「确定」按钮左侧金色 ◯ 图标 -> 重置位置二次确认弹窗'),
    Ui.RESULT_AGAIN_BTN: (
        (1027, 769, 1099, 835), 'result',
        '「再次进行」按钮左侧金色环形图标 -> 任务结算（5 张结算界面位置一致）'),
    Ui.OPEN_WORLD_TOP_UI: (
        (1300, 0, 1470, 110), 'open_world',
        '大世界右上角那排图标里的音乐图标 -> 大世界；局内同位置是别的按钮（实测 0.98 vs 0.003）'),
}


class SCREEN_BOX:
    """非判据用途的搜索框，集中维护，各自保留原作者写的基准。

    格式：(原始宽, 原始高, x0, y0, x1, y1, hcenter)。运行期按实际分辨率自动缩放，
    所以基准是多少都不影响正确性。判据的搜索框在 `DISCRIMINATORS` 里。

    `hcenter` 是框架 `box_of_screen_scaled` 的同名参数：True 时该右侧元素从右边缘
    量边距，False 时从左边量。**必须逐框保留原作者的值** —— 16:9 分辨率下两者结果
    相同，换了比例就会偏移。目前只有 FISH_CHANCE 是 False。
    """

    # ---- 委托流程 ----
    REWARD_DRAG_AREA = (2560, 1440, 69, 969, 2498, 1331, True)      # start_mission 鼠标安全区
    # 活动页左上角的标题「活动」：和主菜单里的「活动」瓦片区分开（那个在 y≈270）。
    # 框只盖标题，避开左上角玩家名/UID 那一块。
    ACTIVITY_PAGE_TITLE = (1600, 900, 100, 10, 200, 65, False)
    # 轮次数字 OCR：新版 HUD 在左上角，数字在 x172-190 / y245-268
    ROUND_INFO_OCR = (1600, 900, 170, 240, 230, 275, True)
    SETTING_OTHER_TAB = (1600, 900, 500, 0, 620, 60, True)          # 设置「其他」页签
    # 「复位角色」：深色条 + 浅灰文字，没有可裁图形，整条都是可点范围。
    # 同时兼作点击前的鼠标安全范围（框架里这是闸门，鼠标不在框内就不做安全移动）
    RESET_CHARACTER_AREA = (1600, 900, 1166, 606, 1469, 642, True)
    RESET_OK_SAFE_BOX = (2560, 1440, 1298, 772, 1735, 846, True)    # 点「确定」前鼠标允许停留的范围

    # ---- 迷津结算页 ----
    # 「时之纺线」那一列收益的数字（印在「时之纺线」四个字正上方）
    MIJIN_SPINLINE = (1600, 900, 735, 650, 875, 722, True)

    # ---- HUD（新截图 1600×900）----
    SERUM_ICON = (1600, 900, 18, 322, 68, 394, True)                # 血清水滴图标
    ULTIMATE_KEY_ICON = (1600, 900, 1404, 810, 1474, 858, True)     # 右下角 Q 终结技键

    # ---- 扼守 / 防御 ----
    # 左侧目标栏里保护目标的那一行：刚进本时是「前往目标点」，开战后（保护目标开始计
    # 波次）才换成「保护XX波次 x/y」。只框到波次那一行，别把下面「目标」血条的大数字
    # 带进来。左侧元素按左边缘量（hcenter=False）。
    DEFENCE_TARGET_WAVE = (1600, 900, 18, 258, 440, 332, False)
    # 黎瑟SP 开镜蓄力时准星下方的百分比文字：64% / 100% 两张 1600×900 实拍实测在
    # x786-826 / y514-538。原生约 40×24，OCR 前会放大 3 倍；这里四周留余量。
    SYR_CHARGE_PERCENT = (1600, 900, 770, 505, 850, 550, True)

    # ---- 密函选择 ----
    # 拖拽/鼠标安全区：相对框 (0.4432,0.3556)-(0.9750,0.6037)，按 1600×900 展开
    LETTER_DRAG_AREA = (1600, 900, 709, 320, 1560, 543, True)

    # 图2（密函开始界面）右下那块「自动轮次」开关的标题框（auto_rounds 读开关状态）。
    LETTER_AUTO_ROUNDS_LABEL = (1600, 900, 930, 510, 1120, 670, True)
    # 「放弃挑战」的二次确认弹窗（标题「退出委托」+ 正文「是否结束当前任务？」）：
    # 用来判"这一屏是二次确认"，然后点它的「确定」。
    GIVEUP_CONFIRM = (1600, 900, 380, 300, 1220, 620, True)
    # 局内 ESC 菜单底部按钮条：「继续游戏 / 设置 / 角色技能 / 放弃挑战」。
    # 1.7 云帧上小图标模板经常漏读，这块文字 OCR 更稳（放弃挑战在 x1448-1507 / y840-859）。
    ESC_MENU_BUTTONS = (1600, 900, 900, 780, 1560, 885, True)
    # 任务结算界面的「再次进行」按钮文字（实拍 x1106-1204 / y779-811）。
    # 1.7 云帧上「再次进行」的金色图标模板偶尔漏读，用这块小区域 OCR 兜底；
    # 不要往下框，右下角那行键盘提示里也有「再次进行」。
    RESULT_AGAIN_TEXT = (1600, 900, 1000, 740, 1350, 850, True)

    # ---- 大世界 / 追踪 ----
    FIND_TRACK_POINT = (2560, 1440, 454, 265, 2110, 1094, True)     # track_point 搜索区
    HEDGE_PROCESS_INFO = (3840, 2160, 12, 494, 637, 1002, True)     # 避险进度信息
    HEDGE_TRACK_POINT = (2560, 1440, 2183, 82, 2414, 140, True)     # 避险右上角追踪点
    # 大世界 ESC 菜单（左侧瓦片栏）：OCR 找「历练」和「商店/活动/周边商城」当判据，
    # 两者同时命中才是主菜单（委托页左上角也有「历练」两个字，单看它会误判）。
    MAIN_MENU_TILES = (1920, 1080, 60, 250, 620, 1045, False)
    # 最上面那一排大页签（历练 / 今日行程 / 委托 / 梦魇残声 / 歧路足音）。
    # 它和子页签是两层：点委托密函之前先点一次顶部的「委托」当保险。
    TOP_NAV_TABS = (1920, 1080, 60, 6, 1400, 52, False)

    # ---- 吟游诗集 / 协会领奖（1600×900）----
    # 协会任务底部进度条最右端的 1500 礼物盒：发光（金圈+红点，图9）与已领取（灰勾，图10）判据
    # 的采样框。实拍图6 里发光状态金像素约 5%、红点约 1.5%、亮像素约 11%；
    # 已领取的灰色里程碑（如 1100）金像素 <1%、无红点、亮像素约 2%。
    GUILD_GIFT_1500_AREA = (1600, 900, 1385, 712, 1497, 808, True)

    # ---- 全屏 ----
    FULL_SCREEN = (2560, 1440, 1, 1, 2559, 1439, True)


# 密函奖励的两组区域（1600x900 基准），下标顺序都对应第 1/2/3 个奖励：
#   REWARD_COUNT_BOX    「持有数：N」的 OCR 区域
#   REWARD_SELECTED_BOX 「选中指示器 ✔」的搜索区域（判断点击有没有生效）
# 点击位置不在这里，仍是 COORD.LETTER_REWARD_CARD_*。
REWARD_COUNT_BOX = (
    (512, 580, 636, 606),
    (743, 579, 864, 607),
    (971, 579, 1096, 606),
)

REWARD_SELECTED_BOX = (
    (542, 610, 610, 651),
    (779, 606, 833, 652),
    (1005, 607, 1065, 653),
)


class COORD:
    """点击坐标（1600x900 基准）。判据负责"认界面"，这里负责"点哪里"。"""

    # ---- 开始界面 ----
    START_SCREEN_BTN = (1291, 820)

    # ---- 委托手册弹窗（点哪一格由配置决定）----
    MANUAL_ITEM = {
        '100%': (674, 394),
        '200%': (804, 394),
        '800%': (934, 394),
        '2000%': (1064, 394),
    }
    MANUAL_CONFIRM = (925, 609)           # 双按钮版 [Space] 开始挑战
    MANUAL_CONFIRM_NEXT = (759, 611)      # 单按钮版 [Space] 确认选择（局内继续轮次）

    # ---- 行动抉择弹窗 ----
    # 两套：常规 / 灾厄（弹窗差 59px）。检测到哪一套就点哪一套的坐标。
    ACTION_CONTINUE = (1028, 622)
    ACTION_CONTINUE_2 = (1026, 560)
    ACTION_RETREAT = (515, 619)

    # ---- 任务结算（不需要判据：靠 in_team() 真假 + 点了之后界面消失来推进）----
    RESULT_AGAIN = (1122, 796)

    # ---- 密函选择 ----
    # 卡牌矩阵里「⊘ 不使用」固定占第 1 格，第一个可选密函固定在第 2 格。
    # 三张密函截图（局外/局内/结算后）的卡片边界逐像素一致，第 2 格卡面 x 823~880。
    # 所以"自动选择第一个密函"点的是**第 2 格**，不是 ⊘ 那格；框取卡面内侧避开圆角边框。
    LETTER_FIRST = (825, 365, 880, 418)
    # 「Space 确认选择」按钮中心（局外 x1292 / 局内 x1108，实测都落在芯片上）。
    # 芯片模板在云游戏实拍帧上只有 0.76，过不了 0.8 阈值，所以不做检测、直接点这里
    LETTER_CONFIRM = (1292, 583)
    LETTER_INGAME_CONFIRM = (1108, 580)

    # ---- 密函奖励 ----
    # 点奖励区域本身（REWARD_COUNT_BOX）；实测点卡片中间的图案只会弹出物品详情，
    # 不会改变选择，所以这里不再保留"卡片中心"坐标。
    LETTER_REWARD_CONFIRM = (808, 755)

    # ---- ESC 菜单 ----
    ESC_SETTINGS = (1170, 814)
    SYR_GIVEUP = (1478, 855)                  # 1.7 局内 ESC 菜单「放弃挑战」按钮

    # ---- 重置角色 / 复位并传送 ----
    # 「复位角色」整条都能点，用 SCREEN_BOX.RESET_CHARACTER_AREA 在框内随机点
    RESET_TRANSPORT_OK = (962, 506)           # 二次确认弹窗的「确定」按钮

    # ---- 迷津（肉鸽模式）----
    # 坐标按用户给的 1920x1080 实拍图换算到 1600x900（等比缩放 5/6），运行时框架再按实际分辨率缩放。
    MIJIN_NAV_TAB = (880, 36)            # 历练顶栏「歧路足音」下半部，避开云游戏网络信息
    MIJIN_ENTER = (1458, 740)             # 模式首页「坠入深渊」按钮
    MIJIN_GO = (888, 590)                 # 图6 歧路足音 -> 迷津卡片右下角「前往」
    MIJIN_START_EXPLORE = (1397, 806)     # 难度选择页「开始探索」按钮
    MIJIN_ESC_EXIT = (1490, 847)          # 局内 ESC 菜单的「退出结算」
    MIJIN_EXIT_CONFIRM = (959, 528)       # 「退出委托」二次确认弹窗的「确定」
    MIJIN_CLOSE_POPUP = (74, 452)         # 「点击空白处关闭」时点的屏幕左边缘空白处

    # ---- 每日领奖：吟游诗集 / 协会（1600x900 基准，OCR 找不到文字时的兜底）----
    BARD_TILE = (462, 616)                # 大世界 ESC 主菜单第 4 行第 4 列「吟游诗集」瓦片
    GUILD_TILE = (352, 616)               # 大世界 ESC 主菜单第 4 行第 3 列「协会」瓦片
    BARD_TAB_REWARD = (330, 26)           # 吟游诗集顶部「见闻报酬」页签（1600x900 实拍 1920x1080 换算）
    BARD_TAB_TRANSCRIPT = (538, 26)       # 吟游诗集顶部「转述见闻」页签
    BARD_CLAIM_ALL = (835, 783)           # 吟游诗集页下方中间金色「全部领取」按钮（转述见闻 / 见闻报酬同位置）
    GUILD_ACTIVITY_BADGE = (65, 681)      # 协会详情左下角「本周个人活跃」左侧金色徽章图标（不能点文字）
    GUILD_DAILY_TAB = (297, 157)          # 协会任务左侧「每日考察」页签
    GUILD_WEEKLY_TAB = (297, 246)         # 协会任务左侧「每周考察」页签
    GUILD_GIFT_1500 = (1441, 755)         # 协会任务底部进度条最右端 1500 活跃礼物盒
