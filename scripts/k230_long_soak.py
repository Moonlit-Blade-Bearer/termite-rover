#!/usr/bin/env python3
"""K230 长稳 + 时间戳偏移复测（5–30 分钟）。

逐帧读取 $D，统计：
- frames / dets / bad_crc / bad_json / boot errors；
- 主机侧 FPS、帧间隔 P50/P95/max；
- K230 内部 fps（JSON 的 fps 字段）；
- ticks_ms offset 的 min/jitter，以及换算后的 age P50/P95；
- 每分钟分桶，便于看掉帧/错误是否随时间增长。

用法：
    python scripts/k230_long_soak.py --port COM13 --duration 300
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

import numpy as np  # noqa: E402
import serial  # noqa: E402
from serial.tools import list_ports  # noqa: E402

from termite_bringup import vision_core as vc  # noqa: E402


def find_k230_port() -> tuple[str | None, str]:
    for port in list_ports.comports():
        if "1209:ABD1" in (port.hwid or "").upper():
            return port.device, port.description or ""
    return None, ""


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    return round(float(np.percentile(values, q)), 2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--duration", type=float, default=300.0)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    port = args.port
    desc = ""
    if not port:
        port, desc = find_k230_port()
    if not port:
        print("没有找到 K230 USB CDC（VID:PID=1209:ABD1）")
        return 2

    try:
        ser = serial.Serial(port, args.baud, timeout=0.1)
    except Exception as exc:  # noqa: BLE001
        print(f"打开 {port} 失败：{exc}")
        return 2

    print(f"K230 {port} {desc}  duration={args.duration:.0f}s")
    estimator = vc.OffsetEstimator(maxlen=200)
    host_ns_list: list[int] = []
    frame_intervals_ms: list[float] = []
    internal_fps: list[float] = []
    ages_ms: list[float] = []
    offsets_ns: list[int] = []
    det_counts: list[int] = []
    scores: list[float] = []
    buckets: dict[int, dict] = {}
    bad_crc = bad_json = ready = boot_err = lines = 0
    buf = b""
    t0 = time.monotonic()
    last_host_ns = None

    try:
        while time.monotonic() - t0 < args.duration:
            chunk = ser.read(4096)
            if not chunk:
                continue
            buf += chunk
            if len(buf) > 65536:
                buf = buf[-8192:]
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                lines += 1
                if line.startswith(b"$READY"):
                    ready += 1
                if line.startswith(b"$ERR") or line.startswith(b"$STOP"):
                    boot_err += 1

                parsed = vc.parse_line(line)
                if parsed.status == vc.LINE_BAD_CRC:
                    bad_crc += 1
                    continue
                if parsed.status == vc.LINE_BAD_JSON:
                    bad_json += 1
                    continue
                if parsed.status != vc.LINE_OK:
                    continue

                try:
                    frame = vc.parse_frame(parsed.data)
                except Exception:  # noqa: BLE001
                    bad_json += 1
                    continue

                host_ns = time.time_ns()
                host_ns_list.append(host_ns)
                if last_host_ns is not None:
                    frame_intervals_ms.append((host_ns - last_host_ns) / 1e6)
                last_host_ns = host_ns

                if frame.tick_ms is not None:
                    stamp_ns = estimator.update(frame.tick_ms, host_ns)
                    ages_ms.append((host_ns - stamp_ns) / 1e6)
                    offsets_ns.append(host_ns - int(frame.tick_ms) * 1_000_000)

                raw_fps = parsed.data.get("fps")
                if isinstance(raw_fps, (int, float)):
                    internal_fps.append(float(raw_fps))

                n_det = len(frame.detections)
                det_counts.append(n_det)
                for det in frame.detections:
                    scores.append(det.score)

                minute = int((time.monotonic() - t0) // 60)
                bucket = buckets.setdefault(minute, {
                    "frames": 0, "dets": 0, "bad_crc": 0, "bad_json": 0,
                })
                bucket["frames"] += 1
                bucket["dets"] += n_det
    except Exception as exc:  # noqa: BLE001
        print(f"串口读取异常：{exc}")
    finally:
        ser.close()

    elapsed = max(time.monotonic() - t0, 1e-6)
    frames = len(host_ns_list)
    intervals = frame_intervals_ms
    stats = {
        "port": port,
        "duration_s": round(elapsed, 1),
        "lines": lines,
        "ready": ready,
        "frames": frames,
        "dets": int(sum(det_counts)),
        "frames_with_det": int(sum(1 for n in det_counts if n)),
        "bad_crc": bad_crc,
        "bad_json": bad_json,
        "boot_err": boot_err,
        "host_fps": round(frames / elapsed, 3),
        "internal_fps_median": round(float(np.median(internal_fps)), 2) if internal_fps else None,
        "interval_p50_ms": pct(intervals, 50),
        "interval_p95_ms": pct(intervals, 95),
        "interval_max_ms": round(max(intervals), 2) if intervals else None,
        "offset_min_ms": round(min(offsets_ns) / 1e6, 2) if offsets_ns else None,
        "offset_jitter_ms": round((max(offsets_ns) - min(offsets_ns)) / 1e6, 2) if len(offsets_ns) > 1 else 0.0,
        "age_p50_ms": pct(ages_ms, 50),
        "age_p95_ms": pct(ages_ms, 95),
        "age_max_ms": round(max(ages_ms), 2) if ages_ms else None,
        "score_min": round(min(scores), 4) if scores else None,
        "score_max": round(max(scores), 4) if scores else None,
        "per_minute": {str(k): v for k, v in sorted(buckets.items())},
    }

    print("\n== K230 长稳/延迟 ==")
    print(f"frames={stats['frames']} dets={stats['dets']} "
          f"frames_with_det={stats['frames_with_det']} lines={lines}")
    print(f"host_fps={stats['host_fps']}  internal_fps={stats['internal_fps_median']}")
    print(f"interval p50/p95/max = {stats['interval_p50_ms']}/"
          f"{stats['interval_p95_ms']}/{stats['interval_max_ms']} ms")
    print(f"offset min={stats['offset_min_ms']} ms  jitter={stats['offset_jitter_ms']} ms")
    print(f"age p50/p95/max = {stats['age_p50_ms']}/{stats['age_p95_ms']}/"
          f"{stats['age_max_ms']} ms")
    print(f"bad_crc={bad_crc} bad_json={bad_json} ready={ready} boot_err={boot_err}")
    if scores:
        print(f"score range={min(scores):.3f}-{max(scores):.3f}")
    for minute, b in stats["per_minute"].items():
        print(f"  min {minute:>2}: frames={b['frames']:4d} dets={b['dets']:4d} "
              f"bad={b['bad_crc'] + b['bad_json']}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print("JSON:", args.json)

    ok = (
        frames > 0
        and bad_crc == 0
        and bad_json == 0
        and stats["host_fps"] >= 6.0
        and (stats["interval_p95_ms"] or 1e9) <= 250.0
    )
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
