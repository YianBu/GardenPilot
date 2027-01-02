"""流程书的离线验收场景。时钟、游戏输入和运行记录均与用户环境隔离。"""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from . import run_reports, weekly
from .errors import StopRequested
from .nte import energy
from .nte.settings import NteSettings
from .orchestration.executor import Worker
from .orchestration.plan import build_plan_groups, current_actions, pending_group, report_keys
from .results import confirm_weekly, task_result


class Clock(datetime):
    current = datetime(2026, 12, 27, 6)

    @classmethod
    def now(cls):
        return cls.current


def _submission_checks():
    from .action_log import DailyActions
    from .nte.tasks.gift import NteGiftTask

    # 模拟在点击之后、写回执之前中断。重开后先读次数，不能连续重发。
    DailyActions("nte_gifts").begin({"one": 3})
    gift = NteGiftTask(None, None, settings=NteSettings(), on_log=lambda *_: None)
    gift.next_frame = lambda: None
    gift.texts = lambda *_: []
    gift._read_remaining = lambda: 3
    clicks = []
    gift.click_ratio = lambda *a, **kw: clicks.append(a)
    profile = {"display_name": "测试角色", "target_count": 1}
    assert not gift._give("one", profile) and not clicks
    gift._read_remaining = lambda: 2
    assert gift._give("one", profile) and not clicks
    assert DailyActions("nte_gifts").pending("one") is None

    log = DailyActions("ap_seeds", "a")
    log.begin({"seed": 3})
    assert DailyActions("ap_seeds", "b").pending("seed") is None
    try:
        DailyActions("ap_seeds", "a").begin({"seed": 3})
        raise AssertionError("未确认交易不可重复提交")
    except RuntimeError as error:
        assert "待核验" in str(error)
    tomorrow = Clock.current + timedelta(days=1)
    with patch.object(Clock, "current", tomorrow):
        assert not DailyActions("ap_seeds", "a").entries
        try:
            log.begin({"other": 1})
            raise AssertionError("不可在刷新后点击旧页面")
        except RuntimeError as error:
            assert "已刷新" in str(error)

    from .ap.runtime import run_ap_task
    from .ap.settings import ApSettings
    from .sp.runtime import run_sp_task
    from .sp.settings import SpSettings

    for call, key, settings in (
        (run_ap_task, "ap_daily", ApSettings(commission_target="已失效")),
        (run_sp_task, "sp_daily", SpSettings(training_target="日常筹备")),
    ):
        info = call(key, settings, on_log=lambda *_: None)
        assert not info["ok"] and info["info"]["未执行"]


def _rollover():
    before = datetime(2026, 12, 28, 4, 44)
    guard = before + timedelta(minutes=1)
    reset = before.replace(hour=5, minute=0)
    old = weekly.week_key(before)
    assert energy.defer(old, now=before, immediate=True, balance=85)
    assert energy.ready(before)
    assert not energy.ready(guard)
    assert current_actions([energy.KEY], before.isoformat(), guard) == []
    assert current_actions(["sp_mail", "sp_coffee"], before.isoformat(), reset) == ["sp_mail"]
    assert current_actions(["sp_coffee"], reset.isoformat(), reset) == ["sp_coffee"]
    assert not energy.can_start(old, guard, scheduled=False)
    assert not energy.ready(reset - timedelta(seconds=1))
    assert not energy.ready(reset)
    assert not energy._path().exists()
    assert energy.defer(old, now=reset) is None
    assert not energy.can_start(weekly.week_key(reset), reset)
    assert not weekly.weekly_due(energy.KEY, reset)
    assert not weekly.weekly_due("nte_fishing", reset)
    # 迟到的结算按实际开局所属周归档，不能误记到新周。
    confirm_weekly(task_result(energy.KEY, "success", "地图 0/700", started=before))
    assert weekly.weekly_done(energy.KEY, before)
    assert not weekly.weekly_done(energy.KEY, reset)
    keys = ["garden", "nte_volleyball", "dna_mijin", "sp_coffee"]
    tuesday = reset + timedelta(days=1)
    assert weekly.due_weekly_tasks(keys, tuesday) == keys
    for key in keys[:3]:
        confirm_weekly(task_result(key, "success", "已核验", started=reset))
    assert weekly.due_weekly_tasks(keys, tuesday) == ["sp_coffee"]
    assert not weekly.weekly_done("garden", before)


def _retry(settings):
    when = Clock.now()
    week = weekly.week_key(when)
    for minutes, amount in ((15, 85), (30, 85), (60, 85), (60, 85), (15, 45)):
        due = energy.defer(week, now=when, balance=amount)
        assert due == when + timedelta(minutes=minutes)
        assert not energy.ready(due - timedelta(seconds=1))
        assert energy.ready(due)
        when = due
    settings.extra_tasks = []
    assert not energy.ready(when)
    settings.extra_tasks = [energy.KEY]
    assert not energy.ready(when)
    assert energy.defer(week, immediate=True)
    assert not pending_group(["sp_daily"])
    assert pending_group(["nte_daily"]) == [("worker", [energy.KEY])]
    energy.cancel()
    assert not pending_group()


