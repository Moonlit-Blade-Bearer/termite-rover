#!/usr/bin/env python3
"""CSI 导出的纯逻辑：CSV 表头 / 行构建（无 ROS、无网络依赖）。"""
import math
from typing import Dict, List, Optional, Tuple

HEADER = [
    'recv_ns', 'stamp_ns', 'device_seq', 'device_ts', 'src_mac', 'channel',
    'rssi', 'rate', 'sig_mode', 'mcs', 'noise_floor', 'agc_gain', 'ant',
    'csi_len', 'amp_mean', 'amp_std', 'phase_mean', 'phase_std',
    'amp_first8', 'csi_hex',
]

TWO_PI = 2.0 * math.pi


def _mean_std(values: List[float]) -> Tuple[Optional[float], Optional[float]]:
    if not values:
        return None, None
    mean = sum(values) / len(values)
    var = sum((v - mean) * (v - mean) for v in values) / len(values)
    return mean, math.sqrt(var)


def _circular_mean(phases: List[float]) -> Optional[float]:
    if not phases:
        return None
    s = sum(math.sin(p) for p in phases)
    c = sum(math.cos(p) for p in phases)
    return math.atan2(s, c)


def _angular_std(phases: List[float]) -> Optional[float]:
    if not phases:
        return None
    mean = _circular_mean(phases)
    assert mean is not None
    sq = 0.0
    for p in phases:
        d = (p - mean) % TWO_PI
        if d > math.pi:
            d -= TWO_PI
        sq += d * d
    return math.sqrt(sq / len(phases))


def amp_phase_stats(csi: List[int]) -> Dict[str, Optional[float]]:
    """对 int8 的 (imag, real) 交错 CSI 计算幅度/相位统计。"""
    amps: List[float] = []
    phases: List[float] = []
    for i in range(0, len(csi) - 1, 2):
        imag = float(csi[i])
        real = float(csi[i + 1])
        amps.append(math.hypot(real, imag))
        phases.append(math.atan2(imag, real))
    amp_mean, amp_std = _mean_std(amps)
    return {
        'amp_mean': amp_mean,
        'amp_std': amp_std,
        'phase_mean': _circular_mean(phases),
        'phase_std': _angular_std(phases),
    }


def int8_hex(csi: List[int]) -> str:
    """int8 列表按原始字节转十六进制字符串（每字节两位）。"""
    return ''.join('%02x' % (int(v) & 0xFF) for v in csi)


def amp_first8(csi: List[int]) -> str:
    """前 8 个子载波幅度，逗号分隔（供快速观察/绘图）。"""
    parts: List[str] = []
    for i in range(0, len(csi) - 1, 2):
        if len(parts) >= 8:
            break
        parts.append('%.1f' % math.hypot(float(csi[i + 1]), float(csi[i])))
    return ','.join(parts)


def build_row(recv_ns: int, stamp_ns: int, device_seq: int, device_ts: int,
              src_mac: str, channel: int, rssi: int, rate: int, sig_mode: int,
              mcs: int, noise_floor: int, agc_gain: int, ant: int,
              csi: List[int]) -> Dict[str, object]:
    """把一帧 WifiCsi 消息展开成 CSV 一行（dict，键顺序与 HEADER 一致）。"""
    stats = amp_phase_stats(csi)
    row: Dict[str, object] = {
        'recv_ns': int(recv_ns),
        'stamp_ns': int(stamp_ns),
        'device_seq': int(device_seq),
        'device_ts': int(device_ts),
        'src_mac': str(src_mac),
        'channel': int(channel),
        'rssi': int(rssi),
        'rate': int(rate),
        'sig_mode': int(sig_mode),
        'mcs': int(mcs),
        'noise_floor': int(noise_floor),
        'agc_gain': int(agc_gain),
        'ant': int(ant),
        'csi_len': len(csi),
    }
    for key in ('amp_mean', 'amp_std', 'phase_mean', 'phase_std'):
        value = stats[key]
        row[key] = None if value is None else round(float(value), 4)
    row['amp_first8'] = amp_first8(csi)
    row['csi_hex'] = int8_hex(csi)
    return row


__all__ = [
    'HEADER', 'amp_phase_stats', 'int8_hex', 'amp_first8', 'build_row',
]
