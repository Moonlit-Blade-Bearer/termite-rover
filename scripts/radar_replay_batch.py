#!/usr/bin/env python3
"""批量雷达单路回放：扫描数据集所有会话，汇总帧数/帧率/异常。

默认只回放 raw UART（不解析 42 MB CSV），速度约 1.4 s/会话；
747 会话单线程约 17 分钟，4 进程约 5 分钟（实测后按机器调整）。

用法：
    python scripts/radar_replay_batch.py --root "E:\\白蚁\\白蚁数据集" --workers 4
    python scripts/radar_replay_batch.py --max-sessions 20 --limit 5000
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import radar_replay  # noqa: E402


def process_session(session_str: str, limit: int | None) -> dict:
    session = Path(session_str)
    out = {
        "session": str(session),
        "raw_mb": 0.0,
        "packets": 0,
        "frames": 0,
        "expected_frames": None,
        "frame_match": None,
        "fps": None,
        "expected_fps": None,
        "fps_delta": None,
        "incomplete": 0,
        "out_of_order": 0,
        "duplicate": 0,
        "windows": 0,
        "error": "",
    }
    try:
        raw_path, _ = radar_replay.find_session_files(session)
        out["raw_mb"] = round(raw_path.stat().st_size / 1e6, 2)
        result = radar_replay.replay(raw_path, limit=limit)
        out.update({
            "packets": result["packets"],
            "frames": result["frames"],
            "fps": round(result["fps"], 4) if result["fps"] == result["fps"] else None,
            "incomplete": result["incomplete_frames"],
            "out_of_order": result["out_of_order_packets"],
            "duplicate": result["duplicate_packets"],
            "windows": result["windows"],
        })
        if result["frames"] == 0:
            out["error"] = "empty raw / no frames"

        summary_path = session / "capture_summary.json"
        if summary_path.is_file():
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            expected = summary.get("completed_frames")
            expected_fps = summary.get("mean_frame_rate_hz")
            out["expected_frames"] = expected
            out["expected_fps"] = expected_fps
            if expected is not None:
                out["frame_match"] = result["frames"] == expected
            if expected_fps and out["fps"] is not None:
                out["fps_delta"] = round(out["fps"] - float(expected_fps), 4)
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=None, help="每会话只回放前 N 帧")
    parser.add_argument("--max-sessions", type=int, default=None, help="只跑前 N 个会话")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "radar_replay_summary.csv")
    args = parser.parse_args()

    if not args.root.is_dir():
        print(f"数据集不存在：{args.root}")
        return 1

    all_sessions = sorted({p.parent for p in args.root.rglob("session_metadata.json")})
    sessions = sorted({p.parent for p in args.root.rglob("raw_uart_*.bin")})
    missing_raw = sorted(set(all_sessions) - set(sessions))
    if args.max_sessions:
        sessions = sessions[: args.max_sessions]
    if not sessions:
        print("没有找到 raw_uart_*.bin")
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    missing_out = args.out.parent / "radar_replay_missing_raw.txt"
    missing_out.write_text(
        "\n".join(str(p) for p in missing_raw) + ("\n" if missing_raw else ""),
        encoding="utf-8",
    )

    print(
        f"all_sessions={len(all_sessions)} raw={len(sessions)} "
        f"missing_raw={len(missing_raw)}"
    )
    print(f"missing raw list: {missing_out}")
    print(f"workers={args.workers} limit={args.limit}")
    started = time.time()
    results: list[dict] = []
    workers = max(1, min(args.workers, os.cpu_count() or 1))

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(process_session, str(session), args.limit): session
            for session in sessions
        }
        for done, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)
            if done % 25 == 0 or done == len(sessions):
                elapsed = time.time() - started
                rate = done / elapsed if elapsed > 0 else 0
                eta = (len(sessions) - done) / rate if rate > 0 else 0
                print(
                    f"  {done}/{len(sessions)}  {elapsed:.1f}s  "
                    f"ETA {eta:.0f}s  last={Path(result['session']).name}"
                )

    results.sort(key=lambda r: r["session"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fields = list(results[0].keys())
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)

    errors = [r for r in results if r["error"]]
    mismatch = [r for r in results if r["frame_match"] is False]
    zero = [r for r in results if r["frames"] == 0]
    bad_fps = [
        r for r in results
        if r["fps_delta"] is not None and abs(r["fps_delta"]) > 0.5
    ]

    print("\n== 汇总 ==")
    print(f"sessions : {len(results)}")
    print(f"errors   : {len(errors)}")
    print(f"zero frames : {len(zero)}")
    print(f"frame mismatch : {len(mismatch)}")
    print(f"fps delta >0.5 : {len(bad_fps)}")
    print(f"elapsed  : {time.time() - started:.1f}s")
    print(f"csv      : {args.out}")

    if errors:
        print("\n前 5 个错误：")
        for r in errors[:5]:
            print(f"  {r['session']}: {r['error']}")
    if mismatch:
        print("\n前 5 个帧数不一致：")
        for r in mismatch[:5]:
            print(f"  {r['session']}: frames={r['frames']} expected={r['expected_frames']}")
    if bad_fps:
        print("\n前 5 个帧率偏差 >0.5：")
        for r in bad_fps[:5]:
            print(f"  {r['session']}: fps={r['fps']} expected={r['expected_fps']}")

    return 0 if not errors and not mismatch else 1


if __name__ == "__main__":
    raise SystemExit(main())
