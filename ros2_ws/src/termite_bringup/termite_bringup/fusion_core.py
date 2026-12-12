#!/usr/bin/env python3
"""T10.3 融合栅格的纯数学（无 ROS / 无消息依赖）。"""
from typing import List, Optional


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
