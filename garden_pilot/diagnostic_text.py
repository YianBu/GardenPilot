"""诊断文本的本地读取与导出脱敏。"""

import re
from pathlib import Path


_SECRET = re.compile(
    r"(?i)https?://\S+|scx-\d+-[a-z0-9_-]+|sctp\d+t[\w-]+|(?:SCT|SCU)[a-z0-9_-]{8,}"
    r"|sk-[a-z0-9_-]{12,}|(?:authorization|bearer|api[_-]?key|sendkey|token|password|"
    r"passwd|cookie|secret|密码|密钥|令牌)[\"']?[ \t]*[:=： ][^\r\n]*"
    r"|(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}|(?<!\d)\d{9,12}(?!\d)"
)


def redact(value: str, replacement: str = "[已脱敏]") -> str:
    return _SECRET.sub(replacement, str(value or ""))


def read_log_tail(path: Path, *, max_bytes: int = 256 * 1024) -> tuple[list[str], bool]:
    """只读文件末尾。截断时丢弃半行，避免从密钥中间或 UTF-8 字符中间开始。"""
    if max_bytes <= 0:
        raise ValueError("读取日志的字节数必须为正数。")
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        start = max(0, size - max_bytes)
        stream.seek(start - 1 if start else 0)
        partial = start and stream.read(1) != b"\n"
        data = stream.read(max_bytes)
    if partial:
        data = data.partition(b"\n")[2]
    return data.decode("utf-8", "replace").splitlines(), bool(start)
