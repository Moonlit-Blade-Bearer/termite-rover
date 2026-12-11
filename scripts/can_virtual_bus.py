#!/usr/bin/env python3
"""3 节点 CAN 虚拟总线（压缩时间，不需要 USB-CAN / ROS）。

节点：
  0x1 Jetson（只做 PeerMonitor + 发命令）
  0x2 RRC-M4
  0x3 辅助传感器节点

模拟 600 s：
  - 两个节点 1 Hz 心跳；
  - Jetson 每 5 s 发 PING，10 s 改上报周期，20 s 启动传感器，30 s 读参数；
  - 210 s 在 RRC Bus-Off 状态下发 SET_REPORT_PERIOD，应被拒绝；
  - 220 s 清错误；
  - 120–150 s 丢掉传感器心跳，验证 3 s 离线 + 恢复上线。

用法：
    python scripts/can_virtual_bus.py
    python scripts/can_virtual_bus.py --duration 300 --json out/can_virtual_bus.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

from termite_bringup import can_node  # noqa: E402
from termite_bringup import can_protocol as can  # noqa: E402


def deliver(nodes: dict[int, can_node.CanNode], command: can.Command,
            stats: dict) -> None:
    frame = can.encode_command(command)
    stats["commands"] += 1

    if command.dest == can.NODE_BROADCAST:
        targets = list(nodes.values())
    else:
        node = nodes.get(command.dest)
        targets = [node] if node else []

    for node in targets:
        for response in node.handle_frame(frame):
            try:
                ack = can.decode_ack(response)
            except ValueError:
                stats["bad_responses"] += 1
                continue
            stats["acks"] += 1
            stats["ack_results"][ack.result] += 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, default=600.0, help="模拟秒数")
    ap.add_argument("--step-ms", type=int, default=10)
    ap.add_argument("--json", type=Path, default=None)
    args = ap.parse_args()
    if args.duration <= 0 or args.step_ms <= 0:
        ap.error("duration/step-ms must be > 0")

    rrc = can_node.CanNode(can.NODE_RRC, boot_ms=100, start_ms=0)
    sensor = can_node.CanNode(can.NODE_SENSOR, boot_ms=100, start_ms=0)
    nodes = {can.NODE_RRC: rrc, can.NODE_SENSOR: sensor}
    host = can_node.PeerMonitor(local_id=can.NODE_JETSON, timeout_ms=3000)
    host_seq = can.SeqCounter()

    stats = {
        "heartbeats": 0,
        "commands": 0,
        "acks": 0,
        "bad_responses": 0,
        "ack_results": Counter(),
        "events": Counter(),
        "dropped_sensor_heartbeats": 0,
        "rrc_bus_off_heartbeats": 0,
    }

    offline_start = 120_000
    offline_end = 150_000
    bus_off_at = 200_000
    clear_at = 220_000

    next_ping = 5_000
    next_period = 10_000
    next_sensor = 20_000
    next_get = 30_000
    next_rejected = 210_000
    next_clear = clear_at

    duration_ms = int(args.duration * 1000)
    wall_start = time.time()
    for now in range(0, duration_ms + 1, args.step_ms):
        # 节点心跳
        for node in nodes.values():
            for frame in node.tick(now):
                if node.node_id == can.NODE_SENSOR and offline_start <= now < offline_end:
                    stats["dropped_sensor_heartbeats"] += 1
                    continue

                stats["heartbeats"] += 1
                hb = can.decode_heartbeat(frame)
                if hb.flags & can.FLAG_BUS_OFF:
                    stats["rrc_bus_off_heartbeats"] += 1

                for event in host.on_frame(frame, now):
                    stats["events"][can.decode_event(event).event_code] += 1

        # 离线检测
        for event in host.poll(now):
            stats["events"][can.decode_event(event).event_code] += 1

        # 定时命令
        if now >= next_ping:
            deliver(nodes, can.ping(seq=host_seq.next()), stats)
            next_ping += 5_000
        if now >= next_period:
            deliver(nodes, can.set_report_period(
                50, dest=can.NODE_RRC, seq=host_seq.next()), stats)
            next_period = 10**18
        if now >= next_sensor:
            deliver(nodes, can.sensor_start(
                0, dest=can.NODE_SENSOR, seq=host_seq.next()), stats)
            next_sensor = 10**18
        if now >= next_get:
            deliver(nodes, can.get_param(
                can.PARAM_REPORT_PERIOD, dest=can.NODE_RRC, seq=host_seq.next()), stats)
            next_get = 10**18
        if now >= next_rejected:
            deliver(nodes, can.set_report_period(
                100, dest=can.NODE_RRC, seq=host_seq.next()), stats)
            next_rejected = 10**18
        if now >= next_clear:
            deliver(nodes, can.clear_error(
                dest=can.NODE_RRC, seq=host_seq.next()), stats)
            next_clear = 10**18

        # 状态注入
        if now == bus_off_at:
            rrc.report_bus_off()
        if now == clear_at:
            # clear_error 命令在下一行交付前先保持 ERROR，交付后节点自己回 OK
            pass

    online = host.online_ids()
    ack_ok = stats["ack_results"][can.RESULT_OK]
    ack_rejected = stats["ack_results"][can.RESULT_REJECTED]
    ok = (
        stats["heartbeats"] > 1000
        and stats["acks"] >= stats["commands"]
        and ack_ok >= 3
        and ack_rejected >= 1
        and stats["bad_responses"] == 0
        and stats["events"][can.EVENT_NODE_OFFLINE] >= 1
        and stats["events"][can.EVENT_NODE_ONLINE] >= 2
        and stats["rrc_bus_off_heartbeats"] > 0
        and online == [can.NODE_RRC, can.NODE_SENSOR]
        and rrc.state == can.STATE_OK
        and sensor.state == can.STATE_OK
    )

    summary = {
        "duration_s": args.duration,
        "step_ms": args.step_ms,
        "wall_s": round(time.time() - wall_start, 2),
        "heartbeats": stats["heartbeats"],
        "commands": stats["commands"],
        "acks": stats["acks"],
        "ack_ok": ack_ok,
        "ack_rejected": ack_rejected,
        "bad_responses": stats["bad_responses"],
        "ack_results": {str(k): v for k, v in sorted(stats["ack_results"].items())},
        "events": {str(k): v for k, v in sorted(stats["events"].items())},
        "dropped_sensor_heartbeats": stats["dropped_sensor_heartbeats"],
        "rrc_bus_off_heartbeats": stats["rrc_bus_off_heartbeats"],
        "online_ids": online,
        "rrc_state": rrc.state,
        "sensor_state": sensor.state,
        "ok": bool(ok),
    }

    print("== CAN 3 节点虚拟总线 ==")
    print(f"模拟时长: {args.duration:.0f}s  step={args.step_ms}ms  "
          f"wall={summary['wall_s']:.2f}s")
    print(f"心跳: {summary['heartbeats']}  命令: {summary['commands']}  应答: {summary['acks']}")
    print(f"ack OK: {ack_ok}  REJECTED: {ack_rejected}  bad: {summary['bad_responses']}")
    print(f"事件: {summary['events']}")
    print(f"在线节点: {online}  RRC={rrc.state}  Sensor={sensor.state}")
    print(f"传感器丢弃心跳: {summary['dropped_sensor_heartbeats']}  "
          f"RRC bus-off 心跳: {summary['rrc_bus_off_heartbeats']}")
    print("结果:", "PASS" if ok else "FAIL")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"JSON: {args.json}")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
