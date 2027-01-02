#!/usr/bin/env python3
"""T10.3 融合栅格的纯数学（无 ROS / 无消息依赖）。"""
from typing import Dict, List, Optional

SENSOR_KEYS = ('scan', 'vision', 'radar', 'csi')


def stamp_seconds(sec: int, nanosec: int) -> float:
    return float(sec) + float(nanosec) * 1e-9


def effective_stamp(sec: int, nanosec: int, scan_time: float = 0.0,
                    fallback: float = 0.0) -> float:
    """把 header.stamp 转成数据实际覆盖的结束时刻。

    - RPLIDAR 的 stamp 是扫描起点，数据覆盖 [stamp, stamp+scan_time]；
    - 时间戳 <=0 时用 fallback（通常是 time.time()）。
    """
    ts = stamp_seconds(sec, nanosec)
    if ts <= 0:
        ts = float(fallback)
    if 0.0 < scan_time <= 1.0:
        ts += scan_time
    return ts


def age_ms(now: float, stamp: Optional[float]) -> Optional[float]:
    if stamp is None:
        return None
    return (now - stamp) * 1000.0


def percentile(values: List[float], q: float) -> Optional[float]:
    """与现有 fusion_grid 一致的 nearest-rank 取法。"""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[int(q * (len(ordered) - 1))]


def valid_flags(now: float, stamps: Dict[str, Optional[float]],
                limits: Dict[str, float]) -> Dict[str, bool]:
    """每路是否新鲜：收到过且 age <= 上限。

    age 允许略为负（例如 scan 的 header.stamp 加 scan_time 后可能超过当前
    时刻几毫秒），只要不超过上限就算有效。
    """
    flags: Dict[str, bool] = {}
    for key in limits:
        stamp = stamps.get(key)
        flags[key] = stamp is not None and (float(now) - float(stamp)) <= float(limits[key])
    return flags


__all__ = [
    'SENSOR_KEYS',
    'stamp_seconds',
    'effective_stamp',
    'age_ms',
    'percentile',
    'valid_flags',
]
