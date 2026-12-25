"""Windows Task Scheduler integration for GardenPilot."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from .tasks.registry import schedule_plan_name


FOLDER_PATH = "\\GardenPilot"
AUTOSTART_TASK_NAME = "GardenPilot 开机自启"
WAKE_TASK_NAME = "GardenPilot 计划唤醒"
TASK_CREATE_OR_UPDATE = 6
TASK_LOGON_INTERACTIVE_TOKEN = 3

WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
WEEKDAY_BITS = (0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x01)

STATE_NAMES = {
    0: "未知",
    1: "已停用",
    2: "已排队",
    3: "就绪",
    4: "运行中",
}


class SchedulerError(RuntimeError):
    """Raised when the Windows scheduler cannot complete an operation."""


def _friendly(action: str, exc: Exception) -> str:
    text = str(exc)
    if "-2147024891" in text or "0x80070005" in text or "拒绝访问" in text:
        return f"{action}失败：需要管理员权限，请以管理员身份运行 GardenPilot 后重试。"
    return f"{action}失败：{exc}"


@dataclass(frozen=True)
class ScheduledTask:
    name: str
    enabled: bool
    status: str
    next_run: str
    time_text: str
    repeat_text: str
    task_keys: tuple[str, ...]
    command: str
    exit_after: bool = False
    wait_previous: bool = False
    timeout_hours: int = 0


def launch_parts() -> tuple[str, str, str]:
    """Return (executable, leading arguments, working directory)."""
    if getattr(sys, "frozen", False):
        executable = str(Path(sys.executable).resolve())
        return executable, "", str(Path(executable).parent)
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    executable = str(pythonw if pythonw.exists() else python)
    script = str(Path(__file__).resolve().parents[1] / "garden_app.py")
    return executable, f'"{script}"', str(Path(__file__).resolve().parents[1])


def task_arguments(task_keys, exit_after: bool = False, wait_previous: bool = False) -> str:
    _, leading, _ = launch_parts()
    keys = ",".join(key for key in task_keys if key)
    suffix = f"--auto --tasks {keys}"
    if wait_previous:
        suffix += " --wait-prev"
    if exit_after:
        suffix += " -e"
    return f"{leading} {suffix}".strip()


def background_arguments() -> str:
    """Arguments for an explicit tray launch, including legacy logon tasks."""
    _, leading, _ = launch_parts()
    return f"{leading} --background".strip()


def _parse_time(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", (text or "").strip())
    if not match:
        raise SchedulerError("时间格式应为 HH:MM。")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise SchedulerError("时间超出有效范围。")
    return hour, minute


def _start_boundary(hour: int, minute: int) -> str:
    now = datetime.now()
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.strftime("%Y-%m-%dT%H:%M:%S")


def build_wake_task_xml(
    entries,
    executable: str,
    workdir: str,
    wake_to_run: bool = True,
    launch_args: str = "",
) -> str:
    """Build the hidden wake-up task for the local plan dispatcher.

    The task only starts GardenPilot in the tray.  It deliberately carries no
    ``--tasks`` list: plan cards are read from config/schedule_plans.json every
    time, so editing a card never leaves a stale flow behind in Task Scheduler.
    ``entries`` are the daily "HH:MM" start times of the enabled plans.
    ``WakeToRun`` lets Windows wake the PC from sleep/hibernate; a full
    shutdown (S5) cannot be started by a wake timer.  ``launch_args`` carries
    the script path when running from source (pythonw needs garden_app.py).
    """
    wake_flag = "true" if wake_to_run else "false"
    arguments = f"{launch_args} --background".strip()
    seen: set[str] = set()
    triggers: list[str] = []
    for time_text in entries:
        try:
            hour, minute = _parse_time(str(time_text))
        except SchedulerError:
            continue
        token = f"{hour:02d}:{minute:02d}"
        if token in seen:
            continue
        seen.add(token)
        boundary = _start_boundary(hour, minute)
        triggers.append(
            "    <CalendarTrigger>"
            f"<StartBoundary>{boundary}</StartBoundary>"
            "<Enabled>true</Enabled>"
            "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
            "</CalendarTrigger>"
        )
    if not triggers:
        raise SchedulerError("没有可用的计划启动时间。")
    trigger_xml = "\n".join(triggers)
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>GardenPilot</Author>
    <Description>GardenPilot 计划唤醒：只启动后台程序，具体任务由程序内计划决定</Description>
  </RegistrationInfo>
  <Triggers>
{trigger_xml}
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>{{run_level}}</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>{wake_flag}</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(executable)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(workdir)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


class TaskScheduler:
    """Thin wrapper around the Windows Task Scheduler COM service."""

    def __init__(self) -> None:
        self._service = None

    def _connect(self):
        if self._service is not None:
            return self._service
        try:
            import win32com.client

            service = win32com.client.Dispatch("Schedule.Service")
            service.Connect()
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise SchedulerError(f"无法连接 Windows 任务计划程序：{exc}") from exc
        self._service = service
        return service

    def _folder(self):
        service = self._connect()
        root = service.GetFolder("\\")
        try:
            return root.GetFolder("GardenPilot")
        except Exception:
            return None

    def _ensure_folder(self):
        folder = self._folder()
        if folder is not None:
            return folder
        try:
            return self._connect().GetFolder("\\").CreateFolder("GardenPilot", None)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise SchedulerError(f"创建计划任务文件夹失败：{exc}") from exc

    def available(self) -> bool:
        try:
            self._connect()
            return True
        except SchedulerError:
            return False

    def list(self) -> list[ScheduledTask]:
        folder = self._folder()
        if folder is None:
            return []
        rows: list[ScheduledTask] = []
        try:
            tasks = folder.GetTasks(1)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise SchedulerError(f"读取计划任务失败：{exc}") from exc
        for index in range(1, tasks.Count + 1):
            try:
                task = tasks.Item(index)
                if str(task.Name) in (AUTOSTART_TASK_NAME, WAKE_TASK_NAME):
                    continue
                definition = task.Definition
                action = definition.Actions.Item(1) if definition.Actions.Count else None
                arguments = str(getattr(action, "Arguments", "") or "")
                match = re.search(r"--tasks\s+([\w,]+)", arguments)
                keys = tuple(key for key in (match.group(1).split(",") if match else []) if key)
                trigger = definition.Triggers.Item(1) if definition.Triggers.Count else None
                time_text, repeat_text = self._describe_trigger(trigger)
                timeout_text = str(getattr(definition.Settings, "ExecutionTimeLimit", "") or "")
                timeout_match = re.search(r"PT(\d+)H", timeout_text)
                timeout_hours = int(timeout_match.group(1)) if timeout_match else 0
                rows.append(
                    ScheduledTask(
                        name=str(task.Name),
                        enabled=bool(task.Enabled),
                        status=STATE_NAMES.get(int(task.State), "未知"),
                        next_run=self._format_next_run(task.NextRunTime),
                        time_text=time_text,
                        repeat_text=repeat_text,
                        task_keys=keys,
                        command=str(getattr(action, "Path", "") or ""),
                        exit_after=" -e" in f" {arguments}",
                        wait_previous="--wait-prev" in arguments,
                        timeout_hours=timeout_hours,
                    )
                )
            except Exception:  # noqa: BLE001 - skip tasks we cannot parse
                continue
        return sorted(rows, key=lambda row: (row.time_text, row.name))

    def sync_wake_task(self, entries, enabled: bool = True, wake_to_run: bool = True) -> bool:
        """Create or remove the hidden wake-up task.

        Returns True when the task matches the requested trigger set.  Callers
        should keep legacy trigger tasks enabled when this returns False so a
        missing administrator token cannot silently stop all schedules.
        ``wake_to_run`` enables WakeToRun so the task also wakes the PC from
        sleep/hibernate.
        """
        if not enabled or not entries:
            return self.delete_wake_task()
        executable, leading, workdir = launch_parts()
        template = build_wake_task_xml(
            entries,
            executable,
            workdir,
            wake_to_run=wake_to_run,
            launch_args=leading,
        )
        folder = self._ensure_folder()
        last_error = None
        # The wake task must start GardenPilot with the same privileges as the
        # game, otherwise WGC capture and input will silently fail.
        for run_level in ("HighestAvailable",):
            xml = template.format(run_level=run_level)
            try:
                folder.RegisterTask(
                    WAKE_TASK_NAME,
                    xml,
                    TASK_CREATE_OR_UPDATE,
                    None,
                    None,
                    TASK_LOGON_INTERACTIVE_TOKEN,
                )
                return True
            except Exception as exc:  # noqa: BLE001 - tried again below
                last_error = exc
        raise SchedulerError(_friendly("创建计划唤醒任务", last_error)) from last_error

    def delete_wake_task(self) -> bool:
        folder = self._folder()
        if folder is None:
            return True
        try:
            folder.DeleteTask(WAKE_TASK_NAME, 0)
            return True
        except Exception:
            return not self.has_task(WAKE_TASK_NAME)

    def cleanup_legacy_plan_tasks(self) -> list[str]:
        """Remove old per-plan Windows triggers left by earlier versions.

        The wake task replaces them, so they are deleted.  If Windows refuses
        deletion, an enabled task is disabled as a fallback and reported.
        """
        service = self._connect()
        folders: list[tuple[str, object]] = [("\\", service.GetFolder("\\"))]
        plan_folder = self._folder()
        if plan_folder is not None:
            folders.append((FOLDER_PATH, plan_folder))
        cleaned: list[str] = []
        seen: set[str] = set()
        for folder_path, folder in folders:
            try:
                tasks = folder.GetTasks(1)
            except Exception:
                continue
            for index in range(1, tasks.Count + 1):
                try:
                    task = tasks.Item(index)
                    name = str(task.Name)
                    full_path = folder_path.rstrip("\\") + "\\" + name
                    if full_path in seen:
                        continue
                    seen.add(full_path)
                    if folder_path == FOLDER_PATH and name in (
                        AUTOSTART_TASK_NAME,
                        WAKE_TASK_NAME,
                    ):
                        continue
                    if folder_path != FOLDER_PATH and not self._is_gardenpilot_task(task):
                        continue
                    try:
                        folder.DeleteTask(name, 0)
                    except Exception:
                        if bool(task.Enabled):
                            task.Enabled = False
                        else:
                            continue
                    cleaned.append(full_path)
                except Exception:
                    continue
        return cleaned

    @staticmethod
    def _is_gardenpilot_task(task) -> bool:
        """Match tasks outside the app folder by their GardenPilot action."""
        try:
            actions = task.Definition.Actions
        except Exception:
            return False
        for index in range(1, actions.Count + 1):
            try:
                action = actions.Item(index)
                text = (
                    str(getattr(action, "Path", "") or "")
                    + " "
                    + str(getattr(action, "Arguments", "") or "")
                ).lower()
            except Exception:
                continue
            if "garden_app.py" in text or "gardenpilot" in text:
                return True
        return False

    @staticmethod
    def _describe_trigger(trigger) -> tuple[str, str]:
        if trigger is None:
            return "--:--", "未配置"
        boundary = str(getattr(trigger, "StartBoundary", "") or "")
        match = re.search(r"T(\d{2}):(\d{2})", boundary)
        time_text = f"{match.group(1)}:{match.group(2)}" if match else "--:--"
        trigger_type = int(getattr(trigger, "Type", 0))
        if trigger_type == 2:
            return time_text, "每天"
        if trigger_type == 3:
            bits = int(getattr(trigger, "DaysOfWeek", 0) or 0)
            days = [WEEKDAY_NAMES[i] for i, bit in enumerate(WEEKDAY_BITS) if bits & bit]
            return time_text, "每周 " + ("、".join(days) if days else "")
        return time_text, "自定义"

    @staticmethod
    def _format_next_run(value) -> str:
        if value is None:
            return "—"
        try:
            if getattr(value, "year", 0) < 1900:
                return "—"
            return value.strftime("%m-%d %H:%M")
        except Exception:
            return str(value)

    def delete(self, name: str) -> None:
        folder = self._folder()
        if folder is None:
            raise SchedulerError("计划任务文件夹不存在。")
        try:
            folder.DeleteTask(name, 0)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise SchedulerError(_friendly("删除计划任务", exc)) from exc

    def set_enabled(self, name: str, enabled: bool) -> None:
        folder = self._folder()
        if folder is None:
            raise SchedulerError("计划任务文件夹不存在。")
        try:
            task = folder.GetTask(name)
            task.Enabled = bool(enabled)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            raise SchedulerError(_friendly("更新计划任务状态", exc)) from exc

    def has_task(self, name: str) -> bool:
        folder = self._folder()
        if folder is None:
            return False
        try:
            folder.GetTask(name)
            return True
        except Exception:
            return False

    def remove_logon_task(self, name: str = AUTOSTART_TASK_NAME) -> None:
        folder = self._folder()
        if folder is None:
            return
        try:
            folder.DeleteTask(name, 0)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            try:
                if not self.has_task(name):
                    return
            except Exception:
                pass
            raise SchedulerError(_friendly("关闭开机自启", exc)) from exc

    def ensure_logon_task(self) -> None:
        """已开启自启时，仅迁移本程序旧版生成的托盘登录任务。"""
        folder = self._folder()
        try:
            task = folder.GetTask(AUTOSTART_TASK_NAME) if folder is not None else None
        except Exception:
            task = None
        if task is not None:
            actions = task.Definition.Actions
            if actions.Count != 1 or not task.Enabled:
                return
            action = actions.Item(1)
            executable, _, _ = launch_parts()
            if (Path(action.Path) != Path(executable)
                    or str(action.Arguments).strip() != background_arguments()):
                return
        self.create_logon_task()

    def create_logon_task(
        self,
        name: str = AUTOSTART_TASK_NAME,
        arguments: str | None = None,
    ) -> None:
        executable, leading, workdir = launch_parts()
        if arguments is None:
            arguments = leading
        template = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>GardenPilot</Author>
    <Description>GardenPilot 登录后自动显示主窗口</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT20S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>{{run_level}}</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(executable)}</Command>
      <Arguments>{escape(arguments)}</Arguments>
      <WorkingDirectory>{escape(workdir)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
        folder = self._ensure_folder()
        last_error = None
        # Autostart must run with the same privilege as the game; a limited
        # task would start GardenPilot but WGC/input would not work.
        for run_level in ("HighestAvailable",):
            xml = template.format(run_level=run_level)
            try:
                folder.RegisterTask(
                    name,
                    xml,
                    TASK_CREATE_OR_UPDATE,
                    None,
                    None,
                    TASK_LOGON_INTERACTIVE_TOKEN,
                )
                return
            except Exception as exc:  # noqa: BLE001 - tried again below
                last_error = exc
        raise SchedulerError(_friendly("创建开机自启", last_error)) from last_error
