#!/usr/bin/env python3
"""ESP32-S3 Wi-Fi CSI 二进制帧协议（纯逻辑，不依赖 ROS/串口）。

固件侧（ESP32-S3, 921600 baud）每采集到一帧 CSI 发送：
    magic(2)=A5 5A | version(1)=1 | type(1)=1 | seq(u32 LE) | dev_ts(u32 LE) |
    src_mac(6) | channel(u8) | rssi(i8) | rate(u8) | sig_mode(u8) | mcs(u8) |
    noise_floor(i8) | agc_gain(u8) | ant(u8) | csi_len(u16 LE) | csi(len bytes) |
    crc16(u16 LE, CRC-16/CCITT-FALSE over version..csi)

CSI 原始字节按 Espressif 约定为有符号 int8 的 (imag, real) 交错对。
固件若看到 first_word_invalid=true，会把 CSI 前 4 字节清零后再发送。
"""
import math
import struct
from typing import Dict, List, Mapping, NamedTuple, Sequence, Tuple, Union

MAGIC = b'\xa5\x5a'
VERSION = 1
TYPE_CSI = 1
TYPE_STATS = 2
HEADER_LENGTH = 28
CRC_LENGTH = 2
MAX_CSI_LENGTH = 2048
STATS_LENGTH = 20


class WifiCsiFrame(NamedTuple):
    seq: int
    timestamp: int
    mac: str
    channel: int
    rssi: int
    rate: int
    sig_mode: int
    mcs: int
    noise_floor: int
    agc_gain: int
    ant: int
    csi: bytes


class WifiCsiStats(NamedTuple):
    """固件每 5 s 上报的板端统计帧（type=2，旧固件不发，向后兼容）。"""
    seq: int
    timestamp: int
    callbacks: int
    dropped: int
    udp_packets: int
    queue_high_water: int
    queue_capacity: int
    max_tx_us: int


def _make_crc_table() -> Tuple[int, ...]:
    table = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
        table.append(crc)
    return tuple(table)


_CRC_TABLE = _make_crc_table()


def crc16_ccitt(data: bytes) -> int:
    """CRC-16/CCITT-FALSE（init 0xFFFF, poly 0x1021, 不反转）。"""
    crc = 0xFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ _CRC_TABLE[((crc >> 8) ^ byte) & 0xFF]
    return crc


def format_mac(mac: Sequence[int]) -> str:
    if len(mac) != 6:
        raise ValueError('MAC 必须是 6 字节')
    return ':'.join('%02x' % (int(x) & 0xFF) for x in mac)


def parse_mac(text: str) -> bytes:
    parts = text.replace('-', ':').split(':')
    if len(parts) != 6:
        raise ValueError('MAC 格式应为 aa:bb:cc:dd:ee:ff')
    try:
        values = [int(p, 16) for p in parts]
    except ValueError:
        raise ValueError('MAC 含非法十六进制字符')
    if any(v < 0 or v > 255 for v in values):
        raise ValueError('MAC 字节超出 0..255')
    return bytes(values)


def build_frame(seq: int, timestamp: int, mac: Union[str, Sequence[int]],
                channel: int, rssi: int, rate: int = 0, sig_mode: int = 0,
                mcs: int = 0, noise_floor: int = 0, agc_gain: int = 0,
                ant: int = 0, csi: bytes = b'') -> bytes:
    """构造一个协议帧（固件/测试/模拟器共用）。"""
    mac_bytes = parse_mac(mac) if isinstance(mac, str) else bytes(mac)
    if len(mac_bytes) != 6:
        raise ValueError('MAC 必须是 6 字节')
    csi = bytes(csi)
    if len(csi) > MAX_CSI_LENGTH:
        raise ValueError('CSI 长度 %d 超过上限 %d' % (len(csi), MAX_CSI_LENGTH))
    header = bytearray()
    header += MAGIC
    header += struct.pack('<BBII', VERSION, TYPE_CSI,
                          int(seq) & 0xFFFFFFFF, int(timestamp) & 0xFFFFFFFF)
    header += mac_bytes
    header += struct.pack('<BbBBBbBBH', int(channel) & 0xFF,
                          int(rssi), int(rate) & 0xFF, int(sig_mode) & 0xFF,
                          int(mcs) & 0xFF, int(noise_floor),
                          int(agc_gain) & 0xFF, int(ant) & 0xFF, len(csi))
    frame = header + csi
    crc = crc16_ccitt(bytes(frame[2:]))
    return bytes(frame) + struct.pack('<H', crc)


