#!/usr/bin/env python3
"""fusion_core 纯逻辑测试（不需要 ROS）。"""
import pytest

from termite_bringup.fusion_core import (
    age_ms,
    effective_stamp,
    percentile,
    stamp_seconds,
    valid_flags,
)


def test_stamp_seconds():
    assert stamp_seconds(10, 500_000_000) == 10.5


def test_effective_stamp_normal():
    assert effective_stamp(10, 0) == 10.0


def test_effective_stamp_scan_time():
    assert effective_stamp(10, 0, scan_time=0.1) == pytest.approx(10.1)


def test_effective_stamp_ignores_bad_scan_time():
    assert effective_stamp(10, 0, scan_time=0.0) == 10.0
    assert effective_stamp(10, 0, scan_time=-0.1) == 10.0
    assert effective_stamp(10, 0, scan_time=2.0) == 10.0


def test_effective_stamp_fallback():
    assert effective_stamp(0, 0, fallback=123.5) == 123.5


def test_age_ms():
    assert age_ms(10.5, 10.0) == pytest.approx(500.0)
    assert age_ms(10.5, None) is None


def test_percentile_empty():
    assert percentile([], 0.95) is None


def test_percentile_nearest_rank():
    values = [1.0, 2.0, 3.0, 4.0]
    assert percentile(values, 0.50) == 2.0
    assert percentile(values, 0.95) == 3.0
    assert percentile([5.0], 0.95) == 5.0


def test_valid_flags_missing_fresh_boundary_and_stale():
    limits = {'scan': 0.25, 'vision': 0.3, 'radar': 3.0, 'csi': 0.25}
    now = 100.0
    stamps = {
        'scan': 100.0 - 0.25,   # 恰好等于上限：有效
        'vision': 100.0 + 0.01,  # 允许轻微负 age：有效
        'radar': 100.0 - 3.01,   # 超过上限：失效
        'csi': None,             # 从未收到：失效
    }
    flags = valid_flags(now, stamps, limits)
    assert flags == {
        'scan': True,
        'vision': True,
        'radar': False,
        'csi': False,
    }


def test_valid_flags_empty_when_no_limits():
    assert valid_flags(1.0, {'scan': 0.0}, {}) == {}
