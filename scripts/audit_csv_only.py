#!/usr/bin/env python3
"""140 个 CSV-only 会话深度校验。

manifest 已确认这些会话没有 raw、只有 CSV。这里再逐行检查：

- 167 列表头；
- 每行字段数；
- frame_id 跨 part 连续（0..N-1）；
- host_time_ns 单调不减；
- device_ts_a1..a4 可解析为 uint32；
- IQ 抽样值在 int16 范围内。

用法：
    python scripts/audit_csv_only.py --workers 4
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
RANGE_BINS = 20
ANTENNAS = 4
META_COLS = 7


def expected_header() -> list[str]:
    cols = ["frame_id", "host_time_ns", "host_time_iso_utc"]
    cols += [f"device_ts_a{a}" for a in range(1, ANTENNAS + 1)]
    for ant in range(1, ANTENNAS + 1):
        for bin_idx in range(RANGE_BINS):
            cols += [
                f"a{ant}_b{bin_idx:02d}_i",
                f"a{ant}_b{bin_idx:02d}_q",
            ]
    return cols


EXPECTED_HEADER = expected_header()
IQ_START = META_COLS
IQ_END = META_COLS + ANTENNAS * RANGE_BINS * 2


def check_session(session_str: str, limit: int | None = None) -> dict:
    session = Path(session_str)
    csv_files = sorted(session.glob("range_fft_iq_*.csv"))
    result = {
        "session": str(session),
        "parts": len(csv_files),
        "rows": 0,
        "header_bad": 0,
        "field_count_bad": 0,
        "frame_id_bad": 0,
        "host_time_bad": 0,
        "device_ts_bad": 0,
        "iq_bad": 0,
        "iq_checked_rows": 0,
        "iq_min": None,
        "iq_max": None,
        "error": "",
    }

    expected_frame = 0
    prev_host_ns = None
    rows_seen = 0

    try:
        for path in csv_files:
            with path.open("r", encoding="utf-8", newline="") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                if header != EXPECTED_HEADER:
                    result["header_bad"] += 1

                for row in reader:
                    if not row:
                        continue
                    rows_seen += 1
                    if limit is not None and rows_seen > limit:
                        break
                    result["rows"] += 1

                    if len(row) != len(EXPECTED_HEADER):
                        result["field_count_bad"] += 1
                        continue

                    try:
                        frame_id = int(row[0])
                    except ValueError:
                        result["frame_id_bad"] += 1
                        frame_id = -1
                    if frame_id != expected_frame:
                        result["frame_id_bad"] += 1
                    expected_frame += 1

                    try:
                        host_ns = int(row[1])
                        if prev_host_ns is not None and host_ns < prev_host_ns:
                            result["host_time_bad"] += 1
                        prev_host_ns = host_ns
                    except ValueError:
                        result["host_time_bad"] += 1

                    for idx in range(3, 3 + ANTENNAS):
                        try:
                            ts = int(row[idx])
                            if not 0 <= ts <= 0xFFFFFFFF:
                                result["device_ts_bad"] += 1
                        except ValueError:
                            result["device_ts_bad"] += 1

                    # 抽样检查 IQ，避免 140×60k×160 全量 int 转换太慢
                    if result["rows"] == 1 or result["rows"] % 500 == 0:
                        result["iq_checked_rows"] += 1
                        for value in row[IQ_START:IQ_END]:
                            try:
                                number = int(value)
                            except ValueError:
                                result["iq_bad"] += 1
                                continue
                            if not -32768 <= number <= 32767:
                                result["iq_bad"] += 1
                            if result["iq_min"] is None or number < result["iq_min"]:
                                result["iq_min"] = number
                            if result["iq_max"] is None or number > result["iq_max"]:
                                result["iq_max"] = number

                if limit is not None and rows_seen > limit:
                    break
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=None, help="每会话最多检查 N 行")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    root = args.root
    out_path = args.out or (root / "out" / "csv_only_audit.json")
    manifest = list(csv.DictReader(
        (root / "manifest.csv").open("r", encoding="utf-8-sig", newline="")
    ))
    sessions = sorted(
        r["session_rel"] for r in manifest
        if r["status"] == "csv_only_ok"
    )
    if not sessions:
        print("manifest 里没有 csv_only_ok 会话")
        return 1

    print(f"csv-only sessions={len(sessions)} workers={args.workers}")
    started = time.time()
    results = []
    workers = max(1, min(args.workers, os.cpu_count() or 1))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(check_session, str(root / rel), args.limit): rel
            for rel in sessions
        }
        for done, future in enumerate(as_completed(futures), 1):
            results.append(future.result())
            if done % 20 == 0 or done == len(sessions):
                print(f"  {done}/{len(sessions)}  {time.time() - started:.1f}s")

    results.sort(key=lambda r: r["session"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    bad = [
        r for r in results
        if r["error"] or r["header_bad"] or r["field_count_bad"]
        or r["frame_id_bad"] or r["host_time_bad"] or r["device_ts_bad"]
        or r["iq_bad"]
    ]
    total_rows = sum(r["rows"] for r in results)
    print("\n== CSV-only 深检 ==")
    print(f"sessions : {len(results)}")
    print(f"parts    : {sum(r['parts'] for r in results)}")
    print(f"rows     : {total_rows}")
    print(f"bad sessions : {len(bad)}")
    if bad:
        for r in bad[:10]:
            print(f"  {r['session']}: "
                  f"header={r['header_bad']} fields={r['field_count_bad']} "
                  f"frame={r['frame_id_bad']} host={r['host_time_bad']} "
                  f"ts={r['device_ts_bad']} iq={r['iq_bad']} err={r['error']}")
    print(f"JSON: {out_path}")
    print("结果:", "PASS" if not bad else "FAIL")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
