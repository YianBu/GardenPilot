"""检查 git 已跟踪的文本文件是否残留本机隐私或会话痕迹。

用法：python tools/check_public_tree.py
命中时打印 文件:行号:说明，并以非零退出码结束。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()
MAX_BYTES = 2 * 1024 * 1024

UUID_V4 = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)

RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[A-Za-z]:[\\/]Users[\\/](?!Public[\\/])[^\\/\s`'\"）)]+", re.IGNORECASE), "本机用户目录绝对路径"),
    (re.compile(r"Desktop[\\/](?:GardenPilot|异环流程|[^\\/\s`'\"）)]*流程)"), "桌面个人目录路径"),
    (re.compile(r"用户消息原文|聊天要点|原始监控总结|会话名「"), "对话/交接记录标记"),
    (re.compile(r"127\.0\.0\.1:" + "7890"), "本机代理地址"),
]


def _tracked_files() -> list[Path]:
    out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"])
    return [ROOT / p.decode("utf-8") for p in out.split(b"\0") if p]


def _scan(path: Path) -> list[str]:
    if path.resolve() == SELF:
        return []
    try:
        data = path.read_bytes()
    except OSError:
        return []
    if len(data) > MAX_BYTES or b"\0" in data[:8192]:
        return []
    text = data.decode("utf-8", errors="ignore")
    hits: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for pattern, label in RULES:
            if pattern.search(line):
                hits.append(f"{path.relative_to(ROOT)}:{lineno}: {label}")
        if path.suffix.lower() == ".md" and UUID_V4.search(line):
            hits.append(f"{path.relative_to(ROOT)}:{lineno}: 会话/UUID 样式 ID")
    return hits


def main() -> int:
    files = _tracked_files()
    problems: list[str] = []
    for path in files:
        problems.extend(_scan(path))
    if problems:
        print(f"发现 {len(problems)} 处不应提交的内容：")
        for item in problems:
            print("  " + item)
        return 1
    print(f"公开仓库检查通过（{len(files)} 个已跟踪文件）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
