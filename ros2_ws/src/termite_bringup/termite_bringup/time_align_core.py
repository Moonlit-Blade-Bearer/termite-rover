#!/usr/bin/env python3
"""时间对齐统计的纯逻辑实现（无 ROS 依赖）。

`time_align_monitor.py` 只负责订阅/发布，统计逻辑放在这里，便于 PC 单测。
行为与原节点保持一致：

- 每路消息计数；
- 三路配对的 spread / 两两时间差；
- P50 / P95（与原节点相同的排序取整规则）；
- 窗口重置。
"""
from typing import Dict, List, Optional, Tuple

from dataclasses import dataclass, field

COUNT_KEYS = ("scan", "vision", "radar")
PAIR_KEYS = ("scan_vision", "scan_radar", "vision_radar")


def message_stamp(sec: int, nanosec: int) -> float:
    """ROS header.stamp -> 秒。"""
    return sec + nanosec * 1e-9


def percentile_ms(values: List[float], q: float) -> Optional[float]:
    """与节点原实现一致：排序后取 int(q*(n-1))，转毫秒并保留 1 位。"""
    if not values:
        return None
    ordered = sorted(values)
    index = int(q * (len(ordered) - 1))
    return round(ordered[index] * 1000, 1)


def pair_deltas(
    ts_scan: float,
    ts_vision: float,
    ts_radar: float,
) -> Tuple[float, Dict[str, float]]:
    """返回 (三路最大 spread, 两两绝对差)。"""
    stamps = (ts_scan, ts_vision, ts_radar)
    spread = max(stamps) - min(stamps)
    pairs = {
        "scan_vision": abs(ts_scan - ts_vision),
        "scan_radar": abs(ts_scan - ts_radar),
        "vision_radar": abs(ts_vision - ts_radar),
    }
    return spread, pairs


@dataclass
class AlignWindow:
    """一个统计窗口；节点每次 report 后调用 reset(now)。"""

    window_start: float
    counts: Dict[str, int] = field(default_factory=lambda: {k: 0 for k in COUNT_KEYS})
    matched: int = 0
    spreads: List[float] = field(default_factory=list)
    pairs: Dict[str, List[float]] = field(
        default_factory=lambda: {k: [] for k in PAIR_KEYS}
    )

    def on_scan(self) -> None:
        self.counts["scan"] += 1

    def on_vision(self) -> None:
        self.counts["vision"] += 1

    def on_radar(self) -> None:
        self.counts["radar"] += 1

    def on_synced(
        self,
        ts_scan: float,
        ts_vision: float,
        ts_radar: float,
    ) -> None:
        spread, pairs = pair_deltas(ts_scan, ts_vision, ts_radar)
        self.spreads.append(spread)
        for key, value in pairs.items():
            self.pairs[key].append(value)
        self.matched += 1

    def should_warn(self) -> bool:
        """雷达有消息但三路一个都没配上，提示 slop 可能不够。"""
        return self.matched == 0 and self.counts["radar"] > 0

    def report(self, now: float) -> dict:
        elapsed = max(now - self.window_start, 1e-6)
        n = len(self.spreads)
        p50: Optional[float]
        p95: Optional[float]
        if n:
            ordered = sorted(self.spreads)
            p50 = ordered[int(0.50 * (n - 1))]
            p95 = ordered[int(0.95 * (n - 1))]
        else:
            p50 = p95 = None

        base = max(min(self.counts.values()), 1)
        return {
            "window_s": round(elapsed, 1),
            "rates_hz": {
                key: round(value / elapsed, 2)
                for key, value in self.counts.items()
            },
            "matched": self.matched,
            "align_rate": round(self.matched / base, 3),
            "spread_p50_ms": None if p50 is None else round(p50 * 1000, 1),
            "spread_p95_ms": None if p95 is None else round(p95 * 1000, 1),
            "pair_p50_ms": {
                key: percentile_ms(values, 0.50)
                for key, values in self.pairs.items()
            },
            "pair_p95_ms": {
                key: percentile_ms(values, 0.95)
                for key, values in self.pairs.items()
            },
        }

    def reset(self, now: float) -> None:
        self.window_start = now
        self.counts = {k: 0 for k in COUNT_KEYS}
        self.matched = 0
        self.spreads = []
        self.pairs = {k: [] for k in PAIR_KEYS}


__all__ = [
    "COUNT_KEYS",
    "PAIR_KEYS",
    "message_stamp",
    "percentile_ms",
    "pair_deltas",
    "AlignWindow",
]
