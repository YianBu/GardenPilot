"""二重螺旋（DNA）· 离线自检套件（由 selftest.py 通过模块声明调用）。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

GARDEN_DIR = Path(__file__).resolve().parents[2]
if str(GARDEN_DIR) not in sys.path:
    sys.path.insert(0, str(GARDEN_DIR))

from ..selftest_kit import qt_app as _qt_app



def check_dna() -> None:
    import json
    from pathlib import Path

    from garden_pilot.games import get_game
    from garden_pilot.modules import REGISTRY
    from garden_pilot.tasks import get_spec

    profile = get_game("dna")
    assert profile.name == "二重螺旋"
    assert profile.screen == (1600, 900)
    module = REGISTRY.get("dna")
    assert getattr(module, "owns_game_session", False)
    for key in ("dna_daily", "dna_mijin"):
        spec = get_spec(key)
        assert spec.game == "dna", spec
        assert spec.kind == "task", spec
        assert spec.requires_ocr is False, spec
    dna_dir = GARDEN_DIR / "garden_pilot" / "dna"
    coco = dna_dir / "assets" / "coco_annotations.json"
    assert coco.is_file()
    labels = {
        item.get("name")
        for item in json.loads(coco.read_text(encoding="utf-8")).get("categories", [])
    }
    for name in ("lv_text", "track_point", "letter_select_not_use", "open_world_top_ui"):
        assert name in labels, name
    for name in ("0.png", "3.png", "19_open_world_ui.png"):
        assert (dna_dir / "assets" / "images" / name).is_file(), name
    from garden_pilot.dna.engine_runner import run_dna_task

    assert callable(run_dna_task)
    print("二重螺旋模块规则通过")


def check_dna_ui() -> None:
    """DNA UI package split, shared helpers and config-backed settings pages."""
    import tempfile

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from garden_pilot.dna import settings as dna_settings
    from garden_pilot.dna.settings import DnaDailySettings
    from garden_pilot.dna.ui import (
        DnaDailyOptions,
        DnaDailyRunPage,
        DnaPage,
        DnaWeeklyPage,
    )
    from garden_pilot.ui_common import option_row, status_color
    from garden_pilot.ui_theme import FAILED as _theme_failed
    from garden_pilot.ui_theme import STOPPED as _theme_stopped

    assert status_color("已停止") == _theme_stopped[0]
    assert status_color("已停止", stopped="#217a5c") == "#217a5c"
    assert status_color("运行失败") == _theme_failed[0]
    assert status_color("运行中", fallback="#2b7785") == "#2b7785"
    assert option_row is not None

    app = _qt_app()
    page = DnaPage()
    assert [button.text() for button in page.tab_buttons] == ["日常任务", "周常任务"]
    assert page.current_index() == 0 and page.current_board is page.daily
    assert page.stack.count() == 2
    assert page.panels == [page.daily, page.weekly]
    assert isinstance(page.daily, DnaDailyRunPage)
    assert isinstance(page.weekly, DnaWeeklyPage)
    assert page.daily.game_key == "dna" and page.weekly.game_key == "dna"

    emitted: list[tuple[str, object]] = []
    page.run_requested.connect(lambda board: emitted.append(("run", board)))
    page.stop_requested.connect(lambda board: emitted.append(("stop", board)))
    page.snapshot_requested.connect(lambda board: emitted.append(("snap", board)))
    page.daily.start_button.click()
    page.weekly.run_requested.emit(page.weekly)
    page.daily.stop_requested.emit(page.daily)
    page.daily.snapshot_requested.emit(page.daily)
    assert emitted == [
        ("run", page.daily),
        ("run", page.weekly),
        ("stop", page.daily),
        ("snap", page.daily),
    ], emitted
    page.show_tab(1)
    assert page.current_index() == 1 and page.current_board is page.weekly
    assert page.tab_buttons[1].isChecked() and not page.tab_buttons[0].isChecked()
    page.show_tab(0)
    assert page.current_board is page.daily

    page.daily.set_status("已停止")
    assert page.daily.status_label.property("tone") == "stopped"
    page.daily.set_status("运行中")
    assert page.daily.status_label.property("tone") == "running"
    page.daily.set_status("运行失败")
    assert page.daily.status_label.property("tone") == "failed"
    # 方向 A 运行台：引擎阶段状态驱动步骤流水线。
    daily = page.daily
    daily.set_running(True)
    daily.set_status("每日入口 避险 1/5")
    assert daily._step_states.get("launch") == "running"
    daily.set_status("等待进入大世界")
    assert daily._step_states.get("launch") == "done"
    assert daily._step_states.get("login") == "running"
    daily.set_status("每日战斗 避险 1/5")
    assert daily._step_states.get("login") == "done"
    assert daily._step_states.get("battle") == "running"
    daily.set_status("每日领奖")
    assert daily._step_states.get("battle") == "done"
    assert daily._step_states.get("claim") == "running"
    # 新状态含「领奖」，必须走各自步骤而不是被通用领奖分支吞掉
    daily.set_status("吟游诗集领奖")
    assert daily._step_states.get("claim") == "done"
    assert daily._step_states.get("bard") == "running"
    daily.set_status("协会领奖")
    assert daily._step_states.get("bard") == "done"
    assert daily._step_states.get("guild") == "running"
    daily.set_running(False)
    daily.set_status("已完成")
    assert daily._step_states.get("monthly") == "skipped"
    assert all(
        daily._step_states[key] == "done"
        for key in daily._run_step_keys if key not in ("mijin", "monthly")
    )
    assert daily._step_states.get("mijin", "pending") == "pending"
    daily.set_status("空闲")

    panel = None
    page.deleteLater()
    app.processEvents()

    with tempfile.TemporaryDirectory(prefix="gp_dna_ui_check_") as temp:
        root = Path(temp)
        old_config_dir = dna_settings.CONFIG_DIR
        old_load, old_save = dna_settings.load_settings, dna_settings.save_settings
        saved_settings: list[DnaDailySettings] = []

        def fake_load(path=None):
            return DnaDailySettings(targets=["避险"], extra_tasks=["mijin"], exit_after=False)

        def fake_save(settings, path=None):
            saved_settings.append(settings)
            return root / "dna_daily.json"

        dna_settings.CONFIG_DIR = root
        dna_settings.load_settings = fake_load
        dna_settings.save_settings = fake_save
        try:
            options = DnaDailyOptions()
            assert options.target_checks["避险"].isChecked()
            assert not options.target_checks["扼守"].isChecked()
            assert options.combat.isChecked(), "default combat detection should match engine"
            options.target_checks["扼守"].setChecked(True)
            options.timeout.setValue(123)
            options.mode.setCurrentIndex(options.mode.findData("自动前进到开战"))
            options.forward.setValue(6.5)
            options.random.setChecked(True)
            options.combat.setChecked(True)
            options.mijin_check.setChecked(False)
            options.exit_check.setChecked(True)
            assert saved_settings[-1].targets == ["扼守"], saved_settings[-1]
            assert saved_settings[-1].extra_tasks == [], saved_settings[-1]
            assert saved_settings[-1].exit_after is True
            for name in ("AutoHedge", "Auto65ArtifactTask_Fast"):
                cfg = json.loads(
                    (root / "dna" / f"{name}.json").read_text(encoding="utf-8")
                )
                assert cfg["超时时间"] == 123, (name, cfg)
                assert cfg["随机游走"] is True, (name, cfg)
                assert cfg["挂机模式"] == "自动前进到开战", (name, cfg)
                assert cfg["开局向前走"] == 6.5, (name, cfg)
                assert cfg["战斗侦测"] is True, (name, cfg)
                assert cfg["角色"] == "黎瑟", (name, cfg)

            weekly = DnaWeeklyPage()
            assert weekly.TASKS[0][0] == "dna_mijin"
            assert weekly.mijin_timeout.value() == 180
            assert weekly.mijin_rounds.value() == 5
            assert weekly.mijin_role.currentText() == "止流"
            weekly.mijin_rounds.setValue(7)
            weekly.mijin_settle.setValue(1.5)
            mijin = json.loads(
                (root / "dna" / "AutoMijinTask.json").read_text(encoding="utf-8")
            )
            assert mijin["轮次"] == 7, mijin
            assert mijin["进本等待(秒)"] == 1.5, mijin
            assert mijin["使用角色"] == "止流", mijin
            assert mijin["超时时间"] == 180, mijin
        finally:
            dna_settings.CONFIG_DIR = old_config_dir
            dna_settings.load_settings, dna_settings.save_settings = old_load, old_save
    print("二重螺旋模块结构、设置页与界面自检通过")


def run() -> None:
    from ..selftest_kit import isolated_daily_progress

    with isolated_daily_progress():
        check_dna_ui()
        check_dna()
