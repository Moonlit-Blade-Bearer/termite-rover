#!/usr/bin/env python3
"""can_protocol 纯逻辑测试（不需要 CAN 硬件 / ROS）。"""
import struct

import pytest

from termite_bringup import can_protocol as can


# ---------------------------------------------------------------- ID


def test_id_layout_known_values():
    assert can.ID_HEARTBEAT == 0x10F
    assert can.command_id(can.NODE_RRC) == 0x232
    assert can.ack_id(can.NODE_JETSON) == 0x241
    assert can.ID_MMWAVE == 0x311
    assert can.ID_ENVIRONMENT == 0x421
    assert can.ID_EVENT == 0x15F
    assert can.ID_TIME_SYNC == 0x57F

    assert can.parse_id(0x232) == (can.PRIO_COMMAND, can.TYPE_COMMAND, can.NODE_RRC)
    assert can.parse_id(0x311) == (can.PRIO_SENSOR_FAST, can.TYPE_MMWAVE, can.NODE_JETSON)


def test_id_validation():
    with pytest.raises(ValueError):
        can.make_id(8, can.TYPE_HEARTBEAT, can.NODE_JETSON)
    with pytest.raises(ValueError):
        can.make_id(can.PRIO_STATUS, 0x10, can.NODE_JETSON)
    with pytest.raises(ValueError):
        can.make_id(can.PRIO_STATUS, can.TYPE_HEARTBEAT, 0)
    with pytest.raises(ValueError):
        can.make_id(can.PRIO_STATUS, can.TYPE_HEARTBEAT, 0x10)
    with pytest.raises(ValueError):
        can.parse_id(0x800)


def test_can_frame_validation():
    with pytest.raises(ValueError):
        can.CanFrame(0x800, b"\x00" * 8)
    with pytest.raises(ValueError):
        can.CanFrame(0x100, b"\x00" * 9)


# ---------------------------------------------------------------- 心跳


def test_heartbeat_roundtrip_and_bytes():
    hb = can.Heartbeat(
        src=can.NODE_RRC,
        seq=3,
        state=can.STATE_OK,
        error_code=0,
        flags=0,
        uptime_s=0x1234,
        tec=5,
        rec=6,
    )
    frame = can.encode_heartbeat(hb)
    assert frame.can_id == 0x10F
    assert frame.data.hex(" ") == "32 01 00 00 34 12 05 06"
    assert can.decode_heartbeat(frame) == hb


def test_heartbeat_validation():
    with pytest.raises(ValueError):
        can.Heartbeat(src=0)
    with pytest.raises(ValueError):
        can.Heartbeat(src=2, seq=16)
    with pytest.raises(ValueError):
        can.Heartbeat(src=2, state=5)
    with pytest.raises(ValueError):
        can.Heartbeat(src=2, uptime_s=0x10000)


def test_heartbeat_dest_must_be_broadcast():
    frame = can.encode_heartbeat(can.Heartbeat(src=can.NODE_RRC))
    bad = can.CanFrame(can.make_id(can.PRIO_STATUS, can.TYPE_HEARTBEAT, can.NODE_JETSON),
                       frame.data)
    with pytest.raises(ValueError):
        can.decode_heartbeat(bad)


def test_heartbeat_rejects_zero_src():
    data = bytes([0x30, 1, 0, 0, 0, 0, 0, 0])  # seq=3, src=0
    with pytest.raises(ValueError):
        can.decode_heartbeat(can.CanFrame(0x10F, data))


# ---------------------------------------------------------------- 命令


def test_ping_known_bytes():
    frame = can.encode_command(can.ping(seq=0))
    assert frame.can_id == 0x232
    assert frame.data.hex(" ") == "01 01 00 00 00 00 00 00"

    decoded = can.decode_command(frame)
    assert decoded.src == can.NODE_JETSON
    assert decoded.dest == can.NODE_RRC
    assert decoded.cmd == can.CMD_PING
    assert decoded.seq == 0
    assert decoded.args == b"\x00" * 6


def test_command_helpers():
    frame = can.encode_command(can.set_report_period(100))
    assert frame.data.hex(" ") == "01 02 64 00 00 00 00 00"

    frame = can.encode_command(can.sensor_start(3))
    assert frame.data.hex(" ") == "01 03 03 00 00 00 00 00"

    frame = can.encode_command(can.sensor_stop(3))
    assert frame.data.hex(" ") == "01 04 03 00 00 00 00 00"

    frame = can.encode_command(can.set_param(1, 500000))
    assert frame.data.hex(" ") == "01 05 01 00 20 a1 07 00"

    frame = can.encode_command(can.get_param(1))
    assert frame.data.hex(" ") == "01 06 01 00 00 00 00 00"

    frame = can.encode_command(can.clear_error())
    assert frame.data.hex(" ") == "01 07 00 00 00 00 00 00"


