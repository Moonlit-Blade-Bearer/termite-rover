#!/usr/bin/env python3
"""构建 747 会话的数据集 manifest。

- 有 raw 的会话：复用 `out/radar_replay_summary.csv`，没有就现场回放；
- 只有 CSV 的会话（RTC 失效）：校验 167 列表头、行数与 capture_summary；
- 3 个空 raw：标成 empty_raw / exclude=1；
- 输出 `out/dataset_manifest.csv`，可选复制到数据集根目录。

用法：
    python scripts/build_dataset_manifest.py --workers 4
    python scripts/build_dataset_manifest.py --replay-summary out/radar_replay_summary.csv --copy-to-dataset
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

RANGE_BINS = 20
ANTENNAS = 4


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


def validate_csv(paths: list[Path]) -> dict:
    header_ok = True
    rows = 0
    first_frame = None
    last_frame = None
    bad_parts = []

    for path in paths:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header != EXPECTED_HEADER:
                header_ok = False
                bad_parts.append(f"{path.name}:header")
            part_rows = 0
            for row in reader:
                if not row:
                    continue
                if first_frame is None:
                    first_frame = row[0]
                last_frame = row[0]
                part_rows += 1
            rows += part_rows
            if part_rows == 0:
                bad_parts.append(f"{path.name}:empty")

    return {
        "header_ok": header_ok,
        "rows": rows,
        "first_frame": first_frame,
        "last_frame": last_frame,
        "bad_parts": bad_parts,
    }


def load_metadata(session: Path, root: Path) -> dict:
    meta_path = session / "session_metadata.json"
    meta = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))

    rel = session.relative_to(root).parts
    return {
        "session_rel": str(session.relative_to(root)),
        "group": rel[0] if len(rel) > 0 else "",
        "wood": rel[1] if len(rel) > 1 else "",
        "location": rel[2] if len(rel) > 2 else "",
        "moisture": rel[3] if len(rel) > 3 else "",
        "session": rel[4] if len(rel) > 4 else session.name,
        "session_id": meta.get("session_id", ""),
        "termite_present": meta.get("termite_present", ""),
        "thickness_mm": meta.get("board_thickness_mm", ""),
        "moisture_percent": meta.get("moisture_percent", ""),
        "wood_type": meta.get("wood_type", ""),
        "collection_time_local": meta.get("collection_time_local", ""),
    }


def process_session(session_str: str, root_str: str, replay_frames: dict[str, int] | None) -> dict:
    session = Path(session_str)
    root = Path(root_str)
    info = load_metadata(session, root)

    raw_files = sorted(session.glob("raw_uart_*.bin"))
    csv_files = sorted(session.glob("range_fft_iq_*.csv"))
    summary_path = session / "capture_summary.json"
    expected_frames = None
    summary = {}
    if summary_path.is_file():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        expected_frames = summary.get("completed_frames")

    raw_bytes = sum(p.stat().st_size for p in raw_files)
    raw_frames = None
    raw_error = ""
    if raw_files and raw_bytes > 0:
        key = str(session)
        if replay_frames is not None and key in replay_frames:
            raw_frames = replay_frames[key]
        else:
            try:
                result = radar_replay.replay(raw_files[0])
                raw_frames = result["frames"]
            except Exception as exc:  # noqa: BLE001
                raw_error = f"{type(exc).__name__}: {exc}"

    csv_info = {"header_ok": None, "rows": None, "first_frame": None,
                "last_frame": None, "bad_parts": []}
    if csv_files and (not raw_files or raw_bytes == 0):
        # 只有 CSV，或 raw 为空：都需要逐行校验 CSV
        csv_info = validate_csv(csv_files)
    elif csv_files:
        # 有正常 raw 的不逐行扫 CSV，只记录 part 数
        csv_info["rows"] = None

    frame_match = None
    if expected_frames is not None:
        if raw_frames is not None:
            frame_match = raw_frames == expected_frames
        elif csv_info["rows"] is not None:
            frame_match = csv_info["rows"] == expected_frames

    if raw_error:
        status = "raw_error"
    elif raw_files and raw_bytes == 0:
        status = "empty_raw"
    elif raw_frames is not None and frame_match is False:
        status = "raw_mismatch"
    elif raw_frames is not None:
        status = "ok_raw"
    elif csv_files:
        status = "csv_only_ok" if (csv_info["header_ok"] and frame_match is not False) else "csv_only_bad"
    else:
        status = "missing"

    notes = []
    if raw_error:
        notes.append(raw_error)
    if csv_info["bad_parts"]:
        notes.append(";".join(csv_info["bad_parts"][:3]))
    if frame_match is False:
        notes.append(f"frames/rows={raw_frames if raw_frames is not None else csv_info['rows']} expected={expected_frames}")

    return {
        **info,
        "raw_exists": bool(raw_files),
        "raw_bytes": raw_bytes,
        "raw_frames": raw_frames,
        "csv_parts": len(csv_files),
        "csv_rows": csv_info["rows"],
        "csv_header_ok": csv_info["header_ok"],
        "first_frame": csv_info["first_frame"],
        "last_frame": csv_info["last_frame"],
        "expected_frames": expected_frames,
        "frame_match": frame_match,
        "status": status,
        "exclude": 1 if status in ("empty_raw", "raw_mismatch", "raw_error", "missing") else 0,
        "notes": " | ".join(notes),
    }


def load_replay_summary(path: Path | None) -> dict[str, int] | None:
    if path is None or not path.is_file():
        return None
    mapping: dict[str, int] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            try:
                mapping[row["session"]] = int(row["frames"])
            except (KeyError, ValueError):
                continue
    return mapping


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path(r"E:\白蚁\白蚁数据集"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--replay-summary", type=Path,
                        default=ROOT / "out" / "radar_replay_summary.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "dataset_manifest.csv")
    parser.add_argument("--copy-to-dataset", action="store_true",
                        help="同时复制到 <root>/manifest.csv")
    args = parser.parse_args()

    if not args.root.is_dir():
        print(f"数据集不存在：{args.root}")
        return 1

    sessions = sorted({p.parent for p in args.root.rglob("session_metadata.json")})
    print(f"sessions={len(sessions)} workers={args.workers}")
    replay_frames = load_replay_summary(args.replay_summary)
    if replay_frames is None:
        print(f"未找到回放汇总，raw 会话将现场回放：{args.replay_summary}")
    else:
        print(f"复用回放汇总：{args.replay_summary} ({len(replay_frames)} 行)")

    started = time.time()
    results: list[dict] = []
    workers = max(1, min(args.workers, os.cpu_count() or 1))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(process_session, str(session), str(args.root), replay_frames): session
            for session in sessions
        }
        for done, future in enumerate(as_completed(futures), 1):
            results.append(future.result())
            if done % 50 == 0 or done == len(sessions):
                elapsed = time.time() - started
                print(f"  {done}/{len(sessions)}  {elapsed:.1f}s")

    results.sort(key=lambda r: r["session"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    if args.copy_to_dataset:
        dataset_manifest = args.root / "manifest.csv"
        dataset_manifest.write_bytes(args.out.read_bytes())
        print(f"复制到数据集根目录：{dataset_manifest}")

    from collections import Counter
    counts = Counter(r["status"] for r in results)
    print("\n== manifest ==")
    print(f"sessions : {len(results)}")
    print(f"elapsed  : {time.time() - started:.1f}s")
    print(f"output   : {args.out}")
    for status, count in sorted(counts.items()):
        print(f"  {status:16s} {count}")
    print(f"exclude  : {sum(r['exclude'] for r in results)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
