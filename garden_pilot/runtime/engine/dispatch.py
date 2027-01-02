"""Serial execution of tasks and callbacks within one game session."""

from collections import deque
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Condition, RLock, Thread, current_thread
import logging
import time

from garden_pilot.runtime.engine.errors import (
    CaptureException, ExecutorBusyException, FinishedException, HotkeyConfigException,
    TaskDisabledException,
)


_log = logging.getLogger("gpcore.dispatch")


@dataclass(frozen=True)
class EngineJob:
    name: str
    future: Future

    def cancel(self):
        return self.future.cancel()


class EngineDispatch:
    """Own task state and wakeups. The runtime supplies frame and device operations."""

    def _init_dispatch(self, events, keep_awake):
        self._events = events
        self._keep_awake = keep_awake
        self.lock = RLock()
        self._wake_condition = Condition(self.lock)
        self._wake_version = 0
        self.paused = True
        self.pause_start = time.time()
        self.pause_end_time = self.pause_start
        self.current_task = None
        self.current_job = None
        self._exclusive_owner = None
        self.onetime_tasks = []
        self.trigger_tasks = []
        self.onetime_task_queue = []
        self._jobs = deque()
        self.trigger_task_index = -1
        self.thread = None
        self._destroyed = False
        if hasattr(self.exit_event, "bind_condition"):
            self.exit_event.bind_condition(self._wake_condition)

    @property
    def exclusive_owner(self):
        return self._exclusive_owner

    def _wake_executor(self):
        with self._wake_condition:
            self._wake_version += 1
            self._wake_condition.notify_all()

    def _get_wake_version(self):
        with self.lock:
            return self._wake_version

    def _wait_for_activity(self, timeout, wake_version=None):
        with self._wake_condition:
            if self.exit_event.is_set() or (wake_version is not None and wake_version != self._wake_version):
                return True
            return self._wake_condition.wait(max(0.0, timeout))

    def start(self):
        with self.lock:
            if self.exit_event.is_set() or self._destroyed:
                return False
            resumed = self.paused
            self.paused = False
            if self.thread is None:
                self.thread = Thread(target=self.execute, name="TaskExecutor")
                self.thread.start()
            self._wake_executor()
        if resumed:
            self._events.executor_paused.emit(False)
        return True

    def pause(self, task=None):
        with self.lock:
            if task is not None:
                if self.current_task is not task:
                    raise ValueError("只能暂停正在运行的任务")
                return
            if self.paused:
                return False
            self.paused = True
            self.pause_start = time.time()
            self._wake_executor()
        self.reset_scene(check_enabled=False)
        self._events.executor_paused.emit(True)
        return True

    def blocked_by_pause(self):
        if self.current_job is not None and self.is_executor_thread():
            return False
        return self.paused or bool(self.current_task and self.current_task.paused)

    def stop_current_task(self):
        with self.lock:
            task = self.current_task
            if task is None:
                return False
            task.disable()
            task._paused = False
            self._wake_executor()
        return True

    def is_executor_thread(self):
        return self.thread is current_thread()

    def check_enabled(self, check_pause=True):
        while True:
            if self.exit_event.is_set():
                raise FinishedException()
            task = self.current_task
            if task is not None and not task.enabled:
                raise TaskDisabledException()
            if not check_pause or self.debug_mode or not self.blocked_by_pause():
                return
            self._wait_for_activity(0.1)

    def sleep(self, timeout, reset_scene=True):
        if reset_scene:
            self.reset_scene(check_enabled=False)
        remaining = max(0, timeout)
        self.pause_end_time = time.time() + remaining
        while remaining > 0:
            self.check_enabled(check_pause=False)
            wake_version = self._get_wake_version()
            if not self.debug_mode and self.blocked_by_pause():
                self._wait_for_activity(0.1, wake_version)
                continue
            # No frame or foreground work is attempted while a game window is unavailable.
            interaction = self.interaction
            if not self.debug_mode and interaction is not None and not interaction.should_capture():
                self._wait_for_activity(0.1, wake_version)
                continue
            limit = min(remaining, 0.1)
            task = self.current_task
            interval = getattr(task, "sleep_check_interval", -1)
            if not self.debug_mode and interval >= 0 and not task.in_sleep_check and self.is_executor_thread():
                if time.time() - task.last_sleep_check_time >= interval:
                    task.in_sleep_check = True
                    try:
                        self.next_frame()
                        task.sleep_check()
                        self.reset_scene()
                    finally:
                        task.last_sleep_check_time = time.time()
                        task.in_sleep_check = False
            started = time.monotonic()
            self._wait_for_activity(limit, wake_version)
            remaining -= min(remaining, time.monotonic() - started)
        self.check_enabled(check_pause=False)

    def enqueue_onetime_task(self, task):
        with self.lock:
            registered = task in self.onetime_tasks
            if registered and not self.exit_event.is_set() and task not in self.onetime_task_queue:
                self.onetime_task_queue.append(task)
            self._wake_executor()
            return registered and not self.exit_event.is_set()

    def remove_onetime_task(self, task):
        with self.lock:
            if task not in self.onetime_task_queue:
                return False
            self.onetime_task_queue.remove(task)
            self._wake_executor()
            return True

    def waiting_for_task(self, task):
        with self.lock:
            if not task.enabled or self.current_task is task:
                return None
            waiting = [candidate for candidate in self.onetime_task_queue if candidate.enabled]
            if task not in waiting:
                return None
            index = waiting.index(task)
            return waiting[index - 1] if index else self.current_task

    def submit(self, callback, *, name="后台回调"):
        if not callable(callback):
            raise TypeError("执行器回调必须可调用")
        job = EngineJob(name, Future())
        with self.lock:
            if self.exit_event.is_set() or self._destroyed or self.exclusive_owner is not None:
                raise ExecutorBusyException("引擎已停止或由其他任务独占")
            self._jobs.append((job, callback))
            if self.thread is None:
                # A queued callback may run before any game task has been started.
                self.thread = Thread(target=self.execute, name="TaskExecutor")
                self.thread.start()
            self._wake_executor()
        return job

    def _take_job(self):
        with self.lock:
            while self._jobs and not self.exit_event.is_set():
                job, callback = self._jobs.popleft()
                if job.future.set_running_or_notify_cancel():
                    self.current_job = job
                    return job, callback
        return None

    def _run_job(self, job, callback):
        try:
            if self.exit_event.is_set():
                raise FinishedException()
            result = callback()
        except BaseException as exc:
            job.future.set_exception(exc)
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
        else:
            job.future.set_result(result)
        finally:
            with self.lock:
                self.current_job = None

    def next_task(self):
        with self.lock:
            if self.exit_event.is_set() or self.paused or self.exclusive_owner is not None:
                return None, False, False
            while self.onetime_task_queue:
                selected = self.onetime_task_queue.pop(0)
                if selected.enabled:
                    return selected, True, False
            for task in self.onetime_tasks:
                if task.enabled:
                    return task, True, False
            triggers = tuple(self.trigger_tasks)
            previous = self.trigger_task_index
            begin = (previous + 1) % len(triggers) if triggers else 0
        for offset in range(len(triggers)):
            index = (begin + offset) % len(triggers)
            trigger = triggers[index]
            if self._jobs or self.onetime_task_queue or self.exit_event.is_set() or self.paused:
                break
            if trigger.enabled and trigger.should_trigger():
                self.trigger_task_index = index
                return trigger, previous == -1 or index <= previous, True
        return None, False, False

    def active_trigger_task_count(self):
        return sum(task.enabled for task in self.trigger_tasks)

    def trigger_sleep(self):
        interval = self.basic_options.get("Trigger Interval", 1) / 1000
        self._wait_for_activity(max(0.001, interval))

    def next_trigger_delay(self, default=1.0):
        now = time.time()
        deadlines = [max(0.0, task.last_trigger_time + task.trigger_interval - now)
                     for task in self.trigger_tasks if task.enabled and task.trigger_interval > 0]
        return max(0.01, min([default, *deadlines]))

    def execute(self):
        try:
            while not self.exit_event.is_set():
                wake_version = self._get_wake_version()
                job = self._take_job()
                if job is not None:
                    self._run_job(*job)
                    continue
                task, fresh_scene, is_trigger = self.next_task()
                if task is not None:
                    self._dispatch_task(task, fresh_scene, is_trigger)
                    if is_trigger:
                        if not self._jobs and not self.onetime_task_queue:
                            self.trigger_sleep()
                    continue
                self._wait_for_activity(self.next_trigger_delay(), wake_version)
        except FinishedException:
            pass
        finally:
            self.destroy()

    def _dispatch_task(self, task, fresh_scene, is_trigger):
        if self.exit_event.is_set() or not task.enabled:
            return
        self.current_task = task
        task.running = True
        task.start_time = time.time()
        try:
            if not is_trigger:
                self._events.task.emit(task)
            self.check_enabled()
            if fresh_scene or time.time() - self._last_frame_time > 0.2:
                self.reset_scene()
            self._prepare_task_for_run(is_trigger)
            self.check_enabled()
            if is_trigger:
                if self._frame is None and getattr(task, "needs_frame", True):
                    return
                if task.run():
                    self.reset_scene()
                    self.trigger_task_index = -1
            else:
                self._keep_awake(True)
                try:
                    self.check_enabled()
                    task.run()
                    self.check_enabled(check_pause=False)
                finally:
                    self._keep_awake(False)
                task.disable()
                self._events.task_done.emit(task)
                if task.exit_after_task or task.config.get("Exit After Task"):
                    self._close_after_task()
        except TaskDisabledException:
            self._events.notification.emit("Stopped", task.name, False, False, None, None, None)
        except FinishedException:
            raise
        except Exception as exc:
            self._report_task_failure(task, exc)
        finally:
            self._finish_task(task, is_trigger)

    def _finish_task(self, task, is_trigger_task):
        task.running = False
        self.current_task = None
        if not is_trigger_task:
            self._events.task.emit(task)

    def _report_task_failure(self, task, exc):
        message = str(exc) or type(exc).__name__
        task.info_set("Error", message)
        try:
            task.disable()
        except Exception:
            _log.exception("禁用失败任务时无法写入配置")
        if isinstance(exc, CaptureException):
            self._events.capture_error.emit()
        details = {"key": exc.key} if isinstance(exc, HotkeyConfigException) else None
        self._events.notification.emit(message, task.name, True, True, None, details, None)
        if self._frame is not None:
            self._events.screenshot.emit(self._frame, task.name, True, None)
        _log.error("任务执行失败 %s", task.name, exc_info=exc)

    def _close_after_task(self):
        if self.exit_event.wait(self.config.get("exit_after_delay", 5)):
            return
        self.device_manager.stop_hwnd()
        if not self.exit_event.wait(self.config.get("exit_after_stop_delay", 5)):
            self._events.quit.emit()

    def stop(self):
        self.exit_event.set()
        self._wake_executor()

    def destroy(self):
        with self.lock:
            if self._destroyed:
                return
            self._destroyed = True
            tasks = self.get_all_tasks()
            jobs = list(self._jobs)
            self._jobs.clear()
            self.onetime_task_queue.clear()
            self.onetime_tasks = []
            self.trigger_tasks = []
        for job, _ in jobs:
            job.cancel()
        for owner in [*tasks, self.interaction]:
            if owner is not None:
                try:
                    owner.on_destroy()
                except Exception:
                    _log.exception("清理引擎任务失败")
        self._release_executor_media()

    def wait_until_done(self):
        if self.thread is not None and not self.is_executor_thread():
            self.thread.join()

    def get_all_tasks(self):
        return self.onetime_tasks + self.trigger_tasks

    def get_task_by_class_name(self, class_name):
        return next((task for task in self.get_all_tasks() if type(task).__name__ == class_name), None)

    def get_task_by_class(self, cls):
        tasks = self.get_all_tasks()
        exact = next((task for task in tasks if type(task) is cls), None)
        return exact if exact is not None else next((task for task in tasks if isinstance(task, cls)), None)
