"""普通桌面的命令行任务在 OK 初始化前连接游戏。"""

import logging
import os
import subprocess
import time
from pathlib import Path

from garden_pilot.sp.engine.child_session_agent import LAUNCHER_EXES, _launcher_control
from garden_pilot.sp.engine.config import GAME_EXE, game_window
from garden_pilot.sp.engine.daily_flow.reconnect import task_clock


LOG = logging.getLogger(__name__)
from garden_pilot.sp.engine._paths import CONFIGS_DIR as _SP_CONFIGS_DIR
UPDATE_RESTART_ERROR = "白银之城更新已完成并已点击「确认」，需要重新启动游戏后继续"


class UpdateRestartRequested(RuntimeError):
    """已点击更新完成提示的「确认」，交给运行层重新启动游戏并重试一次。"""
CACHE = _SP_CONFIGS_DIR / "official_launcher.txt"
UNINSTALL_KEY = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\SilverPalaceLauncherCN"
)


def _registered_paths():
    import winreg

    folders, icons = [], []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(
                    root, UNINSTALL_KEY, 0, winreg.KEY_READ | view
                ) as key:
                    for name, bucket in (
                        ("InstallLocation", folders),
                        ("DisplayIcon", icons),
                    ):
                        try:
                            value, kind = winreg.QueryValueEx(key, name)
                        except FileNotFoundError:
                            continue
                        if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                            bucket.append(os.path.expandvars(value.strip()))
            except FileNotFoundError:
                continue
            except OSError as exc:
                LOG.warning("读取启动器注册表失败 %s", exc)
    for folder in folders:
        for exe in ("Launcher.exe", "SilverPalaceLauncherCN.exe"):
            yield Path(folder.strip('"')) / exe
    for icon in icons:
        path, comma, index = icon.rpartition(",")
        if comma and index.strip().lstrip("-").isdigit():
            icon = path.rstrip()
        yield Path(icon.strip('"'))


def _valid_path(path):
    return (
        path.is_absolute() and path.name.casefold() in LAUNCHER_EXES and path.is_file()
    )


def _official(path):
    # 自动发现的路径可能来自用户可写的注册表或缓存。
    script = """
    $ErrorActionPreference = 'Stop'
    $file = Get-Item -LiteralPath $env:SP_LAUNCHER_CHECK
    $sig = Get-AuthenticodeSignature -LiteralPath $file.FullName
    if ($sig.Status -ne 'Valid' -or $file.VersionInfo.ProductName -ne 'SilverPalace Launcher' -or
        $sig.SignerCertificate.Subject -notmatch 'SERIALNUMBER=91310104MA7GFL126H(,|$)') { exit 1 }
    """
    shell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    # 避免 Windows PowerShell 加载 pwsh 的不兼容模块。
    env = os.environ.copy()
    env.pop("PSMODULEPATH", None)
    env["SP_LAUNCHER_CHECK"] = str(path)
    try:
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        LOG.warning("无法核验启动器 %s: %s", path, exc)
        return False
    if result.returncode:
        LOG.warning("启动器签名或产品身份不匹配 %s", path)
        return False
    return True


def _cache_path(path):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(str(path), encoding="utf8")
    except OSError as exc:
        LOG.warning("无法缓存启动器位置 %s", exc)


def launcher_path():
    override = (os.environ.get("OK_SP_LAUNCHER_PATH", "").strip()
                or os.environ.get("GARDENPILOT_SP_LAUNCHER_PATH", "").strip())
    if override:
        path = Path(override)
        if not _valid_path(path):
            raise RuntimeError("请在游戏路径中指定官方启动器的完整路径")
        if not _official(path):
            raise RuntimeError(
                "指定的启动器未通过签名或产品身份验证"
            )
        return path

    for path in dict.fromkeys(_registered_paths()):
        if _valid_path(path) and _official(path):
            _cache_path(path)
            return path
    try:
        path = Path(CACHE.read_text(encoding="utf8").strip())
    except FileNotFoundError:
        LOG.debug("尚未缓存启动器位置")
    except (OSError, UnicodeError) as exc:
        LOG.warning("无法读取启动器缓存 %s", exc)
    else:
        if _valid_path(path) and _official(path):
            return path
    raise RuntimeError("未找到可验证的官方启动器，请在游戏路径中设置白银之城启动器")


