"""测试页后端：收集各模块的 ``TestSpec``、在后台线程单项运行并给出结构化结果。

测试只跑一个模块/一个入口，不写周常完成标记、不写计划完成标记、不触发通知。
涉及体力/精力/行程/活力的测试项在引擎里走「不消耗」分支（见各模块 ``test_specs``
的 ``resource`` 声明），其余测试项只读或仅操作菜单。
"""

from __future__ import annotations

import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject, Signal, Slot

from .failure_policy import classify_failure
from .game_packs import availability_error
from .modules import REGISTRY
from .results import result
from .test_spec import TestSpec, resolve_test_runner


# --------------------------------------------------------------------- 目录
def all_test_specs() -> list[TestSpec]:
    """按模块注册顺序收集全部测试项（模块内按 order、key 排序）。"""
    specs: list[TestSpec] = []
    for module in REGISTRY.modules:
        if availability_error(module.key):
            continue
        try:
            declared = list(module.test_specs())
        except Exception:  # noqa: BLE001 - a broken module must not hide other tests
            declared = []
        specs.extend(sorted(declared, key=lambda spec: (int(spec.order), spec.key)))
    return specs


def get_test_spec(key: str) -> TestSpec:
    for spec in all_test_specs():
        if spec.key == key:
            return spec
    raise KeyError(f"unknown test: {key}")


def specs_by_game() -> list[tuple[str, str, list[TestSpec]]]:
    """[(game key, 显示名, 测试项列表)]，只包含有测试项的游戏。"""
    grouped: dict[str, list[TestSpec]] = {}
    for spec in all_test_specs():
        grouped.setdefault(spec.game, []).append(spec)
    result_list: list[tuple[str, str, list[TestSpec]]] = []
    for module in REGISTRY.modules:
        specs = grouped.get(module.key)
        if specs:
            result_list.append((module.key, module.profile.name, specs))
    return result_list


# --------------------------------------------------------------------- 结果
def build_test_row(
    spec: TestSpec,
    outcome: str,
    evidence: str,
    started: datetime,
    *,
    safe: bool | None = None,
    error: str = "",
    steps: list | None = None,
    seconds: int | None = None,
) -> dict:
    row = result(
        f"test:{spec.key}",
        spec.name,
        outcome,
        evidence,
        game=spec.game,
        started=started,
        safe=safe,
        steps=steps,
        seconds=seconds,
    )
    if outcome in ("failed", "uncertain", "blocked"):
        decision = classify_failure(
            error or evidence, safe=safe, task_key=spec.task_key or spec.key, outcome=outcome
        )
        row.update(
            failure_class=decision.category,
            recovery=decision.next_step,
            needs_agent=decision.needs_agent,
            retryable=decision.retryable,
            action=decision.next_step,
            error=str(error or evidence),
        )
    elif outcome == "stopped":
        row.update(action="已停止；如需继续请重新运行测试")
    return row


