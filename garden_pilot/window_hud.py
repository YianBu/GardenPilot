"""主窗口与运行悬浮窗的交互"""

from __future__ import annotations

import time

from PySide6.QtCore import QRect, Slot

from garden_pilot.orchestration import hud as orch_hud
from garden_pilot.run_hud import RunHud
from garden_pilot.runtime_log import append_runtime_log as _append_runtime_log
from garden_pilot.ui_theme import ACCENT, TEXT_MUTED, set_themed_style
from garden_pilot.window import find_game_window


class HudWindowMixin:
    # ------------------------------------------------------------- run HUD
    _HUD_LINGER_SECONDS = 8.0

    def _ensure_run_hud(self) -> RunHud:
        hud = self._run_hud
        if hud is None:
            # 不传主窗口作为 parent：悬浮窗是独立顶层窗口，主窗口最小化/隐藏时
            # 仍保持置顶可见；生命周期由 self._run_hud 持有。
            hud = RunHud()
            hud.run_requested.connect(self._on_hud_run)
            hud.stop_requested.connect(self._on_hud_stop)
            hud.dismissed.connect(self._on_hud_dismissed)
            hud.session_toggled.connect(self._on_hud_session_toggled)
            self._run_hud = hud
        return hud

    def _on_hud_run(self) -> None:
        if self._any_run_active():
            return
        self._hotkey_toggle()

    def _on_hud_stop(self) -> None:
        if self._any_run_active():
            self._hotkey_stop()

    def _bind_child_session_monitor(self) -> None:
        """挂接子会话状态：页头标签与悬浮窗监控开关共用一份缓存快照。"""
        try:
            from garden_pilot import child_session

            manager = child_session.get_manager()
        except Exception:  # noqa: BLE001 - binding must never block startup
            manager = None
        self._child_session_model = manager
        self._child_session_snapshot = {}
        if manager is not None:
            try:
                self._child_session_snapshot = dict(manager.snapshot() or {})
            except Exception:  # noqa: BLE001
                self._child_session_snapshot = {}
            try:
                manager.status_changed.connect(self._on_child_session_status)
            except Exception:  # noqa: BLE001
                pass
        self._refresh_child_session_label()

    @Slot(dict)
    def _on_child_session_status(self, snapshot: dict) -> None:
        self._child_session_snapshot = dict(snapshot or {})
        self._refresh_child_session_label()
        hud = getattr(self, "_run_hud", None)
        if hud is not None and (
            self._any_run_active()
            or getattr(self, "_run_hud_was_active", False)
            or hud.isVisible()
        ):
            self._sync_run_hud(update_passthrough=False)

    def _refresh_child_session_label(self) -> None:
        label = getattr(self, "child_session_label", None)
        if label is None:
            return
        snap = getattr(self, "_child_session_snapshot", None) or {}
        session_id = snap.get("session")
        remote_run = bool(
            getattr(getattr(self, "_run_location", None), "remote", False)
        ) and self._any_run_active()
        if session_id is not None:
            text = "本次使用子会话" if remote_run else "子会话已连接"
            detail = f"Windows 子会话 #{session_id}"
            state = snap.get("state")
            if state:
                detail += f"（{state}）"
            runner = snap.get("runner") or {}
            if runner.get("pid"):
                detail += f" · 运行器 PID {runner['pid']}"
            detail += "。在悬浮窗开启「子会话监控」可查看实时画面。"
            style = f"color: {ACCENT};"
        elif bool(snap.get("connecting")) or remote_run:
            text = "正在连接子会话…"
            detail = "自动任务正在登录 Windows 子会话。"
            style = f"color: {TEXT_MUTED};"
        else:
            text = ("子会话未启用" if snap.get("enabled") is False else "子会话未连接")
            detail = "运行子会话游戏时自动连接；可在「设置 → 子会话」连接并打开画面。"
            style = f"color: {TEXT_MUTED};"
        location = getattr(self, "_run_location", None)
        if location and self._any_run_active():
            bound = "子会话" if location.remote else "主桌面"
            detail = f"本次绑定{bound}，修改运行位置后下次生效。\n" + detail
            if not location.remote:
                text = "本次使用主桌面"
        if label.text() != text:
            label.setText(text)
        if label.toolTip() != detail:
            label.setToolTip(detail)
        if getattr(self, "_child_session_label_style", "") != style:
            self._child_session_label_style = style
            set_themed_style(label, style)

    def _hud_session_row(self) -> dict | None:
        location = getattr(self, "_run_location", None)
        return orch_hud.child_session_row(
            getattr(self, "_child_session_snapshot", None),
            running=self._any_run_active(),
            remote_run=bool(location is not None and location.remote),
        )

    def _on_hud_session_toggled(self, checked: bool) -> None:
        try:
            from garden_pilot import child_session

            manager = child_session.peek_manager() or child_session.get_manager()
            if manager is not None:
                if checked:
                    manager.show_preview()
                else:
                    manager.hide_preview()
        except Exception as exc:  # noqa: BLE001 - monitor toggle must never break a run
            _append_runtime_log(f"child session monitor toggle: {exc}")
        self._sync_run_hud(update_passthrough=False)

    def _on_hud_dismissed(self) -> None:
        self._run_hud_snoozed = True

    @staticmethod
    def _hud_short(text: str, limit: int = 64) -> str:
        return orch_hud.hud_short(text, limit)

    @staticmethod
    def _hud_worker_keys(keys) -> list[str]:
        return orch_hud.worker_keys(keys)

    def _hud_parallel_snapshot(self, run) -> dict:
        return orch_hud.parallel_snapshot(
            run,
            background_plan_name=str(getattr(self, "_background_plan_name", "") or ""),
            release_pending=getattr(self, "_lane_release_pending", set()),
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
            session = self._hud_session_row()
            hud.present(
                running=True,
                caption="running",
                title=snapshot["title"],
                rows=snapshot["rows"],
                hint=self._hud_hint(bool(self._run_hud_passthrough), True),
                passthrough=bool(self._run_hud_passthrough),
                session=session,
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
                session=session,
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
                    session=self._hud_session_row(),
                )
                hud.reveal()
            return
        hud = self._run_hud
        if hud is None or self._run_hud_snoozed or self._run_hud_final is None:
            return
        if time.monotonic() >= self._run_hud_linger_until:
            self._run_hud_final = None
            hud.hide()
            return
        session = self._hud_session_row()
        if session != hud.session_state:
            final = self._run_hud_final
            hud.present(
                running=False,
                caption=final["caption"],
                title=final["title"],
                rows=final["rows"],
                hint=self._hud_hint(False, False),
                passthrough=False,
                session=session,
            )
