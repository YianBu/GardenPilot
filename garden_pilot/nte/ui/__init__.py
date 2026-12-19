"""异环（NTE）· 页面与界面组件。"""

from __future__ import annotations

from .catalog import NTE_DAILY_ORDER, NTE_DAILY_STEPS, NTE_EXTRA_TASKS
from .daily import NteDailyPage
from .gift import (
    GiftEditorWidget,
    GiftNameWorker,
    GiftPriorityCard,
    GiftSlotDialog,
    NteGiftPanel,
)
from .page import NtePage
from .weekly import NteWeeklyPage

__all__ = [
    "GiftEditorWidget",
    "GiftNameWorker",
    "GiftPriorityCard",
    "GiftSlotDialog",
    "NTE_DAILY_ORDER",
    "NTE_DAILY_STEPS",
    "NTE_EXTRA_TASKS",
    "NteDailyPage",
    "NteGiftPanel",
    "NtePage",
    "NteWeeklyPage",
]
