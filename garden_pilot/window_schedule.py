"""主窗口的计划页面、卡片和计划编辑"""

from __future__ import annotations

from datetime import datetime
from functools import wraps

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from garden_pilot.modules import REGISTRY
from garden_pilot.orchestration.plan import select_plan
from garden_pilot.orchestration.schedule import StartResult
from garden_pilot.paths import LOG_DIR
from garden_pilot.plans import (
    PLANS_PATH,
    Plan,
    OneOffPlan,
    delete_one_off_plan,
    delete_plan,
    load_one_off_plans,
    load_plans,
    new_one_off_id,
    new_plan_id,
    normalize_plan_keys,
    plan_from_windows_task,
    save_plans,
    runs_last,
    unique_plan_name,
    upsert_one_off_plan,
    upsert_plan,
)
from garden_pilot.run_reports import (
    DAILY_TASK_KEYS,
    build_daily_report,
    entry_display_label,
    entry_seconds,
    format_seconds,
    issue_summary,
    latest_plan_result,
    load_history,
    logical_day,
    open_report,
)
from garden_pilot.scheduler import SchedulerError
from garden_pilot.tasks import SCHEDULE_MODULES, get_spec, schedule_plan_name
from garden_pilot.ui_art import set_symbol
from garden_pilot.ui_common import HarvestCard
from garden_pilot.ui_progress import ProgressPanel
from garden_pilot.ui_schedule import OneOffDialog, ScheduleCard, ScheduleDialog
from garden_pilot.ui_theme import game_signal


def _plan_edit(action):
    """读改写失败时恢复磁盘视图，避免留下看似已保存的卡片。"""
    @wraps(action)
    def apply(self, *args, **kwargs):
        try:
            return action(self, *args, **kwargs)
        except (OSError, ValueError) as exc:
            self.append_log(f"修改计划失败：{exc}")
            self.refresh_schedules()
            QMessageBox.warning(self, "修改计划失败", str(exc))
    return apply


