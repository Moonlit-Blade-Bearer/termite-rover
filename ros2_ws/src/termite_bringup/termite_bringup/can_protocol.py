#!/usr/bin/env python3
"""无人车 CAN 协议（纯 Python，无 ROS / 无硬件依赖）。

对应 `docs/CAN协议.md` v0.1：

- 经典 CAN 2.0A，11 位标准 ID，500 kbps；
- ID = (priority << 8) | (type << 4) | dest；
- 负载第 0 字节 = (seq << 4) | src；
- 多字节整数一律小端。

本模块只做编解码和参数校验，不打开 SocketCAN、不依赖 python-can。
可以直接用于上位机调试脚本、ROS2 can_bridge 和主机测试。
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

MAX_DLC = 8

# ---------------------------------------------------------------- 优先级
PRIO_SAFETY = 0
PRIO_STATUS = 1
PRIO_COMMAND = 2
PRIO_SENSOR_FAST = 3
PRIO_SENSOR_NORMAL = 4
PRIO_CONFIG = 5
PRIO_LOG = 6
PRIO_DEBUG = 7

# ---------------------------------------------------------------- 消息类型
TYPE_HEARTBEAT = 0x0
TYPE_MMWAVE = 0x1
TYPE_ENVIRONMENT = 0x2
TYPE_COMMAND = 0x3
TYPE_ACK = 0x4
TYPE_EVENT = 0x5
TYPE_TIME_SYNC = 0x7

# ---------------------------------------------------------------- 节点号
NODE_JETSON = 0x1
NODE_RRC = 0x2
NODE_SENSOR = 0x3
NODE_PI5 = 0x4
NODE_BROADCAST = 0xF

# ---------------------------------------------------------------- 状态 / 结果
STATE_BOOT = 0
STATE_OK = 1
STATE_WARN = 2
STATE_ERROR = 3
STATE_SAFE = 4

RESULT_OK = 0
RESULT_UNKNOWN_CMD = 1
RESULT_BAD_ARG = 2
RESULT_BUSY = 3
RESULT_NOT_READY = 4
RESULT_REJECTED = 5
RESULT_TIMEOUT = 6
RESULT_INTERNAL = 7

# ---------------------------------------------------------------- 命令码
CMD_PING = 0x01
CMD_SET_REPORT_PERIOD = 0x02
CMD_SENSOR_START = 0x03
CMD_SENSOR_STOP = 0x04
CMD_SET_PARAM = 0x05
CMD_GET_PARAM = 0x06
CMD_CLEAR_ERROR = 0x07

# ---------------------------------------------------------------- 心跳 error_code
ERROR_NONE = 0x00
ERROR_CAN_BUS_OFF = 0x01
ERROR_CAN_ERROR_PASSIVE = 0x02
ERROR_CAN_RX_OVERFLOW = 0x03
ERROR_CAN_TX_TIMEOUT = 0x04
ERROR_SENSOR_TIMEOUT = 0x05
ERROR_SENSOR_INVALID = 0x06
ERROR_UNKNOWN_CMD = 0x07
ERROR_PARAM_OUT_OF_RANGE = 0x08
ERROR_STATE_NOT_ALLOWED = 0x09
ERROR_INTERNAL = 0x0A
ERROR_WATCHDOG_RESET = 0x0B
ERROR_LOW_VOLTAGE = 0x0C
ERROR_OVER_TEMP = 0x0D

# ---------------------------------------------------------------- 事件码
EVENT_OVERCURRENT = 0x01
EVENT_LOW_VOLTAGE = 0x02
EVENT_OVER_TEMP = 0x03
EVENT_SENSOR_TIMEOUT = 0x04
EVENT_CAN_BUS_OFF = 0x05
EVENT_CAN_RX_OVERFLOW = 0x06
EVENT_COMMAND_REJECTED = 0x07
EVENT_WATCHDOG_RESET = 0x08
EVENT_ESTOP = 0x09
EVENT_NODE_ONLINE = 0x0A
EVENT_NODE_OFFLINE = 0x0B

# ---------------------------------------------------------------- 心跳 flags
FLAG_BUS_OFF = 0x01
FLAG_ERROR_PASSIVE = 0x02
FLAG_RX_OVERFLOW = 0x04
FLAG_TX_FAILURE = 0x08
FLAG_SENSOR_TIMEOUT = 0x10
FLAG_LOW_VOLTAGE = 0x20
FLAG_WATCHDOG_RESET = 0x40

# ---------------------------------------------------------------- 参数 ID
PARAM_REPORT_PERIOD = 0x0001
PARAM_SENSOR_ENABLE = 0x0002
PARAM_FW_VERSION = 0x0003
PARAM_NODE_ID = 0x0004
PARAM_CAN_BITRATE = 0x0005


# ---------------------------------------------------------------- 基础校验


def _check_range(name: str, value: int, low: int, high: int) -> None:
    if not low <= value <= high:
        raise ValueError(f"{name} out of range [{low}, {high}]: {value}")


def _check_src(src: int) -> None:
    _check_range("src", src, 1, 0xE)


def _check_dest(dest: int) -> None:
    if dest != NODE_BROADCAST:
        _check_range("dest", dest, 1, 0xE)


def _check_seq(seq: int) -> None:
    _check_range("seq", seq, 0, 0xF)


def _check_u8(name: str, value: int) -> None:
    _check_range(name, value, 0, 0xFF)


def _check_u16(name: str, value: int) -> None:
    _check_range(name, value, 0, 0xFFFF)


def _check_u32(name: str, value: int) -> None:
    _check_range(name, value, 0, 0xFFFFFFFF)


def _check_i16(name: str, value: int) -> None:
    _check_range(name, value, -0x8000, 0x7FFF)


def _header(src: int, seq: int) -> int:
    _check_src(src)
    _check_seq(seq)
    return (seq << 4) | src


def _split_header(byte0: int) -> tuple[int, int]:
    return byte0 & 0xF, (byte0 >> 4) & 0xF


def make_id(priority: int, msg_type: int, dest: int) -> int:
    """按协议拼 11 位标准 ID。"""
    _check_range("priority", priority, 0, 7)
    _check_range("msg_type", msg_type, 0, 0xF)
    _check_dest(dest)
    return (priority << 8) | (msg_type << 4) | dest


def parse_id(can_id: int) -> tuple[int, int, int]:
    """拆出 (priority, msg_type, dest)。"""
    _check_range("can_id", can_id, 0, 0x7FF)
    return (can_id >> 8) & 0x7, (can_id >> 4) & 0xF, can_id & 0xF


def command_id(dest: int) -> int:
    return make_id(PRIO_COMMAND, TYPE_COMMAND, dest)


def ack_id(dest: int) -> int:
    return make_id(PRIO_COMMAND, TYPE_ACK, dest)


ID_HEARTBEAT = make_id(PRIO_STATUS, TYPE_HEARTBEAT, NODE_BROADCAST)
ID_MMWAVE = make_id(PRIO_SENSOR_FAST, TYPE_MMWAVE, NODE_JETSON)
ID_ENVIRONMENT = make_id(PRIO_SENSOR_NORMAL, TYPE_ENVIRONMENT, NODE_JETSON)
ID_EVENT = make_id(PRIO_STATUS, TYPE_EVENT, NODE_BROADCAST)
ID_TIME_SYNC = make_id(PRIO_CONFIG, TYPE_TIME_SYNC, NODE_BROADCAST)


def _require_type(frame: "CanFrame", msg_type: int) -> None:
    actual = (frame.can_id >> 4) & 0xF
    if actual != msg_type:
        raise ValueError(f"expected type 0x{msg_type:X}, got 0x{actual:X}")


def _require_dest(frame: "CanFrame", dest: int) -> None:
    actual = frame.can_id & 0xF
    if actual != dest:
        raise ValueError(f"expected dest 0x{dest:X}, got 0x{actual:X}")


def _require_dlc(frame: "CanFrame", length: int = MAX_DLC) -> None:
    if len(frame.data) != length:
        raise ValueError(f"expected DLC {length}, got {len(frame.data)}")


# ---------------------------------------------------------------- 帧


@dataclass(frozen=True)
class CanFrame:
    """一帧经典 CAN 数据帧。"""

    can_id: int
    data: bytes

    def __post_init__(self) -> None:
        _check_range("can_id", self.can_id, 0, 0x7FF)
        if len(self.data) > MAX_DLC:
            raise ValueError(f"data too long: {len(self.data)} > {MAX_DLC}")


# ---------------------------------------------------------------- 心跳


@dataclass(frozen=True)
class Heartbeat:
    src: int
    seq: int = 0
    state: int = STATE_OK
    error_code: int = 0
    flags: int = 0
    uptime_s: int = 0
    tec: int = 0
    rec: int = 0

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_seq(self.seq)
        _check_range("state", self.state, STATE_BOOT, STATE_SAFE)
        _check_u8("error_code", self.error_code)
        _check_u8("flags", self.flags)
        _check_u16("uptime_s", self.uptime_s)
        _check_u8("tec", self.tec)
        _check_u8("rec", self.rec)


def encode_heartbeat(hb: Heartbeat) -> CanFrame:
    data = struct.pack(
        "<BBBBHBB",
        _header(hb.src, hb.seq),
        hb.state,
        hb.error_code,
        hb.flags,
        hb.uptime_s,
        hb.tec,
        hb.rec,
    )
    return CanFrame(ID_HEARTBEAT, data)


def decode_heartbeat(frame: CanFrame) -> Heartbeat:
    _require_type(frame, TYPE_HEARTBEAT)
    _require_dest(frame, NODE_BROADCAST)
    _require_dlc(frame)
    header, state, error_code, flags, uptime_s, tec, rec = struct.unpack(
        "<BBBBHBB", frame.data
    )
    src, seq = _split_header(header)
    return Heartbeat(
        src=src,
        seq=seq,
        state=state,
        error_code=error_code,
        flags=flags,
        uptime_s=uptime_s,
        tec=tec,
        rec=rec,
    )


# ---------------------------------------------------------------- 命令


@dataclass(frozen=True)
class Command:
    src: int
    dest: int
    cmd: int
    seq: int = 0
    args: bytes = b""

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_dest(self.dest)
        _check_u8("cmd", self.cmd)
        _check_seq(self.seq)
        if len(self.args) > 6:
            raise ValueError(f"args too long: {len(self.args)} > 6")


def encode_command(command: Command) -> CanFrame:
    data = bytes([_header(command.src, command.seq), command.cmd])
    data += command.args.ljust(6, b"\x00")
    return CanFrame(command_id(command.dest), data)


def decode_command(frame: CanFrame) -> Command:
    _require_type(frame, TYPE_COMMAND)
    _require_dlc(frame)
    src, seq = _split_header(frame.data[0])
    return Command(
        src=src,
        dest=frame.can_id & 0xF,
        cmd=frame.data[1],
        seq=seq,
        args=frame.data[2:],
    )


def ping(src: int = NODE_JETSON, dest: int = NODE_RRC, seq: int = 0) -> Command:
    return Command(src=src, dest=dest, cmd=CMD_PING, seq=seq)


def set_report_period(
    period_ms: int,
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    _check_u16("period_ms", period_ms)
    return Command(
        src=src, dest=dest, cmd=CMD_SET_REPORT_PERIOD, seq=seq,
        args=struct.pack("<H", period_ms),
    )


def sensor_start(
    sensor_id: int,
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    _check_range("sensor_id", sensor_id, 0, 0xF)
    return Command(
        src=src, dest=dest, cmd=CMD_SENSOR_START, seq=seq,
        args=bytes([sensor_id]),
    )


def sensor_stop(
    sensor_id: int,
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    _check_range("sensor_id", sensor_id, 0, 0xF)
    return Command(
        src=src, dest=dest, cmd=CMD_SENSOR_STOP, seq=seq,
        args=bytes([sensor_id]),
    )


def set_param(
    param_id: int,
    value: int,
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    _check_u16("param_id", param_id)
    _check_u32("value", value)
    return Command(
        src=src, dest=dest, cmd=CMD_SET_PARAM, seq=seq,
        args=struct.pack("<HI", param_id, value),
    )


def get_param(
    param_id: int,
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    _check_u16("param_id", param_id)
    return Command(
        src=src, dest=dest, cmd=CMD_GET_PARAM, seq=seq,
        args=struct.pack("<H", param_id),
    )


def clear_error(
    src: int = NODE_JETSON,
    dest: int = NODE_RRC,
    seq: int = 0,
) -> Command:
    return Command(src=src, dest=dest, cmd=CMD_CLEAR_ERROR, seq=seq)


# ---------------------------------------------------------------- 应答


@dataclass(frozen=True)
class Ack:
    src: int
    dest: int
    cmd: int
    seq: int = 0
    result: int = RESULT_OK
    data: bytes = b""

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_dest(self.dest)
        _check_u8("cmd", self.cmd)
        _check_seq(self.seq)
        _check_u8("result", self.result)
        if len(self.data) > 4:
            raise ValueError(f"ack data too long: {len(self.data)} > 4")


def encode_ack(ack: Ack) -> CanFrame:
    data = bytes([
        _header(ack.src, ack.seq),
        ack.cmd,
        ack.result,
        len(ack.data),
    ])
    data += ack.data.ljust(4, b"\x00")
    return CanFrame(ack_id(ack.dest), data)


def decode_ack(frame: CanFrame) -> Ack:
    _require_type(frame, TYPE_ACK)
    _require_dlc(frame)
    src, seq = _split_header(frame.data[0])
    data_len = frame.data[3]
    if data_len > 4:
        raise ValueError(f"ack data_len too large: {data_len}")
    return Ack(
        src=src,
        dest=frame.can_id & 0xF,
        cmd=frame.data[1],
        seq=seq,
        result=frame.data[2],
        data=frame.data[4:4 + data_len],
    )


def ack_u32(ack: Ack) -> int:
    """把应答的 4 字节 data 解释成 uint32。"""
    if len(ack.data) != 4:
        raise ValueError(f"expected 4 data bytes, got {len(ack.data)}")
    return struct.unpack("<I", ack.data)[0]


# ---------------------------------------------------------------- 毫米波目标


@dataclass(frozen=True)
class MmwaveTarget:
    src: int
    sensor_id: int
    target_id: int
    range_mm: int
    velocity_mm_s: int
    angle_deg: int
    confidence: int
    seq: int = 0

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_range("sensor_id", self.sensor_id, 0, 0xF)
        _check_range("target_id", self.target_id, 0, 0xF)
        _check_u16("range_mm", self.range_mm)
        _check_i16("velocity_mm_s", self.velocity_mm_s)
        _check_range("angle_deg", self.angle_deg, -90, 90)
        _check_range("confidence", self.confidence, 0, 100)
        _check_seq(self.seq)


def encode_mmwave(target: MmwaveTarget) -> CanFrame:
    data = struct.pack(
        "<BBHhbB",
        _header(target.src, target.seq),
        (target.sensor_id << 4) | target.target_id,
        target.range_mm,
        target.velocity_mm_s,
        target.angle_deg,
        target.confidence,
    )
    return CanFrame(ID_MMWAVE, data)


def decode_mmwave(frame: CanFrame) -> MmwaveTarget:
    _require_type(frame, TYPE_MMWAVE)
    _require_dest(frame, NODE_JETSON)
    _require_dlc(frame)
    header, sensor_target, range_mm, velocity, angle, confidence = struct.unpack(
        "<BBHhbB", frame.data
    )
    src, seq = _split_header(header)
    return MmwaveTarget(
        src=src,
        sensor_id=(sensor_target >> 4) & 0xF,
        target_id=sensor_target & 0xF,
        range_mm=range_mm,
        velocity_mm_s=velocity,
        angle_deg=angle,
        confidence=confidence,
        seq=seq,
    )


# ---------------------------------------------------------------- 环境量


@dataclass(frozen=True)
class Environment:
    src: int
    sensor_id: int
    channel: int
    temperature_c_x100: int
    humidity_rh_x100: int
    acoustic_dba_x10: int
    seq: int = 0

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_range("sensor_id", self.sensor_id, 0, 0xF)
        _check_range("channel", self.channel, 0, 0xF)
        _check_i16("temperature_c_x100", self.temperature_c_x100)
        _check_u16("humidity_rh_x100", self.humidity_rh_x100)
        _check_u16("acoustic_dba_x10", self.acoustic_dba_x10)
        _check_seq(self.seq)


def encode_environment(env: Environment) -> CanFrame:
    data = struct.pack(
        "<BBhHH",
        _header(env.src, env.seq),
        (env.sensor_id << 4) | env.channel,
        env.temperature_c_x100,
        env.humidity_rh_x100,
        env.acoustic_dba_x10,
    )
    return CanFrame(ID_ENVIRONMENT, data)


def decode_environment(frame: CanFrame) -> Environment:
    _require_type(frame, TYPE_ENVIRONMENT)
    _require_dest(frame, NODE_JETSON)
    _require_dlc(frame)
    header, sensor_channel, temperature, humidity, acoustic = struct.unpack(
        "<BBhHH", frame.data
    )
    src, seq = _split_header(header)
    return Environment(
        src=src,
        sensor_id=(sensor_channel >> 4) & 0xF,
        channel=sensor_channel & 0xF,
        temperature_c_x100=temperature,
        humidity_rh_x100=humidity,
        acoustic_dba_x10=acoustic,
        seq=seq,
    )


# ---------------------------------------------------------------- 事件


@dataclass(frozen=True)
class Event:
    src: int
    dest: int
    event_code: int
    event_data: int = 0
    timestamp_ms: int = 0
    seq: int = 0

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_dest(self.dest)
        _check_u8("event_code", self.event_code)
        _check_u16("event_data", self.event_data)
        _check_u32("timestamp_ms", self.timestamp_ms)
        _check_seq(self.seq)


def encode_event(event: Event) -> CanFrame:
    data = struct.pack(
        "<BBHI",
        _header(event.src, event.seq),
        event.event_code,
        event.event_data,
        event.timestamp_ms,
    )
    return CanFrame(make_id(PRIO_STATUS, TYPE_EVENT, event.dest), data)


def decode_event(frame: CanFrame) -> Event:
    _require_type(frame, TYPE_EVENT)
    _require_dlc(frame)
    header, event_code, event_data, timestamp_ms = struct.unpack("<BBHI", frame.data)
    src, seq = _split_header(header)
    return Event(
        src=src,
        dest=frame.can_id & 0xF,
        event_code=event_code,
        event_data=event_data,
        timestamp_ms=timestamp_ms,
        seq=seq,
    )


# ---------------------------------------------------------------- 时间同步


@dataclass(frozen=True)
class TimeSync:
    src: int
    flags: int = 0
    unix_ms: int = 0
    sub_ms: int = 0
    seq: int = 0

    def __post_init__(self) -> None:
        _check_src(self.src)
        _check_u8("flags", self.flags)
        _check_u32("unix_ms", self.unix_ms)
        _check_range("sub_ms", self.sub_ms, 0, 999)
        _check_seq(self.seq)


def encode_time_sync(ts: TimeSync) -> CanFrame:
    data = struct.pack(
        "<BBIH",
        _header(ts.src, ts.seq),
        ts.flags,
        ts.unix_ms,
        ts.sub_ms,
    )
    return CanFrame(ID_TIME_SYNC, data)


def decode_time_sync(frame: CanFrame) -> TimeSync:
    _require_type(frame, TYPE_TIME_SYNC)
    _require_dest(frame, NODE_BROADCAST)
    _require_dlc(frame)
    header, flags, unix_ms, sub_ms = struct.unpack("<BBIH", frame.data)
    src, seq = _split_header(header)
    return TimeSync(src=src, flags=flags, unix_ms=unix_ms, sub_ms=sub_ms, seq=seq)


# ---------------------------------------------------------------- 通用解码


def decode_any(frame: CanFrame):
    """按消息类型自动解码，返回对应 dataclass。"""
    msg_type = (frame.can_id >> 4) & 0xF
    if msg_type == TYPE_HEARTBEAT:
        return decode_heartbeat(frame)
    if msg_type == TYPE_MMWAVE:
        return decode_mmwave(frame)
    if msg_type == TYPE_ENVIRONMENT:
        return decode_environment(frame)
    if msg_type == TYPE_COMMAND:
        return decode_command(frame)
    if msg_type == TYPE_ACK:
        return decode_ack(frame)
    if msg_type == TYPE_EVENT:
        return decode_event(frame)
    if msg_type == TYPE_TIME_SYNC:
        return decode_time_sync(frame)
    raise ValueError(f"unsupported message type: 0x{msg_type:X}")


# ---------------------------------------------------------------- 发送序号


class SeqCounter:
    """4 位发送序号，15 之后回 0。"""

    def __init__(self, start: int = 0) -> None:
        _check_seq(start)
        self._value = start

    @property
    def value(self) -> int:
        return self._value

    def next(self) -> int:
        value = self._value
        self._value = (value + 1) & 0xF
        return value


__all__ = [
    "MAX_DLC",
    "PRIO_SAFETY", "PRIO_STATUS", "PRIO_COMMAND", "PRIO_SENSOR_FAST",
    "PRIO_SENSOR_NORMAL", "PRIO_CONFIG", "PRIO_LOG", "PRIO_DEBUG",
    "TYPE_HEARTBEAT", "TYPE_MMWAVE", "TYPE_ENVIRONMENT", "TYPE_COMMAND",
    "TYPE_ACK", "TYPE_EVENT", "TYPE_TIME_SYNC",
    "NODE_JETSON", "NODE_RRC", "NODE_SENSOR", "NODE_PI5", "NODE_BROADCAST",
    "STATE_BOOT", "STATE_OK", "STATE_WARN", "STATE_ERROR", "STATE_SAFE",
    "RESULT_OK", "RESULT_UNKNOWN_CMD", "RESULT_BAD_ARG", "RESULT_BUSY",
    "RESULT_NOT_READY", "RESULT_REJECTED", "RESULT_TIMEOUT", "RESULT_INTERNAL",
    "CMD_PING", "CMD_SET_REPORT_PERIOD", "CMD_SENSOR_START", "CMD_SENSOR_STOP",
    "CMD_SET_PARAM", "CMD_GET_PARAM", "CMD_CLEAR_ERROR",
    "ERROR_NONE", "ERROR_CAN_BUS_OFF", "ERROR_CAN_ERROR_PASSIVE",
    "ERROR_CAN_RX_OVERFLOW", "ERROR_CAN_TX_TIMEOUT", "ERROR_SENSOR_TIMEOUT",
    "ERROR_SENSOR_INVALID", "ERROR_UNKNOWN_CMD", "ERROR_PARAM_OUT_OF_RANGE",
    "ERROR_STATE_NOT_ALLOWED", "ERROR_INTERNAL", "ERROR_WATCHDOG_RESET",
    "ERROR_LOW_VOLTAGE", "ERROR_OVER_TEMP",
    "EVENT_OVERCURRENT", "EVENT_LOW_VOLTAGE", "EVENT_OVER_TEMP",
    "EVENT_SENSOR_TIMEOUT", "EVENT_CAN_BUS_OFF", "EVENT_CAN_RX_OVERFLOW",
    "EVENT_COMMAND_REJECTED", "EVENT_WATCHDOG_RESET", "EVENT_ESTOP",
    "EVENT_NODE_ONLINE", "EVENT_NODE_OFFLINE",
    "ID_HEARTBEAT", "ID_MMWAVE", "ID_ENVIRONMENT", "ID_EVENT", "ID_TIME_SYNC",
    "CanFrame", "Heartbeat", "Command", "Ack", "MmwaveTarget", "Environment",
    "Event", "TimeSync", "SeqCounter",
    "make_id", "parse_id", "command_id", "ack_id",
    "encode_heartbeat", "decode_heartbeat",
    "encode_command", "decode_command",
    "encode_ack", "decode_ack", "ack_u32",
    "encode_mmwave", "decode_mmwave",
    "encode_environment", "decode_environment",
    "encode_event", "decode_event",
    "encode_time_sync", "decode_time_sync",
    "decode_any",
    "ping", "set_report_period", "sensor_start", "sensor_stop",
    "set_param", "get_param", "clear_error",
]