def test_command_validation():
    with pytest.raises(ValueError):
        can.Command(src=0, dest=can.NODE_RRC, cmd=can.CMD_PING)
    with pytest.raises(ValueError):
        can.Command(src=can.NODE_JETSON, dest=0, cmd=can.CMD_PING)
    with pytest.raises(ValueError):
        can.Command(src=can.NODE_JETSON, dest=can.NODE_RRC, cmd=0x100)
    with pytest.raises(ValueError):
        can.Command(src=can.NODE_JETSON, dest=can.NODE_RRC, cmd=1, args=b"\x00" * 7)
    with pytest.raises(ValueError):
        can.set_param(1, 0x1_0000_0000)


# ---------------------------------------------------------------- 应答


def test_ack_known_bytes():
    ack = can.Ack(
        src=can.NODE_RRC,
        dest=can.NODE_JETSON,
        cmd=can.CMD_PING,
        seq=0,
        result=can.RESULT_OK,
        data=b"\x01\x02\x03\x04",
    )
    frame = can.encode_ack(ack)
    assert frame.can_id == 0x241
    assert frame.data.hex(" ") == "02 01 00 04 01 02 03 04"
    assert can.decode_ack(frame) == ack


def test_ack_short_data_roundtrip():
    ack = can.Ack(
        src=can.NODE_RRC,
        dest=can.NODE_JETSON,
        cmd=can.CMD_PING,
        result=can.RESULT_OK,
        data=b"\xAA\xBB",
    )
    frame = can.encode_ack(ack)
    assert frame.data.hex(" ") == "02 01 00 02 aa bb 00 00"
    assert can.decode_ack(frame).data == b"\xAA\xBB"


def test_ack_validation():
    with pytest.raises(ValueError):
        can.Ack(src=can.NODE_RRC, dest=can.NODE_JETSON, cmd=1, data=b"\x00" * 5)
    with pytest.raises(ValueError):
        can.ack_u32(can.Ack(src=can.NODE_RRC, dest=can.NODE_JETSON, cmd=1,
                            data=b"\x00\x00\x00"))


def test_ack_u32():
    ack = can.Ack(
        src=can.NODE_RRC,
        dest=can.NODE_JETSON,
        cmd=can.CMD_GET_PARAM,
        data=struct.pack("<I", 500000),
    )
    assert can.ack_u32(ack) == 500000


# ---------------------------------------------------------------- 毫米波


def test_mmwave_roundtrip_and_bytes():
    target = can.MmwaveTarget(
        src=can.NODE_SENSOR,
        sensor_id=1,
        target_id=2,
        range_mm=1234,
        velocity_mm_s=-56,
        angle_deg=-12,
        confidence=87,
        seq=4,
    )
    frame = can.encode_mmwave(target)
    assert frame.can_id == 0x311
    assert frame.data.hex(" ") == "43 12 d2 04 c8 ff f4 57"
    assert can.decode_mmwave(frame) == target


def test_mmwave_boundaries():
    for angle in (-90, 90):
        target = can.MmwaveTarget(
            src=can.NODE_SENSOR, sensor_id=0, target_id=0xF,
            range_mm=0xFFFF, velocity_mm_s=-0x8000,
            angle_deg=angle, confidence=100,
        )
        assert can.decode_mmwave(can.encode_mmwave(target)) == target

    with pytest.raises(ValueError):
        can.MmwaveTarget(src=can.NODE_SENSOR, sensor_id=0, target_id=0,
                         range_mm=0, velocity_mm_s=0, angle_deg=-91, confidence=0)
    with pytest.raises(ValueError):
        can.MmwaveTarget(src=can.NODE_SENSOR, sensor_id=0, target_id=0,
                         range_mm=0, velocity_mm_s=0, angle_deg=0, confidence=101)
    with pytest.raises(ValueError):
        can.MmwaveTarget(src=can.NODE_SENSOR, sensor_id=0, target_id=0,
                         range_mm=0x10000, velocity_mm_s=0, angle_deg=0, confidence=0)


def test_mmwave_dest_must_be_jetson():
    target = can.MmwaveTarget(
        src=can.NODE_SENSOR, sensor_id=0, target_id=0,
        range_mm=100, velocity_mm_s=0, angle_deg=0, confidence=50,
    )
    frame = can.encode_mmwave(target)
    bad = can.CanFrame(can.make_id(can.PRIO_SENSOR_FAST, can.TYPE_MMWAVE, can.NODE_RRC),
                       frame.data)
    with pytest.raises(ValueError):
        can.decode_mmwave(bad)


