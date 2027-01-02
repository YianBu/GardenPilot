"""Coordinate user start requests without coupling their lifetime to device discovery."""

from dataclasses import dataclass
import logging
from threading import Event, RLock, local

from garden_pilot.runtime.engine.worker import Handler


_log = logging.getLogger("gpcore.start")


@dataclass(eq=False)
class _Launch:
    task: object
    exit_after: bool
    cancelled: bool = False


class EngineStart:
    def _init_start_requests(self, runtime, events, exit_event):
        self._runtime = runtime
        self._events = events
        self.exit_event = exit_event
        self._queue_lock = RLock()
        self._launch_lock = RLock()
        self._cancel_requested = Event()
        self._pending = {}
        self._active_launch = None
        self._requests = local()
        self.handler = Handler(exit_event, "GameStartup")

    @property
    def starting(self):
        with self._queue_lock:
            return self._active_launch is not None or bool(self._pending)

    def _resolve_task(self, task):
        return self._runtime.executor.onetime_tasks[task] if isinstance(task, int) else task

    def is_task_pending(self, task):
        with self._queue_lock:
            active = self._active_launch
            return task in self._pending or (active is not None and not active.cancelled and active.task is task)

    def cancel_task(self, task):
        with self._queue_lock:
            self._pending.pop(task, None)
            active = self._active_launch
            if active and active.task is task:
                active.cancelled = True
                self._cancel_requested.set()

    def cancel_start(self):
        with self._queue_lock:
            self._pending.clear()
            if self._active_launch is not None:
                self._active_launch.cancelled = True
            self._cancel_requested.set()

    def _cancelled(self):
        if self._cancel_requested.is_set() or self.exit_event.is_set():
            self._events.starting_emulator.emit(True, None, 0)
            return True
        return False

    def start(self, task=None, exit_after=False):
        task = self._resolve_task(task)
        with self._queue_lock:
            if self.exit_event.is_set():
                return False
            if task in self._pending:
                self._pending[task].exit_after |= exit_after
                return True
            self._pending[task] = request = _Launch(task, exit_after)
            accepted = self.handler.post(lambda: self._run_queued(request))
            if not accepted:
                self._pending.pop(task, None)
            return accepted

    def _run_queued(self, request):
        self._requests.current = request
        try:
            self.do_start(request.task, request.exit_after, from_queue=True)
        finally:
            self._requests.current = None

    def do_start(self, task=None, exit_after=False, from_queue=False):
        if from_queue:
            request = getattr(self._requests, "current", None)
            return request is not None and self._service(request, queued=True)
        return self._service(_Launch(self._resolve_task(task), exit_after))

    def _service(self, request, queued=False):
        with self._launch_lock:
            with self._queue_lock:
                if self.exit_event.is_set() or self._active_launch is not None:
                    return False
                if queued and self._pending.get(request.task) is not request:
                    return False
                if queued:
                    del self._pending[request.task]
                self._active_launch = request
                self._cancel_requested.clear()
            try:
                return self._do_start(request.task, request.exit_after)
            finally:
                with self._queue_lock:
                    self._active_launch = None


    def _do_start(self, task=None, exit_after=False):
        request = self._active_launch
        if task is None and request is not None:
            task, exit_after = request.task, request.exit_after
        if self._cancelled():
            return False

        bus = self._events.starting_emulator
        bus.emit(False, None, self.start_timeout)
        executor = self._runtime.executor
        try:
            if task is not None and task.enabled and task.paused:
                if self._cancelled():
                    return False
                task.exit_after_task |= exit_after
                task.unpause()
            elif task is not None and executor.current_task is not None:
                # Every task reuses the device already acquired by the running task.
                if not self._admit(executor, (task,), task, exit_after):
                    return False
            else:
                self._runtime.device_manager.do_refresh(True)
                if self._cancelled():
                    return False
                if self.start_exe and not self.start_device(initial_refresh_done=True):
                    return False
                self.check_gpu_driver_post_processing()
                candidates = [entry for entry in executor.get_all_tasks() if getattr(entry, "enable_after_start", False)]
                if task is not None and task not in candidates:
                    candidates.append(task)
                if not self._admit(executor, candidates, task, exit_after):
                    return False
        except Exception as error:
            _log.exception("游戏任务启动失败")
            bus.emit(True, self.tr(str(error) or type(error).__name__), 0)
            return False
        bus.emit(True, None, 0)
        return True

    def _admit(self, executor, candidates, explicit, exit_after):
        # Keep cancellation ordered with queue admission. Device work is outside this lock.
        with self._queue_lock:
            if self._cancelled():
                return False
            for task in candidates:
                if task is explicit and not task.enabled:
                    task.exit_after_task = bool(exit_after)
                elif task is explicit and exit_after:
                    task.exit_after_task = True
                self._mark_task_enabled(task)
            return executor.start() is not False
