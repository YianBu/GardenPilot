"""异环（NTE）· 启动器后台线程与运行控制。"""

from __future__ import annotations

from ..orchestration.steps import LaunchWorker, LauncherStepExecutor
from .launcher import launch_nte


class NteLaunchWorker(LaunchWorker):
    game_name = "异环"
    log_filename = "nte_launcher.log"

    def launch(self):
        return launch_nte(self._emit, self.stop_event)


class NteLaunchExecutor(LauncherStepExecutor):
    """异环（NTE）· 自动启动游戏步骤执行器（启动器后台线程）。"""

    worker_type = NteLaunchWorker

    def __init__(self, owner, keys, *, admin: bool = False) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = "nte"
        self.start_status = "正在启动异环…"
        self.launch_notices = ["未找到异环窗口，正在启动游戏…"]
        if not admin:
            self.launch_notices.append(
                "提示：自动启动异环需要管理员权限，请以管理员身份运行 GardenPilot。"
            )
        self.worker: NteLaunchWorker | None = None

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("正在等待异环启动器")
