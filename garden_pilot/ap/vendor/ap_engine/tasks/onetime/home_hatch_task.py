"""逐行检查家园孵化柱并领取已孵化的奇波。"""

from ap_engine.core.base_game_task import BaseGameTask
from ap_engine.home.hatch import HatchCollector
from ap_engine.icons import Icons


class HomeHatchTask(BaseGameTask):
    uses_home = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.visible = False
        self.name = "自动孵化"
        self.description = "目前仅支持收取"
        self.icon = Icons.Task

    def run(self) -> None:
        HatchCollector(self).run()
