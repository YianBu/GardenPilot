"""Windows 子会话（GardenPilot）· 宿主机侧的远程步骤执行器。

把原本在宿主机执行的 Worker / 启动器步骤替换成转发给子会话运行器的代理，
宿主机的单选、计划、并行轨道与报告流程保持原样使用同一套执行器接口。
"""

from __future__ import annotations

import time

from PySide6.QtCore import QObject, Signal, Slot

from ..games import get_game
from ..orchestration.steps import LauncherStepExecutor
from ..weekly import week_key
from ..results import resolve_completion


class ChildPilotWorker(QObject):
    """在子会话里执行 ``Worker`` 流程的宿主代理（接口与 ``Worker`` 一致）。"""

    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, task_keys, use_ocr: bool, foreground: bool, owner=None) -> None:
        super().__init__()
        self.owner = owner
        self.task_keys = list(task_keys)
        self.use_ocr = bool(use_ocr)
        self.foreground = bool(foreground)
        self.runner = None
        self.current_key = str(self.task_keys[0]) if self.task_keys else ""
        self.stop_requested = False
        self.results: list[dict] = []
        self.failures: list[str] = []
        self.following_client = False
        self.scheduled = False
        self.week = week_key()

    def stop(self) -> None:
        self.stop_requested = True

    @Slot()
    def run(self) -> None:
        try:
            self._run_remote()
        except Exception as exc:
            if not self.stop_requested:
                message = f"子会话任务异常：{exc}"
                self.failures.append(message)
                self.failed.emit(message)
        finally:
            self.finished.emit()

    def _task_started(self, key):
        self.current_key = key

    def _run_remote(self) -> None:
        from . import get_manager

        manager = get_manager()
        if manager is None:
            raise RuntimeError("子会话管理器不可用")
        failed_messages: list[str] = []
        params = {
            "keys": self.task_keys,
            "use_ocr": self.use_ocr,
            "foreground": self.foreground,
            "scheduled": self.scheduled,
            "following_client": self.following_client,
            "week": self.week,
        }
        payload = manager.run_step(
            "run_worker",
            params,
            on_log=self.log.emit,
            location=getattr(self, "location", None),
            on_status=self.status.emit,
            on_task=self._task_started,
            on_failed=failed_messages.append,
            on_frame=self.preview.emit,
            stop_requested=lambda: self.stop_requested,
        )
        for message in failed_messages:
            self.failed.emit(str(message))
        rows = payload.get("results")
        if isinstance(rows, list):
            self.results.extend(row for row in rows if isinstance(row, dict))
        failures = payload.get("failures")
        if isinstance(failures, list):
            self.failures.extend(str(item) for item in failures)
        final = resolve_completion(
            "stopped" if payload.get("stopped") or self.stop_requested else
            ("success" if payload.get("ok") else "failed"),
            self.results, required=self.task_keys, failures=self.failures,
            error=payload.get("error"),
        )
        if final.outcome == "stopped":
            self.stop_requested = True
        error = final.error or ("子会话未确认任务完成" if final.outcome == "failed" else "")
        if error:
            if not self.stop_requested:
                message = error
                if error not in self.failures:
                    self.failures.append(error)
                if not failed_messages:
                    self.log.emit("错误：" + message)
                    self.failed.emit(message)
            else:
                self.log.emit("子会话：" + error)


class ChildLaunchWorker(QObject):
    """在子会话里通过官方启动器/游戏启动入口拉起游戏。"""

    log = Signal(str)
    finished = Signal(bool)

    def __init__(self, game_key: str, task_keys=None) -> None:
        super().__init__()
        import threading

        self.game_key = str(game_key)
        self.task_keys = list(task_keys or ())
        self.stop_event = threading.Event()
        self.last_frame = None
        self.last_frame_at = None
        self.last_stage = ""
        self.last_progress = ""
        self.update_notice = ""
        self.ok = False
        self.cancelled = False
        self.error = ""

    def stop(self) -> None:
        self.stop_event.set()

    @Slot()
    def run(self) -> None:
        try:
            from . import get_manager

            manager = get_manager()
            if manager is None:
                raise RuntimeError("子会话管理器不可用")

            def notice(message):
                if message and "超时" not in message and "失败" not in message:
                    stage = str(message)[:150]
                    stamped = time.strftime("%H:%M:%S ") + stage
                    if stage.startswith("子会话更新延期"):
                        self.update_notice = stamped
                    elif self.last_stage != stage:
                        self.last_stage = stage
                        if "等待" not in stage and "按钮就绪度" not in stage:
                            self.last_progress = stamped
                self.log.emit(message)

            payload = manager.run_step(
                "launch",
                {"game_key": self.game_key},
                on_log=notice,
                on_frame=lambda image: setattr(self, "last_frame", image),
                location=getattr(self, "location", None),
                stop_requested=self.stop_event.is_set,
            )
            self.last_frame_at = payload.get("frame_at")
            self.cancelled = bool(payload.get("cancelled") or payload.get("stopped"))
            self.error = str(payload.get("error") or "")
            self.ok = bool(payload.get("ok"))
        except Exception as exc:
            self.error = f"启动异常：{exc}"
        finally:
            self.cancelled = self.cancelled or self.stop_event.is_set()
            self.ok = self.ok and not self.cancelled and not self.error
            if self.error and not self.cancelled:
                self.log.emit("子会话：" + self.error)
            self.finished.emit(self.ok)


class ChildLaunchExecutor(LauncherStepExecutor):
    """在子会话中启动游戏的启动器步骤执行器。"""

    def __init__(self, owner, game_key: str, keys) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = str(game_key)
        try:
            name = get_game(self.game_key).name
        except KeyError:
            name = self.game_key
        self.start_status = f"正在子会话中启动{name}…"
        self.launch_notices = [f"子会话：正在准备在 Windows 子会话中启动{name}…"]
        self.worker: ChildLaunchWorker | None = None

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("子会话：")

    @Slot(bool)
    def _on_worker_finished(self, ok: bool) -> None:
        # closed 发出前会释放 worker，先把故障证据交给执行器。
        if not ok and self.worker is not None:
            self.last_frame = self.worker.last_frame
            self.last_frame_at = self.worker.last_frame_at
            self.last_stage = self.worker.last_stage
            self.last_progress = self.worker.last_progress
            self.update_notice = self.worker.update_notice
        super()._on_worker_finished(ok)

    def _create_worker(self) -> ChildLaunchWorker:
        worker = ChildLaunchWorker(self.game_key, self.task_keys)
        worker.location = self.location
        return worker
