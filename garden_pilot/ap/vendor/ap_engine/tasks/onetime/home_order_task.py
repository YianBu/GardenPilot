from gpcore import WaitFailedException
from gpcore.task.exceptions import CaptureBusyException, CaptureException

from ap_engine.core.base_game_task import BaseGameTask
from ap_engine.data.page import PageNotFoundError
from ap_engine.home.harvest import claim_home
from ap_engine.home.orders.board import OrderBoard
from ap_engine.home.reading import HomeReadError
from ap_engine.home.scheduler import TerminalRunner
from ap_engine.home.terminal import terminal_store
from ap_engine.icons import Icons
from ap_engine.interaction.mouse import InputFocusError
from ap_engine.tasks.account_session import check_terminal_account
from ap_engine.tasks.queue_members import ReviewRequired

# GardenPilot 测试页：只读扫描订单板，不提交订单、不刷新、不写账本与动作记录。
TEST_MODE_KEY = "测试模式（不提交订单）"


class HomeOrderTask(BaseGameTask):
    uses_home = True
    submits_home_orders = True
    scroll_cursor_delay = 0.06
    once_sleep_time = 0.45
    sub_task_config_name = "HomeOrderTask"
    sub_task_default_config = {"提交普通订单": False, "使用元素石炉转换": False, "自动开始制作并提交": True}
    queue_config_overrides = {"自动开始制作并提交": False}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "一键家园订单"
        self.description = "提交可交付的家园订单，缺少的物品加入家园终端。"
        self.icon = Icons.Task
        self.default_config.update(self.sub_task_default_config)
        self.config_description.update(
            {"自动开始制作并提交": self.tr("安排缺少物品的制作，下次收取后交单。超级队列调用时由随队制作接管。")}
        )

    def run(self):
        ctx = vars(self).get("queue_context")
        store = ctx.host.home_store if ctx else terminal_store
        ledger = store.read()
        check_terminal_account(self, ledger)
        if ledger.uncertain and not ledger.running:
            raise ReviewRequired(self.tr("上次开工结果不明，请核对生产槽后更新背包库存。"))
        config = self.config if self.config is not None else self.default_config
        if getattr(self, "_garden_preview_only", False) is True or config.get(TEST_MODE_KEY) is True:
            return _preview_orders(self, ledger)
        if not ctx:
            from ap_engine.home.advanced.orders import use_account_plan, run_orders

            if use_account_plan(self, ledger):
                return run_orders(self, config)
            self.log_info("检测到旧终端未结算任务或补货规则，继续使用原账本。")
        if _process_orders(self, store, ledger) is False:
            raise ReviewRequired(self.tr("家园订单交付尚未核验，请检查生产槽与订单板。"))
        return True


def _process_orders(task, store, ledger):
    config = task.config if task.config is not None else task.default_config
    auto = config.get("自动开始制作并提交", True) is True
    counter = task.tr("已提交订单")
    task.info_set(counter, 0)
    runner = TerminalRunner(task, store)
    board = OrderBoard(task)

    if ledger.running:
        current = runner.refresh(replenish=False)
        if current.uncertain:
            raise ReviewRequired(task.tr("上次开工结果不明，请核对生产槽后更新背包库存。"))
    else:
        claim_home(task)

    kiln = config.get("使用元素石炉转换", False)
    submitted = refreshed = 0
    while True:
        scan = board.scan(
            ordinary=config.get("提交普通订单", False),
            on_submit=lambda n: task.info_set(counter, submitted + n),
        )
        submitted += scan.submitted
        state = store.read()
        if state.running:
            task.log_info("上批仍在制作，保留生产槽和未交订单，下次收取")
            return True
        accepted = 0
        if scan.orders or state.pending or any(r.enabled for r in state.rules.values()):
            accepted = runner.fulfil_orders(
                scan.orders, kiln=kiln, followup=bool(vars(task).get("queue_production")),
            )
            state = store.read()
        elif state.updated:
            with store.edit() as current:
                current.stale = True
                current.order({}, kiln=False)
        # 没有制作需求也可能剩下缺原料的普通订单。
        if not scan.remaining or refreshed >= 6:
            break
        changed = board.refresh_infeasible(
            state.stock, kiln=kiln, skip=state.delivery_orders, max_count=6-refreshed,
        )
        if not changed:
            break
        refreshed += changed
        task.info_set(task.tr("已刷新订单"), refreshed)

    if auto and accepted:
        # 只派发当前能开工的一批，保留生产回执。后续收取、复核、交单留到下次。
        visit = runner.advance(should_yield=lambda: True)
        if visit.blocked:
            raise ReviewRequired(task.tr("未能安排制作，订单请求已保留。"))
        task.log_info(f"已安排 {accepted} 张订单的制作计划，下次收取后交单")
    task.log_info(f"家园订单已提交 {submitted} 单，刷新 {refreshed} 单")
    return True


def _preview_orders(task, ledger):
    """测试页：只读扫描订单板并汇报卡片状态，不提交、不刷新、不安排制作。"""
    board = OrderBoard(task)
    total, rows = board.preview()
    ready = sum(1 for row in rows if row["ready"] or row["button"] == "提交订单")
    counts = {}
    for row in rows:
        name = row["button"] or "未读清"
        counts[name] = counts.get(name, 0) + 1
    detail = "、".join(f"{name} {count}" for name, count in counts.items()) or "无卡片"
    summary = (
        f"订单 {total} 张 · 可提交 {ready} 张 · {detail} · "
        f"生产槽{'制作中' if ledger.running else '空闲'} · "
        "只读扫描，未提交、未刷新（不消耗材料）"
    )
    task._garden_preview_receipt = "ap_home_order"
    task.info_set("订单测试", "测试模式：" + summary)
    task.log_info("家园订单测试：" + summary)
    return True


def submit_reserved_orders(task, board, store, *, submitted=None):
    """Disarm before clicking and release only reservations confirmed by the board counter."""
    with store.edit() as state:
        if not state.ready_to_deliver:
            raise ReviewRequired(task.tr("运行记录已变化，请重新核对。"))
        expected = state.deliver_after
        kiln = state.delivery_kiln
        state.deliver_after = 0
        state.delivery_kiln = None
        state.stale = True

    ctx = vars(task).get("queue_context")
    if ctx:
        ctx.pending_review = task.tr("订单未全部确认交付，请核对看板和终端预留。")

    def acknowledge(order):
        with store.edit() as current:
            current.confirm_delivery(order)
        if ctx and not current.delivery:
            ctx.pending_review = ""
        if submitted is not None:
            task.info_set(task.tr("已提交订单"), submitted + expected - len(current.delivery_orders))

    try:
        scan = board.scan(planned=state.delivery_orders, on_delivery=acknowledge)
    except (
        InputFocusError,
        CaptureBusyException,
        CaptureException,
        PageNotFoundError,
        WaitFailedException,
        HomeReadError,
        TimeoutError,
    ) as exc:
        # 开看板、识别首行时中断，且从未尝试交单。只恢复完全相同的预留，下次先重新查包。
        if ctx and board.submission_started is False:
            with store.edit() as current:
                if current != state:
                    raise ReviewRequired(task.tr("运行记录已变化，请重新核对。")) from exc
                current.deliver_after = expected
                current.delivery_kiln = kiln
            ctx.pending_review = ""
            ctx.replay_checkpoint = ctx.checkpoint
        raise
    if scan.submitted != expected or store.read().delivery:
        raise ReviewRequired(task.tr("订单未全部确认交付，请核对看板和终端预留。"))
