#!/usr/bin/env python3
"""毫米波检测窗口与 WiFi CSI 离线对齐的纯逻辑（无 ROS / 无 numpy）。"""
import bisect
import json
from typing import Any, Dict, Optional, Sequence, Tuple

ALIGN_HEADER = [
    'radar_index',
    'radar_stamp_ns',
    'radar_stamp_s',
    'radar_valid',
    'radar_detected',
    'radar_confidence',
    'radar_depth_mm',
    'radar_infer_ms',
    'radar_source',
    'radar_publish_latency_ms',
    'radar_depth_low_mm',
    'radar_depth_high_mm',
    'radar_depth_confidence',
    'csi_frames',
    'csi_rssi_mean',
    'csi_rssi_std',
    'csi_rssi_min',
    'csi_rssi_max',
    'csi_amp_mean',
    'csi_frame_amp_mean',
    'csi_frame_amp_std',
    'csi_subcarrier_time_std_mean',
    'csi_active_subcarriers',
    'csi_last_gap_ms',
    'csi_span_ms',
]


def window_indices(csi_stamps_ns: Sequence[int], radar_stamp_ns: int,
                   window_s: float) -> Tuple[int, int]:
    """返回 CSI 时间戳在 [radar_stamp - window, radar_stamp] 内的 [lo, hi) 下标。

    雷达的消息时间戳是窗口结束帧时刻（window_end_ns），所以取它之前的
    同一时间长度窗口；两端都包含。要求 csi_stamps_ns 升序。
    """
    if window_s <= 0:
        raise ValueError('window_s must be positive')
    start_ns = int(radar_stamp_ns) - int(round(float(window_s) * 1e9))
    end_ns = int(radar_stamp_ns)
    lo = bisect.bisect_left(csi_stamps_ns, start_ns)
    hi = bisect.bisect_right(csi_stamps_ns, end_ns)
    return lo, hi


def basic_stats(values: Sequence[float]) -> Dict[str, Optional[float]]:
    """总体均值/标准差/最小/最大；空序列返回 None 字段。"""
    if not values:
        return {'mean': None, 'std': None, 'min': None, 'max': None}
    vals = [float(v) for v in values]
    mean = sum(vals) / len(vals)
    var = sum((v - mean) * (v - mean) for v in vals) / len(vals)
    return {
        'mean': mean,
        'std': var ** 0.5,
        'min': min(vals),
        'max': max(vals),
    }


def parse_debug(debug_json: str) -> Dict[str, Any]:
    """解析 TermiteDetection.debug_json；非法/非 dict 返回空字典。"""
    if not debug_json:
        return {}
    try:
        data = json.loads(debug_json)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def debug_number(debug: Dict[str, Any], key: str) -> Optional[float]:
    """从 debug dict 取数值字段；缺失/非数值返回 None。"""
    value = debug.get(key)
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def finite_or_none(value: float) -> Optional[float]:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return v


__all__ = [
    'ALIGN_HEADER', 'window_indices', 'basic_stats', 'parse_debug',
    'debug_number', 'finite_or_none',
]
