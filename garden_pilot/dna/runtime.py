"""二重螺旋（DNA）· 引擎使用的轻量无界面应用对象。

gpcore expects config['my_app'] to provide a few services that the ported
tasks use: a shared frame slot, a thread pool for the fidget worker and a
stop hook. The desktop project used a Qt Globals object; in GardenPilot
those tasks run headless, so this stays Qt-free.
"""

from __future__ import annotations

import concurrent.futures
import logging
import threading

logger = logging.getLogger(__name__)


class DnaApp:
    def __init__(self, exit_event=None) -> None:
        self.exit_event = exit_event
        self.shared_frame = None
        self.thread_pool_executor = None
        self._max_workers = 0
        self.thread_pool_exit_event = threading.Event()

    def get_thread_pool_executor(self, max_workers: int = 6):
        if (
            self.thread_pool_executor is not None
            and max_workers > self._max_workers
        ):
            logger.info(
                "thread pool max_workers not enough, reset %s -> %s",
                self._max_workers,
                max_workers,
            )
            self.shutdown_thread_pool_executor()
        if self.thread_pool_executor is None:
            self.thread_pool_exit_event.clear()
            self.thread_pool_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=max_workers
            )
            self._max_workers = max_workers
        return self.thread_pool_executor

    def shutdown_thread_pool_executor(self) -> None:
        if self.thread_pool_executor is not None:
            self.thread_pool_exit_event.set()
            self.thread_pool_executor.shutdown(wait=False, cancel_futures=True)
            self.thread_pool_executor = None
            self._max_workers = 0

    def submit_periodic_task(self, delay, task, *args, **kwargs) -> None:
        executor = self.get_thread_pool_executor()

        def loop_wrapper() -> None:
            while not self.thread_pool_exit_event.is_set():
                should_stop = False
                try:
                    if task(*args, **kwargs) is False:
                        should_stop = True
                except Exception as error:  # noqa: BLE001 - keep the loop alive
                    logger.error("periodic task failed: %s", error)
                if should_stop:
                    break
                if self.thread_pool_exit_event.wait(timeout=delay):
                    break

        executor.submit(loop_wrapper)

    def stop(self) -> None:
        self.shutdown_thread_pool_executor()

    def get_overlay_view(self):
        return None
