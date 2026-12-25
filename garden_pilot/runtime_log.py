"""运行期诊断日志：pythonw 没有控制台时也能把关键事件落盘。"""

from __future__ import annotations

import threading
import time

from .paths import LOG_DIR

_RUNTIME_LOG_LOCK = threading.Lock()


def append_runtime_log(message: str) -> None:
    """Append a diagnostic line that survives pythonw without a console."""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _RUNTIME_LOG_LOCK:
            with (LOG_DIR / "gardenpilot_runtime.log").open(
                "a", encoding="utf-8"
            ) as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
    except Exception:
        pass
