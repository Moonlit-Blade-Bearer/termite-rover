#!/usr/bin/env python3
"""用 cantools 校验 can/termite.dbc 与 Python 编解码逐字节一致。

需要：
    pip install cantools

用法：
    python scripts/can_dbc_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import cantools

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ros2_ws" / "src" / "termite_bringup"))

from termite_bringup import can_protocol as proto  # noqa: E402

DBC = ROOT / "can" / "termite.dbc"


def check(name: str, frame: proto.CanFrame, values: dict) -> None:
    message = db.get_message_by_name(name)
    if message.frame_id != frame.can_id:
        raise AssertionError(
            f"{name}: ID 不一致 DBC=0x{message.frame_id:03X} Python=0x{frame.can_id:03X}"
        )

    encoded = message.encode(values, scaling=True, padding=False)
    if encoded != frame.data:
        raise AssertionError(
            f"{name}: 字节不一致\n"
            f"  DBC   : {encoded.hex(' ')}\n"
            f"  Python: {frame.data.hex(' ')}"
        )

    decoded = message.decode(frame.data, scaling=True, decode_choices=False)
    for key, expected in values.items():
        actual = decoded[key]
        if actual != expected:
            raise AssertionError(f"{name}.{key}: DBC={actual} Python={expected}")

    print(f"OK  {name:16s} id=0x{frame.can_id:03X}  {frame.data.hex(' ')}")


db = cantools.database.load_file(DBC)

# 1) 心跳
hb = proto.Heartbeat(
    src=proto.NODE_RRC, seq=3, state=proto.STATE_OK,
    error_code=0, flags=0, uptime_s=0x1234, tec=5, rec=6,
)
check("Heartbeat", proto.encode_heartbeat(hb), {
    "Src": 2, "Seq": 3, "State": 1, "ErrorCode": 0, "Flags": 0,
    "Uptime": 0x1234, "TEC": 5, "REC": 6,
})

# 2) PING
cmd = proto.ping(seq=0)
check("CommandRRC", proto.encode_command(cmd), {
    "Src": 1, "Seq": 0, "Cmd": proto.CMD_PING,
    "Arg0": 0, "Arg1": 0, "Arg2": 0, "Arg3": 0, "Arg4": 0, "Arg5": 0,
})

# 3) ACK
ack = proto.Ack(
    src=proto.NODE_RRC, dest=proto.NODE_JETSON, cmd=proto.CMD_PING, seq=0,
    result=proto.RESULT_OK, data=bytes([1, 2, 3, 4]),
)
check("Ack", proto.encode_ack(ack), {
    "Src": 2, "Seq": 0, "Cmd": 1, "Result": 0, "DataLen": 4, "Data": 0x04030201,
})

# 4) 毫米波
target = proto.MmwaveTarget(
    src=proto.NODE_SENSOR, sensor_id=1, target_id=2,
    range_mm=1234, velocity_mm_s=-56, angle_deg=-12, confidence=87, seq=4,
)
check("MmwaveTarget", proto.encode_mmwave(target), {
    "Src": 3, "Seq": 4, "SensorId": 1, "TargetId": 2,
    "Range": 1234, "Velocity": -56, "Angle": -12, "Confidence": 87,
})

# 5) 环境量
env = proto.Environment(
    src=proto.NODE_SENSOR, sensor_id=1, channel=2,
    temperature_c_x100=-1234, humidity_rh_x100=4567, acoustic_dba_x10=345, seq=5,
)
check("Environment", proto.encode_environment(env), {
    "Src": 3, "Seq": 5, "SensorId": 1, "Channel": 2,
    "Temperature": -1234, "Humidity": 4567, "Acoustic": 345,
})

# 6) 事件
event = proto.Event(
    src=proto.NODE_RRC, dest=proto.NODE_JETSON, event_code=5,
    event_data=0x1234, timestamp_ms=0x12345678, seq=6,
)
check("EventJetson", proto.encode_event(event), {
    "Src": 2, "Seq": 6, "EventCode": 5,
    "EventData": 0x1234, "Timestamp": 0x12345678,
})

# 7) 时间同步
ts = proto.TimeSync(
    src=proto.NODE_JETSON, flags=1, unix_ms=0x12345678, sub_ms=999, seq=7,
)
check("TimeSync", proto.encode_time_sync(ts), {
    "Src": 1, "Seq": 7, "Flags": 1,
    "UnixMs": 0x12345678, "SubMs": 999,
})

print(f"\nDBC OK: {len(db.messages)} messages, 全部与 can_protocol 逐字节一致")