def _energy_runner(settings):
    from .nte.tasks.volleyball import NteVolleyballEnergyTask

    def new_task():
        task = NteVolleyballEnergyTask(None, None, settings=settings)
        task.scheduled = True
        task._prepare_client = lambda *_: None
        task.safe_to_continue = lambda: True
        return task

    def play(*args, probe_only, can_start, progress):
        assert can_start() and not probe_only
        progress(140)
        progress(0)
        return {"completed": True, "reason": "地图 0/700"}

    with patch("garden_pilot.nte.combat_runner.run_volleyball_energy_task", side_effect=play):
        first = new_task()
        first.following_client = True
        first.run()
        assert first.evidence == "地图 0/700" and not energy.ready()
        assert not weekly.weekly_done(energy.KEY)
    with (patch("garden_pilot.nte.combat_runner.run_volleyball_energy_task",
                return_value={"need_relaunch": True}) as play_mock,
          patch("garden_pilot.nte.launcher.close_nte_session", return_value=True) as close_mock,
          patch("garden_pilot.nte.launcher.launch_nte", return_value=True)):
        task = new_task()
        task._wait_for_window = lambda: True
        try:
            task.run()
            raise AssertionError("重启仍未核验不能算完成")
        except RuntimeError:
            pass
        assert play_mock.call_count == 2 and close_mock.call_count == 1
        assert not energy.ready() and energy.ready(Clock.now() + timedelta(minutes=15))
    stopped = new_task()
    stopped.stop_requested = True
    try:
        stopped.run()
        raise AssertionError("用户停止后不应继续")
    except StopRequested:
        assert not energy._path().exists()


def _partial(root):
    keys = ["sp_mail", "sp_coffee"]
    worker = Worker(keys, False, False)
    worker.scheduled = True
    bad = SimpleNamespace(run=lambda: False, safe_to_continue=lambda: True)
    assert worker._run_one(keys[0], bad) and worker.failures
    assert worker._run_one(keys[1], SimpleNamespace(run=lambda: True, evidence="剩余行程 10"))
    assert weekly.weekly_done(keys[1])
    assert [r["outcome"] for r in worker.results] == ["failed", "success"]
    with patch.multiple(run_reports, REPORT_ROOT=root, HISTORY_PATH=root / "history.json",
                        _HISTORY_CACHE={"key": None, "entries": []}):
        report = run_reports.RunReportRecorder("部分失败", keys, ["sp"])
        report.start(capture=False)
        report.results = worker.results
        page = report.finish("failed")
        assert "剩余行程 10" in page.read_text(encoding="utf-8")
        assert run_reports.latest_task_result(keys[1])["outcome"] == "success"
        assert run_reports.latest_task_result(keys[0])["outcome"] == "failed"
    bad.safe_to_continue = lambda: False
    assert not worker._run_one(keys[0], bad)
    assert worker.results[-1]["safe"] is False
    # 本周工坊已完成，正常每日清单不再派发。
    from .ap.settings import ApSettings
    from .sp.settings import SpSettings, TRAINING_OFF
    ap = ApSettings(daily_tasks=[], extra_tasks=["ap_home_production"])
    sp = SpSettings(training_target=TRAINING_OFF, extra_tasks=["sp_mail"],
                    weekly_review_enabled=False,
                    claim_reputation=False, claim_achievement=False)
    with (patch("garden_pilot.ap.settings.load_settings", return_value=ap),
          patch("garden_pilot.sp.settings.load_settings", return_value=sp)):
        assert build_plan_groups(["ap_daily", "sp_daily"]) == [
            ("worker", ["ap_weekly_wange", "ap_home_production", "ap_weekly_crisis"]),
            ("worker", ["sp_mail"]),
        ]
        assert report_keys(["sp_mail"], ["sp_daily"]) == ["sp_daily", "sp_mail"]
        assert report_keys(["sp_mail"]) == ["sp_mail"]
        ap.extra_tasks = sp.extra_tasks = []
        ap.weekly_wange_in_daily = ap.weekly_crisis_in_daily = False
        assert not build_plan_groups(["ap_daily", "sp_daily"])
        ap.weekly_wange_in_daily = ap.weekly_crisis_in_daily = True
        ap.daily_tasks = ["ap_commission_daily"]
        assert build_plan_groups(["ap_commission_daily", "ap_daily"]) == [
            ("worker", ["ap_weekly_wange", "ap_daily", "ap_weekly_crisis"])
        ]


def check_flow():
    settings = NteSettings(extra_tasks=[energy.KEY])
    with (TemporaryDirectory() as folder,
          patch.object(weekly, "LOG_DIR", Path(folder)),
          patch("garden_pilot.nte.settings.load_settings", return_value=settings),
          patch.object(weekly, "datetime", Clock),
          patch.object(energy, "datetime", Clock),
          patch("garden_pilot.orchestration.executor.datetime", Clock)):
        _submission_checks()
        energy.note_cap(Clock.now() - timedelta(days=1))
        _retry(settings)
        _energy_runner(settings)
        _partial(Path(folder) / "reports")
        _rollover()
    print("换周、运通次日清活力、延时重试、部分失败和报告检查通过")
