#!/usr/bin/env python3
"""深度后处理：薄板偏移校正 + 保守深度区间。

依据 `docs/测试误差分析.md`：
- 5mm/10mm 附近模型整体偏高，val/test 都支持 `6 <= raw < 12` 时减 3.5mm；
- 45/50mm 深度不可当精确值，raw >= 35mm 给更宽区间并标 low confidence；
- 其余区间给 ±15mm 的保守区间（12–35mm 的 test 覆盖率约 85%）。

纯逻辑，不依赖 ROS/模型。
"""
from __future__ import annotations

THIN_LO = 6.0
THIN_HI = 12.0
THIN_OFFSET = 3.5

BAND_THIN = 10.0
BAND_MID = 15.0
BAND_HIGH = 15.0

THICKNESS_MAX = 50.0


def correct_depth(raw_mm: float) -> float:
    """薄板偏移校正；只对 raw 在 [6,12) mm 生效。"""
    raw = float(raw_mm)
    if THIN_LO <= raw < THIN_HI:
        return max(0.0, raw - THIN_OFFSET)
    return raw


def depth_band(raw_mm: float) -> tuple[float, float, str]:
    """返回 (low, high, confidence)。

    - raw < 12：±10mm，low；
    - 12 <= raw < 35：±15mm，medium；
    - raw >= 35：±15mm，low（45/50mm 不可当精确值）。
    区间基于校正后的深度，裁剪到 0–50mm。
    """
    raw = float(raw_mm)
    corrected = correct_depth(raw)
    if raw < 12.0:
        width = BAND_THIN
        confidence = "low"
    elif raw < 35.0:
        width = BAND_MID
        confidence = "medium"
    else:
        width = BAND_HIGH
        confidence = "low"

    low = max(0.0, corrected - width)
    high = min(THICKNESS_MAX, corrected + width)
    return low, high, confidence


__all__ = [
    "THIN_LO",
    "THIN_HI",
    "THIN_OFFSET",
    "THICKNESS_MAX",
    "correct_depth",
    "depth_band",
]
