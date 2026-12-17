#!/usr/bin/env python3
"""csi_radar_align_core 纯逻辑单测。"""
import pytest

from termite_bringup.csi_radar_align_core import (
    ALIGN_HEADER,
    basic_stats,
    debug_number,
    finite_or_none,
    parse_debug,
    window_indices,
)


def test_window_indices_inclusive_bounds():
    csi = [10, 20, 30, 40, 50]
    # window 30ns -> [20, 50]
    lo, hi = window_indices(csi, 50, 30e-9)
    assert (lo, hi) == (1, 5)
    # 包含端点
    assert csi[lo:hi] == [20, 30, 40, 50]


def test_window_indices_empty_and_before_all():
    assert window_indices([], 100, 1.0) == (0, 0)
    assert window_indices([10, 20], 5, 1.0) == (0, 0)
    # 窗口完全在所有 CSI 之后
    assert window_indices([10, 20], 100, 50e-9) == (2, 2)


def test_window_indices_too_short_window_excludes_older():
    csi = [0, 10, 20, 30]
    lo, hi = window_indices(csi, 30, 15e-9)
    assert csi[lo:hi] == [20, 30]


def test_window_indices_rejects_bad_window():
    with pytest.raises(ValueError):
        window_indices([1, 2], 2, 0)
    with pytest.raises(ValueError):
        window_indices([1, 2], 2, -1.0)


def test_basic_stats():
    st = basic_stats([1.0, 2.0, 3.0, 4.0])
    assert st['mean'] == pytest.approx(2.5)
    assert st['std'] == pytest.approx(1.118033988749895)
    assert st['min'] == 1.0 and st['max'] == 4.0
    assert basic_stats([]) == {'mean': None, 'std': None, 'min': None, 'max': None}


def test_parse_debug():
    assert parse_debug('{"publish_latency_ms": 123.4}') == {'publish_latency_ms': 123.4}
    assert parse_debug('not json') == {}
    assert parse_debug('') == {}
    assert parse_debug('[1, 2]') == {}
    assert parse_debug(None) == {}


def test_debug_number_and_finite_or_none():
    dbg = {'a': 12.5, 'b': '3.5', 'c': None, 'd': True, 'e': 'x'}
    assert debug_number(dbg, 'a') == 12.5
    assert debug_number(dbg, 'b') == 3.5
    assert debug_number(dbg, 'c') is None
    assert debug_number(dbg, 'd') is None
    assert debug_number(dbg, 'e') is None
    assert debug_number(dbg, 'missing') is None
    assert finite_or_none(float('nan')) is None
    assert finite_or_none(float('inf')) is None
    assert finite_or_none('2.5') == 2.5


def test_header_unique():
    assert len(ALIGN_HEADER) == len(set(ALIGN_HEADER))
    assert 'csi_frames' in ALIGN_HEADER and 'radar_detected' in ALIGN_HEADER
