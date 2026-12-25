"""离线帧回放：只读运行报告里的截图/关键帧，不启动游戏、不发送输入。

用法::

    python -m garden_pilot.replay <报告目录> [--game sp] [--ocr] [--max-frames N]
    python -m garden_pilot.replay <报告目录> --golden tests/golden/replay_xxx.json [--update-golden]

内置 ``basic`` 用例检查画面尺寸、亮度与是否黑屏；``--ocr`` 额外输出每帧 OCR 文本。
其他用例可以通过 ``register_case`` 注册（纯函数、只读帧），共享层按游戏 key 调用。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp")


@dataclass
class ReplayCase:
    key: str
    title: str
    games: tuple[str, ...]  # 空元组表示所有游戏
    analyze: Callable[[np.ndarray], dict]


_CASES: dict[str, ReplayCase] = {}


def register_case(case: ReplayCase) -> None:
    _CASES[case.key] = case


def get_case(key: str) -> ReplayCase:
    try:
        return _CASES[key]
    except KeyError as exc:
        raise KeyError(f"未知的回放用例：{key}") from exc


def _basic_analyze(frame: np.ndarray) -> dict:
    height, width = frame.shape[:2]
    mean = float(frame.mean())
    std = float(frame.std())
    return {
        "size": [int(width), int(height)],
        "mean": round(mean, 1),
        "std": round(std, 1),
        "black": bool(mean < 2.0 and std < 2.0),
    }


register_case(ReplayCase("basic", "基础画面检查", (), _basic_analyze))


def report_frames(report_dir: str | Path) -> list[Path]:
    """按时间线收集报告目录里的时间线截图、最后截图与事件关键帧。"""
    root = Path(report_dir)
    found: list[Path] = []
    frames_dir = root / "frames"
    if frames_dir.is_dir():
        found.extend(
            path
            for path in sorted(frames_dir.iterdir())
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        )
    evidence_dir = root / "evidence"
    if evidence_dir.is_dir():
        for event_dir in sorted(p for p in evidence_dir.iterdir() if p.is_dir()):
            found.extend(
                path
                for path in sorted(event_dir.iterdir())
                if path.is_file() and path.name.startswith("frame_")
                and path.suffix.lower() in IMAGE_SUFFIXES
            )
    return found


def read_frame(path: str | Path) -> np.ndarray | None:
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def frame_digest(frame: np.ndarray) -> str:
    small = cv2.resize(frame, (32, 18), interpolation=cv2.INTER_AREA)
    return hashlib.sha1(small.tobytes()).hexdigest()[:16]


def _ocr_texts(frame: np.ndarray) -> list[str]:
    try:
        from .ocr import TextRecognizer

        recognizer = TextRecognizer()
        return [str(item[0]) for item in recognizer.detections(frame)]
    except Exception as exc:  # noqa: BLE001 - OCR is optional in replay
        return [f"<OCR 不可用：{exc}>"]


def replay_frames(
    paths: list[Path],
    *,
    game: str = "",
    case_keys: list[str] | None = None,
    ocr: bool = False,
) -> list[dict]:
    cases = [
        _CASES[key]
        for key in (case_keys or ["basic"])
        if key in _CASES and (not game or not _CASES[key].games or game in _CASES[key].games)
    ]
    results: list[dict] = []
    for path in paths:
        frame = read_frame(path)
        entry: dict = {"file": path.name, "ok": frame is not None}
        if frame is not None:
            entry["digest"] = frame_digest(frame)
            entry["cases"] = {case.key: case.analyze(frame) for case in cases}
            if ocr:
                entry["ocr"] = _ocr_texts(frame)
        results.append(entry)
    return results


def replay_report(
    report_dir: str | Path,
    *,
    game: str = "",
    case_keys: list[str] | None = None,
    ocr: bool = False,
    max_frames: int = 0,
) -> dict:
    paths = report_frames(report_dir)
    if max_frames > 0:
        paths = paths[: max_frames]
    root = Path(report_dir)
    meta: dict = {"report_dir": str(root), "game": game}
    evidence_index = root / "evidence" / "evidence.json"
    if evidence_index.is_file():
        try:
            meta["evidence"] = json.loads(evidence_index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta["evidence"] = {}
    return {
        "schema": 1,
        "meta": meta,
        "frames": replay_frames(paths, game=game, case_keys=case_keys, ocr=ocr),
    }


def replay_golden_summary(report: dict) -> dict:
    """去掉绝对路径等不稳定字段，得到可比对的回放摘要。"""
    frames = []
    for item in report.get("frames") or []:
        entry = {"file": item.get("file"), "ok": item.get("ok"), "digest": item.get("digest")}
        if "cases" in item:
            entry["cases"] = item["cases"]
        if "ocr" in item:
            entry["ocr"] = item["ocr"]
        frames.append(entry)
    return {"schema": report.get("schema", 1), "frames": frames}


def compare_golden(report: dict, golden_path: str | Path) -> tuple[bool, str]:
    path = Path(golden_path)
    if not path.is_file():
        return False, f"缺少回放基线：{path}"
    try:
        expected = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"回放基线无法读取：{exc}"
    actual = replay_golden_summary(report)
    if expected == actual:
        return True, "回放结果与基线一致"
    return False, "回放结果与基线不一致（画面或识别结果有变化）"


def write_golden(report: dict, golden_path: str | Path) -> Path:
    path = Path(golden_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(replay_golden_summary(report), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GardenPilot 离线帧回放（只读文件）")
    parser.add_argument("report", help="运行报告目录（含 frames/ 或 evidence/）")
    parser.add_argument("--game", default="", help="游戏 key，用于筛选游戏专用用例")
    parser.add_argument("--case", action="append", default=[], help="回放用例 key，可重复；默认 basic")
    parser.add_argument("--ocr", action="store_true", help="同时输出 OCR 文本")
    parser.add_argument("--max-frames", type=int, default=0)
    parser.add_argument("--json", dest="json_out", default="", help="把结果写入指定 JSON 文件")
    parser.add_argument("--golden", default="", help="与回放基线比对")
    parser.add_argument("--update-golden", action="store_true", help="把当前结果写为回放基线")
    args = parser.parse_args(argv)
    cases = args.case or ["basic"]
    unknown = [key for key in cases if key not in _CASES]
    if unknown:
        print("未知回放用例：" + "、".join(unknown), file=sys.stderr)
        return 2
    report = replay_report(
        args.report, game=args.game, case_keys=cases, ocr=args.ocr, max_frames=args.max_frames
    )
    if args.json_out:
        target = Path(args.json_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    frames = report.get("frames") or []
    print(f"回放 {len(frames)} 帧（{args.report}）")
    for item in frames[:20]:
        state = "可解码" if item.get("ok") else "无法解码"
        basic = (item.get("cases") or {}).get("basic") or {}
        extra = f" · {basic.get('size')} 均值 {basic.get('mean')}" if basic else ""
        flag = " · 黑屏" if basic.get("black") else ""
        print(f"  {item.get('file')} · {state}{extra}{flag}")
    if len(frames) > 20:
        print(f"  … 其余 {len(frames) - 20} 帧见 JSON")
    status = 0
    if args.golden:
        if args.update_golden:
            path = write_golden(report, args.golden)
            print(f"已写入回放基线：{path}")
        else:
            ok, message = compare_golden(report, args.golden)
            print(message)
            status = 0 if ok else 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
