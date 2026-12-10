#!/usr/bin/env python3
"""RRC-M4 串口协议（纯 Python，无 ROS / 无串口依赖）。

对应固件 `Hiwonder/Misc/packet.c` 与 `Hiwonder/System/packet_handle.c`：

    帧：AA 55 | func | len | data[len] | crc8
    CRC：CRC-8/MAXIM（poly 0x31 / 反射 0x8C，init 0）

可以直接用于上位机调试脚本、测试和 host 工具。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator

START = b"\xAA\x55"

FUNC_SYS = 0
FUNC_LED = 1
FUNC_BUZZER = 2
FUNC_MOTOR = 3
FUNC_PWM_SERVO = 4
FUNC_BUS_SERVO = 5
FUNC_KEY = 6
FUNC_IMU = 7
FUNC_GAMEPAD = 8
FUNC_SBUS = 9
FUNC_NONE = 10

MAX_PAYLOAD = 255


def crc8(data: bytes) -> int:
    """CRC-8/MAXIM，与固件 checksum_crc8() 一致。"""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc >> 1) ^ 0x8C) if (crc & 1) else (crc >> 1)
    return crc & 0xFF


def encode_frame(func: int, payload: bytes = b"") -> bytes:
    """组一帧。func 必须 < 10，payload ≤ 255 字节。"""
    if not 0 <= func < FUNC_NONE:
        raise ValueError(f"invalid function: {func}")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError(f"payload too long: {len(payload)}")
    body = bytes([func, len(payload)]) + payload
    return START + body + bytes([crc8(body)])


@dataclass(frozen=True)
class Frame:
    func: int
    payload: bytes
    raw: bytes


class FrameParser:
    """增量解析；支持任意拆分、多帧粘包和垃圾前缀。"""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.bad_crc = 0
        self.bad_frame = 0

    def feed(self, data: bytes) -> list[Frame]:
        self.buf.extend(data)
        frames: list[Frame] = []

        while True:
            start = self.buf.find(START)
            if start < 0:
                # 保留最后一个字节，可能是半个 0xAA 0x55
                if len(self.buf) > 1:
                    del self.buf[:-1]
                break
            if start > 0:
                del self.buf[:start]

            if len(self.buf) < 4:
                break

            func = self.buf[2]
            length = self.buf[3]
            if func >= FUNC_NONE:
                self.bad_frame += 1
                del self.buf[0]
                continue

            total = length + 5
            if len(self.buf) < total:
                break

            raw = bytes(self.buf[:total])
            del self.buf[:total]
            body = raw[2:4 + length]
            if crc8(body) != raw[-1]:
                self.bad_crc += 1
                continue

            frames.append(Frame(func=func, payload=raw[4:4 + length], raw=raw))

        return frames


# ---------------------------------------------------------------- 上位机 → 板


def motor_single(motor_id: int, speed_rps: float) -> bytes:
    return encode_frame(FUNC_MOTOR, struct.pack("<BBf", 0, motor_id, speed_rps))


def motor_multi(speeds: dict[int, float]) -> bytes:
    if not speeds:
        raise ValueError("speeds is empty")
    payload = bytearray(struct.pack("<BB", 1, len(speeds)))
    for motor_id, speed in speeds.items():
        payload += struct.pack("<Bf", motor_id, speed)
    return encode_frame(FUNC_MOTOR, bytes(payload))


def motor_stop(motor_id: int | None = None, mask: int | None = None) -> bytes:
    if mask is not None:
        return encode_frame(FUNC_MOTOR, struct.pack("<BB", 3, mask))
    if motor_id is None:
        raise ValueError("motor_id or mask required")
    return encode_frame(FUNC_MOTOR, struct.pack("<BB", 2, motor_id))


def led(led_id: int, on_ms: int, off_ms: int, repeat: int) -> bytes:
    return encode_frame(FUNC_LED, struct.pack("<BHHH", led_id, on_ms, off_ms, repeat))


def buzzer(freq: int, on_ms: int, off_ms: int, repeat: int) -> bytes:
    return encode_frame(FUNC_BUZZER, struct.pack("<HHHH", freq, on_ms, off_ms, repeat))


def bus_servo_set_positions(duration_ms: int,
                            positions: dict[int, int]) -> bytes:
    payload = bytearray(struct.pack("<BHB", 0x01, duration_ms, len(positions)))
    for servo_id, position in positions.items():
        payload += struct.pack("<BH", servo_id, position)
    return encode_frame(FUNC_BUS_SERVO, bytes(payload))


def bus_servo_stop(servo_ids: list[int]) -> bytes:
    payload = struct.pack("<BB", 0x03, len(servo_ids)) + bytes(servo_ids)
    return encode_frame(FUNC_BUS_SERVO, payload)


def bus_servo_read(servo_id: int, sub_cmd: int = 0x05) -> bytes:
    return encode_frame(FUNC_BUS_SERVO, struct.pack("<BB", sub_cmd, servo_id))


def pwm_servo_set_position(servo_id: int, pulse: int, duration_ms: int) -> bytes:
    payload = struct.pack("<BHBH", 0x03, duration_ms, servo_id, pulse)
    return encode_frame(FUNC_PWM_SERVO, payload)


def pwm_servo_set_offset(servo_id: int, offset: int) -> bytes:
    return encode_frame(FUNC_PWM_SERVO, struct.pack("<BBb", 0x07, servo_id, offset))


# ---------------------------------------------------------------- 板 → 上位机


@dataclass(frozen=True)
class GamepadState:
    buttons: int
    hat: int
    lx: int
    ly: int
    rx: int
    ry: int


def parse_gamepad(payload: bytes) -> GamepadState:
    if len(payload) < 7:
        raise ValueError("gamepad payload < 7")
    buttons, hat, lx, ly, rx, ry = struct.unpack_from("<HB4b", payload)
    return GamepadState(buttons, hat, lx, ly, rx, ry)


def parse_battery(payload: bytes) -> tuple[int, int]:
    """返回 (sub_cmd, voltage_mV)。"""
    if len(payload) < 3:
        raise ValueError("battery payload < 3")
    sub_cmd, voltage = struct.unpack_from("<BH", payload)
    return sub_cmd, voltage


def parse_imu_raw(payload: bytes) -> tuple[float, ...]:
    """返回 (ax, ay, az, gx, gy, gz)。"""
    if len(payload) < 24:
        raise ValueError("imu payload < 24")
    return struct.unpack_from("<6f", payload)


def iter_frames(data: bytes) -> Iterator[Frame]:
    """一次性解析整段数据（调试用）。"""
    parser = FrameParser()
    yield from parser.feed(data)
    # 尾部不完整的帧直接丢弃；需要严格校验时用 FrameParser.feed 后再看 buf
