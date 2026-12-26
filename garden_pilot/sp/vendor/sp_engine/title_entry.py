"""标题画面识别与首个游戏任务进入判定，不依赖子会话运行时。"""

TITLE_OCR_THRESHOLD = 0.8
TITLE_ENTRY_CENTER = (960, 660)
TITLE_LOAD_TIMEOUT = 120.0
TITLE_PENDING_TIMEOUT_MESSAGE = '此前已发送过进入游戏的点击，但等待后仍未确认进入大世界或主菜单；本次没有重复点击，也不会开始任务。请确认游戏已经进入后再运行任务。'
TITLE_PENDING_UNKNOWN_PID_MESSAGE = '此前已发送过进入游戏的点击，但无法确认当前游戏进程；本次没有重复点击，也不会开始任务。请稍后重新运行任务。'
TITLE_BUTTON_TEXT = ('公告', '设置', '登出', '退出', '修复', '注销')
TITLE_ENTRY_TASKS = ('sp_engine.tasks.DailyUnifiedTask', 'sp_engine.tasks.ActivityTask',
                     'sp_engine.tasks.CombatTask', 'sp_engine.tasks.TrainingTask',
                     'sp_engine.tasks.HotelTask', 'sp_engine.tasks.AutoEstateTask')


def _task_needs_title_entry(task):
    """Only foreground game tasks; read-only preview/diagnostic tasks never click."""
    cls = type(task)
    if cls.__name__ == 'AutoEstateTask':
        return False
    return getattr(cls, '__module__', '') in TITLE_ENTRY_TASKS


def _title_entry_snapshot(frame, task):
    """Recognize the game's click-to-enter title/announcement screen from pixels only."""
    if frame is None or getattr(frame, 'shape', (0, 0))[:2] != (1080, 1920):
        return False
    import numpy as np
    if getattr(frame, 'ndim', 0) != 3 or frame.shape[2] < 3:
        return False
    pixels = frame[..., :3]
    # A black/loading/cutscene frame has no title UI; never click it.
    if float(np.std(pixels)) < 8.0 or float(np.mean(pixels)) < 8.0:
        return False
    from sp_engine.daily_flow.template_match import Feature, unique_hit
    features = getattr(getattr(task, 'executor', None), 'feature_set', None)
    if features is not None:
        # Any already-known gameplay page (HUD/menu/dialog) wins; never click there.
        for key, box in (('hud_h', (310, 25, 365, 88)), ('hud_esc', (1780, 77, 1895, 135)),
                         ('menu_anchor', (250, 255, 475, 355)),
                         ('menu_label', (490, 568, 632, 644)),
                         ('hud_tab', (1780, 1008, 1895, 1069)),
                         ('obtained', (874, 182, 1046, 284)),
                         ('close_text', (814, 932, 1106, 1030))):
            spec = Feature('sp_auto_' + key, tuple(value / size for value, size in
                                                     zip(box, (1920, 1080, 1920, 1080))))
            try:
                if unique_hit(pixels, features, spec, 0.82):
                    return False
            except Exception:
                # A broken/ambiguous gameplay guard must not fall through to a click.
                return False
    from gpcore.task.exceptions import FinishedException, TaskDisabledException
    try:
        boxes = task.ocr(frame=pixels, threshold=TITLE_OCR_THRESHOLD, log=False, screenshot=False)
    except (FinishedException, TaskDisabledException):
        raise
    except Exception:
        return False
    texts = []
    for item in boxes or ():
        name = getattr(item, 'name', None)
        if isinstance(name, str) and name.strip():
            texts.append(name.strip())
    if not texts:
        return False
    diagnostics = sum(1 for text in texts if any(token in text for token in ('批准文号', '出版物号', '著作权人', '适龄提示')))
    title = sum(1 for text in texts if '白银之城' in text)
    right_edge = 0
    for item in boxes or ():
        name = getattr(item, 'name', '').strip() if isinstance(getattr(item, 'name', None), str) else ''
        left = int(getattr(item, 'x', 0) or 0)
        width = int(getattr(item, 'width', 0) or 0)
        if any(name.startswith(label) for label in TITLE_BUTTON_TEXT):
            if left >= 1700 or left + width >= 1750:
                right_edge += 1
    # Real title OCR: 5 right-edge menu labels plus 2 legal lines and the title.
    # Requiring the right-edge menu makes a loading/splash logo insufficient.
    return right_edge >= 2 and diagnostics >= 1 and (title >= 1 or right_edge >= 3)


def _task_start_page(frame, task):
    """Return the page the project tasks accept as a starting point, else None."""
    features = getattr(getattr(task, 'executor', None), 'feature_set', None)
    if features is None:
        return None
    from gpcore.task.exceptions import FinishedException, TaskDisabledException
    try:
        from sp_engine.daily_flow.modules.pc_ui import read_pc
        view = read_pc(frame, task, features, 'roam')
    except (FinishedException, TaskDisabledException):
        raise
    except Exception:
        return None
    from sp_engine.daily_flow.modules.reward_ui import HOME, MENU
    return view.page if view.page in (HOME, MENU) else None