def game_running():
    import psutil

    return any(
        (p.info["name"] or "").casefold() == GAME_EXE.casefold()
        for p in psutil.process_iter(["name"])
    )


def restore(hwnd):
    import win32con
    import win32gui

    if win32gui.IsIconic(hwnd):
        win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_RESTORE, 0)
        return True
    return False


def start_game(*, stop_event=None, timeout=600, on_status=None):
    def stopped():
        return stop_event is not None and stop_event.is_set()

    opened = False
    last_state = ""
    focus_retries = 0
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stopped() or game_running():
            return
        info = _launcher_control()
        if stopped():
            return
        if info.get("ambiguous", False) or "launcher_found" not in info:
            raise RuntimeError(info.get("reason", "无法确认启动器窗口"))
        state = (info.get("status") or "未找到开始游戏按钮") if info["launcher_found"] else "等待启动器窗口"
        if state != last_state:
            last_state = state
            if on_status:
                on_status(f"白银之城启动器：{state}")
        if not info["launcher_found"]:
            if not opened and not game_running():
                path = launcher_path()
                if stopped():
                    return
                if time.monotonic() >= deadline:
                    break
                subprocess.Popen([str(path)], cwd=path.parent)
                opened = True
        else:
            opened = True
            if (
                "hwnd" in info
                and not restore(info["hwnd"])
                and info.get("startable", False)
            ):
                if game_running() or stopped():
                    return
                if time.monotonic() >= deadline:
                    break
                result = _launcher_control(invoke=True)
                if result.get("invoked", False):
                    return
                # 这个错误只在按下鼠标之前抛出。重新扫描窗口和按钮，不重试不确定的点击。
                if result.get("reason") != "click failed: launcher window is not in front" or focus_retries >= 2:
                    raise RuntimeError(result.get("reason", "启动器点击失败"))
                focus_retries += 1
                if on_status:
                    on_status(f"启动器尚未置前，重新确认开始按钮（{focus_retries}/2）")
        if stop_event is None:
            time.sleep(1)
        elif stop_event.wait(1):
            return
    raise RuntimeError(f"启动器等待超时，最后状态为{last_state or '未识别'}")


def game_geometry():
    from garden_pilot.sp.engine.windows import win32_window, win32gui

    window = game_window(
        win32_window.find_all_visible_windows(),
        win32gui.GetClassName,
        allow_missing=True,
    )
    if window and not restore(window[0]):
        _, _, width, height = win32gui.GetClientRect(window[0])
        if min(width, height) > 200:
            return window[0], width, height
    return None


def connect_task():
    from garden_pilot.sp.engine.windows import connect_game

    try:
        from garden_pilot.sp.engine.windows import prepare_desktop

        prepare_desktop()
    except ImportError:
        pass

    running = game_running()
    if not running:
        start_game()
    deadline = time.monotonic() + (120 if running else 600)
    stable_since = None
    previous = None
    while time.monotonic() < deadline:
        current = game_geometry()
        if current != previous:
            previous = current
            stable_since = time.monotonic()
        if current and (running or time.monotonic() - stable_since >= 8):
            config = connect_game()
            install_task_entry(already_running=running)
            return config
        time.sleep(1)
    raise RuntimeError("等待白银之城窗口超时，未重复点击启动器")


def _global_title_point(boxes):
    """按简中标题和侧栏识别。区服栏只核对布局，不匹配区服名称。"""
    from garden_pilot.sp.engine.title_readonly import TITLE_ENTRY_CENTER
    labels = set()
    server_labels = 0
    prompts = []
    for b in boxes:
        name = ''.join(b.name.split())
        x, y = b.x + b.width / 2, b.y + b.height / 2
        if 1800 < x < 1910 and 210 < y < 620 and name in ('公告', '设置', '登出', '修复'):
            labels.add(name)
        elif (860 < x < 1060 and 850 < y < 920 and 0 < b.width <= 360 and 0 < b.height <= 50):
            server_labels += 1
        elif 820 < x < 1100 and 400 < y < 560 and name == '白银之城':
            labels.add(name)
        elif name.upper() == 'CLICKTOSTART':
            prompts.append(b)
        elif b.x < 1650 and b.x + b.width > 270 and b.y < 975 and b.y + b.height > 140:
            return None
    if server_labels > 1 or len(labels) != 5:
        return None
    if prompts:
        # 区服条在提示下方；国内标题判定会把它当弹窗，独立检查提示范围。
        if len(prompts) != 1:
            return None
        b = prompts[0]
        if (b.confidence >= .9 and b.x >= 640 and b.x + b.width <= 1280
                and 580 < b.y and b.y + b.height < 840 and b.width >= 100 and b.height >= 12):
            return (round(b.x + b.width / 2), round(b.y + b.height / 2))
        return None
    # 提示未出现时，仍需看到唯一的区服栏，避免把加载过程当作可唤醒的标题。
    return TITLE_ENTRY_CENTER if server_labels else None


