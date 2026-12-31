from .ui_icons import FluentIcon

from gpcore import Logger, TaskDisabledException
from .one_time import DNAOneTimeTask
from .commissions import CommissionsTask
from .base_combat import BaseCombatTask
from .char_rotation import CHARACTER_ROTATIONS
from .char_rotation_mixin import CharacterRotationMixin

from .dungeon_logic import (
    MODE_DEFENCE,
    default_map_for_mode,
    maps_for_mode,
)
from .dungeon_action import DungeonActionMixin
from .dungeon_flow import DungeonFlowMixin

logger = Logger.get_logger(__name__)

# 「地图选择」可选的地图 = 「自动开密函」扼守那一份（DungeonActionLogic 里 mode=扼守 的条目）：
# 扼守斜走 / 扼守直走。判图框（track_point）和走位（execute_defence_*）都跟它共用同一份，
# 改那张表两边一起变。
DEFENCE_MAPS = tuple(maps_for_mode(MODE_DEFENCE))


class MapDetectionError(Exception):
    """地图识别错误异常"""
    pass


class Auto65ArtifactTask_Fast(CharacterRotationMixin, DungeonFlowMixin, DungeonActionMixin, DNAOneTimeTask, CommissionsTask, BaseCombatTask):

    character_config_key = "角色"
    rotation_table = {"黎瑟": CHARACTER_ROTATIONS["黎瑟"]}
    """
    移动更快的自动30/65级mod，路径参考EMT

    进本后先按 DungeonActionLogic 的 track_point 判当前是哪张防御图，再跑「自动开密函」
    扼守那套对应走位（斜走 / 直走）；判不出来就按该副本的默认图走。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = "icons/tasks/auto_defence.svg"
        self.name = "自动扼守/无尽"
        self.description = "全自动"
        self.group_name = "日常"
        self.group_icon = FluentIcon.CALENDAR

        self.setup_commission_config()
        self.setup_dungeon_flow(MODE_DEFENCE)
        self.default_config.update({"角色": "黎瑟"})
        self.config_description.update({"角色": "使用测试页角色循环里的黎瑟手法"})
        self.config_type["角色"] = {
            "type": "drop_down",
            "options": ["黎瑟"],
        }
        self.default_config.update({
            "地图选择": list(DEFENCE_MAPS),
        })
        self.config_description.update({
            "地图选择": "选择要自动执行的地图类型",
        })
        # 「地图选择」：跟「自动探险/无尽」同一个样式；判出来的图不在勾选里就重开任务。
        self.config_type["地图选择"] = {
            "type": "multi_selection",
            "options": list(DEFENCE_MAPS),
        }

    def run(self):
        """主运行方法"""
        DNAOneTimeTask.run(self)
        self.move_mouse_to_safe_position(save_current_pos=False)
        self.set_check_monthly_card()
        self.setup_character()
        self.reset_sequence_state()
        self.external_movement = self.walk_to_aim
        try:
            while True:
                try:
                    return self.run_dungeon_flow()
                except MapDetectionError as e:
                    # 判出来的地图不在「地图选择」里：记日志后重新开始一轮
                    self.log_info(f"地图识别错误: {e}，重新开始任务")
        except TaskDisabledException:
            pass
        except Exception as e:
            logger.error("AutoMyDungeonTask error", e)
            raise

    def walk_to_aim(self, delay=0):
        """判当前是哪张防御图，跑「自动开密函」扼守那套对应走位。

        判图用 DungeonActionLogic 里的 track_point；一张都没命中就照它的规则回落到该副本
        的默认图（扼守直走）。判出来的图不在「地图选择」里就抛 MapDetectionError 重来。
        """
        early_map = None
        if delay > 0:
            def ready():
                if not self.in_team() or self.find_esc_menu():
                    return False
                return self.detect_current_map(MODE_DEFENCE)

            # 有明确的地图标记才提前结束加载等待。移动前仍按原路径复核地图和配置。
            early_map = self.wait_until(ready, time_out=delay, settle_time=.4, raise_if_not_found=False)
            self.next_frame()
        map_selection = self.config.get("地图选择", [])
        current_map = self.detect_current_map_stable(MODE_DEFENCE)
        if early_map and (current_map != early_map or not self.in_team() or self.find_esc_menu()):
            raise MapDetectionError("加载后的地图或局内状态与预判不一致，未开始移动")
        if current_map is None:
            current_map = default_map_for_mode(MODE_DEFENCE)
            self.log_info(f"未识别到地图，先按默认「{current_map}」走；"
                          "若实际不是这张图，请把上面这条日志和 map_detect_fail 截图发回")
        if len(map_selection) != 0 and current_map not in map_selection:
            raise MapDetectionError(f"当前地图[{current_map}]不匹配选择的地图{map_selection}")
        self.log_info(f"识别到地图类型：{current_map}，开始执行移动逻辑")
        return self.run_dungeon_action(current_map)
