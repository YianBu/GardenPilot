"""运行编排 · 通用任务执行器。

``Worker`` 在后台线程里按游戏分组：找窗口、建截图与输入、逐个构建并运行任务；
任务失败后仅在模块确认安全时继续队列，``StopRequested`` 上抛以停止整个队列。
"""

from __future__ import annotations

import threading
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QObject, Signal, Slot

from ..capture import create_capture
from ..errors import StopRequested
from ..failure_policy import classify_failure
from ..games import get_game
from ..input import GameInput
from ..modules import REGISTRY
from ..paths import TEMPLATE_DIR
from ..results import confirm_weekly, resolve_completion, result, task_result
from ..weekly import week_key, weekly_done, weekly_weekday
from ..tasks import build_task, get_spec, group_by_game
from ..window import (
    ensure_game_window_size,
    find_game_window,
    watch_game_window_size,
)

_TEMPLATE_CACHE: dict = {}
_TEMPLATE_CACHE_LOCK = threading.Lock()


def load_templates(game):
    """Templates are optional per module; missing folders just skip them.

    The TemplateSet is a static resource, so each (game, screen) is built once
    per process and shared by later runs.  加载目录与缩放规则由模块的
    ``load_templates(template_root, screen)`` 声明。
    """
    cache_key = (str(game.key), tuple(game.screen))
    with _TEMPLATE_CACHE_LOCK:
        if cache_key in _TEMPLATE_CACHE:
            return _TEMPLATE_CACHE[cache_key]
        try:
            module = REGISTRY.get(game.key)
            templates = module.load_templates(TEMPLATE_DIR, game.screen)
        except Exception:  # noqa: BLE001 - a broken template folder must not block OCR tasks
            templates = None
        _TEMPLATE_CACHE[cache_key] = templates
        return templates


