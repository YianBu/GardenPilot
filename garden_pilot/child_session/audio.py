"""Windows 子会话（GardenPilot）· 静音子会话声音。

子会话里的声音由宿主机里的 RDP 控件（mstscax）在 GardenPilot 进程内播放，所以把
本进程的音频会话静音就只静音子会话，子会话内部仍照常渲染声音（子会话里的游戏音频
捕获不受影响）。做法与 ok-script 的 Child Session 页一致：按本进程 PID 找到音频
会话并设置静音；Windows 可能随时重建音频会话，调用方在子会话连接期间反复核对。
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def set_process_muted(muted: bool, *, pid: int | None = None, sessions=None, volume_cls=None) -> int:
    """把指定进程的音频会话设为静音或取消静音，返回实际改动的会话数。

    ``sessions`` / ``volume_cls`` 只供离线测试注入；默认用 pycaw 枚举当前系统的
    音频会话。pycaw 不可用或读取失败时只写日志，不抛异常。
    """
    target = os.getpid() if pid is None else int(pid)
    wanted = bool(muted)
    if sessions is None and volume_cls is None:
        try:
            from pycaw.api.audioclient import ISimpleAudioVolume as volume_cls
            from pycaw.utils import AudioUtilities
        except Exception as exc:  # noqa: BLE001 - 静音失败不影响子会话运行
            logger.warning("子会话静音不可用：%s", exc)
            return 0
        try:
            sessions = list(AudioUtilities.GetAllSessions())
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取音频会话失败：%s", exc)
            return 0
    elif sessions is None or volume_cls is None:
        raise ValueError("sessions 与 volume_cls 需同时提供")
    changed = 0
    for session in sessions:
        try:
            proc = getattr(session, "Process", None)
            if proc is None or int(proc.pid) != target:
                continue
            volume = session._ctl.QueryInterface(volume_cls)  # noqa: SLF001 - pycaw 会话控制器
            if bool(volume.GetMute()) != wanted:
                volume.SetMute(wanted, None)
                changed += 1
        except Exception as exc:  # noqa: BLE001 - 单个会话失败不影响其他会话
            logger.debug("跳过音频会话：%s", exc)
    return changed
