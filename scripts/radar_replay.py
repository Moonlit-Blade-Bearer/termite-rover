#!/usr/bin/env python3
"""雷达单路回放：raw_uart_*.bin -> PacketStreamParser -> FrameAssembler。

不需要 Jetson / ROS / USB-CAN。用于验证：

- 二进制帧 magic、天线顺序、Q/I 字节序；
- 帧数、帧率、device timestamp 间隔与回绕；
- 与同会话 range_fft_iq_*.csv（可能分 part）的帧数和首/末帧是否一致；
- 256 帧窗口 / stride=128 能切出多少窗。

用法：
    python scripts/radar_replay.py --session "E:\\白蚁\\白蚁数据集\\...\\20261016_011357_test01"
    python scripts/radar_replay.py --raw <raw_uart.bin> --csv <range_fft_iq.csv> --limit 5000
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

from termite_bringup import radar_iq  # noqa: E402

CHUNK = 1 << 20
RANGE_BINS = 20
ANTENNAS = 4
WINDOW = 256
STRIDE = 128


def find_session_files(session: Path) -> tuple[Path, list[Path]]:
    raw = sorted(session.glob("raw_uart_*.bin"))
    csvs = sorted(session.glob("range_fft_iq_*.csv"))
    if not raw:
        raise FileNotFoundError(f"会话里没有 raw_uart_*.bin：{session}")
    return raw[0], csvs


def replay(raw_path: Path, limit: int | None = None) -> dict:
    parser = radar_iq.PacketStreamParser(range_bins=RANGE_BINS)
    assembler = radar_iq.FrameAssembler(antenna_count=ANTENNAS, range_bins=RANGE_BINS)

    frame_count = 0
    first_iq = None
    last_iq = None
    first_ts = None
    last_ts = None
    timestamps: list[int] = []
    packets = 0

    with raw_path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            parsed = parser.feed(chunk, host_time_ns=0)
            packets += len(parsed)
            for packet in parsed:
                frame = assembler.add(packet)
                if frame is None:
                    continue
                if first_iq is None:
                    first_iq = frame.iq.copy()
                    first_ts = frame.device_timestamps[0]
                last_iq = frame.iq
                last_ts = frame.device_timestamps[0]
                timestamps.append(last_ts)
                frame_count += 1
                if limit is not None and frame_count >= limit:
                    break
            if limit is not None and frame_count >= limit:
                break

    assembler.finish()

    ts = np.asarray(timestamps, dtype=np.int64)
    if len(ts) >= 2:
        deltas = np.diff(ts)
        positive = deltas[deltas > 0]
        ts_resets = int(np.count_nonzero(deltas < 0))
        if len(positive):
            median_dt = float(np.median(positive))
            fps = 1000.0 / median_dt if median_dt > 0 else float("nan")
            dt_min = int(positive.min())
            dt_max = int(positive.max())
            bad_dt = int(np.count_nonzero(positive != 10))
        else:
            median_dt = fps = float("nan")
            dt_min = dt_max = 0
            bad_dt = 0
    else:
        median_dt = fps = float("nan")
        dt_min = dt_max = 0
        bad_dt = 0
        ts_resets = 0

    return {
        "raw": str(raw_path),
        "bytes": raw_path.stat().st_size,
        "packets": packets,
        "frames": frame_count,
        "first_ts": first_ts,
        "last_ts": last_ts,
        "median_dt_ms": median_dt,
        "fps": fps,
        "dt_min": dt_min,
        "dt_max": dt_max,
        "bad_dt": bad_dt,
        "ts_resets": ts_resets,
        "discarded_bytes": parser.discarded_bytes,
        "discarded_per_packet": (
            parser.discarded_bytes / packets if packets else 0.0
        ),
        "transport_separator_bytes": parser.transport_separator_bytes,
        "incomplete_frames": assembler.incomplete_frames,
        "out_of_order_packets": assembler.out_of_order_packets,
        "duplicate_packets": assembler.duplicate_packets,
        "windows": max(0, (frame_count - WINDOW) // STRIDE + 1),
        "first_iq": first_iq,
        "last_iq": last_iq,
    }


def _load_csv(paths: list[Path], limit: int | None) -> tuple[list[str], list[str] | None, list[str] | None, int]:
    header: list[str] = []
    first_row: list[str] | None = None
    last_row: list[str] | None = None
    rows = 0

    for path in paths:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            current_header = next(reader)
            if not header:
                header = current_header
            for row in reader:
                if first_row is None:
                    first_row = row
                last_row = row
                rows += 1
                if limit is not None and rows >= limit:
                    break
        if limit is not None and rows >= limit:
            break

    return header, first_row, last_row, rows


def compare_csv(csv_paths: list[Path], result: dict, limit: int | None = None) -> dict:
    header, first_row, last_row, rows = _load_csv(csv_paths, limit)
    out = {
        "csv": [str(p) for p in csv_paths],
        "columns": len(header),
        "rows": rows,
        "frame_count_match": rows == result["frames"],
    }

    if first_row:
        idx = {name: i for i, name in enumerate(header)}
        out["csv_first_frame"] = first_row[idx["frame_id"]]
        out["csv_first_ts"] = first_row[idx["device_ts_a1"]]
        out["first_ts_match"] = int(out["csv_first_ts"]) == result["first_ts"]
        if result["first_iq"] is not None:
            out["csv_first_i"] = int(first_row[idx["a1_b00_i"]])
            out["csv_first_q"] = int(first_row[idx["a1_b00_q"]])
            out["parser_first_i"] = int(result["first_iq"][0, 0, 0])
            out["parser_first_q"] = int(result["first_iq"][0, 0, 1])
            out["first_iq_match"] = (
                out["csv_first_i"] == out["parser_first_i"]
                and out["csv_first_q"] == out["parser_first_q"]
            )

    if last_row:
        idx = {name: i for i, name in enumerate(header)}
        out["csv_last_frame"] = last_row[idx["frame_id"]]
        out["csv_last_ts"] = last_row[idx["device_ts_a1"]]
        out["last_ts_match"] = int(out["csv_last_ts"]) == result["last_ts"]

    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=Path, help="会话目录（自动找 raw/csv）")
    parser.add_argument("--raw", type=Path, help="raw_uart_*.bin")
    parser.add_argument("--csv", type=Path, help="range_fft_iq_*.csv")
    parser.add_argument("--limit", type=int, default=None, help="只回放前 N 帧")
    parser.add_argument("--no-csv", action="store_true", help="只回放 raw，不解析 CSV")
    parser.add_argument("--json", type=Path, default=None, help="把汇总写到 JSON")
    args = parser.parse_args()

    if args.session:
        raw_path, csv_paths = find_session_files(args.session)
        if args.no_csv:
            csv_paths = []
    else:
        if not args.raw:
            parser.error("需要 --session 或 --raw")
        raw_path = args.raw
        csv_paths = [args.csv] if args.csv and not args.no_csv else []

    result = replay(raw_path, args.limit)

    print("== 雷达单路回放 ==")
    print(f"raw       : {result['raw']} ({result['bytes'] / 1e6:.1f} MB)")
    print(f"packets   : {result['packets']}")
    print(f"frames    : {result['frames']}")
    print(f"device ts : {result['first_ts']} -> {result['last_ts']}")
    print(f"dt median : {result['median_dt_ms']:.1f} ms  (fps≈{result['fps']:.2f})")
    print(f"正间隔    : {result['dt_min']} / {result['dt_max']} ms, 非 10ms={result['bad_dt']}")
    print(f"ts 回绕   : {result['ts_resets']} 次（本数据集约 21.47 s 一次，正常）")
    print(f"windows   : {result['windows']} (256 帧 / stride 128)")
    print(
        f"丢弃字节  : {result['discarded_bytes']} "
        f"({result['discarded_per_packet']:.2f}/packet；本数据集约 1/packet，正常)"
    )
    print(f"传输分隔符: {result['transport_separator_bytes']} 字节")
    print(f"不完整帧  : {result['incomplete_frames']}")
    print(f"乱序/重复 : {result['out_of_order_packets']} / {result['duplicate_packets']}")

    if csv_paths:
        cmp = compare_csv(csv_paths, result, args.limit)
        print("\n== CSV 对照 ==")
        print(f"csv       : {len(csv_paths)} 个 part")
        print(f"columns   : {cmp['columns']}（期望 167）")
        print(f"rows      : {cmp['rows']}  frames={result['frames']}  match={cmp['frame_count_match']}")
        print(
            f"首帧      : frame={cmp.get('csv_first_frame')} ts={cmp.get('csv_first_ts')} "
            f"parser_ts={result['first_ts']} match={cmp.get('first_ts_match')}"
        )
        if "first_iq_match" in cmp:
            print(
                "首帧 IQ   : "
                f"csv=({cmp['csv_first_i']},{cmp['csv_first_q']}) "
                f"parser=({cmp['parser_first_i']},{cmp['parser_first_q']}) "
                f"match={cmp['first_iq_match']}"
            )
        print(
            f"末帧      : frame={cmp.get('csv_last_frame')} ts={cmp.get('csv_last_ts')} "
            f"parser_ts={result['last_ts']} match={cmp.get('last_ts_match')}"
        )
        result["csv_compare"] = cmp

    # 报告用：不要把 numpy 数组写进 JSON
    result.pop("first_iq", None)
    result.pop("last_iq", None)

    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON: {args.json}")

    # 关键指标；60k 帧允许个位数的不完整帧/丢帧（采集停止、偶发丢包都正常）
    allowed = max(2, result["frames"] // 10000)
    ok = (
        result["frames"] > 0
        and result["incomplete_frames"] <= allowed
        and result["bad_dt"] <= allowed
        and result["out_of_order_packets"] == 0
        and result["duplicate_packets"] == 0
    )
    if csv_paths and "csv_compare" in result:
        ok = ok and result["csv_compare"]["columns"] == 167
        ok = ok and result["csv_compare"]["frame_count_match"]
        ok = ok and result["csv_compare"].get("first_iq_match", True)
        ok = ok and result["csv_compare"].get("last_ts_match", True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
