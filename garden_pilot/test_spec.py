"""测试页的单项测试声明。

``TestSpec`` 描述测试页里的一项「不跑完整流程」的单项测试：它属于哪个游戏、
消耗什么资源（或明确标注不消耗）、由现成任务还是专用执行器运行。各游戏模块通过
``BaseGameModule.test_specs()`` 声明自己的条目，共享层只读取声明，不按游戏名分支。
本模块保持轻量，不导入任务实现或 GUI。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TestSpec:
    key: str
    game: str
    name: str
    description: str = ""
    # 资源口径：明确写出本次测试不会消耗的资源，例如「不消耗体力」「不消耗精力」。
    resource: str = ""
    # 已有任务 key（走普通任务构建，例如 sp_estate / ap_claim_daily）。
    task_key: str = ""
    # 专用测试执行器：可调用对象或 "包.模块:函数名"。签名见 test_center.run_test_spec。
    runner: object = None
    # 这次测试通过时应看到的结果，显示在按钮旁，便于对照日志。
    expect: str = ""
    # 是否把事件短片/关键帧写入报告目录（默认开启；只读且瞬间完成的测试可关闭）。
    record_clips: bool = True
    # 同游戏内的显示顺序。
    order: int = 100
    # 测试前是否需要游戏窗口（False 时仍由执行器自行处理启动/提示）。
    needs_window: bool = True


def resolve_test_runner(spec: TestSpec):
    """把 ``TestSpec.runner``（字符串路径或可调用对象）解析为函数。"""
    runner = spec.runner
    if runner is None:
        return None
    if callable(runner):
        return runner
    text = str(runner).strip()
    module_name, separator, attribute = text.partition(":")
    if not separator:
        module_name, _dot, attribute = text.rpartition(".")
    if not module_name or not attribute:
        raise ValueError(f"无效的测试执行器路径：{runner!r}")
    import importlib

    return getattr(importlib.import_module(module_name), attribute)
