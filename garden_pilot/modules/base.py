"""内置游戏模块的共享接口。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable

from ..games import GameProfile
from ..task_spec import TaskSpec


@dataclass(frozen=True)
class SettingField:
    """模块设置字段声明：通用页面据此自动生成设置表单并读写 config/<game>.json。"""

    key: str
    label: str
    kind: str = "bool"  # bool | int | float | text | choice
    default: object = None
    hint: str = ""
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    choices: tuple[tuple[str, str], ...] = ()  # (显示名, 取值)


def resolve_task_factory(factory):
    """把 ``TaskSpec.factory``（可调用对象或 "包.模块:类名" 字符串）解析为任务类。"""
    if factory is None:
        return None
    if callable(factory):
        return factory
    text = str(factory).strip()
    module_name, separator, attribute = text.partition(":")
    if not separator:
        module_name, _dot, attribute = text.rpartition(".")
    if not module_name or not attribute:
        raise ValueError(f"无效的任务工厂路径：{factory!r}")
    import importlib

    return getattr(importlib.import_module(module_name), attribute)


def _coerce_setting(value, field: SettingField):
    kind = str(field.kind or "text")
    try:
        if kind == "bool":
            return bool(value)
        if kind == "int":
            number = int(value)
            if field.minimum is not None:
                number = max(int(field.minimum), number)
            if field.maximum is not None:
                number = min(int(field.maximum), number)
            return number
        if kind == "float":
            number = float(value)
            if field.minimum is not None:
                number = max(float(field.minimum), number)
            if field.maximum is not None:
                number = min(float(field.maximum), number)
            return number
        if kind == "choice":
            choices = {str(item[1]) for item in field.choices}
            text = str(value)
            if choices and text not in choices:
                return field.default
            return text
        return str(value)
    except (TypeError, ValueError):
        return field.default


@dataclass
class RunContext:
    """Everything a task implementation needs from the launcher."""

    game: GameProfile
    capture: object
    input: object
    ocr: object | None = None
    templates: object | None = None
    on_log: Callable[[str], None] | None = None
    on_status: Callable[[str], None] | None = None
    on_frame: Callable[[object], None] | None = None
    stop_check: Callable[[], bool] | None = None


class BaseGameModule:
    """游戏模块的可选能力默认实现。

    各游戏模块继承本类并声明自己的元数据与钩子：计划末尾排序 ``schedule_last``、
    每日入口 ``daily_entry()``、每日归并子任务 ``daily_group_keys()``、
    页面 ``build_page()`` 等。共享层（计划、报告、导航、HUD、运行器）只查询
    这些接口，不再判断具体游戏 key；未声明的能力使用这里的默认值。
    """

    key: str = ""
    profile: GameProfile
    # 模块自己管理游戏会话（例如云游戏），通用运行器不去找游戏窗口。
    owns_game_session: bool = False
    # 计划页中的固定行："client"（客户端行）或 "cloud"（云游戏行）。
    schedule_last: bool = False
    plan_lane: str = "client"  # 兼容旧插件，不参与调度
    # 运行前需要把窗口调整到档案里的基准尺寸。
    keeps_window_size: bool = False
    # 是否支持 Windows 子会话运行（游戏库卡片的「运行位置」下拉框据此提供子会话选项）。
    supports_child_session: bool = True
    # 没有窗口时允许由窗口启动器自动拉起（例如异环启动器）。
    launchable_without_window: bool = False
    # 窗口已存在时也先交给启动器检查一次（例如确认游戏更新 / 停在标题界面）。
    launch_checks_existing_window: bool = False
    # 托盘菜单是否提供「运行<每日模块>」快捷入口。
    tray_enabled: bool = False
    # 该模块离线自检套件（模块路径，提供 run()）；空字符串表示没有。
    selftest_path: str = ""

    # ------------------------------------------------------------ 必需接口
    def task_specs(self) -> tuple[TaskSpec, ...]:
        raise NotImplementedError

    def build_task(self, key: str, ctx: RunContext):
        raise NotImplementedError

    # ------------------------------------------------------------ 可选接口
    def test_specs(self):
        """测试页的单项测试声明（``TestSpec`` 元组）；默认没有。"""
        return ()

    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]:
        return ()

    def close_session(self, on_log: Callable[[str], None]) -> bool:
        return True

    def task_spec(self, key: str):
        """按任务 key 查找本模块的 TaskSpec；找不到返回 None。"""
        for spec in self.task_specs():
            if spec.key == key:
                return spec
        return None

    def task_class(self, key: str):
        """解析任务 key 对应的任务类（``TaskSpec.factory``）；未声明返回 None。"""
        spec = self.task_spec(key)
        if spec is None or spec.factory is None:
            return None
        return resolve_task_factory(spec.factory)

    # -------------------------------------------------------------- 每日入口
    def validate_run_settings(self) -> None:
        """启动前核对持久化设置，未创建配置的游戏可采用初始值。"""

    def daily_entry(self) -> str:
        """该游戏的每日计划模块 key；没有每日模块时返回空字符串。"""
        entries = self.schedule_modules()
        return entries[0][0] if entries else ""

    def daily_label(self) -> str:
        """每日模块的显示名（计划名、通知、报告、收获印章、HUD 折叠使用）。"""
        entry = self.daily_entry()
        for key, label, _description in self.schedule_modules():
            if key == entry:
                return label
        for spec in self.task_specs():
            if spec.key == entry:
                return spec.name
        return entry

    def daily_task_keys(self) -> frozenset[str]:
        """参与每日完成报告与今日收获的入口任务 key。"""
        entry = self.daily_entry()
        return frozenset({entry}) if entry else frozenset()

    def daily_group_keys(self) -> frozenset[str]:
        """显示时归并到每日模块名下的子任务 keys（默认只有每日入口自身）。"""
        return self.daily_task_keys()

    def defer_blocked(self, key: str, week: str, *, launch_failed=False) -> None:
        """需要独立重入的任务由模块记录待办。"""

    def allows_scheduled(self, key, now) -> bool:
        return True

    def pending_task(self) -> str:
        return ""

    def cancel_pending(self) -> None:
        """用户停止时撤销等待中的续做。"""

    daily_alias = ""

    def daily_actions(self) -> list[str]:
        key = self.daily_entry()
        return [key, *self.daily_expansion(key)]

    def daily_expansion(self, key: str) -> list[str]:
        """计划编译时每日入口附带执行的子任务 keys（例如异环的附加任务配置）。"""
        return []

    def collapses_daily_labels(self) -> bool:
        """每日入口在报告/通知里是否把子任务归并成一个名字。"""
        entry = self.daily_entry()
        return bool(entry and (self.daily_group_keys() - {entry}))

    def hoists_daily_label(self) -> bool:
        """通知/报告把该模块的每日标签前置（历史口径：每日标签排在最前）。"""
        return False

    # -------------------------------------------------------------- 运行时钩子
    def prepare_run(self, keys: list[str], *, auto: bool = False) -> None:
        """每次运行前的模块钩子。单次运行的选项由任务实例保存。"""
        return None

    def start_daily(self, window) -> bool:
        """托盘等入口触发的「运行<每日模块>」；返回是否已开始。默认不支持。"""
        return False

    def diagnostics(self) -> list:
        """模块自己的诊断项（``diagnostics.CheckResult`` 列表）；默认无。"""
        return []

    def close_note(self) -> str:
        """退出前关闭游戏时附加在提示里的说明（例如异环的「和启动器」）。"""
        return ""

    def close_after_run(self, on_log: Callable[[str], None]) -> bool:
        """一次运行成功后按需关闭游戏/启动器的收尾钩子；默认等同于 close_session。"""
        return bool(self.close_session(on_log))

    def capture_backend_warning(self, backend: str) -> str:
        """抓图后端不是首选时给用户的提醒。默认无提醒。"""
        return ""

    def prefer_wgc_capture(self, *, in_child_session: bool = False) -> bool:
        """是否优先使用 windows_capture 的 WGC 后端；返回 False 时改用 PrintWindow。"""
        return True

    def load_templates(self, template_root, screen):
        """为一次运行构建该游戏的模板集（默认加载 ``<template_root>/<game key>``）。

        目录不存在或损坏时返回 None，由任务把它当作“缺少模板”处理；
        使用共享模板目录或额外缩放规则的游戏（例如鸣潮）可重写本方法。
        """
        from pathlib import Path

        from ..features import TemplateSet

        folder = Path(template_root) / self.key
        if not folder.is_dir():
            return None
        try:
            return TemplateSet(folder, screen=screen)
        except Exception:  # noqa: BLE001 - a broken template folder must not block OCR tasks
            return None

    # ------------------------------------------------------------ 设置表单
    def settings_path(self) -> Path:
        """模块设置文件：``config/<game key>.json``。"""
        from ..paths import CONFIG_DIR

        return Path(CONFIG_DIR) / f"{self.key}.json"

    def settings_schema(self) -> tuple[SettingField, ...]:
        """模块设置字段声明；声明后通用页面会生成设置表单并自动读写配置文件。"""
        return ()

    def default_settings(self) -> dict:
        return {field.key: field.default for field in self.settings_schema()}

    def load_settings(self) -> dict:
        values = self.default_settings()
        try:
            raw = json.loads(Path(self.settings_path()).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for field in self.settings_schema():
                if field.key in raw:
                    values[field.key] = _coerce_setting(raw[field.key], field)
        return values

    def save_settings(self, values: dict) -> None:
        fields = {field.key: field for field in self.settings_schema()}
        payload = self.default_settings()
        for key, value in dict(values or {}).items():
            name = str(key)
            if fields:
                if name not in fields:
                    continue
                payload[name] = _coerce_setting(value, fields[name])
            else:
                payload[name] = value
        path = Path(self.settings_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def sync_page_settings(self, window) -> None:
        """把页面上尚未保存的设置写回配置文件（创建计划前调用）。默认无操作。"""
        return None

    # ------------------------------------------------------------ 步骤执行器
    def daily_complete(self, window, keys):
        """手动运行前的每日进度检查。

        今日全部步骤已完成时由模块刷新页面状态并返回 ``(提示文字, 页面目标)``，
        窗口据此提示并跳过启动；未全部完成返回 None。
        """
        return None

    def engine_executor(self, window, keys):
        """为 ``kind="engine"`` 的计划步骤返回执行器（``orchestration.steps.StepExecutor``）。

        没有引擎步骤的模块返回 None；有引擎的模块返回的执行器负责启动后台引擎、
        同步自己的页面 UI 与日志，并向共享层发 log/status/finished/closed 信号。
        """
        return None

    def prepare_child_launch(self, on_log, cancelled) -> None:
        """宿主机已取得派发权，子会话尚未收到启动命令。默认不操作主桌面。"""

    def launch_executor(self, window, keys):
        """窗口缺失时用于自动拉起游戏的执行器；不支持自动启动时返回 None。"""
        return None

    # ------------------------------------------------------------------ 页面
    def build_page(self, window):
        """返回该游戏的自定义页面；返回 None 时由通用分段页 GenericGamePage 生成。"""
        return None

    def primary_board(self, page):
        """页面中代表该游戏的主任务板。"""
        board = getattr(page, "primary_board", None)
        if board is not None:
            return board
        panels = getattr(page, "panels", None) or []
        return panels[0] if panels else None

    def board_for_keys(self, page, keys):
        """按任务 keys 选择要显示/操作的任务板；默认用主任务板。"""
        return self.primary_board(page)

    def show_tab_for_board(self, page, board) -> None:
        """切换到包含 board 的分段页签。"""
        panels = getattr(page, "panels", None) or []
        show = getattr(page, "show_tab", None)
        if callable(show) and board in panels:
            show(panels.index(board))

    def show_daily_tab(self, page) -> None:
        """切到页面的每日任务分段（每日引擎步骤启动前调用）。"""
        self.show_tab_for_board(page, getattr(page, "daily", None))

    def start_hotkey(self, window, page) -> None:
        """全局快捷键启动入口：默认启动页面主任务板的已选任务。"""
        window._hotkey_start_board(self.primary_board(page))

    # -------------------------------------------------------------- 打包清单
    def bundle_dirs(self) -> tuple[tuple[str, str], ...]:
        """PyInstaller datas 条目：``(相对 garden_pilot 的源码目录, 包内目标目录)``。"""
        return ()

    def bundle_hidden_imports(self) -> tuple[str, ...]:
        """延迟导入或引擎子进程需要、PyInstaller 静态分析不到的模块。"""
        return ()

    def bundle_collect_packages(self) -> tuple[str, ...]:
        """需要用 ``collect_all`` 收集的随附包名（例如 vendor 引擎）。"""
        return ()

    def bundle_pathex(self) -> tuple[str, ...]:
        """需要加入 ``sys.path`` / ``pathex`` 的相对目录（随附包的源码根）。"""
        return ()


class ModuleInfo(Protocol):
    key: str
    profile: GameProfile


@runtime_checkable
class TaskCatalog(ModuleInfo, Protocol):
    schedule_last: bool
    daily_alias: str
    plan_lane: str

    def task_specs(self) -> tuple[TaskSpec, ...]: ...
    def task_spec(self, key: str): ...
    def task_class(self, key: str): ...
    def test_specs(self): ...
    def schedule_modules(self) -> tuple[tuple[str, str, str], ...]: ...
    def daily_entry(self) -> str: ...
    def daily_label(self) -> str: ...
    def daily_task_keys(self) -> frozenset[str]: ...
    def daily_group_keys(self) -> frozenset[str]: ...
    def daily_actions(self) -> list[str]: ...
    def daily_expansion(self, key: str) -> list[str]: ...
    def collapses_daily_labels(self) -> bool: ...
    def hoists_daily_label(self) -> bool: ...
    def defer_blocked(self, key: str, week: str, *, launch_failed=False) -> None: ...
    def allows_scheduled(self, key, now) -> bool: ...
    def pending_task(self) -> str: ...
    def cancel_pending(self) -> None: ...


@runtime_checkable
class ExecutionModule(ModuleInfo, Protocol):
    owns_game_session: bool
    keeps_window_size: bool
    supports_child_session: bool
    launch_checks_existing_window: bool
    launchable_without_window: bool

    def build_task(self, key: str, ctx: RunContext): ...
    def prepare_run(self, keys: list[str], *, auto: bool = False) -> None: ...
    def prepare_child_launch(self, on_log, cancelled) -> None: ...
    def launch_executor(self, window, keys): ...
    def engine_executor(self, window, keys): ...
    def close_session(self, on_log: Callable[[str], None]) -> bool: ...
    def close_after_run(self, on_log: Callable[[str], None]) -> bool: ...
    def close_note(self) -> str: ...
    def load_templates(self, template_root, screen): ...
    def capture_backend_warning(self, backend: str) -> str: ...
    def prefer_wgc_capture(self, *, in_child_session: bool = False) -> bool: ...


@runtime_checkable
class PageModule(ModuleInfo, Protocol):
    tray_enabled: bool

    def settings_path(self) -> Path: ...
    def settings_schema(self) -> tuple[SettingField, ...]: ...
    def default_settings(self) -> dict: ...
    def load_settings(self) -> dict: ...
    def save_settings(self, values: dict) -> None: ...
    def sync_page_settings(self, window) -> None: ...
    def build_page(self, window): ...
    def primary_board(self, page): ...
    def board_for_keys(self, page, keys): ...
    def show_tab_for_board(self, page, board) -> None: ...
    def show_daily_tab(self, page) -> None: ...
    def start_hotkey(self, window, page) -> None: ...
    def start_daily(self, window) -> bool: ...


@runtime_checkable
class BundleModule(Protocol):
    def bundle_dirs(self) -> tuple[tuple[str, str], ...]: ...
    def bundle_hidden_imports(self) -> tuple[str, ...]: ...
    def bundle_collect_packages(self) -> tuple[str, ...]: ...
    def bundle_pathex(self) -> tuple[str, ...]: ...


@runtime_checkable
class DiagnosticModule(ModuleInfo, Protocol):
    selftest_path: str

    def diagnostics(self) -> list: ...


@runtime_checkable
class GameModule(TaskCatalog, ExecutionModule, PageModule, BundleModule, DiagnosticModule, Protocol):
    """内置模块完整契约。调用方可以仅依赖所需能力。"""