def enter_game(interaction, task, *, already_running):
    from garden_pilot.sp.engine import game_start
    from garden_pilot.sp.engine.title_readonly import (
        TITLE_ENTRY_CENTER,
        TITLE_LOAD_TIMEOUT,
        YOUNG_PROCESS,
        task_start_page as _task_start_page,
        title_entry_snapshot as _title_entry_snapshot,
        title_screen,
        update_restart_target,
    )

    from garden_pilot.sp.engine.daily_flow.frame_gate import FrameGate, read_frame
    from garden_pilot.sp.engine.daily_flow.window_retry import (
        INTERRUPTIONS,
        WindowTemporarilyBlocked,
        wait_until_ready,
    )
    from garden_pilot.sp.engine.monthly_card import MonthlyCard

    driver = interaction.foreground_input()
    identity = getattr(driver, 'identity', None)
    international = game_start._global_install(getattr(identity, 'path', None))

    def title_point_of(state, boxes):
        if international:
            return _global_title_point(boxes) if state == 'other' else None
        return TITLE_ENTRY_CENTER if state == 'title' else None

    def title_target(frame):
        return title_point_of(*title_screen(frame, task))

    class TitleChanged(Exception):
        """国际服标题特效造成短暂漏识别，按下前重新等待。"""

    class RestartChanged(Exception):
        """按下确认前更新提示已经消失或位置变化，没有点击。"""

    def still_loading(frame):
        """玩家自己开了游戏就点「运行」：进程刚启动，画面又认不出来，按加载处理。"""
        age = time.time() - getattr(identity, 'started', 0)
        return 0 <= age < YOUNG_PROCESS and title_screen(frame, task)[0] in ('other', 'unreadable')

    def matches(frame):
        current = title_target(frame)
        return current and max(abs(a - b) for a, b in zip(current, point)) <= 8

    now = task_clock(time.monotonic)

    try:
        deadline = now() + TITLE_LOAD_TIMEOUT
        previous = None
        attempts = 0
        waiting = False
        retry_at = 0
        card = MonthlyCard(task)

        gate = FrameGate()

        def next_frame():
            nonlocal previous
            frame = read_frame(gate, task, driver, driver.check)
            if gate.resumed:
                previous = card.previous = None
            return frame

        def guard():
            driver.check()
            if not matches(next_frame()):
                if international:
                    raise TitleChanged
                raise RuntimeError("登录画面已变化，取消点击")

        def still_bound():
            # 失焦本身由 window_ready 报告；这里只让 F10、用户接管、窗口身份变化抛出。
            try:
                driver.check()
            except WindowTemporarilyBlocked:
                pass

        def recovered():
            from garden_pilot.sp.engine.estate_live import window_ready

            # 与一键日常相同：只读等待原窗口连续 2 秒可用，并复查被遮挡的点击位置。
            return wait_until_ready(
                window_ready,
                check=still_bound,
                sleep=task.sleep,
                clock=now,
                timeout=max(deadline - now(), 0),
            )

        # 只有 WindowTemporarilyBlocked 可在原窗口恢复后继续；F10、用户接管、窗口身份
        # 变化等其他异常直接向外抛出。暂停与恢复沿用同一截止时间和点击次数。
        restart_target = None
        while now() < deadline:
            try:
                driver.check()
                frame = next_frame()
                state, boxes = title_screen(frame, task)
                restart = update_restart_target(boxes)
                if restart is not None:
                    # 更新完成后客户端提示「请重新启动游戏」：连续两帧确认同一按钮才点。
                    if (restart_target is not None
                            and max(abs(a - b) for a, b in zip(restart, restart_target)) <= 8):
                        def restart_guard():
                            driver.check()
                            fresh = update_restart_target(title_screen(next_frame(), task)[1])
                            if fresh is None or max(abs(a - b) for a, b in zip(fresh, restart)) > 8:
                                raise RestartChanged

                        try:
                            driver.click_client("update_restart", restart, restart_guard)
                        except RestartChanged:
                            restart_target = None
                        else:
                            task.log_info("白银之城提示更新已完成，已点击「确认」，重新启动游戏后继续")
                            raise UpdateRestartRequested(UPDATE_RESTART_ERROR)
                    else:
                        restart_target = restart
                    deadline = max(deadline, now() + TITLE_LOAD_TIMEOUT)
                    task.sleep(1)
                    continue
                restart_target = None
                title_point = title_point_of(state, boxes)
                # 游戏已运行时，仅在标题页或月卡弹窗进入登录流程。
                if already_running:
                    if title_point or card.target(frame):
                        already_running = False
                    elif not still_loading(frame):
                        return
                    else:
                        if not waiting:
                            waiting = True
                            task.log_info("游戏刚启动，还在加载，等待进入游戏")
                        task.sleep(1)
                        continue
                page = _task_start_page(frame, task)
                if page and page == previous:
                    driver.check()
                    task.log_info(f"已确认游戏页面 {page}")
                    return
                previous = page
                if card.after_esc() or (not page and card.handle(frame, driver, next_frame)):
                    deadline = max(deadline, card.until)
                    task.sleep(1)
                    continue
                if (
                    not page
                    and not card.sent
                    and attempts < 2
                    and now() >= retry_at
                    and (point := title_point)
                ):
                    task.log_info("识别到标题页，等待 3 秒复核")
                    task.sleep(3)
                    driver.check()
                    if not matches(next_frame()):
                        continue
                    # 前台输入只在按下鼠标前抛出 WindowTemporarilyBlocked（LiveInput 的
                    # check/clickable/遮挡检查，ok-script 的 click 先调 clickable 再按下），
                    # 此时未发出点击，不计次。按下后的其他异常直接抛出，不会补点。
                    try:
                        driver.click_client("title_entry", point, guard)
                    except TitleChanged:
                        continue
                    except WindowTemporarilyBlocked:
                        task.log_info("进入点击前失焦或被遮挡，未发出点击")
                        raise
                    attempts += 1
                    retry_at = now() + 10
                    task.log_info(f"已发送第 {attempts} 次进入点击，等待大世界或主菜单")
            except WindowTemporarilyBlocked:
                task.log_info("登录期间暂时失焦，等待原游戏窗口恢复")
                # 失焦前的识别作废，恢复后重新核对窗口并取新帧。
                previous = None
                if not recovered():
                    break
                continue
            task.sleep(1)
        if not attempts:
            raise RuntimeError(
                "未确认大世界或主菜单，且未发送进入点击，请检查游戏窗口是否在前台及登录状态"
            )
        raise RuntimeError("未确认大世界或主菜单，请检查登录或加载状态")
    finally:
        # 本函数的失焦记录不留给后续任务；硬停止记录保留。
        INTERRUPTIONS.blocked = None
        INTERRUPTIONS.blocked_point = None
        monitors = driver.hwnd_window.visible_monitors
        if driver in monitors:
            monitors.remove(driver)


