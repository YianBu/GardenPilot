"""Bridge the local order board and receipts to account-scoped production."""

import time

from ap_engine.data.home_tabs import Order
from ap_engine.home.advanced.account import check_terminal_account, task_terminal
from ap_engine.home.advanced.terminal import available_stock
from ap_engine.home.harvest import claim_home
from ap_engine.home.orders.board import OrderBoard
from ap_engine.tasks.queue_members import ReviewRequired

OWNER = "home.orders"


def validate_plan(snapshot):
    # No sale, equipment or third-party requests are authorized in the order task.
    if (snapshot.get("sales") or any(
        row.get("owner") != OWNER or row.get("recipe", {}).get("consumer") != "home.submit_orders"
        or row.get("sale") for row in snapshot["requests"]
    ) or any("attempts" in row for row in snapshot["batches"])):
        raise ReviewRequired("家园账本包含其他类型的请求，请先核对。")


def use_account_plan(task, ledger):
    snapshot = task_terminal(task).read()
    validate_plan(snapshot)
    if ledger.unsettled or any(rule.enabled for rule in ledger.rules.values()):
        if snapshot["requests"] or snapshot["batches"]:
            raise ReviewRequired("新旧家园终端都有未结算的记录，请先核对生产槽。")
        return False
    return True


def run_orders(task, config):
    from ap_engine.home.advanced.scheduler import (
        OrderSelectionTimeout, refresh_inventory, run_once, select_orders,
    )

    terminal = task_terminal(task)
    initial = terminal.read()
    validate_plan(initial)
    ordinary = config.get("提交普通订单") is True
    kiln = config.get("使用元素石炉转换") is True
    auto = config.get("自动开始制作并提交") is True
    board = OrderBoard(task)
    submitted = refreshed = 0
    scanned = set()
    collected_at = time.time()
    claim_home(task)
    snapshot = None
    if initial["batches"]:
        # Reconcile the increase before any delivery can consume the output.
        snapshot = refresh_inventory(task, terminal, scanned=scanned, collected_at=collected_at)
        validate_plan(snapshot)
        if snapshot["batches"]:
            task.log_info("上批仍在制作或收取尚未确认，下次再核对。")
            return True
    while True:
        check_terminal_account(task, terminal)
        scan = board.scan(ordinary=ordinary, on_submit=lambda n: task.info_set(task.tr("已提交订单"), submitted + n))
        submitted += scan.submitted
        if scan.skipped and initial["requests"]:
            raise ReviewRequired("部分订单未读清，保留原计划，未追加制作。")
        if not (scan.orders or scan.remaining or initial["requests"] or initial["batches"]):
            return True
        if snapshot is None or scan.submitted:
            snapshot = refresh_inventory(task, terminal, scanned=scanned, collected_at=collected_at)
            validate_plan(snapshot)
        if snapshot["batches"]:
            task.log_info("上批仍在制作，下次收取后再安排。")
            return True
        try:
            recipe = select_orders({**snapshot, "requests": []}, scan.orders, kiln)
        except OrderSelectionTimeout as exc:
            raise ReviewRequired("家园选单超时，保留原计划，未刷新或开工。") from exc
        reserved = [Order(*pair) for pair in recipe.ingredients] if recipe else []
        if not scan.remaining or refreshed >= 6 or scan.skipped:
            break
        changed = board.refresh_infeasible(available_stock(snapshot), kiln=kiln, skip=reserved, max_count=6-refreshed)
        if not changed:
            break
        refreshed += changed
        task.info_set(task.tr("已刷新订单"), refreshed)

    check_terminal_account(task, terminal)
    terminal.replace_virtual_request(snapshot["revision"], OWNER, recipe, kiln=kiln)
    if auto and recipe:
        status, detail = run_once(task, terminal, scanned=scanned, include_equipment=False, single_batch=True)
        if status == "blocked":
            raise ReviewRequired(f"本轮制作暂停，保留家园订单。{detail}")
    task.log_info(f"家园订单已提交 {submitted} 单，刷新 {refreshed} 单，已选 {len(reserved)} 单。")
    return True
