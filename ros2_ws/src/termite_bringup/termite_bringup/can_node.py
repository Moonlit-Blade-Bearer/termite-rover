#!/usr/bin/env python3
"""CAN 节点状态机（纯 Python，参考实现）。

对应 `docs/CAN协议.md` v0.1：

- `CanNode`：本地节点的心跳、命令/应答、参数、传感器开关、状态机；
- `PeerMonitor`：Jetson 侧心跳监控、上线/离线事件；
- 不打开 SocketCAN，不依赖 ROS，时间由调用方传入（毫秒）。

这份实现是后续固件 C 代码和 ROS2 `can_bridge` 的行为参考。
"""
from typing import Dict, FrozenSet, List, Set

import struct
from dataclasses import dataclass

from termite_bringup import can_protocol as can

FW_VERSION = 0x01000000  # 大端字节序读作 major.minor.patch.build = 1.0.0.0
DEFAULT_HEARTBEAT_MS = 1000
DEFAULT_BOOT_MS = 100
DEFAULT_OFFLINE_MS = 3000
DEFAULT_REPORT_MS = 100

# 这些命令在 BOOT / ERROR / SAFE 状态下仍允许
RESTRICTED_ALLOWED = frozenset({
    can.CMD_PING,
    can.CMD_GET_PARAM,
    can.CMD_CLEAR_ERROR,
})

READONLY_PARAMS = frozenset({
    can.PARAM_FW_VERSION,
    can.PARAM_NODE_ID,
    can.PARAM_CAN_BITRATE,
})


def _u16(args: bytes, offset: int = 0) -> int:
    if len(args) < offset + 2:
        raise ValueError("args too short for u16")
    return struct.unpack_from("<H", args, offset)[0]


def _u32(args: bytes, offset: int = 0) -> int:
    if len(args) < offset + 4:
        raise ValueError("args too short for u32")
    return struct.unpack_from("<I", args, offset)[0]


@dataclass(frozen=True)
class PeerStatus:
    node_id: int
    online: bool
    last_seen_ms: int
    state: int
    error_code: int