def install_task_entry(*, already_running):
    from gpcore.task.TaskExecutor import TaskExecutor
    from garden_pilot.sp.engine.child_title import _task_needs_title_entry

    original = TaskExecutor._prepare_task_for_run

    def prepare(executor, is_trigger_task):
        task = executor.current_task
        if is_trigger_task or not _task_needs_title_entry(task):
            return original(executor, is_trigger_task)
        # 仅为本次命令行启动接管首个游戏任务，后续手动任务沿用 OK 原流程。
        TaskExecutor._prepare_task_for_run = original
        wait_for_capture(executor)
        original(executor, is_trigger_task)
        interaction = executor.interaction
        hwnd = interaction.capture.hwnd_window.hwnd
        task.log_info(f"游戏截图已连接 hwnd={hwnd}（后台键鼠，不强制切前台）")
        try:
            from garden_pilot.sp.engine.estate_live import _request_focus

            _request_focus(hwnd)
        except Exception:
            pass
        enter_game(interaction, task, already_running=already_running)

    TaskExecutor._prepare_task_for_run = prepare


def wait_for_capture(executor):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        executor.check_enabled()
        if executor.interaction is not None and executor.connected():
            return
        time.sleep(0.1)
    raise RuntimeError("等待游戏截图连接超时，未发送输入")
