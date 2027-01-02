"""异环（NTE）· 每日任务顺序与附加任务目录。"""

from __future__ import annotations


NTE_DAILY_STEPS = {
    "nte_claim_daily": "claim",
    "nte_coffee": "coffee",
    "nte_store": "store",
    "nte_cinema": "cinema",
    "nte_anomaly_domain": "domain",
    "nte_pilgrimage": "pilgrimage",
    "nte_hunter": "hunter",
    "nte_gift": "gift",
    "nte_city_delivery": "city_delivery",
}

NTE_DAILY_ORDER = (
    "nte_pilgrimage",
    "nte_anomaly_domain",
    "nte_hunter",
    "nte_coffee",
    "nte_claim_daily",
    "nte_cinema",
    "nte_gift",
    "nte_store",
)


NTE_EXTRA_TASKS = (
    ("nte_volleyball", "排球之星"),
    ("nte_volleyball_energy", "排球清活力"),
    ("nte_fishing", "异环-钓鱼"),
)
