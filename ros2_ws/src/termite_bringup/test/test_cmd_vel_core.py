#!/usr/bin/env python3
"""cmd_vel_core 纯逻辑单测（不需要 ROS/车）。"""
import math

import pytest

from termite_bringup.cmd_vel_core import CmdVelArbiter, clamp_twist


def test_clamp_twist_limits_and_nonfinite():
    assert clamp_twist(0.5, -0.9, 0.2, 0.5) == (0.2, -0.5)
    assert clamp_twist(-0.5, 0.9, 0.2, 0.5) == (-0.2, 0.5)
    assert clamp_twist(0.1, 0.2, 0.2, 0.5) == (0.1, 0.2)
    assert clamp_twist(float("nan"), float("inf"), 0.2, 0.5) == (0.0, 0.0)
    with pytest.raises(ValueError):
        clamp_twist(0.1, 0.0, 0.0, 0.5)
    with pytest.raises(ValueError):
        clamp_twist(0.1, 0.0, 0.2, 0.0)


def test_arbiter_invalid_params():
    with pytest.raises(ValueError):
        CmdVelArbiter(max_linear=0.0)
    with pytest.raises(ValueError):
        CmdVelArbiter(max_angular=-0.5)
    with pytest.raises(ValueError):
        CmdVelArbiter(manual_hold=-0.1)
    with pytest.raises(ValueError):
        CmdVelArbiter(manual_timeout=0.0)
    with pytest.raises(ValueError):
        CmdVelArbiter(auto_timeout=0.0)


def test_no_inputs_zero_none():
    a = CmdVelArbiter()
    out = a.compute(10.0)
    assert (out.linear_x, out.angular_z, out.source) == (0.0, 0.0, "none")


def test_auto_passes_when_fresh_then_stale_zero():
    a = CmdVelArbiter()
    a.update_auto(0.15, -0.3, 10.0)
    out = a.compute(10.4)
    assert out.source == "auto"
    assert out.linear_x == pytest.approx(0.15)
    assert out.angular_z == pytest.approx(-0.3)
    # timeout=0.5s；超过后必须归零
    out = a.compute(10.51)
    assert (out.linear_x, out.angular_z, out.source) == (0.0, 0.0, "none")


def test_auto_is_clamped():
    a = CmdVelArbiter()
    a.update_auto(0.9, -0.9, 1.0)
    out = a.compute(1.1)
    assert (out.linear_x, out.angular_z) == (pytest.approx(0.2), pytest.approx(-0.5))


def test_manual_nonzero_overrides_auto():
    a = CmdVelArbiter()
    a.update_auto(0.15, 0.0, 0.0)
    a.update_manual(0.1, 0.2, 0.1)
    out = a.compute(0.2)
    assert out.source == "manual"
    assert out.linear_x == pytest.approx(0.1)
    assert out.angular_z == pytest.approx(0.2)


def test_manual_zero_stops_and_holds_1s_then_returns_auto():
    a = CmdVelArbiter()
    a.update_auto(0.15, 0.1, 0.0)
    a.update_manual(0.12, 0.0, 0.1)
    assert a.compute(0.2).source == "manual"

    # 摇杆回零：立即输出 0，但仍保持手动占用
    a.update_manual(0.0, 0.0, 0.3)
    out = a.compute(0.4)
    assert (out.linear_x, out.angular_z, out.source) == (0.0, 0.0, "manual")

    # 后续零命令不续期；自动还在 fresh 窗口内，但手动占用未结束
    for t in (0.6, 0.9):
        a.update_auto(0.15, 0.1, t)
        a.update_manual(0.0, 0.0, t)
        assert a.compute(t + 0.05).source == "manual"
        assert a.compute(t + 0.05).linear_x == 0.0

    # 距最后非零手动 1.0s 后（0.1+1.0=1.1）交还自动
    a.update_auto(0.15, 0.1, 1.09)
    out = a.compute(1.11)
    assert out.source == "auto"
    assert out.linear_x == pytest.approx(0.15)


def test_manual_continuous_nonzero_extends_hold():
    a = CmdVelArbiter()
    a.update_manual(0.1, 0.0, 0.0)
    a.update_manual(0.1, 0.0, 0.8)
    # 第一次 hold 到 1.0 已过，第二次续到 1.8；rx=0.8 在 1.3 前 fresh
    assert a.compute(1.1).source == "manual"
    a.update_manual(0.1, 0.0, 1.4)  # hold 续到 2.4，rx fresh 到 1.9
    assert a.compute(1.6).source == "manual"
    assert a.compute(2.0).source == "manual_stale"  # 手动消息断流 -> 故障安全 0
    assert a.compute(2.41).source == "none"


def test_manual_stale_during_hold_is_failsafe_zero_then_auto():
    a = CmdVelArbiter(manual_hold=1.0, manual_timeout=0.5, auto_timeout=0.5)
    a.update_manual(0.15, 0.0, 0.0)
    # 手动占用到 1.0；但 0.5s 后手动消息已 stale，期间不能落回自动，而是输出 0
    a.update_auto(0.12, 0.0, 0.7)
    out = a.compute(0.7)
    assert (out.linear_x, out.angular_z, out.source) == (0.0, 0.0, "manual_stale")
    # 1.0s 后交还自动；只要自动仍 fresh
    a.update_auto(0.12, 0.0, 1.05)
    out = a.compute(1.1)
    assert out.source == "auto"
    assert out.linear_x == pytest.approx(0.12)


def test_zero_manual_without_nonzero_never_blocks_auto():
    a = CmdVelArbiter()
    a.update_auto(0.15, 0.0, 1.0)
    a.update_manual(0.0, 0.0, 1.1)
    out = a.compute(1.2)
    assert out.source == "auto"
    assert out.linear_x == pytest.approx(0.15)


def test_manual_after_auto_and_auto_stale_after_handoff():
    a = CmdVelArbiter(manual_hold=0.5, manual_timeout=0.4, auto_timeout=0.2)
    a.update_auto(0.15, 0.0, 0.0)
    a.update_manual(0.1, 0.1, 0.1)  # hold 到 0.6
    assert a.compute(0.2).source == "manual"
    # 自动已 stale；手动 hold 到期后只能输出零
    out = a.compute(0.61)
    assert (out.linear_x, out.angular_z, out.source) == (0.0, 0.0, "none")


def test_manual_clamped_and_nan_safe():
    a = CmdVelArbiter(max_linear=0.2, max_angular=0.5)
    a.update_manual(1.0, -2.0, 0.0)
    out = a.compute(0.1)
    assert out.source == "manual"
    assert out.linear_x == pytest.approx(0.2)
    assert out.angular_z == pytest.approx(-0.5)
    # NaN 不算非零命令，不接管
    b = CmdVelArbiter()
    b.update_auto(0.1, 0.0, 0.0)
    b.update_manual(math.nan, math.nan, 0.1)
    assert b.compute(0.2).source == "auto"
