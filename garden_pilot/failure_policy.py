"""失败分类与确定性恢复建议。

把任务/引擎抛出的错误文本归入有限类别，给出「下一步该做什么、是否继续当前游戏、
是否适合交给修复 agent」的稳定结论。规则是纯函数、可离线测试；运行报告、通知和
修复证据包都使用同一份分类结果，不再从日志句子里临时猜。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class FailureDecision:
    category: str
    label: str
    next_step: str
    retryable: bool = False
    needs_agent: bool = False
    notify_human: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


# (类别, 中文标签, 正则, 下一步动作, 可重试, 适合交给修复 agent, 需要通知人)
# 顺序即优先级：先匹配停止/待核验，再匹配资源与配置，最后才是环境与通用异常。
_RULES: tuple[tuple[str, str, str, str, bool, bool, bool], ...] = (
    (
        "cancelled",
        "用户停止",
        r"用户停止|用户取消|StopRequested|^已停止$|^已取消$|^stopped$",
        "无需处理；如需继续请手动重新运行本项",
        False,
        False,
        False,
    ),
    (
        "uncertain",
        "待核验",
        r"待核验|结果不明|未确认返回|未确认可继续|未确认领取|未确认交付|uncertain|not_returned|unconfirmed",
        "先核对资源余额与提交回执，确认安全前不要重放同一动作",
        False,
        False,
        True,
    ),
    (
        "resource",
        "资源不足",
        r"体力不足|精力不足|行程不足|活力不足|活力为 0|余额不足|无可领|未授权|不允许消耗|预算不足"
        r"|低于单场|未选择委托类型|无需挑战|未能确认.*体力|入场前未确认精力|精力或授权不足|Insufficient|未支付",
        "资源不足或无可用次数属于正常结束；补足前不要重复尝试本项",
        False,
        False,
        False,
    ),
    (
        "config",
        "配置/入口",
        r"未选择|未配置|未设置|请先选择|缺少.*配置|配置不完整|配置已失效|目标已失效|未启用任何|请选择分类和副本",
        "检查本项对应的设置页与配置后重跑本项",
        False,
        False,
        True,
    ),
    (
        "launch",
        "启动/更新",
        r"启动器|游戏更新|需要更新|更新中|未登录|登录失败|需要登录|启动失败|未就绪",
        "先确认启动器已登录、更新完成并能手动进入游戏，再重跑本项",
        True,
        False,
        True,
    ),
    (
        "environment",
        "窗口/前台",
        r"未找到.*窗口|窗口.*(关闭|消失|最小化|变化|失效)|游戏窗口|截图失败|InputFocusError|失焦|前台|焦点"
        r"|管理员|UIPI|目标窗口|窗口绑定|没有找到.*窗口|未连接游戏窗口|未取得画面|子会话运行器连接已关闭",
        "确认游戏窗口存在、未最小化且可置前（必要时以管理员运行 GardenPilot）后重跑本项",
        True,
        False,
        True,
    ),
    (
        "manual",
        "手动接管",
        r"检测到手动按键|手动按键或鼠标|用户接管|用户手动",
        "检测到手动按键或鼠标后已安全停止，未继续输入；若非本人操作，请检查键盘鼠标是否被占用后重跑本项",
        True,
        False,
        True,
    ),
    (
        "network",
        "网络/服务器",
        r"断线|重连|网络|连接.*(失败|超时|断开)|服务器|connection|ConnectionError",
        "等待网络或游戏服务器恢复后重跑本项",
        True,
        False,
        True,
    ),
    (
        "timeout",
        "超时",
        r"超时|timeout|timed out|TimeoutError|达到活动总超时",
        "查看失败前画面与日志；若画面停在已知页面可单步重试本项",
        True,
        False,
        False,
    ),
    (
        "recognition",
        "识别/模板",
        r"识别|模板|未匹配|匹配失败|未找到奖励|PageNotFound|Unknown page|Failed to get|Could not read|Could not verify"
        r"|Could not open|未读清|ocr|OCR|置信|未确认.*(页面|按钮|标题|编队页|历练入口)|未取得连续一致的页面证据"
        r"|点击前地产状态已变化",
        "用离线回放核对该失败帧，修正模板/阈值或定位步骤后再实机复验",
        True,
        True,
        False,
    ),
    (
        "code",
        "程序异常",
        r"KeyError|AttributeError|TypeError|ValueError|IndexError|NameError|ImportError|Traceback"
        r"|name '[^']*' is not defined|cannot import name|unexpected keyword|object has no attribute|NoneType"
        r"|UnboundLocalError|cannot access local variable",
        "把报告证据包交给修复 agent，修正后跑自检、离线回放，再只复验失败的单步",
        False,
        True,
        True,
    ),
)


def classify_failure(
    message: str,
    *,
    safe: bool | None = None,
    task_key: str = "",
    outcome: str = "failed",
    stopped: bool = False,
) -> FailureDecision:
    """把一条失败/停止信息归入稳定类别，返回下一步建议。"""
    text = str(message or "").strip()
    key = str(task_key or "")
    if stopped or outcome == "stopped":
        rule = _RULES[0]
    elif outcome == "uncertain":
        rule = _RULES[1]
    else:
        rule = None
        for candidate in _RULES:
            if re.search(candidate[2], text, re.IGNORECASE):
                rule = candidate
                break
    if rule is None:
        rule = (
            "unknown",
            "未知",
            r"",
            "保存报告中的画面、短片与日志证据包，人工确认后可用修复 agent 分析",
            True,
            True,
            True,
        )
    category, label, _pattern, next_step, retryable, needs_agent, notify = rule
    # 明确「已安全返回」的识别类失败可以继续后面的独立任务；不覆盖调用方的安全结论。
    if safe is True and category in ("resource", "config"):
        next_step = next_step + "（已安全返回，可继续独立的附加任务）"
    return FailureDecision(
        category=category,
        label=label,
        next_step=next_step,
        retryable=bool(retryable and not (safe is False and category == "environment")),
        needs_agent=bool(needs_agent),
        notify_human=bool(notify),
    )


def primary_failure(results) -> dict | None:
    """优先显示待核验的提交，其他失败保持执行顺序，包括嵌套子步骤。"""
    from .results import UNRESOLVED

    def walk(rows):
        for row in rows or ():
            if isinstance(row, dict):
                yield row
                if isinstance(row.get("steps"), (list, tuple)):
                    yield from walk(row["steps"])

    first = blocked = None
    for row in walk(results):
        state = row.get("outcome")
        if isinstance(state, str) and state in UNRESOLVED:
            message = str(row.get("error") or row.get("evidence") or "")
            category = row.get("failure_class")
            if category and not (state == "uncertain" and category != "uncertain"):
                failure = {
                    "category": str(category),
                    "recovery": str(row.get("recovery") or row.get("action") or ""),
                    "needs_agent": bool(row.get("needs_agent")),
                    "retryable": row.get("retryable"),
                }
            else:
                failure = classify_failure(message, safe=row.get("safe"), task_key=row.get("key"),
                                           outcome=state).as_dict()
            failure.update(source=str(row.get("name") or ""), message=message[:400])
            if state == "blocked":
                # 后续任务未执行，其受阻原因不能覆盖前面的失败或真正待核验的提交。
                blocked = blocked or failure
                continue
            if failure["category"] == "uncertain":
                return failure
            first = first or failure
    return first or blocked


def engine_step_rows(
    task_key: str,
    task_name: str,
    game: str,
    info: dict,
    *,
    started=None,
) -> list[dict]:
    """把引擎返回的逐项信息转换为统一的逐项结果行（不改变主任务行）。"""
    from .results import result

    rows: list[dict] = []
    data = info if isinstance(info, dict) else {}
    seen: set[str] = set()
    status = data.get("执行结果")
    if isinstance(status, dict):
        failed = {str(name) for state in ("failed", "aborted") for name in status.get(state) or ()}
        for state, outcome in (
            ("success", "success"),
            ("failed", "failed"),
            ("aborted", "failed"),
            ("skipped", "empty"),
        ):
            for name in status.get(state) or ():
                label = str(name)
                if not label or label in seen or (state == "success" and label in failed):
                    continue
                seen.add(label)
                detail = str(data.get(f"结果 · {label}") or "")
                if not detail:
                    detail = "已完成" if outcome == "success" else str(state)
                rows.append(
                    result(
                        f"{task_key}:step:{len(rows)}",
                        f"{task_name} · {label}",
                        outcome,
                        detail,
                        game=game,
                        started=started,
                    )
                )
    for key, value in data.items():
        label = str(key)
        if not label.startswith("结果 · "):
            continue
        step = label[len("结果 · ") :].strip()
        if not step or step in seen or ("本项结果行" in data and step not in data["本项结果行"]):
            continue
        text = str(value or "").strip()
        recorded = data.get("分项结果", {}).get(step)
        if recorded in ("success", "empty", "failed", "uncertain"):
            outcome = recorded
        elif step in data.get("待核验分项", ()):
            outcome = "uncertain"
        elif text.startswith("已完成") or text.startswith("此前已完成"):
            outcome = "success"
        elif text.startswith("已跳过") and ("待核验" in text or "只锁定" in text):
            outcome = "uncertain"
        elif text.startswith("已跳过") or text.startswith("未启用") or text.startswith("无可"):
            outcome = "empty"
        elif text.startswith("待核验") or (
            "待核验" in text or "未确认" in text or "结果不明" in text
        ) and "失败" not in text:
            outcome = "uncertain"
        elif any(word in text for word in ("失败", "未完成", "错误", "未确认返回")):
            outcome = "failed"
        elif "完成" in text:
            outcome = "success"
        else:
            outcome = "failed"
        rows.append(
            result(
                f"{task_key}:step:{len(rows)}",
                f"{task_name} · {step}",
                outcome,
                text,
                game=game,
                started=started,
            )
        )
    return rows
