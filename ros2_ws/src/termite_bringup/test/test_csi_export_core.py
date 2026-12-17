#!/usr/bin/env python3
"""csi_export_core 纯逻辑单测。"""
import math

import pytest

from termite_bringup.csi_export_core import (
    HEADER,
    amp_first8,
    amp_phase_stats,
    build_row,
    int8_hex,
)

CSI_3_PAIRS = [0, 4, 3, 0, 0, -4]  # (imag, real): (0,4),(3,0),(0,-4)


def test_header_fields():
    assert HEADER[0] == 'recv_ns'
    assert HEADER[-1] == 'csi_hex'
    assert 'amp_first8' in HEADER
    assert len(HEADER) == 20


def test_amp_phase_stats_basic():
    stats = amp_phase_stats(CSI_3_PAIRS)
    assert stats['amp_mean'] == pytest.approx(11.0 / 3.0)
    assert stats['amp_std'] == pytest.approx(math.sqrt(2.0) / 3.0)
    # 相位 0, pi/2, pi -> 圆周均值 pi/2，角距离标准差 pi/sqrt(6)
    assert stats['phase_mean'] == pytest.approx(math.pi / 2.0, abs=1e-9)
    assert stats['phase_std'] == pytest.approx(math.pi / math.sqrt(6.0), abs=1e-6)


def test_amp_phase_stats_empty():
    stats = amp_phase_stats([])
    assert stats == {'amp_mean': None, 'amp_std': None,
                     'phase_mean': None, 'phase_std': None}


def test_int8_hex_roundtrip():
    vals = [0, 1, -1, 127, -128, 255]
    assert int8_hex(vals) == '0001ff7f80ff'


def test_amp_first8():
    assert amp_first8(CSI_3_PAIRS) == '4.0,3.0,4.0'
    assert amp_first8([]) == ''


def test_build_row_fields():
    row = build_row(123, 456, 7, 8, '80:b5:4e:e3:20:0c', 4, -40, 11, 1, 6,
                    -96, 0, 0, CSI_3_PAIRS)
    assert row['recv_ns'] == 123
    assert row['stamp_ns'] == 456
    assert row['device_seq'] == 7
    assert row['device_ts'] == 8
    assert row['src_mac'] == '80:b5:4e:e3:20:0c'
    assert row['channel'] == 4
    assert row['rssi'] == -40
    assert row['csi_len'] == 6
    assert row['amp_mean'] == pytest.approx(round(11.0 / 3.0, 4))
    assert row['amp_first8'] == '4.0,3.0,4.0'
    assert row['csi_hex'] == '0004030000fc'
    # 行键顺序与表头一致
    assert [k for k in row] == HEADER
