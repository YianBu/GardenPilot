"""旅馆无法继续时的兜底：保留进度/退出本局后退回大世界。

只操作已核实的页面：暂停页「保留进度」「退出战斗」、退出确认弹窗、住宿中止结算页「退出」，
以及退回大世界时的已认页面（HomeRun）。任何一步等不到预期画面就抛 BailFailed，由任务报告失败。"""
from time import monotonic

from garden_pilot.sp.engine.daily_flow.frame_gate import FrameGate
from garden_pilot.sp.engine.daily_flow.key_runtime import check_key_runtime
from garden_pilot.sp.engine.daily_flow.modules import hotel_entry, hotel_special
from garden_pilot.sp.engine.daily_flow.modules.reward_types import HOME
from garden_pilot.sp.engine.daily_flow.ocr import keep
from garden_pilot.sp.engine.daily_flow.template_match import Feature, unique_hit

PAUSE_SECONDS = 16.
LOAD_SECONDS = 90.
ESC_TRIES = 3
CLICK_GAP = 1.2


class BailFailed(RuntimeError):
    """兜底没做成：没能保存进度或没能回到大世界。"""


def _guard(native, task, lease, journal):
    def guard():
        lease.assert_valid()
        check_key_runtime(task)
        task.check_exit_policy()
        native.check()
        journal.assert_clear()
    return guard


def make_sample(task, native, lease, journal):
    """给没有主循环画面的调用方取样：与 run_hotel 相同的校验与房号模板接口。"""
    gate = FrameGate()
    features = task.executor.feature_set

    def sample():
        _guard(native, task, lease, journal)()
        frame = keep(gate.accept(task.next_frame(), task.executor, client_size=native.size))
        if (task.executor.method.hwnd_window is not native.hwnd_window
                or native.hwnd_window.hwnd != native.target):
            raise RuntimeError('旅馆任务窗口发生变化')

        def hit(key, x, y, r, b, threshold=.90):
            spec = Feature('sp_auto_' + key, (x / 1920, y / 1080, r / 1920, b / 1080))
            return unique_hit(frame, features, spec, threshold)
        return frame, hit
    return sample


def safe_place(task, frame, hit):
    """不会误触战斗的页面：旅馆大厅、登记/续订页、大世界或主菜单。"""
    if hotel_entry.outside_run(frame, task, hit):
        return True
    return hotel_entry.page_level(frame, task) is not None


def go_home(task, native, lease, journal, sample):
    """从认得的页面一页页退回大世界，返回前核实确实停在大世界。"""
    from garden_pilot.sp.engine.daily_flow.modules.go_home import HomeRun
    try:
        HomeRun(task, native, lease, journal, False).run()
    except Exception as error:  # noqa: BLE001
        raise BailFailed(f'退回大世界失败：{error}') from error
    frame, _ = sample()
    if task.main_page(frame, 'detective') != HOME:
        raise BailFailed('退回大世界后未核实大世界画面')


def save_and_home(task, native, lease, journal, sample, *, in_run, note=None):
    """局内先按 Esc 打开暂停页点「保留进度」，再退回大世界；不在局内直接退回大世界。

    返回 'saved'（保留了进度）或 'home'（没有需要保留的进度）。失败抛 BailFailed。"""
    talk = note or (lambda text: None)
    guard = _guard(native, task, lease, journal)
    saved = False
    if in_run:
        pause = None
        until = monotonic() + PAUSE_SECONDS
        esc_tries, last_esc = 0, 0.
        while monotonic() < until:
            frame, hit = sample()
            if safe_place(task, frame, hit):
                break
            act = hotel_special.pause_save_action(frame, task)
            if act:
                pause = act
                break
            if hotel_special.pause_elsewhere(frame, task):
                raise BailFailed('当前战斗不在旅馆里，无法保留进度')
            now = monotonic()
            if esc_tries < ESC_TRIES and now - last_esc >= 3.5:
                native.send_reward_esc(guard)
                esc_tries, last_esc = esc_tries + 1, now
                talk(f'按 Esc 打开暂停页（{esc_tries}/{ESC_TRIES}）')
            task.sleep(.2)
        if pause is not None:
            until = monotonic() + LOAD_SECONDS
            clicks, last_click = 0, 0.
            while monotonic() < until:
                frame, hit = sample()
                if safe_place(task, frame, hit):
                    saved = True
                    break
                act = hotel_special.pause_save_action(frame, task)
                now = monotonic()
                if act and clicks < 3 and now - last_click >= CLICK_GAP:
                    native.click_client('hotel_保留进度', act[1], guard)
                    clicks, last_click = clicks + 1, now
                    talk(f'已点击「保留进度」（{clicks}/3）')
                task.sleep(.25)
            if not saved:
                raise BailFailed('点击「保留进度」后未回到旅馆页面')
    go_home(task, native, lease, journal, sample)
    return 'saved' if saved else 'home'


def quit_run(task, native, lease, journal, sample, *, note=None):
    """精力不足放弃领奖后退出本局：Esc → 暂停页「退出战斗」→ 确认 → 住宿中止页「退出」→ 安全页。"""
    talk = note or (lambda text: None)
    guard = _guard(native, task, lease, journal)
    quit_clicked = exit_clicks = 0
    last_action = 0.
    esc_tries, last_esc = 0, 0.
    until = monotonic() + LOAD_SECONDS * 2
    while monotonic() < until:
        frame, hit = sample()
        if quit_clicked and exit_clicks and safe_place(task, frame, hit):
            return
        if not quit_clicked:
            if safe_place(task, frame, hit):
                return
            act = hotel_special.pause_quit_action(frame, task)
            now = monotonic()
            if act and now - last_action >= .6:
                native.click_client('hotel_退出战斗', act[1], guard)
                quit_clicked, last_action = 1, now
                talk('已点击「退出战斗」，等待住宿中止结算')
                task.sleep(.45)
                continue
            if esc_tries < ESC_TRIES and now - last_esc >= 3.5:
                native.send_reward_esc(guard)
                esc_tries, last_esc = esc_tries + 1, now
                talk(f'按 Esc 打开暂停页（{esc_tries}/{ESC_TRIES}）')
            task.sleep(.2)
            continue
        now = monotonic()
        if (exit_clicks and safe_place(task, frame, hit)
                and not hotel_special.abort_summary_exit(frame, task)):
            return  # 退出战斗后直接回到了大厅或登记页
        if (btn := hotel_special.abort_summary_exit(frame, task)) and exit_clicks < 3 and now - last_action >= .8:
            native.click_client('hotel_退出住宿中止结算', btn[1], guard)
            exit_clicks, last_action = exit_clicks + 1, now
            talk('已点击住宿中止页「退出」')
            task.sleep(.4)
            continue
        if (conf := hotel_special.quit_confirm_action(frame, task)) and now - last_action >= .8:
            native.click_client('hotel_确认退出战斗', conf[1], guard)
            last_action = now
            talk('已确认退出战斗')
            task.sleep(.45)
            continue
        task.sleep(.18)
    raise BailFailed('未能退出本局并回到安全页')
