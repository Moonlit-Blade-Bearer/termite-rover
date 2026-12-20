#!/usr/bin/env python3
"""tools/latency_probe.py 纯统计函数单测（不依赖 ROS）。"""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[4] / 'tools' / 'latency_probe.py'


def _load():
    spec = importlib.util.spec_from_file_location('latency_probe', SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_percentile_and_stats():
    mod = _load()
    assert mod.percentile([], 0.5) is None
    assert mod.percentile([5.0], 0.95) == 5.0
    assert mod.percentile([1, 2, 3, 4, 5], 0.5) == 3.0
    assert mod.percentile([1, 2, 3, 4], 0.5) == 2.5
    st = mod.stats([1.0, 2.0, 3.0, None, float('nan')])
    assert st['n'] == 3
    assert st['min'] == 1.0
    assert st['max'] == 3.0
    assert st['p50'] == 2.0
    assert st['mean'] == 2.0
    assert mod.stats([]) is None


def test_intervals_and_age_ms():
    mod = _load()
    assert mod.intervals_ms([1.0]) == []
    assert mod.intervals_ms([1.0, 1.5, 2.0]) == [500.0, 500.0]

    class _Stamp:
        sec = 10
        nanosec = 500000000

    class _Header:
        stamp = _Stamp()

    class _Msg:
        header = _Header()

    now_ns = 11 * 1000000000
    assert abs(mod._age_ms(now_ns, _Msg()) - 500.0) < 1e-6

    class _Zero(_Msg):
        class _H:
            class _S:
                sec = 0
                nanosec = 0
            stamp = _S()
        header = _H()

    assert mod._age_ms(now_ns, _Zero()) is None
