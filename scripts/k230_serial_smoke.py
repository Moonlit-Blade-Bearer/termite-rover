#!/usr/bin/env python3
"""K230 USB CDC 桌面冒烟：读 $D 帧，校验 CRC/JSON，统计检测数/FPS。

K230 正常跑 `main.py` 时会打印：
    $BOOT termite-k230
    $READY ...
    $D,<seq>,<json>,<crc16>
每次 `$D` 一行。

用法：
    python scripts/k230_serial_smoke.py                 # 自动找 1209:ABD1
    python scripts/k230_serial_smoke.py --port COM13 --duration 10
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

import serial  # noqa: E402
from serial.tools import list_ports  # noqa: E402

from termite_bringup import vision_core as vc  # noqa: E402


def find_k230_port() -> tuple[str | None, str]:
    for port in list_ports.comports():
        hwid = (port.hwid or "").upper()
        if "1209:ABD1" in hwid:
            return port.device, port.description or ""
    return None, ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=None, help="默认自动找 VID:PID=1209:ABD1")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--duration", type=float, default=10.0)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()

    port = args.port
    desc = ""
    if not port:
        port, desc = find_k230_port()
    if not port:
        print("没有找到 K230 USB CDC（VID:PID=1209:ABD1）。")
        print("检查：USB 数据线（不是只充电线）、K230 已上电、设备管理器里没有 Code 45。")
        return 2

    try:
        ser = serial.Serial(port, args.baud, timeout=0.1)
    except Exception as exc:  # noqa: BLE001
        print(f"打开 {port} 失败：{exc}")
        print("如果设备管理器显示 Unknown/Code 45，先重新插拔 USB 或换数据线。")
        return 2

    print(f"K230 port={port} {desc} baud={args.baud} duration={args.duration:.0f}s")
    stats = {
        "port": port,
        "duration_s": args.duration,
        "lines": 0,
        "ready": 0,
        "frames": 0,
        "detections": 0,
        "bad_crc": 0,
        "bad_json": 0,
        "ignore": 0,
        "boot_err": 0,
        "fps": None,
        "sample_det": None,
    }
    first_frame_t = None
    last_frame_t = None
    last_tick = None
    samples = []
    buf = b""
    t0 = time.monotonic()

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
                stats["lines"] += 1
                if line.startswith(b"$READY"):
                    stats["ready"] += 1
                if line.startswith(b"$ERR") or line.startswith(b"$STOP"):
                    stats["boot_err"] += 1

                parsed = vc.parse_line(line)
                if parsed.status == vc.LINE_BAD_CRC:
                    stats["bad_crc"] += 1
                    continue
                if parsed.status == vc.LINE_BAD_JSON:
                    stats["bad_json"] += 1
                    continue
                if parsed.status != vc.LINE_OK:
                    stats["ignore"] += 1
                    continue

                try:
                    frame = vc.parse_frame(parsed.data)
                except Exception as exc:  # noqa: BLE001
                    stats["bad_json"] += 1
                    if len(samples) < 3:
                        samples.append(f"parse_frame error: {exc}")
                    continue

                now = time.monotonic()
                if first_frame_t is None:
                    first_frame_t = now
                last_frame_t = now
                last_tick = frame.tick_ms
                stats["frames"] += 1
                stats["detections"] += len(frame.detections)
                if stats["sample_det"] is None and frame.detections:
                    d = frame.detections[0]
                    stats["sample_det"] = {
                        "class_id": d.class_id,
                        "center_x": round(d.center_x, 4),
                        "center_y": round(d.center_y, 4),
                        "size_x": round(d.size_x, 4),
                        "size_y": round(d.size_y, 4),
                        "score": round(d.score, 4),
                    }
                if len(samples) < 3:
                    samples.append(line[:180].decode(errors="replace"))
    finally:
        ser.close()

    if stats["frames"] >= 2 and last_frame_t > first_frame_t:
        stats["fps"] = round(stats["frames"] / (last_frame_t - first_frame_t), 2)

    stats["samples"] = samples
    stats["last_tick_ms"] = last_tick
    print("\n== K230 串口冒烟 ==")
    print(f"lines={stats['lines']}  ready={stats['ready']}  frames={stats['frames']}  "
          f"dets={stats['detections']}  fps={stats['fps']}")
    print(f"bad_crc={stats['bad_crc']}  bad_json={stats['bad_json']}  "
          f"ignore={stats['ignore']}  boot_err={stats['boot_err']}")
    if stats["sample_det"]:
        print("sample_det:", stats["sample_det"])
    for s in samples:
        print("  sample:", s)

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print("JSON:", args.json)

    ok = (
        stats["frames"] > 0
        and stats["bad_crc"] == 0
        and stats["bad_json"] == 0
    )
    print("结果:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
