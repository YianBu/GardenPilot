"""白银之城（SP）· 内置引擎运行桥接。

把 ``config/sp.json`` 的 GardenPilot 设置映射为上游「一键日常」/「咖啡工坊」
任务的配置键，绑定当前游戏窗口后在无窗口 ``gpcore`` 运行时里执行。
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Callable

from garden_pilot.runtime.engine import headless as headless_engine
from garden_pilot.runtime.engine.scope import engine_entry
from ..games import get_game
from ..orchestration.steps import LaunchWorker, LauncherStepExecutor
from ..window import ensure_game_window_size, find_game_window
from . import engine_config
from .settings import (
    COFFEE_AUTO_CLAIMS,
    TRAINING_OFF,
    TRAINING_AUTO_RATE,
    WEEKLY_REVIEW_COST,
    WEEKLY_REVIEW_DUNGEONS,
    WEEKLY_REVIEW_MAX_COUNT,
    WEEKLY_REVIEW_STAGE,
    SpSettings,
    hotel_reward_picks,
    load_settings,
    training_dungeon_valid,
)

_DAILY_FAILURE_HINTS = (
    "有模块失败",
    "结果待核验",
    "结果未确认",
    "未确认返回",
    "总超时",
    "未授权",
    "已有任务在运行",
    "部分完成",
)


def training_ready(settings: SpSettings) -> bool:
    """Whether 历练 can run: 勾了培养目标，或选了分类与副本。"""
    return bool(settings.training_by_goal or training_dungeon_valid(settings))


# 内置引擎（上游 v0.0.39+）的历练「全部消耗」计划：按进入任务时实读精力逐场核验扣费，
# 余额 ≥60 双倍、30–59 单倍、不足 30 停止（逐场按实读余额重新核对），即原「自动（按实时精力）」。
TRAINING_MODE_ALL = "全部消耗"
DAILY_FREE_REWARD_KEYS = {"reputation": "声望奖励", "achievement": "成就奖励"}
DAILY_EXTRA_MODULE_KEYS = {"estate": "城市地产", "mail": "邮件", "roam": "城中漫游/足迹", "detective": "侦探行令"}
# 引擎历练入场页精力下限（与 training_run.MIN_ENTRY 一致）：低于它不进入战斗，用于旅馆达标后的补跑。
TRAINING_MIN_ENTRY_KEY = "最低入场精力（0不用）"


def _training_all_plan(dungeon: str) -> str:
    import json

    return json.dumps([{"target": dungeon}], ensure_ascii=False, separators=(",", ":"))


def _daily_base_config(settings: SpSettings) -> dict:
    """一键日常：默认全部模块关闭，只开启本次模式对应的模块。"""
    return {
        "测试模式（不消耗精力）": False,
        "城市地产": False,
        "地产协助": False,
        "邮件": False,
        "声望奖励": False,
        "成就奖励": False,
        "城中漫游/足迹": False,
        "足迹自动补满": False,
        "补满可刷狼人": False,
        "补满可打旅馆": False,
        "补满可用空闲行程": False,
        "补满可用精力": False,
        "侦探行令": False,
        "每日送礼": False,
        "咖啡工坊": False,
        "速清空闲行程": False,
        "红藤秘弈": False,
        "自动刷狼人": False,
        "希尔伯特旅馆": False,
        "自动悬赏": False,
        "自动重案回顾": False,
        "保存执行报告": False,
        "总超时（秒）": int(settings.daily_timeout),
        "Exit After Task": False,
        "自动历练": False,
        "允许消耗精力领奖": False,
        "体力药上限（每次运行，0不用）": 0,
        "预留精力（0不预留）": 0,
        "跨任务共享预算": False,
        "共享精力上限": 0,
        "共享精力预留": 0,
        "共享空闲行程上限": 0,
        "共享空闲行程预留": 0,
        "重案回顾精力消耗": "未选择",
        "重案回顾阶段": "最高已解锁",
        "重案回顾自动一键装配": False,
        "_执行顺序": [],
        # 历练相关选项即使本次不跑历练也显式给出（与设置保持一致）。
        "按培养目标选副本": bool(settings.training_by_goal),
        "仅显示当前危情等级所需材料": bool(settings.training_goal_only),
        "左键长按普攻": bool(settings.combat_hold_attack),
        "右键格挡（时缓中央化解提示）": bool(settings.combat_parry),
        "Shift 闪避（时缓中央闪避提示）": bool(settings.combat_dodge),
    }


def daily_unified_config(
    settings: SpSettings,
    mode: str = "daily",
    *,
    test_mode: bool = False,
    min_entry_energy: int = 0,
) -> dict:
    """Build the upstream DailyUnifiedTask config for *mode*."""
    config = _daily_base_config(settings)
    if mode == "daily":
        # 每日主任务只跑体力刷本（历练；重案回顾是独立任务）；城市地产/邮件/声望奖励/成就奖励/漫游/侦探行令是
        # 每日任务后的附加任务，各自独立运行。
        wants_training = True
    else:
        which = mode.split(":", 1)[-1]
        if which in DAILY_EXTRA_MODULE_KEYS:
            config[DAILY_EXTRA_MODULE_KEYS[which]] = True
        elif which in DAILY_FREE_REWARD_KEYS:
            config[DAILY_FREE_REWARD_KEYS[which]] = True
        wants_training = which == "training"
    if (mode == "module:roam" and not test_mode and settings.roam_topup is True
            and "sp_roam" in settings.extra_tasks):
        use_energy = settings.roam_energy is True and training_dungeon_valid(settings)
        config.update({
            "足迹自动补满": True,
            "补满可刷狼人": settings.roam_wolf is True,
            "补满可打旅馆": settings.roam_hotel is True,
            "补满可用空闲行程": settings.roam_idle is True,
            "补满可用精力": use_energy,
        })
        if use_energy:
            target = settings.training_target
            config.update({
                "允许消耗精力领奖": True, "按培养目标选副本": False,
                "历练目标": target, target: settings.training_dungeons[target],
                "历练精力消耗": "旧版预算", "本轮精力预算（0仅单场）": 150,
                "领取倍率": "自动选择",
            })
    training_ok = wants_training and training_ready(settings)
    if training_ok:
        goal = bool(settings.training_by_goal)
        has_fallback = training_dungeon_valid(settings)
        # 空清单表示仅按培养目标，绝不填入可被误执行的占位副本。
        target = settings.training_target if has_fallback else "日常筹备"
        dungeon = settings.training_dungeons[target] if has_fallback else "请选择副本"
        config.update(
            {
                "自动历练": True,
                "历练目标": target,
                target: dungeon,
                # 全部消耗 = 按实时精力自动选择倍率并逐场核验；不使用体力药、不设预留。
                "历练精力消耗": TRAINING_MODE_ALL,
                "_历练全部消耗清单": _training_all_plan(dungeon) if has_fallback else "[]",
                "_历练次数消耗清单": "[]",
                "允许消耗精力领奖": True,
                "预留精力（0不预留）": 0,
                "体力药上限（每次运行，0不用）": 0,
                # 按培养目标选副本：优先读游戏内培养目标列表（含重案回顾行优先），无可用目标时回退到分类与副本。
                "按培养目标选副本": goal,
                "仅显示当前危情等级所需材料": bool(settings.training_goal_only),
                "左键长按普攻": bool(settings.combat_hold_attack),
                "右键格挡（时缓中央化解提示）": bool(settings.combat_parry),
                "Shift 闪避（时缓中央闪避提示）": bool(settings.combat_dodge),
            }
        )
        if test_mode:
            # 测试页：只核对到入场页前，由引擎在提交进入战斗之前停止。
            config["测试模式（不消耗精力）"] = True
        minimum = max(0, int(min_entry_energy or 0))
        if minimum:
            # 旅馆周常达标后的补跑：入场页精力低于下限（默认 60）就不进入战斗，直接回大世界。
            config[TRAINING_MIN_ENTRY_KEY] = minimum
    return config


def coffee_config(settings: SpSettings, *, test_mode: bool = False) -> dict:
    if test_mode:
        # 测试页：领取次数 0 = 打到结算页不领奖，不消耗行程；只做一圈，不续下一关。
        return {
            "领取次数": 0,
            "通关后进入下一关": False,
            "当前关为末关": True,
            "末关额外次数": 0,
            "总超时（秒）": int(settings.coffee_timeout),
            "Exit After Task": False,
        }
    return {
        # 自动领取：每笔按当前关实际标价（4/6/15/20）消耗空闲行程并核验到账，
        # 直到剩余行程不足该关单笔消耗。
        "领取次数": COFFEE_AUTO_CLAIMS,
        "通关后进入下一关": False,
        "当前关为末关": False,
        "末关额外次数": 0,
        "总超时（秒）": int(settings.coffee_timeout),
        "Exit After Task": False,
    }


HOTEL_POLICY_BY_MODE = {"off": "关闭", "weekly": "周常", "daily": "周常+日常"}
# 与引擎 hotel.FALLBACK_SAVED / FALLBACK_HOME 一致：只有核验已退回大世界后才会写入。
HOTEL_FALLBACK_STATES = ("已保留进度并退回大世界", "已退回大世界")


def hotel_config(settings: SpSettings) -> dict:
    """希尔伯特旅馆：三档模式（off 关闭 / weekly 周常 / daily 周常+日常）。

    - 关闭：保持手动/循环刷取行为，可设刷取次数、退房后领取免费奖励、宝箱自动领奖（按实时精力自动选倍率）、四层速刷；
    - 周常 / 周常+日常：每天一轮完整旅馆，关闭四层速刷，结束后退回大世界；退房后领取免费奖励与住宿激励
      宝箱自动领奖仍按设置项执行，不随模式锁定；达标（功绩 3000 且领完每周报酬）与重案回顾日由引擎按策略处理。
    """
    from . import hotel_state

    mode = hotel_state.normalize_mode(getattr(settings, "hotel_mode", "off"))
    guide = mode in ("weekly", "daily")
    reached = bool(guide and hotel_state.load_hotel_week_state().get("reached_on"))
    picks = hotel_reward_picks(settings)
    reward_picks = (
        json.dumps({level: list(names) for level, names in picks.items()}, ensure_ascii=False)
        if picks else ""
    )
    return {
        "旅馆层级": settings.hotel_level,
        "旅馆难度": settings.hotel_difficulty,
        "X（降低档数）": int(settings.hotel_difficulty_offset),
        "旅馆选牌策略": settings.hotel_policy_mode,
        "旅馆自动选人": bool(settings.hotel_auto_roster),
        "旅馆目标阵容": str(settings.hotel_lineup or ""),
        "选人后自动登记": bool(settings.hotel_auto_register),
        "选择通关奖励": reward_picks,
        "刷取次数": 1 if guide else int(settings.hotel_run_count),
        "自动点会员特权": bool(settings.hotel_perks),
        "领取旅馆免费奖励": bool(settings.hotel_free),
        "自动领取宝箱奖励": bool(settings.hotel_claim_reward),
        "四层速刷": False if guide else bool(settings.hotel_four_floor),
        "总超时（秒）": int(settings.hotel_timeout),
        "Exit After Task": False,
        "接管策略": HOTEL_POLICY_BY_MODE[mode],
        "每周报酬目标": hotel_state.WEEKLY_MAX_PROGRESS,
        "本周已达标": reached,
        "完成后返回大世界": guide,
    }


def weekly_review_config(settings: SpSettings) -> dict:
    """重案回顾（每周）：每周最多 3 次、一次只打一种本；阶段固定「最高已解锁」。

    「按培养目标选副本」为 True 时引擎先读培养目标列表：有重案回顾行就改打该行的副本，
    没有才用 ``weekly_review_dungeon``。``周本次数`` 写 3/0 表示把本周次数一次打完。
    """
    dungeon = settings.weekly_review_dungeon
    if dungeon not in WEEKLY_REVIEW_DUNGEONS:
        dungeon = WEEKLY_REVIEW_DUNGEONS[0]
    return {
        "重案回顾精力消耗": "次数消耗",
        "永恒与瞬息次数": WEEKLY_REVIEW_MAX_COUNT if dungeon == "永恒与瞬息" else 0,
        "告别与焚毁次数": WEEKLY_REVIEW_MAX_COUNT if dungeon == "告别与焚毁" else 0,
        "重案回顾阶段": WEEKLY_REVIEW_STAGE,
        "重案回顾自动一键装配": False,
        "保存执行报告": False,
        "总超时（秒）": int(settings.weekly_review_timeout),
        "Exit After Task": False,
        "按培养目标选副本": bool(settings.training_by_goal),
        "仅显示当前危情等级所需材料": bool(settings.training_goal_only),
        "左键长按普攻": bool(settings.combat_hold_attack),
        "右键格挡（时缓中央化解提示）": bool(settings.combat_parry),
        "Shift 闪避（时缓中央闪避提示）": bool(settings.combat_dodge),
    }


def _bind_game_window(on_log: Callable[[str], None]) -> None:
    window = find_game_window(get_game("sp"))
    if window is None:
        on_log("白银之城：未找到游戏窗口，请先启动游戏并停留在可见的 16:9 窗口。")
        return
    try:
        # 上游模板按 1920×1080 标定：绑定前把客户区拉到基准尺寸（执行器已调整时是空操作）。
        if window.client_rect() != (1920, 1080):
            ensure_game_window_size(get_game("sp"), on_log)
            window = find_game_window(get_game("sp")) or window
    except Exception as exc:  # noqa: BLE001 - binding reports its own mismatch below
        on_log(f"白银之城：调整窗口到 1920x1080 失败：{exc}")
    try:
        import psutil
        import win32gui
        import win32process

        title = win32gui.GetWindowText(window.hwnd)
        _, pid = win32process.GetWindowThreadProcessId(window.hwnd)
        pid = int(pid or window.pid or 0)
        path = psutil.Process(pid).exe() if pid else ""
        from garden_pilot.sp.engine import estate_live

        estate_live.bind(window.hwnd, title, path, pid)
    except Exception as exc:  # noqa: BLE001 - tasks report their own binding error
        on_log(f"白银之城：绑定游戏窗口失败：{exc}")


_DAILY_ROW_PREFIX = "结果 · "
# 单模块运行对应的引擎模块名（「历练」标题带后缀，按「历练 · …」前缀匹配）。
_DAILY_TARGETS = {
    "estate": "城市地产",
    "mail": "邮件",
    "roam": "城中漫游/足迹",
    "detective": "侦探行令",
    "reputation": "声望奖励",
    "achievement": "成就奖励",
    "gift": "每日送礼",
    "training": "历练",
    "weekly_review": "重案回顾（每周）",
}
_DAILY_ROW_DONE = ("已完成", "此前已完成", "已跳过", "未启用", "无可")


def _daily_target(mode: str) -> str:
    which = mode.split(":", 1)[-1] if mode.startswith("module:") else mode
    if which == "daily":
        which = "training"
    return _DAILY_TARGETS.get(which, "")


def _daily_rows(info: dict, target: str = "") -> list[tuple[str, str]]:
    """本轮目标模块的逐项结果行 [(项名, 文本)]；不含「足迹补满」等附加信息行。"""
    rows = []
    for key, value in info.items():
        label = str(key)
        if not label.startswith(_DAILY_ROW_PREFIX):
            continue
        name = label[len(_DAILY_ROW_PREFIX):].strip()
        if not name or (target and name != target and not name.startswith(target + " · ")):
            continue
        rows.append((name, str(value or "").strip()))
    return rows


def _daily_outcome(result: dict, target: str = "") -> dict:
    info = result.get("info") or {}
    summary = str(info.get("任务结果") or "")
    headline = str(info.get("结论") or "")
    pending = bool(info.get("上轮操作待核验"))
    rows = _daily_rows(info, target)
    # 新报告传递引擎状态。旧报告只读动作计数、锁定对象和目标行，不以整轮标题推断本项。
    data = info.get("分项执行状态", {})
    if "分项执行状态" in info and not (
        isinstance(data, dict) and isinstance(data.get("states"), dict)
        and isinstance(data.get("status"), str) and data["status"]
        and all(type(data.get(k)) is int and data[k] >= 0 for k in ("actions", "verified"))
        and all(type(data.get(k)) is bool for k in ("home", "menu", "stopped"))
        and all(isinstance(v, str) for v in data["states"].values())
        and isinstance(data.get("locks", []), list)
    ):
        info.update(已安全返回=False, 待核验=True)
        info.pop("只锁定本项", None)
        result.update(ok=False, info=info, error="分项执行回执不完整，结果待核验。")
        return result
    states = data.get("states", {})
    if target:
        info["本项结果行"] = [name for name, _ in rows]
        if target == _DAILY_TARGETS["roam"]:
            info["本项结果行"].append("足迹补满")
    # 引擎的逐项状态优先于展示文案。足迹补满是额外的读回结果，不在模块列表中。
    outcomes = {"completed": "success", "skipped_no_work": "empty", "skipped_cooldown": "empty",
                "uncertain": "uncertain", "unconfirmed": "uncertain", "skipped_pending": "uncertain"}
    info["分项结果"] = {name: outcomes.get(state, "failed") for name, state in states.items()}
    topup = target == _DAILY_TARGETS["roam"] and "结果 · 足迹补满" in info
    if topup and (data or "足迹补满已核验" in info):
        info["分项结果"]["足迹补满"] = "success" if info.get("足迹补满已核验") == "是" else "failed"
    actions, verified = data.get("actions"), data.get("verified")
    if not data and (counts := re.search(r"动作 (\d+) / 已核验 (\d+)", summary)):
        actions, verified = map(int, counts.groups())
    locks = data.get("locks", [])
    if not data and (old := re.search(r"已锁定([^｜，。；]+)", headline)):
        locks = old[1].split("、")
    info["历史锁定项目"] = locks
    info["本次已提交"] = actions > 0 if actions is not None else None
    info["另有待核验记录"] = any(name != target for name in locks)
    info["已安全返回"] = False
    info.pop("只锁定本项", None)
    home = data.get("home", "返回主界面 是" in summary) and not data.get("stopped")
    returned = home or (data.get("menu") is True and not data.get("stopped"))
    locked = bool(rows) and all(
        states[name] == "skipped_pending" if name in states else
        text.startswith("已跳过：") and ("待核验" in text or "只锁定" in text)
        for name, text in rows
    )
    settled = bool(rows) and all(
        states.get(name) in ("completed", "skipped_no_work", "skipped_cooldown") if data else
        text.startswith(_DAILY_ROW_DONE) and not text.startswith(("已跳过：", "已跳过（未授权", "已跳过（缺少适配"))
        for name, text in rows
    )
    details = [f"{name}：{text}" for name, text in rows if not text.startswith(_DAILY_ROW_DONE)]
    failed = any(states.get(name) == "failed" or text.startswith("失败") for name, text in rows)
    unclear = any(states.get(name) in ("uncertain", "unconfirmed") or text.startswith("待核验")
                  for name, text in rows)
    outstanding = actions is not None and actions != verified
    if pending:
        info["待核验"] = True
        result.update(ok=False, error=str(info["上轮操作待核验"]))
    elif locked:
        info["待核验"] = True
        if actions == verified == 0 and not data.get("stopped"):
            info["只锁定本项"] = True
        result.update(ok=False, error=headline or summary or "本项有待核验记录")
    elif failed or unclear or outstanding:
        info["待核验"] = unclear or outstanding
        if failed and returned and not unclear and actions == verified == 0 and (
            data.get("status") == "failed" or target == _DAILY_TARGETS["training"]
        ):
            info["已安全返回"] = True
        message = "；".join(details) or headline or summary
        if details:
            info["任务结果"] = message
        result.update(ok=False, error=message)
    elif info["分项结果"].get("足迹补满") == "failed":
        info["待核验"] = data.get("status") in ("uncertain", "unconfirmed") or "待核验" in str(info["结果 · 足迹补满"])
        info["分项结果"]["足迹补满"] = "uncertain" if info["待核验"] else "failed"
        result.update(ok=False, error=f"足迹补满未完成：{info['结果 · 足迹补满']}")
    elif (settled and info["另有待核验记录"] and returned and actions is not None and actions == verified
          and (data or "其他项目已继续执行" in headline)):
        info.update(已安全返回=True, 待核验=False, 任务结果=summary.replace("结果待核验", "完成", 1))
        result.update(ok=True, error="")
    elif "status" in data:
        # 主菜单和大世界均可交接。主任务和子项共用引擎结论，不从摘要中的「完成」猜测。
        if data["status"] == "completed" and settled and returned and actions == verified:
            info.update(已安全返回=True, 待核验=False)
        else:
            info["待核验"] = data["status"] in ("uncertain", "unconfirmed")
            result.update(ok=False, error="；".join(details) or headline or summary or "未确认本项执行结果")
    elif "· 完成 ·" in summary and not any(hint in summary for hint in _DAILY_FAILURE_HINTS):
        info.update(已安全返回=home, 待核验=False)
    else:
        info["待核验"] = any(word in summary for word in ("结果待核验", "结果未确认", "未确认返回"))
        message = "；".join(details) or headline or summary or "一键日常未完成"
        result.update(ok=False, error="未启用任何每日任务模块" if "无启用项目" in summary else message)
    result["info"] = info
    return result


def _weekly_review_outcome(result: dict) -> dict:
    """重案回顾（每周）：成功结束时用「重案回顾进度」作为步骤证据，并保留本周是否已完成。"""
    result = _daily_outcome(result, _DAILY_TARGETS["weekly_review"])
    info = result.get("info") or {}
    if not result.get("ok"):
        info["重案回顾本周完成"] = "否"
        return result
    done = str(info.get("重案回顾本周完成") or "") == "是"
    progress = str(info.get("重案回顾进度") or "").strip()
    info["重案回顾本周完成"] = "是" if done else "否"
    if progress:
        info["任务结果"] = progress
    result["info"] = info
    return result


def _close_sp_game(on_log: Callable[[str], None]) -> bool:
    """关闭白银之城客户端/游戏会话（仅 SP，不影响其他游戏）。"""
    try:
        from ..session import close_game_session

        return bool(close_game_session("sp", on_log))
    except Exception as exc:  # noqa: BLE001
        on_log(f"白银之城：关闭游戏失败：{exc}")
        return False


def _hotel_outcome(result: dict, settings: SpSettings, on_log: Callable[[str], None]) -> dict:
    """旅馆：判定结果、维护本周状态（功绩进度/达标日/重案回顾日）并安排当日补跑历练。

    - 核验完成（已核验/已结束）→ ok；中途 5/12 精力不足放弃退出本局也归类为已结束（ok）；
    - 保留进度并退回大世界（软兜底）→ ok=False 但已安全返回=True，后续任务可继续；
    - 保留进度和退回大世界都失败 → 已安全返回=False，并关闭白银之城客户端（不干扰其他游戏）；
    - 周常模式达标当天（进度 ≥3000 且领完每周报酬）或软兜底后，若配置了历练则由调用方补跑今日历练。
    """
    from . import hotel_state

    info = result.get("info")
    if not isinstance(info, dict):
        info = {}
        result["info"] = info
    if result.get("stopped"):
        return result
    headline = str(info.get("结果") or "")
    verified = "｜已核验：" in headline or "｜已结束：" in headline
    fallback = str(info.get("旅馆兜底") or "")
    fallback_ok = fallback in HOTEL_FALLBACK_STATES
    fallback_failed = bool(info.get("旅馆兜底失败"))
    ok = bool(result.get("ok"))
    if ok and not verified:
        ok = False
        result["error"] = headline or "旅馆未确认完成"
    result["ok"] = ok
    info["任务结果"] = headline
    info["已安全返回"] = bool((ok and verified) or fallback_ok)
    info["已退回大世界"] = "是" if fallback_ok else "否"
    mode = hotel_state.normalize_mode(getattr(settings, "hotel_mode", "off"))
    if fallback_failed:
        closed = _close_sp_game(on_log)
        info["已退出游戏"] = "是" if closed else "否"
    if ok and info.get("旅馆跳过"):
        # 入场前精力不足已核实回到大世界，不写周进度，也不启动补跑历练。
        info["已退回大世界"] = "是"
        info["旅馆达标"] = "否"
        on_log(f"白银之城：{info['旅馆跳过']}已退回大世界。")
        return result
    progress = hotel_state.parse_progress_text(info.get("旅馆功绩进度"))
    weekly_status = str(info.get("旅馆每周报酬") or "")
    # 免费奖励单独提示。整轮已通关时，不因大厅领奖失败再次入场消耗精力。
    if ok:
        for name in ("每周报酬", "积分兑换"):
            status = str(info.get("旅馆" + name) or "")
            if status and status not in hotel_state.WEEKLY_DONE_STATES:
                detail = f"{name}：{status}"
                if name == "积分兑换" and info.get("旅馆积分入口识别"):
                    detail += f"（入口识别 {info['旅馆积分入口识别']}）"
                on_log(f"警告：白银之城旅馆已结束，{detail}。请在旅馆大厅核对奖励。")
                info["任务结果"] = headline.replace("｜建议：无需操作", "｜建议：请在旅馆大厅核对免费奖励")
    newly_reached = False
    if mode in ("weekly", "daily") and (progress is not None or weekly_status):
        try:
            newly_reached = hotel_state.record_result(
                progress=progress, weekly_status=weekly_status, settings=settings)
        except Exception as exc:  # noqa: BLE001
            on_log(f"白银之城：写入旅馆周状态失败：{exc}")
    info["旅馆达标"] = "是" if newly_reached else "否"
    follow = False
    min_energy = 0
    if mode in ("weekly", "daily") and training_ready(settings):
        if newly_reached and mode == "weekly" and ok:
            # 周常达标日：回大世界补跑今日普通历练；只剩 0~59 精力时由引擎入场下限 60 跳过。
            follow, min_energy = True, 60
        elif fallback_ok and not ok:
            # 保留进度兜底回大世界：当天改跑选定的普通历练。
            follow, min_energy = True, 0
    if follow:
        info["旅馆需补跑历练"] = "是"
        info["补跑历练最低精力"] = min_energy
        info["任务结果"] = headline + (
            "｜已达标，补跑今日普通历练" if min_energy else "｜已退回大世界，改跑今日普通历练"
        )
    return result


class _StopAdapter:
    """把可调用对象包装成 launcher 需要的 ``threading.Event`` 接口。"""

    def __init__(self, check: Callable[[], bool] | None) -> None:
        self._check = check

    def is_set(self) -> bool:
        return bool(self._check and self._check())

    def wait(self, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while time.monotonic() < deadline:
            if self.is_set():
                return True
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
        return self.is_set()


def _wait_after_update_restart(
    on_log: Callable[[str], None],
    stop_requested: Callable[[], bool],
    old_hwnd: int,
    timeout: float = 20.0,
    *,
    settle: float = 16.0,
    settle_timeout: float = 30.0,
) -> bool:
    """客户端提示更新完成并点过「确认」后等它退出；没有自动拉起时再走官方启动器。"""
    deadline = time.monotonic() + timeout
    window = None
    while time.monotonic() < deadline and not stop_requested():
        window = find_game_window(get_game("sp"))
        if window is None or (old_hwnd and window.hwnd != old_hwnd):
            break
        time.sleep(0.5)
    if stop_requested():
        return False
    if window is not None and old_hwnd and window.hwnd == old_hwnd:
        # 原窗口没有退出（确认可能只关掉了提示），重绑后按原流程再试一次。
        return True
    fresh = window if window is not None and (not old_hwnd or window.hwnd != old_hwnd) else None
    if fresh is None:
        time.sleep(1.0)
        fresh = find_game_window(get_game("sp"))
        if fresh is None:
            from .launcher import launch_sp

            return bool(launch_sp(on_log, _StopAdapter(stop_requested)))
    # 自动重启出来的新窗口还需等尺寸稳定（冷启动后游戏会自己改一次窗口大小）。
    stable_key = None
    stable_since = time.monotonic()
    settle_deadline = time.monotonic() + max(0.0, settle_timeout)
    while time.monotonic() < settle_deadline and not stop_requested():
        current = find_game_window(get_game("sp"))
        if current is None:
            time.sleep(0.5)
            continue
        try:
            key = (current.hwnd, current.client_rect())
        except Exception:
            key = None
        now = time.monotonic()
        if key != stable_key:
            stable_key, stable_since = key, now
        elif key is not None and now - stable_since >= settle:
            break
        time.sleep(0.5)
    return not stop_requested()


@engine_entry(rejected=headless_engine.rejected_task)
def run_sp_task(
    task_key: str,
    settings: SpSettings | None = None,
    *,
    on_log: Callable[[str], None],
    on_status: Callable[[str], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
    max_seconds: float = 0,
    idle_timeout: float = 900.0,
    test_mode: bool = False,
    min_entry_energy: int = 0,
    weekly_started: datetime | None = None,
) -> dict:
    """Run one built-in 白银之城 task headlessly; returns a result dict."""
    if task_key not in engine_config.TASK_CLASSES:
        on_log(f"未知的白银之城任务：{task_key}")
        return {"ok": False, "stopped": False, "error": f"未知任务 {task_key}", "info": {}}
    settings = settings or load_settings(strict=True)
    if stop_requested is None:
        stop_requested = lambda: False  # noqa: E731
    mode = engine_config.task_mode(task_key)
    _label = engine_config.TASK_CLASSES[task_key][2]
    if test_mode and mode not in ("daily", "module:training", "coffee"):
        raise ValueError("该任务没有免消耗测试入口")

    if mode in ("daily", "module:training") and not training_ready(settings):
        message = "历练未就绪，请选择历练目标与副本。"
        on_log(message)
        return {"ok": False, "stopped": False, "error": message, "info": {"未执行": True}}
    if mode == "weekly_review":
        from ..weekly import week_key, weekly_done

        weekly_started = weekly_started or datetime.now()
        if weekly_done("sp_weekly_review", weekly_started):
            message = "本周重案回顾已完成，周一 05:00 换周后恢复。"
            on_log(message)
            return {
                "ok": True,
                "stopped": False,
                "error": "",
                "info": {"未执行": True, "重案回顾本周完成": "是", "任务结果": message},
            }

    engine_config.prepare_paths()
    engine_config.ensure_engine_dirs()
    from .launcher import clear_recently_launched, launch_sp, recently_launched

    window_running = find_game_window(get_game("sp")) is not None
    launched_cold = window_running and recently_launched()
    if not window_running:
        if not launch_sp(on_log, _StopAdapter(stop_requested)):
            message = "未能启动白银之城：请确认官方启动器可以开始游戏（可能需要手动登录或更新）"
            return {
                "ok": False,
                "stopped": bool(stop_requested()),
                "error": message,
                "info": {},
            }
        launched_cold = True
    # 冷启动得到的窗口还停在启动/标题画面，交给上游标题页识别等待并点击进入；
    # 已经在运行（大世界或主菜单）时只做只读确认。
    already_running = not launched_cold
    _bind_game_window(on_log)

    config = engine_config.build_engine_config()
    task_class = engine_config.load_task_class(task_key)
    configs = {
        "DailyUnifiedTask": daily_unified_config(
            settings, mode, test_mode=test_mode, min_entry_energy=min_entry_energy),
        "CoffeeTask": coffee_config(settings, test_mode=test_mode),
        "CoffeeIdleTask": {"Exit After Task": False, "消耗模式": "部分", "部分领取次数": 1},
        "StreetHuntTask": {"Exit After Task": False},
        "TrainingTask": {"Exit After Task": False},
        "CombatTask": {"Exit After Task": False},
        "HotelTask": hotel_config(settings),
        "WeeklyReviewTask": weekly_review_config(settings),
    }
    # 清除上次旅馆补跑可能留在引擎中的入场下限。
    configs["DailyUnifiedTask"].setdefault(TRAINING_MIN_ENTRY_KEY, 0)
    previous_prepare = None

    def prepare(task, app) -> None:
        nonlocal previous_prepare
        engine_config.apply_task_config(app, configs)
        target = engine_config.TASK_CLASSES[task_key][1]
        headless_engine.require_task_config(task, target, configs[target])
        task._garden_preview_only = test_mode
        if mode == "weekly_review":
            task._garden_review_week = week_key(weekly_started)
        try:
            # 复用上游命令行入口：首个任务开始前确认标题页并点击进入大世界/主菜单。
            from gpcore.task.TaskExecutor import TaskExecutor
            from garden_pilot.sp.engine.launcher import install_task_entry

            previous_prepare = TaskExecutor._prepare_task_for_run
            install_task_entry(already_running=already_running)
        except Exception as exc:  # noqa: BLE001
            message = f"白银之城：标题界面自动进入初始化失败：{exc}"
            on_log(message)
            if launched_cold:
                # 冷启动停在标题画面：初始化失败必须明确失败，不能继续执行任务操作。
                raise RuntimeError(message) from exc

    from garden_pilot.sp.engine.daily_flow.journal import task_receipts
    from garden_pilot.sp.engine.launcher import UPDATE_RESTART_ERROR

    first_window = find_game_window(get_game("sp"))
    before_hwnd = int(getattr(first_window, "hwnd", 0) or 0)
    result: dict = {}
    for attempt in range(2):
        try:
            with task_receipts():
                result = headless_engine.run_headless_task(
                    label=f"白银之城-{_label}",
                    task_class=task_class,
                    config=config,
                    prepare=prepare,
                    on_log=on_log,
                    on_status=on_status,
                    stop_requested=stop_requested,
                    log_path=engine_config.ENGINE_LOG,
                    max_seconds=max_seconds,
                    idle_timeout=idle_timeout,
                )
        finally:
            # 上游只在首个任务真正执行时还原 _prepare_task_for_run；任务未跑起来时
            # 在这里还原，避免同一进程的下一次运行叠加标题页钩子。
            if previous_prepare is not None:
                try:
                    from gpcore.task.TaskExecutor import TaskExecutor

                    TaskExecutor._prepare_task_for_run = previous_prepare
                except Exception as exc:  # noqa: BLE001
                    on_log(f"白银之城：还原标题页进入钩子失败：{exc}")
                previous_prepare = None
            clear_recently_launched()
        if (attempt == 0 and not stop_requested()
                and UPDATE_RESTART_ERROR in str(result.get("error") or "")):
            on_log("白银之城更新完成并已点击「确认」，等待游戏重新启动后继续…")
            if not _wait_after_update_restart(on_log, stop_requested, before_hwnd):
                break
            already_running = False
            launched_cold = True
            _bind_game_window(on_log)
            first_window = find_game_window(get_game("sp"))
            before_hwnd = int(getattr(first_window, "hwnd", 0) or 0)
            continue
        break
    if mode == "hotel":
        # 旅馆自行判定完成/兜底/失败，维护本周状态，并在需要时关闭白银之城客户端。
        return _hotel_outcome(result, settings, on_log)
    if result.get("stopped") or not result.get("ok"):
        return result
    info = result.get("info") or {}
    if test_mode and mode == "coffee":
        text = str(info.get("结果") or "")
        if result.get("preview_receipt") == "sp_coffee":
            result["evidence"] = "测试模式：到达结算页，未领取。本轮核验消耗 0 点空闲行程"
            return result
        result["ok"] = False
        result["error"] = text or "咖啡工坊测试未到达结算页"
        return result
    if test_mode and mode in ("daily", "module:training"):
        preview = str(info.get("历练测试") or "")
        if result.get("preview_receipt") == "sp_training" and "停在入场前（未消耗精力）" in preview:
            result["evidence"] = preview
            result["ok"] = True
            result["error"] = ""
            return result
        result.update(ok=False, error="未确认历练在入场前停止：" + (preview or "缺少预览回执"))
        return result
    if mode == "coffee":
        balance = info.get("已核验剩余行程")
        headline = str(info.get("结果") or "")
        headline_verified = ("｜已核验：" in headline or "｜已结束：" in headline)
        if type(balance) is not int or not 0 <= balance < 20:
            result["ok"] = False
            result["error"] = headline or str(info.get("任务结果") or "未确认剩余行程不足单笔消耗")
        elif headline and not headline_verified:
            result["ok"] = False
            result["error"] = headline
        else:
            result["info"]["已安全返回"] = True
        return result
    if mode == "weekly_review":
        return _weekly_review_outcome(result)
    return _daily_outcome(result, _daily_target(mode))


class SpLaunchWorker(LaunchWorker):
    game_name = "白银之城"
    log_filename = "sp_launcher.log"

    def launch(self):
        from .launcher import launch_sp

        return launch_sp(self._emit, self.stop_event)


class SpLaunchExecutor(LauncherStepExecutor):
    """白银之城（SP）· 自动通过官方启动器启动游戏的步骤执行器。"""

    worker_type = SpLaunchWorker

    def __init__(self, owner, keys) -> None:
        super().__init__(keys)
        self.owner = owner
        self.game_key = "sp"
        self.start_status = "正在启动白银之城…"
        self.launch_notices = ["未找到白银之城窗口，正在通过官方启动器启动游戏…"]
        self.worker: SpLaunchWorker | None = None

    def is_chatter(self, message: str) -> bool:
        return str(message or "").startswith("正在等待白银之城")
