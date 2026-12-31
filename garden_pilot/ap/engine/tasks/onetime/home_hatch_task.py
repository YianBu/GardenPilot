"""逐行检查家园孵化柱并领取已孵化的奇波。"""

from garden_pilot.ap.engine.core.base_game_task import BaseGameTask
from garden_pilot.ap.engine.home.hatch import HatchCollector
from garden_pilot.ap.engine.icons import Icons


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
