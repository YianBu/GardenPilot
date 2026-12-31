"""The host owns account selection. Never infer it from another ledger."""

from garden_pilot.ap.engine.account.store import account_key
from garden_pilot.ap.engine.home.advanced.terminal import HomeTerminal


def check_terminal_account(task, terminal):
    if account_key(task.current_account_id) != terminal.account:
        raise RuntimeError(task.tr("请核对账号与家园终端的归属。"))


def task_terminal(task, terminal=None):
    if terminal is None:
        ctx = vars(task).get("queue_context")
        terminal = getattr(getattr(ctx, "host", None), "home_terminal", None) if ctx else None
    if terminal is None:
        terminal = HomeTerminal(account_key(task.current_account_id))
    check_terminal_account(task, terminal)
    return terminal