def build_stats_frame(seq: int, timestamp: int, callbacks: int, dropped: int,
                      udp_packets: int, queue_high_water: int,
                      queue_capacity: int, max_tx_us: int) -> bytes:
    """构造固件统计帧（type=2），测试/模拟器用。"""
    for value in (callbacks, dropped, udp_packets, queue_high_water,
                  queue_capacity, max_tx_us):
        if value < 0:
            raise ValueError('统计字段不能为负')
    if queue_high_water > 0xFFFF or queue_capacity > 0xFFFF or max_tx_us > 0xFFFFFFFF:
        raise ValueError('统计字段超出范围')
    payload = struct.pack('<IIIHHI', int(callbacks), int(dropped),
                          int(udp_packets), int(queue_high_water),
                          int(queue_capacity), int(max_tx_us))
    header = bytearray()
    header += MAGIC
    header += struct.pack('<BBII', VERSION, TYPE_STATS,
                          int(seq) & 0xFFFFFFFF, int(timestamp) & 0xFFFFFFFF)
    header += b'\x00' * 6
    header += struct.pack('<BbBBBbBBH', 0, 0, 0, 0, 0, 0, 0, 0, len(payload))
    frame = header + payload
    crc = crc16_ccitt(bytes(frame[2:]))
    return bytes(frame) + struct.pack('<H', crc)


def parse_stats(seq: int, timestamp: int, payload: bytes) -> WifiCsiStats:
    if len(payload) != STATS_LENGTH:
        raise ValueError('统计负载长度应为 %d，实际 %d' % (STATS_LENGTH, len(payload)))
    (callbacks, dropped, udp_packets, queue_high_water,
     queue_capacity, max_tx_us) = struct.unpack('<IIIHHI', payload)
    return WifiCsiStats(seq=seq, timestamp=timestamp, callbacks=callbacks,
                        dropped=dropped, udp_packets=udp_packets,
                        queue_high_water=queue_high_water,
                        queue_capacity=queue_capacity, max_tx_us=max_tx_us)


def counter_deltas(prev: Mapping[str, int],
                   curr: Mapping[str, int]) -> Dict[str, int]:
    """同一组累计计数器在两次上报间的增量；计数回退（重连/清零）按 0 处理。"""
    out = {}
    for key, value in curr.items():
        old = prev.get(key, value)
        delta = int(value) - int(old)
        out[str(key)] = delta if delta >= 0 else 0
    return out