# ---------------------------------------------------------------- 环境量


def test_environment_roundtrip_and_bytes():
    env = can.Environment(
        src=can.NODE_SENSOR,
        sensor_id=1,
        channel=2,
        temperature_c_x100=-1234,
        humidity_rh_x100=4567,
        acoustic_dba_x10=345,
        seq=5,
    )
    frame = can.encode_environment(env)
    assert frame.can_id == 0x421
    assert frame.data.hex(" ") == "53 12 2e fb d7 11 59 01"
    assert can.decode_environment(frame) == env


# ---------------------------------------------------------------- 事件


def test_event_roundtrip_and_bytes():
    event = can.Event(
        src=can.NODE_RRC,
        dest=can.NODE_JETSON,
        event_code=can.EVENT_CAN_BUS_OFF,
        event_data=0x1234,
        timestamp_ms=0x12345678,
        seq=6,
    )
    frame = can.encode_event(event)
    assert frame.can_id == 0x151
    assert frame.data.hex(" ") == "62 05 34 12 78 56 34 12"
    assert can.decode_event(frame) == event


def test_event_broadcast():
    event = can.Event(
        src=can.NODE_RRC,
        dest=can.NODE_BROADCAST,
        event_code=can.EVENT_LOW_VOLTAGE,
        timestamp_ms=1,
    )
    frame = can.encode_event(event)
    assert frame.can_id == 0x15F
    assert can.decode_event(frame) == event


# ---------------------------------------------------------------- 时间同步


def test_time_sync_roundtrip_and_bytes():
    ts = can.TimeSync(
        src=can.NODE_JETSON,
        flags=1,
        unix_ms=0x12345678,
        sub_ms=999,
        seq=7,
    )
    frame = can.encode_time_sync(ts)
    assert frame.can_id == 0x57F
    assert frame.data.hex(" ") == "71 01 78 56 34 12 e7 03"
    assert can.decode_time_sync(frame) == ts


def test_time_sync_validation():
    with pytest.raises(ValueError):
        can.TimeSync(src=can.NODE_JETSON, sub_ms=1000)
    with pytest.raises(ValueError):
        can.TimeSync(src=can.NODE_JETSON, unix_ms=0x1_0000_0000)


# ---------------------------------------------------------------- 通用解码


def test_decode_any_dispatch():
    cases = [
        (can.encode_heartbeat(can.Heartbeat(src=can.NODE_RRC)), can.Heartbeat),
        (can.encode_command(can.ping()), can.Command),
        (can.encode_ack(can.Ack(src=can.NODE_RRC, dest=can.NODE_JETSON, cmd=1)),
         can.Ack),
        (can.encode_mmwave(can.MmwaveTarget(
            src=can.NODE_SENSOR, sensor_id=0, target_id=0,
            range_mm=1, velocity_mm_s=0, angle_deg=0, confidence=1)),
         can.MmwaveTarget),
        (can.encode_environment(can.Environment(
            src=can.NODE_SENSOR, sensor_id=0, channel=0,
            temperature_c_x100=0, humidity_rh_x100=0, acoustic_dba_x10=0)),
         can.Environment),
        (can.encode_event(can.Event(
            src=can.NODE_RRC, dest=can.NODE_JETSON, event_code=1)), can.Event),
        (can.encode_time_sync(can.TimeSync(src=can.NODE_JETSON)), can.TimeSync),
    ]
    for frame, cls in cases:
        assert isinstance(can.decode_any(frame), cls)


def test_decode_wrong_type():
    frame = can.encode_heartbeat(can.Heartbeat(src=can.NODE_RRC))
    with pytest.raises(ValueError):
        can.decode_command(frame)


def test_decode_short_dlc():
    frame = can.CanFrame(0x10F, b"\x00" * 7)
    with pytest.raises(ValueError):
        can.decode_heartbeat(frame)


def test_decode_any_unknown_type():
    frame = can.CanFrame(can.make_id(can.PRIO_LOG, 0x6, can.NODE_JETSON), b"\x00" * 8)
    with pytest.raises(ValueError):
        can.decode_any(frame)


# ---------------------------------------------------------------- 序号


def test_seq_counter_wrap():
    counter = can.SeqCounter(start=0)
    assert [counter.next() for _ in range(18)] == [
        0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 0, 1,
    ]
    with pytest.raises(ValueError):
        can.SeqCounter(start=16)
