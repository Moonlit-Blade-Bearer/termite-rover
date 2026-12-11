#!/usr/bin/env python3
"""depth_calibration 纯逻辑测试（不需要 ROS/模型）。"""
import pytest

from termite_bringup import depth_calibration as cal


# ---------------------------------------------------------------- 薄板偏移


def test_thin_offset_only_in_half_open_interval():
    assert cal.correct_depth(0.0) == 0.0
    assert cal.correct_depth(5.99) == pytest.approx(5.99)
    assert cal.correct_depth(6.0) == pytest.approx(2.5)
    assert cal.correct_depth(9.0) == pytest.approx(5.5)
    assert cal.correct_depth(11.99) == pytest.approx(8.49)
    assert cal.correct_depth(12.0) == pytest.approx(12.0)
    assert cal.correct_depth(40.0) == pytest.approx(40.0)


def test_thin_offset_never_negative():
    assert cal.correct_depth(6.0) >= 0.0
    assert cal.correct_depth(-3.0) == pytest.approx(-3.0)


# ---------------------------------------------------------------- 深度区间


def test_band_thin_is_low_confidence():
    low, high, confidence = cal.depth_band(5.0)
    assert (low, high, confidence) == (0.0, 15.0, "low")


def test_band_thin_uses_corrected_center():
    low, high, confidence = cal.depth_band(8.0)
    assert low == 0.0
    assert high == pytest.approx(14.5)
    assert confidence == "low"


def test_band_mid_is_medium():
    low, high, confidence = cal.depth_band(20.0)
    assert (low, high, confidence) == (5.0, 35.0, "medium")


def test_band_mid_upper_edge_rounds_down():
    low, high, confidence = cal.depth_band(34.99)
    assert low == pytest.approx(19.99)
    assert high == pytest.approx(49.99)
    assert confidence == "medium"


def test_band_high_is_low_confidence_and_clipped():
    low, high, confidence = cal.depth_band(35.0)
    assert (low, high, confidence) == (20.0, 50.0, "low")

    low, high, confidence = cal.depth_band(48.0)
    assert (low, high, confidence) == (33.0, 50.0, "low")


def test_band_zero():
    assert cal.depth_band(0.0) == (0.0, 10.0, "low")


def test_constants_are_sane():
    assert 0.0 < cal.THIN_LO < cal.THIN_HI
    assert cal.THIN_OFFSET > 0.0
    assert cal.THICKNESS_MAX == 50.0
