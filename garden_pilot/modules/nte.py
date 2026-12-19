"""异环（NTE）· 模块元数据、任务规格与任务构建。"""

from __future__ import annotations

from ..games import NTE
from ..tasks.spec import TaskSpec
from .base import RunContext


NTE_TASKS: tuple[TaskSpec, ...] = (
    TaskSpec(
        key="nte_routine",
        icon="routine",
        name="每日任务（完整流程）",
        description="自动登录后按配置执行异象、领取、一咖舍、商店、影院约会与羁遇赠礼。",
        badge="日常",
        group="每日任务",
        requires_ocr=True,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_fishing",
        icon="fish",
        name="异环-钓鱼",
        description="自动前往钓鱼点并完成抛竿、控条、结算与补饵。",
        badge="钓鱼",
        group="钓鱼",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_volleyball",
        icon="ball",
        name="异环-排球之星",
        description="自动进入周常联赛并完成接发球与扣球，只运行自动周赛。",
        badge="闲趣",
        group="其他",
        requires_ocr=False,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_volleyball_energy",
        icon="flame",
        name="异环-排球清活力",
        description=(
            "进入新秀赛事「热身时间 01」反复比赛；胜利每场消耗 40 点活力，"
            "离开后读图确认活力清空。"
        ),
        badge="闲趣",
        group="其他",
        requires_ocr=True,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_daily",
        icon="award",
        name="每日领取",
        description="依次领取邮件、F1 活跃度奖励与 F2 环期任务奖励，再回到大世界。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_coffee",
        icon="cup",
        name="一咖舍",
        description="F5 进入一咖舍，只领取累计收益，不补货、不优化商品、不购买。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_store",
        icon="bag",
        name="商店购买",
        description="F4 进入常驻活动的九百九十九夜商店，买满异构单元。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_cinema",
        icon="ticket",
        name="影院约会",
        description="传送到影院、走到前台并邀请列表顶部的可选目标。",
        badge="日常",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_gift",
        icon="gift",
        name="羁遇赠礼",
        description="按赠礼档案扫描角色列表，给匹配到的角色赠送已配置的礼物。",
        badge="赠礼",
        group="赠礼",
        requires_ocr=True,
        requires_foreground=True,
        game="nte",
    ),
    TaskSpec(
        key="nte_city_delivery",
        icon="parcel",
        name="运通全城",
        description="进入都市闲趣的同城派送，先结算昨日派遣，再按订单星级自动派单。",
        badge="闲趣",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_anomaly_domain",
        icon="portal",
        name="异象界域",
        description="F1 副本选择类型与序号，传送、战斗并领取双倍/单倍奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_pilgrimage",
        icon="flag",
        name="异象巡礼",
        description="固定挑战选定的巡礼副本，按本周剩余次数重复挑战并领取奖励。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
    TaskSpec(
        key="nte_hunter",
        icon="target",
        name="异象追猎",
        description="F1 追猎页选择目标，传送后战斗并领取 BOSS 宝箱。",
        badge="体力",
        group="每日任务",
        requires_ocr=False,
        requires_foreground=False,
        game="nte",
    ),
)


class NteModule:
    key = "nte"
    profile = NTE

    def task_specs(self) -> tuple[TaskSpec, ...]:
        return NTE_TASKS

    def schedule_modules(self) -> tuple[tuple[str, str, str, str], ...]:
        return (
            ("每天", "nte_routine", "异环每日", "异环每日：自动登录后执行异象、领取、咖舍、商店等配置。"),
            ("每周", "nte_volleyball", "异环-排球之星", "异环-排球之星：自动完成接发球、扣球与周赛。"),
            (
                "每周",
                "nte_volleyball_energy",
                "异环-排球清活力",
                "异环-排球清活力：自动进入新秀赛事热身时间 01，读图清空右上角活力。",
            ),
            ("每周", "nte_fishing", "异环-钓鱼", "异环-钓鱼：自动前往钓点，完成抛竿、控条、收杆与补饵。"),
        )

    def build_task(self, key: str, ctx: RunContext):
        from ..nte.settings import load_settings
        from ..nte.tasks import (
            NteAnomalyDomainTask,
            NteCinemaTask,
            NteCityDeliveryTask,
            NteCoffeeTask,
            NteDailyTask,
            NteFishingTask,
            NteGiftTask,
            NteHunterTask,
            NtePilgrimageTask,
            NteRoutineTask,
            NteStoreTask,
            NteVolleyballEnergyTask,
            NteVolleyballTask,
        )

        task_class = {
            "nte_fishing": NteFishingTask,
            "nte_daily": NteDailyTask,
            "nte_routine": NteRoutineTask,
            "nte_coffee": NteCoffeeTask,
            "nte_store": NteStoreTask,
            "nte_cinema": NteCinemaTask,
            "nte_gift": NteGiftTask,
            "nte_city_delivery": NteCityDeliveryTask,
            "nte_volleyball": NteVolleyballTask,
            "nte_volleyball_energy": NteVolleyballEnergyTask,
            "nte_anomaly_domain": NteAnomalyDomainTask,
            "nte_pilgrimage": NtePilgrimageTask,
            "nte_hunter": NteHunterTask,
        }.get(key)
        if task_class is None:
            raise KeyError(f"unknown nte task: {key}")
        return task_class(
            ctx.capture,
            ctx.input,
            ocr=ctx.ocr,
            templates=ctx.templates,
            settings=load_settings(),
            on_log=ctx.on_log,
            on_status=ctx.on_status,
            on_frame=ctx.on_frame,
        )

    def close_session(self, on_log) -> bool:
        from ..nte.launcher import close_nte_session

        return close_nte_session(on_log)
