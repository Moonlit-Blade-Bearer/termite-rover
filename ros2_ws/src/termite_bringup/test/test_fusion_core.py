#!/usr/bin/env python3
"""fusion_core 纯逻辑测试（不需要 ROS）。"""
import pytest

from termite_bringup.fusion_core import (
    age_ms,
    effective_stamp,
    percentile,
    stamp_seconds,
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
