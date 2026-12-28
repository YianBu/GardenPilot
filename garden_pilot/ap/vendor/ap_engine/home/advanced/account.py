"""The host owns account selection. Never infer it from another ledger."""

from ap_engine.account.store import account_key
from ap_engine.home.advanced.terminal import HomeTerminal


def check_terminal_account(task, terminal):
    if account_key(task.current_account_id) != terminal.account:
        raise RuntimeError(task.tr("请核对账号与家园终端的归属。"))


def task_terminal(task):
    return HomeTerminal(account_key(task.current_account_id))