class _StopEvent:
    """把 ``stop_check`` 可调用对象适配成 ``threading.Event`` 的最小接口。"""

    def __init__(self, check) -> None:
        self._check = check

    def is_set(self) -> bool:
        return bool(self._check and self._check())

    def wait(self, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() < deadline:
            if self.is_set():
                return True
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        return self.is_set()


def _first_text(info: dict) -> str:
    for key in ("测试结果", "任务结果", "结果", "委托每日结算", "家园每日结算", "制作出售结算", "订单测试"):
        value = str(info.get(key) or "").strip()
        if value:
            return value
    for key, value in info.items():
        if str(key).startswith("结果 · ") and str(value).strip():
            return f"{str(key)[len('结果 · '):]}：{value}"
    return ""


def _engine_outcome(result_dict: dict, *, stop_check=None, task_key: str = "") -> dict:
    info = dict(result_dict.get("info") or {})
    evidence = str(result_dict.get("evidence") or "")
    error = str(result_dict.get("error") or "")
    stopped = bool(result_dict.get("stopped")) or bool(stop_check and stop_check())
    if stopped:
        return {
            "ok": False,
            "stopped": True,
            "outcome": "stopped",
            "evidence": evidence or "用户停止",
            "error": "用户停止",
            "safe": None,
            "info": info,
        }
    ok = bool(result_dict.get("ok"))
    if not ok and not error:
        error = _first_text(info) or "测试未通过"
    if ok and not evidence:
        evidence = _first_text(info) or "测试通过"
    return {
        "ok": ok,
        "stopped": False,
        "outcome": "success" if ok else "failed",
        "evidence": evidence,
        "error": "" if ok else error,
        "safe": bool(info.get("已安全返回") or info.get("未执行")) if not ok else None,
        "info": info,
    }


# --------------------------------------------------------------- 专用执行器
def run_ap_engine_test(
    spec: TestSpec,
    *,
    on_log,
    on_status,
    on_frame=None,
    stop_check=None,
    set_runner=None,
) -> dict:
    """AP 引擎单项测试（测试页）：委托每日/家园订单走不消耗分支，其余按常规任务。"""
    from .ap.runtime import run_ap_task
    from .ap.settings import load_settings
    from .games import get_game
    from .window import ensure_game_window_size, find_game_window

    def stop() -> bool:
        return bool(stop_check and stop_check())

    settings = load_settings(strict=True)
    if find_game_window(get_game("ap")) is None:
        from .ap.launcher import launch_ap

        on_log("未找到蓝色星原窗口，正在尝试启动并进入主界面…")
        if not launch_ap(on_log, _StopEvent(stop)):
            return {
                "ok": False,
                "stopped": stop(),
                "outcome": "stopped" if stop() else "failed",
                "evidence": "",
                "error": "未能启动蓝色星原或进入主界面",
                "info": {},
            }
    # 蓝色星原引擎按 1920x1080 客户区校准坐标，测试前与正式运行一样固定窗口尺寸。
    ensure_game_window_size(get_game("ap"), on_log)
    # 只有委托每日（停在开战前）走不消耗测试分支，其余按常规任务运行。
    test_mode = spec.task_key in ("ap_commission_daily",)
    result_dict = run_ap_task(
        spec.task_key,
        settings,
        on_log=on_log,
        on_status=on_status,
        stop_requested=stop,
        test_mode=test_mode,
    )
    return _engine_outcome(result_dict, stop_check=stop, task_key=spec.task_key)


def run_sp_engine_test(
    spec: TestSpec,
    *,
    on_log,
    on_status,
    on_frame=None,
    stop_check=None,
    set_runner=None,
) -> dict:
    """SP 引擎单项测试（测试页）：历练停在入场前；咖啡工坊不领奖；其余模块只跑该模块。"""
    from .sp.runtime import run_sp_task
    from .sp.settings import load_settings

    def stop() -> bool:
        return bool(stop_check and stop_check())

    # 历练（停在入场前）与咖啡工坊（领取次数 0）走测试分支；其余附加模块按常规运行。
    test_mode = spec.task_key in ("sp_training", "sp_coffee")
    result_dict = run_sp_task(
        spec.task_key,
        load_settings(strict=True),
        on_log=on_log,
        on_status=on_status,
        stop_requested=stop,
        test_mode=test_mode,
    )
    return _engine_outcome(result_dict, stop_check=stop, task_key=spec.task_key)


def run_nte_energy_probe(
    spec: TestSpec,
    *,
    on_log,
    on_status,
    on_frame=None,
    stop_check=None,
    set_runner=None,
) -> dict:
    """异环排球清活力只读探测：读地图活力余额后停手，不开赛、不消耗活力。"""
    from .nte.combat_runner import run_volleyball_energy_task
    from .nte.settings import load_settings

    def stop() -> bool:
        return bool(stop_check and stop_check())

    on_log("排球清活力探测：只读取地图活力余额，不进入球场、不开赛（不消耗活力）")
    on_status("只读活力余额")
    result_dict = run_volleyball_energy_task(
        load_settings(strict=True), on_log, stop, probe_only=True
    )
    balance = result_dict.get("balance")
    reason = str(result_dict.get("reason") or "")
    error = str(result_dict.get("error") or "")
    if stop() or result_dict.get("stopped"):
        return {
            "ok": False,
            "stopped": True,
            "outcome": "stopped",
            "evidence": "用户停止",
            "error": "用户停止",
            "info": {},
        }
    if result_dict.get("ok") and balance is not None:
        return {
            "ok": True,
            "stopped": False,
            "outcome": "success",
            "evidence": f"活力 {balance} · {reason or '余额已核验'} · 未开赛（不消耗活力）",
            "error": "",
            "info": {"活力余额": balance, "EnergyReason": reason},
        }
    return {
        "ok": False,
        "stopped": False,
        "outcome": "failed",
        "evidence": "",
        "error": reason or error or "未读到活力余额",
        "info": {"EnergyReason": reason},
    }


# ----------------------------------------------------------------- 统一入口
def run_test_spec(
    spec: TestSpec,
    *,
    on_log=None,
    on_status=None,
    on_frame=None,
    stop_check=None,
    set_runner=None,
) -> dict:
    """运行一个测试项并返回 ``{ok, stopped, outcome, evidence, error, safe, info}``。"""
    log = on_log or (lambda _m: None)
    status = on_status or (lambda _s: None)
    check = stop_check or (lambda: False)

    if spec.runner is not None:
        runner = resolve_test_runner(spec)
        return runner(
            spec,
            on_log=log,
            on_status=status,
            on_frame=on_frame,
            stop_check=check,
            set_runner=set_runner,
        )

    if not spec.task_key:
        return {
            "ok": False,
            "stopped": False,
            "outcome": "failed",
            "evidence": "",
            "error": "测试项未声明 task_key 或 runner",
            "info": {},
        }

    from .errors import StopRequested
    from .tasks.registry import build_task

    runner = build_task(
        spec.task_key,
        templates=None,
        capture=None,
        game_input=None,
        ocr=None,
        on_log=log,
        on_status=status,
        on_frame=on_frame,
    )
    if set_runner is not None:
        set_runner(runner)
    try:
        returned = runner.run()
        if check():
            raise StopRequested()
        if returned is False:
            raise RuntimeError("任务返回失败")
    except StopRequested:
        return {
            "ok": False,
            "stopped": True,
            "outcome": "stopped",
            "evidence": "用户停止",
            "error": "用户停止",
            "info": {},
        }
    except Exception as exc:  # noqa: BLE001 - reported as a failed test
        info = getattr(runner, "info", {}) or {}
        evidence = str(getattr(runner, "evidence", "") or "")
        error = str(exc)
        if evidence and evidence not in error:
            error = f"{error}（{evidence}）"
        return {
            "ok": False,
            "stopped": bool(check()),
            "outcome": "stopped" if check() else "failed",
            "evidence": evidence,
            "error": error,
            "safe": None,
            "steps": list(getattr(runner, "step_results", ()) or ()),
            "info": info,
        }
    evidence = str(getattr(runner, "evidence", "") or "") or "测试通过"
    return {
        "ok": True,
        "stopped": False,
        "outcome": "success",
        "evidence": evidence,
        "error": "",
        "safe": None,
        "steps": list(getattr(runner, "step_results", ()) or ()),
        "info": dict(getattr(runner, "info", {}) or {}),
    }


class TestRunWorker(QObject):
    """在后台线程里运行一个测试项；信号都在 GUI 线程发射。"""

    log = Signal(str)
    status = Signal(str)
    preview = Signal(object)
    finished = Signal(dict)

    def __init__(self, spec: TestSpec, location=None) -> None:
        super().__init__()
        self.spec = spec
        self.location = location
        self.stop_event = threading.Event()
        self.runner = None
        self._started = datetime.now()

    def _remember(self, runner) -> None:
        self.runner = runner

    def stop(self) -> None:
        self.stop_event.set()
        runner = self.runner
        if runner is not None and hasattr(runner, "stop_requested"):
            try:
                runner.stop_requested = True
            except Exception:
                pass

    @Slot()
    def run(self) -> None:
        spec = self.spec
        self.log.emit(f"开始测试：{spec.name}（{spec.resource or '常规'}）")
        self.status.emit("运行中")
        try:
            from . import child_session

            location = self.location or child_session.resolve_location(spec.game)
            if location.game_key != spec.game:
                raise ValueError("测试项与运行位置不匹配")
            if location.remote:
                manager = child_session.get_manager()
                response = manager.run_step(
                    "run_test", {"test_key": spec.key, "game_key": spec.game},
                    location=location, on_log=self.log.emit, on_status=self.status.emit,
                    on_frame=self.preview.emit, stop_requested=self.stop_event.is_set,
                )
                outcome = dict(response.get("test_result") or {})
                if response.get("stopped"):
                    outcome.update(ok=False, stopped=True)
                elif not response.get("ok") or not outcome.get("ok"):
                    outcome.update(ok=False, outcome="failed",
                                   error=response.get("error") or outcome.get("error") or "子会话未确认测试结果")
            else:
                with child_session.use_location(location):
                    outcome = run_test_spec(
                        spec, on_log=self.log.emit, on_status=self.status.emit,
                        on_frame=self.preview.emit, stop_check=self.stop_event.is_set,
                        set_runner=self._remember,
                    )
        except Exception as exc:  # noqa: BLE001 - a broken runner becomes a failed test
            outcome = {
                "ok": False,
                "stopped": False,
                "outcome": "failed",
                "evidence": "",
                "error": f"{type(exc).__name__}: {exc}",
                "info": {},
            }
        stopped = bool(outcome.get("stopped")) or self.stop_event.is_set()
        if stopped:
            outcome.update(ok=False, outcome="stopped", error="用户停止")
        ok = bool(outcome.get("ok")) and not stopped
        outcome["ok"] = ok
        outcome["spec"] = spec.key
        outcome["row"] = build_test_row(
            spec,
            outcome.get("outcome") or ("success" if ok else "failed"),
            str(outcome.get("evidence") or outcome.get("error") or ""),
            self._started,
            safe=outcome.get("safe"),
            error=str(outcome.get("error") or ""),
            steps=outcome.get("steps") or None,
            seconds=max(0, int((datetime.now() - self._started).total_seconds())),
        )
        self.finished.emit(outcome)
