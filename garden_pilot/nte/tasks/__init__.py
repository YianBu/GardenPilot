"""Task implementations for the NTE module."""

from .daily import NteDailyTask
from .fishing import NteFishingTask
from .cinema import NteCinemaTask
from .coffee import NteCoffeeTask
from .gift import NteGiftTask
from .routine import NteRoutineTask
from .store import NteStoreTask
from .volleyball import NteVolleyballTask
from .anomaly import NteAnomalyDomainTask, NteHunterTask, NtePilgrimageTask

__all__ = [
    "NteDailyTask",
    "NteFishingTask",
    "NteCinemaTask",
    "NteCoffeeTask",
    "NteGiftTask",
    "NteRoutineTask",
    "NteStoreTask",
    "NteVolleyballTask",
    "NteAnomalyDomainTask",
    "NteHunterTask",
    "NtePilgrimageTask",
]
