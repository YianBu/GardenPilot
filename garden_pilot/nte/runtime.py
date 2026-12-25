"""异环（NTE）· 启动器后台线程与运行控制。"""

from __future__ import annotations

import threading
import time
from typing import Callable, Iterable

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

from ..orchestration.steps import LauncherStepExecutor
from ..paths import LOG_DIR
from .launcher import launch_nte


class NteLaunchWorker(QObject):
    """异环（NTE）· 不阻塞界面的启动器后台线程。"""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.stop_event = threading.Event()

    def stop(self) -> None:
        self.stop_event.set()

    def _emit(self, message: str) -> None:
        self.log.emit(message)
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with (LOG_DIR / "nte_launcher.log").open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
        except Exception:
            pass

    @Slot()
    def run(self) -> None:
        try:
            ok = launch_nte(self._emit, self.stop_event)
        except Exception as exc:
            self._emit(f"异环启动失败：{exc}")
            ok = False
        self.finished.emit(ok)


def launch_nte_thread(
    owner,
    *,
    log_targets: Iterable[Callable[[str], None]] = (),
    finished_targets: Iterable[Callable[[bool], None]] = (),
    thread_finished: Callable[[], None] | None = None,
    bind: Callable[[QThread, NteLaunchWorker], None] | None = None,
) -> tuple[QThread, NteLaunchWorker]:
    """Create and start one launcher thread, preserving signal order."""
    thread = QThread(owner)
    worker = NteLaunchWorker()
    if bind is not None:
        bind(thread, worker)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    for target in log_targets:
        worker.log.connect(target, Qt.QueuedConnection)
    for target in finished_targets:
        worker.finished.connect(target, Qt.QueuedConnection)
    worker.finished.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    if thread_finished is not None:
        thread.finished.connect(thread_finished)
    thread.finished.connect(thread.deleteLater)
    thread.start()
    return thread, worker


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
