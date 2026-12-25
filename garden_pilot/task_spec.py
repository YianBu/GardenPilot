"""Shared task metadata.

This module stays free of task implementations so game modules can describe
their tasks without importing the global registry.  它放在包顶层而不是
``tasks/spec.py``：模块层在构建 ``REGISTRY`` 时就要读取 ``TaskSpec``，而
``garden_pilot.tasks`` 包的初始化又会反向导入 ``modules.registry``，放在
``tasks`` 包里会形成包级循环导入。
"""

from __future__ import annotations

from dataclasses import dataclass


# 通用分段页与任务列表使用的受控分组枚举；ModuleRegistry 校验 TaskSpec.group。
TASK_GROUPS: tuple[str, ...] = ("每日任务", "周常任务", "钓鱼", "赠礼", "其他")


@dataclass(frozen=True)
class TaskSpec:
    key: str
    name: str
    description: str
    badge: str
    group: str = "每日任务"
    requires_ocr: bool = True
    requires_foreground: bool = False
    game: str = "wuthering"
    kind: str = "task"
    # 周常声明：weekly=True 表示每周任务；weekly_day 为固定执行日
    # （0=周一 … 6=周日，None 表示本周任意一天），由 garden_pilot.weekly 统一解释。
    weekly: bool = False
    weekly_day: int | None = None
    # 任务实现：模块 build_task 解析的任务类。推荐写 "包.模块:类名" 字符串以延迟导入，
    # 也可以直接放可调用对象；engine 类任务没有任务类时为 None。
    factory: object = None