class Worker(QObject):
    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, task_keys, use_ocr: bool, foreground: bool) -> None:
        super().__init__()
        self.task_keys = list(task_keys)
        self.use_ocr = use_ocr
        self.foreground = foreground
        self.runner = None
        self.capture_checkpoint = None
        self.current_key = ""
        self.stop_requested = False
        self.results: list[dict] = []
        self.failures: list[str] = []
        self.following_client = False
        self.scheduled = False
        self.week = week_key()

    def _run_one(self, key, runner) -> bool:
        spec = get_spec(key)
        self.runner = runner
        self.current_key = key
        started = datetime.now()
        tick = time.monotonic()
        runner.following_client = self.following_client
        runner.scheduled = self.scheduled
        runner.run_week = self.week

        def elapsed() -> int:
            return max(0, int(time.monotonic() - tick))

        self.log.emit(f"开始任务：{spec.name}")
        try:
            if self.scheduled and weekly_weekday(key) is not None:
                if self.week != week_key(started):
                    raise RuntimeError("已换周，取消上一周的任务")
                if weekly_done(key, started):
                    self.results.append(
                        task_result(key, "already", "本周已核验", started=started, seconds=elapsed())
                    )
                    return True
            if runner.run() is False:
                raise RuntimeError("任务返回失败")
            if self.stop_requested:
                raise StopRequested()
            outcome = getattr(runner, "result_state", "success")
            evidence = getattr(runner, "evidence", "")
            if weekly_weekday(key) is not None and outcome in ("success", "already") and not evidence:
                raise RuntimeError("未确认本周目标完成")
            row = task_result(key, outcome, evidence, started=started,
                              action=getattr(runner, "next_action", ""), seconds=elapsed())
            steps = getattr(runner, "step_results", ())
            if not getattr(runner, "test_mode", False) and resolve_completion("success", steps).outcome == "success":
                confirm_weekly(row)
            self.results.extend(getattr(runner, "step_results", ()))
            self.results.append(row)
            self.log.emit(f"任务结束：{spec.name}")
            return True
        except StopRequested:
            self.results.extend(getattr(runner, "step_results", ()))
            self.results.append(task_result(key, "stopped", "用户停止", started=started, seconds=elapsed()))
            raise
        except Exception as exc:
            self.results.extend(getattr(runner, "step_results", ()))
            safe = False
            if not self.stop_requested:
                try:
                    check = getattr(runner, "safe_to_continue", None)
                    safe = bool(check and check())
                except StopRequested:
                    raise
                except Exception as error:
                    self.log.emit(f"未确认安全返回：{error}")
            message = f"{spec.name}失败：{exc}"
            decision = classify_failure(message, safe=safe, task_key=key,
                                        outcome=getattr(runner, "failure_state", "failed"))
            self.log.emit("错误：" + message)
            self.results.append(task_result(
                key, getattr(runner, "failure_state", "failed"), str(exc),
                started=started, safe=safe,
                action=decision.next_step or ("继续独立任务" if safe else "停止当前游戏输入"),
                failure_class=decision.category, recovery=decision.next_step,
                needs_agent=decision.needs_agent, retryable=decision.retryable,
                seconds=elapsed(),
            ))
            self.failures.append(message)
            return safe
        finally:
            samples = getattr(runner, "timings", None)
            if isinstance(samples, list) and samples and self.results and self.results[-1].get("key") == key:
                self.results[-1]["timings"] = samples
            self.runner = None

    def _skip(self, keys, state, reason):
        for key in keys:
            try:
                self.results.append(task_result(key, state, reason, attempts=0))
            except KeyError:
                self.results.append(result(key, key, state, reason, attempts=0))
                continue
            if state in ("blocked", "unstarted") and self.scheduled:
                REGISTRY.get(get_spec(key).game).defer_blocked(
                    key, self.week, launch_failed=state == "unstarted",
                )

    def stop(self) -> None:
        self.stop_requested = True
        if self.runner is not None:
            self.runner.stop_requested = True

    @Slot()
    def run(self) -> None:
        from ..child_session import use_location

        with use_location(getattr(self, "location", None)):
            self._run_tasks()

    def _run_tasks(self) -> None:
        captures = []
        window_watches: list[threading.Event] = []
        self.failures.clear()
        fatal_error = False
        try:
            specs = [get_spec(key) for key in self.task_keys]
            need_ocr = self.use_ocr or any(spec.requires_ocr for spec in specs)
            ocr = None
            if need_ocr:
                self.status.emit("初始化 OCR")
                from garden_pilot.ocr import TextRecognizer

                ocr = TextRecognizer()

            for game_key, keys in group_by_game(self.task_keys):
                if self.stop_requested:
                    raise StopRequested()
                module = REGISTRY.get(game_key)
                if getattr(module, "owns_game_session", False):
                    for index, key in enumerate(keys):
                        if self.stop_requested:
                            raise StopRequested()
                        spec = get_spec(key)
                        runner = build_task(
                            key,
                            templates=None,
                            capture=None,
                            game_input=None,
                            ocr=None,
                            on_log=self.log.emit,
                            on_status=self.status.emit,
                            on_frame=self.preview.emit,
                        )
                        if not self._run_one(key, runner):
                            self._skip(keys[index+1:], "blocked", "未确认可继续的界面")
                            break
                    continue
                game = get_game(game_key)
                window = find_game_window(game)
                if window is None:
                    raise RuntimeError(f"没有找到{game.name}窗口，请先启动游戏")
                if getattr(module, "keeps_window_size", False):
                    ensure_game_window_size(game, self.log.emit)
                    # 游戏登录/读图/切场景后会把窗口改回自己的分辨率，运行全程盯着。
                    watch_stop = threading.Event()
                    window_watches.append(watch_stop)
                    threading.Thread(
                        target=watch_game_window_size,
                        args=(game, self.log.emit, watch_stop),
                        name=f"watch-window-{game_key}",
                        daemon=True,
                    ).start()
                    window = find_game_window(game) or window
                templates = load_templates(game)
                prefer_wgc = True
                checker = getattr(module, "prefer_wgc_capture", None)
                if callable(checker):
                    try:
                        from ..child_session import in_runner

                        prefer_wgc = bool(checker(in_child_session=in_runner()))
                    except Exception:  # noqa: BLE001 - 钩子异常时保持默认 WGC
                        prefer_wgc = True
                capture, backend = create_capture(
                    window, screen=game.screen, prefer_wgc=prefer_wgc
                )
                captures.append(capture)
                self.log.emit(f"{game.name}：截图方式 {backend}")
                warning = module.capture_backend_warning(backend)
                if warning:
                    self.log.emit(warning)
                background_input = GameInput(
                    window.hwnd,
                    window.client_rect,
                    use_foreground=False,
                )
                foreground_input = None
                for index, key in enumerate(keys):
                    if self.stop_requested:
                        raise StopRequested()
                    spec = get_spec(key)
                    task_foreground = bool(
                        self.foreground
                        or game.foreground_default
                        or spec.requires_foreground
                    )
                    if task_foreground:
                        if foreground_input is None:
                            foreground_input = GameInput(
                                window.hwnd,
                                window.client_rect,
                                use_foreground=True,
                            )
                        task_input = foreground_input
                    else:
                        task_input = background_input
                    task_ocr = ocr if (self.use_ocr or spec.requires_ocr) else None
                    runner = build_task(
                        key,
                        templates=templates,
                        capture=capture,
                        game_input=task_input,
                        ocr=task_ocr,
                        on_log=self.log.emit,
                        on_status=self.status.emit,
                        on_frame=self.preview.emit,
                    )
                    try:
                        can_continue = self._run_one(key, runner)
                    finally:
                        if self.capture_checkpoint is not None and not self.stop_requested:
                            self.capture_checkpoint(capture)
                    if not can_continue:
                        self._skip(keys[index+1:], "blocked", "未确认可继续的界面")
                        break
        except StopRequested:
            self.stop_requested = True
            self.log.emit("已停止")
            self.status.emit("已停止")
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            fatal_error = True
            self.log.emit("错误：" + str(exc))
            traceback.print_exc()
            self.failed.emit(str(exc))
        finally:
            recorded = {row["key"] for row in self.results}
            missing = [key for key in self.task_keys if key not in recorded]
            if self.stop_requested:
                self._skip(missing, "stopped", "已取消")
            elif fatal_error:
                self._skip(missing, "unstarted", "任务初始化失败")
            for watch_stop in window_watches:
                watch_stop.set()
            for capture in captures:
                try:
                    capture.close()
                except Exception as exc:
                    self.log.emit(f"截图会话关闭失败：{exc}")
            self.runner = None
            self.current_key = ""
            if self.failures and not self.stop_requested and not fatal_error:
                self.failed.emit("；".join(self.failures))
            self.finished.emit()
