#!/usr/bin/env python3
"""ackermann_core 纯逻辑单测：不依赖 ROS、不需要车/舵机。"""
import math

import pytest

from termite_bringup import ackermann_core as ack


def test_dimensions_and_min_radius():
    assert ack.WHEELBASE == pytest.approx(0.22492)
    assert ack.TRACK == pytest.approx(0.21333)
    assert ack.WHEEL_DIAMETER == pytest.approx(0.100)
    # 理论最小转弯半径 L / tan(30°) = 0.3896 m
    assert ack.R_MIN == pytest.approx(0.22492 / math.tan(math.radians(30.0)), rel=1e-12)
    assert ack.R_MIN == pytest.approx(0.3896, abs=1e-4)


def test_straight_forward_and_reverse():
    fwd = ack.twist_to_ackermann(0.30, 0.0)
    assert fwd.steer_rad == 0.0
    assert fwd.steer_deg == 0.0
    assert fwd.left_rps == pytest.approx(fwd.right_rps)
    assert fwd.left_mps == pytest.approx(0.30)
    assert fwd.left_rps == pytest.approx(0.30 / (math.pi * 0.100))
    assert not fwd.saturated and not fwd.in_place_blocked

    rev = ack.twist_to_ackermann(-0.30, 0.0)
    assert rev.steer_rad == 0.0
    assert rev.left_rps == pytest.approx(rev.right_rps)
    assert rev.left_rps < 0.0
    assert rev.left_mps == pytest.approx(-0.30)


def test_left_turn_direction_and_differential():
    # vx=0.3 m/s, omega=+0.5 rad/s（左转），R=0.6 m
    cmd = ack.twist_to_ackermann(0.30, 0.5)
    expected_steer = math.degrees(math.atan(ack.WHEELBASE / 0.6))
    assert cmd.steer_deg == pytest.approx(expected_steer)
    assert cmd.steer_rad > 0.0
    # 左转：左后轮是内侧，应比右后轮慢；两轮都向前
    assert cmd.left_mps < cmd.right_mps
    assert cmd.left_mps > 0.0 and cmd.right_mps > 0.0
    assert cmd.left_rps == pytest.approx(cmd.left_mps / (math.pi * 0.100))
    # 速度差 = omega * track
    assert cmd.right_mps - cmd.left_mps == pytest.approx(0.5 * ack.TRACK)
    assert not cmd.saturated


def test_right_turn_direction_and_differential():
    cmd = ack.twist_to_ackermann(0.30, -0.5)
    assert cmd.steer_deg == pytest.approx(-math.degrees(math.atan(ack.WHEELBASE / 0.6)))
    assert cmd.steer_rad < 0.0
    # 右转：右后轮是内侧，应比左后轮慢
    assert cmd.right_mps < cmd.left_mps
    assert cmd.left_mps > 0.0 and cmd.right_mps > 0.0
    assert cmd.left_mps - cmd.right_mps == pytest.approx(0.5 * ack.TRACK)


def test_steering_clamped_at_30_degrees():
    # 请求曲率 2.0/0.3=6.67 1/m，远超 30° 能给的 0.3896 m 半径
    cmd = ack.twist_to_ackermann(0.30, 2.0)
    assert cmd.saturated
    assert cmd.steer_deg == pytest.approx(30.0)
    assert cmd.steer_rad == pytest.approx(math.radians(30.0))
    # 后轴中心速度仍为请求的 vx；差速按限幅后曲率算
    assert (cmd.left_mps + cmd.right_mps) / 2.0 == pytest.approx(0.30)
    kappa = math.tan(math.radians(30.0)) / ack.WHEELBASE
    assert cmd.left_mps == pytest.approx(0.30 * (1.0 - kappa * ack.TRACK / 2.0))
    assert cmd.right_mps == pytest.approx(0.30 * (1.0 + kappa * ack.TRACK / 2.0))
    assert not cmd.in_place_blocked

    cmd_r = ack.twist_to_ackermann(0.30, -2.0)
    assert cmd_r.saturated
    assert cmd_r.steer_deg == pytest.approx(-30.0)


def test_min_turn_radius_boundary():
    vx = 0.30
    # 恰好 R_MIN：delta=30°，不触发限幅
    cmd = ack.twist_to_ackermann(vx, vx / ack.R_MIN)
    assert cmd.steer_deg == pytest.approx(30.0, abs=1e-6)
    assert not cmd.saturated
    # 转角对应半径 = L / tan(delta) = R_MIN
    radius = ack.WHEELBASE / math.tan(cmd.steer_rad)
    assert radius == pytest.approx(ack.R_MIN, rel=1e-6)
    # 再大一点点的 omega 就超限，饱和在 30°，半径仍 >= R_MIN
    cmd_over = ack.twist_to_ackermann(vx, (vx / ack.R_MIN) * 1.05)
    assert cmd_over.saturated
    assert cmd_over.steer_deg == pytest.approx(30.0)
    assert cmd_over.steer_deg <= 30.0


def test_reverse_turning_direction():
    # 倒车 + omega>0（逆时针）：omega = vx/L * tan(delta)，vx<0 需要 delta<0（前轮向右）
    rev_left = ack.twist_to_ackermann(-0.30, 0.5)
    assert rev_left.steer_deg < 0.0
    assert rev_left.steer_deg == pytest.approx(-math.degrees(math.atan(ack.WHEELBASE / 0.6)))
    assert rev_left.left_mps < 0.0 and rev_left.right_mps < 0.0
    # 倒车左转的瞬时中心在车身右侧：左后轮在外侧，倒车速度更快（更负）
    assert rev_left.left_mps < rev_left.right_mps

    rev_right = ack.twist_to_ackermann(-0.30, -0.5)
    assert rev_right.steer_deg > 0.0
    assert rev_right.right_mps < rev_right.left_mps
    assert rev_right.left_mps < 0.0 and rev_right.right_mps < 0.0


def test_in_place_rotation_is_blocked():
    cmd = ack.twist_to_ackermann(0.0, 0.8)
    assert cmd.in_place_blocked
    assert cmd.steer_rad == 0.0
    assert cmd.steer_deg == 0.0
    assert cmd.left_rps == cmd.right_rps == 0.0
    assert cmd.left_mps == cmd.right_mps == 0.0
    assert not cmd.saturated

    stop = ack.twist_to_ackermann(0.0, 0.0)
    assert not stop.in_place_blocked
    assert stop.left_rps == stop.right_rps == 0.0


def test_invalid_geometry_rejected():
    with pytest.raises(ValueError):
        ack.twist_to_ackermann(0.1, 0.0, wheelbase=0.0)
    with pytest.raises(ValueError):
        ack.twist_to_ackermann(0.1, 0.0, track=-0.1)
    with pytest.raises(ValueError):
        ack.twist_to_ackermann(0.1, 0.0, wheel_diameter=0.0)
    with pytest.raises(ValueError):
        ack.twist_to_ackermann(0.1, 0.0, max_steer_deg=0.0)
    with pytest.raises(ValueError):
        ack.twist_to_ackermann(0.1, 0.0, max_steer_deg=90.0)