class CanNode:
    """一个 CAN 节点的参考状态机。"""

    def __init__(
        self,
        node_id: int,
        role: str = "rrc",
        fw_version: int = FW_VERSION,
        heartbeat_period_ms: int = DEFAULT_HEARTBEAT_MS,
        boot_ms: int = DEFAULT_BOOT_MS,
        start_ms: int = 0,
        report_period_ms: int = DEFAULT_REPORT_MS,
    ) -> None:
        if node_id in (0, can.NODE_BROADCAST):
            raise ValueError(f"invalid node_id: {node_id}")
        if heartbeat_period_ms <= 0:
            raise ValueError("heartbeat_period_ms must be > 0")
        if boot_ms < 0:
            raise ValueError("boot_ms must be >= 0")
        if not 1 <= report_period_ms <= 1000:
            raise ValueError("report_period_ms out of range")

        self.node_id = node_id
        self.role = role
        self.fw_version = fw_version
        self.heartbeat_period_ms = heartbeat_period_ms
        self.boot_ms = boot_ms
        self.start_ms = start_ms

        self.state = can.STATE_BOOT
        self.error_code = 0
        self.flags = 0
        self.tec = 0
        self.rec = 0

        self._seq = can.SeqCounter()
        self._next_heartbeat_ms = start_ms
        self._params = {
            can.PARAM_REPORT_PERIOD: report_period_ms,
            can.PARAM_SENSOR_ENABLE: 0,
            can.PARAM_FW_VERSION: fw_version,
            can.PARAM_NODE_ID: node_id,
            can.PARAM_CAN_BITRATE: 500000,
        }
        self._sensor_enabled: Set[int] = set()

    # ------------------------------------------------------------ 心跳

    def tick(self, now_ms: int) -> List[can.CanFrame]:
        """推进到 now_ms，返回本周期应发送的帧（目前只有心跳）。"""
        if now_ms < self.start_ms:
            return []

        if self.state == can.STATE_BOOT and now_ms >= self.start_ms + self.boot_ms:
            self.state = can.STATE_OK

        if now_ms < self._next_heartbeat_ms:
            return []

        frame = can.encode_heartbeat(self._heartbeat(now_ms))
        self._next_heartbeat_ms += self.heartbeat_period_ms
        if self._next_heartbeat_ms <= now_ms:
            # 落后太多时只补一帧，跳过已经错过的周期，避免补发风暴
            missed = (now_ms - self._next_heartbeat_ms) // self.heartbeat_period_ms + 1
            self._next_heartbeat_ms += missed * self.heartbeat_period_ms
        return [frame]

    def _heartbeat(self, now_ms: int) -> can.Heartbeat:
        uptime_s = ((now_ms - self.start_ms) // 1000) & 0xFFFF
        return can.Heartbeat(
            src=self.node_id,
            seq=self._seq.next(),
            state=self.state,
            error_code=self.error_code,
            flags=self.flags,
            uptime_s=uptime_s,
            tec=self.tec,
            rec=self.rec,
        )

    # ------------------------------------------------------------ 命令

    def handle_frame(self, frame: can.CanFrame) -> List[can.CanFrame]:
        """处理一帧；命令返回一帧应答，其他帧返回空列表。"""
        try:
            message = can.decode_any(frame)
        except ValueError:
            return []

        if not isinstance(message, can.Command):
            return []
        if message.src != can.NODE_JETSON:
            return []
        if message.dest not in (self.node_id, can.NODE_BROADCAST):
            return []
        if message.src == self.node_id:
            return []

        return [self._handle_command(message)]

    def _handle_command(self, command: can.Command) -> can.CanFrame:
        cmd = command.cmd

        if self.state in (can.STATE_BOOT, can.STATE_ERROR, can.STATE_SAFE):
            if cmd not in RESTRICTED_ALLOWED:
                return self._ack(command, can.RESULT_REJECTED)

        try:
            if cmd == can.CMD_PING:
                return self._ack(
                    command, can.RESULT_OK, struct.pack("<I", self.fw_version)
                )

            if cmd == can.CMD_SET_REPORT_PERIOD:
                period = _u16(command.args)
                if not 1 <= period <= 1000:
                    return self._ack(command, can.RESULT_BAD_ARG)
                self._params[can.PARAM_REPORT_PERIOD] = period
                return self._ack(command, can.RESULT_OK)

            if cmd in (can.CMD_SENSOR_START, can.CMD_SENSOR_STOP):
                if len(command.args) < 1:
                    return self._ack(command, can.RESULT_BAD_ARG)
                sensor_id = command.args[0]
                if sensor_id > 0xF:
                    return self._ack(command, can.RESULT_BAD_ARG)
                if cmd == can.CMD_SENSOR_START:
                    self._sensor_enabled.add(sensor_id)
                else:
                    self._sensor_enabled.discard(sensor_id)
                self._sync_sensor_mask()
                return self._ack(command, can.RESULT_OK)

            if cmd == can.CMD_SET_PARAM:
                param_id = _u16(command.args, 0)
                value = _u32(command.args, 2)
                if param_id in READONLY_PARAMS or param_id not in self._params:
                    return self._ack(command, can.RESULT_BAD_ARG)
                if param_id == can.PARAM_REPORT_PERIOD and not 1 <= value <= 1000:
                    return self._ack(command, can.RESULT_BAD_ARG)
                if param_id == can.PARAM_SENSOR_ENABLE and value > 0xFFFF:
                    return self._ack(command, can.RESULT_BAD_ARG)
                self._params[param_id] = value
                if param_id == can.PARAM_SENSOR_ENABLE:
                    self._sensor_enabled = {
                        i for i in range(16) if value & (1 << i)
                    }
                return self._ack(command, can.RESULT_OK)

            if cmd == can.CMD_GET_PARAM:
                param_id = _u16(command.args, 0)
                if param_id not in self._params:
                    return self._ack(command, can.RESULT_BAD_ARG)
                return self._ack(
                    command, can.RESULT_OK,
                    struct.pack("<I", self._params[param_id]),
                )

            if cmd == can.CMD_CLEAR_ERROR:
                self.clear_error()
                return self._ack(command, can.RESULT_OK)

            return self._ack(command, can.RESULT_UNKNOWN_CMD)
        except (ValueError, struct.error):
            return self._ack(command, can.RESULT_BAD_ARG)

    def _ack(
        self,
        command: can.Command,
        result: int,
        data: bytes = b"",
    ) -> can.CanFrame:
        return can.encode_ack(can.Ack(
            src=self.node_id,
            dest=command.src,
            cmd=command.cmd,
            seq=command.seq,
            result=result,
            data=data,
        ))

    # ------------------------------------------------------------ 状态 / 参数

    @property
    def params(self) -> Dict[int, int]:
        return dict(self._params)

    @property
    def sensor_enabled(self) -> FrozenSet[int]:
        return frozenset(self._sensor_enabled)

    def set_error(self, code: int, flags: int = 0, state: int = can.STATE_ERROR) -> None:
        self.error_code = code & 0xFF
        self.flags |= flags & 0xFF
        self.state = state

    def set_warning(self, code: int, flags: int = 0) -> None:
        self.set_error(code, flags, can.STATE_WARN)

    def enter_safe(self) -> None:
        self.state = can.STATE_SAFE

    def clear_error(self) -> None:
        self.error_code = 0
        self.flags = 0
        if self.state in (can.STATE_WARN, can.STATE_ERROR, can.STATE_SAFE):
            self.state = can.STATE_OK

    def set_error_counters(self, tec: int, rec: int) -> None:
        if not 0 <= tec <= 0xFF or not 0 <= rec <= 0xFF:
            raise ValueError("error counters must be 0..255")
        self.tec = tec
        self.rec = rec

    def report_bus_off(self) -> None:
        self.set_error(can.ERROR_CAN_BUS_OFF, can.FLAG_BUS_OFF)

    def report_error_passive(self) -> None:
        self.set_warning(can.ERROR_CAN_ERROR_PASSIVE, can.FLAG_ERROR_PASSIVE)

    def report_rx_overflow(self) -> None:
        self.set_warning(can.ERROR_CAN_RX_OVERFLOW, can.FLAG_RX_OVERFLOW)

    def report_tx_failure(self) -> None:
        self.set_warning(can.ERROR_CAN_TX_TIMEOUT, can.FLAG_TX_FAILURE)

    def report_sensor_timeout(self) -> None:
        self.set_warning(can.ERROR_SENSOR_TIMEOUT, can.FLAG_SENSOR_TIMEOUT)

    def report_low_voltage(self) -> None:
        self.set_warning(can.ERROR_LOW_VOLTAGE, can.FLAG_LOW_VOLTAGE)

    def report_watchdog_reset(self) -> None:
        self.error_code = can.ERROR_WATCHDOG_RESET
        self.flags |= can.FLAG_WATCHDOG_RESET

    def _sync_sensor_mask(self) -> None:
        mask = 0
        for sensor_id in self._sensor_enabled:
            mask |= 1 << sensor_id
        self._params[can.PARAM_SENSOR_ENABLE] = mask


class PeerMonitor:
    """Jetson 侧心跳监控：3 s 无心跳判离线，状态翻转时发事件。"""

    def __init__(
        self,
        local_id: int = can.NODE_JETSON,
        timeout_ms: int = DEFAULT_OFFLINE_MS,
    ) -> None:
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be > 0")
        self.local_id = local_id
        self.timeout_ms = timeout_ms
        self._peers: Dict[int, PeerStatus] = {}
        self._seq = can.SeqCounter()

    def on_frame(self, frame: can.CanFrame, now_ms: int) -> List[can.CanFrame]:
        try:
            heartbeat = can.decode_heartbeat(frame)
        except ValueError:
            return []
        if heartbeat.src == self.local_id:
            return []

        events: List[can.CanFrame] = []
        old = self._peers.get(heartbeat.src)
        if old is None or not old.online:
            events.append(self._event(can.EVENT_NODE_ONLINE, heartbeat.src, now_ms))

        self._peers[heartbeat.src] = PeerStatus(
            node_id=heartbeat.src,
            online=True,
            last_seen_ms=now_ms,
            state=heartbeat.state,
            error_code=heartbeat.error_code,
        )
        return events

    def poll(self, now_ms: int) -> List[can.CanFrame]:
        events: List[can.CanFrame] = []
        for node_id, peer in list(self._peers.items()):
            if peer.online and now_ms - peer.last_seen_ms > self.timeout_ms:
                self._peers[node_id] = PeerStatus(
                    node_id=peer.node_id,
                    online=False,
                    last_seen_ms=peer.last_seen_ms,
                    state=peer.state,
                    error_code=peer.error_code,
                )
                events.append(self._event(can.EVENT_NODE_OFFLINE, node_id, now_ms))
        return events

    def status(self) -> Dict[int, PeerStatus]:
        return dict(self._peers)

    def online_ids(self) -> List[int]:
        return sorted(n for n, p in self._peers.items() if p.online)

    def is_online(self, node_id: int) -> bool:
        peer = self._peers.get(node_id)
        return bool(peer and peer.online)

    def _event(self, event_code: int, node_id: int, now_ms: int) -> can.CanFrame:
        return can.encode_event(can.Event(
            src=self.local_id,
            dest=can.NODE_BROADCAST,
            event_code=event_code,
            event_data=node_id,
            timestamp_ms=now_ms & 0xFFFFFFFF,
            seq=self._seq.next(),
        ))


__all__ = [
    "FW_VERSION",
    "DEFAULT_HEARTBEAT_MS",
    "DEFAULT_BOOT_MS",
    "DEFAULT_OFFLINE_MS",
    "DEFAULT_REPORT_MS",
    "PeerStatus",
    "CanNode",
    "PeerMonitor",
]
