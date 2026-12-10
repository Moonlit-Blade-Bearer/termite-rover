#!/usr/bin/env python3
"""rrc_protocol 纯逻辑测试（不需要 ROS/串口/硬件）。"""
import pytest

from termite_bringup import rrc_protocol as rrc


def test_crc8_known_vectors():
    assert rrc.crc8(bytes.fromhex("03 02 03 0F")) == 0xD3
    assert rrc.crc8(bytes.fromhex("03 06 00 00 00 00 80 3F")) == 0x9B
    assert rrc.crc8(bytes.fromhex("01 07 01 64 00 64 00 01 00")) == 0x0C


def test_encode_known_frames():
    assert rrc.motor_stop(mask=0x0F).hex(" ") == "aa 55 03 02 03 0f d3"
    assert rrc.motor_single(0, 1.0).hex(" ") == "aa 55 03 06 00 00 00 00 80 3f 9b"
    assert rrc.led(1, 100, 100, 1).hex(" ") == "aa 55 01 07 01 64 00 64 00 01 00 0c"


def test_encode_validation():
    with pytest.raises(ValueError):
        rrc.encode_frame(rrc.FUNC_NONE)
    with pytest.raises(ValueError):
        rrc.encode_frame(rrc.FUNC_MOTOR, b"\x00" * 256)
    with pytest.raises(ValueError):
        rrc.motor_multi({})
    with pytest.raises(ValueError):
        rrc.motor_stop()


def test_parser_roundtrip():
    frame = rrc.motor_single(1, -0.5)
    parser = rrc.FrameParser()
    frames = parser.feed(frame)
    assert len(frames) == 1
    assert frames[0].func == rrc.FUNC_MOTOR
    assert frames[0].payload == frame[4:-1]
    assert frames[0].raw == frame


def test_parser_split_every_byte():
    frame = rrc.motor_single(0, 2.0)
    parser = rrc.FrameParser()
    frames = []
    for b in frame:
        frames.extend(parser.feed(bytes([b])))
    assert len(frames) == 1
    assert frames[0].raw == frame


def test_parser_multiple_and_garbage():
    data = b"\x00\x11" + rrc.motor_stop(mask=0x01) + b"\xff" + rrc.led(1, 10, 10, 1)
    parser = rrc.FrameParser()
    frames = parser.feed(data)
    assert [f.func for f in frames] == [rrc.FUNC_MOTOR, rrc.FUNC_LED]
    assert parser.bad_crc == 0
    assert parser.bad_frame == 0


def test_parser_bad_crc_resync():
    good = rrc.motor_stop(mask=0x0F)
    bad = bytearray(good)
    bad[4] ^= 0xFF  # 改 payload，CRC 不再匹配
    parser = rrc.FrameParser()
    frames = parser.feed(bytes(bad) + good)
    assert parser.bad_crc == 1
    assert len(frames) == 1
    assert frames[0].raw == good


def test_parser_bad_function_dropped():
    body = bytes([rrc.FUNC_NONE, 0])
    invalid = rrc.START + body + bytes([rrc.crc8(body)])
    good = rrc.motor_stop(mask=0x0F)
    parser = rrc.FrameParser()
    frames = parser.feed(invalid + good)
    assert parser.bad_frame == 1
    assert len(frames) == 1
    assert frames[0].raw == good


def test_parser_truncated_not_emitted():
    frame = rrc.bus_servo_set_positions(100, {1: 1500, 2: 1600})
    parser = rrc.FrameParser()
    assert parser.feed(frame[:-1]) == []
    frames = parser.feed(frame[-1:])
    assert len(frames) == 1
    assert frames[0].func == rrc.FUNC_BUS_SERVO


def test_motor_multi_payload():
    frame = rrc.motor_multi({0: 1.0, 1: -2.0})
    payload = frame[4:-1]
    assert payload[0] == 1
    assert payload[1] == 2
    # 两个元素，各 5 字节
    assert len(payload) == 2 + 2 * 5


def test_bus_servo_payloads():
    frame = rrc.bus_servo_set_positions(100, {1: 1500, 4: 2000})
    payload = frame[4:-1]
    assert payload[:4] == bytes([0x01, 0x64, 0x00, 0x02])
    assert len(payload) == 4 + 2 * 3

    stop = rrc.bus_servo_stop([1, 2, 3])
    payload = stop[4:-1]
    assert payload == bytes([0x03, 3, 1, 2, 3])


def test_pwm_payloads():
    frame = rrc.pwm_servo_set_position(2, 1500, 200)
    payload = frame[4:-1]
    assert payload == bytes([0x03, 0xC8, 0x00, 0x02, 0xDC, 0x05])

    frame = rrc.pwm_servo_set_offset(1, -5)
    assert frame[4:-1] == bytes([0x07, 1, 0xFB])


def test_parse_gamepad():
    payload = bytes.fromhex("00 01 0F 7F 80 01 FF")
    state = rrc.parse_gamepad(payload)
    assert state.buttons == 0x0100
    assert state.hat == 15
    assert (state.lx, state.ly, state.rx, state.ry) == (127, -128, 1, -1)


def test_parse_battery():
    sub_cmd, mv = rrc.parse_battery(bytes([0x04, 0x2D, 0x30]))  # 12333 mV
    assert sub_cmd == 0x04
    assert mv == 12333


def test_parse_imu_raw():
    import struct
    values = (1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
    payload = struct.pack("<6f", *values)
    assert rrc.parse_imu_raw(payload) == values


def test_parse_length_checks():
    with pytest.raises(ValueError):
        rrc.parse_gamepad(b"\x00" * 6)
    with pytest.raises(ValueError):
        rrc.parse_battery(b"\x04\x00")
    with pytest.raises(ValueError):
        rrc.parse_imu_raw(b"\x00" * 23)


def test_iter_frames():
    data = rrc.motor_stop(mask=0x01) + rrc.buzzer(2000, 50, 50, 1)
    funcs = [f.func for f in rrc.iter_frames(data)]
    assert funcs == [rrc.FUNC_MOTOR, rrc.FUNC_BUZZER]