class ScheduleWindowMixin:
    def _build_schedule_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self.harvest_card = HarvestCard()
        self.harvest_card.game_clicked.connect(self._show_game_page)
        layout.addWidget(self.harvest_card)

        self.schedule_hint = QLabel()
        self.schedule_hint.setObjectName("hint")
        self.schedule_hint.setWordWrap(True)
        self.schedule_hint.hide()
        layout.addWidget(self.schedule_hint)

        columns = QHBoxLayout()
        columns.setSpacing(22)
        layout.addLayout(columns, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        for column, stretch in ((left, 2), (right, 1)):
            column.setSpacing(12)
            columns.addLayout(column, stretch)

        def heading(column, text):
            row = QHBoxLayout()
            title = QLabel(text)
            title.setFixedHeight(36)
            title.setObjectName("scheduleSection")
            row.addWidget(title)
            column.addLayout(row)
            return row

        bar = heading(left, "每日计划")
        self.plan_count = QLabel()
        self.plan_count.setObjectName("paperHint")
        bar.addWidget(self.plan_count)
        bar.addStretch()
        self.stop_all_button = QPushButton("全部停止")
        self.stop_all_button.setObjectName("planStop")
        self.stop_all_button.setToolTip("停止所有正在运行的任务和计划队列")
        self.stop_all_button.setEnabled(False)
        self.stop_all_button.hide()
        self.stop_all_button.clicked.connect(self.stop_all)
        bar.addWidget(self.stop_all_button)
        self.refresh_button = QPushButton("刷新计划")
        set_symbol(self.refresh_button, "refresh")
        self.refresh_button.setObjectName("paperLink")
        self.refresh_button.clicked.connect(self.refresh_schedules)
        bar.addWidget(self.refresh_button)
        self.plan_edit_button = QPushButton("编辑计划")
        self.plan_edit_button.setObjectName("paperLink")
        self.plan_edit_button.setAutoDefault(False)
        self.plan_edit_button.clicked.connect(self._edit_current_plan)
        self.plan_edit_button.hide()
        bar.addWidget(self.plan_edit_button)
        self.plan_more_button = QPushButton("•••")
        self.plan_more_button.setObjectName("planMore")
        self.plan_more_button.setAccessibleName("更多计划操作")
        self.plan_more_button.setToolTip("新建、刷新、编辑、增删任务、启停与删除计划")
        self.plan_more_button.hide()
        bar.addWidget(self.plan_more_button)
        self._plan_menu = None

        panel = QFrame()
        panel.setObjectName("paperPanel")
        box = QVBoxLayout(panel)
        box.setContentsMargins(8, 5, 8, 5)
        self.schedule_scroll = QScrollArea()
        self.schedule_scroll.setWidgetResizable(True)
        self.schedule_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.schedule_cards_host = QWidget()
        self.schedule_cards_layout = QVBoxLayout(self.schedule_cards_host)
        self.schedule_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.schedule_cards_layout.setSpacing(0)
        self.schedule_scroll.setWidget(self.schedule_cards_host)
        self._schedule_cards: list[ScheduleCard] = []
        self._selected_schedule_id = ""
        box.addWidget(self.schedule_scroll)
        left.addWidget(panel, 1)

        self.one_off_panel = once = QFrame()
        once.setObjectName("paperPanel")
        once.setFixedHeight(56)
        box = QVBoxLayout(once)
        box.setContentsMargins(20, 8, 20, 8)
        box.setSpacing(6)
        row = QHBoxLayout()
        calendar = QLabel()
        set_symbol(calendar, "calendar", 18)
        row.addWidget(calendar)
        title = QLabel("一次性计划")
        title.setObjectName("planTitle")
        row.addWidget(title)
        self.one_off_hint = QLabel("暂无安排")
        self.one_off_hint.setObjectName("paperHint")
        self.one_off_hint.setToolTip("添加后，当天的常规计划将跳过对应游戏。")
        row.addWidget(self.one_off_hint)
        row.addStretch()
        self.new_one_off_button = QPushButton("新建")
        set_symbol(self.new_one_off_button, "plus")
        self.new_one_off_button.setObjectName("paperLink")
        self.new_one_off_button.clicked.connect(lambda: self.create_one_off())
        row.addWidget(self.new_one_off_button)
        box.addLayout(row)
        self.one_off_scroll = QScrollArea()
        self.one_off_scroll.setWidgetResizable(True)
        self.one_off_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.one_off_host = QWidget()
        self.one_off_rows_layout = QVBoxLayout(self.one_off_host)
        self.one_off_rows_layout.setContentsMargins(0, 0, 6, 0)
        self.one_off_rows_layout.setSpacing(5)
        self.one_off_scroll.setWidget(self.one_off_host)
        self.one_off_scroll.hide()
        box.addWidget(self.one_off_scroll, 1)
        left.addWidget(once)

        bar = heading(right, "运行进度")
        bar.addStretch()
        self.progress_panel = ProgressPanel()
        self.progress_panel.reports.clicked.connect(lambda: self.show_page(self._page_index["reports"]))
        self.progress_panel.retry.clicked.connect(self._retry_failed_daily)
        self.schedule_status = self.progress_panel.status
        self.schedule_log = self.progress_panel.log
        self.progress_panel.clear_button.clicked.connect(self._clear_schedule_log)
        self.log_toggle = QPushButton("查看日志  →")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setObjectName("paperLink")
        self.log_toggle.toggled.connect(self.progress_panel.show_log)
        self.log_toggle.toggled.connect(
            lambda checked: self.log_toggle.setText("返回进度" if checked else "查看日志  →")
        )
        bar.addWidget(self.log_toggle)
        right.addWidget(self.progress_panel, 1)
        try:
            history = LOG_DIR / "schedule_progress.log"
            if history.is_file():
                lines = history.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines:
                    self.schedule_log.setPlainText("\n".join(lines[-60:]))
                    scrollbar = self.schedule_log.verticalScrollBar()
                    scrollbar.setValue(scrollbar.maximum())
        except Exception:
            pass
        return page

    # ------------------------------------------------------------- schedules
    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _load_plans_or_migrate(self) -> list[Plan]:
        if not PLANS_PATH.exists():
            try:
                rows = self.scheduler.list()
            except SchedulerError:
                rows = None
            if rows is not None:
                migrated = [
                    plan_from_windows_task(row) for row in rows if row.task_keys
                ]
                save_plans(migrated)
        plans = load_plans(strict=True)
        changed = False
        for plan in plans:
            if not plan.windows_trigger and not plan.windows_task_name:
                continue
            plan.windows_trigger = False
            plan.windows_time = ""
            plan.windows_task_name = ""
            changed = True
        if changed:
            save_plans(plans)
        return plans

    def refresh_schedules(self) -> None:
        error_text = ""
        try:
            plans = self._load_plans_or_migrate()
        except Exception as exc:  # noqa: BLE001 - surfaced in the hint
            plans = []
            error_text = str(exc)
        self.plans = plans
        self.schedule_rows = plans
        try:
            one_offs = load_one_off_plans(strict=True)
        except Exception as exc:
            one_offs = []
            error_text = "\n".join(filter(None, (error_text, str(exc))))
        self.one_off_plans = one_offs
        self._rebuild_schedule_cards(plans)
        self._rebuild_one_off_list(one_offs)
        self._refresh_harvest()
        if error_text:
            self.schedule_hint.setText(error_text)
            self.schedule_hint.show()
        else:
            self.schedule_hint.clear()
            self.schedule_hint.hide()
        self._refresh_run_indicators()

    @staticmethod
    def _sorted_plans(plans: list[Plan]) -> list[Plan]:
        return sorted(plans, key=lambda plan: (plan.time_text, plan.name))

    def _clear_plan_menu(self) -> None:
        old = self.plan_more_button.menu()
        if old is not None:
            self.plan_more_button.setMenu(None)
            old.deleteLater()
        self._plan_menu = None

    def _on_schedule_page(self) -> bool:
        pages = getattr(self, "pages", None)
        if pages is None:
            return True
        index = getattr(self, "_page_index", {}).get("schedule")
        return index is not None and pages.currentIndex() == index

    def _sync_plan_controls(self, plan_total: int) -> None:
        single = plan_total == 1
        self.plan_count.setVisible(not single)
        self.refresh_button.setVisible(not single)
        self.plan_edit_button.setVisible(single)
        self.plan_more_button.setVisible(single)
        new_button = getattr(self, "new_plan_button", None)
        if new_button is not None:
            new_button.setVisible(self._on_schedule_page() and not single)

    def _edit_current_plan(self) -> None:
        if len(self._schedule_cards) == 1:
            self.edit_schedule(self._schedule_cards[0].row)
        else:
            self.edit_schedule(self.selected_schedule())

    def _rebuild_schedule_cards(self, plans: list[Plan]) -> None:
        self._clear_layout(self.schedule_cards_layout)
        self._schedule_cards = []
        self._clear_plan_menu()
        self.plan_count.setText(f"共 {len(plans)} 项")
        selected = getattr(self, "_selected_schedule_id", "")
        single = len(plans) == 1
        if not plans:
            self.schedule_cards_layout.addStretch(1)
            title = QLabel("还没有每日计划")
            title.setObjectName("sectionTitle")
            hint = QLabel("新建计划后，所选游戏会在指定时间按顺序运行。")
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            for label in (title, hint):
                label.setAlignment(Qt.AlignCenter)
                self.schedule_cards_layout.addWidget(label)
                self.schedule_cards_layout.addSpacing(10)
            create = QPushButton("新建每日计划")
            create.setObjectName("ghost")
            create.clicked.connect(self.create_schedule)
            self.schedule_cards_layout.addWidget(create, 0, Qt.AlignHCenter)
        else:
            ordered = self._sorted_plans(plans)
            for index, plan in enumerate(ordered):
                if index:
                    rule = QFrame()
                    rule.setObjectName("paperRule")
                    rule.setFixedHeight(1)
                    self.schedule_cards_layout.addWidget(rule)
                running = bool(
                    self._background_run_active
                    and getattr(self, "_background_marker", "") == plan.id
                )
                keys = list(select_plan(plan, datetime.now().date().isoformat(), self.one_off_plans).keys)
                done_today = self._plan_done_today(plan.id) or bool(keys and self._plan_done_today(keys))
                card = ScheduleCard(
                    plan,
                    latest_plan_result(
                        keys,
                        reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5)),
                    ),
                    running=running,
                    done_today=done_today,
                    large=single,
                )
                card.run_requested.connect(self.run_schedule)
                card.edit_requested.connect(self.edit_schedule)
                card.toggle_requested.connect(self.toggle_schedule)
                card.delete_requested.connect(self.delete_schedule)
                card.report_requested.connect(self._open_schedule_report)
                card.module_add_requested.connect(self._add_schedule_module)
                card.module_remove_requested.connect(self._remove_schedule_module)
                card.module_reorder_requested.connect(
                    self._reorder_schedule_modules
                )
                card.module_toggle_requested.connect(
                    self._toggle_schedule_module
                )
                card.selected.connect(self._select_schedule_card)
                card.set_selected(plan.id == selected)
                self.schedule_cards_layout.addWidget(card, 1)
                self._schedule_cards.append(card)
        if single and self._schedule_cards:
            card = self._schedule_cards[0]
            menu = card.create_menu(self.plan_more_button)
            menu.addSeparator()
            menu.addAction("新建计划", self.create_schedule)
            menu.addAction("刷新计划", self.refresh_schedules)
            self.plan_more_button.setMenu(menu)
            self._plan_menu = menu
        self._sync_plan_controls(len(plans))
        if len(plans) != 1:
            self.schedule_cards_layout.addStretch(1)

    def _rebuild_one_off_list(self, one_offs: list[OneOffPlan]) -> None:
        self._clear_layout(self.one_off_rows_layout)
        self._one_off_rows = []
        if not one_offs:
            self.one_off_panel.setFixedHeight(56)
            self.one_off_hint.setText("暂无安排")
            self.one_off_hint.setVisible(True)
            self.one_off_scroll.setVisible(False)
            return
        self.one_off_panel.setFixedHeight(142 if len(one_offs) > 1 else 112)
        self.one_off_hint.setVisible(False)
        self.one_off_scroll.setVisible(True)
        today_text = datetime.now().date().isoformat()
        for item in one_offs:
            row = QFrame()
            row.setObjectName("oneOffRow")
            row.setToolTip(
                f"{schedule_plan_name([item.module_key]) or item.game_label}"
                f" · {item.date_text} {item.time_text}"
                + (" · 等待上一项完成后执行" if item.wait_previous else "")
            )
            line = QHBoxLayout(row)
            line.setContentsMargins(12, 5, 9, 5)
            line.setSpacing(7)
            dot = QLabel("●")
            dot.setObjectName("oneOffDot")
            dot.setStyleSheet(f"color: {game_signal(item.game)};")
            line.addWidget(dot)
            game_label = QLabel(item.game_label)
            game_label.setObjectName("oneOffGame")
            line.addWidget(game_label)
            date = "今天" if item.date_text == today_text else f"{item.date_text[5:]} {item.weekday_text}".strip()
            date_label = QLabel(date)
            date_label.setObjectName("oneOffDate")
            time_label = QLabel(item.time_text)
            time_label.setObjectName("oneOffTime")
            line.addWidget(time_label)
            line.addWidget(date_label)
            if item.wait_previous:
                wait = QLabel("等待上一项")
                wait.setObjectName("hint")
                wait.setToolTip("到点时有任务在运行会等它完成后执行")
                line.addWidget(wait)
            if item.date_text < today_text:
                expired = QLabel("已过期")
                expired.setObjectName("hint")
                line.addWidget(expired)
            line.addStretch(1)
            edit = QPushButton("编辑")
            edit.setObjectName("ghost")
            edit.setFixedHeight(24)
            edit.setStyleSheet("QPushButton { padding: 1px 9px; font-size: 12px; }")
            edit.clicked.connect(
                lambda _checked=False, target=item: self.edit_one_off(target)
            )
            line.addWidget(edit)
            remove = QPushButton("删除")
            remove.setObjectName("danger")
            remove.setFixedHeight(24)
            remove.setStyleSheet("QPushButton { padding: 1px 9px; font-size: 12px; }")
            remove.clicked.connect(
                lambda _checked=False, target=item: self.delete_one_off(target)
            )
            line.addWidget(remove)
            self.one_off_rows_layout.addWidget(row)
            self._one_off_rows.append(row)
        self.one_off_rows_layout.addStretch(1)

    @_plan_edit
    def create_one_off(self) -> None:
        existing = load_one_off_plans(strict=True)
        dialog = OneOffDialog(self, existing=existing)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            item = OneOffPlan(
                id=new_one_off_id(),
                game=values["game"],
                date_text=values["date"],
                time_text=values["time"],
                wait_previous=bool(values.get("wait_previous", False)),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "一次性计划", str(exc))
            return
        upsert_one_off_plan(item)
        self.append_log(f"已创建一次性计划「{item.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def edit_one_off(self, item: OneOffPlan) -> None:
        existing = load_one_off_plans(strict=True)
        dialog = OneOffDialog(self, one_off=item, existing=existing)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        try:
            updated = OneOffPlan(
                id=item.id,
                game=values["game"],
                date_text=values["date"],
                time_text=values["time"],
                wait_previous=bool(values.get("wait_previous", False)),
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "一次性计划", str(exc))
            return
        upsert_one_off_plan(updated)
        self.append_log(f"已更新一次性计划「{updated.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def delete_one_off(self, item: OneOffPlan) -> None:
        confirm = QMessageBox.question(
            self,
            "删除一次性计划",
            f"确定删除「{item.name}」？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm != QMessageBox.Yes:
            return
        delete_one_off_plan(item.id)
        self.append_log(f"已删除一次性计划「{item.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _harvest_game_order(self) -> list[str]:
        """计划卡片（按下方显示顺序）里的游戏执行顺序，供今日收获印章排列。"""
        order: list[str] = []
        for plan in self._sorted_plans(getattr(self, "plans", ())):
            for key in plan.task_keys:
                try:
                    game = get_spec(key).game
                except KeyError:
                    continue
                if game not in order:
                    order.append(game)
        return order

    def _refresh_harvest(self) -> None:
        """按逻辑日汇总今日每日任务的完成状态与其他已完成任务。"""
        card = getattr(self, "harvest_card", None)
        library = getattr(self, "library_page", None)
        if card is None and library is None:
            return
        reset_hour = int(getattr(self.app_settings, "daily_reset_hour", 5))
        today = logical_day(reset_hour)
        today_entries: list[dict] = []
        history = load_history()
        for entry in history:
            try:
                started = datetime.fromisoformat(str(entry.get("started_at") or ""))
            except (TypeError, ValueError):
                continue
            if logical_day(reset_hour, started) == today:
                today_entries.append(entry)

        def stamp_time(entry: dict, suffix: str) -> str:
            ended = str(entry.get("ended_at") or entry.get("started_at") or "")
            clock = ended[11:16] if len(ended) >= 16 else ""
            return f"{clock} {suffix}".strip()

        states: dict[str, tuple[str, str]] = {}
        daily_keys = [entry for _game, entry in REGISTRY.daily_entries()]
        for task_key in daily_keys:
            matches = [
                entry
                for entry in today_entries
                if task_key in (entry.get("task_keys") or [])
            ]
            success = next(
                (
                    entry
                    for entry in reversed(matches)
                    if str(entry.get("outcome") or "") == "success"
                ),
                None,
            )
            if success is not None:
                states[task_key] = ("done", stamp_time(success, "完成"))
                continue
            if not matches:
                states[task_key] = ("pending", "")
                continue
            entry = matches[-1]
            outcome = str(entry.get("outcome") or "")
            if outcome == "failed":
                states[task_key] = ("failed", stamp_time(entry, "运行失败"))
            elif outcome == "stopped":
                states[task_key] = ("stopped", stamp_time(entry, "已停止"))
            else:
                states[task_key] = ("running", stamp_time(entry, "运行中"))

        # 历史记录整轮失败或停止，但当日执行流程的全部步骤都已完成时
        # （例如失败项后来单独重跑成功），同样记为已领。
        pages = getattr(self, "game_pages", None) or {}
        for game_key, task_key in REGISTRY.daily_entries():
            if states.get(task_key, ("pending", ""))[0] == "done":
                continue
            page = pages.get(game_key)
            daily = getattr(page, "daily", None) or page
            progress = getattr(daily, "daily_flow_progress", None)
            if not callable(progress):
                continue
            try:
                finished, total, clock = progress()
            except Exception:  # noqa: BLE001 - 读取失败时退回运行记录
                continue
            if total and finished == total:
                states[task_key] = ("done", f"{clock} 完成".strip())

        self._harvest_running = self._running_daily_keys()
        for task_key in self._harvest_running:
            if states[task_key][0] != "done":
                states[task_key] = ("running", "每日任务正在执行。")
        done_count = sum(1 for state, _detail in states.values() if state == "done")
        summary = (
            f"今日已领 {done_count} / {len(daily_keys)} 项每日任务。"
            if done_count
            else "今日尚未盖章。"
        )
        if hasattr(self, "progress_panel"):
            self._progress_day = today
            self._update_daily_history(history, today_entries, states, done_count)
        if card is not None:
            card.set_order(self._harvest_game_order())
            card.set_harvest(states, summary)
        for schedule_card in getattr(self, "_schedule_cards", ()):
            if getattr(schedule_card, "large", False):
                schedule_card.set_module_states(
                    states, getattr(self, "_harvest_running", ())
                )
        if library is not None:
            library.set_states(states)
            if self.pages.currentWidget() is library:
                self.page_meta.setText(f"{len(library.cards)} 款游戏 · 今日已领 {done_count} 款")

    def _update_daily_history(self, history, today_entries, states, done_count):
        daily = [entry for entry in today_entries if DAILY_TASK_KEYS.intersection(entry.get("task_keys") or [])]
        seconds = sum(entry_seconds(entry) for entry in daily)
        count = f"今日完成   {done_count} / {len(states)} 款"
        duration = f"累计任务用时   {format_seconds(seconds)}" if daily else "今天还没有运行记录"
        enabled = {key for plan in getattr(self, "plans", ()) for key in plan.active_task_keys}
        failed = {key for key, (state, _) in states.items() if state == "failed"}
        retry_key = game = ""
        entry = next((item for item in reversed(daily)
                      if item.get("outcome") == "failed" and failed.intersection(item.get("task_keys") or [])), None)
        if entry:
            keys = failed.intersection(entry.get("task_keys") or [])
            if len(keys) == 1 and keys <= enabled:
                retry_key = next(iter(keys))
                game = next(REGISTRY.get(g).profile.name for g, key in REGISTRY.daily_entries() if key == retry_key)
            last = f"{game or entry_display_label(entry)}运行失败"
            note = issue_summary(entry)
        else:
            previous = next((item for item in reversed(history)
                             if DAILY_TASK_KEYS.intersection(item.get("task_keys") or [])), None)
            last = "最近一次运行"
            note = "首次运行后，这里会显示结果和用时。"
            if previous:
                stamp = str(previous.get("ended_at") or previous.get("started_at") or "")[5:16].replace("T", " ")
                outcome = {"success": "成功", "failed": "失败", "stopped": "已停止"}.get(previous.get("outcome"), "已运行")
                last = f"{entry_display_label(previous)} · {outcome}"
                note = f"{stamp}   ·   用时 {format_seconds(entry_seconds(previous))}"
        self.progress_panel.set_history(count, duration, last, note, bool(entry), retry_key, game)

    def _retry_failed_daily(self):
        """Recheck the current day before starting just the displayed failed game."""
        key = self.progress_panel.retry_key
        if not key or self._any_run_active():
            return
        self._refresh_harvest()
        if key != self.progress_panel.retry_key:
            return
        selected = self._apply_one_off_skips([key])
        if selected is None:
            self.refresh_schedules()
            return
        if not selected:
            QMessageBox.information(self, "计划", "该游戏今天由一次性计划接管。")
            return
        started = self._start_background_plan([key], self.progress_panel.retry.text(), retry_daily=True)
        if started is StartResult.EMPTY:
            QMessageBox.information(self, "计划", "今日执行流程已全部完成，无需重跑。")
        elif started is StartResult.FAILED:
            QMessageBox.information(self, "计划", "重试启动失败，请查看运行日志。")
        elif not started:
            QMessageBox.information(self, "计划", "暂时无法重试，请检查是否有其他任务正在运行。")

    def _select_schedule_card(self, plan: Plan) -> None:
        self._selected_schedule_id = plan.id
        for card in self._schedule_cards:
            card.set_selected(card.row.id == plan.id)

    @staticmethod
    def _auto_plan_title(keys, time_text: str) -> str:
        label = schedule_plan_name(keys) or "未选择模块"
        return f"{label} {str(time_text).replace(':', '')}"

    @_plan_edit
    def _add_schedule_module(self, plan: Plan, key: str) -> None:
        allowed = {item[0] for item in SCHEDULE_MODULES}
        if key not in allowed or key in plan.task_keys:
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        plan.task_keys = normalize_plan_keys([*plan.task_keys, key])
        if key in plan.disabled_task_keys:
            plan.disabled_task_keys.remove(key)
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans(strict=True) if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」添加任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def _remove_schedule_module(self, plan: Plan, key: str) -> None:
        if key not in plan.task_keys:
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        plan.task_keys.remove(key)
        plan.task_keys = normalize_plan_keys(plan.task_keys)
        if key in plan.disabled_task_keys:
            plan.disabled_task_keys.remove(key)
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans(strict=True) if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self.append_log(
            f"计划「{plan.name}」移除任务：{schedule_plan_name([key]) or key}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def _toggle_schedule_module(self, plan: Plan, key: str) -> None:
        if key not in plan.task_keys:
            return
        disabled = set(plan.disabled_task_keys or [])
        if key in disabled:
            disabled.discard(key)
            state = "启用"
        else:
            disabled.add(key)
            state = "停用"
        plan.disabled_task_keys = [
            item for item in plan.task_keys if item in disabled
        ]
        upsert_plan(plan)
        self._selected_schedule_id = plan.id
        self.append_log(
            f"已{state}计划「{plan.name}」任务："
            f"{schedule_plan_name([key]) or key}"
        )
        if not plan.active_task_keys:
            self.append_log(f"计划「{plan.name}」没有启用的任务，调度时会跳过。")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def _reorder_schedule_modules(
        self, plan: Plan, dragged_key: str, target_key: str, before: bool
    ) -> None:
        if dragged_key == target_key:
            return
        if dragged_key not in plan.task_keys or target_key not in plan.task_keys:
            return
        if runs_last(dragged_key) and not runs_last(target_key):
            self.append_log("该游戏固定在计划末尾。")
            return
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        keys = list(plan.task_keys)
        keys.remove(dragged_key)
        index = keys.index(target_key)
        if not before:
            index += 1
        if not before and runs_last(target_key) and not runs_last(dragged_key):
            index -= 1
        keys.insert(index, dragged_key)
        requested = list(keys)
        keys = normalize_plan_keys(keys)
        if keys == plan.task_keys:
            if requested != keys:
                self.append_log("同一游戏的卡片必须连在一起，已保持原有分组。")
            return
        plan.task_keys = keys
        if plan.name == old_auto:
            plan.name = unique_plan_name(
                [item for item in load_plans(strict=True) if item.id != plan.id],
                self._auto_plan_title(plan.task_keys, plan.time_text),
            )
        upsert_plan(plan)
        self._selected_schedule_id = plan.id
        self.append_log(
            f"计划「{plan.name}」调整任务顺序：{schedule_plan_name(keys)}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def _open_schedule_report(self, plan: Plan) -> None:
        report_keys = list(select_plan(plan, datetime.now().date().isoformat(), self.one_off_plans).keys)
        if not report_keys:
            return
        if set(report_keys) & DAILY_TASK_KEYS:
            try:
                path = build_daily_report(
                    reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5))
                )
                open_report(path)
                return
            except Exception:
                pass
        entry = latest_plan_result(
            report_keys,
            reset_hour=int(getattr(self.app_settings, "daily_reset_hour", 5)),
        )
        path = str((entry or {}).get("report_path") or "")
        if not path:
            return
        try:
            open_report(path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            QMessageBox.warning(self, "GardenPilot", f"无法打开运行报告：{exc}")

    def selected_schedule(self) -> Plan | None:
        for plan in self.plans:
            if plan.id == getattr(self, "_selected_schedule_id", ""):
                return plan
        return None

    @_plan_edit
    def create_schedule(self) -> None:
        dialog = ScheduleDialog(self)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        tasks = list(values["tasks"])
        for module in REGISTRY.modules:
            entry = module.daily_entry()
            if entry and entry in tasks:
                try:
                    module.sync_page_settings(self)
                except Exception:  # noqa: BLE001 - saving page settings must not block
                    pass
        plans = load_plans(strict=True)
        values["name"] = unique_plan_name(plans, values["name"])
        plan = Plan(
            id=new_plan_id(),
            name=values["name"],
            time_text=values["time"],
            task_keys=list(values["tasks"]),
            enabled=True,
            timeout_hours=int(values["timeout_hours"]),
            exit_after=bool(values["exit_after"]),
            logoff_child_session=bool(values["logoff_child_session"]),
            wait_previous=bool(values["wait_previous"]),
        )
        upsert_plan(plan)
        self.append_log(
            f"已创建计划「{plan.name}」{plan.time_text}"
        )
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def edit_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        dialog = ScheduleDialog(self, plan=plan)
        if dialog.exec() != QDialog.Accepted:
            return
        values = dialog.values()
        plans = load_plans(strict=True)
        old_auto = self._auto_plan_title(plan.task_keys, plan.time_text)
        new_auto = self._auto_plan_title(values["tasks"], values["time"])
        if values["name"] == old_auto:
            values["name"] = new_auto
        if values["name"] != plan.name:
            values["name"] = unique_plan_name(
                [item for item in plans if item.id != plan.id], values["name"]
            )
        plan.name = values["name"]
        plan.time_text = values["time"]
        plan.task_keys = normalize_plan_keys(values["tasks"])
        plan.disabled_task_keys = [
            key for key in plan.disabled_task_keys if key in plan.task_keys
        ]
        plan.timeout_hours = int(values["timeout_hours"])
        plan.exit_after = bool(values["exit_after"])
        plan.logoff_child_session = bool(values["logoff_child_session"])
        plan.wait_previous = bool(values["wait_previous"])
        if plan.windows_task_name:
            task_name = plan.windows_task_name
            self._run_scheduler_call(
                lambda: self.scheduler.set_enabled(task_name, False),
                "Windows 计划任务更新失败",
            )
        plan.windows_trigger = False
        plan.windows_time = ""
        plan.windows_task_name = ""
        upsert_plan(plan)
        self.append_log(f"已更新计划「{plan.name}」{plan.time_text}")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def delete_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        message = f"确定删除「{plan.name}」？"
        if plan.windows_task_name:
            message += " 同时会删除对应的 Windows 计划任务。"
        confirm = QMessageBox.question(
            self, "删除计划", message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if confirm != QMessageBox.Yes:
            return
        if plan.windows_task_name:
            task_name = plan.windows_task_name
            self._run_scheduler_call(
                lambda: self.scheduler.delete(task_name),
                "Windows 计划任务删除失败",
            )
        delete_plan(plan.id)
        self.append_log(f"已删除计划「{plan.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    @_plan_edit
    def toggle_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        plan.enabled = not plan.enabled
        upsert_plan(plan)
        if plan.windows_task_name:
            task_name = plan.windows_task_name
            enabled = plan.enabled
            self._run_scheduler_call(
                lambda: self.scheduler.set_enabled(task_name, enabled),
                "Windows 触发器状态更新失败",
            )
        self.append_log(f"已{'启用' if plan.enabled else '停用'}计划「{plan.name}」")
        self.refresh_schedules()
        self._sync_schedule_bootstrap()

    def run_schedule(self, plan: Plan | None = None) -> None:
        plan = plan or self.selected_schedule()
        if plan is None:
            return
        active_keys = plan.active_task_keys
        if not active_keys:
            QMessageBox.warning(self, "计划", "这个计划没有启用的模块。")
            return
        active_keys = self._apply_one_off_skips(active_keys, plan.name)
        if active_keys is None:
            self.refresh_schedules()
            return
        if not active_keys:
            QMessageBox.information(
                self,
                "计划",
                "今天的游戏已由一次性计划接管，主计划无需立即运行。",
            )
            self.refresh_schedules()
            return
        started = self._start_background_plan(
            active_keys,
            plan.name,
            marker=plan.id,
            plan=plan,
        )
        if isinstance(started, StartResult):
            message = "当前计划无可执行项，请检查任务设置。" if started is StartResult.EMPTY else "计划启动失败，请查看运行日志。"
            QMessageBox.warning(self, "计划", message)
        elif started:
            self.append_log(
                f"立即运行计划「{plan.name}」（{schedule_plan_name(active_keys)}）"
            )
            self._refresh_run_indicators()
            QTimer.singleShot(300, self.refresh_schedules)
        else:
            QMessageBox.information(
                self, "计划", "已有任务在运行，请等当前任务结束后再运行。"
            )
