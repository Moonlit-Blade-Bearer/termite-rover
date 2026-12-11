#!/usr/bin/env python3
"""time_align_core 纯逻辑测试（不需要 ROS/硬件）。"""
import pytest

from termite_bringup import time_align_core as core


def test_message_stamp():
    assert core.message_stamp(12, 500_000_000) == 12.5
    assert core.message_stamp(0, 0) == 0.0


def test_percentile_ms_empty_and_single():
    assert core.percentile_ms([], 0.5) is None
    assert core.percentile_ms([0.1234], 0.5) == 123.4


def test_percentile_ms_known_values():
    values = [0.1, 0.2, 0.3, 0.4]
    assert core.percentile_ms(values, 0.0) == 100.0
    assert core.percentile_ms(values, 0.5) == 200.0
    assert core.percentile_ms(values, 0.95) == 300.0
    assert core.percentile_ms(values, 1.0) == 400.0


def test_pair_deltas():
    spread, pairs = core.pair_deltas(10.0, 10.05, 10.2)
    assert spread == pytest.approx(0.2)
    assert pairs["scan_vision"] == pytest.approx(0.05)
    assert pairs["scan_radar"] == pytest.approx(0.2)
    assert pairs["vision_radar"] == pytest.approx(0.15)


def test_empty_report():
    window = core.AlignWindow(window_start=100.0)
    report = window.report(101.0)

    assert report["window_s"] == 1.0
    assert report["rates_hz"] == {"scan": 0.0, "vision": 0.0, "radar": 0.0}
    assert report["matched"] == 0
    assert report["align_rate"] == 0.0
    assert report["spread_p50_ms"] is None
    assert report["spread_p95_ms"] is None
    assert report["pair_p50_ms"] == {
        "scan_vision": None, "scan_radar": None, "vision_radar": None,
    }
    assert report["pair_p95_ms"] == {
        "scan_vision": None, "scan_radar": None, "vision_radar": None,
    }
    assert not window.should_warn()


def test_report_with_pairs():
    window = core.AlignWindow(window_start=100.0)
    for _ in range(10):
        window.on_scan()
        window.on_vision()
        window.on_radar()

    samples = [
        (0.0, 0.1, 0.2),
        (0.0, 0.2, 0.4),
        (0.0, 0.3, 0.6),
        (0.0, 0.4, 0.8),
        (0.0, 0.5, 1.0),
    ]
    for sample in samples:
        window.on_synced(*sample)

    report = window.report(110.0)
    assert report["window_s"] == 10.0
    assert report["rates_hz"] == {"scan": 1.0, "vision": 1.0, "radar": 1.0}
    assert report["matched"] == 5
    assert report["align_rate"] == 0.5
    assert report["spread_p50_ms"] == 600.0
    assert report["spread_p95_ms"] == 800.0
    assert report["pair_p50_ms"] == {
        "scan_vision": 300.0, "scan_radar": 600.0, "vision_radar": 300.0,
    }
    assert report["pair_p95_ms"] == {
        "scan_vision": 400.0, "scan_radar": 800.0, "vision_radar": 400.0,
    }
    assert not window.should_warn()


def test_report_schema():
    window = core.AlignWindow(window_start=0.0)
    report = window.report(1.0)
    assert set(report) == {
        "window_s", "rates_hz", "matched", "align_rate",
        "spread_p50_ms", "spread_p95_ms", "pair_p50_ms", "pair_p95_ms",
    }


def test_rates_rounding():
    window = core.AlignWindow(window_start=0.0)
    window.on_scan()
    window.on_vision()
    window.on_vision()
    report = window.report(3.0)
    assert report["rates_hz"]["scan"] == 0.33
    assert report["rates_hz"]["vision"] == 0.67
    assert report["rates_hz"]["radar"] == 0.0


def test_warn_no_match():
    window = core.AlignWindow(window_start=0.0)
    window.on_radar()
    assert window.should_warn()

    window.on_synced(0.0, 0.0, 0.0)
    assert not window.should_warn()


def test_reset():
    window = core.AlignWindow(window_start=0.0)
    window.on_scan()
    window.on_vision()
    window.on_radar()
    window.on_synced(0.0, 0.1, 0.2)

    window.reset(50.0)
    assert window.window_start == 50.0
    assert window.counts == {"scan": 0, "vision": 0, "radar": 0}
    assert window.matched == 0
    assert window.spreads == []
    assert window.pairs == {
        "scan_vision": [], "scan_radar": [], "vision_radar": [],
    }


def test_align_rate_uses_min_count():
    window = core.AlignWindow(window_start=0.0)
    for _ in range(3):
        window.on_scan()
    for _ in range(3):
        window.on_vision()
    window.on_radar()
    window.on_synced(0.0, 0.0, 0.0)

    report = window.report(1.0)
    assert report["matched"] == 1
    assert report["align_rate"] == 1.0
