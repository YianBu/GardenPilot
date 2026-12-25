"""运行编排 · 悬浮窗（HUD）快照构建。

函数只读取传入的状态对象（宿主窗口或测试替身），不直接操作 Qt 控件；
``GardenWindow`` 上的 ``_hud_*`` 方法保留为同名转发。
"""

from __future__ import annotations

from ..run_hud import HudRow, hud_group_rows
from ..tasks import schedule_plan_name, task_names
from .plan import worker_execution_order


def hud_short(text: str, limit: int = 64) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def worker_keys(keys) -> list[str]:
    """Worker execution order, matching the game grouping inside Worker.run()."""
    return worker_execution_order(keys)


def queued_rows(schedule_queue) -> list[HudRow]:
    rows: list[HudRow] = []
    for plan in list(schedule_queue or []):
        label = str(getattr(plan, "name", "") or "").strip()
        if not label:
            label = (
                schedule_plan_name(getattr(plan, "active_task_keys", []) or [])
                or "计划任务"
            )
        rows.append(HudRow(label, "", "pending", ""))
    return rows


def parallel_snapshot(
    run,
    *,
    background_plan_name: str = "",
    release_pending=(),
    schedule_queue=(),
) -> dict:
    title = str(run.plan_name or background_plan_name or "")
    rows: list[HudRow] = []
    order = {key: index for index, key in enumerate(run.auto_keys)}

    def lane_rank(lane) -> int:
        positions = [order[key] for key in lane.task_keys if key in order]
        return min(positions) if positions else len(order)

    release_pending = set(release_pending or ())
    for lane in sorted(run.lanes.values(), key=lane_rank):
        if lane.done:
            continue
        detail = str(lane.last_status or "")
        if lane.stopping:
            detail = "正在停止…"
        elif lane.active_kind == "launcher":
            detail = "正在启动游戏…"
        elif lane.lane_id in release_pending:
            detail = "等待游戏退出…"
        if lane.active_kind or lane.current_kind or lane.current_keys:
            kind = lane.current_kind or "worker"
            current_key = str(getattr(lane.worker, "current_key", "") or "")
            rows.extend(
                hud_group_rows(
                    kind,
                    list(lane.current_keys),
                    state="running",
                    current_key=current_key,
                    detail=detail,
                )
            )
        if lane.stopping:
            continue
        for group_kind, group_keys in lane.groups:
            rows.extend(hud_group_rows(group_kind, group_keys, state="pending"))
    rows.extend(queued_rows(schedule_queue))
    final_title = title or schedule_plan_name(run.auto_keys) or "计划任务"
    return {
        "caption": "running",
        "title": title,
        "final_title": final_title,
        "rows": rows,
        "failed": any(lane.failed for lane in run.lanes.values()),
    }


def running_snapshot(state) -> dict:
    run = state._parallel_run
    if run is not None:
        return parallel_snapshot(
            run,
            background_plan_name=state._background_plan_name,
            release_pending=state._lane_release_pending,
            schedule_queue=state._schedule_queue,
        )
    title = str(state._background_plan_name or "")
    rows: list[HudRow] = []
    run_label = ""
    test_spec = getattr(state, "_test_spec", None)
    if test_spec is not None and getattr(state, "_test_thread", None) is not None:
        run_label = str(getattr(test_spec, "name", "测试"))
        rows.append(
            HudRow(run_label, str(getattr(test_spec, "resource", "") or ""), "running", "stop")
        )
    elif state.ww_engine_worker is not None:
        label = state._active_ww_engine_label or "鸣潮每日"
        run_label = label
        status_label = state.active_ww_engine_status_label
        detail = status_label.text() if status_label is not None else ""
        if label == "鸣潮每日":
            rows.extend(
                hud_group_rows("engine", ["daily"], state="running", detail=detail)
            )
        else:
            rows.append(HudRow(label, "", "running", "stop"))
    elif state.nte_launch_worker is not None:
        keys = worker_keys(state._nte_launch_keys)
        run_label = schedule_plan_name(keys) or task_names(keys)
        rows.extend(
            hud_group_rows(
                "worker", keys, state="running", detail="正在启动游戏…"
            )
        )
    elif state.worker is not None:
        keys = worker_keys(state.worker.task_keys)
        run_label = str(getattr(state, "_active_run_label", "") or "") or (
            schedule_plan_name(keys) or task_names(keys)
        )
        rows.extend(
            hud_group_rows(
                "worker",
                keys,
                state="running",
                current_key=str(getattr(state.worker, "current_key", "") or ""),
                detail=str(getattr(state, "_last_schedule_status", "") or ""),
            )
        )
    elif state._auto_sequence_active and state._active_auto_step is not None:
        kind, keys = state._active_auto_step
        run_label = schedule_plan_name(keys) or task_names(keys)
        detail = "等待游戏退出…" if state._auto_release_pending else ""
        rows.extend(hud_group_rows(kind, keys, state="running", detail=detail))
    if state._auto_sequence_active:
        for kind, keys in state._auto_plans:
            rows.extend(hud_group_rows(kind, keys, state="pending"))
    rows.extend(queued_rows(getattr(state, "_schedule_queue", []) or []))
    final_title = title or run_label or "任务"
    failed = bool(getattr(state, "_run_failed", False)) or (
        bool(state._auto_sequence_active) and bool(getattr(state, "_auto_run_failed", False))
    )
    return {
        "caption": "running",
        "title": title,
        "final_title": final_title,
        "rows": rows,
        "failed": failed,
    }


def final_snapshot(
    snapshot: dict,
    *,
    last_status: str = "",
    stop_requested: bool = False,
) -> dict:
    title = str(
        snapshot.get("final_title") or snapshot.get("title") or "任务"
    )
    rows = snapshot.get("rows") or []
    status = str(last_status or "")
    snapshot_failed = bool(snapshot.get("failed"))
    lanes_failed = any(getattr(row, "state", "") == "failed" for row in rows)
    if stop_requested or "停止" in status:
        caption, detail = "stopped", "已停止"
    elif snapshot_failed or lanes_failed or "失败" in status:
        caption, detail = "failed", hud_short(
            status if "失败" in status else "运行失败", 32
        )
    else:
        caption, detail = "done", "已完成"
    rows = [HudRow("本次运行", detail, caption, "run")]
    return {"caption": caption, "title": title, "rows": rows}
