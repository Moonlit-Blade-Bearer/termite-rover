#!/usr/bin/env python3
"""PC 端虚拟 CAN 冒烟测试：不需要 USB-CAN。

用 python-can 的 virtual 接口模拟两个节点：
  - 主机（Jetson）发 PING；
  - RRC-M4 收到后回 ACK；
  - 主机校验 ACK。

用法：
    python scripts/can_virtual_smoke.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import can as python_can

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

from termite_bringup import can_protocol as proto  # noqa: E402

CHANNEL = "termite-can-smoke"


def send(bus: python_can.Bus, frame: proto.CanFrame) -> None:
    bus.send(python_can.Message(
        arbitration_id=frame.can_id,
        data=frame.data,
        is_extended_id=False,
    ))


def recv(bus: python_can.Bus, timeout: float = 1.0) -> proto.CanFrame:
    msg = bus.recv(timeout)
    if msg is None:
        raise TimeoutError("1 s 内没有收到 CAN 帧")
    return proto.CanFrame(msg.arbitration_id, bytes(msg.data))


def main() -> int:
    host = python_can.Bus(interface="virtual", channel=CHANNEL)
    rrc = python_can.Bus(interface="virtual", channel=CHANNEL)
    try:
        # 1) 主机发 PING
        command = proto.ping(seq=0)
        ping_frame = proto.encode_command(command)
        send(host, ping_frame)

        # 2) RRC 收 PING，回 ACK
        rx = recv(rrc)
        decoded = proto.decode_command(rx)
        assert decoded.cmd == proto.CMD_PING
        assert decoded.src == proto.NODE_JETSON
        assert decoded.dest == proto.NODE_RRC

        ack = proto.Ack(
            src=proto.NODE_RRC,
            dest=decoded.src,
            cmd=decoded.cmd,
            seq=decoded.seq,
            result=proto.RESULT_OK,
            data=bytes([1, 0, 0, 0]),  # 版本 1.0.0.0
        )
        ack_frame = proto.encode_ack(ack)
        send(rrc, ack_frame)

        # 3) 主机收 ACK
        rx = recv(host)
        decoded_ack = proto.decode_ack(rx)
        assert decoded_ack.src == proto.NODE_RRC
        assert decoded_ack.dest == proto.NODE_JETSON
        assert decoded_ack.cmd == proto.CMD_PING
        assert decoded_ack.seq == command.seq
        assert decoded_ack.result == proto.RESULT_OK
        assert proto.ack_u32(decoded_ack) == 1

        print("OK: PING -> ACK over python-can virtual bus")
        print(f"  PING id=0x{ping_frame.can_id:03X} data={ping_frame.data.hex(' ')}")
        print(f"  ACK  id=0x{ack_frame.can_id:03X} data={ack_frame.data.hex(' ')}")
        return 0
    finally:
        host.shutdown()
        rrc.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