class FrameParser:
    """流式解析串口字节流，支持半包/粘包/垃圾字节/CRC 校验。"""

    def __init__(self, max_csi_length: int = MAX_CSI_LENGTH):
        if max_csi_length <= 0 or max_csi_length > 65535:
            raise ValueError('max_csi_length 必须在 1..65535')
        self.max_csi_length = int(max_csi_length)
        self.buf = bytearray()
        self.frames = 0
        self.bad_crc = 0
        self.bad_length = 0
        self.skipped_bytes = 0

    def reset(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> List[Union[WifiCsiFrame, WifiCsiStats]]:
        if data:
            self.buf.extend(data)
        out: List[Union[WifiCsiFrame, WifiCsiStats]] = []
        while True:
            idx = self.buf.find(MAGIC)
            if idx < 0:
                # 保留最后一个可能为 magic 首字节的数据
                keep = 1 if self.buf.endswith(MAGIC[:1]) else 0
                drop = len(self.buf) - keep
                if drop > 0:
                    self.skipped_bytes += drop
                    del self.buf[:drop]
                break
            if idx > 0:
                self.skipped_bytes += idx
                del self.buf[:idx]
            if len(self.buf) < HEADER_LENGTH:
                break
            csi_len = struct.unpack_from('<H', self.buf, 26)[0]
            if csi_len > self.max_csi_length:
                self.bad_length += 1
                self.skipped_bytes += 1
                del self.buf[0]
                continue
            total = HEADER_LENGTH + csi_len + CRC_LENGTH
            if len(self.buf) < total:
                break
            raw = bytes(self.buf[:total])
            version, typ = raw[2], raw[3]
            if version != VERSION or typ not in (TYPE_CSI, TYPE_STATS):
                self.bad_length += 1
                self.skipped_bytes += 1
                del self.buf[0]
                continue
            if typ == TYPE_STATS and csi_len != STATS_LENGTH:
                self.bad_length += 1
                self.skipped_bytes += 1
                del self.buf[0]
                continue
            crc_expected = struct.unpack_from('<H', raw, total - CRC_LENGTH)[0]
            crc_actual = crc16_ccitt(raw[2:total - CRC_LENGTH])
            if crc_actual != crc_expected:
                self.bad_crc += 1
                self.skipped_bytes += 1
                del self.buf[0]
                continue
            seq, timestamp = struct.unpack_from('<II', raw, 4)
            if typ == TYPE_STATS:
                payload = raw[HEADER_LENGTH:HEADER_LENGTH + STATS_LENGTH]
                out.append(parse_stats(seq, timestamp, payload))
                self.frames += 1
                del self.buf[:total]
                continue
            mac = format_mac(raw[12:18])
            (channel, rssi, rate, sig_mode, mcs, noise_floor,
             agc_gain, ant, csi_len2) = struct.unpack_from('<BbBBBbBBH', raw, 18)
            csi = raw[HEADER_LENGTH:HEADER_LENGTH + csi_len2]
            frame = WifiCsiFrame(seq=seq, timestamp=timestamp, mac=mac,
                                 channel=channel, rssi=rssi, rate=rate,
                                 sig_mode=sig_mode, mcs=mcs,
                                 noise_floor=noise_floor, agc_gain=agc_gain,
                                 ant=ant, csi=csi)
            out.append(frame)
            self.frames += 1
            del self.buf[:total]
        return out


def csi_to_int8_list(csi: bytes) -> List[int]:
    """把原始 CSI 字节转成有符号 int8 列表（ROS int8[] 用）。"""
    return [b - 256 if b >= 128 else b for b in bytes(csi)]


def csi_mean_amplitude(csi: bytes) -> float:
    """CSI 所有 I/Q 对的平均幅度（sqrt(imag^2 + real^2)）。"""
    vals = csi_to_int8_list(csi)
    total = 0.0
    count = 0
    for i in range(0, len(vals) - 1, 2):
        total += math.hypot(float(vals[i + 1]), float(vals[i]))
        count += 1
    return total / count if count else 0.0


def seq_gap_dropped(prev_seq: int, seq: int) -> int:
    """32 位回绕序号之间丢了几个包；重复/乱序/重置返回 0。"""
    delta = (int(seq) - int(prev_seq)) & 0xFFFFFFFF
    if delta <= 1 or delta >= 0x80000000:
        return 0
    return delta - 1


def csi_iq_pairs(csi: bytes) -> List[Tuple[int, int]]:
    """解析为 [(imag, real), ...] 有符号整数对（奇数尾字节丢弃）。"""
    vals = csi_to_int8_list(csi)
    return [(vals[i], vals[i + 1]) for i in range(0, len(vals) - 1, 2)]


def csi_amplitude_phase(csi: bytes) -> Tuple[List[float], List[float]]:
    """CSI 子载波幅度/相位（供离线特征提取/融合用）。"""
    amps = []
    phases = []
    for imag, real in csi_iq_pairs(csi):
        amps.append(math.sqrt(float(imag * imag + real * real)))
        phases.append(math.atan2(float(imag), float(real)))
    return amps, phases


__all__ = [
    'MAGIC', 'VERSION', 'TYPE_CSI', 'TYPE_STATS', 'HEADER_LENGTH',
    'CRC_LENGTH', 'MAX_CSI_LENGTH', 'STATS_LENGTH', 'WifiCsiFrame',
    'WifiCsiStats', 'crc16_ccitt', 'format_mac', 'parse_mac',
    'build_frame', 'build_stats_frame', 'parse_stats', 'counter_deltas',
    'FrameParser', 'csi_to_int8_list', 'seq_gap_dropped',
    'csi_mean_amplitude', 'csi_iq_pairs', 'csi_amplitude_phase',
]
