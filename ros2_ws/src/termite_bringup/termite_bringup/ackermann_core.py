#!/usr/bin/env python3
"""Ackermann 运动学纯逻辑（不依赖 ROS，可离线单测）。

约定（ROS REP-103）：
- vx > 0 前进，vx < 0 倒车；
- omega > 0 逆时针 / 左转（+z）；
- steer > 0 前轮向左；
- left_rps / right_rps > 0 为前进，单位 rev/s；后轴中心线速度 = vx。

几何参数来自固件 `chassis.h`（JetAcker）：
wheelbase = 224.92 mm, track = 213.33 mm, wheel diameter = 100 mm,
前轮最大转角 +/-30 deg（理论最小转弯半径 = L / tan30 = 0.3896 m）。

注意：这是运动学目标值；舵机脉宽方向、电机正反转和 30° 实际限位仍需
上车架空测试确认。
"""
import math
from typing import NamedTuple

WHEELBASE = 0.22492       # m
TRACK = 0.21333           # m
WHEEL_DIAMETER = 0.100    # m
MAX_STEER_DEG = 30.0
MAX_STEER_RAD = math.radians(MAX_STEER_DEG)
R_MIN = WHEELBASE / math.tan(MAX_STEER_RAD)  # 0.3896 m

_EPS = 1e-6


class AckermannCommand(NamedTuple):
    steer_rad: float
    steer_deg: float
    left_rps: float
    right_rps: float
    left_mps: float
    right_mps: float
    saturated: bool
    in_place_blocked: bool


def twist_to_ackermann(
    vx,
    omega,
    wheelbase=WHEELBASE,
    track=TRACK,
    wheel_diameter=WHEEL_DIAMETER,
    max_steer_deg=MAX_STEER_DEG,
):
    """把车体 (vx [m/s], omega [rad/s]) 转为前轮转角 + 后轮差速。

    - 转向角 delta = atan(L * omega / vx)，限幅 +/-max_steer_deg；
    - 限幅后按实际转角算后轴左右轮线速度：
      v_left = vx * (1 - kappa * T/2), v_right = vx * (1 + kappa * T/2)，
      其中 kappa = tan(delta) / L；
    - 倒车时 (vx < 0) 转角符号随 vx 自然翻转（倒车 + omega>0 需前轮向右）；
    - vx≈0 且 omega≠0 是原地旋转，Ackermann 做不到：输出零速并置
      in_place_blocked=True，避免误动。
    """
    vx = float(vx)
    omega = float(omega)
    if wheelbase <= 0.0 or track <= 0.0 or wheel_diameter <= 0.0:
        raise ValueError("wheelbase/track/wheel_diameter must be positive")
    if not (0.0 < max_steer_deg < 90.0):
        raise ValueError("max_steer_deg must be in (0, 90)")

    max_steer_rad = math.radians(max_steer_deg)
    if abs(vx) < _EPS:
        blocked = abs(omega) >= _EPS
        return AckermannCommand(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, False, blocked)

    curvature = omega / vx
    delta_des = math.atan(wheelbase * curvature)
    saturated = abs(delta_des) > max_steer_rad
    if delta_des > max_steer_rad:
        delta = max_steer_rad
    elif delta_des < -max_steer_rad:
        delta = -max_steer_rad
    else:
        delta = delta_des

    # 用限幅后的实际转角算等效曲率；保留请求的 vx 作为后轴中心速度。
    curvature_eff = math.tan(delta) / wheelbase
    half_track = track / 2.0
    v_left = vx * (1.0 - curvature_eff * half_track)
    v_right = vx * (1.0 + curvature_eff * half_track)
    circumference = math.pi * wheel_diameter
    return AckermannCommand(
        steer_rad=delta,
        steer_deg=math.degrees(delta),
        left_rps=v_left / circumference,
        right_rps=v_right / circumference,
        left_mps=v_left,
        right_mps=v_right,
        saturated=saturated,
        in_place_blocked=False,
    )


__all__ = [
    "WHEELBASE",
    "TRACK",
    "WHEEL_DIAMETER",
    "MAX_STEER_DEG",
    "MAX_STEER_RAD",
    "R_MIN",
    "AckermannCommand",
    "twist_to_ackermann",
]
