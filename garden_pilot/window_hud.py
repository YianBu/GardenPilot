"""主窗口与运行悬浮窗的交互"""

from __future__ import annotations

import time

from PySide6.QtCore import QRect

from garden_pilot.orchestration import hud as orch_hud
from garden_pilot.run_hud import RunHud
from garden_pilot.runtime_log import append_runtime_log as _append_runtime_log
from garden_pilot.window import find_game_window


class HudWindowMixin:
    # ------------------------------------------------------------- run HUD
    _HUD_LINGER_SECONDS = 8.0

    def _ensure_run_hud(self) -> RunHud:
        hud = self._run_hud
        if hud is None:
            hud = RunHud(self)
            hud.run_requested.connect(self._on_hud_run)
            hud.stop_requested.connect(self._on_hud_stop)
            hud.dismissed.connect(self._on_hud_dismissed)
            self._run_hud = hud
        return hud

    def _on_hud_run(self) -> None:
        if self._any_run_active():
            return
        self._hotkey_toggle()

    def _on_hud_stop(self) -> None:
        if self._any_run_active():
            self._hotkey_stop()

    def _on_hud_dismissed(self) -> None:
        self._run_hud_snoozed = True

    @staticmethod
    def _hud_short(text: str, limit: int = 64) -> str:
        return orch_hud.hud_short(text, limit)

    @staticmethod
    def _hud_worker_keys(keys) -> list[str]:
        return orch_hud.worker_keys(keys)

    def _hud_queued_rows(self):
        return orch_hud.queued_rows(getattr(self, "_schedule_queue", []) or [])

    def _hud_parallel_snapshot(self, run) -> dict:
        return orch_hud.parallel_snapshot(
            run,
            background_plan_name=str(getattr(self, "_background_plan_name", "") or ""),
            release_pending=getattr(self, "_lane_release_pending", set()),
            schedule_queue=getattr(self, "_schedule_queue", []) or [],
        )

    def _hud_running_snapshot(self) -> dict:
        return orch_hud.running_snapshot(self)

    def _hud_final_snapshot(self, snapshot: dict) -> dict:
        return orch_hud.final_snapshot(
            snapshot,
            last_status=str(getattr(self, "_last_schedule_status", "") or ""),
            stop_requested=bool(getattr(self, "_run_hud_stop_requested", False)),
        )

    def _hud_overlaps_game(self, hud: RunHud) -> bool:
        """True when the card sits on top of any game window of this desktop."""
        try:
            card = hud.card_global_rect()
        except Exception:  # noqa: BLE001 - be safe and stay click-through
            return True
        for key in getattr(self, "game_modules", {}):
            try:
                if self._uses_child_desktop(key):
                    continue
                window = find_game_window(key)
                if window is None or not window.valid:
                    continue
                left, top, width, height = window.window_rect()
            except Exception:  # noqa: BLE001
                continue
            if width <= 0 or height <= 0:
                continue
            if card.intersects(QRect(int(left), int(top), int(width), int(height))):
                return True
        return False

    @staticmethod
    def _hud_hint(passthrough: bool, running: bool) -> str:
        if passthrough:
            return "鼠标穿透中 · F10 停止"
        if running:
            return "F9 / F10 停止"
        return "F9 重新运行 · 按 × 隐藏"

    def _sync_run_hud(self, update_passthrough: bool = True) -> None:
        try:
            self._sync_run_hud_inner(update_passthrough)
        except Exception as exc:  # noqa: BLE001 - the HUD must never break a run
            _append_runtime_log(f"run hud: {exc}")

    def _sync_run_hud_inner(self, update_passthrough: bool) -> None:
        if self._any_run_active():
            snapshot = self._hud_running_snapshot()
            self._run_hud_last_snapshot = snapshot
            if not self._run_hud_was_active:
                self._run_hud_was_active = True
                self._run_hud_snoozed = False
                self._run_hud_stop_requested = False
                self._run_hud_final = None
                self._run_hud_linger_until = 0.0
                update_passthrough = True
            if self._run_hud_snoozed:
                return
            hud = self._ensure_run_hud()
            hud.present(
                running=True,
                caption="running",
                title=snapshot["title"],
                rows=snapshot["rows"],
                hint=self._hud_hint(bool(self._run_hud_passthrough), True),
                passthrough=bool(self._run_hud_passthrough),
            )
            hud.reveal()
            if update_passthrough:
                self._run_hud_passthrough = self._hud_overlaps_game(hud)
            passive = bool(self._run_hud_passthrough)
            hud.present(
                running=True,
                caption="running",
                title=snapshot["title"],
                rows=snapshot["rows"],
                hint=self._hud_hint(passive, True),
                passthrough=passive,
            )
            return
        if self._run_hud_was_active:
            self._run_hud_was_active = False
            snapshot = self._run_hud_last_snapshot or {"title": "任务", "rows": []}
            final = self._hud_final_snapshot(snapshot)
            self._run_hud_final = final
            self._run_hud_linger_until = time.monotonic() + self._HUD_LINGER_SECONDS
            self._run_hud_passthrough = False
            if not self._run_hud_snoozed and self._run_hud is not None:
                hud = self._run_hud
                hud.present(
                    running=False,
                    caption=final["caption"],
                    title=final["title"],
                    rows=final["rows"],
                    hint=self._hud_hint(False, False),
                    passthrough=False,
                )
                hud.reveal()
            return
        hud = self._run_hud
        if hud is None or self._run_hud_snoozed or self._run_hud_final is None:
            return
        if time.monotonic() >= self._run_hud_linger_until:
            self._run_hud_final = None
            hud.hide()
