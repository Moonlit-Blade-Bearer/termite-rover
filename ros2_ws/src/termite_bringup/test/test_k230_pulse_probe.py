#!/usr/bin/env python3
"""tools/k230_pulse_probe.py 纯函数单测（不依赖 ROS / 硬件）。"""
import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / 'tools' / 'k230_pulse_probe.py'


def _load():
    spec = importlib.util.spec_from_file_location('k230_pulse_probe', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_crc16_and_parse_line():
    mod = _load()
    assert mod.crc16(b'123456789') == 0x29B1

    payload = json.dumps({'t': 1234, 'p': 1000, 'pn': 2, 'd': []}).encode()
    line = b'$D,7,' + payload + b',' + ('%04X' % mod.crc16(payload)).encode()
    seq, data = mod.parse_detection_line(line)
    assert seq == b'7'
    assert data['t'] == 1234
    assert data['p'] == 1000
    assert data['pn'] == 2

    bad = b'$D,7,' + payload + b',0000'
    assert mod.parse_detection_line(bad) is None
    assert mod.parse_detection_line(b'$READY K230 detector') is None


def test_percentile_and_stats():
    mod = _load()
    assert mod.percentile([], 0.5) is None
    assert mod.percentile([5.0], 0.95) == 5.0
    assert mod.percentile([1, 2, 3, 4], 0.5) == 2.5
    st = mod.stats([10.0, 20.0, 30.0, None, float('nan')])
    assert st['n'] == 3
    assert st['p50'] == 20.0
    assert st['mean'] == 20.0
    assert mod.stats([]) is None
